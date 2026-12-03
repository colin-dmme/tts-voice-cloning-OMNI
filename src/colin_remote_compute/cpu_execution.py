"""Per-job CPU placement, kept separate from immutable audio settings."""

from __future__ import annotations

import json

from pydantic import BaseModel, ConfigDict, Field, model_validator

from omni_tts_shared.errors import GenerationError

from .broker.models import WorkerProfile
from .store import TERMINAL, encode, now
from .targets import _validate_pc_profile, profile_store

CPU_EXECUTION_PROTOCOL = 1
MAX_CPU_WORKERS = 16


class CpuExecutionSelection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    worker_profile_ids: list[str] = Field(default_factory=list, max_length=16)
    include_local: bool = False
    max_workers: int = Field(default=4, ge=1, le=MAX_CPU_WORKERS)
    expected_revision: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def valid_members(self):
        if not self.include_local and not self.worker_profile_ids:
            raise ValueError("Chọn ít nhất một máy CPU hoặc CPU máy này.")
        if len(set(self.worker_profile_ids)) != len(self.worker_profile_ids):
            raise ValueError("Danh sách máy CPU bị trùng.")
        return self


def policy_key(job_id):
    return job_id + ":cpu-execution"


def applied_key(job_id):
    return job_id + ":cpu-execution-applied"


def effective_target(store, job):
    policy = store.state(policy_key(job["job_id"]))
    return policy["target"] if policy else job["payload"].get("remote_target", {})


def public_cpu_execution(store, job):
    policy = store.state(policy_key(job["job_id"])) or {}
    target = policy.get("target", job["payload"].get("remote_target", {}))
    if target.get("kind") != "cpu_pool":
        return {}
    revision = policy.get("revision", 0)
    applied = store.state(applied_key(job["job_id"]), 0)
    return {
        "worker_profile_ids": [p["profile_id"] for p in target.get("profiles", [])],
        "machines": [p["label"] for p in target.get("profiles", [])],
        "include_local": bool(target.get("include_local")),
        "max_workers": target.get("limit", 4),
        "revision": revision,
        "applied_revision": applied,
        "pending": revision != applied,
    }


def resolve_target(job, selection, previous=None, *, profiles=None):
    original = job["payload"].get("remote_target", {})
    if job["kind"] != "files" or original.get("kind") != "cpu_pool":
        raise GenerationError("Đổi máy áp dụng cho lượt file dùng Nhóm CPU.")
    available = (profiles or profile_store()).load().profiles
    chosen = []
    for profile_id in selection.worker_profile_ids:
        profile = next(
            (
                p
                for p in available
                if p.profile_id == profile_id and p.enabled and p.is_pc
            ),
            None,
        )
        if profile is None:
            raise GenerationError(
                "Máy đã chọn chưa được ghép hoặc đang bị vô hiệu hóa."
            )
        chosen.append(_validate_pc_profile(profile))
    if len({p.worker_id for p in chosen}) != len(chosen):
        raise GenerationError("Một máy CPU chỉ được chọn một lần.")
    pinned = (previous or {}).get("target", {}).get("broker_profile")
    if pinned is None and original.get("profiles"):
        pinned = original["profiles"][0]
    if pinned is None and chosen:
        pinned = chosen[0].model_dump(mode="json")
    if pinned and any(
        p.broker_url.rstrip("/") != pinned["broker_url"].rstrip("/") for p in chosen
    ):
        raise GenerationError(
            "Lượt này chỉ đổi máy cùng broker đã dùng để giữ đúng các đoạn đang xử lý."
        )
    return {
        "kind": "cpu_pool",
        "profiles": [p.model_dump(mode="json") for p in chosen],
        "include_local": selection.include_local,
        "limit": selection.max_workers,
        "broker_profile": pinned,
    }


def save_cpu_execution(store, job_id, selection, *, profiles=None):
    """One atomic policy revision; never rewrite the original payload/fingerprint."""
    selection = CpuExecutionSelection.model_validate(selection)
    with store.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT * FROM jobs WHERE job_id=?", (job_id,)).fetchone()
        if row is None:
            raise GenerationError("Không tìm thấy lượt CPU.")
        job = store.decode(row)
        if (
            job["status"] in TERMINAL
            or job["status"] == "cancelling"
            or job["cancel_requested"]
        ):
            raise GenerationError(
                "Lượt đã kết thúc hoặc đang hủy; không đổi máy cho lượt này."
            )
        prior = db.execute(
            "SELECT value FROM state WHERE key=?", (policy_key(job_id),)
        ).fetchone()
        previous = json.loads(prior[0]) if prior else None
        target = resolve_target(job, selection, previous, profiles=profiles)
        if previous and previous["target"] == target:
            return previous
        revision = previous["revision"] if previous else 0
        if (
            selection.expected_revision is not None
            and selection.expected_revision != revision
        ):
            raise GenerationError(
                "Danh sách máy vừa được thay đổi ở nơi khác. Làm mới rồi chọn lại."
            )
        result = {"revision": revision + 1, "target": target, "updated_at": now()}
        db.execute(
            "INSERT INTO state(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (policy_key(job_id), encode(result)),
        )
        db.execute("UPDATE jobs SET updated_at=? WHERE job_id=?", (now(), job_id))
        db.execute(
            "INSERT INTO events(job_id,time,message,level) VALUES(?,?,?,?)",
            (
                job_id,
                now(),
                "Đã lưu máy CPU cho lượt này; chờ các đoạn đã giao hoàn tất trước khi áp dụng.",
                "info",
            ),
        )
    return result


def policy_profiles(target):
    return [WorkerProfile.model_validate(p) for p in target.get("profiles", [])]

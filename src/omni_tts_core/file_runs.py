"""Saved file attempts shared by the desktop queue and MCP recovery tools."""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit
from uuid import uuid4

import psutil

from omni_tts_core import vieneu_rust
from omni_tts_core.file_queue import (
    FileQueueStore,
    path_key,
    path_lookup_key,
    source_signature,
)
from omni_tts_core.generation_history import GenerationHistoryStore
from omni_tts_core.ui_presenters.settings_state import GenerationSettings
from omni_tts_shared.errors import OmniTtsError


def _now():
    return datetime.now(timezone.utc).isoformat()


def _timestamp(value):
    try:
        return datetime.fromisoformat(value).timestamp()
    except (TypeError, ValueError):
        return 0


@lru_cache(maxsize=1)
def _voice_registry():
    from omni_tts_core.model_registry import ModelRegistry

    return ModelRegistry(extra_config_paths=())


def _fixed_voice_identity(settings):
    if (
        settings.voice_source_mode != "fixed"
        or settings.runtime_target == "remote"
        or settings.remote_execution_kind
        or not settings.speaker_id
        or not settings.model_id.startswith(("zerotts_", "vieneu_v3_turbo"))
    ):
        return None
    from omni_tts_core.worker_installation import worker_site_packages, worker_venv_path

    spec = _voice_registry().get(settings.model_id)
    voice = spec.runtime.get("voice_aliases", {}).get(settings.speaker_id, settings.speaker_id)
    if voice not in spec.voice_presets:
        raise OmniTtsError(f"Không tìm thấy giọng {voice} của {spec.display_name}.")
    worker = spec.runtime["worker_name"]
    if spec.runtime.get("worker_kind") == "vieneu_rust":
        return vieneu_rust.voice_identity(spec, voice, settings)
    if spec.provider == "zerotts":
        name = "voice.bin" if worker == "zerotts_gguf_worker" else "voice.npz"
        path = (spec.local_path / "null_voice_emb.npy" if voice == "__unconditioned__"
                else spec.local_path / "voices" / voice / name)
    else:
        env = worker_venv_path(worker)
        roots = [env / "Lib/site-packages", *env.glob("lib/python*/site-packages"),
                 worker_site_packages(worker)]
        candidates = [root / "vieneu/assets/voices_v3_turbo.json" for root in roots]
        path = next((p for p in candidates if p.is_file()), candidates[0])
    if not path.is_file():
        return None  # A failed first install must remain recoverable.
    return {
        "model": spec.model_id, "voice": voice, "worker": worker,
        "revision": spec.runtime.get("hf_revision"),
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
    }


def _matches_inputs(saved, source, settings):
    # Preserve the original comparison for attempts saved before voice hashes.
    current = input_identity(source, settings)
    if "fixed_voice" not in saved:
        if settings.model_id == vieneu_rust.MODEL_ID:
            raise OmniTtsError("Lượt Rust Q8 thiếu mã kiểm tra giọng. Hãy tạo lượt mới.")
        current.pop("fixed_voice", None)
    if saved.get("fixed_voice") != current.get("fixed_voice"):
        raise OmniTtsError(
            "Thiếu hoặc sai phiên bản giọng đã lưu. Khôi phục đúng bộ giọng trước khi tiếp tục."
        )
    return saved == current


def input_identity(source, settings):
    paths = [Path(source)]
    identity = {}
    if voice := _fixed_voice_identity(settings):
        identity["fixed_voice"] = voice
    if settings.reference_audio_path:
        paths.append(settings.reference_audio_path)
    if settings.voice_profile_id:
        from omni_tts_core.voice_profiles import VoiceProfileManager

        profile = VoiceProfileManager().get_profile(settings.voice_profile_id)
        identity["voice_profile"] = profile.model_dump(mode="json")
        paths.append(Path(profile.audio_path))
        for sample in profile.extra_samples:
            paths.append(Path(sample.audio_path))
    if settings.pronunciation_enabled and settings.pronunciation_preset_ids:
        from omni_tts_core.pronunciation import PronunciationPresetStore

        presets = PronunciationPresetStore()
        identity["pronunciation_presets"] = [
            presets.get(preset_id).model_dump(mode="json")
            for preset_id in settings.pronunciation_preset_ids
        ]
    identity["files"] = {
        str(p.resolve()): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths
    }
    return identity


def pronunciation_identity(settings, tasks):
    from omni_tts_core.pronunciation import PronunciationPresetStore

    presets, result = PronunciationPresetStore(), {}
    for task in tasks:
        selection = task.get("pronunciation") or {
            "enabled": settings.pronunciation_enabled,
            "preset_ids": settings.pronunciation_preset_ids,
        }
        if selection["enabled"]:
            for preset_id in selection.get("preset_ids", []):
                result[preset_id] = presets.get(preset_id).model_dump(mode="json")
    return result


def validate_pronunciation_identity(payload):
    saved = payload.get("pronunciation_snapshot")
    if saved is not None and saved != pronunciation_identity(
        GenerationSettings.from_snapshot(payload["settings"]), payload["tasks"]
    ):
        raise OmniTtsError(
            "Preset cách đọc đã thay đổi. Tạo lượt mới để dùng cách đọc mới."
        )


@dataclass(frozen=True)
class SavedFileRun:
    run_id: str
    source_path: Path
    settings_snapshot: dict
    status: str
    created_at: str
    kind: str
    item_id: str = ""
    managed_job_id: str = ""
    source_count: int = 1
    can_resume: bool = False
    reason: str = ""
    execution: dict = field(default_factory=dict)

    @property
    def settings(self):
        return GenerationSettings.from_snapshot(self.settings_snapshot)

    def public(self):
        data = asdict(self)
        data["source_path"] = str(self.source_path)
        redacted = []

        def clean(value, prefix=""):
            if isinstance(value, dict):
                result = {}
                for key, item in value.items():
                    name = f"{prefix}.{key}" if prefix else key
                    if key.lower() in {
                        "api_key",
                        "auth_token",
                        "access_token",
                        "refresh_token",
                        "password",
                        "secret",
                    }:
                        result[key] = "[redacted]"
                        redacted.append(name)
                    else:
                        result[key] = clean(item, name)
                return result
            if isinstance(value, list):
                return [clean(item, prefix) for item in value]
            if isinstance(value, str) and value.startswith(("http://", "https://")):
                parsed = urlsplit(value)
                if (
                    parsed.username
                    or parsed.password
                    or parsed.query
                    or parsed.fragment
                ):
                    redacted.append(prefix)
                    return urlunsplit(
                        (
                            parsed.scheme,
                            parsed.netloc.rsplit("@", 1)[-1],
                            parsed.path,
                            "",
                            "",
                        )
                    )
            return value

        data["settings_snapshot"] = clean(data["settings_snapshot"])
        data["redacted_fields"] = redacted
        data["editable_on_resume"] = (
            [
                "cpu_execution.worker_profile_ids",
                "cpu_execution.include_local",
                "cpu_execution.max_workers",
            ]
            if self.can_resume and self.execution.get("kind") == "cpu_pool"
            else []
        )
        return data


class FileRunStore:
    """Append a snapshot before starting a file, in the existing queue database."""

    def __init__(self, queue_store=None):
        self.queue = queue_store or FileQueueStore()
        with self.queue._connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS file_runs (
                run_id TEXT PRIMARY KEY, item_id TEXT NOT NULL, source_path TEXT NOT NULL,
                path_key TEXT NOT NULL, settings_json TEXT NOT NULL, status TEXT NOT NULL,
                managed_job_id TEXT NOT NULL DEFAULT '', source_signature TEXT NOT NULL,
                owner_pid INTEGER NOT NULL, owner_started REAL NOT NULL,
                created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
                request_key TEXT NOT NULL DEFAULT '', input_identity_json TEXT NOT NULL DEFAULT '{}')""")
            columns = {
                row["name"] for row in db.execute("PRAGMA table_info(file_runs)")
            }
            for name, default in (
                ("request_key", "''"),
                ("input_identity_json", "'{}'"),
                ("resumed_from", "''"),
            ):
                if name not in columns:
                    db.execute(
                        f"ALTER TABLE file_runs ADD COLUMN {name} TEXT NOT NULL DEFAULT {default}"
                    )
            db.execute(
                "CREATE INDEX IF NOT EXISTS file_runs_source ON file_runs(path_key,created_at)"
            )

    def capture(
        self, item_id, source_path, settings, *, request_key="", resumed_from=""
    ):
        run_id, stamp = "file-run-" + uuid4().hex, _now()
        identity = input_identity(source_path, settings)
        with self.queue._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if resumed_from and self.active_recovery(resumed_from, db):
                raise OmniTtsError(
                    "Lượt này đang được khôi phục. Không tạo thêm lượt chạy trùng."
                )
            db.execute(
                "INSERT INTO file_runs VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    run_id,
                    item_id,
                    str(source_path),
                    path_key(Path(source_path)),
                    json.dumps(settings.to_snapshot(), ensure_ascii=False),
                    "queued",
                    "",
                    source_signature(Path(source_path)),
                    os.getpid(),
                    psutil.Process().create_time(),
                    stamp,
                    stamp,
                    request_key,
                    json.dumps(identity, ensure_ascii=False),
                    resumed_from,
                ),
            )
        return run_id

    @staticmethod
    def owner_alive(record):
        try:
            return (
                psutil.Process(record["owner_pid"]).create_time()
                == record["owner_started"]
            )
        except psutil.Error:
            return False

    def active_recovery(self, run_id, connection=None):
        if connection is None:
            with self.queue._connect() as db:
                return self.active_recovery(run_id, db)
        rows = connection.execute(
            "SELECT * FROM file_runs WHERE resumed_from=? AND status IN ('queued','running')",
            (run_id,),
        )
        return any(self.owner_alive(row) for row in rows)

    def recovery_root(self, run_id):
        record = self.get(run_id)
        return record["resumed_from"] or run_id

    def update(self, run_id, *, status=None, managed_job_id=None):
        values = {"updated_at": _now()}
        if status is not None:
            values["status"] = status
        if managed_job_id is not None:
            values["managed_job_id"] = managed_job_id
        with self.queue._connect() as db:
            db.execute(
                "UPDATE file_runs SET "
                + ",".join(k + "=?" for k in values)
                + " WHERE run_id=?",
                [*values.values(), run_id],
            )

    def list(self, source_path, limit=50):
        with self.queue._connect() as db:
            return [
                dict(row)
                for row in db.execute(
                    "SELECT * FROM file_runs WHERE path_key=? ORDER BY created_at DESC LIMIT ?",
                    (path_key(Path(source_path)), limit),
                )
            ]

    def get(self, run_id):
        with self.queue._connect() as db:
            row = db.execute(
                "SELECT * FROM file_runs WHERE run_id=?", (run_id,)
            ).fetchone()
        if row is None:
            raise OmniTtsError("Không tìm thấy lượt file đã lưu.")
        return dict(row)


class FileRunService:
    def __init__(self, queue_store=None, history_store=None, client=None):
        from colin_remote_compute.client import ColabClient

        self.snapshots = FileRunStore(queue_store)
        self.history = history_store or GenerationHistoryStore()
        self.client = client or ColabClient()

    def list(self, source_path):
        source = Path(source_path).expanduser().resolve(strict=False)
        source_lookup = path_lookup_key(source)
        canonical = {source_lookup: path_key(source)}

        def same_source(value):
            candidate = Path(value)
            lookup = path_lookup_key(candidate)
            if lookup == source_lookup:
                return True
            if lookup not in canonical:
                canonical[lookup] = path_key(candidate)
            return canonical[lookup] == canonical[source_lookup]

        result, linked = [], set()
        for record in self.snapshots.list(source):
            captured = self._captured(record)
            if captured.managed_job_id:
                if captured.managed_job_id in linked:
                    continue
                linked.add(captured.managed_job_id)
            result.append(captured)
        # Legacy CPU jobs did not persist a link in the desktop file row.
        with self.client.store.connect() as db:
            rows = db.execute(
                "SELECT * FROM jobs WHERE kind='files' ORDER BY created_at DESC"
            )
            for row in rows:
                job = self.client.store.decode(row)
                if job["job_id"] in linked:
                    continue
                if any(
                    same_source(task["source_path"])
                    for task in job["payload"].get("tasks", [])
                ):
                    result.append(self._managed(job, source))
                    if sum(r.kind == "managed" for r in result) >= 50:
                        break
        known_settings = {
            json.dumps(run.settings.to_snapshot(), sort_keys=True) for run in result
        }
        for entry in self.history.list_entries(source_path=source, limit=100):
            if (
                entry.mode != "file"
                or not entry.source_path
                or not entry.settings_snapshot
            ):
                continue
            if path_lookup_key(entry.source_path) != source_lookup:
                continue
            if (
                json.dumps(
                    GenerationSettings.from_snapshot(
                        entry.settings_snapshot
                    ).to_snapshot(),
                    sort_keys=True,
                )
                in known_settings
            ):
                continue
            result.append(
                self._with_reason(
                    SavedFileRun(
                        "history-" + entry.history_id,
                        source,
                        entry.settings_snapshot,
                        "succeeded"
                        if entry.status.value == "done"
                        else entry.status.value,
                        entry.created_at,
                        "history",
                    )
                )
            )
        return sorted(result, key=lambda r: _timestamp(r.created_at), reverse=True)[
            :100
        ]

    def get(self, run_id, source_path=None):
        if run_id.startswith("file-run-"):
            run = self._captured(self.snapshots.get(run_id))
        elif run_id.startswith(("cpu-job-", "colab-")):
            job = self.client.store.get(run_id)
            tasks = job["payload"].get("tasks", [])
            if not tasks:
                raise OmniTtsError("Lượt này không phải tác vụ file.")
            source = Path(source_path or tasks[0]["source_path"])
            run = self._managed(job, source)
        elif run_id.startswith("history-"):
            entry = next(
                (
                    e
                    for e in self.history.list_entries(limit=10000)
                    if e.history_id == run_id.removeprefix("history-")
                ),
                None,
            )
            if (
                entry is None
                or entry.mode != "file"
                or not entry.source_path
                or not entry.settings_snapshot
            ):
                raise OmniTtsError("Không tìm thấy cấu hình lịch sử của file.")
            run = self._with_reason(
                SavedFileRun(
                    run_id,
                    entry.source_path,
                    entry.settings_snapshot,
                    "succeeded" if entry.status.value == "done" else entry.status.value,
                    entry.created_at,
                    "history",
                )
            )
        else:
            raise OmniTtsError("Mã lượt file không hợp lệ.")
        if source_path and path_key(run.source_path) != path_key(Path(source_path)):
            raise OmniTtsError("Lượt đã chọn không thuộc file này.")
        return run

    def saved_runs_for_job(self, source_path, job_id):
        for record in self.snapshots.list(source_path):
            if record["managed_job_id"] == job_id:
                yield record["run_id"]

    def _captured(self, record):
        source = Path(record["source_path"])
        managed_id = record["managed_job_id"]
        if not managed_id and record.get("request_key"):
            with self.client.store.connect() as db:
                row = db.execute(
                    "SELECT job_id FROM jobs WHERE request_key=?",
                    (record["request_key"],),
                ).fetchone()
            if row:
                managed_id = row["job_id"]
                self.snapshots.update(record["run_id"], managed_job_id=managed_id)
        if managed_id:
            try:
                job = self.client.store.get(managed_id)
            except KeyError:
                return SavedFileRun(
                    record["run_id"],
                    source,
                    json.loads(record["settings_json"]),
                    record["status"],
                    record["created_at"],
                    "managed",
                    item_id=record["item_id"],
                    managed_job_id=managed_id,
                    reason="Tác vụ nền đã bị xóa. Chỉ xem lại thiết lập đã lưu.",
                )
            return replace(
                self._managed(job, source),
                run_id=record["run_id"],
                item_id=record["item_id"],
            )
        settings = GenerationSettings.from_snapshot(json.loads(record["settings_json"]))
        if record.get("request_key") or (
            settings.runtime_target == "remote"
            and settings.remote_execution_kind
            in {"cpu_pool", "existing_worker", "managed_colab"}
        ):
            return SavedFileRun(
                record["run_id"],
                source,
                settings.to_snapshot(),
                record["status"],
                record["created_at"],
                "local",
                record["item_id"],
                reason="Chưa tìm thấy tác vụ nền đã lưu. Không tạo bản chạy trùng.",
            )
        status = record["status"]
        if status in {"queued", "running"} and not self.snapshots.owner_alive(record):
            status = "interrupted"
        run = self._with_reason(
            SavedFileRun(
                record["run_id"],
                source,
                json.loads(record["settings_json"]),
                status,
                record["created_at"],
                "local",
                record["item_id"],
            )
        )
        if record["source_signature"] != source_signature(source):
            saved_hash = (
                json.loads(record["input_identity_json"])
                .get("files", {})
                .get(str(source.resolve()))
            )
            if (
                not source.is_file()
                or hashlib.sha256(source.read_bytes()).hexdigest() != saved_hash
            ):
                run = replace(
                    run,
                    can_resume=False,
                    reason="File nguồn đã thay đổi hoặc chưa sẵn sàng.",
                )
        if self.snapshots.active_recovery(record["resumed_from"] or record["run_id"]):
            run = replace(
                run,
                can_resume=False,
                reason="Lượt này đang được khôi phục; không tạo thêm lượt chạy trùng.",
            )
        return run

    def _managed(self, job, source):
        from colin_remote_compute.daemon import restore_settings

        if job["kind"] != "files":
            raise OmniTtsError("Lượt này không phải tác vụ file.")
        tasks = job["payload"].get("tasks", [])
        task = next(
            (t for t in tasks if path_key(Path(t["source_path"])) == path_key(source)),
            None,
        )
        if task is None:
            raise OmniTtsError("Lượt đã chọn không chứa file này.")
        settings = restore_settings(job["payload"]["settings"])
        if task.get("pronunciation"):
            settings = replace(
                settings,
                pronunciation_enabled=task["pronunciation"]["enabled"],
                pronunciation_preset_ids=list(
                    task["pronunciation"].get("preset_ids", [])
                ),
            )
        status = (
            "paused"
            if job["paused"]
            and job["status"] not in {"succeeded", "failed", "cancelled"}
            else job["status"]
        )
        run = self._with_reason(
            SavedFileRun(
                job["job_id"],
                source,
                settings.to_snapshot(),
                status,
                job["created_at"],
                "managed",
                task.get("item_id", ""),
                job["job_id"],
                len(tasks),
            )
        )
        from colin_remote_compute.cpu_execution import (
            effective_target,
            public_cpu_execution,
        )

        target = effective_target(self.client.store, job)
        profiles = target.get("profiles") or (
            [target["profile"]] if target.get("profile") else []
        )
        run = replace(
            run,
            execution={
                "kind": target.get("kind"),
                "machines": [
                    p.get("label") or p.get("worker_id", "") for p in profiles
                ],
                "include_local": bool(target.get("include_local")),
                "limit": target.get("limit"),
                "cpu_execution": public_cpu_execution(self.client.store, job),
            },
        )
        if job["cancel_requested"]:
            run = replace(
                run,
                can_resume=False,
                reason="Lượt đã yêu cầu hủy; không tự khởi động lại.",
            )
        return run

    @staticmethod
    def _with_reason(run):
        if not run.source_path.is_file():
            return replace(
                run, reason="Chưa tìm thấy file nguồn; kiểm tra ổ đĩa và đường dẫn."
            )
        if run.kind == "managed" and run.status in {
            "queued",
            "running",
            "waiting",
            "paused",
        }:
            return replace(
                run, can_resume=True, reason="Dùng đúng lượt cũ và thiết lập đã lưu."
            )
        if run.kind == "local" and run.status in {"failed", "interrupted"}:
            return replace(
                run,
                can_resume=True,
                reason="Khôi phục theo thiết lập đã lưu; dùng lại chương đã hoàn tất.",
            )
        if run.kind == "history":
            return replace(
                run,
                reason="Lịch sử chỉ lưu thiết lập. Dùng Chạy mục chọn để tạo lượt mới.",
            )
        messages = {
            "succeeded": "Lượt đã hoàn tất.",
            "done": "Lượt đã hoàn tất.",
            "cancelled": "Lượt đã hủy. Chọn lượt khác hoặc chạy mục chọn để tạo lượt mới.",
            "cancelling": "Đang chờ xác nhận hủy.",
            "running": "Lượt này đang chạy.",
            "queued": "Lượt này đang chờ chạy.",
        }
        return replace(
            run, reason=messages.get(run.status, "Lượt này không thể tiếp tục.")
        )

    def validate_resume(self, run_id, source_path=None):
        run = self.get(run_id, source_path)
        if not run.can_resume:
            raise OmniTtsError(run.reason)
        if run_id.startswith("file-run-"):
            record = self.snapshots.get(run_id)
            saved = json.loads(record["input_identity_json"])
            if not saved or not _matches_inputs(saved, run.source_path, run.settings):
                raise OmniTtsError(
                    "Nguồn, mẫu giọng hoặc preset đã thay đổi. Tạo lượt mới để dùng nội dung mới."
                )
        if run.managed_job_id:
            job = self.client.store.get(run.managed_job_id)
            validate_pronunciation_identity(job["payload"])
            for task in job["payload"]["tasks"]:
                for record in self.snapshots.list(task["source_path"]):
                    if record["managed_job_id"] != run.managed_job_id:
                        continue
                    saved = json.loads(record["input_identity_json"])
                    original = GenerationSettings.from_snapshot(
                        json.loads(record["settings_json"])
                    )
                    if saved and not _matches_inputs(
                        saved, Path(task["source_path"]), original
                    ):
                        raise OmniTtsError(
                            "Nguồn, mẫu giọng hoặc preset đã thay đổi. Tạo lượt mới để dùng nội dung mới."
                        )
            for source, digest in job["payload"].get("input_hashes", {}).items():
                path = Path(source)
                if (
                    not path.is_file()
                    or hashlib.sha256(path.read_bytes()).hexdigest() != digest
                ):
                    raise OmniTtsError(
                        "File nguồn hoặc mẫu giọng đã đổi. Tạo lượt mới để dùng nội dung mới."
                    )
        return run

"""Upgrade an older CPU supervisor only at a verified paused boundary."""

from __future__ import annotations

import json
import time
from contextlib import contextmanager
from pathlib import Path

import psutil
from filelock import FileLock

from omni_tts_shared.errors import GenerationError

from .cpu_execution import CPU_EXECUTION_PROTOCOL
from .store import TERMINAL

DRAINED_MESSAGE = "Đã tạm dừng cấp đoạn mới cho nhóm CPU"


def _current_protocol(client):
    beat = client.store.state("supervisor", {})
    return (
        beat.get("cpu_execution_protocol") == CPU_EXECUTION_PROTOCOL
        and time.time() - beat.get("heartbeat", 0) < 15
    )


def _stop_at_boundary(client, job_id):
    with (
        FileLock(str(client.directory / "startup.lock"), timeout=10),
        client.store.connect() as db,
    ):
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT * FROM jobs WHERE job_id=?", (job_id,)).fetchone()
        if (
            not row
            or row["cancel_requested"]
            or row["status"] in TERMINAL | {"cancelling"}
        ):
            raise GenerationError(
                "Lượt đã dừng hoặc đang hủy; không nạp lại bộ điều phối."
            )
        if not row["paused"] or (
            row["status"] == "running" and row["message"] != DRAINED_MESSAGE
        ):
            raise GenerationError("Chưa đến điểm dừng CPU an toàn.")
        if (
            row["status"] == "running"
            and db.execute(
                "SELECT 1 FROM state WHERE value!='null' AND (key=? OR key LIKE ?) LIMIT 1",
                (job_id + ":pc-pending", job_id + ":pc-pending:%"),
            ).fetchone()
        ):
            raise GenerationError(
                "Còn đoạn từ xa chưa đối soát; chưa nạp lại bộ điều phối."
            )
        if db.execute(
            "SELECT 1 FROM jobs WHERE job_id!=? AND status IN ('running','cancelling') LIMIT 1",
            (job_id,),
        ).fetchone():
            raise GenerationError(
                "Bộ điều phối đang xử lý lượt khác; giữ nguyên các lượt đang làm."
            )
        beat_row = db.execute(
            "SELECT value FROM state WHERE key='supervisor'"
        ).fetchone()
        beat = json.loads(beat_row[0]) if beat_row else {}
        if not beat.get("pid"):
            return
        try:
            proc = psutil.Process(beat["pid"])
            args = proc.cmdline()
        except psutil.NoSuchProcess:
            return
        if (
            "colin_remote_compute.daemon" not in args
            or "--data-dir" not in args
            or Path(args[args.index("--data-dir") + 1]).resolve()
            != client.directory.resolve()
        ):
            raise GenerationError(
                "Không xác minh được tiến trình điều phối của lượt này."
            )
        children = proc.children(recursive=True)
        proc.terminate()
        proc.wait(timeout=5)
        # The old loop acknowledged active={}, so resident local engine helpers
        # are idle. Synchronization uploads may retry by their content hashes.
        for child in children:
            try:
                child.terminate()
            except psutil.NoSuchProcess:
                pass
        _, alive = psutil.wait_procs(children, timeout=2)
        for child in alive:
            try:
                child.kill()
            except psutil.NoSuchProcess:
                pass


@contextmanager
def compatible_cpu_supervisor(client, job_id, *, timeout=45):
    client.ensure_daemon()
    # A newly starting supervisor publishes its heartbeat after taking its lock.
    deadline = time.monotonic() + 2
    while (
        not client.store.state("supervisor", {}).get("pid")
        and time.monotonic() < deadline
    ):
        time.sleep(0.1)
    if _current_protocol(client):
        yield
        return
    paused_by_us, stopped, control_revision = False, False, 0
    try:
        with client.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            original = db.execute(
                "SELECT paused,status,cancel_requested FROM jobs WHERE job_id=?",
                (job_id,),
            ).fetchone()
            if (
                original is None
                or original["status"] in TERMINAL | {"cancelling"}
                or original["cancel_requested"]
            ):
                raise GenerationError("Lượt đã dừng hoặc đang hủy; chưa đổi máy CPU.")
            counter = db.execute(
                "SELECT value FROM state WHERE key=?", (job_id + ":control-revision",)
            ).fetchone()
            control_revision = json.loads(counter[0]) if counter else 0
            paused_by_us = not original["paused"]
            db.execute(
                "UPDATE jobs SET paused=1 WHERE job_id=? AND status NOT IN ('succeeded','failed','cancelled','cancelling') AND cancel_requested=0",
                (job_id,),
            )
        if original["status"] == "running":
            client.store.update(
                job_id,
                message="Đang chờ các đoạn đã giao hoàn tất để đổi máy CPU.",
                log_message=False,
            )
        deadline = time.monotonic() + timeout
        while True:
            current = client.store.get(job_id)
            if (
                current["status"] in TERMINAL | {"cancelling"}
                or current["cancel_requested"]
            ):
                raise GenerationError("Lượt đã dừng hoặc đang hủy; chưa đổi máy CPU.")
            drained = current["status"] != "running" or (
                current["paused"]
                and current["message"] == DRAINED_MESSAGE
                and not client.store.pending_pc_units(job_id)
            )
            if drained:
                break
            if time.monotonic() >= deadline:
                raise GenerationError(
                    "Các đoạn đang làm chưa xong; lượt được giữ nguyên. Thử đổi máy lại sau khi hoàn tất đoạn hiện tại."
                )
            time.sleep(0.2)
        _stop_at_boundary(client, job_id)
        stopped = True
        yield
    finally:
        if paused_by_us:
            with client.store.connect() as db:
                db.execute("BEGIN IMMEDIATE")
                row = db.execute(
                    "SELECT value FROM state WHERE key=?",
                    (job_id + ":control-revision",),
                ).fetchone()
                current_revision = json.loads(row[0]) if row else 0
                if current_revision == control_revision:
                    db.execute(
                        "UPDATE jobs SET paused=0 WHERE job_id=? AND status NOT IN ('succeeded','failed','cancelled','cancelling') AND cancel_requested=0",
                        (job_id,),
                    )
        if stopped:
            client.ensure_daemon()
            deadline = time.monotonic() + 8
            while not _current_protocol(client):
                if time.monotonic() >= deadline:
                    raise GenerationError(
                        "Đã lưu lựa chọn CPU nhưng bộ điều phối mới chưa xác nhận. Tiến độ và checkpoint vẫn được giữ."
                    )
                time.sleep(0.1)

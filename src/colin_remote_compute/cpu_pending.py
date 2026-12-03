"""Reattach previously assigned units before using a different CPU machine."""

from __future__ import annotations

import hashlib
import shutil
import time

from omni_tts_shared.errors import GenerationCancelled, GenerationError

from .broker.models import TERMINAL_REMOTE_JOB_STATUSES, RemoteJobStatus
from .pc_lifecycle import cancel_pending_unit


def reconcile_pending(pool, context, unit, digest, *, timeout=60):
    key = f"{pool.job_id}:pc-pending:{digest}"
    idempotency = pool.store.state(key)
    if not idempotency:
        return None
    if pool.broker is None:
        raise GenerationError(
            "Cần broker ban đầu để đối soát đoạn đã giao trước khi đổi CPU."
        )
    try:
        job = pool.broker.get_job_by_idempotency(idempotency)
    except GenerationError as error:
        if "HTTP 404:" not in str(error):
            raise
        pool.store.set_state(key, None)
        return None
    deadline = time.monotonic() + timeout
    while job.status not in TERMINAL_REMOTE_JOB_STATUSES:
        try:
            context.check(unit.cancel_event)
        except GenerationCancelled:
            cancel_pending_unit(pool.store, pool.broker, key)
            raise
        if time.monotonic() >= deadline:
            raise GenerationError(
                "Đang giữ đoạn trên máy đã nhận trước đó. Chờ máy trả kết quả rồi bấm Tiếp tục; không chạy trùng đoạn."
            )
        time.sleep(0.5)
        job = pool.broker.get_job(job.job_id)
    if job.status != RemoteJobStatus.SUCCEEDED:
        pool.store.set_state(key, None)
        attempt_key = f"{pool.job_id}:attempt:{digest}"
        pool.store.set_state(attempt_key, pool.store.state(attempt_key, 0) + 1)
        return None
    cache, proof = context.cache_paths(unit.request, unit.destination, is_pc=True)[1:]
    pool.broker.download_result(job, cache)
    proof.write_text(hashlib.sha256(cache.read_bytes()).hexdigest())
    shutil.copyfile(cache, unit.destination)
    pool.store.record_cpu_result(
        pool.job_id, digest, job.worker_id, len(unit.request.batch_texts) or 1
    )
    with context.verified_lock:
        pool.store.set_state(
            pool.job_id + ":verified_units", len(list(context.units.glob("*.sha256")))
        )
    pool.store.set_state(key, None)
    return job.worker_id or "CPU đã nhận đoạn trước đó"

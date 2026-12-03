"""Background execution, progress, cancellation and retry for MCP jobs."""

from __future__ import annotations

import json
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import asdict, is_dataclass
from enum import Enum
from pathlib import Path
from threading import Event, Lock
from typing import Any

from omni_tts_core.app_controller import AppController
from omni_tts_core.gpu_safety_preferences import GpuSafetyPreferences
from omni_tts_core.progress import ProgressEvent
from omni_tts_core.ui_presenters.settings_state import GenerationSettings
from omni_tts_shared.errors import GenerationCancelled

from .contracts import FileGenerationInput, TextGenerationInput
from .job_store import TERMINAL_STATUSES, McpJobStore, now_utc


class _SavedFileInput:
    """Internal payload built only from a validated saved attempt, not agent input."""

    def __init__(self, payload):
        self.source_files = FileGenerationInput.validate_sources(
            payload["source_files"]
        )
        self.saved_settings = payload["_saved_settings"]
        self.idempotency_key = payload.get("idempotency_key")

    def to_settings(self, _gpu_preferences=None):
        settings = GenerationSettings.from_snapshot(self.saved_settings)
        settings.to_request("Nội dung sẽ được đọc từ file nguồn.")
        return settings


class McpJobManager:
    def __init__(
        self,
        controller: AppController,
        store: McpJobStore,
        max_workers: int = 4,
        gpu_preferences: GpuSafetyPreferences | None = None,
        file_runs=None,
    ) -> None:
        self.controller = controller
        self.store = store
        self.gpu_preferences = gpu_preferences or GpuSafetyPreferences()
        self._executor = ThreadPoolExecutor(
            max_workers=max_workers, thread_name_prefix="colin-mcp"
        )
        self._lock = Lock()
        self._cancel_events: dict[str, Event] = {}
        self._futures: dict[str, Future] = {}
        self._file_runs = file_runs

    @property
    def file_runs(self):
        if self._file_runs is None:
            from omni_tts_core.file_queue import FileQueueStore
            from omni_tts_core.file_runs import FileRunService
            from omni_tts_core.generation_history import GenerationHistoryStore

            config = self.store.path.parent
            self._file_runs = FileRunService(
                FileQueueStore(config / "file_queue.sqlite3"),
                GenerationHistoryStore(config / "generation_history.sqlite3"),
            )
        return self._file_runs

    def start_saved_file_run(self, run):
        run = self.file_runs.validate_resume(run.run_id, run.source_path)
        if run.managed_job_id:
            return self.file_runs.client.resume_file_job(run.managed_job_id)
        child = self.file_runs.snapshots.capture(
            run.item_id,
            run.source_path,
            run.settings,
            resumed_from=self.file_runs.snapshots.recovery_root(run.run_id),
        )
        payload = {
            "model_id": run.settings.model_id,
            "source_files": [str(run.source_path)],
            "_saved_settings": run.settings_snapshot,
            "_file_run_id": child,
        }
        try:
            return self._submit("files", payload)
        except Exception:
            self.file_runs.snapshots.update(child, status="failed")
            raise

    @staticmethod
    def _request(kind, payload):
        if kind == "files" and "_saved_settings" in payload:
            return _SavedFileInput(payload)
        return (
            TextGenerationInput.model_validate(payload)
            if kind == "text"
            else FileGenerationInput.model_validate(payload)
        )

    def start_text(self, request: TextGenerationInput) -> dict[str, Any]:
        self._settings_for(request)
        return self._submit("text", request.model_dump(mode="json"))

    def start_files(self, request: FileGenerationInput) -> dict[str, Any]:
        self._settings_for(request)
        return self._submit("files", request.model_dump(mode="json"))

    def _submit(self, kind: str, payload: dict[str, Any]) -> dict[str, Any]:
        from colin_colab_remote.client import (
            ColabClient,
            should_manage,
        )
        from colin_colab_remote.client import (
            public_job as colab_public_job,
        )

        request = self._request(kind, payload)
        settings = self._settings_for(request)
        if should_manage(settings):
            data = {"settings": settings}
            if kind == "text":
                data["text"] = request.text
            else:
                data["tasks"] = [
                    {
                        "item_id": f"mcp-{index}",
                        "source_path": path,
                        "pronunciation": None,
                    }
                    for index, path in enumerate(request.source_files, 1)
                ]
            return colab_public_job(
                ColabClient().submit(kind, data, request.idempotency_key)
            )
        payload = dict(payload)
        if kind == "files" and not payload.get("_file_run_id"):
            payload["_saved_settings"] = settings.to_snapshot()
            payload["_file_run_ids"] = {}
        try:
            if "_file_run_ids" in payload:
                for index, path in enumerate(request.source_files, 1):
                    payload["_file_run_ids"][str(Path(path).resolve())] = (
                        self.file_runs.snapshots.capture(
                            f"mcp-{index}", Path(path), settings
                        )
                    )
            record = self.store.create(kind, payload)
            job_id = record["job_id"]
            cancel_event = Event()
            with self._lock:
                self._cancel_events[job_id] = cancel_event
                future = self._executor.submit(
                    self._run, job_id, kind, payload, cancel_event
                )
                self._futures[job_id] = future
        except Exception:
            self._update_file_runs(payload, "failed")
            if "job_id" in locals():
                self.store.update(
                    job_id,
                    status="failed",
                    message="Không khởi động được tác vụ",
                    finished_at=now_utc(),
                )
                self._forget(job_id)
            raise
        future.add_done_callback(lambda _future: self._forget(job_id))
        return public_job(record)

    def _update_file_runs(self, payload, status):
        ids = list(payload.get("_file_run_ids", {}).values())
        if payload.get("_file_run_id"):
            ids.append(payload["_file_run_id"])
        for run_id in ids:
            if self.file_runs.snapshots.get(run_id)["status"] in {"queued", "running"}:
                self.file_runs.snapshots.update(run_id, status=status)

    def _record_file_event(self, payload, event):
        status = event.status.value
        if status not in {"done", "failed", "cancelled"}:
            return
        run_id = payload.get("_file_run_ids", {}).get(
            str(Path(event.source_path).resolve())
        ) or payload.get("_file_run_id")
        if run_id:
            self.file_runs.snapshots.update(
                run_id, status="succeeded" if status == "done" else status
            )

    def _forget(self, job_id: str) -> None:
        with self._lock:
            self._cancel_events.pop(job_id, None)
            self._futures.pop(job_id, None)

    def _progress(self, job_id: str, event: ProgressEvent) -> None:
        self.store.update(
            job_id, progress=round(event.percent, 2), message=event.message
        )

    def _settings_for(
        self, request: TextGenerationInput | FileGenerationInput
    ) -> GenerationSettings:
        return request.to_settings(self.gpu_preferences.load())

    def _run(
        self,
        job_id: str,
        kind: str,
        payload: dict[str, Any],
        cancel_event: Event,
    ) -> None:
        self.store.update(
            job_id, status="running", message="Đang xử lý", started_at=now_utc()
        )
        try:
            self._update_file_runs(payload, "running")
            if cancel_event.is_set():
                raise GenerationCancelled("Đã hủy trước khi bắt đầu")
            if kind == "text":
                request = TextGenerationInput.model_validate(payload)
                result = self.controller.generate_text(
                    request.text,
                    self._settings_for(request),
                    progress_callback=lambda event: self._progress(job_id, event),
                    cancel_event=cancel_event,
                )
                result_data = _with_rhythm_plan(result.model_dump(mode="json"))
            else:
                request = self._request(kind, payload)
                tasks = [
                    (f"mcp-{index}", Path(path))
                    for index, path in enumerate(request.source_files, 1)
                ]
                outcomes = self.controller.generate_files(
                    tasks,
                    self._settings_for(request),
                    progress_callback=lambda event: self._progress(job_id, event),
                    cancel_event=cancel_event,
                    file_event_callback=lambda event: self._record_file_event(
                        payload, event
                    ),
                )
                result_data = {
                    "files": [_with_rhythm_plan(_jsonable(item)) for item in outcomes]
                }
                for item in outcomes:
                    run_id = payload.get("_file_run_ids", {}).get(
                        str(Path(item.source_path).resolve())
                    ) or payload.get("_file_run_id")
                    if run_id:
                        status = (
                            "succeeded"
                            if item.status.value == "done"
                            else item.status.value
                        )
                        self.file_runs.snapshots.update(run_id, status=status)
                if cancel_event.is_set():
                    raise GenerationCancelled("Đã hủy tác vụ tạo audio.")
                failed = [item for item in outcomes if item.error]
                if failed:
                    self.store.update(
                        job_id,
                        status="failed",
                        message=f"Có {len(failed)} file tạo giọng thất bại",
                        error="; ".join(item.error for item in failed)[:2000],
                        result_json=json.dumps(result_data, ensure_ascii=False),
                        finished_at=now_utc(),
                    )
                    return
            self.store.update(
                job_id,
                status="succeeded",
                progress=100.0,
                message="Hoàn tất",
                result_json=json.dumps(result_data, ensure_ascii=False),
                finished_at=now_utc(),
            )
        except GenerationCancelled as exc:
            self.store.update(
                job_id,
                status="cancelled",
                message=str(exc),
                error=str(exc),
                finished_at=now_utc(),
            )
        except Exception as exc:  # noqa: BLE001 - persist provider failures at the job boundary.
            self.store.update(
                job_id,
                status="failed",
                message="Tạo giọng thất bại",
                error=f"{type(exc).__name__}: {exc}",
                finished_at=now_utc(),
            )
        finally:
            self._update_file_runs(payload, self.store.get(job_id)["status"])

    def get(self, job_id: str) -> dict[str, Any]:
        if job_id.startswith(("colab-", "cpu-job-")):
            from colin_colab_remote.client import (
                ColabClient,
            )
            from colin_colab_remote.client import (
                public_job as colab_public_job,
            )

            client = ColabClient()
            return colab_public_job(client.store.get(job_id), store=client.store)
        return public_job(self.store.get(job_id))

    def list(self, limit: int = 20, status: str | None = None) -> dict[str, Any]:
        items = [public_job(item) for item in self.store.list(limit, status)]
        from colin_colab_remote.client import (
            ColabClient,
        )
        from colin_colab_remote.client import (
            public_job as colab_public_job,
        )

        client = ColabClient()
        items += [colab_public_job(item, store=client.store) for item in client.store.list(limit, status)]
        items = sorted(items, key=lambda item: item["created_at"], reverse=True)[:limit]
        return {"count": len(items), "jobs": items}

    def cancel(self, job_id: str) -> dict[str, Any]:
        if job_id.startswith(("colab-", "cpu-job-")):
            from colin_colab_remote.client import ColabClient

            return ColabClient().control(job_id, "cancel")
        record = self.store.get(job_id)
        if record["status"] in TERMINAL_STATUSES:
            return public_job(record)
        with self._lock:
            cancel_event = self._cancel_events.get(job_id)
            future = self._futures.get(job_id)
        if cancel_event is not None:
            cancel_event.set()
        cancelled_before_start = future.cancel() if future is not None else False
        if cancelled_before_start:
            record = self.store.update(
                job_id,
                only_active=True,
                status="cancelled",
                message="Đã hủy trước khi bắt đầu",
                finished_at=now_utc(),
            )
            self._update_file_runs(record["request"], record["status"])
        else:
            record = self.store.update(
                job_id,
                only_active=True,
                status="cancelling",
                message="Đang hủy an toàn...",
            )
        return public_job(record)

    def retry(self, job_id: str) -> dict[str, Any]:
        if job_id.startswith(("colab-", "cpu-job-")):
            from colin_colab_remote.client import ColabClient

            return ColabClient().control(job_id, "resume")
        record = self.store.get(job_id)
        if record["status"] not in TERMINAL_STATUSES:
            raise ValueError("Chỉ có thể thử lại job đã kết thúc")
        if record["kind"] == "text":
            return self.start_text(
                TextGenerationInput.model_validate(record["request"])
            )
        if "_saved_settings" in record["request"]:
            return self._submit(
                "files",
                {
                    "model_id": record["request"]["model_id"],
                    "source_files": record["request"]["source_files"],
                    "_saved_settings": record["request"]["_saved_settings"],
                },
            )
        return self.start_files(FileGenerationInput.model_validate(record["request"]))

    def active_count(self) -> int:
        from colin_colab_remote.client import ColabClient

        remote_count = sum(
            item["status"] not in {"succeeded", "failed", "cancelled", "waiting"}
            for item in ColabClient().store.list(100)
        )
        with self._lock:
            return len(self._futures) + remote_count


def _with_rhythm_plan(data: Any) -> Any:
    """Copy the resolved Nhịp đọc plan from pacing_report.json into the result."""
    if not isinstance(data, dict):
        return data
    nested = data.get("result") if isinstance(data.get("result"), dict) else data
    report = nested.get("pacing_report_path")
    if report:
        try:
            plan = json.loads(Path(report).read_text(encoding="utf-8")).get(
                "rhythm_plan"
            )
        except (OSError, ValueError):
            plan = None
        if plan:
            nested["rhythm_plan"] = plan
    return data


def public_job(record: dict[str, Any]) -> dict[str, Any]:
    payload = record["request"]
    summary: dict[str, Any] = {
        "model_id": payload.get("model_id"),
        "voice": payload.get("voice"),
        "output": payload.get("output"),
    }
    if record["kind"] == "text":
        content = str(payload.get("text") or "")
        summary.update(text_length=len(content), text_preview=content[:120])
    else:
        summary["source_files"] = payload.get("source_files", [])
    return {
        "job_id": record["job_id"],
        "kind": record["kind"],
        "status": record["status"],
        "progress": record["progress"],
        "message": record["message"],
        "error": record["error"],
        "created_at": record["created_at"],
        "updated_at": record["updated_at"],
        "started_at": record["started_at"],
        "finished_at": record["finished_at"],
        "request_summary": summary,
        "result": record["result"],
    }


def _jsonable(value: Any) -> Any:
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    if is_dataclass(value):
        return {key: _jsonable(item) for key, item in asdict(value).items()}
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    return value

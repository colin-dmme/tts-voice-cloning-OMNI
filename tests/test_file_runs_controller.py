from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from omni_tts_core.app_controller import FileGenerationEvent
from omni_tts_core.file_queue import FileQueuePronunciationMode, FileQueueStatus
from omni_tts_shared.errors import OmniTtsError
from omni_tts_ui_qt.pages import queue_controller
from tests.test_file_runs import managed_run

pytest_plugins = ("tests.test_file_runs",)


class Worker:
    def __init__(self, controller, mode, settings, **options):
        self.mode, self.settings, self.options = mode, settings, options
        self.file_event = Mock()
        self.progress_event = Mock()
        self.completed = Mock()
        self.failed = Mock()
        self.cancelled = Mock()
        self.running = False

    def start(self):
        self.running = True

    def isRunning(self):
        return self.running


def controller_for(service, monkeypatch):
    monkeypatch.setattr(queue_controller, "GenerationWorker", Worker)
    return queue_controller.QueueController(
        SimpleNamespace(
            controller=SimpleNamespace(provider_of_model=lambda _: "piper")
        ),
        service.history,
        store=service.snapshots.queue,
        run_service=service,
    )


def test_inline_resume_attaches_to_old_managed_id_and_maps_recreated_queue_row(
    runs, monkeypatch
):
    service, item = runs
    job, saved = managed_run(service, item)
    with service.client.store.connect() as db:
        import json

        payload = service.client.store.get(job["job_id"])["payload"]
        payload["tasks"][0]["item_id"] = "row-before-it-was-deleted"
        db.execute(
            "UPDATE jobs SET payload=? WHERE job_id=?",
            (json.dumps(payload), job["job_id"]),
        )
    controller = controller_for(service, monkeypatch)
    controller.resume(item.item_id, job["job_id"])
    assert controller._worker.mode == "resume_files"
    assert controller._worker.options["managed_job_id"] == job["job_id"]
    assert controller._worker.settings.to_snapshot() == saved.to_snapshot()
    controller._on_file_event(
        FileGenerationEvent(
            "row-before-it-was-deleted",
            item.source_path,
            FileQueueStatus.RUNNING,
            progress_percent=25,
            message="Đang tiếp tục",
        )
    )
    assert service.snapshots.queue.get(item.item_id).progress_percent == 25
    assert len(service.client.store.list()) == 1


def test_inline_resume_rejects_cancelled_attempt_without_launching_worker(
    runs, monkeypatch
):
    service, item = runs
    job, _ = managed_run(service, item, "cancelled")
    controller = controller_for(service, monkeypatch)
    with pytest.raises(OmniTtsError):
        controller.resume(item.item_id, job["job_id"])
    assert controller._worker is None


def test_local_resume_uses_saved_pronunciation_and_persists_recovery_before_start(
    runs, monkeypatch
):
    from omni_tts_core.ui_presenters.settings_state import GenerationSettings

    service, item = runs
    original = GenerationSettings(
        model_id="piper_ngoc_huyen", speed=1.2, pronunciation_enabled=False
    )
    run_id = service.snapshots.capture(item.item_id, item.source_path, original)
    service.snapshots.update(run_id, status="failed")
    service.snapshots.queue.set_pronunciation_binding(
        [item.item_id],
        mode=FileQueuePronunciationMode.PRESET,
        preset_ids=["a-new-studio-preset"],
    )
    controller = controller_for(service, monkeypatch)
    controller.resume(item.item_id, run_id)
    assert controller._worker.settings.speed == 1.2
    task = controller._worker.options["tasks"][0]
    assert task.pronunciation.enabled is False
    new_id = controller._active_run_ids[item.item_id]
    assert service.snapshots.get(new_id)["resumed_from"] == run_id
    assert not service.get(run_id).can_resume


def test_managed_pause_refreshes_inline_controls_and_failure_releases_row(
    runs, monkeypatch
):
    from omni_tts_core.progress import ProgressEvent

    service, item = runs
    job, _ = managed_run(service, item, "running")
    controller = controller_for(service, monkeypatch)
    controller.resume(item.item_id, job["job_id"])
    changes = Mock()
    controller.items_changed.connect(changes)
    controller._on_progress(ProgressEvent("Đang chạy", managed_job_id=job["job_id"]))
    changes.reset_mock()
    service.client.store.control(job["job_id"], "pause")
    controller._on_progress(ProgressEvent("Đã tạm dừng", managed_job_id=job["job_id"]))
    changes.assert_called_once()
    assert controller.saved_runs(item.item_id)[0].status == "paused"
    controller._on_failed("Bộ điều phối chưa nạp bản mới")
    assert service.snapshots.queue.get(item.item_id).status == FileQueueStatus.FAILED


def test_batch_capture_failure_does_not_leave_phantom_active_run(
    runs, monkeypatch, tmp_path
):
    from omni_tts_core.app_controller import FileGenerationTask
    from omni_tts_core.ui_presenters.settings_state import GenerationSettings

    service, item = runs
    controller = controller_for(service, monkeypatch)
    with pytest.raises(FileNotFoundError):
        controller._start_tasks(
            [
                FileGenerationTask(item.item_id, item.source_path),
                FileGenerationTask("missing", tmp_path / "missing.txt"),
            ],
            GenerationSettings(),
        )
    assert not controller._active_run_ids
    assert service.list(item.source_path)[0].status == "failed"

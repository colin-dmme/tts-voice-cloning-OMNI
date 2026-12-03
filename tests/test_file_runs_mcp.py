import asyncio
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from colin_remote_compute.client import ColabClient
from colin_studio_tts_mcp.job_manager import McpJobManager
from colin_studio_tts_mcp.job_store import McpJobStore
from omni_tts_core.app_controller import FileGenerationOutcome
from omni_tts_core.file_queue import FileQueueStatus, FileQueueStore
from omni_tts_core.file_runs import FileRunService
from omni_tts_core.generation_history import GenerationHistoryStore
from omni_tts_core.ui_presenters.settings_state import GenerationSettings


@pytest.fixture
def runs(tmp_path):
    source = tmp_path / "book.txt"
    source.write_text("Nội dung.", encoding="utf-8")
    queue = FileQueueStore(tmp_path / "queue.sqlite3")
    item, _ = queue.add(source, 9, 1)
    client = ColabClient(tmp_path / "managed")
    client.ensure_daemon = Mock()
    service = FileRunService(
        queue, GenerationHistoryStore(tmp_path / "history.sqlite3"), client
    )
    return service, item


def test_protocol_list_get_resume_keeps_original_managed_payload(runs):
    from mcp import Client

    from colin_studio_tts_mcp import server

    service, item = runs
    settings = GenerationSettings(
        model_id="piper_ngoc_huyen", speed=1.3, max_chunk_chars=296
    )
    job = service.client.store.create(
        "files",
        {
            "settings": settings.to_snapshot(),
            "tasks": [{"item_id": item.item_id, "source_path": str(item.source_path)}],
            "remote_target": {"kind": "cpu_pool", "profiles": [], "limit": 4},
        },
    )
    service.client.store.update(job["job_id"], status="waiting")
    service.client.submit = Mock(side_effect=AssertionError("no new submission"))

    async def exercise():
        async with Client(server.mcp) as client:
            listed = (
                await client.call_tool(
                    "list_file_runs", {"source_file": str(item.source_path)}
                )
            ).structured_content
            assert listed["count"] == 1
            run_id = listed["runs"][0]["run_id"]
            detail = (
                await client.call_tool("get_file_run", {"run_id": run_id})
            ).structured_content
            assert detail["settings_snapshot"]["speed"] == 1.3
            assert detail["settings_snapshot"]["max_chunk_chars"] == 296
            resumed = (
                await client.call_tool("resume_file_run", {"run_id": run_id})
            ).structured_content
            assert resumed["job_id"] == job["job_id"]
            assert resumed["status"] == "queued"

    with patch.object(server, "runtime", SimpleNamespace(file_runs=service)):
        asyncio.run(exercise())
    assert len(service.client.store.list()) == 1
    assert (
        service.client.store.get(job["job_id"])["payload"]["settings"]
        == settings.to_snapshot()
    )


def test_local_mcp_recovery_uses_snapshot_and_blocks_second_active_attempt(
    runs, tmp_path
):
    from threading import Event

    from omni_tts_shared.errors import OmniTtsError

    service, item = runs
    original = GenerationSettings(
        model_id="piper_ngoc_huyen", speed=1.25, max_chunk_chars=296
    )
    run_id = service.snapshots.capture(item.item_id, item.source_path, original)
    service.snapshots.update(run_id, status="failed")
    entered, release, received = Event(), Event(), []

    class Controller:
        def generate_files(self, tasks, settings, **kwargs):
            received.append(settings.to_snapshot())
            entered.set()
            assert release.wait(5)
            return [
                FileGenerationOutcome(
                    tasks[0][0], Path(tasks[0][1]), FileQueueStatus.DONE, None
                )
            ]

    manager = McpJobManager(
        Controller(), McpJobStore(tmp_path / "mcp.sqlite3"), file_runs=service
    )
    try:
        result = manager.start_saved_file_run(service.get(run_id))
        assert entered.wait(5)
        with pytest.raises(OmniTtsError, match="trùng"):
            manager.start_saved_file_run(service.get(run_id))
        release.set()
        deadline = time.monotonic() + 5
        while (
            manager.store.get(result["job_id"])["status"] not in {"succeeded", "failed"}
            and time.monotonic() < deadline
        ):
            time.sleep(0.01)
        assert manager.store.get(result["job_id"])["status"] == "succeeded"
        assert received == [original.to_snapshot()]
    finally:
        release.set()
        manager._executor.shutdown(wait=True)


def test_standard_local_submission_is_saved_and_pending_cancel_releases_capture(
    runs, tmp_path
):
    from concurrent.futures import Future
    from threading import Thread

    from colin_studio_tts_mcp.contracts import FileGenerationInput

    service, item = runs
    manager = McpJobManager(
        object(), McpJobStore(tmp_path / "mcp.sqlite3"), file_runs=service
    )
    manager._executor.shutdown(wait=True)
    future = Future()
    manager._executor = SimpleNamespace(submit=lambda *_: future)
    result = manager.start_files(
        FileGenerationInput(
            model_id="piper_ngoc_huyen",
            source_files=[str(item.source_path)],
            generation={"speed": 1.25},
        )
    )
    run = service.list(item.source_path)[0]
    assert run.settings.speed == 1.25 and run.status == "queued"
    finished = []
    thread = Thread(
        target=lambda: finished.append(manager.cancel(result["job_id"])), daemon=True
    )
    thread.start()
    thread.join(3)
    assert not thread.is_alive(), (
        "Future callback must not deadlock on the manager lock"
    )
    assert finished[0]["status"] == "cancelled"
    assert service.get(run.run_id).status == "cancelled"


def test_cancel_completion_race_does_not_overwrite_success(runs, tmp_path):
    service, _ = runs
    store = McpJobStore(tmp_path / "mcp.sqlite3")
    manager = McpJobManager(object(), store, file_runs=service)
    record = store.create("text", {"text": "Nội dung", "model_id": "demo"})
    job_id = record["job_id"]

    class CompletingFuture:
        def cancel(self):
            store.update(job_id, status="succeeded")
            return False

    manager._futures[job_id] = CompletingFuture()
    try:
        assert manager.cancel(job_id)["status"] == "succeeded"
    finally:
        manager._executor.shutdown(wait=True)


def test_completed_file_survives_cancellation_of_later_file(runs, tmp_path):
    from colin_studio_tts_mcp.contracts import FileGenerationInput
    from omni_tts_core.app_controller import FileGenerationEvent
    from omni_tts_shared.errors import GenerationCancelled

    service, item = runs
    second = tmp_path / "second.txt"
    second.write_text("File thứ hai", encoding="utf-8")

    class Controller:
        def generate_files(self, tasks, settings, *, file_event_callback, **kwargs):
            file_event_callback(
                FileGenerationEvent(
                    tasks[0][0], Path(tasks[0][1]), FileQueueStatus.DONE
                )
            )
            raise GenerationCancelled("Đã hủy khi đang làm file hai")

    manager = McpJobManager(
        Controller(), McpJobStore(tmp_path / "mcp.sqlite3"), file_runs=service
    )
    result = manager.start_files(
        FileGenerationInput(
            model_id="piper_ngoc_huyen",
            source_files=[str(item.source_path), str(second)],
        )
    )
    manager._executor.shutdown(wait=True)
    assert manager.store.get(result["job_id"])["status"] == "cancelled"
    assert service.list(item.source_path)[0].status == "succeeded"
    assert service.list(second)[0].status == "cancelled"

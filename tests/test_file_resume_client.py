from unittest.mock import Mock

import pytest

from colin_remote_compute.client import ColabClient
from omni_tts_core.ui_presenters.settings_state import GenerationSettings
from omni_tts_shared.errors import GenerationError


@pytest.fixture
def client(tmp_path):
    instance = ColabClient(tmp_path)
    instance.ensure_daemon = Mock()
    return instance


def make_job(client, status="waiting"):
    settings = GenerationSettings(speed=1.3).to_snapshot()
    job = client.store.create(
        "files",
        {
            "settings": settings,
            "tasks": [],
            "remote_target": {"kind": "cpu_pool", "profiles": [], "limit": 4},
        },
    )
    client.store.update(job["job_id"], status=status)
    return job


def test_resume_files_keeps_same_id_payload_and_does_not_submit_again(client):
    job = make_job(client)
    original = client.store.get(job["job_id"])["payload"]
    client.submit = Mock(side_effect=AssertionError("must not create a new job"))
    client.wait = Mock(return_value={"files": []})
    client.resume_files(job["job_id"])
    client.resume_files(job["job_id"])
    assert len(client.store.list()) == 1
    assert client.store.get(job["job_id"])["payload"] == original
    assert client.store.get(job["job_id"])["status"] == "queued"


def test_resume_watches_only_new_file_events(client):
    job = make_job(client)
    client.store.add_file_event(job["job_id"], {"old": "failure"})
    client.wait = Mock(return_value={"files": []})
    client.resume_files(job["job_id"])
    assert client.wait.call_args.kwargs["file_event_after"] > 0


@pytest.mark.parametrize("status", ["cancelled", "cancelling", "failed", "succeeded"])
def test_resume_rejects_terminal_or_cancelling_before_starting_daemon(client, status):
    job = make_job(client, status)
    with pytest.raises(GenerationError):
        client.resume_file_job(job["job_id"])
    client.ensure_daemon.assert_not_called()


def test_resume_epub_skip_rejects_old_background_filter(client):
    settings = GenerationSettings(
        epub_options={"content": {"han_mode": "skip"}}
    ).to_snapshot()
    job = client.store.create(
        "files",
        {
            "settings": settings,
            "tasks": [{"source_path": "C:/book.epub"}],
            "remote_target": {"kind": "cpu_pool", "profiles": [], "limit": 4},
        },
    )
    client.store.update(job["job_id"], status="waiting")
    with pytest.raises(GenerationError, match="bộ lọc EPUB cũ"):
        client.resume_file_job(job["job_id"])
    assert client.store.get(job["job_id"])["status"] == "waiting"


def test_existing_control_resume_uses_same_file_validation(client):
    job = make_job(client, "cancelled")
    with pytest.raises(GenerationError):
        client.control(job["job_id"], "resume")
    client.ensure_daemon.assert_not_called()


def test_resume_rejects_changed_pronunciation_snapshot_before_daemon(client):
    job = client.store.create(
        "files",
        {
            "settings": GenerationSettings().to_snapshot(),
            "tasks": [],
            "pronunciation_snapshot": {"removed-preset": {"revision": 1}},
        },
    )
    client.store.update(job["job_id"], status="waiting")
    with pytest.raises(Exception, match="Preset cách đọc đã thay đổi"):
        client.resume_file_job(job["job_id"])
    client.ensure_daemon.assert_not_called()

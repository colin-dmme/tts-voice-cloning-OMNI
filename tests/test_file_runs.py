import json
from pathlib import Path

import pytest

from colin_remote_compute.client import ColabClient
from omni_tts_core.file_queue import FileQueueStore
from omni_tts_core.file_runs import FileRunService, FileRunStore
from omni_tts_core.generation_history import GenerationHistoryStore
from omni_tts_core.ui_presenters.settings_state import GenerationSettings
from omni_tts_shared.errors import OmniTtsError


@pytest.fixture
def runs(tmp_path):
    queue = FileQueueStore(tmp_path / "queue.sqlite3")
    source = tmp_path / "book.txt"
    source.write_text("Nội dung.", encoding="utf-8")
    item, _ = queue.add(source, 9, 1)
    client = ColabClient(tmp_path / "managed")
    service = FileRunService(
        queue, GenerationHistoryStore(tmp_path / "history.sqlite3"), client
    )
    return service, item


def managed_run(service, item, status="waiting", paused=False):
    settings = GenerationSettings(
        model_id="piper_ngoc_huyen",
        speed=1.2,
        max_chunk_chars=296,
        runtime_target="remote",
        remote_execution_kind="cpu_pool",
        output_srt=True,
        srt_granularity="syllable",
    )
    job = service.client.store.create(
        "files",
        {
            "settings": settings.to_snapshot(),
            "tasks": [
                {
                    "item_id": item.item_id,
                    "source_path": str(item.source_path),
                    "pronunciation": None,
                }
            ],
            "remote_target": {"kind": "cpu_pool"},
        },
    )
    service.client.store.update(job["job_id"], status=status)
    if paused:
        service.client.store.control(job["job_id"], "pause")
    return job, settings


def test_legacy_managed_file_run_exposes_original_settings(runs):
    service, item = runs
    job, original = managed_run(service, item)
    selected = service.list(item.source_path)[0]
    assert selected.run_id == job["job_id"]
    assert selected.settings.to_snapshot() == original.to_snapshot()
    assert selected.can_resume
    assert service.validate_resume(selected.run_id).managed_job_id == job["job_id"]


@pytest.mark.parametrize("status", ["cancelled", "cancelling", "failed", "succeeded"])
def test_terminal_or_cancelling_managed_run_is_not_revived(runs, status):
    service, item = runs
    job, _ = managed_run(service, item, status)
    selected = service.get(job["job_id"])
    assert not selected.can_resume
    with pytest.raises(OmniTtsError):
        service.validate_resume(selected.run_id)


def test_snapshot_is_immutable_and_survives_reopen(runs):
    service, item = runs
    settings = GenerationSettings(model_id="piper_ngoc_huyen", speed=1.2)
    run_id = service.snapshots.capture(item.item_id, item.source_path, settings)
    service.snapshots.update(run_id, status="failed")
    settings.speed = 0.7
    reopened = FileRunStore(service.snapshots.queue)
    assert json.loads(reopened.get(run_id)["settings_json"])["speed"] == 1.2
    assert service.get(run_id).settings.speed == 1.2
    assert service.get(run_id).can_resume


def test_fixed_voice_changed_or_missing_blocks_resume(runs, monkeypatch, tmp_path):
    from dataclasses import replace
    from types import SimpleNamespace

    from omni_tts_core import file_runs
    from omni_tts_core.model_registry import ModelRegistry

    service, item = runs
    settings = GenerationSettings(model_id="zerotts_202m_official", speaker_id="maichi")
    spec = replace(ModelRegistry().get(settings.model_id), local_path=tmp_path)
    monkeypatch.setattr(file_runs, "_voice_registry", lambda: SimpleNamespace(get=lambda _: spec))
    voice = tmp_path / "voices/maichi/voice.npz"
    voice.parent.mkdir(parents=True)
    voice.write_bytes(b"original")
    run_id = service.snapshots.capture(item.item_id, item.source_path, settings)
    service.snapshots.update(run_id, status="failed")
    settings.speaker_id = "giahuy"
    assert service.validate_resume(run_id).settings.speaker_id == "maichi"
    voice.write_bytes(b"modified")
    with pytest.raises(OmniTtsError, match="phiên bản giọng"):
        service.validate_resume(run_id)
    voice.unlink()
    with pytest.raises(OmniTtsError, match="phiên bản giọng"):
        service.validate_resume(run_id)
    voice.write_bytes(b"original")
    assert service.validate_resume(run_id).can_resume
    # 0.6.9 snapshots have only source/profile/preset hashes.
    with service.snapshots.queue._connect() as db:
        saved = json.loads(service.snapshots.get(run_id)["input_identity_json"])
        assert saved.pop("fixed_voice")["voice"] == "maichi"
        db.execute("UPDATE file_runs SET input_identity_json=? WHERE run_id=?",
                   (json.dumps(saved), run_id))
    assert service.validate_resume(run_id).settings.speaker_id == "maichi"
    item.source_path.write_text("Đã sửa.", encoding="utf-8")
    with pytest.raises(OmniTtsError, match="[Nn]guồn"):
        service.validate_resume(run_id)


def test_remote_run_does_not_depend_on_local_fixed_voice(runs):
    from omni_tts_core.file_runs import input_identity
    _, item = runs
    settings = GenerationSettings(model_id="vieneu_v3_turbo", speaker_id="Minh Quân",
                                  runtime_target="remote", remote_execution_kind="cpu_pool")
    assert "fixed_voice" not in input_identity(item.source_path, settings)


def test_dead_owner_recovers_local_run_and_source_change_blocks_it(runs):
    service, item = runs
    run_id = service.snapshots.capture(
        item.item_id, item.source_path, GenerationSettings()
    )
    with service.snapshots.queue._connect() as db:
        db.execute("UPDATE file_runs SET owner_started=0 WHERE run_id=?", (run_id,))
    assert service.get(run_id).status == "interrupted"
    assert service.get(run_id).can_resume
    item.source_path.write_text("Nguồn đã đổi.", encoding="utf-8")
    assert not service.get(run_id).can_resume


def test_managed_link_does_not_duplicate_the_same_run(runs):
    service, item = runs
    job, settings = managed_run(service, item)
    run_id = service.snapshots.capture(item.item_id, item.source_path, settings)
    service.snapshots.update(run_id, managed_job_id=job["job_id"])
    listed = service.list(item.source_path)
    assert len(listed) == 1 and listed[0].run_id == run_id
    assert service.get(run_id).managed_job_id == job["job_id"]


def test_selected_run_cannot_cross_to_another_file(runs, tmp_path):
    service, item = runs
    job, _ = managed_run(service, item)
    with pytest.raises(OmniTtsError, match="không chứa"):
        service.get(job["job_id"], tmp_path / "other.txt")


def test_remote_capture_recovers_link_even_before_first_progress_event(runs):
    service, item = runs
    settings = GenerationSettings(
        runtime_target="remote", remote_execution_kind="cpu_pool"
    )
    capture = service.snapshots.capture(
        item.item_id, item.source_path, settings, request_key="stable-before-send"
    )
    payload = {
        "settings": settings.to_snapshot(),
        "tasks": [
            {
                "item_id": item.item_id,
                "source_path": str(item.source_path),
                "pronunciation": None,
            }
        ],
        "remote_target": {"kind": "cpu_pool"},
    }
    job = service.client.store.create("files", payload, "stable-before-send")
    service.client.store.update(job["job_id"], status="waiting")
    assert service.get(capture).managed_job_id == job["job_id"]
    assert len(service.list(item.source_path)) == 1


def test_unsent_remote_capture_cannot_be_replayed_as_local(runs):
    service, item = runs
    capture = service.snapshots.capture(
        item.item_id,
        item.source_path,
        GenerationSettings(runtime_target="remote", remote_execution_kind="cpu_pool"),
    )
    with service.snapshots.queue._connect() as db:
        db.execute("UPDATE file_runs SET owner_started=0 WHERE run_id=?", (capture,))
    assert not service.get(capture).can_resume


def test_unmanaged_remote_endpoint_can_recover_with_its_original_settings(runs):
    service, item = runs
    settings = GenerationSettings(
        model_id="higgs_tts3_remote",
        runtime_target="remote",
        remote_base_url="https://example.test/tts",
    )
    run_id = service.snapshots.capture(item.item_id, item.source_path, settings)
    service.snapshots.update(run_id, status="failed")
    assert (
        service.validate_resume(run_id).settings.remote_base_url
        == settings.remote_base_url
    )


def test_history_only_restores_settings_and_cannot_bypass_managed_recovery(runs):
    from omni_tts_core.generation_history import HistoryStatus

    service, item = runs
    _, settings = managed_run(service, item, "failed")
    entry = service.history.record(
        mode="file",
        source_label="book",
        source_path=item.source_path,
        char_count=9,
        model_id=settings.model_id,
        provider_id="piper",
        status=HistoryStatus.FAILED,
        settings_snapshot=settings.to_snapshot(),
    )
    assert not service.get("history-" + entry.history_id).can_resume


def test_changed_reference_and_parallel_recovery_are_rejected(runs, tmp_path):
    service, item = runs
    sample = tmp_path / "reference.wav"
    sample.write_bytes(b"original voice")
    settings = GenerationSettings(reference_audio_path=sample)
    parent = service.snapshots.capture(item.item_id, item.source_path, settings)
    service.snapshots.update(parent, status="failed")
    sample.write_bytes(b"changed voice")
    with pytest.raises(OmniTtsError, match="mẫu giọng"):
        service.validate_resume(parent)
    sample.write_bytes(b"original voice")
    child = service.snapshots.capture(
        item.item_id, item.source_path, settings, resumed_from=parent
    )
    other_store = FileRunStore(service.snapshots.queue)
    with pytest.raises(OmniTtsError, match="trùng"):
        other_store.capture(
            item.item_id, item.source_path, settings, resumed_from=parent
        )
    assert not service.get(parent).can_resume
    service.snapshots.update(child, status="failed")
    assert service.get(parent).can_resume


def test_mcp_public_settings_redact_access_bearing_values(runs):
    service, item = runs
    settings = GenerationSettings(
        remote_base_url="https://demo:password@example.test/tts?access_token=example"
    )
    run_id = service.snapshots.capture(item.item_id, item.source_path, settings)
    public = service.get(run_id).public()
    assert public["settings_snapshot"]["remote_base_url"] == "https://example.test/tts"
    assert service.get(run_id).settings.remote_base_url == settings.remote_base_url
    assert public["redacted_fields"] == ["remote_base_url"]


def test_deleted_managed_job_keeps_settings_visible_but_cannot_resume(runs):
    service, item = runs
    job, settings = managed_run(service, item)
    run_id = service.snapshots.capture(item.item_id, item.source_path, settings)
    service.snapshots.update(run_id, managed_job_id=job["job_id"])
    with service.client.store.connect() as db:
        db.execute("DELETE FROM jobs WHERE job_id=?", (job["job_id"],))
    run = service.list(item.source_path)[0]
    assert run.run_id == run_id and run.settings.speed == settings.speed
    assert not run.can_resume and "bị xóa" in run.reason


def test_history_duplicate_does_not_hide_resumable_managed_run(runs):
    from omni_tts_core.generation_history import HistoryStatus

    service, item = runs
    job, settings = managed_run(service, item)
    service.history.record(
        mode="file",
        source_label="book",
        source_path=item.source_path,
        char_count=9,
        model_id=settings.model_id,
        provider_id="piper",
        status=HistoryStatus.FAILED,
        settings_snapshot=settings.to_snapshot(),
    )
    assert [run.run_id for run in service.list(item.source_path)] == [job["job_id"]]


def test_raw_managed_id_validates_captured_preset_identity(runs, monkeypatch):
    from omni_tts_core import file_runs

    service, item = runs
    job, settings = managed_run(service, item)
    run_id = service.snapshots.capture(item.item_id, item.source_path, settings)
    service.snapshots.update(run_id, managed_job_id=job["job_id"])
    monkeypatch.setattr(
        file_runs, "input_identity", lambda *_: {"changed_preset": True}
    )
    with pytest.raises(OmniTtsError, match="preset"):
        service.validate_resume(job["job_id"])


def test_browse_only_decodes_history_for_selected_source(runs, monkeypatch):
    from omni_tts_core.generation_history import HistoryStatus

    service, item = runs
    settings = GenerationSettings().to_snapshot()
    for index in range(40):
        service.history.record(
            mode="file",
            source_label="Unrelated cloud book",
            source_path=Path(f"H:/other-{index}.epub"),
            char_count=10,
            model_id="piper",
            provider_id="piper",
            status=HistoryStatus.FAILED,
            settings_snapshot=settings,
        )
    entry = service.history.record(
        mode="file",
        source_label="Selected",
        source_path=item.source_path,
        char_count=10,
        model_id="piper",
        provider_id="piper",
        status=HistoryStatus.FAILED,
        settings_snapshot=settings,
    )
    original = service.history._row_to_entry
    decoded = []

    def decode(row):
        decoded.append(row["history_id"])
        return original(row)

    monkeypatch.setattr(service.history, "_row_to_entry", decode)
    found = service.list(item.source_path)
    assert [run.run_id for run in found] == ["history-" + entry.history_id]
    assert decoded == [entry.history_id]


def test_history_lookup_preserves_unicode_case_and_dot_segment_aliases(runs, tmp_path):
    from omni_tts_core.generation_history import HistoryStatus

    service, _ = runs
    source = tmp_path / "ĐẶC.txt"
    source.write_text("Nội dung", encoding="utf-8")
    entry = service.history.record(
        mode="file",
        source_label="Book",
        source_path=source,
        char_count=10,
        model_id="piper",
        provider_id="piper",
        status=HistoryStatus.FAILED,
        settings_snapshot=GenerationSettings().to_snapshot(),
    )
    (tmp_path / "sub").mkdir()
    aliases = [source, tmp_path / "sub" / ".." / source.name]
    if __import__("os").name == "nt":
        aliases.append(source.with_name(source.name.lower()))
    for alias in aliases:
        assert [run.run_id for run in service.list(alias)] == [
            "history-" + entry.history_id
        ]

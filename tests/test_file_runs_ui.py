import os
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from omni_tts_core.file_runs import SavedFileRun
from omni_tts_core.ui_presenters.settings_state import GenerationSettings


@pytest.fixture
def app():
    from PySide6.QtGui import QFontDatabase
    from PySide6.QtWidgets import QApplication

    instance = QApplication.instance() or QApplication([])
    font_path = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts/segoeui.ttf"
    if not QFontDatabase.families() and font_path.is_file():
        QFontDatabase.addApplicationFont(str(font_path))
    yield instance
    instance.processEvents()


def saved_run(run_id="cpu-job-test", **updates):
    settings = GenerationSettings(
        model_id="piper_ngoc_huyen",
        speed=1.2,
        max_chunk_chars=296,
        output_srt=True,
        srt_granularity="syllable",
        epub_options={"content": {"han_mode": "keep"}},
    )
    base = SavedFileRun(
        run_id,
        Path("C:/book.epub"),
        settings.to_snapshot(),
        "waiting",
        "2026-12-03T10:00:00+00:00",
        "managed",
        managed_job_id=run_id,
        can_resume=True,
    )
    return replace(base, **updates)


def test_selection_emits_old_settings_and_refresh_does_not_reset_it(app):
    from omni_tts_ui_qt.widgets.file_runs import FileRunsWidget

    widget = FileRunsWidget()
    events, resumes = [], []
    widget.settings_selected.connect(events.append)
    widget.resume_requested.connect(resumes.append)
    first, second = (
        saved_run(),
        saved_run(
            "cpu-job-other",
            settings_snapshot=GenerationSettings(speed=0.8).to_snapshot(),
        ),
    )
    widget.set_runs("file-one", [first, second])
    assert events[-1].settings.speed == 1.2
    widget.runs.setCurrentIndex(1)
    assert events[-1].settings.speed == 0.8
    widget.set_runs("file-one", [first, second])
    assert widget.selected_run.run_id == second.run_id and len(events) == 2
    widget.resume_button.click()
    assert resumes == [second]
    widget.close()


def test_hidden_file_queue_does_not_replace_text_settings(app):
    from omni_tts_ui_qt.pages.studio_page import StudioPage

    panel = Mock()
    owner = SimpleNamespace(
        tabs=SimpleNamespace(currentIndex=lambda: 0),
        settings_panel=panel,
        _queue_settings_loading=False,
    )
    StudioPage._show_saved_queue_settings(owner, saved_run())
    panel.load_preferences.assert_not_called()


def test_cancelled_run_disables_resume_and_paused_current_run_can_continue(app):
    from omni_tts_ui_qt.widgets.file_runs import FileRunsWidget

    widget = FileRunsWidget()
    cancelled = saved_run(status="cancelled", can_resume=False, reason="Lượt đã hủy.")
    widget.set_runs("file-one", [cancelled])
    assert not widget.resume_button.isEnabled()
    assert "hủy" in widget.note.text()
    paused = saved_run(status="paused")
    widget.set_runs("file-one", [paused])
    widget.set_busy(True, paused.managed_job_id)
    assert widget.resume_button.isEnabled()
    widget.set_busy(True, "another-job")
    assert not widget.resume_button.isEnabled()
    widget.close()


def test_cpu_button_follows_active_run_instead_of_cancelled_selection(app):
    from omni_tts_ui_qt.widgets.file_runs import FileRunsWidget

    widget = FileRunsWidget()
    cancelled = saved_run(status="cancelled", can_resume=False)
    active = saved_run(
        "cpu-job-active", status="running", execution={"kind": "cpu_pool"}
    )
    widget.set_runs("file", [cancelled, active])
    assert not widget.cpu_button.isEnabled()
    widget.set_busy(True, active.managed_job_id)
    assert widget.selected_run.run_id == active.run_id
    assert widget.cpu_button.isEnabled()
    widget.runs.setCurrentIndex(0)
    widget.set_runs("file", [cancelled, active])
    widget.set_busy(True, active.managed_job_id)
    assert widget.selected_run.run_id == cancelled.run_id
    assert not widget.cpu_button.isEnabled()
    widget.close()


def test_cpu_dialog_local_only_preserves_voice_and_global_defaults(
    app, tmp_path, monkeypatch
):
    from colin_remote_compute.broker.models import WorkerProfile
    from colin_remote_compute.broker.profiles import WorkerProfileStore
    from colin_remote_compute.ui import cpu_execution_dialog

    store = WorkerProfileStore(tmp_path / "machines.json")
    store.upsert(
        WorkerProfile(
            profile_id="pc-one",
            worker_id="pc-one",
            label="Máy đã ghép",
            broker_url="http://127.0.0.1:1",
        )
    )
    monkeypatch.setattr(cpu_execution_dialog, "profile_store", lambda: store)
    before = store.path.read_bytes()
    client = SimpleNamespace(
        cpu_execution=lambda _: {
            "worker_profile_ids": ["pc-one"],
            "include_local": False,
            "max_workers": 4,
            "revision": 3,
        }
    )
    dialog = cpu_execution_dialog.CpuExecutionDialog(client, "cpu-job-demo")
    dialog.select_local_only()
    selected = dialog.selection()
    assert selected.worker_profile_ids == [] and selected.include_local
    assert selected.max_workers == 1 and selected.expected_revision == 3
    assert store.path.read_bytes() == before
    dialog.close()


def test_selected_snapshot_is_applied_to_real_settings_panel_without_changing_defaults(
    app, tmp_path
):
    from omni_tts_core.app_controller import AppController
    from omni_tts_ui_qt.context import AppContext
    from omni_tts_ui_qt.pages.settings_panel import SettingsPanel
    from omni_tts_ui_qt.pages.studio_page import StudioPage
    from omni_tts_ui_qt.preferences import QtPreferences
    from omni_tts_ui_qt.widgets.file_runs import FileRunsWidget

    preferences = QtPreferences(tmp_path / "qt.json")
    panel = SettingsPanel(
        AppContext(
            controller=AppController(),
            preferences=preferences,
            probe=Mock(),
            safety_gate=Mock(),
            log=Mock(),
            set_worker_status=Mock(),
            show_page=Mock(),
            register_settings_provider=Mock(),
        )
    )
    panel.load_preferences({"model_id": "piper_ngoc_huyen", "speed": 1.0})
    original = panel.current_settings().to_snapshot()
    widget = FileRunsWidget()
    owner = SimpleNamespace(
        settings_panel=panel,
        queue_runs=widget,
        _queue_settings_loading=False,
        _queue_new_settings=None,
    )
    widget.settings_selected.connect(
        lambda run: StudioPage._show_saved_queue_settings(owner, run)
    )
    run = saved_run()
    widget.set_runs("file-one", [run])
    assert panel.current_settings().speed == 1.2
    assert panel.current_settings().max_chunk_chars == 296
    assert panel.current_settings().srt_granularity == "syllable"
    assert panel.current_settings().epub_options["content"]["han_mode"] == "keep"
    assert owner._queue_new_settings == original
    widget.set_runs("", [])
    assert panel.current_settings().to_snapshot() == original
    panel.close()
    widget.close()


def test_full_page_keeps_text_defaults_and_restores_them_after_queue_preview(
    app, tmp_path, monkeypatch
):
    from colin_remote_compute.client import ColabClient
    from omni_tts_core.app_controller import AppController
    from omni_tts_core.file_queue import FileQueueStore
    from omni_tts_core.file_runs import FileRunService
    from omni_tts_core.generation_history import GenerationHistoryStore
    from omni_tts_ui_qt.context import AppContext
    from omni_tts_ui_qt.pages import studio_page
    from omni_tts_ui_qt.preferences import QtPreferences
    from omni_tts_ui_qt.theme import DARK_STYLESHEET

    source = tmp_path / "Truyện đang đọc.txt"
    source.write_text("Nội dung đã lưu", encoding="utf-8")
    queue = FileQueueStore(tmp_path / "queue.sqlite3")
    item, _ = queue.add(source, 15, 1)
    history = GenerationHistoryStore(tmp_path / "history.sqlite3")
    service = FileRunService(queue, history, ColabClient(tmp_path / "managed"))
    original = GenerationSettings(
        model_id="piper_vbee_ngan_ke_chuyen_2",
        speed=1.2,
        max_chunk_chars=296,
        epub_options={"content": {"han_mode": "prefer_vietnamese"}},
    )
    run_id = service.snapshots.capture(item.item_id, source, original)
    service.snapshots.update(run_id, status="failed")
    controller_class = studio_page.QueueController
    monkeypatch.setattr(
        studio_page,
        "QueueController",
        lambda context, history_store, store: controller_class(
            context, history_store, store=store, run_service=service
        ),
    )
    preferences = QtPreferences(tmp_path / "qt.json")
    preferences.save({"model_id": original.model_id, "speed": 1.0})
    context = AppContext(
        controller=AppController(),
        preferences=preferences,
        probe=Mock(),
        safety_gate=Mock(),
        log=Mock(),
        set_worker_status=Mock(),
        show_page=Mock(),
        register_settings_provider=Mock(),
    )
    page = studio_page.StudioPage(context, history_store=history, queue_store=queue)
    previous_style = app.styleSheet()
    try:
        assert page.tabs.currentIndex() == 0
        assert page.settings_panel.current_settings().speed == 1.0
        page.tabs.setCurrentIndex(1)
        import time

        deadline = time.monotonic() + 4
        while page.queue_runs.selected_run is None and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(0.01)
        assert page.queue_runs.selected_run is not None
        from unittest.mock import patch

        from PySide6.QtTest import QTest

        with patch.object(
            page.queue_model, "set_items", wraps=page.queue_model.set_items
        ) as refreshed:
            for _ in range(500):
                page.queue.items_changed.emit()
            assert refreshed.call_count == 0
            QTest.qWait(140)
            assert refreshed.call_count == 1
        assert page.settings_panel.current_settings().speed == 1.2
        assert (
            page.settings_panel.current_settings().epub_options["content"]["han_mode"]
            == "prefer_vietnamese"
        )
        assert page.queue_runs.resume_button.isEnabled(), page.queue_runs.note.text()
        assert page.settings_panel.pronunciation_combo.currentData() is None
        app.setStyleSheet(DARK_STYLESHEET)
        page.resize(2000, 1100)
        page.show()
        app.processEvents()
        image_path = tmp_path / "file-queue-resume.png"
        assert page.grab().save(str(image_path))
        print(f"UI artifact: {image_path}")
        page.tabs.setCurrentIndex(0)
        assert page.settings_panel.current_settings().speed == 1.0
        assert preferences.load()["speed"] == 1.0
    finally:
        page.close()
        page.deleteLater()
        app.setStyleSheet(previous_style)

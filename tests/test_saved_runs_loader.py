import os
import time
from pathlib import Path
from threading import Event, get_ident
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication, QEvent, QThreadPool, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from omni_tts_ui_qt.saved_runs_loader import SavedRunsLoader


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


def until(app, predicate, seconds=3):
    deadline = time.monotonic() + seconds
    while not predicate():
        assert time.monotonic() < deadline
        app.processEvents()
        QTest.qWait(5)


def test_cloud_read_cannot_block_qt_heartbeat_and_progress_is_coalesced(app):
    entered, release = Event(), Event()
    reads, heartbeats, results = [], [], []
    main_thread = get_ident()

    def read(key):
        assert get_ident() != main_thread
        reads.append(key)
        entered.set()
        assert release.wait(3)
        return ["saved"]

    loader = SavedRunsLoader(read, refresh_ms=1000)
    loader.ready.connect(lambda key, value: results.append((key, value)))
    timer = QTimer()
    timer.setInterval(5)
    timer.timeout.connect(lambda: heartbeats.append(1))
    timer.start()
    try:
        loader.request(("one", "H:/book.epub"))
        until(app, entered.is_set)
        for _ in range(500):
            loader.request(("one", "H:/book.epub"))
        QTest.qWait(70)
        assert len(heartbeats) >= 5 and len(reads) == 1
        release.set()
        until(app, lambda: bool(results))
        assert results == [(("one", "H:/book.epub"), ["saved"])]
        assert len(reads) == 1
    finally:
        release.set()
        loader.stop()
        timer.stop()
        QThreadPool.globalInstance().waitForDone(3000)


@pytest.mark.parametrize("fails", [False, True])
def test_a_to_b_to_a_discards_old_success_and_error(app, fails):
    entered, release = Event(), Event()
    calls, ready, errors = [], [], []

    def read(key):
        calls.append(key)
        if len(calls) == 1:
            entered.set()
            assert release.wait(3)
            if fails:
                raise OSError("Old inaccessible drive")
            return ["stale A"]
        return ["fresh A"]

    loader = SavedRunsLoader(read, refresh_ms=10)
    loader.ready.connect(lambda key, value: ready.append(value))
    loader.failed.connect(lambda key, error: errors.append(error))
    try:
        loader.request(("a", "H:/a.epub"))
        until(app, entered.is_set)
        loader.request(("b", "H:/b.epub"))
        loader.request(("a", "H:/a.epub"))
        release.set()
        until(app, lambda: bool(ready))
        assert ready == [["fresh A"]] and not errors
        assert len(calls) == 2
    finally:
        release.set()
        loader.stop()
        QThreadPool.globalInstance().waitForDone(3000)


def test_destroying_page_does_not_wait_for_cloud_read_or_apply_late_result(app):
    entered, release = Event(), Event()

    def read(_key):
        entered.set()
        assert release.wait(3)
        return []

    page = QWidget()
    loader = SavedRunsLoader(read, page)
    applied = Mock()
    loader.ready.connect(applied)
    loader.request(("a", "H:/a.epub"))
    until(app, entered.is_set)
    started = time.monotonic()
    page.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert time.monotonic() - started < 0.5
    release.set()
    QThreadPool.globalInstance().waitForDone(3000)
    app.processEvents()
    applied.assert_not_called()


def test_progress_output_buttons_do_not_stat_cloud_files(app, monkeypatch):
    from omni_tts_core.file_queue import FileQueueOutputManifest, FileQueueStatus
    from omni_tts_ui_qt.pages.studio_page import StudioPage

    item = SimpleNamespace(
        status=FileQueueStatus.DONE,
        output_manifest=FileQueueOutputManifest(
            merged_audio_path=Path("H:/cloud/output.wav")
        ),
    )
    owner = SimpleNamespace(
        _selected_queue_item=lambda: item,
        queue_preview_button=Mock(),
        queue_copy_audio_button=Mock(),
        queue_copy_srt_button=Mock(),
    )

    def blocked(*_args, **_kwargs):
        raise AssertionError("Progress repaint must not contact the drive")

    monkeypatch.setattr(Path, "exists", blocked)
    StudioPage._update_queue_output_buttons(owner)
    owner.queue_preview_button.setEnabled.assert_called_with(True)


def test_window_title_and_header_identify_loaded_release(app, tmp_path, monkeypatch):
    from omni_tts_ui_qt.main_window import MainWindow
    from omni_tts_ui_qt.preferences import QtPreferences

    def telemetry(window):
        window.telemetry = Mock()

    monkeypatch.setattr(MainWindow, "_start_telemetry", telemetry)
    settings = SimpleNamespace(app_version="0.6.9")
    controller = SimpleNamespace(
        service=SimpleNamespace(settings=settings), release_vram=Mock()
    )
    window = MainWindow(
        controller,
        Mock(),
        Mock(),
        QtPreferences(tmp_path / "window.json"),
        [("studio", "Studio", "", lambda _: QWidget())],
    )
    try:
        assert window.windowTitle() == "Colin TTS Studio v0.6.9"
        assert window.version_label.text() == "v0.6.9"
        settings.app_version = "0.7.0"
        assert "0.6.9" in window.windowTitle()
    finally:
        window.close()

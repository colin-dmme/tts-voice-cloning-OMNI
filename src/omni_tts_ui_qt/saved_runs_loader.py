"""Coalesce saved-run discovery without doing cloud filesystem I/O on Qt."""

from __future__ import annotations

import time

from PySide6.QtCore import QObject, QThreadPool, QTimer, Signal, Slot

from omni_tts_ui_qt.background import FunctionTask


class SavedRunsLoader(QObject):
    loading = Signal(object)
    ready = Signal(object, object)
    failed = Signal(object, str)

    def __init__(self, reader, parent=None, *, refresh_ms=1500):
        super().__init__(parent)
        self._reader = reader
        self._refresh_seconds = refresh_ms / 1000
        self._key = None
        self._epoch = 0
        self._active = None
        self._task = None
        self._pending = False
        self._loaded_key = None
        self._finished_at = 0
        self._closed = False
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._start)

    def request(self, key):
        if self._closed:
            return
        if key != self._key:
            self._timer.stop()
            self._key = key
            self._epoch += 1
            self._loaded_key = None
            self.loading.emit(key)
        self._pending = key is not None
        if key is None:
            self._timer.stop()
        elif self._task is None:
            self._schedule()

    def _schedule(self):
        if self._timer.isActive() or self._closed or not self._pending:
            return
        delay = (
            max(0, self._finished_at + self._refresh_seconds - time.monotonic())
            if self._loaded_key == self._key
            else 0
        )
        self._timer.start(round(delay * 1000))

    @Slot()
    def _start(self):
        if self._closed or self._key is None or self._task is not None:
            return
        key, reader = self._key, self._reader
        self._active = (key, self._epoch)
        self._pending = False
        self._task = FunctionTask(lambda: reader(key))
        self._task.signals.completed.connect(self._completed)
        self._task.signals.failed.connect(self._failed)
        # The application pool outlives pages; closing a page never waits on
        # a blocked network path. Only one task per loader may be in flight.
        QThreadPool.globalInstance().start(self._task)

    def _take_result(self):
        key, epoch = self._active
        self._task, self._active = None, None
        current = not self._closed and key == self._key and epoch == self._epoch
        if current:
            self._loaded_key, self._finished_at = key, time.monotonic()
        return key, current

    @Slot(object)
    def _completed(self, runs):
        key, current = self._take_result()
        if current:
            self.ready.emit(key, runs)
        self._schedule()

    @Slot(str)
    def _failed(self, error):
        key, current = self._take_result()
        if current:
            self.failed.emit(key, error)
        self._schedule()

    def stop(self):
        self._closed = True
        self._epoch += 1
        self._timer.stop()

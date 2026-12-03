"""Choose an existing file attempt without navigating away from the file queue."""

from __future__ import annotations

import json
from datetime import datetime

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

STATUS_LABELS = {
    "queued": "Chờ chạy",
    "running": "Đang chạy",
    "waiting": "Cần xử lý",
    "paused": "Tạm dừng",
    "interrupted": "Gián đoạn",
    "failed": "Lỗi",
    "cancelled": "Đã hủy",
    "cancelling": "Đang hủy",
    "succeeded": "Đã xong",
    "done": "Đã xong",
}


class FileRunsWidget(QWidget):
    settings_selected = Signal(object)
    resume_requested = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._source_id = ""
        self._loaded_key = None
        self._busy = False
        self._active_job_id = ""
        self._error = ""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        row.addWidget(QLabel("Lượt đã lưu:"))
        self.runs = QComboBox()
        self.runs.setToolTip(
            "Chọn lượt để hiện đúng thiết lập đã dùng ở bảng bên phải."
        )
        row.addWidget(self.runs, 1)
        self.resume_button = QPushButton("Tiếp tục")
        self.resume_button.setObjectName("primaryButton")
        row.addWidget(self.resume_button)
        layout.addLayout(row)
        self.note = QLabel("Chọn một file để xem các lượt đã lưu.")
        self.note.setObjectName("hint")
        self.note.setWordWrap(True)
        layout.addWidget(self.note)
        self.runs.currentIndexChanged.connect(self._selected)
        self.resume_button.clicked.connect(
            lambda: self.resume_requested.emit(self.selected_run)
        )
        self._render()

    @property
    def selected_run(self):
        return self.runs.currentData()

    @property
    def has_error(self):
        return bool(self._error)

    def set_runs(self, source_id, runs):
        previous = self.selected_run if source_id == self._source_id else None
        self._source_id = source_id
        self.runs.blockSignals(True)
        self.runs.clear()
        selected = 0
        for index, run in enumerate(runs):
            try:
                stamp = (
                    datetime.fromisoformat(run.created_at)
                    .astimezone()
                    .strftime("%d/%m %H:%M:%S")
                )
            except ValueError:
                stamp = run.created_at
            kind = {"managed": "CPU / Colab", "local": "Máy này", "history": "Lịch sử"}[
                run.kind
            ]
            self.runs.addItem(
                f"{stamp} · {STATUS_LABELS.get(run.status, run.status)} · {kind}", run
            )
            if previous and (
                run.run_id == previous.run_id
                or (
                    previous.managed_job_id
                    and run.managed_job_id == previous.managed_job_id
                )
            ):
                selected = index
        if runs:
            self.runs.setCurrentIndex(selected)
        self.runs.blockSignals(False)
        self._selected()

    def set_busy(self, busy, active_job_id=""):
        self._busy, self._active_job_id = busy, active_job_id
        self._render()

    def settings_error(self, message):
        self._error = message
        self._render()

    def _selected(self, *_args):
        run = self.selected_run
        key = (
            (run.run_id, json.dumps(run.settings_snapshot, sort_keys=True))
            if run
            else None
        )
        if key != self._loaded_key:
            self._loaded_key = key
            self._error = ""
            self.settings_selected.emit(run)
        self._render()

    def _render(self):
        run = self.selected_run
        allowed = bool(run and run.can_resume and not self._error)
        if self._busy:
            allowed = (
                allowed
                and run.status == "paused"
                and run.managed_job_id == self._active_job_id
            )
        self.resume_button.setEnabled(bool(allowed))
        self.runs.setEnabled(self.runs.count() > 0)
        if self._error:
            text = self._error
        elif run:
            text = "Thiết lập bên phải là của lượt đã chọn. " + run.reason
            if run.source_count > 1:
                text += f" Lượt này gồm {run.source_count} file; tiếp tục các file còn thiếu trong cùng lượt."
            if self._busy and not allowed:
                text += " Hàng đợi đang theo dõi một lượt."
        elif self._source_id:
            text = "File chưa có lượt đã lưu. Dùng thiết lập hiện tại để chạy lượt mới."
        else:
            text = "Chọn một file để xem thiết lập và tiếp tục lượt đã lưu."
        self.note.setText(text)
        self.resume_button.setToolTip(text)

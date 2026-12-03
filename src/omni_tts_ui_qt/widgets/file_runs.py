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
    cpu_requested = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._source_id = ""
        self._loaded_key = None
        self._busy = False
        self._active_job_id = ""
        self._focused_active_job_id = ""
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
        self.cpu_button = QPushButton("Đổi máy CPU…")
        self.cpu_button.clicked.connect(
            lambda: self.cpu_requested.emit(self.selected_run)
        )
        row.addWidget(self.cpu_button)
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
        if active_job_id and active_job_id != self._focused_active_job_id:
            for i in range(self.runs.count()):
                if self.runs.itemData(i).managed_job_id == active_job_id:
                    self.runs.setCurrentIndex(i)
                    self._focused_active_job_id = active_job_id
                    break
        if not busy:
            self._focused_active_job_id = ""
        self._render()

    def settings_error(self, message):
        self._error = message
        self._render()

    def set_loading(self, source_id):
        self.set_runs(source_id, [])
        self.note.setText("Đang tải các lượt đã lưu… Bạn vẫn có thể thao tác trong ứng dụng.")

    def _selected(self, *_args):
        run = self.selected_run
        key = (
            (
                run.run_id,
                json.dumps([run.settings_snapshot, run.execution], sort_keys=True),
            )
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
        cpu_allowed = bool(
            run
            and run.managed_job_id
            and run.can_resume
            and run.execution.get("kind") == "cpu_pool"
        )
        if self._busy:
            cpu_allowed = cpu_allowed and run.managed_job_id == self._active_job_id
        self.cpu_button.setEnabled(bool(cpu_allowed))
        self.cpu_button.setToolTip(
            "Đổi máy xử lý cho lượt đã chọn; giữ nguyên thiết lập âm thanh và các đoạn đã tạo."
        )
        self.runs.setEnabled(self.runs.count() > 0)
        if self._error:
            text = self._error
        elif run:
            text = "Thiết lập bên phải là của lượt đã chọn. " + run.reason
            if run.execution.get("kind") == "cpu_pool":
                text += " Đổi máy CPU chỉ thay nơi xử lý; Tiếp tục vẫn giữ giọng và nhạc cũ."
                if run.execution.get("cpu_execution", {}).get("pending"):
                    text += " Đang chờ bộ điều phối áp dụng danh sách máy mới."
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

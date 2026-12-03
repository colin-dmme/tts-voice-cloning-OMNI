"""Choose CPU machines for one saved run without editing its voice settings."""

from __future__ import annotations

from PySide6.QtCore import Qt, QThreadPool
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
)

from omni_tts_ui_qt.background import FunctionTask

from ..cpu_execution import CpuExecutionSelection
from ..targets import profile_store


class CpuExecutionDialog(QDialog):
    def __init__(self, client, job_id, parent=None):
        super().__init__(parent)
        self.client, self.job_id, self.task = client, job_id, None
        self.current = client.cpu_execution(job_id)
        self.setWindowTitle("Đổi máy CPU cho lượt này")
        self.resize(630, 410)
        layout = QVBoxLayout(self)
        intro = QLabel(
            "Giữ nguyên giọng, tốc độ, nhạc và các đoạn đã tạo. Chỉ đổi máy xử lý các đoạn còn lại của lượt này."
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)
        self.local = QCheckBox("Dùng CPU máy này")
        self.local.setChecked(self.current.get("include_local", False))
        layout.addWidget(self.local)
        self.machines = QListWidget()
        chosen = set(self.current.get("worker_profile_ids", []))
        for profile in profile_store().load().profiles:
            if not profile.is_pc or not profile.enabled:
                continue
            item = QListWidgetItem(profile.label, self.machines)
            item.setData(Qt.ItemDataRole.UserRole, profile.profile_id)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(
                Qt.CheckState.Checked
                if profile.profile_id in chosen
                else Qt.CheckState.Unchecked
            )
        layout.addWidget(self.machines, 1)
        row = QHBoxLayout()
        self.local_only = QPushButton("Chỉ CPU máy này")
        self.local_only.clicked.connect(self.select_local_only)
        row.addWidget(self.local_only)
        row.addStretch(1)
        row.addWidget(QLabel("Tối đa máy cùng lúc:"))
        self.limit = QSpinBox()
        self.limit.setRange(1, 16)
        self.limit.setValue(self.current.get("max_workers", 4))
        row.addWidget(self.limit)
        layout.addLayout(row)
        self.notice = QLabel(
            "Máy bị bỏ sẽ làm xong đoạn đã nhận rồi ngừng nhận đoạn mới. Máy mới cần cùng phiên bản model. Không đổi mặc định của các lượt khác."
        )
        self.notice.setWordWrap(True)
        layout.addWidget(self.notice)
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save
            | QDialogButtonBox.StandardButton.Cancel
        )
        self.save_button = self.buttons.button(QDialogButtonBox.StandardButton.Save)
        self.save_button.setText("Áp dụng cho lượt này")
        self.save_button.setObjectName("primaryButton")
        self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Đóng")
        self.buttons.accepted.connect(self.apply)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)

    def select_local_only(self):
        self.local.setChecked(True)
        self.limit.setValue(1)
        for index in range(self.machines.count()):
            self.machines.item(index).setCheckState(Qt.CheckState.Unchecked)

    def selection(self):
        return CpuExecutionSelection(
            worker_profile_ids=[
                self.machines.item(i).data(Qt.ItemDataRole.UserRole)
                for i in range(self.machines.count())
                if self.machines.item(i).checkState() == Qt.CheckState.Checked
            ],
            include_local=self.local.isChecked(),
            max_workers=self.limit.value(),
            expected_revision=self.current.get("revision", 0),
        )

    def apply(self):
        if self.task is not None:
            return
        try:
            selection = self.selection()
        except ValueError as error:
            self.notice.setText(str(error))
            return
        self.task = FunctionTask(
            lambda: self.client.configure_cpu_execution(self.job_id, selection)
        )
        self.task.signals.completed.connect(self._saved)
        self.task.signals.failed.connect(self._failed)
        for widget in (
            self.machines,
            self.local,
            self.local_only,
            self.limit,
            self.buttons,
        ):
            widget.setEnabled(False)
        self.notice.setText(
            "Đang lưu lựa chọn. Nếu bộ điều phối đang dùng bản cũ, chờ các đoạn đang làm hoàn tất trước khi nạp bản mới…"
        )
        QThreadPool.globalInstance().start(self.task)

    def _saved(self, _result):
        self.task = None
        self.accept()

    def _failed(self, error):
        self.task = None
        self.current = self.client.cpu_execution(self.job_id)
        self.notice.setText(str(error))
        for widget in (
            self.machines,
            self.local,
            self.local_only,
            self.limit,
            self.buttons,
        ):
            widget.setEnabled(True)

    def done(self, result):
        if self.task is None:
            super().done(result)

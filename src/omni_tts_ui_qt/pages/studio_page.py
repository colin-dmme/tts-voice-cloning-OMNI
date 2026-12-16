"""Studio page: voice sidebar + text/queue tabs + settings panel.

The single-window studio inspired by QH Voice Studio. Composition only — queue
behaviour lives in QueueController, generation settings in SettingsPanel, and
request building in the core AppController.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
from threading import Event

from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtGui import QColor, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSplitter,
    QTableView,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from omni_tts_core.file_queue import (
    FileQueuePronunciationMode,
    FileQueueStatus,
    FileQueueStore,
)
from omni_tts_core.generation_history import (
    GenerationHistoryStore,
    HistoryStatus,
)
from omni_tts_core.history_restore import (
    build_history_restore_plan,
    restore_setting_mismatches,
)
from omni_tts_core.path_intake import parse_path_text
from omni_tts_core.text.output_naming import default_stem_from_text
from omni_tts_core.text.source_reader import SUPPORTED_TEXT_EXTENSIONS
from omni_tts_core.ui_presenters import labels
from omni_tts_core.ui_presenters.pronunciation import (
    analysis_details,
    analysis_summary,
    preset_label,
)
from omni_tts_core.ui_presenters.history_columns import (
    history_language_label,
    history_voice_label,
)
from omni_tts_core.ui_presenters.history_details import format_history_settings
from omni_tts_core.ui_presenters.results import result_output_manifest
from omni_tts_core.ui_presenters.settings_state import GenerationSettings
from omni_tts_core.ui_presenters.search import matches_search
from omni_tts_core.fixed_voices import matches_voice
from omni_tts_ui_qt.background import GenerationWorker
from omni_tts_ui_qt.context import AppContext
from omni_tts_ui_qt.dialogs.authoring_director_dialog import (
    AuthoringDirectorDialog,
)
from omni_tts_ui_qt.models.queue_model import ProgressBarDelegate, QueueTableModel
from omni_tts_ui_qt.models.history_model import HistoryTableModel
from omni_tts_ui_qt.pages.queue_controller import QueueController
from omni_tts_ui_qt.pages.settings_panel import SettingsPanel
from omni_tts_ui_qt.widgets.epub_options import EpubImportDialog
from omni_tts_core.text.epub_reader import read_epub
from omni_tts_ui_qt.widgets.higgs_script_toolbar import HiggsScriptToolbar
from omni_tts_ui_qt.widgets.authoring_assist_bar import AuthoringAssistBar
from omni_tts_ui_qt.widgets.common import open_path

_FILTERS = [
    ("Tất cả", "all"),
    ("Chờ chạy", FileQueueStatus.PENDING.value),
    ("Đang chạy", FileQueueStatus.RUNNING.value),
    ("Thành công", FileQueueStatus.DONE.value),
    ("Lỗi", FileQueueStatus.FAILED.value),
    ("Đã hủy", FileQueueStatus.CANCELLED.value),
    ("Gián đoạn", FileQueueStatus.INTERRUPTED.value),
    ("Cần chạy lại", FileQueueStatus.OUTDATED.value),
]

# History filters. Time values are "look back N hours" (0 = no limit).
_HISTORY_TIME_FILTERS = [
    ("Mọi lúc", 0),
    ("Hôm nay", 24),
    ("3 ngày", 72),
    ("7 ngày", 168),
    ("30 ngày", 720),
]
_HISTORY_STATUS_FILTERS = [
    ("Mọi trạng thái", "all"),
    ("Thành công", HistoryStatus.DONE.value),
    ("Lỗi", HistoryStatus.FAILED.value),
    ("Đã hủy", HistoryStatus.CANCELLED.value),
]
_HISTORY_TYPE_FILTERS = [
    ("Mọi loại", "all"),
    ("Văn bản", "text"),
    ("File", "file"),
]


class _DropTableView(QTableView):
    paths_dropped = Signal(list)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setAcceptDrops(True)

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if event.mimeData().hasUrls() or event.mimeData().hasText():
            event.acceptProposedAction()

    def dragMoveEvent(self, event) -> None:  # noqa: N802
        event.acceptProposedAction()

    def dropEvent(self, event) -> None:  # noqa: N802
        paths: list[Path] = []
        if event.mimeData().hasUrls():
            paths = [Path(url.toLocalFile()) for url in event.mimeData().urls() if url.toLocalFile()]
        elif event.mimeData().hasText():
            paths = parse_path_text(event.mimeData().text())
        if paths:
            self.paths_dropped.emit(paths)
            event.acceptProposedAction()


class StudioPage(QWidget):
    remote_switch_requested = Signal(object, object, str, object)

    def __init__(
        self,
        context: AppContext,
        history_store: GenerationHistoryStore | None = None,
        queue_store: FileQueueStore | None = None,
    ) -> None:
        super().__init__()
        self.context = context
        self.ctrl = context.controller
        self._text_worker: GenerationWorker | None = None
        self._last_text_result = None
        self._active_text_settings = None
        self._active_text_char_count = 0
        self._active_text_source_label = ""
        self._active_text_source_text = ""
        self._current_model_id = ""
        self._queue_status_message = ""
        self._queue_active = False
        self._text_active = False
        self._text_cancelling = False
        self._text_status_message = ""
        self._managed_text_job_id = ""
        self._managed_log_event_id = 0
        self._managed_text_state = ""
        self._text_work_dir: Path | None = None
        self._text_verified_units = 0
        self._queue_pronunciation_preset_names: dict[str, str] = {}
        self._queue_settings_loading = False
        self._queue_new_settings = None
        self._queue_refreshing = False
        self.remote_switch_requested.connect(self._show_remote_switch_prompt)
        self.ctrl.set_remote_switch_confirm(self._confirm_remote_switch)

        self.history_store = history_store or GenerationHistoryStore()
        self.queue = QueueController(
            context, self.history_store, store=queue_store
        )
        self.settings_panel = SettingsPanel(context)
        context.register_settings_provider(self.settings_panel.current_settings)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(self._build_sidebar())
        splitter.addWidget(self._build_center())
        splitter.addWidget(self.settings_panel)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setStretchFactor(2, 0)
        splitter.setSizes([250, 640, 380])
        self._splitter = splitter

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(splitter)

        self._wire()
        self._load_preferences()
        self._refresh_sidebar()
        self._sync_higgs_script_toolbar()
        self._refresh_queue_pronunciation_choices()
        self._refresh_queue()
        self._restore_managed_text_job()
        self._managed_timer = QTimer(self)
        self._managed_timer.setInterval(1500)
        self._managed_timer.timeout.connect(self._refresh_managed_text_state)
        self._managed_timer.start()

    def _confirm_remote_switch(self, current, replacement, reason: str) -> bool:
        if QApplication.instance() is not None and (
            QThread.currentThread() == QApplication.instance().thread()
        ):
            return self._ask_remote_switch(current, replacement, reason)
        response = {"accepted": False, "done": Event()}
        self.remote_switch_requested.emit(current, replacement, reason, response)
        response["done"].wait(timeout=600.0)
        return bool(response["accepted"])

    def _show_remote_switch_prompt(
        self, current, replacement, reason: str, response: dict
    ) -> None:
        try:
            response["accepted"] = self._ask_remote_switch(
                current, replacement, reason
            )
        finally:
            response["done"].set()

    def _ask_remote_switch(self, current, replacement, reason: str) -> bool:
        answer = QMessageBox.question(
            self,
            "Worker Colab gặp lỗi",
            f"{current.label} không thể tiếp tục.\n\n"
            f"Lý do: {reason}\n\n"
            f"Chuyển sang {replacement.label}?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        return answer == QMessageBox.StandardButton.Yes

    # --- Sidebar ------------------------------------------------------------

    def _build_sidebar(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(4, 4, 4, 4)
        title = QLabel("GIỌNG ĐỌC")
        title.setObjectName("sidebarTitle")
        self.voice_search = QLineEdit()
        self.voice_search.setPlaceholderText("Tìm giọng…")
        self._fixed_samples = {}
        self.voice_gender = QComboBox()
        self.voice_gender.addItems(["Tất cả", "Nữ", "Nam"])
        self.voice_style = QComboBox()
        self.voice_style.addItems(["Mọi thể loại", "Kể chuyện", "Tin tức", "Bình luận", "Hoạt hình"])
        filters = QHBoxLayout()
        for combo in (self.voice_gender, self.voice_style):
            filters.addWidget(combo)
            combo.currentIndexChanged.connect(lambda: self._filter_voices(self.voice_search.text()))
        self.voice_list = QListWidget()
        self.voice_list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.voice_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.voice_preview_button = QPushButton("▶ Nghe giọng mẫu")
        self.voice_preview_button.setEnabled(False)
        self.voice_preview_button.setToolTip(
            "Nghe tệp mẫu trên máy. Với ZeroTTS, bấm Dùng giọng này để áp dụng."
        )
        self.apply_voice_button = QPushButton("Dùng giọng này")
        self.apply_voice_button.clicked.connect(lambda: self._on_voice_selected(self.voice_list.currentItem()))
        layout.addWidget(title)
        layout.addWidget(self.voice_search)
        layout.addLayout(filters)
        layout.addWidget(self.voice_list, 1)
        layout.addWidget(self.voice_preview_button)
        layout.addWidget(self.apply_voice_button)
        self.voice_search.textChanged.connect(self._filter_voices)
        self.voice_list.itemClicked.connect(self._voice_clicked)
        self.voice_list.currentItemChanged.connect(self._update_voice_preview_button)
        self.voice_list.itemDoubleClicked.connect(self._preview_voice_item)
        self.voice_list.customContextMenuRequested.connect(self._voice_context_menu)
        self.voice_preview_button.clicked.connect(self._preview_current_voice)
        panel.setMinimumWidth(210)
        return panel

    def _refresh_sidebar(self) -> None:
        model_id = self.settings_panel.current_model_id()
        self._current_model_id = model_id
        self.voice_list.clear()
        self._fixed_samples = self.ctrl.service.fixed_voice_info(model_id) if model_id else {}
        for widget in (self.voice_gender, self.voice_style, self.apply_voice_button):
            widget.setVisible(bool(self._fixed_samples))
        try:
            presets = self.ctrl.voice_preset_choices(model_id, include_none=False)
        except Exception:
            presets = []
        for label, voice_id in presets:
            item = QListWidgetItem(f"🎧  {label}")
            item.setData(Qt.ItemDataRole.UserRole, ("fixed", voice_id))
            if self._fixed_samples:
                item.setToolTip(label + "\nChọn để nghe thử. Bấm Dùng giọng này để áp dụng.")
            self.voice_list.addItem(item)
        settings = self.settings_panel.current_settings()
        for label, voice_id in self.ctrl.higgs_custom_voice_choices(settings):
            item = QListWidgetItem(f"🎧  {label}")
            item.setData(Qt.ItemDataRole.UserRole, ("fixed", voice_id))
            self.voice_list.addItem(item)
        for name, profile_id in ([] if self._fixed_samples else self.ctrl.voice_profile_choices()):
            item = QListWidgetItem(f"🗣  {name}  ·  Profile")
            item.setData(Qt.ItemDataRole.UserRole, ("profile", profile_id))
            self.voice_list.addItem(item)
        if self.voice_list.count() == 0:
            placeholder = QListWidgetItem("Model này dùng giọng mặc định.")
            placeholder.setFlags(Qt.ItemFlag.NoItemFlags)
            self.voice_list.addItem(placeholder)
        self._filter_voices(self.voice_search.text())
        self._update_voice_preview_button()

    def _filter_voices(self, text: str) -> None:
        gender = self.voice_gender.currentText().casefold() if self.voice_gender.currentIndex() > 0 else ""
        style = self.voice_style.currentText().casefold() if self.voice_style.currentIndex() > 0 else ""
        for row in range(self.voice_list.count()):
            item = self.voice_list.item(row)
            data = item.data(Qt.ItemDataRole.UserRole)
            info = self._fixed_samples.get(data[1]) if data else None
            show = matches_voice(item.text(), text, info)
            if self._fixed_samples:
                if gender:
                    show = show and bool(info and info.gender.casefold() == gender)
                if style:
                    show = show and bool(info and style in info.tags)
            item.setHidden(not show)
        self._update_voice_preview_button()

    def _voice_clicked(self, item: QListWidgetItem) -> None:
        if not self._fixed_samples:
            self._on_voice_selected(item)

    def _on_voice_selected(self, item: QListWidgetItem | None) -> None:
        if not item or item.isHidden():
            return
        data = item.data(Qt.ItemDataRole.UserRole)
        if not data:
            return
        mode, value = data
        if mode == "fixed":
            self.settings_panel.set_fixed_voice(value)
        else:
            self.settings_panel.set_profile(value)

    def _voice_item_profile_id(self, item: QListWidgetItem | None) -> str | None:
        data = item.data(Qt.ItemDataRole.UserRole) if item else None
        if not data:
            return None
        mode, value = data
        return value if mode == "profile" else None

    def _update_voice_preview_button(self, *_args) -> None:
        item = self.voice_list.currentItem()
        data = item.data(Qt.ItemDataRole.UserRole) if item and not item.isHidden() else None
        self.apply_voice_button.setEnabled(bool(data))
        self.voice_preview_button.setEnabled(bool(data and self._can_preview(item)))

    def _can_preview(self, item: QListWidgetItem | None) -> bool:
        data = item.data(Qt.ItemDataRole.UserRole) if item else None
        if not data:
            return False
        info = self._fixed_samples.get(data[1])
        return data[0] == "profile" or bool(info and info.preview)

    def _preview_current_voice(self) -> None:
        self._preview_voice_item(self.voice_list.currentItem())

    def _preview_voice_item(self, item: QListWidgetItem | None) -> None:
        if not self._can_preview(item):
            return
        profile_id = self._voice_item_profile_id(item)
        if profile_id is None:
            voice_id = item.data(Qt.ItemDataRole.UserRole)[1]
            self._play_audio(lambda: self.ctrl.play_fixed_voice_sample(self._current_model_id, voice_id))
            return
        self._play_audio(lambda: self.ctrl.play_voice_profile_sample(profile_id))

    def _voice_context_menu(self, position) -> None:
        item = self.voice_list.itemAt(position)
        profile_id = self._voice_item_profile_id(item)
        if not self._can_preview(item):
            return
        menu = QMenu(self)
        menu.addAction("▶ Nghe giọng mẫu", lambda: self._preview_voice_item(item))
        if profile_id:
            menu.addAction("Mở thư mục audio mẫu", lambda: self._open_profile_folder(profile_id))
        else:
            menu.addAction("Dùng giọng này", lambda: self._on_voice_selected(item))
        menu.exec(self.voice_list.viewport().mapToGlobal(position))

    def _open_profile_folder(self, profile_id: str) -> None:
        try:
            profile = self.ctrl.voice_profile(profile_id)
        except Exception as error:
            QMessageBox.warning(self, "Không mở được thư mục", str(error))
            return
        open_path(Path(profile.audio_path).parent)

    # --- Center -------------------------------------------------------------

    def _build_center(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(6, 4, 6, 4)

        toolbar = QHBoxLayout()
        add_file = QPushButton("+ Thêm file")
        import_epub = QPushButton("Nhập EPUB…")
        import_epub.clicked.connect(self._import_epub)
        toolbar.addWidget(import_epub)
        add_folder = QPushButton("+ Thêm thư mục")
        paste_path = QPushButton("Dán đường dẫn")
        paste_text = QPushButton("Dán văn bản")
        add_file.clicked.connect(self._add_files)
        add_folder.clicked.connect(self._add_folder)
        paste_path.clicked.connect(self._paste_paths)
        paste_text.clicked.connect(self._paste_text_job)
        for button in (add_file, add_folder, paste_path, paste_text):
            toolbar.addWidget(button)
        toolbar.addStretch()
        layout.addLayout(toolbar)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_text_tab(), "Văn bản")
        self.tabs.addTab(self._build_queue_tab(), "Hàng đợi file")
        self.tabs.currentChanged.connect(self._queue_tab_changed)
        self.tabs.addTab(self._build_history_tab(), "Lịch sử")
        layout.addWidget(self.tabs, 1)
        return panel

    def _build_text_tab(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        self.text_input = QPlainTextEdit()
        self.text_input.setPlaceholderText("Nhập nội dung cần đọc…")
        self.authoring_assist_bar = AuthoringAssistBar()
        self.authoring_assist_bar.setVisible(False)
        self.authoring_assist_bar.director_requested.connect(
            self._open_authoring_director
        )
        self.authoring_assist_bar.configure_requested.connect(
            lambda: self.context.show_page("ai_api")
        )
        self.higgs_script_toolbar = HiggsScriptToolbar()
        self.higgs_script_toolbar.setVisible(False)
        self.higgs_script_toolbar.token_requested.connect(
            self._insert_higgs_token
        )
        self.higgs_script_toolbar.validate_requested.connect(
            self._validate_higgs_script
        )
        self.higgs_script_toolbar.preview_requested.connect(
            self._preview_higgs_requests
        )
        pronunciation_row = QHBoxLayout()
        self.pronunciation_status = QLabel("Không dùng preset cách đọc.")
        self.pronunciation_status.setObjectName("hint")
        self.pronunciation_status.setWordWrap(True)
        pronunciation_manage = QPushButton("Quản lý cách đọc…")
        pronunciation_manage.clicked.connect(
            lambda: self.context.show_page("pronunciation")
        )
        pronunciation_row.addWidget(self.pronunciation_status, 1)
        pronunciation_row.addWidget(pronunciation_manage)
        stem_row = QHBoxLayout()
        self.output_stem = QLineEdit()
        self.output_stem.setPlaceholderText("Tên file xuất (tùy chọn)")
        stem_row.addWidget(QLabel("Tên file:"))
        stem_row.addWidget(self.output_stem, 1)
        self.generate_button = QPushButton("Tạo giọng đọc")
        self.generate_button.setObjectName("primaryButton")
        self.text_cancel_button = QPushButton("Hủy")
        self.text_cancel_button.setEnabled(False)
        self.text_resume_button = QPushButton("Tiếp tục")
        self.text_resume_button.setObjectName("primaryButton")
        self.text_resume_button.setEnabled(False)
        self.text_resume_button.setToolTip("Tiếp tục đúng lượt đã lưu, dùng lại các đoạn đã xác minh. Chỉ cập nhật lựa chọn nhạc; giữ nội dung và giọng của lượt cũ.")
        stem_row.addWidget(self.generate_button)
        stem_row.addWidget(self.text_cancel_button)
        stem_row.addWidget(self.text_resume_button)
        # Per-text output folder override. Empty = fall back to the global
        # "Đầu ra" setting (which itself defaults to the job folder).
        dir_row = QHBoxLayout()
        self.text_output_dir = QLineEdit()
        self.text_output_dir.setPlaceholderText(
            "Nơi lưu (để trống = theo cài đặt Đầu ra)"
        )
        self.text_output_dir.setToolTip(
            "Thư mục lưu audio cho lần tạo từ Văn bản này. "
            "Để trống sẽ dùng thư mục ở mục Đầu ra bên phải."
        )
        self.text_output_browse = QPushButton("Chọn…")
        dir_row.addWidget(QLabel("Nơi lưu:"))
        dir_row.addWidget(self.text_output_dir, 1)
        dir_row.addWidget(self.text_output_browse)
        # Auto-suffix. When the name is left blank it is always applied; when the
        # user types a name, this checkbox decides.
        self.text_suffix_check = QCheckBox("Thêm hậu tố: giọng + thời lượng")
        self.text_suffix_check.setChecked(True)
        self.text_suffix_check.setToolTip(
            "Thêm vào cuối tên file: tên profile/giọng đang dùng và thời lượng "
            "audio (định dạng giờ-phút-giây, ví dụ 01m23s).\n"
            "Khi để trống ô Tên file, hậu tố luôn được thêm; khi bạn tự đặt tên, "
            "checkbox này quyết định có thêm hay không."
        )
        suffix_row = QHBoxLayout()
        suffix_row.addWidget(self.text_suffix_check)
        suffix_row.addStretch()
        self.result_view = QPlainTextEdit()
        self.result_view.setReadOnly(True)
        self.result_view.setMaximumHeight(140)
        result_header = QHBoxLayout()
        result_header.addWidget(QLabel("Kết quả:"))
        result_header.addStretch()
        self.text_preview_button = QPushButton("▶ Nghe thử")
        self.text_preview_button.setEnabled(False)
        self.text_preview_button.setToolTip(
            "Mở file audio kết quả bằng trình nghe nhạc mặc định của Windows."
        )
        self.text_open_folder_button = QPushButton("📂 Mở thư mục")
        self.text_open_folder_button.setEnabled(False)
        self.text_open_folder_button.setToolTip(
            "Mở thư mục chứa file audio kết quả trong Windows Explorer."
        )
        self.text_copy_path_button = QPushButton("⧉ Copy path")
        self.text_copy_path_button.setEnabled(False)
        self.text_copy_path_button.setToolTip(
            "Copy đường dẫn file audio kết quả vào clipboard."
        )
        self.text_copy_content_button = QPushButton("⧉ Copy content")
        self.text_copy_content_button.setEnabled(False)
        self.text_copy_content_button.setToolTip(
            "Copy đúng đoạn văn bản đã dùng để tạo file audio đang nghe thử."
        )
        result_header.addWidget(self.text_preview_button)
        result_header.addWidget(self.text_open_folder_button)
        result_header.addWidget(self.text_copy_path_button)
        result_header.addWidget(self.text_copy_content_button)
        text_progress_row = QHBoxLayout()
        self.text_job_label = QLabel("Sẵn sàng")
        self.text_job_label.setObjectName("hint")
        self.text_progress_bar = QProgressBar()
        self.text_progress_bar.setVisible(False)
        text_progress_row.addWidget(self.text_job_label, 1)
        text_progress_row.addWidget(self.text_progress_bar, 1)
        self.text_work_folder_button = QPushButton("📂 Thư mục làm việc")
        self.text_work_folder_button.setEnabled(False)
        self.text_work_folder_button.setToolTip("Mở các đoạn WAV và nhật ký đã lưu, kể cả khi lượt đang chạy hoặc cần tiếp tục.")
        text_progress_row.addWidget(self.text_work_folder_button)
        layout.addWidget(self.authoring_assist_bar)
        layout.addWidget(self.higgs_script_toolbar)
        layout.addLayout(pronunciation_row)
        layout.addWidget(self.text_input, 1)
        layout.addLayout(stem_row)
        layout.addLayout(dir_row)
        layout.addLayout(suffix_row)
        layout.addLayout(text_progress_row)
        layout.addLayout(result_header)
        layout.addWidget(self.result_view)
        self.generate_button.clicked.connect(self._generate_text)
        self.text_cancel_button.clicked.connect(self._cancel_text)
        self.text_resume_button.clicked.connect(self._resume_text)
        self.text_work_folder_button.clicked.connect(self._open_text_work_folder)
        self.text_preview_button.clicked.connect(self._preview_text_audio)
        self.text_open_folder_button.clicked.connect(self._open_text_result_folder)
        self.text_copy_path_button.clicked.connect(self._copy_text_result_path)
        self.text_copy_content_button.clicked.connect(self._copy_text_result_content)
        self.text_output_browse.clicked.connect(self._browse_text_output_dir)
        self.text_input.textChanged.connect(self._update_stem_placeholder)
        self.text_input.textChanged.connect(self._schedule_pronunciation_preview)
        return widget

    def _browse_text_output_dir(self) -> None:
        selected = QFileDialog.getExistingDirectory(
            self, "Chọn thư mục lưu audio", self.text_output_dir.text()
        )
        if selected:
            self.text_output_dir.setText(selected)

    def _update_stem_placeholder(self) -> None:
        """Show the auto-derived filename so the user knows the default stem."""
        preview = default_stem_from_text(self.text_input.toPlainText())
        self.output_stem.setPlaceholderText(
            f"Tự động: {preview}" if preview else "Tên file xuất (tùy chọn)"
        )

    def _open_text_result_folder(self) -> None:
        if self._last_text_result is None:
            return
        manifest = result_output_manifest(self._last_text_result)
        self._open_queue_path(
            lambda: self.ctrl.open_result_folder(manifest),
            "Đã mở thư mục kết quả",
        )

    def _open_text_work_folder(self) -> None:
        if self._text_work_dir is not None and self._text_work_dir.is_dir():
            open_path(self._text_work_dir)

    def _update_text_job_controls(self) -> None:
        self.text_work_folder_button.setEnabled(bool(self._text_work_dir and self._text_work_dir.is_dir()))
        self.text_resume_button.setEnabled(bool(
            self._managed_text_job_id and self._managed_text_state == "waiting" and not self._text_active
        ))

    def _restore_managed_text_job(self) -> None:
        from colin_remote_compute.client import ColabClient
        from colin_remote_compute.daemon import restore_settings
        try:
            client = ColabClient()
            saved_id = self.context.preferences.load().get("active_text_managed_job_id")
            records = [client.store.get(saved_id)] if saved_id else client.store.list(30)
            record = next((row for row in records if row["kind"] == "text" and row["status"] != "cancelled"), None)
            if record is None:
                return
            self._managed_text_job_id = record["job_id"]
            follow = record["status"] in {"running", "waiting", "cancelling"}
            recent = client.store.events(record["job_id"], 30 if follow else 1)
            if recent:
                self._managed_log_event_id = recent[0]["id"] - 1 if follow else recent[-1]["id"]
            if not self.text_input.toPlainText().strip():
                settings = restore_settings(record["payload"]["settings"])
                override = client.store.state(record["job_id"] + ":postprocessing", {})
                if override.get("music") is not None:
                    settings.narrative_pacing = dict(settings.narrative_pacing, music=override["music"])
                self.settings_panel.load_preferences(settings.to_preferences())
                self.text_input.setPlainText(record["payload"]["text"])
            self._refresh_managed_text_state()
        except (OSError, ValueError, KeyError):
            return

    def _refresh_managed_text_state(self) -> None:
        if not self._managed_text_job_id:
            return
        from colin_remote_compute.client import ColabClient
        try:
            client = ColabClient()
            record = client.store.get(self._managed_text_job_id)
            self._managed_text_state = record["status"]
            self._text_work_dir = client.work_dir(record["job_id"])
            self._text_verified_units = client.store.state(record["job_id"] + ":verified_units", 0)
        except (OSError, ValueError, KeyError):
            return
        self._update_text_job_controls()
        if not self._text_active:
            for row in client.store.read_events(record["job_id"], self._managed_log_event_id):
                self._managed_log_event_id = row["id"]
                if row["level"]:
                    self.context.log(row["message"], row["level"])
                elif row["message"].strip():
                    self.context.log(row["message"])
        if not self._text_active and record["status"] == "waiting":
            self.text_job_label.setText(f"Đã lưu {self._text_verified_units} đoạn · có thể tiếp tục")
            details = (
                f"Cần xử lý: {record['error'] or record['message']}\n"
                "Xử lý nguyên nhân ở trên rồi bấm Tiếp tục. Các đoạn đã xác minh được dùng lại."
            )
            if self.result_view.toPlainText() != details:
                self.result_view.setPlainText(details)
            self._sync_global_worker_status("paused", f"Đã lưu {self._text_verified_units} đoạn · có thể tiếp tục.")
        elif not self._text_active and record["status"] in {"queued", "running", "cancelling"}:
            message = client._progress_message(record)
            self.text_job_label.setText(message)
            self.text_progress_bar.setVisible(True)
            self.text_progress_bar.setValue(int(record["progress"]))
            details = f"{message}\n{self._text_verified_units} đoạn đã xác minh."
            if self.result_view.toPlainText() != details:
                self.result_view.setPlainText(details)
            self._sync_global_worker_status("processing", message)
        elif not self._text_active and record["status"] == "succeeded" and record["result"]:
            from omni_tts_shared.schemas import GenerateSpeechResult
            self._last_text_result = GenerateSpeechResult.model_validate(record["result"])
            details = labels.format_result(self._last_text_result)
            if self.result_view.toPlainText() != details:
                self.result_view.setPlainText(details)
            for button in (self.text_preview_button, self.text_open_folder_button,
                           self.text_copy_path_button, self.text_copy_content_button):
                button.setEnabled(True)
            self.text_progress_bar.setVisible(False)
            self.text_job_label.setText("Đã hoàn tất")
            self._sync_global_worker_status("ready", "Đã tạo giọng đọc.")

    def _copy_text_result_path(self) -> None:
        if self._last_text_result is None:
            return
        self._copy_manifest_path(result_output_manifest(self._last_text_result), "audio")

    def _copy_text_result_content(self) -> None:
        """Copy the exact text that produced the audio currently previewable."""
        if self._last_text_result is None or not self._active_text_source_text:
            return
        QApplication.clipboard().setText(self._active_text_source_text)
        self.context.log("Đã copy nội dung văn bản của kết quả.")

    def _build_queue_tab(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        filter_row = QHBoxLayout()
        self.filter_combo = QComboBox()
        for label, value in _FILTERS:
            self.filter_combo.addItem(label, value)
        self.queue_search = QLineEdit()
        self.queue_search.setPlaceholderText("Tìm theo tên file…")
        self.queue_preview_button = self._compact_button(
            "▶", "Phát audio kết quả bằng trình nghe nhạc mặc định."
        )
        self.queue_preview_button.setEnabled(False)
        self.queue_copy_audio_button = self._compact_button(
            "⧉ Audio", "Copy đường dẫn file audio kết quả."
        )
        self.queue_copy_srt_button = self._compact_button(
            "⧉ SRT", "Copy đường dẫn file phụ đề SRT kết quả."
        )
        self.queue_copy_audio_button.setEnabled(False)
        self.queue_copy_srt_button.setEnabled(False)
        self.delete_button = QPushButton("Xóa mục chọn")
        self.reset_button = QPushButton("Đặt lại")
        self.clear_button = QPushButton("Xóa tất cả")
        filter_row.addWidget(QLabel("Lọc:"))
        filter_row.addWidget(self.filter_combo)
        filter_row.addWidget(self.queue_search, 1)
        filter_row.addWidget(self.queue_preview_button)
        filter_row.addWidget(self.queue_copy_audio_button)
        filter_row.addWidget(self.queue_copy_srt_button)
        filter_row.addWidget(self.delete_button)
        filter_row.addWidget(self.reset_button)
        filter_row.addWidget(self.clear_button)
        layout.addLayout(filter_row)

        pronunciation_row = QHBoxLayout()
        self.queue_pronunciation_combo = QComboBox()
        self.queue_pronunciation_combo.setToolTip(
            "Theo Studio: dùng preset đang bật bên phải. Tắt: bỏ cách đọc riêng. "
            "Preset riêng: ghim preset cho các file đã chọn, không phụ thuộc Studio."
        )
        self.queue_pronunciation_selected = QPushButton("Áp dụng + quét mục chọn")
        self.queue_pronunciation_all = QPushButton("Áp dụng + quét tất cả")
        queue_pronunciation_manage = QPushButton("Quản lý preset…")
        self.queue_pronunciation_selected.clicked.connect(
            lambda: self._apply_queue_pronunciation(False)
        )
        self.queue_pronunciation_all.clicked.connect(
            lambda: self._apply_queue_pronunciation(True)
        )
        queue_pronunciation_manage.clicked.connect(
            lambda: self.context.show_page("pronunciation")
        )
        pronunciation_row.addWidget(QLabel("Cách đọc:"))
        pronunciation_row.addWidget(self.queue_pronunciation_combo, 1)
        pronunciation_row.addWidget(self.queue_pronunciation_selected)
        pronunciation_row.addWidget(self.queue_pronunciation_all)
        pronunciation_row.addWidget(queue_pronunciation_manage)
        layout.addLayout(pronunciation_row)

        self.queue_model = QueueTableModel()
        self.queue_table = _DropTableView()
        self.queue_table.setModel(self.queue_model)
        self.queue_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.queue_table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.queue_table.setItemDelegateForColumn(5, ProgressBarDelegate(self.queue_table))
        self.queue_table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        header = self.queue_table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(6, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(7, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(8, QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.queue_table, 1)
        self.queue_summary = QLabel("")
        self.queue_summary.setObjectName("hint")
        layout.addWidget(self.queue_summary)
        from omni_tts_ui_qt.widgets.file_runs import FileRunsWidget
        self.queue_runs = FileRunsWidget()
        self.queue_runs.settings_selected.connect(self._show_saved_queue_settings)
        self.queue_runs.resume_requested.connect(self._resume_queue_run)
        self.queue_runs.cpu_requested.connect(self._change_queue_cpu)
        layout.addWidget(self.queue_runs)
        action_bar = QHBoxLayout()
        self.queue_job_label = QLabel("Sẵn sàng")
        self.queue_job_label.setObjectName("hint")
        self.queue_progress_bar = QProgressBar()
        self.queue_progress_bar.setVisible(False)
        self.run_button = QPushButton("Chạy hàng đợi")
        self.run_button.setToolTip("Chạy các mục Chờ chạy và Cần chạy lại do nguồn hoặc thiết lập đã đổi.")
        self.run_button.setObjectName("primaryButton")
        self.run_selected_button = QPushButton("Chạy mục chọn")
        self.retry_button = QPushButton("Chạy lại lỗi")
        self.cancel_button = QPushButton("Hủy")
        self.cancel_button.setObjectName("dangerButton")
        self.cancel_button.setEnabled(False)
        self.run_button.clicked.connect(lambda: self._run_queue("pending"))
        self.run_selected_button.clicked.connect(lambda: self._run_queue("selected"))
        self.retry_button.clicked.connect(lambda: self._run_queue("failed"))
        self.cancel_button.clicked.connect(self._cancel)
        action_bar.addWidget(self.queue_job_label, 1)
        action_bar.addWidget(self.queue_progress_bar, 1)
        for button in (
            self.run_button,
            self.run_selected_button,
            self.retry_button,
            self.cancel_button,
        ):
            action_bar.addWidget(button)
        layout.addLayout(action_bar)

        self.filter_combo.currentIndexChanged.connect(self._refresh_queue)
        self.queue_search.textChanged.connect(self._refresh_queue)
        self.delete_button.clicked.connect(self._delete_selected)
        self.reset_button.clicked.connect(self._reset_selected)
        self.clear_button.clicked.connect(self._clear_queue)
        self.queue_preview_button.clicked.connect(self._preview_selected_queue_audio)
        self.queue_copy_audio_button.clicked.connect(
            lambda: self._copy_selected_queue_path("merged_audio")
        )
        self.queue_copy_srt_button.clicked.connect(
            lambda: self._copy_selected_queue_path("srt")
        )
        self.queue_table.paths_dropped.connect(self.queue.add_paths_async)
        self.queue_table.customContextMenuRequested.connect(self._queue_context_menu)
        self.queue_table.doubleClicked.connect(self._preview_queue_index)
        self.queue_table.selectionModel().selectionChanged.connect(
            self._update_queue_output_buttons
        )
        self.queue_table.selectionModel().selectionChanged.connect(self._queue_selection_changed)
        return widget

    def _build_history_tab(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        filter_row = QHBoxLayout()
        self.history_time_filter = QComboBox()
        for label, hours in _HISTORY_TIME_FILTERS:
            self.history_time_filter.addItem(label, hours)
        self.history_time_filter.setToolTip("Lọc lịch sử theo khoảng thời gian.")
        self.history_status_filter = QComboBox()
        for label, value in _HISTORY_STATUS_FILTERS:
            self.history_status_filter.addItem(label, value)
        self.history_status_filter.setToolTip("Lọc theo trạng thái xử lý.")
        self.history_type_filter = QComboBox()
        for label, value in _HISTORY_TYPE_FILTERS:
            self.history_type_filter.addItem(label, value)
        self.history_type_filter.setToolTip("Lọc theo nguồn: Văn bản hay File.")
        filter_row.addWidget(QLabel("Thời gian:"))
        filter_row.addWidget(self.history_time_filter)
        filter_row.addWidget(QLabel("Trạng thái:"))
        filter_row.addWidget(self.history_status_filter)
        filter_row.addWidget(QLabel("Loại:"))
        filter_row.addWidget(self.history_type_filter)
        filter_row.addStretch()
        layout.addLayout(filter_row)
        toolbar = QHBoxLayout()
        self.history_search = QLineEdit()
        self.history_search.setPlaceholderText("Tìm theo nguồn, giọng hoặc model…")
        self.history_preview_button = self._compact_button(
            "▶", "Phát lại audio của lịch sử đang chọn."
        )
        self.history_copy_audio_button = self._compact_button(
            "⧉ Audio", "Copy đường dẫn audio của lịch sử đang chọn."
        )
        self.history_copy_srt_button = self._compact_button(
            "⧉ SRT", "Copy đường dẫn SRT của lịch sử đang chọn."
        )
        self.history_delete_button = QPushButton("Xóa mục chọn")
        self.history_clear_button = QPushButton("Xóa lịch sử")
        for button in (
            self.history_preview_button,
            self.history_copy_audio_button,
            self.history_copy_srt_button,
        ):
            button.setEnabled(False)
        toolbar.addWidget(self.history_search, 1)
        toolbar.addWidget(self.history_preview_button)
        toolbar.addWidget(self.history_copy_audio_button)
        toolbar.addWidget(self.history_copy_srt_button)
        toolbar.addWidget(self.history_delete_button)
        toolbar.addWidget(self.history_clear_button)
        layout.addLayout(toolbar)

        self.history_model = HistoryTableModel()
        self.history_table = QTableView()
        self.history_table.setModel(self.history_model)
        self.history_table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.history_table.setSelectionMode(
            QAbstractItemView.SelectionMode.ExtendedSelection
        )
        self.history_table.setContextMenuPolicy(
            Qt.ContextMenuPolicy.CustomContextMenu
        )
        history_header = self.history_table.horizontalHeader()
        history_header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        history_header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        history_header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        history_header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        history_header.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        history_header.setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)
        history_header.setSectionResizeMode(6, QHeaderView.ResizeMode.Stretch)
        history_header.setSectionResizeMode(7, QHeaderView.ResizeMode.ResizeToContents)
        history_header.setSectionResizeMode(8, QHeaderView.ResizeMode.ResizeToContents)
        layout.addWidget(self.history_table, 1)
        self.history_summary = QLabel("")
        self.history_summary.setObjectName("hint")
        layout.addWidget(self.history_summary)

        self.history_search.textChanged.connect(self._refresh_history)
        self.history_time_filter.currentIndexChanged.connect(self._refresh_history)
        self.history_status_filter.currentIndexChanged.connect(self._refresh_history)
        self.history_type_filter.currentIndexChanged.connect(self._refresh_history)
        self.history_preview_button.clicked.connect(self._preview_history_audio)
        self.history_copy_audio_button.clicked.connect(
            lambda: self._copy_selected_history_path("audio")
        )
        self.history_copy_srt_button.clicked.connect(
            lambda: self._copy_selected_history_path("srt")
        )
        self.history_delete_button.clicked.connect(self._delete_history_selected)
        self.history_clear_button.clicked.connect(self._clear_history)
        self.history_table.doubleClicked.connect(
            lambda _index: self._preview_history_audio()
        )
        self.history_table.customContextMenuRequested.connect(
            self._history_context_menu
        )
        self.history_table.selectionModel().selectionChanged.connect(
            self._update_history_output_buttons
        )
        self._refresh_history()
        return widget

    @staticmethod
    def _compact_button(text: str, tooltip: str) -> QPushButton:
        button = QPushButton(text)
        button.setToolTip(tooltip)
        button.setMaximumWidth(76 if len(text) > 1 else 36)
        button.setMinimumWidth(32)
        return button

    # --- Wiring -------------------------------------------------------------

    def _wire(self) -> None:
        music=self.settings_panel.epub_options.music
        events=getattr(self.context,'music_events',None)
        if events:
            events.library_changed.connect(self._refresh_music_sources)
            events.preset_applied.connect(music.apply_preset)
            events.selection_applied.connect(music.apply_selection)
            music.manage_button.show()
            music.manage_button.clicked.connect(lambda:self.context.show_page('music'))
        self.settings_panel.settings_changed.connect(self._on_settings_changed)
        from omni_tts_ui_qt.saved_runs_loader import SavedRunsLoader
        queue = self.queue
        self._saved_runs_loader = SavedRunsLoader(lambda key: queue.file_runs.list(Path(key[1])), self)
        self._saved_runs_loader.loading.connect(self._saved_runs_loading)
        self._saved_runs_loader.ready.connect(self._saved_runs_ready)
        self._saved_runs_loader.failed.connect(self._saved_runs_failed)
        self._queue_refresh_timer = QTimer(self)
        self._queue_refresh_timer.setSingleShot(True)
        self._queue_refresh_timer.setInterval(100)
        self._queue_refresh_timer.timeout.connect(self._refresh_queue)
        self.queue.items_changed.connect(self._schedule_queue_refresh)
        self.queue.log.connect(self.context.log)
        self.queue.progress_log.connect(self.context.log)
        self.queue.worker_status.connect(self._on_queue_worker_status)
        self.queue.progress.connect(self._on_queue_progress)
        self.queue.run_state_changed.connect(self._on_run_state)
        self.queue.history_changed.connect(self._refresh_history)
        self._settings_timer = QTimer(self)
        self._settings_timer.setSingleShot(True)
        self._settings_timer.setInterval(400)
        self._settings_timer.timeout.connect(self._apply_settings_change)
        self._pronunciation_timer = QTimer(self)
        self._pronunciation_timer.setSingleShot(True)
        self._pronunciation_timer.setInterval(250)
        self._pronunciation_timer.timeout.connect(self._refresh_pronunciation_preview)

    def _refresh_music_sources(self):
        self.settings_panel.epub_options.music.refresh()
        self._on_settings_changed()

    def _on_settings_changed(self) -> None:
        if self._queue_settings_loading:
            return
        if self._queue_new_settings is not None:
            self._queue_new_settings = self.settings_panel.current_settings().to_snapshot()
        self._settings_timer.start()
        self._schedule_pronunciation_preview()

    def _schedule_pronunciation_preview(self) -> None:
        timer = getattr(self, "_pronunciation_timer", None)
        if timer is not None:
            timer.start()

    def _refresh_pronunciation_preview(self) -> None:
        loader = getattr(self.ctrl, "preview_pronunciation", None)
        if not callable(loader):
            self.text_input.setExtraSelections([])
            return
        selection = self.settings_panel.current_settings().to_request("x").pronunciation
        try:
            analysis = loader(self.text_input.toPlainText(), selection)
        except Exception as error:
            self.text_input.setExtraSelections([])
            self.pronunciation_status.setText(f"Không phân tích được cách đọc: {error}")
            return
        highlights = []
        for match in analysis.matches:
            extra = QTextEdit.ExtraSelection()
            cursor = self.text_input.textCursor()
            cursor.setPosition(match.start)
            cursor.setPosition(match.end, QTextCursor.MoveMode.KeepAnchor)
            extra.cursor = cursor
            extra.format = QTextCharFormat()
            extra.format.setBackground(QColor("#5b21b6"))
            extra.format.setForeground(QColor("#ffffff"))
            extra.format.setToolTip(
                f"{match.written} → {match.spoken} · {match.preset_name}"
            )
            highlights.append(extra)
        self.text_input.setExtraSelections(highlights)
        details = analysis_details(analysis, limit=12)
        summary = analysis_summary(analysis)
        self.pronunciation_status.setText(
            f"{summary}\n{details}" if details else summary
        )

    def _apply_settings_change(self) -> None:
        if self.settings_panel.current_model_id() != self._current_model_id:
            self._refresh_sidebar()
        self._sync_higgs_script_toolbar()
        if not self.queue.is_running():
            self.queue.mark_settings_outdated(self.settings_panel.current_settings())
        # Persist after the same short debounce used for queue invalidation, so
        # changing a spin box survives an app crash/restart instead of waiting
        # until the main window closes normally.
        data = self.context.preferences.load()
        self.save_preferences(data)
        self.context.preferences.save(data)

    def _sync_higgs_script_toolbar(self) -> None:
        policy = self.ctrl.control_policy(
            self.settings_panel.current_model_id()
        )
        self.higgs_script_toolbar.setVisible(bool(policy.higgs_script))
        authoring_policy = self.ctrl.authoring_policy(
            self.settings_panel.current_model_id()
        )
        self.authoring_assist_bar.apply_policy(authoring_policy)

    def _open_authoring_director(self) -> None:
        text = self.text_input.toPlainText()
        if not text.strip():
            QMessageBox.information(
                self,
                "AI đạo diễn",
                "Hãy nhập nội dung cần đọc trước khi phân tích.",
            )
            return
        settings = self.settings_panel.current_settings()
        policy = self.ctrl.authoring_policy(settings.model_id)
        if not policy.supported:
            QMessageBox.information(
                self,
                "AI đạo diễn",
                policy.tooltip,
            )
            return
        if not policy.configured:
            QMessageBox.information(
                self,
                "Chưa cấu hình Gemini",
                policy.tooltip,
            )
            self.context.show_page("ai_api")
            return
        resolution = self.ctrl.resolve_authoring_source(
            text,
            policy.dialect_id,
        )
        if resolution.note:
            self.context.log(f"[AI] {resolution.note}")
        dialog = AuthoringDirectorDialog(
            self.context,
            source_text=resolution.source_text,
            settings=settings,
            dialect_id=policy.dialect_id,
            source_note=resolution.note,
            parent=self,
        )
        if (
            dialog.exec() == QDialog.DialogCode.Accepted
            and dialog.selected_text
        ):
            cursor = self.text_input.textCursor()
            cursor.beginEditBlock()
            cursor.select(QTextCursor.SelectionType.Document)
            cursor.insertText(dialog.selected_text)
            cursor.endEditBlock()
            self.text_input.setTextCursor(cursor)
            self.context.log(
                "Đã áp dụng phương án AI vào tab Văn bản; có thể Undo để quay lại."
            )

    def _insert_higgs_token(self, token: str) -> None:
        cursor = self.text_input.textCursor()
        cursor.insertText(token)
        self.text_input.setTextCursor(cursor)
        self.text_input.setFocus()

    def _validate_higgs_script(self) -> None:
        analysis = self.ctrl.analyze_higgs_script(
            self.text_input.toPlainText()
        )
        detail = analysis.summary
        if analysis.issues:
            detail += "\n\n" + "\n".join(
                f"- Vị trí {issue.offset + 1}: {issue.message}"
                for issue in analysis.issues[:12]
            )
            if len(analysis.issues) > 12:
                detail += f"\n- … và {len(analysis.issues) - 12} vấn đề khác."
        QMessageBox.information(self, "Kiểm tra Higgs Script", detail)

    def _preview_higgs_requests(self) -> None:
        try:
            chunks = self.ctrl.preview_higgs_script(
                self.text_input.toPlainText(),
                self.settings_panel.current_settings(),
            )
        except Exception as error:
            QMessageBox.warning(self, "Không xem trước được", str(error))
            return
        if not chunks:
            QMessageBox.information(
                self, "Higgs request", "Chưa có nội dung để biên dịch."
            )
            return
        preview = "\n\n".join(
            f"REQUEST {index}/{len(chunks)}\n{chunk}"
            for index, chunk in enumerate(chunks[:20], start=1)
        )
        if len(chunks) > 20:
            preview += f"\n\n… còn {len(chunks) - 20} request."
        dialog = QMessageBox(self)
        dialog.setWindowTitle("Higgs request sau khi chia")
        dialog.setText(
            f"Đã biên dịch thành {len(chunks)} request. "
            "Mở “Show Details” để kiểm tra delivery state và ranh giới chunk."
        )
        dialog.setDetailedText(preview)
        dialog.exec()

    # --- Queue tab actions --------------------------------------------------

    def _add_files(self) -> None:
        patterns = " ".join(f"*{ext}" for ext in SUPPORTED_TEXT_EXTENSIONS)
        files, _ = QFileDialog.getOpenFileNames(self, "Chọn file nguồn", "", f"Văn bản ({patterns})")
        if files:
            self.queue.add_paths_async([Path(f) for f in files])
            self.tabs.setCurrentIndex(1)

    def _import_epub(self) -> None:
        filename, _ = QFileDialog.getOpenFileName(self, "Chọn sách EPUB", "", "EPUB (*.epub)")
        if not filename:
            return
        try:
            book = read_epub(Path(filename))
            dialog = EpubImportDialog(book, self.settings_panel.epub_options.options(), self,
                                      create_srt=self.settings_panel.output_srt.isChecked(),
                                      srt_granularity=self.settings_panel.srt_granularity.currentData())
            if dialog.exec() == QDialog.DialogCode.Accepted:
                self.settings_panel.epub_options.set_options(dialog.editor.options())
                self.settings_panel.output_srt.setChecked(dialog.create_srt.isChecked())
                self.settings_panel._set_combo(
                    self.settings_panel.srt_granularity, dialog.srt_granularity.currentData()
                )
                self.settings_panel._emit_changed()
                self.queue.add_paths_async([Path(filename)])
                self.tabs.setCurrentIndex(1)
        except Exception as exc:
            QMessageBox.warning(self, "Không nhập được EPUB", str(exc))

    def _add_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Chọn thư mục nguồn")
        if folder:
            self.queue.add_paths_async([Path(folder)])
            self.tabs.setCurrentIndex(1)

    def _paste_paths(self) -> None:
        """Read paths straight from the clipboard into the queue — no dialog.

        Scanning runs off the GUI thread so pasting hundreds of paths stays
        responsive.
        """
        clipboard_text = QApplication.clipboard().text()
        paths = parse_path_text(clipboard_text)
        if not paths:
            self.context.log(
                "Clipboard chưa có đường dẫn file hợp lệ. Hãy copy đường dẫn "
                "file/thư mục rồi bấm lại."
            )
            return
        self.queue.add_paths_async(paths)
        self.tabs.setCurrentIndex(1)

    def _paste_text_job(self) -> None:
        self.tabs.setCurrentIndex(0)
        self.text_input.setFocus()

    def _selected_item_ids(self) -> list[str]:
        ids: list[str] = []
        for index in self.queue_table.selectionModel().selectedRows():
            item = self.queue_model.item_at(index.row())
            if item:
                ids.append(item.item_id)
        return ids

    def _selected_queue_item(self):
        rows = self.queue_table.selectionModel().selectedRows()
        if len(rows) != 1:
            return None
        return self.queue_model.item_at(rows[0].row())

    def _update_queue_output_buttons(self, *_args) -> None:
        item = self._selected_queue_item()
        done = bool(item and item.status == FileQueueStatus.DONE)
        audio_path = (
            item.output_manifest.preferred_audio_path()
            if done and item is not None
            else None
        )
        srt = (
            item.output_manifest.preferred_srt_path()
            if done and item is not None
            else None
        )
        self.queue_preview_button.setEnabled(audio_path is not None)
        self.queue_copy_audio_button.setEnabled(audio_path is not None)
        self.queue_copy_srt_button.setEnabled(srt is not None)

    def _delete_selected(self) -> None:
        self.queue.delete(self._selected_item_ids())

    def _reset_selected(self) -> None:
        self.queue.reset(self._selected_item_ids())

    def _clear_queue(self) -> None:
        if QMessageBox.question(self, "Xóa tất cả", "Xóa toàn bộ hàng đợi?") == QMessageBox.StandardButton.Yes:
            self.queue.clear()

    def _refresh_queue_pronunciation_choices(self) -> None:
        if not hasattr(self, "queue_pronunciation_combo"):
            return
        current = self.queue_pronunciation_combo.currentData()
        getter = getattr(self.ctrl, "pronunciation_presets", None)
        try:
            presets = list(getter()) if callable(getter) else []
        except Exception as error:
            presets = []
            self.context.log(f"Không tải được preset cách đọc: {error}")

        combo = self.queue_pronunciation_combo
        combo.blockSignals(True)
        combo.clear()
        combo.addItem(
            "Theo preset đang chọn trong Studio",
            (FileQueuePronunciationMode.INHERIT.value, ()),
        )
        combo.addItem(
            "Tắt cách đọc cho mục hàng đợi",
            (FileQueuePronunciationMode.OFF.value, ()),
        )
        self._queue_pronunciation_preset_names = {}
        for preset in presets:
            self._queue_pronunciation_preset_names[preset.preset_id] = preset.name
            combo.addItem(
                f"Preset riêng: {preset_label(preset)}",
                (FileQueuePronunciationMode.PRESET.value, (preset.preset_id,)),
            )
        restore_index = combo.findData(current)
        combo.setCurrentIndex(restore_index if restore_index >= 0 else 0)
        combo.blockSignals(False)

    def _apply_queue_pronunciation(self, all_items: bool) -> None:
        if self.queue.is_running():
            QMessageBox.information(
                self,
                "Hàng đợi đang chạy",
                "Hãy đợi hàng đợi hoàn tất trước khi đổi cách đọc.",
            )
            return
        if all_items:
            item_ids = [
                item.item_id
                for item in self.queue.items()
                if item.status != FileQueueStatus.RUNNING
            ]
        else:
            item_ids = self._selected_item_ids()
        if not item_ids:
            QMessageBox.information(
                self,
                "Chưa có mục để áp dụng",
                "Hãy chọn ít nhất một file trong hàng đợi.",
            )
            return

        data = self.queue_pronunciation_combo.currentData()
        if not isinstance(data, tuple) or len(data) != 2:
            QMessageBox.warning(self, "Cách đọc", "Lựa chọn cách đọc không hợp lệ.")
            return
        mode, preset_ids = data
        studio_selection = self.settings_panel.current_settings().to_request("x").pronunciation
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self.queue.set_pronunciation_binding(
                item_ids,
                mode=mode,
                preset_ids=list(preset_ids),
                studio_selection=studio_selection,
            )
        except Exception as error:
            QMessageBox.warning(self, "Không áp dụng được cách đọc", str(error))
        finally:
            QApplication.restoreOverrideCursor()

    def _schedule_queue_refresh(self):
        if not self._queue_refresh_timer.isActive():
            self._queue_refresh_timer.start()

    def _refresh_queue(self) -> None:
        from PySide6.QtCore import QItemSelectionModel
        selected = set(self._selected_item_ids())
        status_filter = self.filter_combo.currentData() if hasattr(self, "filter_combo") else "all"
        needle = self.queue_search.text() if hasattr(self, "queue_search") else ""
        items = []
        counts: dict = {}
        for item in self.queue.items():
            counts[item.status] = counts.get(item.status, 0) + 1
            if status_filter and status_filter != "all" and item.status.value != status_filter:
                continue
            if not matches_search(item.source_path.name, needle):
                continue
            items.append(item)
        self._queue_refreshing = True
        try:
            self.queue_model.set_items(items, self._queue_pronunciation_preset_names)
            selection = self.queue_table.selectionModel()
            for row, item in enumerate(items):
                if item.item_id in selected or (not selected and len(items) == 1):
                    selection.select(self.queue_model.index(row, 0),
                        QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows)
        finally:
            self._queue_refreshing = False
        self._queue_selection_changed()
        self._update_queue_output_buttons()
        total = sum(counts.values())
        done = counts.get(FileQueueStatus.DONE, 0)
        failed = counts.get(FileQueueStatus.FAILED, 0)
        self.queue_summary.setText(
            f"Hiển thị {len(items)}/{total} · Thành công {done} · Lỗi {failed}"
        )

    def _queue_selection_changed(self, *_args):
        if self._queue_refreshing:
            return
        item = self._selected_queue_item()
        key = (item.item_id, str(item.source_path)) if item is not None else None
        self._saved_runs_loader.request(key)
        self.queue_runs.set_busy(self._queue_active, self.queue.active_managed_job_id)

    def _saved_runs_loading(self, key):
        if key is None:
            self.queue_runs.set_runs("", [])
        else:
            self.queue_runs.set_loading(key[0])

    def _saved_runs_ready(self, key, runs):
        item = self._selected_queue_item()
        if item is None or key != (item.item_id, str(item.source_path)):
            return
        self.queue_runs.set_runs(item.item_id, runs)
        self.queue_runs.set_busy(self._queue_active, self.queue.active_managed_job_id)

    def _saved_runs_failed(self, key, error):
        item = self._selected_queue_item()
        if item is not None and key == (item.item_id, str(item.source_path)):
            self.queue_runs.settings_error(f"Không đọc được lượt đã lưu: {error}")

    def _queue_tab_changed(self, index):
        self._show_saved_queue_settings(self.queue_runs.selected_run if index == 1 else None)

    def _show_saved_queue_settings(self, run):
        if run is not None and hasattr(self, "tabs") and self.tabs.currentIndex() != 1:
            return
        if self._queue_settings_loading:
            return
        self._queue_settings_loading = True
        if hasattr(self, "_settings_timer"):
            self._settings_timer.stop()
        try:
            if run is None:
                self.settings_panel.remote_compute_group.set_saved_target(None)
                if self._queue_new_settings is not None:
                    self.settings_panel.load_preferences(self._queue_new_settings)
                    self._queue_new_settings = None
                return
            if self._queue_new_settings is None:
                self._queue_new_settings = self.settings_panel.current_settings().to_snapshot()
            self.settings_panel.load_preferences(run.settings_snapshot)
            self.settings_panel.remote_compute_group.set_saved_target(run.execution or None)
            mismatches = restore_setting_mismatches(run.settings, self.settings_panel.current_settings(), semantic_defaults=True)
            if mismatches:
                raise ValueError("Không hiển thị đúng thiết lập đã lưu: " + ", ".join(mismatches))
        except Exception as error:
            self.queue_runs.settings_error(str(error))
        finally:
            self._queue_settings_loading = False

    def _resume_queue_run(self, run):
        ids = self._selected_item_ids()
        if run is None or len(ids) != 1:
            return
        try:
            current = self.queue.file_runs.validate_resume(run.run_id, self.queue.store.get(ids[0]).source_path)
            self._show_saved_queue_settings(current)
            if self.queue_runs.has_error:
                return
            self.queue.resume(ids[0], current.run_id)
        except Exception as error:
            self.queue_runs.settings_error(str(error))

    def _change_queue_cpu(self, run):
        if run is None or not run.managed_job_id:
            return
        from colin_remote_compute.ui.cpu_execution_dialog import CpuExecutionDialog
        try:
            dialog = CpuExecutionDialog(self.queue.file_runs.client, run.managed_job_id, self)
            dialog.exec()
            self._queue_selection_changed()
        except Exception as error:
            self.queue_runs.settings_error(str(error))

    def _queue_context_menu(self, position) -> None:
        index = self.queue_table.indexAt(position)
        item = self.queue_model.item_at(index.row()) if index.isValid() else None
        if item is None:
            return
        if not self.queue_table.selectionModel().isRowSelected(
            index.row(), index.parent()
        ):
            self.queue_table.selectRow(index.row())
        menu = QMenu(self)
        menu.addAction(
            "Mở file nguồn để sửa",
            lambda: self._open_queue_path(
                lambda: self.ctrl.open_source_file(item.source_path),
                "Đã mở file nguồn",
            ),
        )
        menu.addAction(
            "Mở thư mục file nguồn",
            lambda: self._open_queue_path(
                lambda: self.ctrl.open_source_folder(item.source_path),
                "Đã mở thư mục file nguồn",
            ),
        )
        menu.addSeparator()
        if item.status == FileQueueStatus.DONE:
            menu.addAction("▶ Phát audio", lambda: self._preview_queue_audio(item))
            menu.addAction(
                "Mở thư mục kết quả",
                lambda: self._open_queue_path(
                    lambda: self.ctrl.open_result_folder(item.output_manifest),
                    "Đã mở thư mục kết quả",
                ),
            )
            menu.addAction(
                "Copy đường dẫn audio",
                lambda: self._copy_manifest_path(item.output_manifest, "audio"),
            )
            menu.addAction(
                "Copy đường dẫn SRT",
                lambda: self._copy_manifest_path(item.output_manifest, "srt"),
            )
            menu.addSeparator()
        menu.addAction("Chạy lại", lambda: self._run_selected_context())
        menu.addAction("Đặt lại trạng thái", self._reset_selected)
        menu.addAction("Xóa", self._delete_selected)
        menu.exec(self.queue_table.viewport().mapToGlobal(position))

    def _run_selected_context(self) -> None:
        self._run_queue("selected")

    def _preview_selected_queue_audio(self) -> None:
        item = self._selected_queue_item()
        if item is not None:
            self._preview_queue_audio(item)

    def _preview_queue_index(self, index) -> None:
        item = self.queue_model.item_at(index.row()) if index.isValid() else None
        if item and item.status == FileQueueStatus.DONE:
            self._preview_queue_audio(item)

    def _preview_queue_audio(self, item) -> None:
        self._play_audio(lambda: self.ctrl.play_queue_audio(item.output_manifest))

    def _open_queue_path(self, action, success_message: str) -> None:
        try:
            path = action()
        except Exception as error:
            QMessageBox.warning(self, "Không mở được đường dẫn", str(error))
            return
        self.context.log(f"{success_message}: {path}")

    def _copy_selected_queue_path(self, kind: str) -> None:
        item = self._selected_queue_item()
        if item is not None:
            self._copy_manifest_path(item.output_manifest, kind)

    def _copy_manifest_path(self, manifest, kind: str) -> None:
        path = (
            manifest.preferred_audio_path()
            if kind == "audio" or kind == "merged_audio"
            else manifest.preferred_srt_path()
        )
        if path is None:
            QMessageBox.information(
                self, "Chưa có kết quả", f"Không có đường dẫn {kind.upper()} để copy."
            )
            return
        QApplication.clipboard().setText(str(path))
        self.context.log(f"Đã copy đường dẫn: {path}")

    # --- History tab actions ------------------------------------------------

    def _refresh_history(self, *_args) -> None:
        if not hasattr(self, "history_search"):
            return
        needle = self.history_search.text()
        cutoff = self._history_time_cutoff()
        status_filter = self.history_status_filter.currentData()
        type_filter = self.history_type_filter.currentData()
        profile_names = {
            profile_id: name
            for name, profile_id in self.ctrl.voice_profile_choices()
        }
        self.history_model.set_profile_names(profile_names)
        entries = self.history_store.list_entries()
        visible = [
            entry
            for entry in entries
            if self._history_entry_visible(
                entry, needle, cutoff, status_filter, type_filter, profile_names
            )
        ]
        self.history_model.set_items(visible)
        self.history_summary.setText(
            f"Hiển thị {len(visible)}/{len(entries)} lần xử lý gần nhất"
        )
        self._update_history_output_buttons()

    def _history_time_cutoff(self) -> datetime | None:
        hours = int(self.history_time_filter.currentData() or 0)
        if hours <= 0:
            return None
        return datetime.now() - timedelta(hours=hours)

    def _history_entry_visible(
        self, entry, needle, cutoff, status_filter, type_filter, profile_names
    ) -> bool:
        if status_filter and status_filter != "all" and entry.status.value != status_filter:
            return False
        if type_filter and type_filter != "all" and entry.mode != type_filter:
            return False
        if cutoff is not None:
            try:
                created = datetime.fromisoformat(entry.created_at)
            except (TypeError, ValueError):
                created = None
            if created is not None and created < cutoff:
                return False
        haystack = " ".join(
            (
                entry.source_label,
                str(entry.source_path or ""),
                entry.model_id,
                entry.provider_id,
                history_voice_label(entry, profile_names),
                history_language_label(entry),
            )
        )
        return matches_search(haystack, needle)

    def _selected_history_entries(self):
        rows = self.history_table.selectionModel().selectedRows()
        return [
            item
            for index in rows
            if (item := self.history_model.item_at(index.row())) is not None
        ]

    def _selected_history_entry(self):
        entries = self._selected_history_entries()
        return entries[0] if len(entries) == 1 else None

    def _update_history_output_buttons(self, *_args) -> None:
        entry = self._selected_history_entry()
        audio_path = (
            entry.output_manifest.preferred_audio_path()
            if entry is not None
            else None
        )
        playable_audio = (
            entry.output_manifest.preferred_audio_path(existing_only=True)
            if entry is not None
            else None
        )
        srt = (
            entry.output_manifest.preferred_srt_path()
            if entry is not None
            else None
        )
        self.history_preview_button.setEnabled(playable_audio is not None)
        self.history_copy_audio_button.setEnabled(audio_path is not None)
        self.history_copy_srt_button.setEnabled(srt is not None)

    def _preview_history_audio(self) -> None:
        entry = self._selected_history_entry()
        if entry is not None:
            self._play_audio(
                lambda: self.ctrl.play_queue_audio(entry.output_manifest)
            )

    def _history_context_menu(self, position) -> None:
        index = self.history_table.indexAt(position)
        entry = self.history_model.item_at(index.row()) if index.isValid() else None
        if entry is None:
            return
        if not self.history_table.selectionModel().isRowSelected(
            index.row(), index.parent()
        ):
            self.history_table.selectRow(index.row())
        menu = QMenu(self)
        menu.addAction(
            "Xem toàn bộ setting đã dùng",
            lambda: self._show_history_settings(entry),
        )
        if entry.mode == "file":
            menu.addAction(
                "Mở file nguồn để sửa",
                lambda: self._open_queue_path(
                    lambda: self.ctrl.open_source_file(entry.source_path),
                    "Đã mở file nguồn",
                ),
            )
            menu.addAction(
                "Mở thư mục file nguồn",
                lambda: self._open_queue_path(
                    lambda: self.ctrl.open_source_folder(entry.source_path),
                    "Đã mở thư mục file nguồn",
                ),
            )
            menu.addAction(
                "Khôi phục vào Hàng đợi file",
                lambda: self._restore_history_entry(entry),
            )
        else:
            menu.addAction(
                "Khôi phục vào tab Văn bản",
                lambda: self._restore_history_entry(entry),
            )
        if not entry.output_manifest.is_empty():
            menu.addSeparator()
            menu.addAction(
                "▶ Phát audio", lambda: self._play_history_entry(entry)
            )
            menu.addAction(
                "Mở thư mục kết quả",
                lambda: self._open_queue_path(
                    lambda: self.ctrl.open_result_folder(entry.output_manifest),
                    "Đã mở thư mục kết quả",
                ),
            )
            menu.addAction(
                "Copy đường dẫn audio",
                lambda: self._copy_manifest_path(entry.output_manifest, "audio"),
            )
            menu.addAction(
                "Copy đường dẫn SRT",
                lambda: self._copy_manifest_path(entry.output_manifest, "srt"),
            )
        menu.addSeparator()
        menu.addAction("Xóa khỏi lịch sử", self._delete_history_selected)
        menu.exec(self.history_table.viewport().mapToGlobal(position))

    def _play_history_entry(self, entry) -> None:
        self._play_audio(lambda: self.ctrl.play_queue_audio(entry.output_manifest))

    def _show_history_settings(self, entry) -> None:
        dialog = QDialog(self)
        dialog.setWindowTitle(f"Setting lịch sử · {entry.source_label}")
        dialog.resize(760, 620)
        layout = QVBoxLayout(dialog)
        content = QPlainTextEdit()
        content.setReadOnly(True)
        content.setPlainText(format_history_settings(entry))
        layout.addWidget(content, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        dialog.exec()

    def _restore_history_entry(self, entry) -> None:
        try:
            plan = build_history_restore_plan(entry)
            self.settings_panel.load_preferences(plan.settings.to_snapshot())
            actual = self.settings_panel.current_settings()
            mismatches = restore_setting_mismatches(plan.settings, actual)
            if mismatches:
                raise ValueError(
                    "Không thể áp dụng chính xác các setting: "
                    + ", ".join(mismatches)
                )
            if plan.mode == "file" and plan.source_path is not None:
                item = self.queue.prepare_source_for_rerun(plan.source_path)
                self.tabs.setCurrentIndex(1)
                self._refresh_queue()
                self._select_queue_item(item.item_id)
                message = (
                    f"Đã khôi phục setting và đưa {plan.source_label} vào hàng đợi."
                )
            else:
                self.text_input.setPlainText(plan.source_text)
                self.output_stem.setText(plan.settings.output_stem or "")
                self.text_output_dir.setText(
                    str(plan.settings.output_dir) if plan.settings.output_dir else ""
                )
                self.tabs.setCurrentIndex(0)
                self.text_input.setFocus()
                message = "Đã khôi phục nội dung và toàn bộ setting vào tab Văn bản."
        except Exception as error:
            QMessageBox.warning(self, "Không khôi phục được lịch sử", str(error))
            return
        self._on_settings_changed()
        self.context.log(message)

    def _select_queue_item(self, item_id: str) -> None:
        for row in range(self.queue_model.rowCount()):
            item = self.queue_model.item_at(row)
            if item is not None and item.item_id == item_id:
                self.queue_table.selectRow(row)
                self.queue_table.scrollTo(self.queue_model.index(row, 0))
                break

    def _copy_selected_history_path(self, kind: str) -> None:
        entry = self._selected_history_entry()
        if entry is not None:
            self._copy_manifest_path(entry.output_manifest, kind)

    def _delete_history_selected(self) -> None:
        entries = self._selected_history_entries()
        if not entries:
            return
        self.history_store.delete([entry.history_id for entry in entries])
        self._refresh_history()

    def _clear_history(self) -> None:
        if (
            QMessageBox.question(
                self, "Xóa lịch sử", "Xóa toàn bộ lịch sử xử lý?"
            )
            != QMessageBox.StandardButton.Yes
        ):
            return
        removed = self.history_store.clear()
        self.context.log(f"Đã xóa {removed} mục lịch sử.")
        self._refresh_history()

    # --- Running ------------------------------------------------------------

    def _run_queue(self, scope: str) -> None:
        settings = self.settings_panel.current_settings()
        try:
            self.queue.run(scope, settings, self._selected_item_ids())
        except Exception as error:
            QMessageBox.warning(self, "Không chạy được hàng đợi", str(error))

    def _cancel(self) -> None:
        self.queue.cancel()

    def _on_queue_progress(self, percent: float, message: str) -> None:
        if percent < 0:
            self.queue_progress_bar.setVisible(False)
            self.queue_job_label.setText("Sẵn sàng")
            return
        self.queue_progress_bar.setVisible(True)
        self.queue_progress_bar.setValue(
            int(max(0.0, min(1.0, percent)) * 100)
        )
        self.queue_job_label.setText(message)

    def _on_run_state(self, running: bool) -> None:
        self._queue_active = running
        self.queue_runs.set_busy(running, self.queue.active_managed_job_id)
        self.cancel_button.setEnabled(running)
        for button in (self.run_button, self.run_selected_button, self.retry_button):
            button.setEnabled(not running)
        for control in (
            self.queue_pronunciation_combo,
            self.queue_pronunciation_selected,
            self.queue_pronunciation_all,
        ):
            control.setEnabled(not running)
        self._sync_global_worker_status()

    def _on_queue_worker_status(self, status: str, message: str) -> None:
        self._queue_status_message = message
        self._sync_global_worker_status(status, message)

    def _sync_global_worker_status(
        self, fallback_status: str = "ready", fallback_message: str = "Sẵn sàng"
    ) -> None:
        queue_running = self._queue_active
        text_running = self._text_active
        if queue_running and text_running:
            self.context.set_worker_status(
                "processing", "Đang chạy độc lập: Văn bản + Hàng đợi"
            )
        elif queue_running:
            self.context.set_worker_status(
                "processing", self._queue_status_message or "Đang chạy hàng đợi…"
            )
        elif text_running:
            self.context.set_worker_status(
                "processing", self._text_status_message or "Đang tạo giọng đọc…"
            )
        else:
            self.context.set_worker_status(fallback_status, fallback_message)

    # --- Text generation ----------------------------------------------------

    def _generate_text(self) -> None:
        if self._text_active:
            return
        text = self.text_input.toPlainText().strip()
        if not text:
            QMessageBox.information(self, "Thiếu nội dung", "Bạn chưa nhập nội dung cần đọc.")
            return
        settings = self.settings_panel.current_settings()
        stem = self.output_stem.text().strip()
        if stem:
            settings.output_stem = stem
        output_dir = self.text_output_dir.text().strip()
        if output_dir:
            settings.output_dir = Path(output_dir)
        # Blank name (auto) always gets the suffix; a typed name follows the box.
        settings.append_stem_suffix = (not stem) or self.text_suffix_check.isChecked()
        self._active_text_settings = settings
        self._active_text_char_count = len(text)
        self._active_text_source_label = (
            stem or default_stem_from_text(text) or "Văn bản trực tiếp"
        )
        self._active_text_source_text = text
        self._last_text_result = None
        self._managed_text_job_id = ""
        self._managed_text_state = ""
        self._text_work_dir = None
        self._text_verified_units = 0
        self.text_preview_button.setEnabled(False)
        self.text_open_folder_button.setEnabled(False)
        self.text_copy_path_button.setEnabled(False)
        self.text_copy_content_button.setEnabled(False)
        self._text_worker = GenerationWorker(self.ctrl, "text", settings, text=text)
        self._start_text_worker()

    def _resume_text(self) -> None:
        if self._text_active or not self._managed_text_job_id:
            return
        from colin_remote_compute.client import ColabClient
        from colin_remote_compute.daemon import restore_settings
        try:
            record = ColabClient().store.get(self._managed_text_job_id)
            settings = restore_settings(record["payload"]["settings"])
            current = self.settings_panel.current_settings()
            settings.narrative_pacing = dict(settings.narrative_pacing, music=current.narrative_pacing.get("music", {}))
        except (OSError, ValueError, KeyError) as error:
            QMessageBox.warning(self, "Chưa tiếp tục được", str(error))
            return
        self._active_text_settings = settings
        self._active_text_source_text = record["payload"]["text"]
        self._active_text_char_count = len(self._active_text_source_text)
        self._active_text_source_label = settings.output_stem or default_stem_from_text(self._active_text_source_text)
        self._text_worker = GenerationWorker(self.ctrl, "resume_text", settings,
                                             managed_job_id=self._managed_text_job_id)
        self._start_text_worker()

    def _start_text_worker(self) -> None:
        self._text_worker.progress_event.connect(self._on_text_progress)
        self._text_worker.completed.connect(self._on_text_done)
        self._text_worker.failed.connect(self._on_text_failed)
        self._text_worker.cancelled.connect(self._on_text_cancelled)
        self.generate_button.setEnabled(False)
        self.generate_button.setText("Đang xử lý…")
        self.text_cancel_button.setEnabled(True)
        self._text_active = True
        self._text_cancelling = False
        self._text_status_message = "Đang chuẩn bị tác vụ tạo giọng…"
        self.text_progress_bar.setVisible(True)
        self.text_progress_bar.setValue(0)
        self.text_job_label.setText(self._text_status_message)
        self._sync_global_worker_status()
        self.context.log(self._text_status_message)
        self.result_view.setPlainText("Đang xử lý…")
        self._text_worker.start()
        self._update_text_job_controls()

    def _cancel_text(self) -> None:
        if self._text_worker is not None and not self._text_cancelling:
            self._text_cancelling = True
            self.generate_button.setText("Đang hủy…")
            self.text_cancel_button.setEnabled(False)
            self._text_status_message = "Đang hủy tác vụ · chờ xác nhận hoàn tất."
            self.text_job_label.setText(self._text_status_message)
            self.context.log(self._text_status_message)
            self._sync_global_worker_status()
            self._text_worker.request_cancel()

    def _on_text_progress(self, event) -> None:
        replayed = False
        if event.managed_job_id:
            if event.managed_job_id != self._managed_text_job_id:
                self._managed_log_event_id = 0
            if event.event_id:
                replayed = event.event_id <= self._managed_log_event_id
                self._managed_log_event_id = max(self._managed_log_event_id, event.event_id)
            self._managed_text_job_id = event.managed_job_id
            self._managed_text_state = event.status
            self._text_verified_units = event.verified_units
        if event.work_dir:
            self._text_work_dir = Path(event.work_dir)
        self._update_text_job_controls()
        percent = (event.current / event.total) if event.total else 0.0
        self.text_progress_bar.setValue(
            int(max(0.0, min(1.0, percent)) * 100)
        )
        if event.message.strip():
            if not (event.status_only or replayed):
                if event.log_level:
                    self.context.log(event.message, event.log_level)
                else:
                    self.context.log(event.message)
            if not (self._text_cancelling or event.log_only):
                self._text_status_message = event.message
                self.text_job_label.setText(event.message)
                self._sync_global_worker_status()

    def _on_text_done(self, result) -> None:
        self._last_text_result = result
        self.text_preview_button.setEnabled(True)
        self.text_open_folder_button.setEnabled(True)
        self.text_copy_path_button.setEnabled(True)
        self.text_copy_content_button.setEnabled(True)
        self.result_view.setPlainText(labels.format_result(result))
        self._record_text_history(HistoryStatus.DONE, result=result)
        self._finish_text("ready", "Đã tạo giọng đọc.")

    def _on_text_failed(self, message: str) -> None:
        self.result_view.setPlainText(f"Lỗi: {message}")
        self._record_text_history(HistoryStatus.FAILED, error=message)
        recoverable = self._managed_text_state == "waiting"
        self._finish_text("paused" if recoverable else "error",
                          "Đã lưu tiến độ. Chỉnh cấu hình rồi bấm Tiếp tục." if recoverable else "Tạo giọng thất bại.")
        if "license" in message.lower() or "License" in message:
            self.context.show_page("license")

    def _on_text_cancelled(self) -> None:
        self.result_view.setPlainText("Đã hủy.")
        self._record_text_history(
            HistoryStatus.CANCELLED, error="Đã hủy khi đang xử lý"
        )
        self._finish_text("paused", "Đã hủy tạo giọng.")

    def _preview_text_audio(self) -> None:
        if self._last_text_result is not None:
            self._play_audio(
                lambda: self.ctrl.play_result_audio(self._last_text_result)
            )

    def _play_audio(self, action) -> None:
        try:
            path = action()
        except Exception as error:
            QMessageBox.warning(self, "Không phát được audio", str(error))
            return
        self.context.log(f"Đã mở audio bằng ứng dụng mặc định: {path}")

    def _finish_text(self, status: str, message: str) -> None:
        self.generate_button.setEnabled(True)
        self.generate_button.setText("Tạo giọng đọc")
        self.text_cancel_button.setEnabled(False)
        self.text_progress_bar.setVisible(False)
        self.text_job_label.setText("Sẵn sàng")
        self.context.log(message)
        self._text_worker = None
        self._active_text_settings = None
        self._text_active = False
        self._text_cancelling = False
        self._text_status_message = ""
        self._update_text_job_controls()
        self._sync_global_worker_status(status, message)

    def _record_text_history(
        self, status: HistoryStatus, *, result=None, error: str = ""
    ) -> None:
        settings = self._active_text_settings
        if settings is None:
            return
        self.history_store.record(
            mode="text",
            source_label=self._active_text_source_label,
            char_count=self._active_text_char_count,
            model_id=settings.model_id,
            provider_id=self.ctrl.provider_of_model(settings.model_id),
            status=status,
            result=result,
            settings_snapshot=settings.to_snapshot(),
            source_text=self._active_text_source_text,
            error=error,
        )
        self._refresh_history()

    # --- Preferences / lifecycle -------------------------------------------

    def _load_preferences(self) -> None:
        data = self.context.preferences.load()
        self.settings_panel.load_preferences(data)
        splitter_state = data.get("main_splitter_b64") or ""
        if splitter_state:
            from PySide6.QtCore import QByteArray

            self._splitter.restoreState(QByteArray.fromBase64(splitter_state.encode("ascii")))
        status = data.get("queue_status_filter", "all")
        index = self.filter_combo.findData(status)
        if index >= 0:
            self.filter_combo.setCurrentIndex(index)
        self.text_suffix_check.setChecked(
            bool(data.get("text_append_stem_suffix", True))
        )

    def save_preferences(self, data: dict) -> None:
        self.settings_panel.save_preferences(data)
        if self._queue_new_settings is not None:
            data.update(GenerationSettings.from_snapshot(self._queue_new_settings).to_preferences())
        data["main_splitter_b64"] = bytes(self._splitter.saveState().toBase64()).decode("ascii")
        data["queue_status_filter"] = self.filter_combo.currentData()
        data["text_append_stem_suffix"] = self.text_suffix_check.isChecked()
        data["active_text_managed_job_id"] = self._managed_text_job_id

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self.settings_panel.remote_compute_group.reload()
        self.settings_panel.refresh_pronunciation_presets()
        self._refresh_queue_pronunciation_choices()
        self._refresh_queue()
        self._schedule_pronunciation_preview()

    def is_busy(self) -> bool:
        return self.queue.is_running() or self._text_active

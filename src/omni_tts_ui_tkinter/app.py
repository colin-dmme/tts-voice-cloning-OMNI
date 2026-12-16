from __future__ import annotations

import os
import threading
import tkinter as tk
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from threading import Event
from tkinter import filedialog, messagebox, ttk

from omni_tts_core.file_queue import (
    STATUS_LABELS,
    FileQueueItem,
    FileQueueOutputManifest,
    FileQueueStatus,
    FileQueueStore,
    settings_fingerprint,
)
from omni_tts_core.text.source_reader import SUPPORTED_TEXT_EXTENSIONS, count_source_text_chars
from omni_tts_core.ui_presenters import model_actions
from omni_tts_core.ui_presenters.model_actions import build_action_policy
from omni_tts_core.ui_presenters.model_groups import ALL_PROVIDERS
from omni_tts_core.ui_presenters.search import matches_search
from omni_tts_core.ui_presenters.results import result_output_manifest, result_output_paths
from omni_tts_core.ui_presenters.settings_state import SRT_GRANULARITY_CHOICES
from omni_tts_core.progress import ProgressCallback, ProgressEvent, check_cancel
from omni_tts_shared.errors import GenerationCancelled, OmniTtsError
from omni_tts_shared.languages import LANGUAGE_CODES, LANGUAGE_LABELS, language_choices
from omni_tts_shared.voice_presets import NO_VOICE_PRESET_LABEL
from omni_tts_shared.vieneu_codecs import NO_CODEC_LABEL
from omni_tts_ui_tkinter.controller import (
    FileGenerationEvent,
    FileGenerationOutcome,
    TkinterController,
    format_result,
)
from omni_tts_ui_tkinter.panels.generation_tabs import GenerationTabsMixin
from omni_tts_ui_tkinter.path_intake import parse_path_text
from omni_tts_ui_tkinter.preferences import TkinterPreferences
from omni_tts_ui_tkinter.state import UiSettings
from omni_tts_ui_tkinter.widgets import (
    append_log,
    attach_tooltip,
    browse_directory,
    browse_file,
    clear_log,
)


FILE_FILTERS: dict[str, FileQueueStatus | None] = {
    "Tất cả": None,
    **{label: status for status, label in STATUS_LABELS.items()},
}

RESULT_PATH_KIND_LABELS = {
    "all": "tất cả kết quả",
    "split_dirs": "thư mục file lẻ",
    "split_audio": "file audio lẻ",
    "merged_audio": "file gộp",
    "srt": "SRT",
}

RESULT_PATH_KIND_SLUGS = {
    "all": "all-results",
    "split_dirs": "split-folders",
    "split_audio": "split-audio",
    "merged_audio": "merged-audio",
    "srt": "srt",
}

RESULT_PATH_SCOPE_SLUGS = {
    "selected": "selected-queue",
    "all_done": "all-done-queues",
}


@dataclass(frozen=True)
class SourceImportResult:
    added_items: tuple[FileQueueItem, ...]
    duplicates: int
    skipped: tuple[str, ...]
    total: int

    @property
    def added_count(self) -> int:
        return len(self.added_items)


class TkinterApp(GenerationTabsMixin):
    def __init__(self, root) -> None:
        self.root = root
        self.controller = TkinterController()
        self.preferences = TkinterPreferences()
        self.file_queue_store = FileQueueStore()
        self.preference_data = self.preferences.load()
        self.all_model_map = dict(self.controller.model_choices())
        self.provider_map = dict(self.controller.provider_choices())
        # Visible model list; narrowed by the provider filter.
        self.model_map = dict(self.all_model_map)
        self.provider_combos: list[ttk.Combobox] = []
        self.model_combos: list[ttk.Combobox] = []
        self.speaker_map: dict[str, str | None] = {NO_VOICE_PRESET_LABEL: None}
        self.codec_map: dict[str, str | None] = {NO_CODEC_LABEL: None}
        self.voice_profile_map: dict[str, str | None] = {}
        self.voice_profile_combos: list[ttk.Combobox] = []
        self.notebook: ttk.Notebook | None = None
        self.license_panel = None
        self.active_cancel_event: Event | None = None
        self.active_log_widget: tk.Text | None = None
        self.action_buttons: list[ttk.Button] = []
        self.text_output_dirs: list[Path] = []
        self.file_output_dirs: list[Path] = []
        self.source_file_items: dict[str, FileQueueItem] = {}
        self._file_progress_cache: dict[str, int] = {}
        self.text_open_folder_button: ttk.Button | None = None
        self.file_open_folder_button: ttk.Button | None = None
        self.language_combos: list[ttk.Combobox] = []
        self.profile_combos: list[ttk.Combobox] = []
        self.speaker_combos: list[ttk.Combobox] = []
        self.sample_buttons: list[ttk.Button] = []
        self.voice_mode_frames: list[ttk.Frame] = []
        self.fixed_voice_frames: list[ttk.Frame] = []
        self.profile_voice_frames: list[ttk.Frame] = []
        self.fixed_voice_labels: list[ttk.Label] = []
        self.profile_voice_labels: list[ttk.Label] = []
        self.codec_combos: list[ttk.Combobox] = []
        self.mp3_bitrate_combos: list[ttk.Combobox] = []
        self.join_split_audio_checks: list[ttk.Checkbutton] = []
        self.srt_granularity_combos: list[ttk.Combobox] = []
        self.output_audio_format_map = {"WAV": "wav", "MP3": "mp3"}
        self.runtime_target_map = dict(self.controller.runtime_target_choices())
        self.runtime_target_combos: list[ttk.Combobox] = []
        self.model_filter_map = dict(self.controller.model_provider_choices())
        # Rows for the model-management table, kept so filtering never re-queries.
        self._model_rows: list[tuple[str, str, tuple]] = []
        self._model_status_by_id: dict[str, object] = {}
        self._model_action_policy = build_action_policy([])
        self.model_action_buttons: dict[str, ttk.Button] = {}
        self.sampling_spins: list[ttk.Spinbox] = []
        self.piper_controls: list = []
        self.speed_spins: list[ttk.Spinbox] = []
        self.pitch_spins: list[ttk.Spinbox] = []
        self.f5_controls: list = []
        self.chatterbox_controls: list = []
        self.punctuation_controls: list = []
        self.punctuation_enable_checks: list[ttk.Checkbutton] = []
        self.punctuation_reset_buttons: list[ttk.Button] = []
        self.punctuation_tab_groups: list[tuple[ttk.Notebook, ttk.Frame]] = []
        self.gpu_safety_controls: list = []
        self.gpu_safety_threshold_controls: list = []
        # (notebook, {tuning group id: tab frame}) — provider tabs are hidden for
        # models that do not expose that group, instead of shown greyed out.
        self.tuning_tab_groups: list[tuple[ttk.Notebook, dict[str, ttk.Frame]]] = []
        self.declarative_tuning_tabs: list[ttk.Frame] = []
        self.provider_option_vars: dict[str, tk.Variable] = {}
        self._provider_option_cache: dict[str, dict] = {}
        self._provider_option_signature: tuple | None = None
        self._provider_option_model: str | None = None
        self.emotion_combos: list[ttk.Combobox] = []
        self.profile_compat_labels: list[ttk.Label] = []
        self._preference_trace_ready = False
        self._model_refresh_running = False
        self._busy_tick_id: str | None = None
        self._geometry_save_id: str | None = None
        self._remembered_panes: list[tuple[ttk.Panedwindow, str]] = []
        self._last_progress_update = 0.0
        self._pending_progress_after = False
        self._pending_progress_event: ProgressEvent | None = None
        self._init_vars()
        self._configure_root()
        self._build_layout()
        self._restore_source_file_queue()
        self._sync_mp3_bitrate_state()
        self._sync_join_split_audio_state()
        self._prepare_initial_model_view()
        self._bind_preference_traces()
        self.root.after(500, self.refresh_models)

    def _init_vars(self) -> None:
        model_label = self._model_label_for_id(self.preference_data.get("model_id"))
        model_id = self.all_model_map.get(model_label, "omnivoice_vietnamese")
        # Open on the saved model's provider so the list starts short.
        provider_id = self.controller.provider_of_model(model_id)
        self.model_map = dict(self.controller.model_choices(provider_id))
        language = str(self.preference_data.get("language") or "vi")
        self.language_var = tk.StringVar(value=LANGUAGE_LABELS.get(language, "Tiếng Việt"))
        self.provider_var = tk.StringVar(value=self._provider_label_for_id(provider_id))
        self.model_var = tk.StringVar(value=model_label)
        self.model_filter_var = tk.StringVar(value=next(iter(self.model_filter_map), "Tất cả"))
        self.model_search_var = tk.StringVar()
        self.model_summary_var = tk.StringVar(value="")
        self.voice_source_mode_var = tk.StringVar(
            value=str(self.preference_data.get("voice_source_mode") or "fixed")
        )
        self.voice_profile_var = tk.StringVar(value="Không dùng profile")
        self.speaker_var = tk.StringVar(value=self._speaker_label_for_id(model_id, self.preference_data.get("speaker_id")))
        self.codec_var = tk.StringVar(value=self._codec_label_for_repo(model_id, self.preference_data.get("codec_repo")))
        self.ref_audio_var = tk.StringVar()
        self.ref_text_var = tk.StringVar()
        self.file_summary_var = tk.StringVar(value="Chưa có file.")
        self.file_filter_var = tk.StringVar(value="Tất cả")
        self.file_search_var = tk.StringVar()
        self.output_dir_var = tk.StringVar(value=str(self.preference_data.get("output_dir") or ""))
        self.output_stem_var = tk.StringVar(value=str(self.preference_data.get("output_stem") or ""))
        self.speed_var = tk.DoubleVar(value=float(self.preference_data.get("speed", 1.0)))
        self.pitch_var = tk.DoubleVar(value=float(self.preference_data.get("pitch_shift", 0.0)))
        self.emotion_var = tk.StringVar(value=str(self.preference_data.get("emotion") or "natural"))
        self.runtime_target_var = tk.StringVar(
            value=self._runtime_target_label_for_value(self.preference_data.get("runtime_target"))
        )
        self.temperature_var = tk.DoubleVar(
            value=float(self.preference_data.get("temperature") or self.controller.default_vieneu_temperature(model_id))
        )
        self.top_k_var = tk.IntVar(
            value=int(self.preference_data.get("top_k") or self.controller.default_vieneu_top_k(model_id))
        )
        self.piper_preset_var = tk.StringVar(value="Piper chuẩn")
        self.piper_noise_scale_var = tk.DoubleVar(
            value=float(self.preference_data.get("piper_noise_scale", 0.667))
        )
        self.piper_noise_w_var = tk.DoubleVar(
            value=float(self.preference_data.get("piper_noise_w", 0.8))
        )
        self.piper_seed_var = tk.StringVar(
            value=_optional_text(self.preference_data.get("piper_seed"))
        )
        self.piper_recommendation_var = tk.StringVar(value="")
        f5_defaults = self.controller.default_f5_settings(model_id)
        self.f5_nfe_step_var = tk.IntVar(
            value=int(self.preference_data.get("f5_nfe_step") or f5_defaults["f5_nfe_step"])
        )
        self.f5_cfg_strength_var = tk.DoubleVar(
            value=float(self.preference_data.get("f5_cfg_strength") or f5_defaults["f5_cfg_strength"])
        )
        self.f5_sway_sampling_coef_var = tk.DoubleVar(
            value=float(
                self.preference_data.get("f5_sway_sampling_coef")
                if self.preference_data.get("f5_sway_sampling_coef") is not None
                else f5_defaults["f5_sway_sampling_coef"]
            )
        )
        self.f5_cross_fade_duration_var = tk.DoubleVar(
            value=float(
                self.preference_data.get("f5_cross_fade_duration")
                or f5_defaults["f5_cross_fade_duration"]
            )
        )
        self.f5_target_rms_var = tk.DoubleVar(
            value=float(self.preference_data.get("f5_target_rms") or f5_defaults["f5_target_rms"])
        )
        self.f5_remove_silence_var = tk.BooleanVar(
            value=bool(self.preference_data.get("f5_remove_silence", f5_defaults["f5_remove_silence"]))
        )
        self.f5_seed_var = tk.StringVar(value=_optional_text(self.preference_data.get("f5_seed")))
        self.f5_fix_duration_var = tk.DoubleVar(
            value=float(self.preference_data.get("f5_fix_duration") or 0.0)
        )
        chatterbox_defaults = self.controller.default_chatterbox_settings(model_id)
        self.chatterbox_temperature_var = tk.DoubleVar(
            value=float(
                self.preference_data.get("chatterbox_temperature")
                or chatterbox_defaults["chatterbox_temperature"]
            )
        )
        self.chatterbox_top_p_var = tk.DoubleVar(
            value=float(self.preference_data.get("chatterbox_top_p") or chatterbox_defaults["chatterbox_top_p"])
        )
        self.chatterbox_top_k_var = tk.IntVar(
            value=int(self.preference_data.get("chatterbox_top_k") or chatterbox_defaults["chatterbox_top_k"])
        )
        self.chatterbox_repetition_penalty_var = tk.DoubleVar(
            value=float(
                self.preference_data.get("chatterbox_repetition_penalty")
                or chatterbox_defaults["chatterbox_repetition_penalty"]
            )
        )
        self.chatterbox_seed_var = tk.StringVar(value=_optional_text(self.preference_data.get("chatterbox_seed")))
        self.chatterbox_norm_loudness_var = tk.BooleanVar(
            value=bool(
                self.preference_data.get(
                    "chatterbox_norm_loudness",
                    chatterbox_defaults["chatterbox_norm_loudness"],
                )
            )
        )
        self.gpu_safety_enabled_var = tk.BooleanVar(
            value=bool(self.preference_data.get("gpu_safety_enabled", chatterbox_defaults["gpu_safety_enabled"]))
        )
        self.gpu_start_temperature_var = tk.IntVar(
            value=int(self.preference_data.get("gpu_start_temperature_c", chatterbox_defaults["gpu_start_temperature_c"]))
        )
        self.gpu_abort_temperature_var = tk.IntVar(
            value=int(self.preference_data.get("gpu_abort_temperature_c", chatterbox_defaults["gpu_abort_temperature_c"]))
        )
        self.gpu_abort_temperature_sustain_var = tk.DoubleVar(
            value=float(
                self.preference_data.get(
                    "gpu_abort_temperature_sustain_seconds",
                    chatterbox_defaults["gpu_abort_temperature_sustain_seconds"],
                )
            )
        )
        self.gpu_emergency_temperature_var = tk.IntVar(
            value=int(
                self.preference_data.get(
                    "gpu_emergency_temperature_c",
                    chatterbox_defaults["gpu_emergency_temperature_c"],
                )
            )
        )
        self.gpu_cooldown_max_wait_var = tk.DoubleVar(
            value=float(
                self.preference_data.get(
                    "gpu_cooldown_max_wait_seconds",
                    chatterbox_defaults["gpu_cooldown_max_wait_seconds"],
                )
            )
        )
        self.gpu_resume_temperature_var = tk.IntVar(
            value=int(self.preference_data.get("gpu_resume_temperature_c", chatterbox_defaults["gpu_resume_temperature_c"]))
        )
        self.gpu_minimum_free_vram_var = tk.IntVar(
            value=int(self.preference_data.get("gpu_minimum_free_vram_mb", chatterbox_defaults["gpu_minimum_free_vram_mb"]))
        )
        self.gpu_runtime_minimum_free_vram_var = tk.IntVar(
            value=int(
                self.preference_data.get(
                    "gpu_runtime_minimum_free_vram_mb",
                    chatterbox_defaults["gpu_runtime_minimum_free_vram_mb"],
                )
            )
        )
        self.gpu_maximum_utilization_var = tk.IntVar(
            value=int(
                self.preference_data.get(
                    "gpu_maximum_utilization_percent",
                    chatterbox_defaults["gpu_maximum_utilization_percent"],
                )
            )
        )
        self.gpu_maximum_encoder_utilization_var = tk.IntVar(
            value=int(
                self.preference_data.get(
                    "gpu_maximum_encoder_utilization_percent",
                    chatterbox_defaults["gpu_maximum_encoder_utilization_percent"],
                )
            )
        )
        self.model_info_var = tk.StringVar(value="")
        self.runtime_var = tk.StringVar(value="")
        self.voice_source_var = tk.StringVar(value="")
        self.gpu_scope_var = tk.StringVar(value="")
        self.punctuation_pause_enabled_var = tk.BooleanVar(
            value=bool(self.preference_data.get("punctuation_pause_enabled", True))
        )
        self.pause_var = tk.IntVar(
            value=int(self.preference_data.get("sentence_pause_ms", 320))
        )
        self.comma_pause_var = tk.IntVar(
            value=int(self.preference_data.get("comma_pause_ms", 90))
        )
        self.clause_pause_var = tk.IntVar(
            value=int(self.preference_data.get("clause_pause_ms", 180))
        )
        self.ellipsis_pause_var = tk.IntVar(
            value=int(self.preference_data.get("ellipsis_pause_ms", 450))
        )
        self.chunk_pause_var = tk.IntVar(
            value=int(
                self.preference_data.get(
                    "chunk_pause_ms",
                    self.preference_data.get("sentence_pause_ms", 120),
                )
            )
        )
        paragraph_pause = self.preference_data.get(
            "paragraph_pause_ms",
            self.preference_data.get("srt_file_padding_ms", 600),
        )
        self.paragraph_pause_var = tk.IntVar(value=int(paragraph_pause))
        self.chunk_var = tk.IntVar(value=int(self.preference_data.get("max_chunk_chars", 220)))
        self.overwrite_var = tk.BooleanVar(value=bool(self.preference_data.get("overwrite", False)))
        self.split_output_var = tk.BooleanVar(
            value=bool(self.preference_data.get("split_output", True))
        )
        output_format = str(self.preference_data.get("output_audio_format") or "wav").lower()
        self.output_audio_format_var = tk.StringVar(value="MP3" if output_format == "mp3" else "WAV")
        self.mp3_bitrate_var = tk.IntVar(value=int(self.preference_data.get("mp3_bitrate_kbps") or 192))
        self.output_srt_var = tk.BooleanVar(value=bool(self.preference_data.get("output_srt", False)))
        subtitle_labels = {value: label for label, value in SRT_GRANULARITY_CHOICES}
        self.srt_granularity_var = tk.StringVar(value=subtitle_labels.get(
            self.preference_data.get("srt_granularity", "segment"), subtitle_labels["segment"]
        ))
        self.join_split_audio_var = tk.BooleanVar(
            value=bool(self.preference_data.get("join_split_output_audio", False))
        )
        self.status_var = tk.StringVar(value=self.controller.startup_notice())
        self.progress_var = tk.DoubleVar(value=0.0)
        self.profile_compat_var = tk.StringVar(value="")

    def _model_label_for_id(self, model_id: str | None) -> str:
        for label, item_id in self.all_model_map.items():
            if item_id == model_id:
                return label
        return "OmniVoice Vietnamese"

    def _provider_label_for_id(self, provider_id: str | None) -> str:
        for label, item_id in self.provider_map.items():
            if item_id == provider_id:
                return label
        return next(iter(self.provider_map), "Tất cả")

    def on_provider_changed(self) -> None:
        """Narrow the model list to the chosen provider, keeping a valid model."""
        provider_id = self.provider_map.get(self.provider_var.get())
        self.model_map = dict(self.controller.model_choices(provider_id))
        labels = list(self.model_map.keys())
        for combo in self.model_combos:
            combo.configure(values=labels)
        if self.model_var.get() not in self.model_map and labels:
            self.model_var.set(labels[0])
            self.on_model_changed()

    def _speaker_label_for_id(self, model_id: str, speaker_id: str | None) -> str:
        if not speaker_id:
            return NO_VOICE_PRESET_LABEL
        speaker_id = self.controller.valid_voice_preset_id(model_id, speaker_id) or speaker_id
        for label, preset_id in self.controller.voice_preset_choices(model_id):
            if preset_id == speaker_id:
                return label
        return NO_VOICE_PRESET_LABEL

    def _current_model_id(self) -> str:
        label = self.model_var.get()
        return self.model_map.get(label) or self.all_model_map.get(label, "omnivoice_vietnamese")

    def _codec_label_for_repo(self, model_id: str, codec_repo: str | None) -> str:
        valid_repo = self.controller.valid_vieneu_codec_repo(model_id, codec_repo)
        if not valid_repo:
            valid_repo = self.controller.default_vieneu_codec_repo(model_id)
        for label, repo in self.controller.vieneu_codec_choices(model_id):
            if repo == valid_repo:
                return label
        return NO_CODEC_LABEL

    def _selected_profile_id(self) -> str | None:
        return self.voice_profile_map.get(self.voice_profile_var.get())

    def _selected_speaker_id(self) -> str | None:
        return self.speaker_map.get(self.speaker_var.get())

    def _selected_codec_repo(self) -> str | None:
        return self.codec_map.get(self.codec_var.get())

    def _selected_runtime_target(self) -> str:
        return self.runtime_target_map.get(self.runtime_target_var.get(), "auto")

    def _selected_output_audio_format(self) -> str:
        return self.output_audio_format_map.get(self.output_audio_format_var.get(), "wav")

    def _runtime_target_label_for_value(self, value: str | None) -> str:
        target = value or "auto"
        for label, item_value in self.controller.runtime_target_choices():
            if item_value == target:
                return label
        return "Auto (khuyến nghị)"

    def _refresh_codec_choices(self, model_id: str) -> None:
        if self.controller.model_supports_codec(model_id):
            current_repo = self._selected_codec_repo()
            # Fallback: codec_map not yet populated (startup) or was cleared by a non-codec
            # model → restore from the last saved preference so the user's choice is honoured.
            if current_repo is None:
                current_repo = self.preference_data.get("codec_repo")
            self.codec_map = {
                label: repo
                for label, repo in self.controller.vieneu_codec_choices(model_id)
            }
            values = list(self.codec_map.keys())
            for combo in self.codec_combos:
                combo.configure(values=values, state="readonly")
            valid_current = self.controller.valid_vieneu_codec_repo(model_id, current_repo)
            target_repo = valid_current or self.controller.default_vieneu_codec_repo(model_id)
            self.codec_var.set(self._codec_label_for_repo(model_id, target_repo))
            return
        self.codec_map = {NO_CODEC_LABEL: None}
        for combo in self.codec_combos:
            combo.configure(values=[NO_CODEC_LABEL], state="disabled")
        self.codec_var.set(NO_CODEC_LABEL)

    def _refresh_speaker_choices(
        self,
        model_id: str,
        *,
        include_none: bool,
        prefer_default: bool = False,
        allow_empty: bool = False,
    ) -> None:
        current_id = self._selected_speaker_id()
        self.speaker_map = {
            label: preset_id or None
            for label, preset_id in self.controller.voice_preset_choices(model_id, include_none=include_none)
        }
        values = list(self.speaker_map.keys())
        for combo in self.speaker_combos:
            combo.configure(values=values)

        if (
            self.voice_source_mode_var.get() != "fixed"
            or not self.controller.has_voice_presets(model_id)
        ):
            self.speaker_var.set(NO_VOICE_PRESET_LABEL)
            return
        valid_current = self.controller.valid_voice_preset_id(model_id, current_id)
        if valid_current and not prefer_default:
            self.speaker_var.set(self._speaker_label_for_id(model_id, valid_current))
            return
        if allow_empty and self.speaker_var.get() == NO_VOICE_PRESET_LABEL and include_none:
            return
        default_id = self.controller.default_voice_preset_id(model_id)
        self.speaker_var.set(self._speaker_label_for_id(model_id, default_id))

    def _configure_root(self) -> None:
        self.root.title(self.controller.service.settings.app_display_name)
        geometry = str(self.preference_data.get("window_geometry") or "").strip()
        self.root.geometry(geometry or "1180x760")
        if self.preference_data.get("window_state") == "zoomed":
            self.root.state("zoomed")
        self.root.minsize(960, 640)
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(0, weight=1)
        style = ttk.Style()
        style.configure("Accent.TButton", font=("Segoe UI", 10, "bold"))
        self.root.bind("<Configure>", self._schedule_geometry_save)
        self.root.bind_all("<ButtonRelease-1>", self._save_all_pane_sashes, add="+")
        self.root.protocol("WM_DELETE_WINDOW", self.close_app)

    def _build_layout(self) -> None:
        main = ttk.Frame(self.root, padding=12)
        main.grid(row=0, column=0, sticky="nsew")
        main.columnconfigure(0, weight=1)
        main.rowconfigure(1, weight=1)

        ttk.Label(
            main,
            text=self.controller.service.settings.app_display_name,
            font=("Segoe UI", 18, "bold"),
        ).grid(
            row=0, column=0, sticky="w"
        )

        notebook = ttk.Notebook(main)
        self.notebook = notebook
        notebook.grid(row=1, column=0, sticky="nsew", pady=(10, 8))
        self._build_text_tab(notebook)
        self._build_file_tab(notebook)
        self._build_model_tab(notebook)
        self._build_voice_profile_tab(notebook)
        self._build_license_tab(notebook)
        self._build_contact_tab(notebook)

        bottom = ttk.Frame(main)
        bottom.grid(row=2, column=0, sticky="ew")
        bottom.columnconfigure(0, weight=1)
        status = ttk.Label(bottom, textvariable=self.status_var, anchor="w")
        status.grid(row=0, column=0, sticky="ew", pady=(0, 4))
        ttk.Progressbar(
            bottom,
            variable=self.progress_var,
            maximum=100,
            mode="determinate",
        ).grid(row=1, column=0, sticky="ew")
        self.cancel_button = ttk.Button(
            bottom,
            text="Hủy",
            command=self.cancel_current_task,
            state="disabled",
        )
        self.cancel_button.grid(row=1, column=1, sticky="e", padx=(8, 0))

    def _schedule_geometry_save(self, event=None) -> None:
        if event is not None and event.widget is not self.root:
            return
        if self._geometry_save_id is not None:
            self.root.after_cancel(self._geometry_save_id)
        self._geometry_save_id = self.root.after(500, self._save_window_geometry)

    def _save_window_geometry(self) -> None:
        self._geometry_save_id = None
        state = self.root.state()
        if state != "iconic":
            self._save_ui_preference("window_state", state)
        geometry = self.root.geometry()
        if geometry and state != "iconic":
            self._save_ui_preference("window_geometry", geometry)

    def close_app(self) -> None:
        if self._geometry_save_id is not None:
            self.root.after_cancel(self._geometry_save_id)
            self._geometry_save_id = None
        self._save_window_geometry()
        self.root.destroy()

    def _remember_pane(self, paned: ttk.Panedwindow, preference_key: str) -> None:
        self._remembered_panes.append((paned, preference_key))
        paned.bind("<Map>", lambda _event, pane=paned, key=preference_key: self._restore_pane_sash(pane, key), add="+")
        paned.bind("<ButtonRelease-1>", lambda _event, pane=paned, key=preference_key: self._save_pane_sash(pane, key), add="+")
        self.root.after_idle(lambda pane=paned, key=preference_key: self._restore_pane_sash(pane, key))

    def _restore_pane_sash(self, paned: ttk.Panedwindow, preference_key: str, attempts: int = 8) -> None:
        width = paned.winfo_width()
        if width < 100:
            if attempts > 0:
                self.root.after(
                    100,
                    lambda pane=paned, key=preference_key, left=attempts - 1: self._restore_pane_sash(
                        pane,
                        key,
                        left,
                    ),
                )
            return

        ratio_key = preference_key.replace("_sash", "_ratio")
        ratio = self.preference_data.get(ratio_key)
        saved = self.preference_data.get(preference_key)
        position = None
        try:
            if ratio is not None:
                position = int(width * float(ratio))
            elif saved is not None:
                position = int(saved)
        except (TypeError, ValueError):
            position = None
        if position is None:
            return
        position = max(180, min(position, max(180, width - 260)))
        try:
            paned.sashpos(0, position)
        except tk.TclError:
            return

    def _save_pane_sash(self, paned: ttk.Panedwindow, preference_key: str) -> None:
        try:
            position = int(paned.sashpos(0))
        except (tk.TclError, TypeError, ValueError):
            return
        width = paned.winfo_width()
        if width > 0:
            ratio_key = preference_key.replace("_sash", "_ratio")
            self._save_ui_preference(ratio_key, round(position / width, 4))
        self._save_ui_preference(preference_key, position)

    def _save_all_pane_sashes(self, _event=None) -> None:
        for paned, preference_key in self._remembered_panes:
            if paned.winfo_exists() and paned.winfo_ismapped():
                self._save_pane_sash(paned, preference_key)

    def _save_ui_preference(self, key: str, value) -> None:
        if self.preference_data.get(key) == value:
            return
        self.preference_data[key] = value
        self.preferences.save(self.preference_data)

    def choose_reference_audio(self) -> None:
        browse_file(
            self.ref_audio_var,
            "Chọn file giọng mẫu",
            [("Audio", "*.wav *.mp3 *.flac"), ("Tất cả", "*.*")],
        )

    def choose_output_dir(self) -> None:
        browse_directory(self.output_dir_var)

    def add_source_files(self) -> None:
        if not self._can_edit_file_queue():
            return
        paths = filedialog.askopenfilenames(
            title="Chọn file nguồn",
            filetypes=[("Văn bản/EPUB", "*.txt *.md *.srt *.epub"), ("Tất cả", "*.*")],
        )
        self._start_source_file_import([Path(path) for path in paths])

    def add_clipboard_source_files(self) -> None:
        if not self._can_edit_file_queue():
            return
        try:
            raw_text = self.root.clipboard_get()
        except tk.TclError:
            messagebox.showinfo("Dán từ clipboard", "Clipboard không có đường dẫn dạng text.")
            return
        paths = self._parse_source_path_input(raw_text)
        if not paths:
            messagebox.showwarning("Dán từ clipboard", "Chưa tìm thấy đường dẫn file hợp lệ.")
            return
        self._start_source_file_import(paths)

    def add_pasted_source_files(self) -> None:
        self.add_clipboard_source_files()

    def add_dropped_files(self, paths: list[Path]) -> None:
        if not self._can_edit_file_queue():
            return
        self._start_source_file_import(paths)

    def clear_source_files(self) -> None:
        if not self._can_edit_file_queue():
            return
        if not self.source_file_items:
            return
        if not messagebox.askyesno(
            "Xóa toàn bộ",
            f"Xóa {len(self.source_file_items)} file khỏi danh sách?",
        ):
            return
        self.file_queue_store.clear()
        self._reload_source_file_queue()

    def remove_selected_source_files(self) -> None:
        if not self._can_edit_file_queue():
            return
        item_ids = self._selected_source_item_ids()
        if not item_ids:
            messagebox.showinfo("Xóa file", "Hãy chọn ít nhất một file trong danh sách.")
            return
        self.file_queue_store.delete(item_ids)
        self._reload_source_file_queue()

    def remove_filtered_source_files(self) -> None:
        if not self._can_edit_file_queue():
            return
        item_ids = [
            item.item_id
            for item in self.source_file_items.values()
            if self._source_item_matches_filter(item)
        ]
        if not item_ids:
            messagebox.showinfo("Xóa theo bộ lọc", "Bộ lọc hiện tại không có file.")
            return
        if not messagebox.askyesno(
            "Xóa theo bộ lọc",
            f"Xóa {len(item_ids)} file đang khớp bộ lọc?",
        ):
            return
        self.file_queue_store.delete(item_ids)
        self._reload_source_file_queue()

    def reset_selected_source_files(self) -> None:
        if not self._can_edit_file_queue():
            return
        item_ids = self._selected_source_item_ids()
        if not item_ids:
            messagebox.showinfo("Đặt lại trạng thái", "Hãy chọn ít nhất một file.")
            return
        self.file_queue_store.reset(item_ids)
        self._reload_source_file_queue(select_ids=item_ids)

    def _can_edit_file_queue(self) -> bool:
        if self.active_cancel_event is None:
            return True
        messagebox.showinfo(
            "Danh sách đang chạy",
            "Hãy đợi tác vụ hoàn tất hoặc bấm Hủy trước khi sửa danh sách.",
        )
        return False

    def select_all_visible_source_files(self, _event=None) -> str:
        children = self.file_list.get_children()
        if children:
            self.file_list.selection_set(children)
        return "break"

    def _add_source_paths(self, paths: list[Path]) -> None:
        self._start_source_file_import(paths)

    def _start_source_file_import(self, paths: list[Path]) -> None:
        if not paths:
            return
        if self.active_cancel_event is not None:
            self._can_edit_file_queue()
            return
        total = len(paths)
        self._run_background(
            f"Đang thêm {self._format_count(total)} file vào danh sách...",
            lambda progress, cancel: self._import_source_paths(paths, progress, cancel),
            self._handle_source_import_result,
        )

    def _import_source_paths(
        self,
        paths: list[Path],
        progress: ProgressCallback | None,
        cancel_event: Event | None,
    ) -> SourceImportResult:
        entries: list[tuple[Path, int]] = []
        skipped: list[str] = []
        total = len(paths)
        for index, path in enumerate(paths, start=1):
            check_cancel(cancel_event)
            normalized = path.expanduser().resolve(strict=False)
            if not normalized.exists() or not normalized.is_file():
                skipped.append(f"{normalized} (không tìm thấy file)")
            elif normalized.suffix.lower() not in SUPPORTED_TEXT_EXTENSIONS:
                skipped.append(f"{normalized} (chưa hỗ trợ định dạng này)")
            else:
                try:
                    char_count = count_source_text_chars(normalized)
                except Exception as exc:
                    skipped.append(f"{normalized} (không đọc được: {exc})")
                else:
                    entries.append((normalized, char_count))

            if progress is not None and (index == total or index % 25 == 0):
                progress(
                    ProgressEvent(
                        f"Đang kiểm tra file {self._format_count(index)}/{self._format_count(total)}",
                        index,
                        total + 1,
                    )
                )

        check_cancel(cancel_event)
        if progress is not None:
            progress(ProgressEvent("Đang ghi vào danh sách", total, total + 1))
        added_items, duplicates = self.file_queue_store.add_many(entries)
        return SourceImportResult(
            added_items=tuple(added_items),
            duplicates=duplicates,
            skipped=tuple(skipped),
            total=total,
        )

    def _handle_source_import_result(self, result: SourceImportResult) -> str:
        self._reload_source_file_queue(
            select_ids=[item.item_id for item in result.added_items]
        )
        if result.skipped:
            messagebox.showwarning(
                "Một số file chưa được thêm",
                "\n".join(self._format_source_import_skips(result.skipped)),
            )
        elif result.duplicates and result.added_count == 0:
            messagebox.showinfo("Thêm file", "Các file này đã có trong danh sách.")
        return self._source_import_summary(result)

    def _parse_source_path_input(self, value: str) -> list[Path]:
        return parse_path_text(value, self.root.tk.splitlist)

    def _source_import_summary(self, result: SourceImportResult) -> str:
        parts = [f"Đã thêm {self._format_count(result.added_count)} file"]
        if result.duplicates:
            parts.append(f"trùng {self._format_count(result.duplicates)}")
        if result.skipped:
            parts.append(f"bỏ qua {self._format_count(len(result.skipped))}")
        return "; ".join(parts) + "."

    def _format_source_import_skips(self, skipped: tuple[str, ...]) -> list[str]:
        lines = list(skipped[:8])
        remaining = len(skipped) - len(lines)
        if remaining > 0:
            lines.append(f"... và {self._format_count(remaining)} file khác.")
        return lines

    def _source_file_key(self, path: Path) -> str:
        return str(path.resolve(strict=False)).casefold()

    def _restore_source_file_queue(self) -> None:
        self.file_queue_store.recover_and_validate()
        self._reload_source_file_queue()
        self.file_search_var.trace_add("write", lambda *_args: self._refresh_source_file_list())

    def _reload_source_file_queue(self, select_ids: list[str] | None = None) -> None:
        self.source_file_items = {
            item.item_id: item
            for item in self.file_queue_store.list_items()
        }
        self._refresh_source_file_list(select_ids=select_ids)

    def _refresh_source_file_list(self, select_ids: list[str] | None = None) -> None:
        previous_selection = set(select_ids or self.file_list.selection())
        for item_id in self.file_list.get_children():
            self.file_list.delete(item_id)
        for item in sorted(self.source_file_items.values(), key=lambda value: value.position):
            if not self._source_item_matches_filter(item):
                continue
            self.file_list.insert(
                "",
                "end",
                iid=item.item_id,
                values=self._source_item_values(item),
                tags=(item.status.value,),
            )
        visible_selection = [
            item_id for item_id in previous_selection
            if self.file_list.exists(item_id)
        ]
        if visible_selection:
            self.file_list.selection_set(visible_selection)
        self._refresh_source_file_summary()

    def _source_item_matches_filter(self, item: FileQueueItem) -> bool:
        selected_status = FILE_FILTERS.get(self.file_filter_var.get())
        if selected_status is not None and item.status != selected_status:
            return False
        search = self.file_search_var.get().strip().casefold()
        if not search:
            return True
        haystack = f"{item.source_path.name} {item.source_path.parent}".casefold()
        return search in haystack

    def _source_item_values(self, item: FileQueueItem) -> tuple[str, ...]:
        detail = item.last_error if item.status == FileQueueStatus.FAILED else item.status_detail
        if item.status == FileQueueStatus.DONE and item.output_paths:
            detail = item.output_paths[0].name
        return (
            STATUS_LABELS[item.status],
            item.source_path.name,
            item.source_path.parent.name or str(item.source_path.parent),
            self._format_count(item.char_count),
            f"{item.progress_percent:.0f}%",
            str(item.attempt_count),
            _short_display(detail, 90),
        )

    def _selected_source_item_ids(self) -> list[str]:
        return [
            item_id
            for item_id in self.file_list.selection()
            if item_id in self.source_file_items
        ]

    def _source_items_for_run(self, mode: str) -> list[FileQueueItem]:
        if mode == "selected":
            item_ids = self._selected_source_item_ids()
            return [
                self.source_file_items[item_id]
                for item_id in item_ids
                if self.source_file_items[item_id].status != FileQueueStatus.RUNNING
            ]
        if mode == "failed":
            statuses = {FileQueueStatus.FAILED}
        else:
            statuses = {FileQueueStatus.PENDING, FileQueueStatus.OUTDATED}
        return [
            item
            for item in sorted(self.source_file_items.values(), key=lambda value: value.position)
            if item.status in statuses
        ]

    def _refresh_source_file_summary(self) -> None:
        count = len(self.source_file_items)
        if count == 0:
            self.file_summary_var.set("Chưa có file.")
            return
        total_chars = sum(item.char_count for item in self.source_file_items.values())
        status_counts = {
            status: sum(1 for item in self.source_file_items.values() if item.status == status)
            for status in FileQueueStatus
        }
        visible_count = len(self.file_list.get_children())
        status_summary = " • ".join(
            f"{STATUS_LABELS[status]}: {value}"
            for status, value in status_counts.items()
            if value
        )
        self.file_summary_var.set(
            f"{visible_count}/{count} file • {self._format_count(total_chars)} ký tự"
            f"{f' • {status_summary}' if status_summary else ''}"
        )

    def _format_count(self, value: int) -> str:
        return f"{value:,}".replace(",", ".")

    def clear_text_log(self) -> None:
        clear_log(self.text_log)

    def clear_file_log(self) -> None:
        clear_log(self.file_log)

    def current_settings(self, for_files: bool = False) -> UiSettings:
        output_dir_text = self.output_dir_var.get().strip()
        ref_audio_text = self.ref_audio_var.get().strip()
        output_stem = None if for_files else self.output_stem_var.get().strip() or None
        split_output = bool(self.split_output_var.get())
        join_split_output_audio = split_output and bool(self.join_split_audio_var.get())
        model_id = self._current_model_id()
        supports_f5 = self.controller.model_supports_f5_settings(model_id)
        supports_chatterbox = self.controller.model_supports_chatterbox_settings(model_id)
        return UiSettings(
            epub_options=getattr(self, "_epub_options", self.preference_data.get("epub_options", {})),
            language=LANGUAGE_CODES.get(self.language_var.get(), "vi"),
            model_id=model_id,
            voice_source_mode=self.voice_source_mode_var.get(),
            voice_profile_id=(
                self._selected_profile_id()
                if self.voice_source_mode_var.get() == "profile"
                else None
            ),
            reference_audio_path=(
                Path(ref_audio_text)
                if ref_audio_text and self.voice_source_mode_var.get() == "profile"
                else None
            ),
            reference_text=(
                self.ref_text_var.get().strip()
                if self.voice_source_mode_var.get() == "profile"
                else ""
            ),
            speaker_id=(
                self._selected_speaker_id()
                if self.voice_source_mode_var.get() == "fixed"
                else None
            ),
            speed=float(self.speed_var.get()),
            pitch_shift=float(self.pitch_var.get()),
            emotion=self.emotion_var.get(),
            runtime_target=self._selected_runtime_target(),
            codec_repo=self._selected_codec_repo() if self.controller.model_supports_codec(model_id) else None,
            temperature=float(self.temperature_var.get()) if self.controller.model_supports_sampling(model_id) else None,
            top_k=int(self.top_k_var.get()) if self.controller.model_supports_sampling(model_id) else None,
            piper_noise_scale=float(self.piper_noise_scale_var.get()),
            piper_noise_w=float(self.piper_noise_w_var.get()),
            piper_seed=_optional_int(self.piper_seed_var.get()),
            f5_nfe_step=int(self.f5_nfe_step_var.get()) if supports_f5 else None,
            f5_cfg_strength=float(self.f5_cfg_strength_var.get()) if supports_f5 else None,
            f5_sway_sampling_coef=float(self.f5_sway_sampling_coef_var.get()) if supports_f5 else None,
            f5_cross_fade_duration=float(self.f5_cross_fade_duration_var.get()) if supports_f5 else None,
            f5_target_rms=float(self.f5_target_rms_var.get()) if supports_f5 else None,
            f5_remove_silence=bool(self.f5_remove_silence_var.get()) if supports_f5 else False,
            f5_seed=_optional_int(self.f5_seed_var.get()) if supports_f5 else None,
            f5_fix_duration=_optional_positive_float(self.f5_fix_duration_var.get()) if supports_f5 else None,
            chatterbox_temperature=(
                float(self.chatterbox_temperature_var.get()) if supports_chatterbox else None
            ),
            chatterbox_top_p=float(self.chatterbox_top_p_var.get()) if supports_chatterbox else None,
            chatterbox_top_k=int(self.chatterbox_top_k_var.get()) if supports_chatterbox else None,
            chatterbox_repetition_penalty=(
                float(self.chatterbox_repetition_penalty_var.get()) if supports_chatterbox else None
            ),
            chatterbox_seed=_optional_int(self.chatterbox_seed_var.get()) if supports_chatterbox else None,
            chatterbox_norm_loudness=(
                bool(self.chatterbox_norm_loudness_var.get()) if supports_chatterbox else True
            ),
            gpu_safety_enabled=bool(self.gpu_safety_enabled_var.get()),
            gpu_start_temperature_c=int(self.gpu_start_temperature_var.get()),
            gpu_abort_temperature_c=int(self.gpu_abort_temperature_var.get()),
            gpu_abort_temperature_sustain_seconds=float(self.gpu_abort_temperature_sustain_var.get()),
            gpu_emergency_temperature_c=int(self.gpu_emergency_temperature_var.get()),
            gpu_cooldown_max_wait_seconds=float(self.gpu_cooldown_max_wait_var.get()),
            gpu_resume_temperature_c=int(self.gpu_resume_temperature_var.get()),
            gpu_minimum_free_vram_mb=int(self.gpu_minimum_free_vram_var.get()),
            gpu_runtime_minimum_free_vram_mb=int(self.gpu_runtime_minimum_free_vram_var.get()),
            gpu_maximum_utilization_percent=int(self.gpu_maximum_utilization_var.get()),
            gpu_maximum_encoder_utilization_percent=int(self.gpu_maximum_encoder_utilization_var.get()),
            punctuation_pause_enabled=(
                bool(self.punctuation_pause_enabled_var.get())
                and bool(self.controller.control_policy(model_id).punctuation_pauses)
            ),
            sentence_pause_ms=int(self.pause_var.get()),
            comma_pause_ms=int(self.comma_pause_var.get()),
            clause_pause_ms=int(self.clause_pause_var.get()),
            ellipsis_pause_ms=int(self.ellipsis_pause_var.get()),
            chunk_pause_ms=int(self.chunk_pause_var.get()),
            paragraph_pause_ms=int(self.paragraph_pause_var.get()),
            srt_file_padding_ms=int(self.paragraph_pause_var.get()),
            max_chunk_chars=int(self.chunk_var.get()),
            output_dir=Path(output_dir_text) if output_dir_text else None,
            output_stem=output_stem,
            overwrite=bool(self.overwrite_var.get()),
            split_output=split_output,
            output_audio_format=self._selected_output_audio_format(),
            mp3_bitrate_kbps=int(self.mp3_bitrate_var.get()),
            output_srt=bool(self.output_srt_var.get()),
            srt_granularity=dict(SRT_GRANULARITY_CHOICES).get(self.srt_granularity_var.get(), "segment"),
            join_split_output_audio=join_split_output_audio,
            provider_options=self._current_provider_options(),
        )

    def save_preferences(self) -> None:
        if not self._preference_trace_ready:
            return
        model_id = self._current_model_id()
        supports_f5 = self.controller.model_supports_f5_settings(model_id)
        supports_chatterbox = self.controller.model_supports_chatterbox_settings(model_id)
        self.preference_data.update({
            "epub_options": getattr(self, "_epub_options", self.preference_data.get("epub_options", {})),
            "language": LANGUAGE_CODES.get(self.language_var.get(), "vi"),
            "model_id": model_id,
            "voice_source_mode": self.voice_source_mode_var.get(),
            "voice_profile_id": (
                self._selected_profile_id()
                if self.voice_source_mode_var.get() == "profile"
                else None
            ),
            "speaker_id": (
                self._selected_speaker_id()
                if self.voice_source_mode_var.get() == "fixed"
                else None
            ),
            "output_dir": self.output_dir_var.get().strip(),
            "output_stem": self.output_stem_var.get().strip(),
            "speed": float(self.speed_var.get()),
            "pitch_shift": float(self.pitch_var.get()),
            "emotion": self.emotion_var.get(),
            "runtime_target": self._selected_runtime_target(),
            # Preserve the last codec the user explicitly chose; don't overwrite it with
            # None just because the currently-selected model doesn't support a codec picker.
            "codec_repo": (
                self._selected_codec_repo()
                if self.controller.model_supports_codec(model_id)
                else self.preference_data.get("codec_repo")
            ),
            "temperature": float(self.temperature_var.get()) if self.controller.model_supports_sampling(model_id) else None,
            "top_k": int(self.top_k_var.get()) if self.controller.model_supports_sampling(model_id) else None,
            "piper_noise_scale": float(self.piper_noise_scale_var.get()),
            "piper_noise_w": float(self.piper_noise_w_var.get()),
            "piper_seed": _optional_int(self.piper_seed_var.get()),
            "f5_nfe_step": int(self.f5_nfe_step_var.get()) if supports_f5 else self.preference_data.get("f5_nfe_step"),
            "f5_cfg_strength": (
                float(self.f5_cfg_strength_var.get()) if supports_f5 else self.preference_data.get("f5_cfg_strength")
            ),
            "f5_sway_sampling_coef": (
                float(self.f5_sway_sampling_coef_var.get())
                if supports_f5
                else self.preference_data.get("f5_sway_sampling_coef")
            ),
            "f5_cross_fade_duration": (
                float(self.f5_cross_fade_duration_var.get())
                if supports_f5
                else self.preference_data.get("f5_cross_fade_duration")
            ),
            "f5_target_rms": (
                float(self.f5_target_rms_var.get()) if supports_f5 else self.preference_data.get("f5_target_rms")
            ),
            "f5_remove_silence": (
                bool(self.f5_remove_silence_var.get())
                if supports_f5
                else self.preference_data.get("f5_remove_silence", False)
            ),
            "f5_seed": _optional_int(self.f5_seed_var.get()) if supports_f5 else self.preference_data.get("f5_seed"),
            "f5_fix_duration": (
                _optional_positive_float(self.f5_fix_duration_var.get())
                if supports_f5
                else self.preference_data.get("f5_fix_duration")
            ),
            "chatterbox_temperature": (
                float(self.chatterbox_temperature_var.get())
                if supports_chatterbox
                else self.preference_data.get("chatterbox_temperature")
            ),
            "chatterbox_top_p": (
                float(self.chatterbox_top_p_var.get())
                if supports_chatterbox
                else self.preference_data.get("chatterbox_top_p")
            ),
            "chatterbox_top_k": (
                int(self.chatterbox_top_k_var.get())
                if supports_chatterbox
                else self.preference_data.get("chatterbox_top_k")
            ),
            "chatterbox_repetition_penalty": (
                float(self.chatterbox_repetition_penalty_var.get())
                if supports_chatterbox
                else self.preference_data.get("chatterbox_repetition_penalty")
            ),
            "chatterbox_seed": (
                _optional_int(self.chatterbox_seed_var.get())
                if supports_chatterbox
                else self.preference_data.get("chatterbox_seed")
            ),
            "chatterbox_norm_loudness": (
                bool(self.chatterbox_norm_loudness_var.get())
                if supports_chatterbox
                else self.preference_data.get("chatterbox_norm_loudness", True)
            ),
            "gpu_safety_enabled": bool(self.gpu_safety_enabled_var.get()),
            "gpu_start_temperature_c": int(self.gpu_start_temperature_var.get()),
            "gpu_abort_temperature_c": int(self.gpu_abort_temperature_var.get()),
            "gpu_abort_temperature_sustain_seconds": float(
                self.gpu_abort_temperature_sustain_var.get()
            ),
            "gpu_emergency_temperature_c": int(self.gpu_emergency_temperature_var.get()),
            "gpu_cooldown_max_wait_seconds": float(self.gpu_cooldown_max_wait_var.get()),
            "gpu_resume_temperature_c": int(self.gpu_resume_temperature_var.get()),
            "gpu_minimum_free_vram_mb": int(self.gpu_minimum_free_vram_var.get()),
            "gpu_runtime_minimum_free_vram_mb": int(self.gpu_runtime_minimum_free_vram_var.get()),
            "gpu_maximum_utilization_percent": int(self.gpu_maximum_utilization_var.get()),
            "gpu_maximum_encoder_utilization_percent": int(self.gpu_maximum_encoder_utilization_var.get()),
            "punctuation_pause_enabled": bool(self.punctuation_pause_enabled_var.get()),
            "sentence_pause_ms": int(self.pause_var.get()),
            "comma_pause_ms": int(self.comma_pause_var.get()),
            "clause_pause_ms": int(self.clause_pause_var.get()),
            "ellipsis_pause_ms": int(self.ellipsis_pause_var.get()),
            "chunk_pause_ms": int(self.chunk_pause_var.get()),
            "paragraph_pause_ms": int(self.paragraph_pause_var.get()),
            "srt_file_padding_ms": int(self.paragraph_pause_var.get()),
            "max_chunk_chars": int(self.chunk_var.get()),
            "overwrite": bool(self.overwrite_var.get()),
            "split_output": bool(self.split_output_var.get()),
            "output_audio_format": self._selected_output_audio_format(),
            "mp3_bitrate_kbps": int(self.mp3_bitrate_var.get()),
            "output_srt": bool(self.output_srt_var.get()),
            "srt_granularity": dict(SRT_GRANULARITY_CHOICES).get(self.srt_granularity_var.get(), "segment"),
            "join_split_output_audio": bool(self.split_output_var.get()) and bool(self.join_split_audio_var.get()),
            "provider_options": self._current_provider_options(),
        })
        self.preferences.save(self.preference_data)

    def _bind_preference_traces(self) -> None:
        variables = [
            self.language_var,
            self.model_var,
            self.voice_profile_var,
            self.speaker_var,
            self.codec_var,
            self.output_dir_var,
            self.output_stem_var,
            self.speed_var,
            self.pitch_var,
            self.emotion_var,
            self.runtime_target_var,
            self.temperature_var,
            self.top_k_var,
            self.piper_noise_scale_var,
            self.piper_noise_w_var,
            self.piper_seed_var,
            self.f5_nfe_step_var,
            self.f5_cfg_strength_var,
            self.f5_sway_sampling_coef_var,
            self.f5_cross_fade_duration_var,
            self.f5_target_rms_var,
            self.f5_remove_silence_var,
            self.f5_seed_var,
            self.f5_fix_duration_var,
            self.chatterbox_temperature_var,
            self.chatterbox_top_p_var,
            self.chatterbox_top_k_var,
            self.chatterbox_repetition_penalty_var,
            self.chatterbox_seed_var,
            self.chatterbox_norm_loudness_var,
            self.gpu_safety_enabled_var,
            self.gpu_start_temperature_var,
            self.gpu_abort_temperature_var,
            self.gpu_abort_temperature_sustain_var,
            self.gpu_emergency_temperature_var,
            self.gpu_cooldown_max_wait_var,
            self.gpu_resume_temperature_var,
            self.gpu_minimum_free_vram_var,
            self.gpu_runtime_minimum_free_vram_var,
            self.gpu_maximum_utilization_var,
            self.gpu_maximum_encoder_utilization_var,
            self.punctuation_pause_enabled_var,
            self.pause_var,
            self.comma_pause_var,
            self.clause_pause_var,
            self.ellipsis_pause_var,
            self.chunk_pause_var,
            self.paragraph_pause_var,
            self.chunk_var,
            self.overwrite_var,
            self.split_output_var,
            self.output_audio_format_var,
            self.mp3_bitrate_var,
            self.output_srt_var,
            self.srt_granularity_var,
            self.join_split_audio_var,
        ]
        for variable in variables:
            variable.trace_add("write", lambda *_args: self.save_preferences())
        self.output_audio_format_var.trace_add("write", lambda *_args: self._sync_mp3_bitrate_state())
        self.split_output_var.trace_add("write", lambda *_args: self._sync_join_split_audio_state())
        self.output_srt_var.trace_add("write", lambda *_args: self._sync_srt_granularity_state())
        self.gpu_safety_enabled_var.trace_add("write", lambda *_args: self._sync_gpu_safety_controls())
        self.punctuation_pause_enabled_var.trace_add(
            "write", lambda *_args: self._sync_punctuation_controls()
        )
        self._preference_trace_ready = True
        self.save_preferences()

    def _sync_srt_granularity_state(self) -> None:
        state = "readonly" if self.output_srt_var.get() else "disabled"
        for combo in self.srt_granularity_combos:
            combo.configure(state=state)

    def _sync_mp3_bitrate_state(self) -> None:
        state = "readonly" if self._selected_output_audio_format() == "mp3" else "disabled"
        for combo in self.mp3_bitrate_combos:
            combo.configure(state=state)

    def on_split_output_changed(self) -> None:
        self._sync_join_split_audio_state()
        self.save_preferences()

    def _sync_join_split_audio_state(self) -> None:
        split_enabled = bool(self.split_output_var.get())
        if not split_enabled and bool(self.join_split_audio_var.get()):
            self.join_split_audio_var.set(False)
        state = "normal" if split_enabled else "disabled"
        for check in self.join_split_audio_checks:
            check.configure(state=state)

    def generate_from_text(self) -> None:
        text = self.text_input.get("1.0", "end").strip()
        settings = self.current_settings()
        if not self._show_license_problem(settings.model_id):
            return
        self.text_output_dirs = []
        self._set_open_button_state(self.text_open_folder_button, self.text_output_dirs)
        append_log(self.text_log, self._generation_summary(settings, f"Nội dung nhập tay: {len(text)} ký tự"))
        self._run_background(
            "Đang tạo audio từ văn bản...",
            lambda progress, cancel: self.controller.generate_text(text, settings, progress, cancel),
            lambda result: self._handle_text_result(result),
            log_widget=self.text_log,
        )

    def generate_from_files(self, mode: str = "pending") -> None:
        settings = self.current_settings(for_files=True)
        if not self._show_license_problem(settings.model_id):
            return
        fingerprint = settings_fingerprint(asdict(settings))
        selected_ids = self._selected_source_item_ids()
        self.file_queue_store.mark_settings_outdated(fingerprint)
        self._reload_source_file_queue(select_ids=selected_ids)
        items = self._source_items_for_run(mode)
        if not items:
            messages = {
                "selected": "Hãy chọn ít nhất một file để chạy.",
                "failed": "Không có file lỗi để chạy lại.",
                "pending": "Không có file nào đang chờ chạy.",
            }
            messagebox.showinfo("Xử lý file", messages.get(mode, "Không có file để chạy."))
            return
        tasks = [(item.item_id, item.source_path) for item in items]
        self.file_output_dirs = []
        self._set_open_button_state(self.file_open_folder_button, self.file_output_dirs)
        append_log(self.file_log, self._generation_summary(settings, f"Số file sẽ chạy: {len(items)}"))
        for item in items:
            append_log(self.file_log, f"[{STATUS_LABELS[item.status]}] {item.source_path}")
        self._run_background(
            "Đang xử lý danh sách file...",
            lambda progress, cancel: self.controller.generate_files(
                tasks,
                settings,
                progress_callback=progress,
                file_event_callback=lambda event: self._record_file_generation_event(
                    event,
                    fingerprint,
                ),
                cancel_event=cancel,
            ),
            self._log_file_results,
            log_widget=self.file_log,
        )

    def _handle_text_result(self, result) -> None:
        append_log(self.text_log, format_result(result))
        self.text_output_dirs = _result_output_dirs([result])
        self._set_open_button_state(self.text_open_folder_button, self.text_output_dirs)

    def _record_file_generation_event(
        self,
        event: FileGenerationEvent,
        fingerprint: str,
    ) -> None:
        if event.status == FileQueueStatus.RUNNING:
            if event.message == "Đang khởi tạo...":
                self.file_queue_store.mark_running(event.item_id)
                self._file_progress_cache[event.item_id] = 0
            else:
                rounded = int(event.progress_percent)
                if self._file_progress_cache.get(event.item_id) != rounded:
                    self.file_queue_store.update_progress(
                        event.item_id,
                        event.progress_percent,
                        event.message,
                    )
                    self._file_progress_cache[event.item_id] = rounded
        elif event.status == FileQueueStatus.DONE and event.result is not None:
            self.file_queue_store.mark_done(
                event.item_id,
                job_id=event.result.job_id,
                output_paths=_result_output_paths(event.result),
                fingerprint=fingerprint,
                output_manifest=_result_output_manifest(event.result),
                detail=event.result.message,
            )
        elif event.status == FileQueueStatus.FAILED:
            self.file_queue_store.mark_failed(event.item_id, event.error or event.message)
        elif event.status == FileQueueStatus.CANCELLED:
            self.file_queue_store.mark_cancelled(event.item_id)
        self.root.after(0, lambda value=event: self._apply_file_generation_event(value))

    def _apply_file_generation_event(self, event: FileGenerationEvent) -> None:
        previous = self.source_file_items.get(event.item_id)
        try:
            current = self.file_queue_store.get(event.item_id)
        except KeyError:
            return
        self.source_file_items[event.item_id] = current
        status_changed = previous is None or previous.status != current.status
        if status_changed or not self.file_list.exists(event.item_id):
            self._refresh_source_file_list(select_ids=[event.item_id])
            return
        self.file_list.item(
            event.item_id,
            values=self._source_item_values(current),
            tags=(current.status.value,),
        )
        self._refresh_source_file_summary()

    def _log_file_results(self, outcomes: list[FileGenerationOutcome]) -> str:
        successful_results = []
        failed = 0
        for outcome in outcomes:
            if outcome.status == FileQueueStatus.DONE and outcome.result is not None:
                append_log(self.file_log, f"Hoàn tất: {outcome.source_path.name}")
                append_log(self.file_log, format_result(outcome.result))
                successful_results.append(outcome.result)
            else:
                failed += 1
                append_log(
                    self.file_log,
                    f"Lỗi: {outcome.source_path.name}: {outcome.error}",
                )
        self.file_output_dirs = _result_output_dirs(successful_results)
        self._set_open_button_state(self.file_open_folder_button, self.file_output_dirs)
        self._reload_source_file_queue()
        done = len(successful_results)
        return f"Hoàn tất: {done} thành công, {failed} lỗi."

    def copy_result_paths(self, scope: str, kind: str) -> None:
        paths = self._queue_result_paths(scope, kind)
        if not paths:
            self._show_no_result_paths(scope, kind)
            return
        self.root.clipboard_clear()
        self.root.clipboard_append(_path_lines(paths))
        self.status_var.set(
            f"Đã copy {self._format_count(len(paths))} path {RESULT_PATH_KIND_LABELS.get(kind, '')}."
        )

    def export_result_paths(self, scope: str, kind: str) -> None:
        paths = self._queue_result_paths(scope, kind)
        if not paths:
            self._show_no_result_paths(scope, kind)
            return
        target = filedialog.asksaveasfilename(
            title="Export path TXT",
            defaultextension=".txt",
            filetypes=[("Text", "*.txt"), ("Tất cả", "*.*")],
            initialfile=self._default_result_path_export_name(scope, kind),
        )
        if not target:
            return
        try:
            Path(target).write_text(_path_lines(paths) + "\n", encoding="utf-8")
        except OSError as exc:
            messagebox.showerror("Export TXT", f"Không ghi được file TXT: {exc}")
            return
        self.status_var.set(
            f"Đã export {self._format_count(len(paths))} path: {target}"
        )

    def _queue_result_paths(self, scope: str, kind: str) -> tuple[Path, ...]:
        paths: list[Path] = []
        for item in self._queue_result_items(scope):
            manifest = item.output_manifest
            if manifest.is_empty() and item.output_paths:
                manifest = FileQueueOutputManifest.from_flat_paths(item.output_paths)
            paths.extend(manifest.paths_for(kind))
        return _unique_paths(paths)

    def _queue_result_items(self, scope: str) -> list[FileQueueItem]:
        if scope == "selected":
            item_ids = self._selected_source_item_ids()
            return [
                self.source_file_items[item_id]
                for item_id in item_ids
                if self.source_file_items[item_id].status == FileQueueStatus.DONE
            ]
        return [
            item
            for item in sorted(self.source_file_items.values(), key=lambda value: value.position)
            if item.status == FileQueueStatus.DONE
        ]

    def _show_no_result_paths(self, scope: str, kind: str) -> None:
        if scope == "selected" and not self._selected_source_item_ids():
            messagebox.showinfo("Path kết quả", "Hãy chọn ít nhất một queue kết quả.")
            return
        label = RESULT_PATH_KIND_LABELS.get(kind, "kết quả")
        messagebox.showinfo("Path kết quả", f"Không có path {label} phù hợp.")

    def _default_result_path_export_name(self, scope: str, kind: str) -> str:
        scope_slug = RESULT_PATH_SCOPE_SLUGS.get(scope, "queue")
        kind_slug = RESULT_PATH_KIND_SLUGS.get(kind, "paths")
        return f"colin-tts-{scope_slug}-{kind_slug}.txt"

    def open_text_output_folder(self) -> None:
        self._open_output_folder(self.text_output_dirs)

    def open_file_output_folder(self) -> None:
        self._open_output_folder(self.file_output_dirs)

    def _open_output_folder(self, dirs: list[Path]) -> None:
        if not dirs:
            return
        os.startfile(str(dirs[0]))

    def _set_open_button_state(self, button: ttk.Button | None, dirs: list[Path]) -> None:
        if button is not None:
            button.configure(state="normal" if dirs else "disabled")

    def _generation_summary(self, settings: UiSettings, source: str) -> str:
        output_dir = settings.output_dir or "mặc định"
        output_stem = settings.output_stem or "tự động"
        f5_line = ""
        if self.controller.model_supports_f5_settings(settings.model_id):
            seed = settings.f5_seed if settings.f5_seed is not None else "random"
            fix_duration = settings.f5_fix_duration if settings.f5_fix_duration is not None else "tự động"
            f5_line = (
                f"\nF5-TTS: NFE {settings.f5_nfe_step}; CFG {settings.f5_cfg_strength}; "
                f"Sway {settings.f5_sway_sampling_coef}; Cross-fade {settings.f5_cross_fade_duration}s; "
                f"RMS {settings.f5_target_rms}; Seed {seed}; Fix duration {fix_duration}; "
                f"Remove silence: {'Có' if settings.f5_remove_silence else 'Không'}"
            )
        chatterbox_line = ""
        if self.controller.model_supports_chatterbox_settings(settings.model_id):
            seed = settings.chatterbox_seed if settings.chatterbox_seed is not None else "random"
            chatterbox_line = (
                f"\nChatterbox Turbo: Temperature {settings.chatterbox_temperature}; "
                f"Top-P {settings.chatterbox_top_p}; Top-K {settings.chatterbox_top_k}; "
                f"Repetition penalty {settings.chatterbox_repetition_penalty}; Seed {seed}; "
                f"Normalize loudness: {'Có' if settings.chatterbox_norm_loudness else 'Không'}"
                f"\nBảo vệ GPU: {'Bật' if settings.gpu_safety_enabled else 'Tắt'}; "
                f"đếm từ {settings.gpu_abort_temperature_c}°C/{settings.gpu_abort_temperature_sustain_seconds:g}s; "
                f"nguy cấp {settings.gpu_emergency_temperature_c}°C; "
                f"chạy lại ở {settings.gpu_resume_temperature_c}°C; "
                f"VRAM runtime {settings.gpu_runtime_minimum_free_vram_mb} MB; "
                f"cooldown tối đa {settings.gpu_cooldown_max_wait_seconds:g}s"
            )
        return (
            f"{source}\n"
            f"Model: {self.model_var.get()}; Ngôn ngữ: {self.language_var.get()}; "
            f"Profile: {self.voice_profile_var.get()}; Preset giọng: {self.speaker_var.get()}; "
            f"Codec: {self.codec_var.get()}; Thiết bị xử lý: {self.controller.runtime_target_label(settings.runtime_target)}\n"
            f"Temperature: {settings.temperature or 'mặc định'}; Top-K: {settings.top_k or 'mặc định'}; "
            f"Độ dài đoạn nhỏ: {settings.max_chunk_chars}; "
            f"Nghỉ chunk: {settings.chunk_pause_ms} ms; "
            f"Nghỉ dấu câu: .?! {settings.sentence_pause_ms} / "
            f", {settings.comma_pause_ms} / ;: {settings.clause_pause_ms} / "
            f"… {settings.ellipsis_pause_ms} ms; "
            f"Nghỉ giữa đoạn trong file tổng: {settings.paragraph_pause_ms} ms"
            f"{f5_line}{chatterbox_line}\n"
            f"Tách file: {'Có' if settings.split_output else 'Không'}; "
            f"Định dạng audio: {settings.output_audio_format.upper()}"
            f"{f' {settings.mp3_bitrate_kbps} kbps' if settings.output_audio_format == 'mp3' else ''}; "
            f"Xuất SRT: {'Có' if settings.output_srt else 'Không'}; "
            f"File audio tổng: {'Có' if settings.join_split_output_audio else 'Không'}; "
            f"Ghi đè: {'Có' if settings.overwrite else 'Không'}\n"
            f"Thư mục xuất: {output_dir}; Tên file xuất: {output_stem}"
        )

    def refresh_model_table(self) -> None:
        """Re-render the model table for the current provider filter and search."""
        provider_id = self.model_filter_map.get(self.model_filter_var.get())
        needle = self.model_search_var.get()
        selected = list(self.model_table.selection())
        for row in self.model_table.get_children():
            self.model_table.delete(row)
        shown = 0
        for model_id, provider, values in self._model_rows:
            if provider_id and provider_id != ALL_PROVIDERS and provider != provider_id:
                continue
            if not matches_search(str(values[0]), needle):
                continue
            self.model_table.insert("", "end", iid=model_id, values=values)
            shown += 1
        self.model_summary_var.set(f"Hiển thị {shown}/{len(self._model_rows)} model")
        restored = [item for item in selected if self.model_table.exists(item)]
        if restored:
            self.model_table.selection_set(restored)
        self.update_model_action_states()

    def refresh_models(self) -> None:
        if self._model_refresh_running:
            return
        self._model_refresh_running = True
        current_model_id = self._current_model_id()
        self.status_var.set("Đang kiểm tra model/runtime...")

        def worker() -> None:
            try:
                rows = []
                statuses = {}
                for item in self.controller.all_models():
                    runtime = self.controller.service.runtime_status_for(item.model_id)
                    statuses[item.model_id] = item
                    rows.append(
                        (
                            item.model_id,
                            item.provider,
                            (
                                item.display_name,
                                _short_text(item.usage, 86),
                                self.controller.provider_display_label(item.provider),
                                "Có" if item.required else "Không",
                                _model_status_label(item),
                                self.controller.runtime_device_label(runtime.actual_device),
                                _format_model_size(item),
                                str(item.storage_path or item.local_path),
                            ),
                        )
                    )
                runtime_text = self.controller.runtime_status_text(current_model_id)
                startup_notice = self.controller.startup_notice()
                setup_rows = [
                    (item.task_id, _setup_status_values(item))
                    for item in self.controller.setup_statuses(current_model_id)
                ]
            except Exception as exc:
                self.root.after(0, lambda err=exc: self._finish_model_refresh_error(err))
                return
            self.root.after(
                0,
                lambda: self._apply_model_refresh(
                    rows, runtime_text, startup_notice, setup_rows, statuses
                ),
            )

        threading.Thread(target=worker, daemon=True).start()

    def _apply_model_refresh(
        self, rows, runtime_text: str, startup_notice: str, setup_rows, statuses=None
    ) -> None:
        self._model_refresh_running = False
        self._model_rows = rows
        self._model_status_by_id = statuses or {}
        self.refresh_model_table()
        self._apply_setup_rows(setup_rows)
        self.model_info_var.set(self.controller.model_choice_info(self._current_model_id()))
        self.runtime_var.set(runtime_text)
        self.refresh_license_status()
        self.status_var.set(startup_notice)
        self.apply_model_capabilities()

    def _finish_model_refresh_error(self, error: Exception) -> None:
        self._model_refresh_running = False
        self.status_var.set(f"Chưa kiểm tra được model/runtime: {error}")

    def refresh_selected_setup(self) -> None:
        model_id = self._selected_model_table_id() or self._current_model_id()

        def worker() -> None:
            try:
                setup_rows = [
                    (item.task_id, _setup_status_values(item))
                    for item in self.controller.setup_statuses(model_id)
                ]
            except Exception as exc:
                setup_rows = [
                    (
                        "setup:error",
                        (
                            "setup",
                            "Kiểm tra setup",
                            "Lỗi",
                            "",
                            str(exc),
                        ),
                    )
                ]
            self.root.after(0, lambda: self._apply_setup_rows(setup_rows))

        threading.Thread(target=worker, daemon=True).start()

    def _apply_setup_rows(self, rows) -> None:
        if not hasattr(self, "setup_table"):
            return
        for row in self.setup_table.get_children():
            self.setup_table.delete(row)
        for task_id, values in rows:
            self.setup_table.insert("", "end", iid=task_id, values=values)

    def _selected_model_table_id(self) -> str | None:
        selected = self.model_table.selection()
        return selected[0] if selected else None

    def _prepare_initial_model_view(self) -> None:
        model_id = self._current_model_id()
        self.model_info_var.set(self.controller.model_choice_info(model_id))
        self.runtime_var.set("Đang kiểm tra runtime/model sau khi giao diện mở...")
        self.status_var.set("Đang mở giao diện; trạng thái model sẽ cập nhật sau vài giây.")
        self.apply_model_capabilities()

    def update_runtime_label(self) -> None:
        model_id = self._current_model_id()
        self.model_info_var.set(self.controller.model_choice_info(model_id))
        self.runtime_var.set(self.controller.runtime_status_text(model_id))

    def _update_profile_compat(self) -> None:
        if self.voice_source_mode_var.get() != "profile":
            self.profile_compat_var.set("")
            for label in self.profile_compat_labels:
                label.configure(foreground="#555555")
            return
        profile_id = self._selected_profile_id()
        model_id = self._current_model_id()
        if not profile_id:
            self.profile_compat_var.set("")
            for label in self.profile_compat_labels:
                label.configure(foreground="#555555")
            return
        try:
            compat = self.controller.profile_quality_for_model(profile_id, model_id)
        except Exception:
            self.profile_compat_var.set("")
            return
        self.profile_compat_var.set(compat.message)
        color = {"ok": "#2e7d32", "warn": "#e65100", "error": "#c62828"}.get(compat.status, "#555555")
        for label in self.profile_compat_labels:
            label.configure(foreground=color)

    def on_model_changed(self) -> None:
        self.update_runtime_label()
        self.apply_model_capabilities(prefer_default_preset=True)
        self._update_profile_compat()
        self.refresh_selected_setup()

    def on_voice_profile_changed(self) -> None:
        self.apply_model_capabilities()
        self._update_profile_compat()

    def on_voice_preset_changed(self) -> None:
        self.apply_model_capabilities(allow_empty_preset=True)

    def browse_fixed_samples(self) -> None:
        from omni_tts_core.fixed_voices import matches_voice, preview_path
        from omni_tts_core.media_player import MediaPlayerService

        model = self._current_model_id()
        service = self.controller.service
        spec = service.registry.get(model)
        samples = service.fixed_voice_info(model)
        dialog = tk.Toplevel(self.root)
        dialog.title("Nghe thử giọng ZeroTTS")
        dialog.transient(self.root)
        query = tk.StringVar(master=dialog)
        ttk.Label(dialog, text="Tìm theo tên, giới tính hoặc thể loại đọc").pack(anchor="w", padx=12, pady=6)
        ttk.Entry(dialog, textvariable=query).pack(fill="x", padx=12)
        choices = tk.Listbox(dialog, width=62, height=10, exportselection=False)
        choices.pack(fill="both", expand=True, padx=12, pady=8)
        visible = []

        def refresh(*_):
            choices.delete(0, "end")
            visible.clear()
            for key, info in samples.items():
                label = spec.voice_presets[key]
                if info.preview and matches_voice(label, query.get(), info):
                    choices.insert("end", label)
                    visible.append(key)
            if visible:
                choices.selection_set(0)

        def choose(apply=False):
            if not choices.curselection():
                return
            key = visible[choices.curselection()[0]]
            if apply:
                if model == self._current_model_id():
                    self.speaker_var.set(self._speaker_label_for_id(model, key))
                    self.on_voice_preset_changed()
                dialog.destroy()
                return
            try:
                MediaPlayerService().play_first_available([preview_path(spec, key)])
            except Exception as exc:
                messagebox.showerror("Không phát được mẫu", str(exc), parent=dialog)

        query.trace_add("write", refresh)
        choices.bind("<Double-Button-1>", lambda event: choose())
        ttk.Button(dialog, text="Nghe mẫu", command=choose).pack(side="left", padx=12, pady=10)
        ttk.Button(dialog, text="Dùng giọng này", command=lambda: choose(True)).pack(side="right", padx=12)
        refresh()
        dialog.grab_set()

    def on_voice_source_mode_changed(self) -> None:
        descriptor = self.controller.generation_form_descriptor(
            self._current_model_id(),
            self.voice_source_mode_var.get(),
        )
        self.voice_source_mode_var.set(descriptor.selected_voice_mode)
        if descriptor.selected_voice_mode == "fixed":
            self.voice_profile_var.set("Không dùng profile")
        else:
            self.speaker_var.set(NO_VOICE_PRESET_LABEL)
        self.apply_model_capabilities(prefer_default_preset=True)
        self._update_profile_compat()

    def apply_model_capabilities(
        self,
        prefer_default_preset: bool = False,
        allow_empty_preset: bool = False,
    ) -> None:
        model_id = self._current_model_id()
        caps = self.controller.model_capabilities(model_id)
        descriptor = self.controller.generation_form_descriptor(
            model_id,
            self.voice_source_mode_var.get(),
        )
        self.voice_source_mode_var.set(descriptor.selected_voice_mode)
        self._refresh_codec_choices(model_id)
        language_values = language_choices(caps.supported_languages)
        current_code = LANGUAGE_CODES.get(self.language_var.get(), "vi")
        if current_code not in caps.supported_languages:
            self.language_var.set(LANGUAGE_LABELS[caps.supported_languages[0]])
        for combo in self.language_combos:
            combo.configure(values=language_values, state="readonly")

        # Only offer devices this model can actually run on; picking CUDA for a
        # CPU-only model would fail with ConfigError at generation time.
        policy = self.controller.control_policy(model_id)
        self.piper_recommendation_var.set(policy.piper_recommendation)
        device_labels = [label for label, _value in policy.device_targets]
        for combo in self.runtime_target_combos:
            combo.configure(values=device_labels)
        if self.runtime_target_var.get() not in device_labels and device_labels:
            self.runtime_target_var.set(device_labels[0])

        _set_widgets_state(self.speed_spins, caps.supports_speed)
        for spin in self.speed_spins:
            spin.configure(from_=policy.speed_minimum, to=policy.speed_maximum)
        if not caps.supports_speed:
            self.speed_var.set(1.0)
        _set_widgets_state(self.pitch_spins, caps.supports_pitch_shift)
        if not caps.supports_pitch_shift:
            self.pitch_var.set(0.0)

        supports_sampling = self.controller.model_supports_sampling(model_id)
        _set_widgets_state(self.sampling_spins, supports_sampling)
        if supports_sampling and prefer_default_preset:
            self.temperature_var.set(self.controller.default_vieneu_temperature(model_id))
            self.top_k_var.set(self.controller.default_vieneu_top_k(model_id))
        elif not supports_sampling:
            self.temperature_var.set(1.0)
            self.top_k_var.set(50)

        supports_f5 = self.controller.model_supports_f5_settings(model_id)
        _set_widgets_state(self.f5_controls, supports_f5)
        if supports_f5 and prefer_default_preset:
            self._apply_f5_defaults(model_id)

        supports_chatterbox = self.controller.model_supports_chatterbox_settings(model_id)
        _set_widgets_state(self.chatterbox_controls, supports_chatterbox)
        # Provider tabs follow the policy so a Piper model does not show VieNeu,
        # F5-TTS and Chatterbox pages the user can never use.
        self._sync_tuning_tabs(policy)
        self._sync_punctuation_tabs(policy)
        self.gpu_scope_var.set(policy.gpu_scope_note)
        self._sync_gpu_safety_controls()
        if supports_chatterbox and prefer_default_preset:
            self._apply_chatterbox_defaults(model_id)

        if caps.supports_emotion:
            values = caps.emotions or ["natural"]
            if self.emotion_var.get() not in values:
                self.emotion_var.set(values[0])
            for combo in self.emotion_combos:
                combo.configure(values=values, state="readonly")
        else:
            self.emotion_var.set("natural")
            for combo in self.emotion_combos:
                combo.configure(values=["natural"], state="disabled")

        self._refresh_speaker_choices(
            model_id,
            include_none=not descriptor.requires_fixed_voice,
            prefer_default=prefer_default_preset,
            allow_empty=allow_empty_preset,
        )

        profile_state = "readonly" if descriptor.show_profile else "disabled"
        for combo in self.profile_combos:
            combo.configure(state=profile_state)
        if not descriptor.show_profile:
            self.voice_profile_var.set("Không dùng profile")

        speaker_state = "readonly" if descriptor.show_fixed_voice else "disabled"
        for button in self.sample_buttons:
            if descriptor.show_fixed_voice and self.controller.provider_of_model(model_id) == "zerotts":
                button.pack(anchor="w", pady=(0, 6))
            else:
                button.pack_forget()
        for combo in self.speaker_combos:
            combo.configure(state=speaker_state)
        if self.speaker_var.get() not in self.speaker_map:
            self.speaker_var.set(NO_VOICE_PRESET_LABEL)

        for frame in self.voice_mode_frames:
            _set_packed(frame, descriptor.show_voice_mode_selector)
        for frame in self.fixed_voice_frames:
            _set_packed(frame, descriptor.show_fixed_voice)
        for frame in self.profile_voice_frames:
            _set_packed(frame, descriptor.show_profile)
        for label in self.fixed_voice_labels:
            label.configure(text=descriptor.fixed_label)
        for label in self.profile_voice_labels:
            label.configure(text=descriptor.profile_label)

        self.voice_source_var.set(descriptor.status_text)
        if descriptor.show_profile and self.voice_profile_var.get() == "Không dùng profile":
            self.status_var.set(f"{self.model_var.get()} cần chọn Profile giọng.")
        self.save_preferences()

    def _apply_f5_defaults(self, model_id: str) -> None:
        defaults = self.controller.default_f5_settings(model_id)
        self.f5_nfe_step_var.set(int(defaults["f5_nfe_step"]))
        self.f5_cfg_strength_var.set(float(defaults["f5_cfg_strength"]))
        self.f5_sway_sampling_coef_var.set(float(defaults["f5_sway_sampling_coef"]))
        self.f5_cross_fade_duration_var.set(float(defaults["f5_cross_fade_duration"]))
        self.f5_target_rms_var.set(float(defaults["f5_target_rms"]))
        self.f5_remove_silence_var.set(bool(defaults["f5_remove_silence"]))
        self.f5_seed_var.set("")
        self.f5_fix_duration_var.set(0.0)

    def _apply_chatterbox_defaults(self, model_id: str) -> None:
        defaults = self.controller.default_chatterbox_settings(model_id)
        self.chatterbox_temperature_var.set(float(defaults["chatterbox_temperature"]))
        self.chatterbox_top_p_var.set(float(defaults["chatterbox_top_p"]))
        self.chatterbox_top_k_var.set(int(defaults["chatterbox_top_k"]))
        self.chatterbox_repetition_penalty_var.set(float(defaults["chatterbox_repetition_penalty"]))
        self.chatterbox_seed_var.set("")
        self.chatterbox_norm_loudness_var.set(bool(defaults["chatterbox_norm_loudness"]))
        self._apply_gpu_safety_defaults(model_id)

    def _apply_gpu_safety_defaults(self, model_id: str | None = None) -> None:
        defaults = self.controller.default_chatterbox_settings(model_id or self._current_model_id())
        self.gpu_safety_enabled_var.set(bool(defaults["gpu_safety_enabled"]))
        self.gpu_start_temperature_var.set(int(defaults["gpu_start_temperature_c"]))
        self.gpu_abort_temperature_var.set(int(defaults["gpu_abort_temperature_c"]))
        self.gpu_abort_temperature_sustain_var.set(
            float(defaults["gpu_abort_temperature_sustain_seconds"])
        )
        self.gpu_emergency_temperature_var.set(int(defaults["gpu_emergency_temperature_c"]))
        self.gpu_cooldown_max_wait_var.set(float(defaults["gpu_cooldown_max_wait_seconds"]))
        self.gpu_resume_temperature_var.set(int(defaults["gpu_resume_temperature_c"]))
        self.gpu_minimum_free_vram_var.set(int(defaults["gpu_minimum_free_vram_mb"]))
        self.gpu_runtime_minimum_free_vram_var.set(int(defaults["gpu_runtime_minimum_free_vram_mb"]))
        self.gpu_maximum_utilization_var.set(int(defaults["gpu_maximum_utilization_percent"]))
        self.gpu_maximum_encoder_utilization_var.set(
            int(defaults["gpu_maximum_encoder_utilization_percent"])
        )

    def _apply_punctuation_defaults(self) -> None:
        self.punctuation_pause_enabled_var.set(True)
        self.pause_var.set(320)
        self.comma_pause_var.set(90)
        self.clause_pause_var.set(180)
        self.ellipsis_pause_var.set(450)
        self._sync_punctuation_controls()
        self.save_preferences()

    def _sync_tuning_tabs(self, policy) -> None:
        """Show only the provider tuning tabs this model actually exposes."""
        self._configure_declarative_tuning(policy)
        groups = set(policy.tuning_groups)
        for notebook, tabs in self.tuning_tab_groups:
            if not notebook.winfo_exists():
                continue
            selected = notebook.select()
            for group_id, tab in tabs.items():
                visible = group_id in groups
                notebook.tab(tab, state="normal" if visible else "hidden")
                if not visible and selected == str(tab):
                    notebook.select(0)

    def _current_provider_options(self) -> dict:
        return {key: variable.get() for key, variable in self.provider_option_vars.items()}

    def _configure_declarative_tuning(self, policy) -> None:
        signature = (
            policy.model_id,
            tuple(
                (item.key, item.kind, item.default, item.minimum, item.maximum, item.step)
                for item in policy.provider_settings
            ),
        )
        if signature == self._provider_option_signature:
            return
        if self._provider_option_model:
            self._provider_option_cache[self._provider_option_model] = (
                self._current_provider_options()
            )
        saved = self._provider_option_cache.get(policy.model_id)
        if saved is None and self.preference_data.get("model_id") == policy.model_id:
            saved = dict(self.preference_data.get("provider_options") or {})
        saved = saved or {}
        self.provider_option_vars = {}
        for setting in policy.provider_settings:
            value = saved.get(setting.key, setting.default)
            if setting.kind == "boolean":
                variable = tk.BooleanVar(value=bool(value))
            elif setting.kind == "integer":
                variable = tk.IntVar(value=int(value))
            elif setting.kind == "number":
                variable = tk.DoubleVar(value=float(value))
            else:
                variable = tk.StringVar(value=str(value))
            variable.trace_add("write", lambda *_args: self.save_preferences())
            self.provider_option_vars[setting.key] = variable
        for tab in self.declarative_tuning_tabs:
            for child in tab.winfo_children():
                child.destroy()
            for setting in policy.provider_settings:
                variable = self.provider_option_vars[setting.key]
                if setting.kind == "boolean":
                    widget = ttk.Checkbutton(
                        tab, text=setting.label, variable=variable
                    )
                    widget.pack(anchor="w", pady=(2, 8))
                elif setting.kind == "choice":
                    ttk.Label(tab, text=setting.label).pack(anchor="w")
                    widget = ttk.Combobox(
                        tab,
                        textvariable=variable,
                        values=[value for _label, value in setting.choices],
                        state="readonly",
                    )
                    widget.pack(fill="x", pady=(4, 8))
                else:
                    ttk.Label(tab, text=setting.label).pack(anchor="w")
                    widget = ttk.Spinbox(
                        tab,
                        textvariable=variable,
                        from_=setting.minimum if setting.minimum is not None else -999999,
                        to=setting.maximum if setting.maximum is not None else 999999,
                        increment=setting.step or (1 if setting.kind == "integer" else 0.1),
                    )
                    widget.pack(fill="x", pady=(4, 8))
                attach_tooltip(widget, setting.tooltip)
        self._provider_option_model = policy.model_id
        self._provider_option_signature = signature

    def _sync_punctuation_tabs(self, policy) -> None:
        """The whole tab disappears when the selected provider cannot honour it."""
        visible = bool(policy.punctuation_pauses)
        for notebook, tab in self.punctuation_tab_groups:
            if not notebook.winfo_exists():
                continue
            selected = notebook.select()
            notebook.tab(tab, state="normal" if visible else "hidden")
            if not visible and selected == str(tab):
                notebook.select(0)
        self._sync_punctuation_controls()

    def _sync_punctuation_controls(self) -> None:
        try:
            supported = bool(
                self.controller.control_policy(self._current_model_id()).punctuation_pauses
            )
        except Exception:
            supported = False
        enabled = supported and bool(self.punctuation_pause_enabled_var.get())
        _set_widgets_state(self.punctuation_enable_checks, supported)
        _set_widgets_state(self.punctuation_controls, enabled)
        _set_widgets_state(self.punctuation_reset_buttons, supported)

    def _sync_gpu_safety_controls(self) -> None:
        """GPU thresholds are editable whenever this model can run on CUDA — the
        gate is global, not Chatterbox-only."""
        policy = self.controller.control_policy(self._current_model_id())
        _set_widgets_state(self.gpu_safety_controls, bool(policy.gpu_safety))
        enabled = bool(policy.gpu_safety) and bool(self.gpu_safety_enabled_var.get())
        _set_widgets_state(self.gpu_safety_threshold_controls, enabled)

    def refresh_voice_profiles(self) -> None:
        current = self.voice_profile_var.get()
        self.voice_profile_map = {"Không dùng profile": None}
        for profile in self.controller.all_voice_profiles():
            label = profile.name
            if profile.project:
                label = f"{profile.name} - {profile.project}"
            self.voice_profile_map[label] = profile.profile_id
        values = list(self.voice_profile_map.keys())
        for combo in self.voice_profile_combos:
            combo.configure(values=values)
        preferred_profile_id = self.preference_data.get("voice_profile_id")
        preferred_label = _label_for_value(self.voice_profile_map, preferred_profile_id)
        if preferred_label:
            self.voice_profile_var.set(preferred_label)
        elif current in self.voice_profile_map:
            self.voice_profile_var.set(current)
        else:
            self.voice_profile_var.set("Không dùng profile")
        self.apply_model_capabilities()
        self._update_profile_compat()

    def _on_model_selection(self) -> None:
        self.refresh_selected_setup()
        self.update_model_action_states()

    def update_model_action_states(self) -> None:
        """Enable each management button only when it has something valid to do."""
        selected = [
            self._model_status_by_id[model_id]
            for model_id in self.model_table.selection()
            if model_id in self._model_status_by_id
        ]
        self._model_action_policy = self.controller.model_action_policy(selected)
        for action, button in self.model_action_buttons.items():
            state = self._model_action_policy.state(action)
            button.configure(state="normal" if state.enabled else "disabled")
            attach_tooltip(button, state.tooltip)

    def _action_targets(self, action: str) -> tuple[str, ...]:
        return self._model_action_policy.state(action).targets

    def _run_model_action(self, action: str, busy_text: str, operation) -> None:
        """Run one model operation over every target the policy picked."""
        targets = self._action_targets(action)
        if not targets:
            return

        def job(_progress, _cancel) -> str:
            return "\n".join(f"{model_id}: {operation(model_id)}" for model_id in targets)

        self._run_background(
            f"{busy_text} ({len(targets)})...",
            job,
            lambda result: (self.refresh_models(), messagebox.showinfo("Thông báo", result)),
        )

    def download_selected_model(self) -> None:
        self._run_model_action(
            model_actions.DOWNLOAD, "Đang tải model", self.controller.download_model
        )

    def import_selected_local_model(self) -> None:
        targets = self._action_targets(model_actions.IMPORT_LOCAL)
        if not targets:
            return
        source_root = filedialog.askdirectory(
            title="Chọn extracted_models hoặc một package model"
        )
        if not source_root:
            return
        self._run_model_action(
            model_actions.IMPORT_LOCAL,
            "Đang nhập package model local",
            lambda model_id: self.controller.import_local_model(model_id, source_root),
        )

    def download_required_models(self) -> None:
        self._run_background(
            "Đang tải các model bắt buộc...",
            lambda _progress, _cancel: self.controller.download_required_models(),
            lambda result: (self.refresh_models(), messagebox.showinfo("Thông báo", result)),
        )

    def remove_selected_model(self) -> None:
        targets = self._action_targets(model_actions.REMOVE)
        if not targets:
            return
        preview = "\n\n".join(
            self.controller.model_removal_preview(model_id) for model_id in targets
        )
        question = f"Gỡ {len(targets)} model?\n\n{preview}\n\nBạn có muốn tiếp tục?"
        if not messagebox.askyesno("Xác nhận gỡ model", question):
            return
        self._run_model_action(
            model_actions.REMOVE, "Đang gỡ model", self.controller.remove_model
        )

    def install_gpu_for_selected_model(self) -> None:
        self._run_model_action(
            model_actions.INSTALL_GPU, "Đang cài tăng tốc GPU", self.controller.install_gpu_for_model
        )

    def install_base_for_selected_model(self) -> None:
        self._run_model_action(
            model_actions.INSTALL_WORKER,
            "Đang cài worker/môi trường",
            self.controller.install_base_for_model,
        )

    def open_selected_model_storage(self) -> None:
        targets = self._action_targets(model_actions.OPEN_STORAGE)
        if targets:
            self.controller.open_model_storage(targets[0])

    def refresh_license_status(self) -> None:
        if self.license_panel is not None:
            self.license_panel.refresh_status()

    def _show_license_problem(self, model_id: str) -> bool:
        try:
            self.controller.validate_license_for_model(model_id)
        except OmniTtsError as exc:
            self.refresh_license_status()
            self._show_license_tab()
            messagebox.showwarning("Bản quyền", str(exc))
            return False
        return True

    def _show_license_tab(self) -> None:
        if self.notebook is None or self.license_panel is None:
            return
        self.notebook.select(self.license_panel)
        self.license_panel.focus_import_button()
        self.root.update_idletasks()

    def _run_background(self, message: str, work, on_success, log_widget: tk.Text | None = None) -> None:
        if self.active_cancel_event is not None:
            messagebox.showinfo("Thông báo", "Đang có tác vụ chạy. Hãy đợi hoặc bấm Hủy.")
            return
        cancel_event = Event()
        self.active_cancel_event = cancel_event
        self.active_log_widget = log_widget
        self.status_var.set(message)
        self.progress_var.set(0.0)
        if log_widget is not None:
            append_log(log_widget, f"Bắt đầu tác vụ: {message}")
        self._set_busy(True)
        self.root.update_idletasks()

        def report_progress(event: ProgressEvent) -> None:
            self._queue_progress(event)

        def runner() -> None:
            try:
                result = work(report_progress, cancel_event)
            except GenerationCancelled:
                self.root.after(0, self._finish_cancelled)
            except OmniTtsError as exc:
                message = f"Lỗi: {exc}"
                self.root.after(0, lambda msg=message: self._finish_error(msg))
            except Exception as exc:
                message = f"Lỗi không mong muốn: {exc}"
                self.root.after(0, lambda msg=message: self._finish_error(msg))
            else:
                self.root.after(0, lambda value=result: self._finish_success(on_success, value))

        threading.Thread(target=runner, daemon=True).start()

    def _queue_progress(self, event: ProgressEvent) -> None:
        self._pending_progress_event = event
        now = time.monotonic()
        if self._pending_progress_after and now - self._last_progress_update < 0.1:
            return
        self._pending_progress_after = True
        self.root.after(0, self._flush_progress)

    def _flush_progress(self) -> None:
        self._pending_progress_after = False
        event = self._pending_progress_event
        if event is None:
            return
        self._pending_progress_event = None
        self._last_progress_update = time.monotonic()
        self._show_progress(event)

    def cancel_current_task(self) -> None:
        if self.active_cancel_event is None:
            return
        self.active_cancel_event.set()
        self.cancel_button.configure(state="disabled")
        self.status_var.set("Đang hủy tác vụ...")

    def _show_progress(self, event: ProgressEvent) -> None:
        self.progress_var.set(event.percent)
        self.status_var.set(f"{event.message} ({event.percent:.0f}%)")
        if self.active_log_widget is not None:
            append_log(self.active_log_widget, f"{event.message} ({event.percent:.0f}%)")

    def _finish_success(self, on_success, result) -> None:
        completion_message = on_success(result)
        self.progress_var.set(100.0)
        self.status_var.set(
            completion_message if isinstance(completion_message, str) else "Hoàn tất."
        )
        if self.active_log_widget is not None:
            append_log(self.active_log_widget, "Hoàn tất tác vụ.")
        self._set_busy(False)

    def _finish_cancelled(self) -> None:
        self._reload_source_file_queue()
        self.status_var.set("Đã hủy tác vụ.")
        if self.active_log_widget is not None:
            append_log(self.active_log_widget, "Đã hủy tác vụ.")
        self._set_busy(False)

    def _finish_error(self, message: str) -> None:
        self.status_var.set(message)
        if self.active_log_widget is not None:
            append_log(self.active_log_widget, message)
        self._set_busy(False)

    def _set_busy(self, busy: bool) -> None:
        self.active_cancel_event = self.active_cancel_event if busy else None
        if not busy:
            self.active_log_widget = None
        state = "disabled" if busy else "normal"
        for button in self.action_buttons:
            button.configure(state=state)
        self.cancel_button.configure(state="normal" if busy else "disabled")
        if busy:
            self._start_busy_tick()
        else:
            self._stop_busy_tick()

    def _start_busy_tick(self) -> None:
        if self._busy_tick_id is not None:
            return
        self._busy_tick()

    def _busy_tick(self) -> None:
        if self.active_cancel_event is None:
            self._busy_tick_id = None
            return
        self.root.update_idletasks()
        self._busy_tick_id = self.root.after(500, self._busy_tick)

    def _stop_busy_tick(self) -> None:
        if self._busy_tick_id is not None:
            self.root.after_cancel(self._busy_tick_id)
            self._busy_tick_id = None


def _set_widgets_state(widgets: list, enabled: bool) -> None:
    state = "normal" if enabled else "disabled"
    for widget in widgets:
        widget.configure(state=state)


def _set_packed(widget, visible: bool) -> None:
    """Show/hide a voice form row while preserving its grid position."""
    if visible:
        widget.grid()
    else:
        widget.grid_remove()


def _optional_text(value) -> str:
    if value is None:
        return ""
    return str(value)


def _optional_int(value) -> int | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return int(text)
    except ValueError:
        return None


def _optional_positive_float(value) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _label_for_value(mapping: dict[str, str | None], value: str | None) -> str | None:
    if value is None:
        return None
    for label, item_value in mapping.items():
        if item_value == value:
            return label
    return None


def _model_status_label(item) -> str:
    if item.worker_installed is False:
        return "Chưa cài worker"
    if item.hf_cached is False:
        return "Thiếu HF cache"
    if item.installed:
        return "Model đã tải" if item.worker_installed is not True else "Worker + model OK"
    if item.worker_installed is True:
        return "Worker OK, thiếu model"
    return "Chưa tải"


def _format_model_size(item) -> str:
    total = item.total_size_mb if item.total_size_mb else item.size_mb
    if total >= 1024:
        return f"{total / 1024:.2f} GB"
    return f"{total:.0f} MB"


def _setup_status_values(item) -> tuple[str, str, str, str, str]:
    action = item.action_label if item.can_run else ""
    if item.script_name and action:
        action = f"{action} ({item.script_name})"
    return (
        _setup_scope_label(item.scope),
        item.label,
        _setup_status_label(item.status),
        action,
        _short_text(item.detail, 150),
    )


def _setup_scope_label(value: str) -> str:
    return {
        "environment": "Máy",
        "storage": "Storage",
        "model": "Model",
        "runtime": "Runtime",
        "worker": "Worker",
        "gpu": "GPU",
    }.get(value, value)


def _setup_status_label(value: str) -> str:
    return {
        "ok": "OK",
        "missing": "Thiếu",
        "warning": "Cảnh báo",
        "optional": "Tùy chọn",
        "error": "Lỗi",
    }.get(value, value)


def _short_text(value: str, limit: int) -> str:
    text = " ".join((value or "").split())
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 1)].rstrip() + "…"


def _result_output_dirs(results) -> list[Path]:
    dirs: list[Path] = []
    seen: set[Path] = set()
    for result in results:
        paths = list(result.item_audio_paths) if result.item_audio_paths else [result.audio_path]
        for path in paths:
            folder = path.parent
            if folder not in seen:
                dirs.append(folder)
                seen.add(folder)
    return dirs


def _result_output_paths(result) -> list[Path]:
    return result_output_paths(result)


def _result_output_manifest(result) -> FileQueueOutputManifest:
    return result_output_manifest(result)


def _unique_paths(paths) -> tuple[Path, ...]:
    unique: list[Path] = []
    seen: set[str] = set()
    for value in paths:
        if value is None:
            continue
        path = Path(value)
        key = str(path).casefold()
        if key in seen:
            continue
        seen.add(key)
        unique.append(path)
    return tuple(unique)


def _path_lines(paths: tuple[Path, ...]) -> str:
    return "\n".join(str(path) for path in paths)


def _short_display(value: str, limit: int) -> str:
    text = " ".join(str(value or "").split())
    return text if len(text) <= limit else f"{text[: limit - 1]}…"

"""AppController: the single UI-facing facade over TtsService + licensing.

Ported from the tkinter controller but decoupled from any GUI toolkit and from
GenerationSettings (the UI-agnostic form snapshot). A GUI holds one
AppController and never talks to TtsService directly.

The optional ``safety_gate`` is consulted before text generation and before
each queued file so GPU preflight protection applies globally, for every CUDA
provider — not only Chatterbox.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from threading import Event, Lock
from typing import Callable, Protocol

from omni_tts_core.authoring.capabilities import AuthoringPolicy
from omni_tts_core.authoring.schemas import (
    AiProviderSettings,
    AuthoringBrief,
    AuthoringControlScope,
    AuthoringPreset,
    AuthoringSession,
    AuthoringSourceResolution,
    VoiceContext,
    VoicePresentation,
)
from omni_tts_core.authoring.service import AuthoringService
from omni_tts_core.authoring.voice_context import VoiceContextResolver
from omni_tts_core.chunk_join import (
    describe_chunk_join_policy,
    resolve_chunk_join_policy,
)
from omni_tts_core.desktop_paths import DesktopPathService
from omni_tts_core.file_queue import FileQueueOutputManifest, FileQueueStatus
from omni_tts_core.higgs.endpoint_capabilities import (
    endpoint_capabilities,
    endpoint_preset_voices,
)
from omni_tts_core.higgs.script import (
    HiggsScriptAnalysis,
    compile_higgs_chunks,
    validate_higgs_script,
)
from omni_tts_core.gpu_safety import gpu_temperature_guidance
from omni_tts_core.generation_concurrency import GenerationCoordinator
from omni_tts_core.media_player import MediaPlayerService
from omni_tts_core.pause_presets import (
    PunctuationPausePreset,
    PunctuationPausePresetStore,
)
from omni_tts_core.provider_registry import provider_descriptor
from omni_tts_core.progress import ProgressCallback, ProgressEvent, check_cancel
from omni_tts_core.remote.higgs_sglang import EndpointCheckResult, HiggsSglangClient
from omni_tts_core.runtime_devices import RUNTIME_TARGET_CHOICES, runtime_target_label
from omni_tts_core.service import TtsService
from omni_tts_core.text.source_reader import text_units_from_blank_lines
from omni_tts_core.ui_presenters import labels, model_groups
from omni_tts_core.ui_presenters.control_policy import (
    GenerationControlPolicy,
    build_policy,
)
from omni_tts_core.ui_presenters.licensing import required_features_for_model
from omni_tts_core.ui_presenters.model_actions import ModelActionPolicy, build_action_policy
from omni_tts_core.ui_presenters.settings_state import GenerationSettings
from omni_tts_core.voice_profile_policy import ProfileCompatibility
from omni_tts_shared.errors import GenerationCancelled, GpuSafetyError, OmniTtsError
from omni_tts_shared.pronunciation import (
    PronunciationAnalysis,
    PronunciationPreset,
    PronunciationRule,
    PronunciationSelection,
)
from omni_tts_shared.schemas import (
    GenerateSpeechRequest,
    GenerateSpeechResult,
    GenerationFormDescriptor,
    ModelCapabilities,
    ModelStatus,
    ProfileSaveWarning,
    RuntimeStatus,
    SetupTaskStatus,
    VoiceProfile,
)


@dataclass(frozen=True)
class FileGenerationEvent:
    item_id: str
    source_path: Path
    status: FileQueueStatus
    progress_percent: float = 0.0
    message: str = ""
    result: GenerateSpeechResult | None = None
    error: str = ""


@dataclass(frozen=True)
class FileGenerationOutcome:
    item_id: str
    source_path: Path
    status: FileQueueStatus
    result: GenerateSpeechResult | None = None
    error: str = ""


@dataclass(frozen=True)
class FileGenerationTask:
    """One queue file with an optional per-item pronunciation override."""

    item_id: str
    source_path: Path
    pronunciation: PronunciationSelection | None = None


FileEventCallback = Callable[[FileGenerationEvent], None]
StatusCallback = Callable[[str], None]


class SafetyGateProtocol(Protocol):
    def wait_before_generation(
        self,
        settings: GenerationSettings,
        cancel_event: Event | None,
        status_callback: StatusCallback | None,
    ) -> None: ...


class LicenseProviderProtocol(Protocol):
    def get_status(self): ...

    def current_device_id(self) -> str: ...

    def install_license(self, source_path: Path): ...


class AppController:
    def __init__(
        self,
        service: TtsService | None = None,
        license_provider: LicenseProviderProtocol | None = None,
        safety_gate: SafetyGateProtocol | None = None,
        media_player: MediaPlayerService | None = None,
        generation_coordinator: GenerationCoordinator | None = None,
        desktop_paths: DesktopPathService | None = None,
        pause_presets: PunctuationPausePresetStore | None = None,
        authoring_service: AuthoringService | None = None,
    ) -> None:
        self.service = service or TtsService()
        self.license_provider = license_provider or _default_license_provider()
        self.safety_gate = safety_gate
        self.media_player = media_player or MediaPlayerService()
        self.desktop_paths = desktop_paths or DesktopPathService()
        self.pause_presets = pause_presets or PunctuationPausePresetStore()
        self.authoring = authoring_service or AuthoringService()
        self.voice_context_resolver = VoiceContextResolver(
            self.authoring.state_store
        )
        self.generation_coordinator = generation_coordinator or GenerationCoordinator(
            self.service
        )

    # --- VRAM / engine lifecycle -------------------------------------------

    def release_vram(self) -> list[str]:
        """Unload every resident model and free its VRAM. Returns model ids freed."""
        return self.service.release_engines()

    def resident_models(self) -> list[str]:
        """Model ids currently holding an engine (and possibly VRAM)."""
        return self.service.resident_models()

    def set_remote_switch_confirm(self, callback: Callable[..., bool] | None) -> None:
        self.service.set_remote_switch_confirm(callback)

    # --- Model catalog / choices -------------------------------------------

    def model_choices(
        self,
        provider_id: str | None = None,
        query: str = "",
    ) -> list[tuple[str, str]]:
        """Model choices, optionally limited by provider and search query."""
        return model_groups.models_for_provider(
            self.service.registry.tts_models(), provider_id, query
        )

    def provider_choices(self) -> list[tuple[str, str]]:
        return model_groups.provider_choices(self.service.registry.tts_models())

    def provider_of_model(self, model_id: str | None) -> str:
        return model_groups.provider_of_model(self.service.registry.tts_models(), model_id)

    def model_choice_info(self, model_id: str) -> str:
        return labels.model_choice_info(self.service.registry.get(model_id))

    def all_models(self, provider_id: str | None = None) -> list[ModelStatus]:
        """Model statuses grouped by provider, optionally limited to one."""
        items = model_groups.filter_by_provider(self.service.list_models(), provider_id)
        return model_groups.sort_by_provider(items)

    def model_provider_choices(self) -> list[tuple[str, str]]:
        """Provider filter choices counted over the full model catalog."""
        return model_groups.provider_choices(self.service.list_models())

    def provider_display_label(self, provider_id: str) -> str:
        return model_groups.provider_label(provider_id)

    def model_action_policy(self, selected: list[ModelStatus]) -> ModelActionPolicy:
        """Which management buttons apply to the current table selection."""
        return build_action_policy(selected)

    def runtime_statuses(self) -> list[RuntimeStatus]:
        return self.service.list_runtime_statuses()

    def setup_statuses(self, model_id: str | None = None) -> list[SetupTaskStatus]:
        return self.service.setup_statuses(model_id)

    def model_capabilities(self, model_id: str) -> ModelCapabilities:
        return self.service.model_capabilities(model_id)

    def generation_form_descriptor(
        self,
        model_id: str,
        preferred_mode: str | None = None,
    ) -> GenerationFormDescriptor:
        return self.service.generation_form_descriptor(model_id, preferred_mode)

    def provider_of(self, model_id: str) -> str:
        return self.service.registry.get(model_id).provider

    def control_policy(self, model_id: str) -> GenerationControlPolicy:
        """Which generation controls this model actually honours."""
        return build_policy(
            spec=self.service.registry.get(model_id),
            capabilities=self.service.model_capabilities(model_id),
            runtime_status=self.service.runtime_status_for(model_id),
            supports_codec=self.service.supports_vieneu_codec(model_id),
            supports_sampling=self.service.supports_vieneu_sampling(model_id),
            supports_f5=self.service.supports_f5_settings(model_id),
            supports_chatterbox=self.service.supports_chatterbox_settings(model_id),
        )

    def chunk_join_description(self, model_id: str, requested_mode: str) -> str:
        """Human-readable effective policy; frontends do not branch by provider."""
        spec = self.service.registry.get(model_id)
        return describe_chunk_join_policy(
            resolve_chunk_join_policy(
                requested_mode,
                provider_descriptor(spec.provider),
            )
        )

    # --- Provider-neutral AI authoring ------------------------------------

    def authoring_policy(self, model_id: str) -> AuthoringPolicy:
        provider_id = self.provider_of_model(model_id)
        return self.authoring.policy(provider_descriptor(provider_id))

    def authoring_brief_choices(self):
        return self.authoring.brief_choices()

    def authoring_feature_descriptors(self, dialect_id: str):
        return self.authoring.feature_descriptors(dialect_id)

    def authoring_scope_presets(self, dialect_id: str):
        return self.authoring.scope_presets(dialect_id)

    def normalize_authoring_brief(
        self,
        brief: AuthoringBrief,
        dialect_id: str,
    ) -> AuthoringBrief:
        return self.authoring.normalize_brief(brief, dialect_id)

    def authoring_scope_summary(
        self,
        scope: AuthoringControlScope,
        dialect_id: str,
    ) -> str:
        return self.authoring.scope_summary(scope, dialect_id)

    def authoring_ai_provider_choices(self) -> list[tuple[str, str]]:
        return self.authoring.ai_provider_choices()

    def authoring_ai_settings(self) -> AiProviderSettings:
        return self.authoring.settings()

    def save_authoring_ai_settings(
        self, payload: AiProviderSettings | dict
    ) -> AiProviderSettings:
        return self.authoring.save_settings(payload)

    def authoring_model_choices(self, provider_id: str | None = None) -> list[str]:
        return self.authoring.model_choices(provider_id)

    def authoring_model_supports_temperature(
        self, model: str, provider_id: str | None = None
    ) -> bool:
        return self.authoring.model_supports_temperature(model, provider_id)

    def authoring_keys(
        self, provider_id: str = "gemini"
    ) -> list[dict[str, str]]:
        return self.authoring.safe_keys(provider_id)

    def authoring_active_key_count(self, provider_id: str = "gemini") -> int:
        return self.authoring.active_key_count(provider_id)

    def add_authoring_key(
        self, name: str, value: str, provider_id: str = "gemini"
    ) -> bool:
        return self.authoring.add_key(name, value, provider_id)

    def update_authoring_key(
        self,
        old_name: str,
        new_name: str,
        value: str,
        provider_id: str = "gemini",
    ) -> bool:
        return self.authoring.update_key(
            old_name, new_name, value, provider_id
        )

    def remove_authoring_key(
        self, name: str, provider_id: str = "gemini"
    ) -> bool:
        return self.authoring.remove_key(name, provider_id)

    def reset_authoring_key(
        self, name: str, provider_id: str = "gemini"
    ) -> bool:
        return self.authoring.reset_key(name, provider_id)

    def import_authoring_keys(
        self, path: Path, provider_id: str = "gemini"
    ):
        return self.authoring.import_keys(path, provider_id)

    def test_authoring_connection(self) -> str:
        return self.authoring.test_connection()

    def refresh_authoring_models(self) -> list[str]:
        return self.authoring.refresh_models()

    def last_authoring_brief(self) -> AuthoringBrief:
        return self.authoring.last_brief()

    def authoring_presets(self) -> list[AuthoringPreset]:
        return self.authoring.presets()

    def recent_authoring_sessions(
        self,
        *,
        source_text: str = "",
        dialect_id: str = "",
        limit: int = 20,
    ) -> list[AuthoringSession]:
        return self.authoring.recent_sessions(
            source_text=source_text,
            dialect_id=dialect_id,
            limit=limit,
        )

    def resolve_authoring_source(
        self,
        current_text: str,
        dialect_id: str,
    ) -> AuthoringSourceResolution:
        return self.authoring.resolve_source(current_text, dialect_id)

    def save_authoring_preset(
        self,
        name: str,
        brief: AuthoringBrief,
        *,
        voice_profile_id: str = "",
        dialect_id: str = "",
    ) -> AuthoringPreset:
        return self.authoring.save_preset(
            name,
            brief,
            voice_profile_id=voice_profile_id,
            dialect_id=dialect_id,
        )

    def resolve_authoring_voice_context(
        self,
        settings: GenerationSettings,
        *,
        presentation: VoicePresentation = "auto",
        description: str = "",
        remember: bool = False,
    ) -> VoiceContext:
        profile = None
        if settings.voice_source_mode == "profile" and settings.voice_profile_id:
            profile = self.service.get_voice_profile(settings.voice_profile_id)
        fixed_voice_id = ""
        if profile is None:
            fixed_voice_id = (
                settings.higgs_voice
                or settings.speaker_id
                or "default"
            )
        return self.voice_context_resolver.resolve(
            profile=profile,
            fixed_voice_id=fixed_voice_id,
            presentation=presentation,
            description=description,
            remember=remember,
        )

    def generate_authoring_candidates(
        self,
        source_text: str,
        brief: AuthoringBrief | dict,
        voice_context: VoiceContext | dict,
        dialect_id: str,
        *,
        parent_candidate_id: str = "",
        on_notice: Callable[[str], None] | None = None,
        cancel_event: Event | None = None,
    ) -> AuthoringSession:
        resolved_brief = (
            brief
            if isinstance(brief, AuthoringBrief)
            else AuthoringBrief.model_validate(brief)
        )
        resolved_voice = (
            voice_context
            if isinstance(voice_context, VoiceContext)
            else VoiceContext.model_validate(voice_context)
        )
        return self.authoring.generate(
            source_text,
            resolved_brief,
            resolved_voice,
            dialect_id,
            parent_candidate_id=parent_candidate_id,
            on_notice=on_notice,
            cancel_event=cancel_event,
        )

    # --- Runtime devices ----------------------------------------------------

    def runtime_target_choices(self) -> list[tuple[str, str]]:
        return [(label, value) for label, value in RUNTIME_TARGET_CHOICES]

    def runtime_target_label(self, value: str | None) -> str:
        return runtime_target_label(value)

    def runtime_status_text(self, model_id: str) -> str:
        return labels.runtime_status_text(self.service.runtime_status_for(model_id))

    def runtime_status_for(self, model_id: str) -> RuntimeStatus:
        return self.service.runtime_status_for(model_id)

    # --- Provider-specific capabilities ------------------------------------

    def model_supports_codec(self, model_id: str) -> bool:
        return self.service.supports_vieneu_codec(model_id)

    def model_supports_sampling(self, model_id: str) -> bool:
        return self.service.supports_vieneu_sampling(model_id)

    def default_vieneu_temperature(self, model_id: str) -> float:
        return self.service.default_vieneu_temperature(model_id)

    def default_vieneu_top_k(self, model_id: str) -> int:
        return self.service.default_vieneu_top_k(model_id)

    def model_supports_f5_settings(self, model_id: str) -> bool:
        return self.service.supports_f5_settings(model_id)

    def default_f5_settings(self, model_id: str) -> dict[str, object]:
        return self.service.default_f5_settings(model_id)

    def model_supports_chatterbox_settings(self, model_id: str) -> bool:
        return self.service.supports_chatterbox_settings(model_id)

    def default_chatterbox_settings(self, model_id: str) -> dict[str, object]:
        return self.service.default_chatterbox_settings(model_id)

    def gpu_temperature_guidance(self) -> str:
        return gpu_temperature_guidance()

    def check_higgs_endpoint(self, settings: GenerationSettings) -> EndpointCheckResult:
        """Check health/model discovery using the same core settings as generation."""
        request = settings.to_request("Kiểm tra kết nối")
        if request.remote_endpoint is None or request.higgs is None:
            raise OmniTtsError("Thiếu cấu hình Higgs Remote.")
        return HiggsSglangClient(request.remote_endpoint, request.higgs).check()

    def higgs_endpoint_capabilities(self, settings: GenerationSettings):
        return endpoint_capabilities(settings.remote_api_flavor)

    def analyze_higgs_script(self, text: str) -> HiggsScriptAnalysis:
        return validate_higgs_script(text)

    def preview_higgs_script(
        self, text: str, settings: GenerationSettings
    ) -> list[str]:
        if self.provider_of(settings.model_id) != "higgs_remote":
            raise OmniTtsError("Chỉ model Higgs mới biên dịch Higgs Script.")
        request = settings.to_request(text)
        chunks: list[str] = []
        for unit in text_units_from_blank_lines(text):
            chunks.extend(
                compile_higgs_chunks(
                    unit.text,
                    request.language,
                    request.max_chunk_chars,
                    request.higgs,
                )
            )
        return chunks

    def higgs_custom_voice_choices(
        self, settings: GenerationSettings
    ) -> list[tuple[str, str]]:
        if self.provider_of(settings.model_id) != "higgs_remote":
            return []
        choices = list(endpoint_preset_voices(settings.remote_api_flavor))
        if not endpoint_capabilities(
            settings.remote_api_flavor
        ).supports_custom_voice_create:
            return choices
        choices.extend(
            (f"{voice.title} · Custom Higgs", voice.voice_id)
            for voice in self.service.list_higgs_custom_voices(
                settings.remote_endpoint_id
            )
        )
        return choices

    def create_higgs_custom_voice(
        self,
        settings: GenerationSettings,
        profile_id: str,
        title: str,
    ):
        if not endpoint_capabilities(
            settings.remote_api_flavor
        ).supports_custom_voice_create:
            raise OmniTtsError(
                "Endpoint hiện tại không khai báo API tạo Custom Voice."
            )
        request = settings.to_request("Tạo Custom Voice")
        if request.remote_endpoint is None:
            raise OmniTtsError("Thiếu cấu hình endpoint Higgs.")
        return self.service.create_higgs_custom_voice(
            endpoint=request.remote_endpoint,
            profile_id=profile_id,
            title=title,
        )

    def vieneu_codec_choices(self, model_id: str) -> list[tuple[str, str]]:
        return self.service.list_vieneu_codecs(model_id)

    def default_vieneu_codec_repo(self, model_id: str) -> str | None:
        return self.service.default_vieneu_codec_repo(model_id)

    def valid_vieneu_codec_repo(self, model_id: str, codec_repo: str | None) -> str | None:
        return self.service.valid_vieneu_codec_repo(model_id, codec_repo)

    def voice_preset_choices(
        self, model_id: str, include_none: bool = True
    ) -> list[tuple[str, str]]:
        return self.service.list_voice_presets(model_id, include_none=include_none)

    def default_voice_preset_id(self, model_id: str) -> str | None:
        return self.service.default_voice_preset_id(model_id)

    def has_voice_presets(self, model_id: str) -> bool:
        return self.service.has_voice_presets(model_id)

    def valid_voice_preset_id(self, model_id: str, preset_id: str | None) -> str | None:
        return self.service.valid_voice_preset_id(model_id, preset_id)

    # --- Voice profiles -----------------------------------------------------

    def voice_profile_choices(self) -> list[tuple[str, str]]:
        return [(item.name, item.profile_id) for item in self.service.list_voice_profiles()]

    def all_voice_profiles(self) -> list[VoiceProfile]:
        return self.service.list_voice_profiles()

    def voice_profile(self, profile_id: str) -> VoiceProfile:
        return self.service.get_voice_profile(profile_id)

    # --- Pronunciation dictionary ------------------------------------------

    def pronunciation_presets(self) -> list[PronunciationPreset]:
        return self.service.list_pronunciation_presets()

    def pronunciation_preset(self, preset_id: str) -> PronunciationPreset:
        return self.service.get_pronunciation_preset(preset_id)

    def save_pronunciation_preset(
        self,
        *,
        name: str,
        rules: list[PronunciationRule | dict],
        project: str = "",
        tags: list[str] | None = None,
        notes: str = "",
        preset_id: str | None = None,
    ) -> PronunciationPreset:
        return self.service.save_pronunciation_preset(
            name=name,
            rules=rules,
            project=project,
            tags=tags,
            notes=notes,
            preset_id=preset_id,
        )

    def delete_pronunciation_preset(self, preset_id: str) -> bool:
        return self.service.delete_pronunciation_preset(preset_id)

    def duplicate_pronunciation_preset(
        self, preset_id: str, name: str | None = None
    ) -> PronunciationPreset:
        return self.service.duplicate_pronunciation_preset(preset_id, name)

    def import_pronunciation_preset(self, path: Path) -> PronunciationPreset:
        return self.service.import_pronunciation_preset(path)

    def export_pronunciation_preset(self, preset_id: str, path: Path) -> Path:
        return self.service.export_pronunciation_preset(preset_id, path)

    def preview_pronunciation(
        self,
        text: str,
        selection: PronunciationSelection | None = None,
    ) -> PronunciationAnalysis:
        return self.service.preview_pronunciation(text, selection)

    def play_audio_file(self, path: Path | str | None) -> Path:
        """Open any audio file in the OS player — used for not-yet-saved samples."""
        return self.media_player.play_first_available(
            [path],
            missing_message="Không tìm thấy file audio này trên đĩa.",
            empty_message="Chưa chọn file audio để nghe.",
        )

    def play_fixed_voice_sample(self, model_id: str, voice_id: str) -> Path:
        from omni_tts_core.fixed_voices import preview_path

        path = preview_path(self.service.registry.get(model_id), voice_id)
        return self.media_player.play_first_available([path])

    def play_voice_profile_sample(
        self, profile_id: str, sample_id: str | None = None
    ) -> Path:
        """Open a profile's reference audio in the OS player (no TTS run)."""
        return self.media_player.play_profile(
            self.service.get_voice_profile(profile_id), sample_id
        )

    def save_voice_profile(
        self,
        name: str,
        audio_path: Path,
        transcript: str,
        language: str,
        project: str,
        notes: str,
        profile_id: str | None = None,
        tags: list[str] | None = None,
    ) -> tuple[VoiceProfile, list[ProfileSaveWarning]]:
        return self.service.save_voice_profile(
            name=name,
            audio_path=audio_path,
            transcript=transcript,
            language=language,
            project=project,
            notes=notes,
            profile_id=profile_id,
            tags=tags,
        )

    def delete_voice_profile(self, profile_id: str) -> str:
        self.service.delete_voice_profile(profile_id)
        return "Đã xóa profile giọng."

    # --- Designed voices + unified voice library ---------------------------

    def all_designed_voices(self):
        return self.service.list_designed_voices()

    def designed_voice(self, voice_id: str):
        return self.service.get_designed_voice(voice_id)

    def save_designed_voice(
        self,
        name: str,
        instruct: str,
        language: str = "vi",
        project: str = "",
        tags: list[str] | None = None,
        notes: str = "",
        voice_id: str | None = None,
    ):
        return self.service.save_designed_voice(
            name=name,
            instruct=instruct,
            language=language,
            project=project,
            tags=tags,
            notes=notes,
            voice_id=voice_id,
        )

    def delete_designed_voice(self, voice_id: str) -> str:
        self.service.delete_designed_voice(voice_id)
        return "Đã xóa giọng thiết kế."

    def voice_kinds_for_model(self, model_id: str) -> tuple[str, ...]:
        return self.service.voice_kinds_for_model(model_id)

    def selectable_voice_items(
        self,
        model_id: str,
        *,
        query: str = "",
        project: str | None = None,
        tag: str | None = None,
    ):
        return self.service.selectable_voice_items(
            model_id, query=query, project=project, tag=tag
        )

    def profile_quality_for_model(self, profile_id: str, model_id: str) -> ProfileCompatibility:
        return self.service.profile_quality_for_model(profile_id, model_id)

    def add_voice_profile_sample(
        self,
        profile_id: str,
        audio_path: Path,
        transcript: str = "",
        role: str = "neutral",
        sample_id: str | None = None,
    ) -> tuple:
        return self.service.add_voice_profile_sample(
            profile_id=profile_id,
            audio_path=audio_path,
            transcript=transcript,
            role=role,
            sample_id=sample_id,
        )

    def remove_voice_profile_sample(self, profile_id: str, sample_index: int):
        return self.service.remove_voice_profile_sample(profile_id, sample_index)

    def set_voice_profile_default_sample(self, profile_id: str, sample_id: str):
        return self.service.set_voice_profile_default_sample(profile_id, sample_id)

    # --- Setup / installation ----------------------------------------------

    def startup_notice(self) -> str:
        status = self.license_status()
        if not status.valid:
            return status.message
        missing = self.service.missing_required_models()
        if not missing:
            return "Sẵn sàng. Các model bắt buộc đã có trong dự án."
        names = ", ".join(item.display_name for item in missing)
        return f"Cần tải model bắt buộc còn thiếu: {names}."

    def download_model(self, model_id: str) -> str:
        status = self.service.download_model(model_id)
        return f"Đã tải xong: {status.display_name}"

    def import_local_model(self, model_id: str, source_root: str | Path) -> str:
        status = self.service.import_local_model(model_id, source_root)
        return f"Đã nhập package local: {status.display_name}"

    def download_required_models(self) -> str:
        downloaded = self.service.download_missing_required_models()
        if not downloaded:
            return "Các model bắt buộc đã có sẵn."
        names = ", ".join(item.display_name for item in downloaded)
        return f"Đã tải xong model bắt buộc: {names}."

    def model_removal_preview(self, model_id: str) -> str:
        return self.service.model_removal_preview(model_id)

    def remove_model(self, model_id: str) -> str:
        status = self.service.remove_model(model_id)
        return (
            f"Đã gỡ phần lưu trữ riêng của {status.display_name}. "
            "Worker dùng chung vẫn được giữ; model có thể tải lại khi cần."
        )

    def open_model_storage(self, model_id: str) -> None:
        spec = self.service.registry.get(model_id)
        status = self.service.storage.status_for(spec)
        path = status.storage_path or spec.local_path
        path.mkdir(parents=True, exist_ok=True)
        if os.name == "nt":
            os.startfile(str(path))  # type: ignore[attr-defined]
            return
        import subprocess

        subprocess.Popen(["xdg-open", str(path)])

    def play_result_audio(self, result: GenerateSpeechResult) -> Path:
        """Open direct-generation audio through the OS default player."""
        return self.media_player.play_result(result)

    def play_queue_audio(self, manifest: FileQueueOutputManifest) -> Path:
        """Open queue audio through the OS default player."""
        return self.media_player.play_manifest(manifest)

    def open_source_file(self, source_path: Path) -> Path:
        """Open a queued source with the operating system's default editor."""
        return self.desktop_paths.open_source_file(source_path)

    def open_source_folder(self, source_path: Path) -> Path:
        """Reveal a queued source in its containing folder."""
        return self.desktop_paths.open_source_folder(source_path)

    def open_result_folder(self, manifest: FileQueueOutputManifest) -> Path:
        """Reveal the preferred generated result instead of playing it."""
        return self.desktop_paths.open_result_folder(manifest)

    def punctuation_pause_presets(self) -> list[PunctuationPausePreset]:
        return self.pause_presets.list_presets()

    def save_punctuation_pause_preset(
        self, name: str, values: dict[str, object]
    ) -> PunctuationPausePreset:
        return self.pause_presets.save(name, values)

    def delete_punctuation_pause_preset(self, name: str) -> bool:
        return self.pause_presets.delete(name)

    def install_gpu_for_model(self, model_id: str) -> str:
        return self.service.install_gpu_acceleration(model_id)

    def install_base_for_model(self, model_id: str) -> str:
        return self.service.install_base_runtime_for_model(model_id)

    def open_model_catalog(self) -> None:
        self.service.open_model_catalog()

    # --- Generation ---------------------------------------------------------

    def generate_text(
        self,
        text: str,
        settings: GenerationSettings,
        progress_callback: ProgressCallback | None = None,
        cancel_event: Event | None = None,
    ) -> GenerateSpeechResult:
        if not text.strip():
            raise OmniTtsError("Bạn chưa nhập nội dung cần đọc.")
        self.validate_license_for_model(settings.model_id)
        from colin_colab_remote.client import should_manage, generate_text
        if should_manage(settings):
            return generate_text(text, settings, progress_callback, cancel_event)
        status_callback = _status_from(progress_callback)
        with self.generation_coordinator.acquire(
            settings, cancel_event, status_callback
        ):
            self._wait_for_gpu(settings, cancel_event, status_callback)
            return self.service.generate_audio(
                settings.to_request(text), progress_callback, cancel_event
            )

    def generate_files(
        self,
        tasks: list[tuple[str, Path] | FileGenerationTask],
        settings: GenerationSettings,
        progress_callback: ProgressCallback | None = None,
        file_event_callback: FileEventCallback | None = None,
        cancel_event: Event | None = None,
        managed_request_key: str | None = None,
    ) -> list[FileGenerationOutcome]:
        if not tasks:
            raise OmniTtsError("Bạn chưa chọn file nguồn.")
        self.validate_license_for_model(settings.model_id)
        from colin_colab_remote.client import should_manage, generate_files
        if should_manage(settings):
            options = {"request_key": managed_request_key} if managed_request_key else {}
            return generate_files(tasks, settings, progress_callback, file_event_callback, cancel_event, **options)
        outcomes: list[FileGenerationOutcome] = []
        normalized_tasks = [
            task
            if isinstance(task, FileGenerationTask)
            else FileGenerationTask(item_id=task[0], source_path=task[1])
            for task in tasks
        ]
        base_template = settings.to_request("Nội dung sẽ được đọc từ file nguồn.")
        # Freeze every distinct selection before the first file starts. Editing
        # a preset while the queue is active must not change later files.
        freeze_pronunciation = getattr(self.service, "freeze_pronunciation", None)
        frozen_templates: dict[
            tuple[bool, tuple[str, ...]], GenerateSpeechRequest
        ] = {}
        prepared_tasks: list[tuple[FileGenerationTask, GenerateSpeechRequest]] = []
        for task in normalized_tasks:
            selection = task.pronunciation or base_template.pronunciation
            key = (selection.enabled, tuple(selection.preset_ids))
            template = frozen_templates.get(key)
            if template is None:
                template = base_template.model_copy(
                    update={
                        "pronunciation": selection,
                        "pronunciation_snapshot": None,
                    }
                )
                if callable(freeze_pronunciation):
                    template = freeze_pronunciation(template)
                frozen_templates[key] = template
            prepared_tasks.append((task, template))
        total_files = len(prepared_tasks)
        status_callback = _status_from(progress_callback)
        for file_index, (task, template) in enumerate(prepared_tasks, start=1):
            item_id, source_path = task.item_id, task.source_path
            check_cancel(cancel_event)
            _emit_file_event(
                file_event_callback,
                FileGenerationEvent(
                    item_id=item_id,
                    source_path=source_path,
                    status=FileQueueStatus.RUNNING,
                    message="Đang khởi tạo...",
                ),
            )
            try:
                with self.generation_coordinator.acquire(
                    settings,
                    cancel_event,
                    status_callback,
                    source_path=source_path,
                ):
                    self._wait_for_gpu(settings, cancel_event, status_callback)
                    result = self.service.generate_from_source_file(
                        source_path=source_path,
                        request_template=template,
                        output_dir=settings.output_dir,
                        progress_callback=_file_progress(
                            progress_callback,
                            file_event_callback,
                            item_id,
                            source_path,
                            file_index,
                            total_files,
                            source_path.name,
                        ),
                        cancel_event=cancel_event,
                    )
            except GenerationCancelled:
                _emit_file_event(
                    file_event_callback,
                    FileGenerationEvent(
                        item_id=item_id,
                        source_path=source_path,
                        status=FileQueueStatus.CANCELLED,
                        message="Đã hủy khi đang xử lý",
                    ),
                )
                raise
            except GpuSafetyError as exc:
                error = str(exc)
                outcomes.append(
                    FileGenerationOutcome(
                        item_id=item_id,
                        source_path=source_path,
                        status=FileQueueStatus.FAILED,
                        error=error,
                    )
                )
                _emit_file_event(
                    file_event_callback,
                    FileGenerationEvent(
                        item_id=item_id,
                        source_path=source_path,
                        status=FileQueueStatus.FAILED,
                        message=error,
                        error=error,
                    ),
                )
                if progress_callback is not None:
                    progress_callback(
                        ProgressEvent(
                            message=(
                                f"File {file_index}/{total_files} ({source_path.name}): "
                                "Đã dừng toàn bộ hàng đợi để bảo vệ GPU"
                            ),
                            current=file_index,
                            total=total_files,
                        )
                    )
                break
            except Exception as exc:  # continue remaining files after one failure
                error = str(exc)
                outcomes.append(
                    FileGenerationOutcome(
                        item_id=item_id,
                        source_path=source_path,
                        status=FileQueueStatus.FAILED,
                        error=error,
                    )
                )
                _emit_file_event(
                    file_event_callback,
                    FileGenerationEvent(
                        item_id=item_id,
                        source_path=source_path,
                        status=FileQueueStatus.FAILED,
                        message=error,
                        error=error,
                    ),
                )
                if progress_callback is not None:
                    progress_callback(
                        ProgressEvent(
                            message=f"File {file_index}/{total_files} ({source_path.name}): Lỗi, chuyển file tiếp theo",
                            current=file_index,
                            total=total_files,
                        )
                    )
                continue

            try:
                self.service.job_store.save_json(result.job_dir / "result.json", result)
            except OSError:
                pass
            outcomes.append(
                FileGenerationOutcome(
                    item_id=item_id,
                    source_path=source_path,
                    status=FileQueueStatus.DONE,
                    result=result,
                )
            )
            _emit_file_event(
                file_event_callback,
                FileGenerationEvent(
                    item_id=item_id,
                    source_path=source_path,
                    status=FileQueueStatus.DONE,
                    progress_percent=100.0,
                    message=result.message,
                    result=result,
                ),
            )
        return outcomes

    def _wait_for_gpu(
        self,
        settings: GenerationSettings,
        cancel_event: Event | None,
        status_callback: StatusCallback | None,
    ) -> None:
        if self.safety_gate is not None:
            self.safety_gate.wait_before_generation(settings, cancel_event, status_callback)

    # --- License ------------------------------------------------------------

    def license_status(self):
        return self.license_provider.get_status()

    def current_device_id(self) -> str:
        return self.license_provider.current_device_id()

    def install_license(self, source_path: Path):
        return self.license_provider.install_license(source_path)

    def validate_license_for_model(self, model_id: str) -> None:
        status = self.license_status()
        if not status.valid:
            raise OmniTtsError(status.message)
        for feature in required_features_for_model(model_id):
            if not status.feature_enabled(feature):
                raise OmniTtsError(f"License hiện tại chưa bật tính năng: {feature}.")


def _default_license_provider() -> LicenseProviderProtocol:
    from omni_tts_license.local_signed import LocalSignedLicenseProvider

    return LocalSignedLicenseProvider()


def _status_from(progress_callback: ProgressCallback | None) -> StatusCallback | None:
    if progress_callback is None:
        return None

    def emit(message: str) -> None:
        progress_callback(ProgressEvent(message=message, current=0, total=1))

    return emit


def _file_progress(
    callback: ProgressCallback | None,
    file_event_callback: FileEventCallback | None,
    item_id: str,
    source_path: Path,
    file_index: int,
    total_files: int,
    file_name: str,
) -> ProgressCallback | None:
    if callback is None and file_event_callback is None:
        return None

    last_file_progress = 0.0
    progress_lock = Lock()

    def scaled(event: ProgressEvent) -> None:
        nonlocal last_file_progress
        candidate = event.current / event.total if event.total > 0 else 0.0
        candidate = max(0.0, min(1.0, candidate))
        # Provider status messages may carry 0/current while a request starts.
        # Multiple remote requests can emit those messages concurrently and out
        # of order, so progress for one file must never move backwards.
        with progress_lock:
            file_progress = max(last_file_progress, candidate)
            last_file_progress = file_progress
            # Keep calculation and emission under the same lock. Otherwise a
            # thread holding an older value could emit after a newer thread.
            if callback is not None:
                callback(
                    ProgressEvent(
                        message=f"File {file_index}/{total_files} ({file_name}): {event.message}",
                        current=(file_index - 1) + file_progress,
                        total=total_files,
                    )
                )
            _emit_file_event(
                file_event_callback,
                FileGenerationEvent(
                    item_id=item_id,
                    source_path=source_path,
                    status=FileQueueStatus.RUNNING,
                    progress_percent=max(0.0, min(100.0, file_progress * 100.0)),
                    message=event.message,
                ),
            )

    return scaled


def _emit_file_event(callback: FileEventCallback | None, event: FileGenerationEvent) -> None:
    if callback is not None:
        callback(event)

"""Version-aware access to the optional local samples shipped with a model."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import soundfile as sf

from omni_tts_core.model_registry import ModelSpec
from omni_tts_core.ui_presenters.search import normalize_search
from omni_tts_shared.errors import OmniTtsError


@dataclass(frozen=True)
class FixedVoiceInfo:
    gender: str = ""
    tags: tuple[str, ...] = ()
    preview: Path | None = None

    def metadata(self) -> dict:
        return {
            "gender": self.gender,
            "tags": list(self.tags),
            "preview_available": self.preview is not None,
            "preview_path": str(self.preview) if self.preview else None,
        }


def matches_voice(label: str, query: str, info: FixedVoiceInfo | None = None) -> bool:
    fields = [label]
    if info:
        fields.extend((info.gender, *info.tags))
    haystack = normalize_search(" ".join(fields))
    return all(word in haystack for word in normalize_search(query).split())


def _sample(root: Path, voice_id: str) -> Path | None:
    try:
        path = (root / "voices" / voice_id / "preview.wav").resolve()
        if not path.is_relative_to(root.resolve()) or not path.is_file():
            return None
        info = sf.info(path)
        if (
            info.format == "WAV"
            and info.frames > 0
            and info.channels == 1
            and info.samplerate == 48000
        ):
            return path
    except (OSError, RuntimeError, ValueError):
        pass
    return None


def fixed_voice_info(spec: ModelSpec) -> dict[str, FixedVoiceInfo]:
    if spec.provider != "zerotts":
        return {}
    try:
        raw = json.loads(
            (spec.local_path / "voices/index.json").read_text(encoding="utf-8")
        )
    except (OSError, ValueError):
        raw = {}
    entries = raw.get("voices") if isinstance(raw, dict) else None
    by_id = (
        {
            v["name"]: v
            for v in entries or []
            if isinstance(v, dict) and isinstance(v.get("name"), str)
        }
        if isinstance(entries, list)
        else {}
    )
    result = {}
    # Never accept a directory name from downloaded metadata or a client.
    for voice_id in spec.voice_presets:
        if voice_id == "__unconditioned__":
            continue
        item = by_id.get(voice_id, {})
        tags = item.get("tags")
        result[voice_id] = FixedVoiceInfo(
            gender=str(item.get("gender") or ""),
            tags=tuple(str(t) for t in tags) if isinstance(tags, list) else (),
            preview=_sample(spec.local_path, voice_id),
        )
    return result


def preview_path(spec: ModelSpec, voice_id: str) -> Path:
    if (
        spec.provider == "zerotts"
        and voice_id in spec.voice_presets
        and voice_id != "__unconditioned__"
    ):
        path = _sample(spec.local_path, voice_id)
        if path:
            return path
    raise OmniTtsError("Giọng này chưa có tệp nghe mẫu hợp lệ trên máy.")

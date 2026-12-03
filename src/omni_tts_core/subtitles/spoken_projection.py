"""Project provider input to orthographic speech without a second generic clean.

Only ZeroTTS bypasses core lexical preprocessing. Reuse its installed, pure
stdlib number normalizer (and its abbreviation data), never a similar rule set.
"""
from __future__ import annotations

import importlib.util
from functools import lru_cache
from pathlib import Path

from omni_tts_core.subtitles.ctc_alignment import prepare_alignment_text
from omni_tts_shared.errors import ConfigError


@lru_cache(maxsize=4)
def _zero_normalizer(path: str, modified_ns: int):
    spec = importlib.util.spec_from_file_location('_colin_zero_speech_projection', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.normalize_vi_text


def project_engine_text(text: str, language: str, model_spec, options: dict | None = None) -> str:
    if model_spec.provider != 'zerotts' or language != 'vi' or not (options or {}).get('normalize_vi_text', True):
        return prepare_alignment_text(text, language)
    from omni_tts_core.worker_installation import worker_for_spec, worker_site_packages, worker_venv_path, worker_venv_python
    worker = worker_for_spec(model_spec) or 'zerotts_worker'
    venv = worker_venv_path(worker)
    if worker_venv_python(worker).exists():
        sites = [venv / 'Lib' / 'site-packages']
        sites.extend((venv / 'lib').glob('python*/site-packages'))
    else:
        sites = [worker_site_packages(worker)]
    for site in sites:
        path = site / 'zerotts' / 'text_norm' / 'vi_normalizer.py'
        if path.is_file():
            try:
                normalizer = _zero_normalizer(str(path), path.stat().st_mtime_ns)
                return prepare_alignment_text(normalizer(text), language)
            except Exception as exc:
                raise ConfigError(f'Không dùng được bộ chuẩn hóa lời đọc của worker {worker}: {exc}') from exc
    raise ConfigError(f'Căn mốc ZeroTTS cần bộ chuẩn hóa của worker {worker} trên máy xuất kết quả. '
                      'Cài worker ZeroTTS trong Quản lý model; không dùng bộ chuẩn hóa chung vì có thể đọc số khác.')

"""Fine subtitle artifacts share the completed PCM timeline, never a text ratio."""
from __future__ import annotations

import hashlib
import json
import math
import os
import tempfile
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from omni_tts_core.progress import check_cancel
from omni_tts_core.subtitles.ctc_alignment import CtcAligner, prepare_alignment_text
from omni_tts_core.subtitles.srt_builder import build_srt
from omni_tts_shared.errors import ConfigError
from omni_tts_shared.schemas import SegmentTiming


@dataclass(frozen=True)
class AlignmentWindow:
    start_seconds: float
    end_seconds: float
    source_text: str
    spoken_text: str
    parent_index: int = 1
    source_unit_index: int | None = None


def fine_paths(srt_path: Path) -> tuple[Path, Path]:
    return srt_path.with_suffix('.syllables.srt'), srt_path.with_suffix('.timing.json')


def invalidate_fine_artifacts(owner_path: Path) -> None:
    """Call only after replacing the owning audio; old timings no longer apply."""
    for path in fine_paths(owner_path):
        path.unlink(missing_ok=True)


def _atomic_text(path: Path, value: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix='.' + path.name, suffix='.tmp', dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            stream.write(value)
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def write_timing_artifacts(srt_path: Path, document: dict) -> tuple[Path, Path]:
    fine, detail = fine_paths(srt_path)
    _summarize_document(document)
    published = [t for t in document['tokens'] if t.get('status', 'aligned') == 'aligned']
    timings = [SegmentTiming(index=i + 1, text=t['text'], start_seconds=t['start_seconds'],
                             end_seconds=t['end_seconds']) for i, t in enumerate(published)]
    _atomic_text(fine, build_srt(timings))
    _atomic_text(detail, json.dumps(document, ensure_ascii=False, indent=2))
    return fine, detail


def _summarize_document(document: dict) -> None:
    missing = [t for t in document['tokens'] if t.get('status') == 'unaligned']
    document.update(version=2, alignment_status='partial' if missing else 'complete',
                    aligned_token_count=len(document['tokens']) - len(missing),
                    unaligned_token_count=len(missing))
    by_parent = {}
    for token in missing:
        parent = token.get('parent_index', 1)
        by_parent[parent] = by_parent.get(parent, 0) + 1
    document['warnings'] = [f'Đoạn {parent}: {count} tiếng/từ chưa có mốc chắc chắn; '
                            'giữ văn bản trong JSON và bỏ qua trong SRT chi tiết.'
                            for parent, count in by_parent.items()]


def timing_result_summary(paths: Path | list[Path] | None) -> dict:
    if not paths:
        return {'subtitle_alignment_status': 'not_requested', 'subtitle_unaligned_token_count': 0,
                'subtitle_alignment_warnings': []}
    paths = [paths] if isinstance(paths, Path) else list(dict.fromkeys(paths))
    count, warnings = 0, []
    for path in paths:
        data = json.loads(path.read_text(encoding='utf-8'))
        count += int(data.get('unaligned_token_count', 0))
        warnings.extend(data.get('warnings', []))
    return {'subtitle_alignment_status': 'partial' if count else 'complete',
            'subtitle_unaligned_token_count': count, 'subtitle_alignment_warnings': warnings}


def alignment_notice(summary: dict) -> str:
    count = summary['subtitle_unaligned_token_count']
    return (f'Cần rà soát {count} tiếng/từ chưa có mốc chắc chắn. Văn bản được giữ trong JSON; '
            'SRT chi tiết chỉ chứa các mốc đã căn được.') if count else ''


def _validate_relative_tokens(tokens, duration: float, sample_rate: int) -> None:
    if not isinstance(tokens, list) or not tokens:
        raise ConfigError('Model không trả về tiếng nào để căn mốc.')
    previous = 0.0
    for token in tokens:
        if not isinstance(token, dict) or not isinstance(token.get('text'), str) or not token['text']:
            raise ConfigError('Model trả về tiếng/từ không hợp lệ.')
        if 'start_seconds' not in token or 'end_seconds' not in token:
            raise ConfigError('Model trả về thiếu trường thời gian.')
        a, b = token['start_seconds'], token['end_seconds']
        status = token.get('status', 'aligned')
        if status == 'unaligned':
            if a is not None or b is not None:
                raise ConfigError('Tiếng chưa căn được không được mang mốc chắc chắn.')
            continue
        if status != 'aligned' or not isinstance(a, (int, float)) or not isinstance(b, (int, float)):
            raise ConfigError('Model trả về mốc tiếng không hợp lệ; không xuất mốc giả.')
        if not (math.isfinite(a) and math.isfinite(b) and previous <= a < b <= duration + 1 / sample_rate):
            raise ConfigError('Model trả về mốc tiếng không hợp lệ; không xuất mốc giả.')
        previous = b


def _window_cache_key(audio, sample_rate: int, spoken: str, language: str, model_id: str) -> str:
    digest = hashlib.sha256(f'ctc-word-quality-v2:{sample_rate}:{language}:{model_id}:{spoken}'.encode('utf-8'))
    digest.update(np.ascontiguousarray(audio, dtype=np.float32).view(np.uint8))
    return digest.hexdigest()


def export_syllable_subtitles(audio, sample_rate: int, windows: list[AlignmentWindow],
                              language: str, srt_path: Path, cancel_event=None, *,
                              aligner=None, progress_callback=None) -> tuple[Path, Path]:
    check_cancel(cancel_event)
    wave = np.asarray(audio)
    if sample_rate <= 0 or wave.ndim != 1 or not windows:
        raise ConfigError('Audio/cửa sổ lời đọc không hợp lệ để xuất mốc từng tiếng.')
    duration = len(wave) / sample_rate
    for w in windows:
        if not (0 <= w.start_seconds < w.end_seconds <= duration + 1 / sample_rate):
            raise ConfigError('Cửa sổ căn mốc nằm ngoài thời lượng audio hoàn tất.')
    aligner = aligner or CtcAligner(language)
    document = {'version': 2, 'unit': 'syllable' if language == 'vi' else 'word',
                'language': language, 'method': 'ctc_forced_alignment', 'model_id': aligner.model_id,
                'frame_resolution_seconds': aligner.frame_seconds,
                'accuracy_note': 'Mốc do model ước lượng trên audio; độ phân giải không phải sai số bảo đảm.',
                'score_kind': 'mean_ctc_posterior', 'duration_seconds': duration,
                'timeline': 'audio', 'segments': [], 'tokens': [], 'cache_hits': 0}
    for i, w in enumerate(windows, 1):
        check_cancel(cancel_event)
        begin = round(w.start_seconds * sample_rate)
        end = min(len(wave), round(w.end_seconds * sample_rate))
        # Using the actual sample boundary also handles non-integral ms pauses.
        offset = begin / sample_rate
        spoken = prepare_alignment_text(w.spoken_text, language)
        piece = wave[begin:end]
        key = _window_cache_key(piece, sample_rate, spoken, language, aligner.model_id)
        cache = srt_path.parent / '.colin-subtitle-cache' / f'{key}.json'
        aligned = None
        try:
            saved = json.loads(cache.read_text(encoding='utf-8'))
            if saved.get('key') == key:
                _validate_relative_tokens(saved.get('tokens'), len(piece) / sample_rate, sample_rate)
                aligned = saved['tokens']
                document['cache_hits'] += 1
        except (OSError, ValueError, ConfigError, AttributeError, TypeError):
            pass
        if aligned is None:
            aligned = aligner.align(piece, sample_rate, spoken, cancel_event=cancel_event)
            _validate_relative_tokens(aligned, len(piece) / sample_rate, sample_rate)
            check_cancel(cancel_event)
            # A cache directory may be read-only even when the destination is writable.
            with suppress(OSError):
                _atomic_text(cache, json.dumps({'key': key, 'tokens': aligned}, ensure_ascii=False))
        document['segments'].append({'index': i, 'parent_index': w.parent_index,
            'source_unit_index': w.source_unit_index if w.source_unit_index is not None else w.parent_index,
            'source_text': w.source_text, 'spoken_text': spoken,
            'start_seconds': offset, 'end_seconds': end / sample_rate})
        for token in aligned:
            a, b = token['start_seconds'], token['end_seconds']
            document['tokens'].append({**token, 'index': len(document['tokens']) + 1,
                'parent_index': w.parent_index, 'segment_index': i, 'status': token.get('status', 'aligned'),
                'source_unit_index': w.source_unit_index if w.source_unit_index is not None else w.parent_index,
                'start_seconds': offset + a if a is not None else None,
                'end_seconds': offset + b if b is not None else None})
        if progress_callback:
            progress_callback(i, len(windows))
    check_cancel(cancel_event)
    return write_timing_artifacts(srt_path, document)


def combine_timing_documents(parts: list[tuple[dict, float]], srt_path: Path,
                             duration: float, *, timeline='audio') -> tuple[Path, Path]:
    if not parts:
        raise ConfigError('Không có dữ liệu mốc tiếng để ghép.')
    merged = {**parts[0][0], 'duration_seconds': duration, 'timeline': timeline, 'tokens': [], 'segments': []}
    parent_offset = 0
    for part_index, (document, offset) in enumerate(parts, 1):
        segment_offset = len(merged['segments'])
        for key in ('segments', 'tokens'):
            for item in document[key]:
                copy = {**item, 'index': len(merged[key]) + 1, 'part_index': part_index,
                        'parent_index': item['parent_index'] + parent_offset,
                        'start_seconds': item['start_seconds'] + offset if item['start_seconds'] is not None else None,
                        'end_seconds': item['end_seconds'] + offset if item['end_seconds'] is not None else None}
                if key == 'tokens':
                    copy['segment_index'] += segment_offset
                merged[key].append(copy)
        parent_offset += max((s['parent_index'] for s in document['segments']), default=0)
    return write_timing_artifacts(srt_path, merged)

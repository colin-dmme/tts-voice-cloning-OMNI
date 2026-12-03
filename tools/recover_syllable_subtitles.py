"""Recover fine subtitles from a completed audio/coarse-SRT pair, without TTS.

Run with the app Python: tools/recover_syllable_subtitles.py --core-job PATH --audio PATH
The core request/chunk snapshot supplies the original and actually submitted text.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import soundfile as sf

from omni_tts_core.epub_generation import _read_timings
from omni_tts_core.model_registry import ModelRegistry
from omni_tts_core.subtitles.spoken_projection import project_engine_text
from omni_tts_core.subtitles.syllable_export import (
    AlignmentWindow, alignment_notice, export_syllable_subtitles, timing_result_summary,
)
from omni_tts_shared.schemas import GenerateSpeechResult


def recover(core_job: Path, audio_path: Path) -> GenerateSpeechResult:
    core_job, audio_path = core_job.resolve(), audio_path.resolve()
    request = json.loads((core_job / 'request.json').read_text(encoding='utf-8-sig'))
    chunks = json.loads((core_job / 'chunks.json').read_text(encoding='utf-8-sig'))
    srt = audio_path.with_suffix('.srt')
    coarse = _read_timings(srt, 0)
    segments = [(unit, seg) for unit in chunks['units'] for seg in unit['segments']]
    if len(coarse) != len(segments) or any(
        timing.text != segment['display_text'] for timing, (_, segment) in zip(coarse, segments)
    ):
        raise ValueError('Văn bản SRT đoạn phải khớp snapshot của lượt tạo giọng để phục hồi.')
    digest = hashlib.sha256(audio_path.read_bytes()).hexdigest()
    audio, rate = sf.read(audio_path, dtype='float32')
    if audio.ndim > 1:
        audio = audio.mean(axis=1)
    duration = len(audio) / rate
    spec = ModelRegistry().get(request['model_id'])
    windows = []
    for index, (timing, (unit, segment)) in enumerate(zip(coarse, segments), 1):
        if timing.end_seconds > duration + .0005 + 1 / rate:
            raise ValueError('SRT vượt thời lượng audio quá sai số làm tròn mili giây.')
        spoken = ' '.join(project_engine_text(piece, request['language'], spec,
                         request.get('provider_options', {})) for piece in segment['chunks'])
        windows.append(AlignmentWindow(timing.start_seconds, min(duration, timing.end_seconds),
                                      unit['text'], spoken, index, unit['index']))
    print('Recovering subtitles from saved audio; no TTS or audio rewriting.', flush=True)

    def progress(done, total):
        if done == 1 or done % 10 == 0 or done == total:
            print(f'Aligned {done}/{total}', flush=True)

    fine, detail = export_syllable_subtitles(audio, rate, windows, request['language'], srt,
                                            progress_callback=progress)
    if hashlib.sha256(audio_path.read_bytes()).hexdigest() != digest:
        raise RuntimeError('Audio đã đổi trong khi phục hồi; cần kiểm tra lại các mốc.')
    summary = timing_result_summary(detail)
    result = GenerateSpeechResult(job_id=core_job.name, job_dir=core_job, audio_path=audio_path,
        srt_path=srt, syllable_srt_path=fine, timing_json_path=detail, segment_count=len(coarse),
        duration_seconds=duration, message='Đã phục hồi phụ đề trên audio đã lưu. ' + alignment_notice(summary),
        **summary)
    (core_job / 'recovered-subtitles-result.json').write_text(result.model_dump_json(indent=2), encoding='utf-8')
    print(json.dumps({'fine_srt':str(fine), 'timing_json':str(detail),
                      'status':summary['subtitle_alignment_status'],
                      'unaligned':summary['subtitle_unaligned_token_count'],
                      'audio_unchanged_sha256':digest}, ensure_ascii=False), flush=True)
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--core-job', type=Path, required=True)
    parser.add_argument('--audio', type=Path, required=True)
    args = parser.parse_args()
    recover(args.core_job, args.audio)

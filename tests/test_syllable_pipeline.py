import json
from pathlib import Path
from unittest.mock import patch

import pytest
import numpy as np
import soundfile as sf

from omni_tts_shared.schemas import GenerateSpeechRequest
from omni_tts_shared.pronunciation import PronunciationRule, PronunciationSelection
from omni_tts_shared.epub import EpubOptions
from omni_tts_shared.errors import ConfigError, GenerationError
from omni_tts_shared.narrative_pacing import NarrativePacingOptions
from tests.test_epub import fake_service, make_epub


class AudioProbeAligner:
    """Only model inference is replaced; real synthesis assembly/export run."""
    model_id = 'controlled-emissions'
    frame_seconds = .02

    def __init__(self, language):
        assert language == 'vi'

    def align(self, audio, sample_rate, text, cancel_event=None):
        duration = len(audio) / sample_rate
        words = text.split()
        step = min(.1, (duration - .2) / len(words))
        # This double's times are independently asserted below, not production's logic.
        return [{'text': word, 'start_seconds': .1 + step*i, 'end_seconds': .1 + step*i + step/2, 'score':.9}
                for i, word in enumerate(words)]


@pytest.fixture(autouse=True)
def neural_model():
    with patch('omni_tts_core.subtitles.syllable_export.CtcAligner', AudioProbeAligner), patch('omni_tts_core.subtitles.ctc_alignment.CtcAligner', AudioProbeAligner):
        yield


def request(root, **updates):
    args = dict(text='Xin chào.\n\nTạm biệt.', model_id='fake', language='vi', output_mode='merged',
        output_dir=root, output_stem='demo', output_srt=True, srt_granularity='syllable',
        paragraph_pause_ms=500)
    return GenerateSpeechRequest(**(args | updates))


def test_merged_timestamps_follow_real_paragraph_pause(tmp_path):
    service, _ = fake_service(tmp_path)
    result = service.generate_audio(request(tmp_path))
    assert result.syllable_srt_path.is_file()
    doc = json.loads(result.timing_json_path.read_text(encoding='utf-8'))
    assert [t['start_seconds'] for t in doc['tokens']] == [.1, .2, 1.6, 1.7]
    assert result.srt_path.read_text(encoding='utf-8').count(' --> ') == 2
    assert result.syllable_srt_path.read_text(encoding='utf-8').count(' --> ') == 4


def test_split_exports_local_zero_and_global_timeline(tmp_path):
    service, _ = fake_service(tmp_path)
    result = service.generate_audio(request(tmp_path, output_mode='split', join_split_output_audio=True))
    assert len(result.item_syllable_srt_paths) == 2
    local = json.loads(result.item_timing_json_paths[1].read_text(encoding='utf-8'))
    full = json.loads(result.timing_json_path.read_text(encoding='utf-8'))
    assert local['tokens'][0]['start_seconds'] == .1
    assert full['tokens'][2]['start_seconds'] == 1.6
    assert full['tokens'][2]['parent_index'] == 2


def test_alignment_uses_spoken_pronunciation_but_preserves_source_parent(tmp_path):
    service, engine = fake_service(tmp_path)
    preset = service.pronunciation_presets.save(name='test', rules=[PronunciationRule(written='IIKO',spoken='Y Cô')])
    r = request(tmp_path).model_copy(update={'text':'IIKO', 'pronunciation':PronunciationSelection(enabled=True,preset_ids=[preset.preset_id])})
    result = service.generate_audio(r)
    doc = json.loads(result.timing_json_path.read_text(encoding='utf-8'))
    assert doc['segments'][0]['source_text'] == 'IIKO'
    assert doc['segments'][0]['spoken_text'].casefold() == 'y cô'
    assert [t['text'].casefold() for t in doc['tokens']] == ['y','cô']


@pytest.mark.parametrize('output_mode', ['chapters','merged'])
def test_epub_publishes_sidecars_and_preserves_chapter_clock(tmp_path, output_mode):
    service, _ = fake_service(tmp_path)
    source = make_epub(tmp_path/'book.epub')
    r = request(tmp_path).model_copy(update={'epub_options':EpubOptions(output_mode=output_mode)})
    result = service.generate_from_source_file(source, r)
    assert result.syllable_srt_path.is_file()
    assert result.timing_json_path.is_file()
    assert all(p.is_file() for p in result.item_timing_json_paths)
    assert '.colin-epub' not in str(result.timing_json_path)
    doc = json.loads(result.timing_json_path.read_text(encoding='utf-8'))
    assert doc['tokens']
    assert all(0 <= t['start_seconds'] < t['end_seconds'] <= result.duration_seconds for t in doc['tokens'])


def test_segment_mode_does_not_load_alignment_model(tmp_path):
    service, _ = fake_service(tmp_path)
    with patch('omni_tts_core.subtitles.syllable_export.CtcAligner', side_effect=AssertionError('must stay optional')):
        result = service.generate_audio(request(tmp_path).model_copy(update={'srt_granularity':'segment'}))
    assert result.syllable_srt_path is None
    assert result.timing_json_path is None


def test_alignment_failure_keeps_completed_audio_and_coarse_srt(tmp_path):
    service, _ = fake_service(tmp_path)
    with patch.object(AudioProbeAligner, 'align', side_effect=ConfigError('không khớp')):
        with pytest.raises(ConfigError, match='Đã lưu audio'):
            service.generate_audio(request(tmp_path))
    assert (tmp_path/'demo.wav').is_file()
    assert (tmp_path/'demo.srt').is_file()
    assert not (tmp_path/'demo.timing.json').exists()


def test_crossfade_offsets_are_applied_to_fine_cues(tmp_path):
    service, _ = fake_service(tmp_path)
    r = request(tmp_path, chunk_join_mode='crossfade', chunk_crossfade_ms=80, max_chunk_chars=60)
    r.text = 'Một câu có đủ nhiều ký tự để thành một khối đọc riêng. Một câu khác ở đây.'
    result = service.generate_audio(r)
    doc = json.loads(result.timing_json_path.read_text(encoding='utf-8'))
    assert len(doc['segments']) == 2
    assert doc['segments'][1]['start_seconds'] == .92
    assert next(t for t in doc['tokens'] if t['segment_index'] == 2)['start_seconds'] == 1.02


def test_pacing_is_finished_before_alignment_windows_are_taken(tmp_path):
    service, _ = fake_service(tmp_path)
    # Short phrases exercise the real emphasis pause tier; avoid neural inference.
    plain = service.generate_audio(request(tmp_path))
    paced = service.generate_audio(request(tmp_path, output_stem='paced',
        narrative_pacing=NarrativePacingOptions(enabled=True)))
    plain_doc = json.loads(plain.timing_json_path.read_text(encoding='utf-8'))
    paced_doc = json.loads(paced.timing_json_path.read_text(encoding='utf-8'))
    assert paced.duration_seconds > plain.duration_seconds
    assert paced_doc['tokens'][2]['start_seconds'] > plain_doc['tokens'][2]['start_seconds']
    assert paced_doc['tokens'][2]['start_seconds'] == pytest.approx(paced_doc['segments'][1]['start_seconds'] + .1)


def test_supervisor_proof_requires_and_hashes_fine_sidecars(tmp_path):
    from colin_remote_compute.daemon import output_proof, proof_valid
    audio, coarse, fine, detail = [tmp_path/name for name in ('a.wav','a.srt','a.syllables.srt','a.timing.json')]
    for p in (audio, coarse, fine, detail):
        p.write_bytes(b'completed')
    result = {'audio_path':str(audio),'srt_path':str(coarse), 'syllable_srt_path':str(fine),'timing_json_path':str(detail)}
    proof = output_proof({'result':result})
    assert str(detail) in proof['hashes']
    assert proof_valid(proof)
    detail.unlink()
    assert not proof_valid(proof)
    with pytest.raises(GenerationError):
        output_proof({'result':result})


def test_random_chunk_pauses_are_frozen_for_saved_joined_and_aligned_audio(tmp_path):
    service, _ = fake_service(tmp_path, provider='piper')
    lengths = []
    def inspect_audio(self, audio, sample_rate, text, cancel_event=None):
        lengths.append(len(audio) / sample_rate)
        return [{'text':'Một', 'start_seconds':.1, 'end_seconds':.2, 'score':.9}]
    r = request(tmp_path, output_mode='split', join_split_output_audio=True, max_chunk_chars=60,
        punctuation_pause_enabled=True, sentence_pause_random_enabled=True,
        sentence_pause_min_ms=100, sentence_pause_max_ms=1000)
    r.text = 'Một câu đầu tiên có đủ dài để đứng thành khối đọc riêng. Câu thứ hai có đủ dài để đứng thành một khối nữa. Câu thứ ba cũng đủ dài để được tách riêng một khối.'
    with patch('omni_tts_core.service._chunk_pause_values', side_effect=[[100,100],[1000,1000],[900,900]]), patch.object(AudioProbeAligner,'align',inspect_audio):
        result = service.generate_audio(r)
    saved = sf.info(result.item_audio_paths[0])
    joined = sf.info(result.audio_path)
    assert saved.duration == pytest.approx(3.2)
    assert joined.duration == pytest.approx(saved.duration)
    assert lengths == [saved.duration]
    assert json.loads(result.timing_json_path.read_text(encoding='utf-8'))['duration_seconds'] == pytest.approx(saved.duration)


def test_merged_json_preserves_original_numbered_source(tmp_path):
    service, _ = fake_service(tmp_path)
    r = request(tmp_path)
    r.text = 'Tôi có 12 con cá.'
    result = service.generate_audio(r)
    doc = json.loads(result.timing_json_path.read_text(encoding='utf-8'))
    assert doc['segments'][0]['source_text'] == 'Tôi có 12 con cá.'
    assert 'mười hai' in doc['segments'][0]['spoken_text']


@pytest.mark.parametrize('next_mode', ['segment', 'off', 'failed'])
def test_replacing_audio_invalidates_old_fine_artifacts(tmp_path, next_mode):
    service, _ = fake_service(tmp_path)
    first = service.generate_audio(request(tmp_path, overwrite=True))
    r = request(tmp_path, overwrite=True, output_srt=next_mode != 'off',
                srt_granularity='syllable' if next_mode == 'failed' else 'segment')
    r.text = 'Nội dung hoàn toàn mới.'
    if next_mode == 'failed':
        with patch.object(AudioProbeAligner, 'align', side_effect=ConfigError('không khớp')):
            with pytest.raises(ConfigError):
                service.generate_audio(r)
    else:
        service.generate_audio(r)
    assert not first.syllable_srt_path.exists()
    assert not first.timing_json_path.exists()


def test_no_overwrite_reserves_existing_fine_sidecar_names(tmp_path):
    old = tmp_path/'demo.syllables.srt'
    old.write_text('existing aligned work', encoding='utf-8')
    service, _ = fake_service(tmp_path)
    result = service.generate_audio(request(tmp_path, srt_granularity='segment'))
    assert result.audio_path.name == 'demo_1.wav'
    assert old.read_text(encoding='utf-8') == 'existing aligned work'


def test_split_native_projection_preserves_each_inference_context(tmp_path):
    service, _ = fake_service(tmp_path, provider='zerotts')
    r = request(tmp_path, output_mode='split', max_chunk_chars=60, chunk_join_mode='direct')
    r.text = 'Chúng tôi đã bàn rất kỹ và thống nhất sẽ gặp nhau vào ngày 3/4 ở Hà Nội.'
    result = service.generate_audio(r)
    doc = json.loads(result.timing_json_path.read_text(encoding='utf-8'))
    assert 'ba trên bốn' in doc['segments'][0]['spoken_text']
    assert 'ba tháng tư' not in doc['segments'][0]['spoken_text']


def test_epub_resume_recovers_missing_published_and_cached_sidecars(tmp_path):
    service, engine = fake_service(tmp_path)
    source = make_epub(tmp_path/'book.epub')
    r = request(tmp_path, epub_options=EpubOptions(output_mode='chapters'))
    first = service.generate_from_source_file(source,r)
    calls = len(engine.calls)
    first.item_timing_json_paths[0].unlink()
    repaired = service.generate_from_source_file(source,r)
    assert len(engine.calls) == calls
    assert all(p.is_file() for p in repaired.item_timing_json_paths)
    cached = next((first.audio_path.parent/'.colin-epub').rglob('*.timing.json'))
    cached.unlink()
    rebuilt = service.generate_from_source_file(source,r)
    assert len(engine.calls) == calls + 1
    assert all(p.is_file() for p in rebuilt.item_timing_json_paths)

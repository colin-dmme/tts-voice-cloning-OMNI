"""Known CTC emissions pin real boundaries, repeats and rejection of fake timings."""
import json
import tempfile
from pathlib import Path
from threading import Event

import numpy as np
import pytest

from omni_tts_core.subtitles.ctc_alignment import align_ctc, text_targets, prepare_alignment_text
from omni_tts_core.subtitles.syllable_export import AlignmentWindow, export_syllable_subtitles
from omni_tts_shared.errors import ConfigError


def emissions(labels, vocab_size=4):
    probs = np.full((len(labels), vocab_size), 0.001, dtype=np.float32)
    probs[np.arange(len(labels)), labels] = 0.997
    return np.log(probs)


def test_ctc_boundaries_leave_leading_trailing_and_interword_silence_out():
    scores = emissions([0, 1, 1, 0, 3, 0, 2, 2, 0])
    spans = align_ctc(scores, [1, 3, 2], blank_id=0)
    assert [(s.start_frame, s.end_frame) for s in spans] == [(1, 3), (4, 5), (6, 8)]
    assert all(s.score > .99 for s in spans)


def test_ctc_identical_adjacent_characters_require_a_blank():
    spans = align_ctc(emissions([0, 1, 1, 0, 1, 0]), [1, 1], blank_id=0)
    assert [(s.start_frame, s.end_frame) for s in spans] == [(1, 3), (4, 5)]
    with pytest.raises(ConfigError):
        align_ctc(emissions([1, 1]), [1, 1], blank_id=0)


def test_ctc_rejects_silent_audio_instead_of_inventing_boundaries():
    with pytest.raises(ConfigError):
        align_ctc(emissions([0] * 12), [1, 2], blank_id=0)


def test_ctc_checks_cancellation_and_memory_before_allocating_trace():
    cancel = Event()
    cancel.set()
    with pytest.raises(Exception, match='[Hh]ủy|[Cc]ancel'):
        align_ctc(emissions([0, 1, 0]), [1], blank_id=0, cancel_event=cancel)
    with pytest.raises(ConfigError, match='dài|nhớ'):
        align_ctc(emissions([1] * 20), [1] * 10, blank_id=0, max_cells=10)


def test_vietnamese_targets_preserve_accents_and_punctuation_without_character_interpolation():
    vocab = {'<pad>':0, '|':1, 'x':2, 'i':3, 'n':4, 'c':5, 'h':6, 'à':7, 'o':8}
    targets, words = text_targets('Xin chào!', vocab, '|')
    assert targets == [2, 3, 4, 1, 5, 6, 7, 8]
    assert [(w.text, w.token_start, w.token_end) for w in words] == [('Xin', 0, 3), ('chào!', 4, 8)]
    with pytest.raises(ConfigError, match='ký tự'):
        text_targets('Xin 中文', vocab, '|')


def test_export_uses_aligned_offsets_parent_source_and_spoken_text(tmp_path):
    # Real exporter; substitute only neural inference, whose output contract is fixed.
    class KnownAligner:
        model_id = 'fixture-ctc'
        frame_seconds = .02

        def align(self, audio, sample_rate, text, cancel_event=None):
            assert sample_rate == 1000
            assert len(audio) == 1000
            assert text.casefold() == 'y cô'
            return [{'text':'Y', 'start_seconds':.1, 'end_seconds':.3, 'score':.9},
                    {'text':'Cô', 'start_seconds':.6, 'end_seconds':.8, 'score':.8}]

    coarse = tmp_path / 'sample.srt'
    coarse.write_text('original segment SRT', encoding='utf-8')
    audio = np.zeros(3000, dtype=np.float32)
    fine, detail = export_syllable_subtitles(
        audio, 1000, [AlignmentWindow(2., 3., 'IIKO', 'Y Cô', parent_index=7)],
        'vi', coarse, aligner=KnownAligner(),
    )
    assert coarse.read_text(encoding='utf-8') == 'original segment SRT'
    assert fine.name == 'sample.syllables.srt'
    assert '00:00:02,100 --> 00:00:02,300\nY' in fine.read_text(encoding='utf-8')
    document = json.loads(detail.read_text(encoding='utf-8'))
    assert document['segments'][0]['source_text'] == 'IIKO'
    assert document['segments'][0]['spoken_text'].casefold() == 'y cô'
    assert document['tokens'][0]['parent_index'] == 7
    assert document['tokens'][1]['start_seconds'] == 2.6
    assert document['tokens'][1]['end_seconds'] == 2.8


def test_export_rejects_invalid_windows_instead_of_clipping_them(tmp_path):
    with pytest.raises(ConfigError):
        export_syllable_subtitles(np.zeros(1000), 1000,
            [AlignmentWindow(0, 2, 'Xin', 'Xin')], 'vi', tmp_path/'s.srt')


def test_control_tags_are_removed_without_changing_prepared_spoken_words():
    assert prepare_alignment_text('[S1] Có 2 người. [laugh]', 'vi') == 'Có 2 người.'
    assert prepare_alignment_text('<|emotion:sadness|>Xin chào', 'vi') == 'Xin chào'
    assert prepare_alignment_text('a < b > c', 'en') == 'a < b > c'
    assert prepare_alignment_text('Tôi dùng <en>a i</en>.', 'vi') == 'Tôi dùng a i .'


def test_native_zerotts_projection_uses_worker_number_rules():
    from omni_tts_core.subtitles.spoken_projection import project_engine_text
    from omni_tts_core.model_registry import ModelRegistry
    spec = ModelRegistry().get('zerotts_202m_official')
    try:
        text = project_engine_text('Tỉ lệ 3/4. Giá trị 3.14. Số 24.', 'vi', spec, {'normalize_vi_text':True})
    except ConfigError as exc:
        if 'worker' in str(exc):
            pytest.skip('ZeroTTS worker not installed on this test host')
        raise
    assert 'ba trên bốn' in text
    assert 'ba chấm một bốn' in text
    assert 'hai mươi tư' in text
    assert project_engine_text('Số 24.', 'vi', spec, {'normalize_vi_text':False}) == 'Số 24.'


def test_projection_uses_active_venv_instead_of_inactive_portable_worker(tmp_path, monkeypatch):
    from types import SimpleNamespace
    import omni_tts_core.worker_installation as workers
    from omni_tts_core.subtitles.spoken_projection import project_engine_text
    venv, portable = tmp_path/'venv', tmp_path/'portable'
    python = venv/'Scripts/python.exe'
    python.parent.mkdir(parents=True)
    python.touch()
    for site, text in [(venv/'Lib/site-packages','active rules'),(portable,'inactive rules')]:
        module = site/'zerotts/text_norm/vi_normalizer.py'
        module.parent.mkdir(parents=True)
        module.write_text(f'def normalize_vi_text(text):\n    return {text!r}\n',encoding='utf-8')
    monkeypatch.setattr(workers,'worker_for_spec',lambda spec:'zero')
    monkeypatch.setattr(workers,'worker_venv_path',lambda worker:venv)
    monkeypatch.setattr(workers,'worker_venv_python',lambda worker:python)
    monkeypatch.setattr(workers,'worker_site_packages',lambda worker:portable)
    assert project_engine_text('Số 24', 'vi', SimpleNamespace(provider='zerotts')) == 'active rules'

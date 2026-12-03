"""One uncertain word must not discard an otherwise completed narration."""
import json
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest

from omni_tts_core.subtitles.ctc_alignment import TextWord, TokenSpan, words_from_spans, align_words_from_emissions
from omni_tts_core.subtitles.syllable_export import (
    AlignmentWindow, combine_timing_documents, export_syllable_subtitles, timing_result_summary,
)
from omni_tts_core.ui_presenters.labels import format_result
from omni_tts_shared.errors import ConfigError, GenerationCancelled
from omni_tts_shared.schemas import GenerateSpeechRequest
from tests.test_epub import fake_service


def test_low_confidence_word_has_no_published_timestamp_but_neighbors_keep_theirs():
    spans = [TokenSpan(1, 3, .99), TokenSpan(4, 5, .0046), TokenSpan(6, 8, .98)]
    words = [TextWord('khác',0,1), TextWord('nghĩ',1,2), TextWord('mình',2,3)]
    frames = [(i*.02, (i+1)*.02) for i in range(9)]
    result = words_from_spans(spans, words, frames)
    assert result[0]['start_seconds'] == .02
    assert result[1]['text'] == 'nghĩ'
    assert result[1]['status'] == 'unaligned'
    assert result[1]['start_seconds'] is None and result[1]['end_seconds'] is None
    assert result[1]['reason'] == 'low_ctc_confidence'
    assert result[2]['start_seconds'] == .12


def test_whole_unmatched_segment_is_reported_without_inventing_word_boundaries():
    scores=np.log(np.asarray([[.999,.0005,.0005]]*12,dtype=np.float32))
    words=[TextWord('nghĩ',0,1),TextWord('mình',1,2)]
    result=align_words_from_emissions(scores,[1,2],words,[(i*.02,(i+1)*.02) for i in range(12)],blank_id=0)
    assert len(result)==2
    assert all(w['status']=='unaligned' and w['start_seconds'] is None for w in result)
    assert all(w['reason']=='segment_low_evidence' for w in result)
    broken=scores.copy();broken[0,0]=np.nan
    with pytest.raises(ConfigError):
        align_words_from_emissions(broken,[1,2],words,[(i*.02,(i+1)*.02) for i in range(12)],blank_id=0)


class MixedAligner:
    model_id = 'fixture-ctc'
    frame_seconds = .02
    def align(self, audio, sample_rate, text, cancel_event=None):
        return [
            {'text':'khác', 'start_seconds':.1,'end_seconds':.2,'score':.99,'status':'aligned'},
            {'text':'nghĩ', 'start_seconds':None,'end_seconds':None,'score':.0046,
             'status':'unaligned','reason':'low_ctc_confidence'},
            {'text':'mình', 'start_seconds':.5,'end_seconds':.6,'score':.99,'status':'aligned'},
        ]


def export_mixed(tmp_path):
    return export_syllable_subtitles(np.zeros(1000,dtype=np.float32),1000,
        [AlignmentWindow(0,1,'khác nghĩ mình','khác nghĩ mình')], 'vi',tmp_path/'demo.srt',aligner=MixedAligner())


def test_partial_export_keeps_all_text_in_json_and_only_supported_times_in_srt(tmp_path):
    fine, detail = export_mixed(tmp_path)
    doc = json.loads(detail.read_text(encoding='utf-8'))
    assert doc['alignment_status'] == 'partial'
    assert doc['aligned_token_count'] == 2 and doc['unaligned_token_count'] == 1
    assert len(doc['tokens']) == 3 and doc['tokens'][1]['start_seconds'] is None
    assert fine.read_text(encoding='utf-8').count(' --> ') == 2
    assert '\nnghĩ\n' not in fine.read_text(encoding='utf-8')
    assert doc['warnings']
    summary = timing_result_summary(detail)
    assert summary['subtitle_alignment_status'] == 'partial'
    assert summary['subtitle_unaligned_token_count'] == 1


def test_partial_documents_can_merge_without_assigning_missing_times(tmp_path):
    _, detail = export_mixed(tmp_path)
    doc = json.loads(detail.read_text(encoding='utf-8'))
    fine, merged = combine_timing_documents([(doc,0),(doc,2)],tmp_path/'book.srt',3)
    data = json.loads(merged.read_text(encoding='utf-8'))
    assert data['unaligned_token_count'] == 2
    assert data['tokens'][4]['start_seconds'] is None
    assert data['tokens'][3]['start_seconds'] == 2.1
    assert fine.read_text(encoding='utf-8').count(' --> ') == 4


@pytest.mark.parametrize('failure', [ConfigError, GenerationCancelled])
def test_completed_windows_survive_later_error_and_are_reused(tmp_path, failure):
    calls=[]
    class FailSecond(MixedAligner):
        def align(self,audio,sample_rate,text,cancel_event=None):
            calls.append(text)
            if text=='second':raise failure('model temporarily unavailable')
            return super().align(audio,sample_rate,text,cancel_event)
    windows=[AlignmentWindow(0,1,'first','first'),AlignmentWindow(1,2,'second','second')]
    audio=np.zeros(2000,dtype=np.float32)
    with pytest.raises(failure):
        export_syllable_subtitles(audio,1000,windows,'vi',tmp_path/'first.srt',aligner=FailSecond())
    class Resume(MixedAligner):
        def align(self,audio,sample_rate,text,cancel_event=None):
            calls.append('resume:'+text)
            return super().align(audio,sample_rate,text,cancel_event)
    _, detail=export_syllable_subtitles(audio,1000,windows,'vi',tmp_path/'retry_1.srt',aligner=Resume())
    assert calls == ['first','second','resume:second']
    assert json.loads(detail.read_text(encoding='utf-8'))['cache_hits'] == 1


def test_cache_rejects_corruption_and_changed_audio(tmp_path):
    calls=[]
    class Probe(MixedAligner):
        def align(self,audio,sample_rate,text,cancel_event=None):
            calls.append(float(audio[0]))
            return super().align(audio,sample_rate,text,cancel_event)
    windows=[AlignmentWindow(0,1,'same','same')]
    wave=np.zeros(1000,dtype=np.float32)
    export_syllable_subtitles(wave,1000,windows,'vi',tmp_path/'a.srt',aligner=Probe())
    cache=next((tmp_path/'.colin-subtitle-cache').glob('*.json'))
    cache.write_text('{broken',encoding='utf-8')
    export_syllable_subtitles(wave,1000,windows,'vi',tmp_path/'b.srt',aligner=Probe())
    export_syllable_subtitles(wave+1,1000,windows,'vi',tmp_path/'c.srt',aligner=Probe())
    assert calls == [0.,0.,1.]


def test_partial_timing_is_a_successful_core_result_with_visible_notice(tmp_path):
    service, _=fake_service(tmp_path)
    request=GenerateSpeechRequest(text='khác nghĩ mình',model_id='fake',output_mode='merged',
        output_dir=tmp_path,output_srt=True,srt_granularity='syllable')
    with patch('omni_tts_core.subtitles.syllable_export.CtcAligner',lambda language:MixedAligner()):
        result=service.generate_audio(request)
    assert result.audio_path.is_file() and result.srt_path.is_file() and result.syllable_srt_path.is_file()
    assert result.subtitle_alignment_status == 'partial'
    assert result.subtitle_unaligned_token_count == 1
    assert 'rà soát' in format_result(result)

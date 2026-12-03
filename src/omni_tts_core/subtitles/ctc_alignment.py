"""CPU CTC forced alignment. Neural dependencies are optional and imported lazily."""
from __future__ import annotations

import math
import re
import unicodedata
from dataclasses import dataclass

import numpy as np

from omni_tts_core.progress import check_cancel
from omni_tts_shared.errors import ConfigError


ALIGN_MODELS = {
    'vi': 'nguyenvulebinh/wav2vec2-base-vietnamese-250h',
    'en': 'facebook/wav2vec2-base-960h',
}


class AlignmentEvidenceError(ConfigError):
    """Speech could not be matched, rather than a dependency/configuration fault."""


@dataclass(frozen=True)
class TokenSpan:
    start_frame: int
    end_frame: int
    score: float


@dataclass(frozen=True)
class TextWord:
    text: str
    token_start: int
    token_end: int


def words_from_spans(spans: list[TokenSpan], words: list[TextWord], times: list[tuple[float, float]]) -> list[dict]:
    """Keep uncertain words for review without claiming a reliable timestamp.

    A weak word is a quality finding, not a failure of the entire narration.
    The CTC path for its neighbors remains valid and is never time-compressed.
    """
    result = []
    for word in words:
        matched = spans[word.token_start:word.token_end]
        score = float(np.mean([s.score for s in matched]))
        if score < .02:
            result.append({'text': word.text, 'start_seconds': None, 'end_seconds': None,
                           'score': score, 'status': 'unaligned', 'reason': 'low_ctc_confidence'})
        else:
            result.append({'text': word.text, 'start_seconds': times[matched[0].start_frame][0],
                           'end_seconds': times[matched[-1].end_frame - 1][1],
                           'score': score, 'status': 'aligned'})
    return result


def _unmatched_words(words: list[TextWord]) -> list[dict]:
    return [{'text': w.text, 'start_seconds': None, 'end_seconds': None, 'score': 0.0,
             'status': 'unaligned', 'reason': 'segment_low_evidence'} for w in words]


def align_words_from_emissions(log_probs, targets, words, times, *, blank_id, cancel_event=None) -> list[dict]:
    try:
        spans = align_ctc(log_probs, targets, blank_id=blank_id, cancel_event=cancel_event)
    except AlignmentEvidenceError:
        return _unmatched_words(words)
    return words_from_spans(spans, words, times)


def prepare_alignment_text(text: str, language: str) -> str:
    # The transcript is already provider-prepared. Re-normalizing numbers or
    # acronyms here can change words the engine actually pronounced.
    text = re.sub(
        r'<\|[^<>]*\|>|</?(?:en|speak|voice|prosody|break|emphasis|phoneme|say-as|sub|p|s|b|i)\b[^<>]*>'
        r'|\[(?:S\d+|laugh|chuckle|sigh|gasp|cough|whisper|breath)\]',
        ' ', text, flags=re.I,
    )
    return ' '.join(text.split())


def validate_alignment_support(language: str) -> None:
    if language not in ALIGN_MODELS:
        raise ConfigError('Mốc từng tiếng hiện hỗ trợ tiếng Việt (vi) và tiếng Anh (en). '
                          'Hãy chọn phụ đề theo đoạn cho ngôn ngữ này.')
    import importlib.util
    if any(importlib.util.find_spec(name) is None for name in ('torch', 'transformers', 'scipy')):
        raise ConfigError('Xuất mốc từng tiếng cần bộ căn chỉnh: chạy '
                          'python -m pip install -e ".[alignment]" trong môi trường của Studio, '
                          'rồi khởi động lại app/MCP.')


def text_targets(text: str, vocab: dict[str, int], delimiter: str = '|') -> tuple[list[int], list[TextWord]]:
    """Map orthographic characters to CTC targets; punctuation has no own time."""
    targets, words = [], []
    for raw in unicodedata.normalize('NFC', text).split():
        ids = []
        for char in raw:
            token = next((c for c in (char, char.lower(), char.upper()) if c in vocab), None)
            if token is not None:
                ids.append(vocab[token])
            elif unicodedata.category(char)[0] in ('L', 'N'):
                raise ConfigError(f'Model căn mốc không hỗ trợ ký tự {char!r} trong {raw!r}. '
                                  'Hãy viết số/từ này theo lời đọc hoặc dùng phụ đề đoạn.')
        if not ids:
            continue
        if targets and delimiter in vocab:
            targets.append(vocab[delimiter])
        start = len(targets)
        targets.extend(ids)
        words.append(TextWord(raw, start, len(targets)))
    if not targets:
        raise ConfigError('Không có tiếng/từ hợp lệ để căn mốc.')
    return targets, words


def align_ctc(log_probs: np.ndarray, targets: list[int], *, blank_id: int,
              cancel_event=None, max_cells: int = 64_000_000) -> list[TokenSpan]:
    """Viterbi on the CTC graph, including mandatory blanks between repeats.

    Trace uses one byte/state/frame and scores use two rolling rows. Never
    replace an impossible or low-evidence path with character interpolation.
    """
    check_cancel(cancel_event)
    scores = np.asarray(log_probs, dtype=np.float32)
    if scores.ndim != 2 or not targets or scores.shape[0] == 0:
        raise ConfigError('Không đủ dữ liệu audio/văn bản để căn mốc từng tiếng.')
    frames, vocab_size = scores.shape
    if not 0 <= blank_id < vocab_size or any(t < 0 or t >= vocab_size or t == blank_id for t in targets):
        raise ConfigError('Token căn mốc CTC không hợp lệ.')
    states = 2 * len(targets) + 1
    if frames * states > max_cells:
        raise ConfigError('Đoạn đọc quá dài để căn mốc trong giới hạn bộ nhớ. '
                          'Hãy giảm kích thước chunk hoặc chia văn bản thành các đoạn ngắn hơn.')
    min_frames = len(targets) + sum(a == b for a, b in zip(targets, targets[1:]))
    if not np.isfinite(scores).all():
        raise ConfigError('Xác suất CTC không hợp lệ; cần kiểm tra model căn mốc.')
    if frames < min_frames:
        raise AlignmentEvidenceError('Audio không đủ dài để khớp toàn bộ lời đọc.')
    labels = np.full(states, blank_id, dtype=np.int32)
    labels[1::2] = targets
    skip = np.zeros(states, dtype=bool)
    skip[2:] = (labels[2:] != blank_id) & (labels[2:] != labels[:-2])
    trace = np.zeros((frames, states), dtype=np.uint8)
    previous = np.full(states, -np.inf, dtype=np.float32)
    previous[0] = scores[0, blank_id]
    previous[1] = scores[0, targets[0]]
    for frame in range(1, frames):
        if frame % 128 == 0:
            check_cancel(cancel_event)
        best = previous.copy()
        moves = trace[frame]
        take = previous[:-1] > best[1:]
        best[1:] = np.maximum(best[1:], previous[:-1])
        moves[1:][take] = 1
        take2 = skip[2:] & (previous[:-2] > best[2:])
        best[2:][take2] = previous[:-2][take2]
        moves[2:][take2] = 2
        previous = best + scores[frame, labels]
    state = states - 1 if previous[-1] > previous[-2] else states - 2
    if not np.isfinite(previous[state]):
        raise AlignmentEvidenceError('Không tìm được đường căn chỉnh cho toàn bộ lời đọc.')
    first = np.full(len(targets), -1, dtype=np.int32)
    last = np.zeros(len(targets), dtype=np.int32)
    sums = np.zeros(len(targets), dtype=np.float64)
    counts = np.zeros(len(targets), dtype=np.int32)
    for frame in range(frames - 1, -1, -1):
        if frame % 512 == 0:
            check_cancel(cancel_event)
        if state % 2:
            token = state // 2
            first[token] = frame
            last[token] = max(last[token], frame + 1)
            sums[token] += math.exp(float(scores[frame, targets[token]]))
            counts[token] += 1
        if frame:
            state -= int(trace[frame, state])
    if np.any(first < 0):
        raise AlignmentEvidenceError('Căn chỉnh thiếu ký tự trong lời đọc; không tạo mốc ước lượng.')
    confidence = sums / counts
    if float(np.mean(confidence)) < .05:
        raise AlignmentEvidenceError('Audio không khớp lời đọc hoặc quá ít tín hiệu để căn mốc đáng tin cậy.')
    return [TokenSpan(int(a), int(b), float(c)) for a, b, c in zip(first, last, confidence)]


class CtcAligner:
    """A job-scoped CPU model; release it when subtitle export finishes."""
    frame_seconds = .02

    def __init__(self, language: str):
        validate_alignment_support(language)
        self.language = language
        self.model_id = ALIGN_MODELS[language]
        self._model = self._processor = None

    def _load(self):
        if self._model is not None:
            return
        try:
            from transformers import Wav2Vec2ForCTC, Wav2Vec2Processor
            from omni_tts_core.paths import project_path
            cache = project_path('.hf_cache')
            self._processor = Wav2Vec2Processor.from_pretrained(self.model_id, cache_dir=str(cache))
            self._model = Wav2Vec2ForCTC.from_pretrained(self.model_id, cache_dir=str(cache)).to('cpu').eval()
        except Exception as exc:
            raise ConfigError(f'Không nạp được model căn mốc {self.model_id}: '
                              f'{type(exc).__name__}: {exc}. Lần đầu cần Internet để tải model; '
                              'các lần sau dùng cache .hf_cache.') from exc

    def align(self, audio, sample_rate: int, text: str, cancel_event=None) -> list[dict]:
        check_cancel(cancel_event)
        self._load()
        import torch
        from scipy.signal import resample_poly
        text = prepare_alignment_text(text, self.language)
        tokenizer = self._processor.tokenizer
        targets, words = text_targets(text, tokenizer.get_vocab(), tokenizer.word_delimiter_token or '|')
        wave = np.asarray(audio, dtype=np.float32)
        if sample_rate != 16000:
            factor = math.gcd(int(sample_rate), 16000)
            wave = resample_poly(wave, 16000 // factor, int(sample_rate) // factor).astype(np.float32)
        if wave.size < 400:
            return _unmatched_words(words)
        if math.ceil(len(wave) / 320) * (2 * len(targets) + 1) > 64_000_000:
            raise ConfigError('Đoạn đọc quá dài để căn mốc trong giới hạn bộ nhớ. '
                              'Hãy giảm kích thước chunk hoặc chia văn bản thành các đoạn ngắn hơn.')
        # 20 s cores + 1 s context keep transformer attention memory bounded.
        # Model conv stride is 320 samples; keep every window on that grid.
        stride = math.prod(self._model.config.conv_stride)
        if stride != 320:
            raise ConfigError('Model căn mốc không có độ phân giải 20 ms như cấu hình hỗ trợ.')
        output, times = [], []
        core, context = 320000, 16000
        for start in range(0, len(wave), core):
            check_cancel(cancel_event)
            end = min(len(wave), start + core)
            left, right = max(0, start - context), min(len(wave), end + context)
            inputs = self._processor(wave[left:right], sampling_rate=16000, return_tensors='pt')
            with torch.inference_mode():
                logits = self._model(**inputs).logits[0].log_softmax(-1).cpu().numpy()
            positions = left + np.arange(len(logits)) * stride
            keep = (positions + 200 >= start) & (positions + 200 < end)
            output.append(logits[keep])
            times.extend((float(p) / 16000, min(float(p + stride) / 16000, len(wave) / 16000))
                         for p in positions[keep])
        return align_words_from_emissions(np.concatenate(output), targets, words, times,
                                          blank_id=int(self._model.config.pad_token_id), cancel_event=cancel_event)

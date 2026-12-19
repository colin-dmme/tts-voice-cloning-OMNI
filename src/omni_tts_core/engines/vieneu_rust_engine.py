"""VieNeu Rust 0.2.0 Candle Q8, fixed Vietnamese presets over local JSON lines."""

from __future__ import annotations

import atexit
import hashlib
import json
import os
import queue
import re
import subprocess
import tempfile
import threading
import time
from collections import deque
from contextlib import contextmanager
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path
from uuid import uuid4

import numpy as np
import soundfile as sf

from omni_tts_core import vieneu_rust as rust
from omni_tts_core.engines.base import BaseTtsEngine, TtsEngineRequest, TtsEngineResult
from omni_tts_core.engines.subprocess_tools import stop_worker_tree
from omni_tts_core.progress import check_cancel
from omni_tts_core.text.splitter import split_text
from omni_tts_core.vieneu_rust import MAX_CHARS, MAX_SCENES
from omni_tts_shared.errors import ConfigError, GenerationError

RATE = 48000
TIMEOUT = 180  # seconds without a completed scene
CUE = re.compile(
    r"\[\s*(?:cười|cuoi|chuckle|thở dài|tho dai|sigh|hắng giọng|hang giong|clear throat)\s*\]|<\||\|>",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Scene:
    index: int
    text: str
    voice: str
    temperature: float
    top_k: int


def validate_options(request) -> None:
    if request.language != "vi" or request.runtime_target not in ("auto", "cpu"):
        raise ConfigError("VieNeu Rust Q8 chỉ đọc tiếng Việt trên CPU cục bộ.")
    if (
        request.reference_audio_path
        or request.reference_text
        or getattr(request, "voice_profile_id", None)
    ):
        raise ConfigError("VieNeu Rust Q8 chỉ hỗ trợ giọng cố định.")
    if (
        request.temperature is not None
        and not 0.1 <= request.temperature <= rust.MAX_TEMPERATURE
    ):
        raise ConfigError("Nhiệt độ của VieNeu Rust Q8 phải từ 0,1 đến 1,5.")
    if request.top_k is not None and not 1 <= request.top_k <= rust.MAX_TOP_K:
        raise ConfigError("Top-K của VieNeu Rust Q8 phải từ 1 đến 100.")
    if CUE.search(request.text):
        raise ConfigError(
            "VieNeu Rust Q8 chưa hỗ trợ chỉ dẫn cảm xúc. Hãy bỏ chỉ dẫn trước khi đọc."
        )


def plan_batches(requests, spec) -> list[list[Scene]]:
    """Preflight the entire job before writing even the first temporary WAV."""
    batches: list[list[Scene]] = []
    for index, req in enumerate(requests):
        check_cancel(req.cancel_event)
        validate_options(req)
        if req.speaker_id not in spec.voice_presets:
            raise ConfigError(f"Giọng Rust Q8 không hợp lệ ở đoạn {index + 1}.")
        if (
            req.speed != 1
            or req.pitch_shift
            or req.emotion not in ("", "natural")
            or req.instruct
        ):
            raise ConfigError(
                "VieNeu Rust Q8 không hỗ trợ chỉnh tốc độ, cao độ hoặc cảm xúc."
            )
        temperature = (
            req.temperature
            if req.temperature is not None
            else spec.runtime["temperature"]
        )
        top_k = req.top_k if req.top_k is not None else spec.runtime["top_k"]
        text = req.text.strip()
        parts = [text] if len(text) <= MAX_CHARS else split_text(text, MAX_CHARS)
        if not text or not parts or any(len(part) > MAX_CHARS for part in parts):
            raise ConfigError(f"Đoạn {index + 1} trống hoặc chứa từ dài hơn 600 ký tự.")
        if " ".join(text.split()) != " ".join(" ".join(parts).split()):
            raise ConfigError(f"Không thể tách an toàn đoạn {index + 1}.")
        for part in parts:
            scene = Scene(index, part, req.speaker_id, temperature, top_k)
            if (
                not batches
                or len(batches[-1]) == MAX_SCENES
                or (
                    batches[-1][0].voice,
                    batches[-1][0].temperature,
                    batches[-1][0].top_k,
                )
                != (scene.voice, temperature, top_k)
            ):
                batches.append([])
            batches[-1].append(scene)
    return batches


def batch_manifest(requests, spec) -> dict:
    """Record the exact boundaries and seeds without making a second copy of the book."""
    batches = plan_batches(requests, spec)
    return {
        "identity": rust.voice_identity(spec, requests[0].speaker_id, requests[0]),
        "batches": [
            {
                "seed": rust.SEED + number,
                "voice": batch[0].voice,
                "temperature": batch[0].temperature,
                "topK": batch[0].top_k,
                "scenes": [
                    {
                        "chunk": scene.index,
                        "characters": len(scene.text),
                        "sha256": hashlib.sha256(scene.text.encode()).hexdigest(),
                    }
                    for scene in batch
                ],
            }
            for number, batch in enumerate(batches)
        ],
    }


def _edge_silence(audio: np.ndarray) -> tuple[int, int]:
    # Match the worker's 10 ms / -45 dB window so a 600-character boundary
    # never adds a second full pause on top of the silence already present.
    n = RATE // 100
    frames = np.abs(audio[: len(audio) // n * n].reshape(-1, n)).mean(axis=1)
    speech = np.flatnonzero(frames > 10 ** (-45 / 20))
    if not len(speech):
        return len(audio), len(audio)
    return int(speech[0]) * n, len(audio) - (int(speech[-1]) + 1) * n


def _join(parts: list[tuple[str, np.ndarray]]) -> np.ndarray:
    if len(parts) == 1:
        return parts[0][1]
    pieces = [parts[0][1]]
    for (text, left), (_, right) in pairwise(parts):
        target = (
            RATE // 2
            if text.rstrip('”"’»)]').endswith((".", "?", "!", "…"))
            else RATE * 3 // 10
        )
        gap = max(0, target - _edge_silence(left)[1] - _edge_silence(right)[0])
        pieces.extend([np.zeros(gap, dtype=np.float32), right])
    return np.concatenate(pieces)


def _read_wav(path: Path, seconds: float) -> np.ndarray:
    try:
        with sf.SoundFile(path) as wave:
            if (
                wave.format != "WAV"
                or wave.subtype != "PCM_16"
                or wave.samplerate != RATE
                or wave.channels != 1
                or not RATE // 10 <= len(wave) <= RATE * 240
                or abs(len(wave) / RATE - seconds) > 1 / RATE
            ):
                raise GenerationError(
                    f"Định dạng hoặc thời lượng WAV sai tại {path.name}."
                )
            audio = wave.read(dtype="float32")
            if (
                len(audio) != len(wave)
                or not np.isfinite(audio).all()
                or not np.any(audio)
            ):
                raise GenerationError(f"WAV trống hoặc thiếu dữ liệu tại {path.name}.")
            return audio
    except (OSError, RuntimeError) as exc:
        raise GenerationError(f"Không đọc được WAV Rust Q8 tại {path.name}.") from exc


class VieneuRustEngine(BaseTtsEngine):
    def __init__(self, spec, *, native: Path | None = None, model: Path | None = None):
        self.spec = spec
        self.native = native or rust.native_dir()
        self.model = model or rust.model_file()
        self._lock = threading.Lock()
        self._process = None
        self._events = queue.Queue()
        self._stderr = deque(maxlen=12)

    def _start(self):
        if self._process is not None and self._process.poll() is None:
            return self._process
        self.close()
        rust.verify(self.native, self.model)
        env = {
            k: v
            for k, v in os.environ.items()
            if k.upper()
            in {
                "WINDIR",
                "SYSTEMROOT",
                "SYSTEMDRIVE",
                "TEMP",
                "TMP",
                "NUMBER_OF_PROCESSORS",
                "PROCESSOR_ARCHITECTURE",
            }
        }
        env.update(
            VIENEU_VOICES_JSON=str(self.native / rust.VOICES),
            VIENEU_SEA_G2P_DICT=str(self.native / rust.DICT),
            RAYON_NUM_THREADS=str(self.spec.runtime["threads"]),
        )
        proc = subprocess.Popen(
            [
                str(self.native / rust.EXE),
                "worker",
                "--home",
                str(self.native),
                "--cpu",
                "--backend",
                "candle",
                "--model",
                str(self.model),
                "--idle-timeout",
                "20",
            ],
            cwd=self.native,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        self._process = proc
        atexit.register(self.close)
        self._events = events = queue.Queue()
        self._stderr = tail = deque(maxlen=12)

        def read_events():
            try:
                for line in proc.stdout:
                    events.put(line)
            finally:
                events.put(None)

        def drain():
            for line in proc.stderr:
                tail.append(line[-512:].decode("utf8", "replace"))

        threading.Thread(target=read_events, daemon=True).start()
        threading.Thread(target=drain, daemon=True).start()
        return proc

    def close(self):
        proc, self._process = self._process, None
        if proc is not None:
            atexit.unregister(self.close)
            stop_worker_tree(proc)
            for pipe in (proc.stdin, proc.stdout, proc.stderr):
                if pipe is not None:
                    pipe.close()

    @contextmanager
    def _batch_directory(self, number):
        # Keep only one batch on disk. Release the worker's file handles
        # before TemporaryDirectory cleans up an interrupted job on Windows.
        with tempfile.TemporaryDirectory(prefix=f"colin_q8_{number}_") as folder:
            try:
                yield Path(folder)
            except (OSError, ValueError) as exc:
                self.close()
                raise GenerationError(
                    f"Không thể giao tiếp với VieNeu Rust Q8. {exc}"
                ) from exc
            except BaseException:
                self.close()
                raise

    def _run(self, batch, directory, number, cancel, ready):
        proc = self._start()
        request_id = uuid4().hex
        first = batch[0]
        packet = {
            "id": request_id,
            "directory": str(directory),
            "voice": first.voice,
            "stream": False,
            "scenes": [{"narration": s.text} for s in batch],
            "options": {
                **rust.SAMPLING,
                "temperature": first.temperature,
                "topK": first.top_k,
                "repetitionWindow": self.spec.runtime["repetition_window"],
                "threads": self.spec.runtime["threads"],
                "seed": rust.SEED + number,
            },
        }
        line = (json.dumps(packet, ensure_ascii=False) + "\n").encode()
        if len(line) > 256000:
            raise GenerationError("Lô đọc Rust Q8 vượt giới hạn 256.000 byte.")
        # The full request can exceed the pipe buffer. Keep cancellation and
        # timeout responsive even if the child stops reading during startup.
        events = self._events

        def send():
            try:
                proc.stdin.write(line)
                proc.stdin.flush()
            except (OSError, ValueError) as exc:
                events.put(exc)

        deadline = time.monotonic() + TIMEOUT
        sender = threading.Thread(target=send, daemon=True)
        sender.start()
        try:
            while sender.is_alive():
                sender.join(timeout=0.1)
                check_cancel(cancel)
                if time.monotonic() >= deadline:
                    raise GenerationError(
                        f"Quá hạn gửi lô {number + 1} tới VieNeu Rust Q8."
                    )
        except BaseException:
            # A closed child releases any outstanding write to its stdin.
            self.close()
            sender.join(timeout=2)
            raise
        loaded = False
        seconds = []
        while True:
            check_cancel(cancel)
            if time.monotonic() >= deadline:
                raise GenerationError(f"VieNeu Rust Q8 quá hạn ở lô {number + 1}.")
            try:
                raw = events.get(timeout=0.1)
            except queue.Empty:
                continue
            if isinstance(raw, Exception):
                raise raw
            if raw is None:
                detail = "".join(self._stderr)[-500:]
                if "memory allocation" in detail.lower():
                    raise GenerationError(
                        "Windows không cấp đủ bộ nhớ cho VieNeu Rust Q8. "
                        "Hãy chờ các tác vụ nặng hoàn tất rồi thử lại cùng model và giọng."
                    )
                raise GenerationError("VieNeu Rust Q8 dừng đột ngột. " + detail)
            msg = json.loads(raw)
            if not isinstance(msg, dict) or msg.get("id") != request_id:
                raise GenerationError("Rust Q8 trả sai mã yêu cầu.")
            event = msg.get("event")
            if event == "error":
                raise GenerationError(
                    f"Rust Q8 lỗi ở lô {number + 1}. {msg.get('message', '')}"
                )
            if event == "loading" and not loaded:
                continue
            if event == "loaded" and not loaded:
                if (
                    msg.get("backend") != "Candle / CPU / Q8_0 (GGUF)"
                    or msg.get("sampleRate") != RATE
                ):
                    raise GenerationError(
                        "Rust Q8 nạp sai bộ chạy hoặc tần số lấy mẫu."
                    )
                loaded = True
                continue
            if loaded and event == "complete" and len(seconds) == len(batch):
                return seconds
            if (
                not loaded
                or event not in ("timing", "scene")
                or len(seconds) >= len(batch)
                or type(msg.get("index")) is not int
                or msg["index"] != len(seconds)
            ):
                raise GenerationError(
                    "Rust Q8 trả thiếu, thừa hoặc sai thứ tự đoạn đọc."
                )
            if event == "scene":
                duration = msg.get("seconds")
                if type(duration) not in (int, float) or not 0.1 <= duration <= 240:
                    raise GenerationError("Rust Q8 trả thời lượng không hợp lệ.")
                seconds.append(duration)
                ready(len(seconds) - 1)
                deadline = time.monotonic() + TIMEOUT

    def generate(self, request: TtsEngineRequest) -> TtsEngineResult:
        return self.generate_batch([request])[0]

    def generate_batch(self, requests, progress_callback=None, chunk_callback=None):
        if not requests:
            return []
        batches = plan_batches(requests, self.spec)
        cancel = requests[0].cancel_event
        results = []
        pieces = []
        with self._lock:
            for number, batch in enumerate(batches):
                with self._batch_directory(number) as directory:
                    check_cancel(cancel)
                    last = number == len(batches) - 1
                    next_index = len(requests) if last else batches[number + 1][0].index

                    indices = [scene.index for scene in batch] + [next_index]
                    ends = {
                        i: idx
                        for i, (idx, following) in enumerate(pairwise(indices))
                        if idx != following
                    }

                    def ready(i, ends=ends):
                        if progress_callback and i in ends:
                            progress_callback(ends[i] + 1, len(requests))

                    times = self._run(batch, directory, number, cancel, ready)
                    check_cancel(cancel)
                    for i, scene in enumerate(batch):
                        check_cancel(cancel)
                        path = directory / f"scene-{i}.wav"
                        pieces.append((scene.text, _read_wav(path, times[i])))
                        if i in ends:
                            audio = _join(pieces)
                            if chunk_callback:
                                if len(pieces) > 1:
                                    path = directory / f"joined-{scene.index}.wav"
                                    sf.write(path, audio, RATE, subtype="PCM_16")
                                chunk_callback(scene.index, path)
                            results.append(
                                TtsEngineResult(audio=audio, sample_rate=RATE)
                            )
                            pieces.clear()
                    check_cancel(cancel)
            if pieces or len(results) != len(requests):
                self.close()
                raise GenerationError("Rust Q8 không trả đủ đoạn đọc.")
            return results


def check_installation(spec, native: Path, model: Path):
    engine = VieneuRustEngine(spec, native=native, model=model)
    try:
        engine.generate(
            TtsEngineRequest(
                text="Xin chào. Hẹn gặp lại.",
                language="vi",
                reference_audio_path=None,
                reference_text=None,
                speaker_id=spec.default_voice_preset,
                speed=1.0,
                pitch_shift=0.0,
                runtime_target="cpu",
            )
        )
    finally:
        engine.close()

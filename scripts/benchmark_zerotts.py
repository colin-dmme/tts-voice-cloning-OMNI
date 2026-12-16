"""Offline ZeroTTS worker regression corpus. Use a separate output directory per run."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import numpy as np
import psutil
import soundfile as sf

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from omni_tts_core.model_registry import ModelRegistry
from omni_tts_core.worker_installation import worker_venv_python

TEXTS = (
    "Chào buổi sáng!",
    "Ông hỏi, ai đấy?",
    "Gia Cát Lượng.",
    "Ngày 2/9.",
    "Giá 25.000 đồng.",
    "Đúng 8 giờ.",
    "Mở YouTube nhé.",
    "Mưa, rồi tạnh.",
    "Đợi đã!",
    "Sáu chiếc lá.",
    "Tôi vẫn ở đây.",
    "Đi hay ở lại?",
)
MODELS = {
    "fp32": "zerotts_202m_official",
    "q8": "zerotts_202m_gguf_q8_0",
    "int8": "zerotts_202m_onnx_int8",
}


def measure(model: str, folder: Path, repeat: int, threads: int) -> None:
    spec = ModelRegistry().get(MODELS[model])
    worker = spec.runtime["worker_name"]
    python = worker_venv_python(worker)
    folder.mkdir(parents=True, exist_ok=False)
    env = dict(
        os.environ, PYTHONUTF8="1", HF_HUB_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1"
    )
    proc = subprocess.Popen(
        [
            str(python),
            "-B",
            str(ROOT / "engines" / worker / "synthesize.py"),
            "--serve",
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        env=env,
        text=True,
        encoding="utf-8",
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    peak = 0
    stop = threading.Event()

    def collect():
        nonlocal peak
        tree = psutil.Process(proc.pid)
        while not stop.wait(0.1):
            try:
                peak = max(
                    peak,
                    sum(
                        p.memory_info().rss
                        for p in [tree, *tree.children(recursive=True)]
                    ),
                )
            except psutil.Error:
                pass

    sampler = threading.Thread(target=collect, daemon=True)
    sampler.start()
    try:
        with (folder / "measures.jsonl").open("x", encoding="utf-8") as log:

            def read(voice: str, idx: int, phrase: str):
                path = folder / f"{voice}-{idx:02d}.wav"
                payload = {
                    "model_root": str(spec.local_path),
                    "runtime": spec.runtime,
                    "speaker_id": voice,
                    "language": "vi",
                    "options": {
                        "seed": 20261216 + repeat,
                        "intra_op_num_threads": threads,
                        "codec_intra_op_num_threads": threads,
                        "streaming_decoder": True,
                    },
                    "chunks": [{"text": phrase, "output_path": str(path)}],
                }
                start = time.perf_counter()
                proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
                proc.stdin.flush()
                response = json.loads(proc.stdout.readline())
                elapsed = time.perf_counter() - start
                if not response.get("ok"):
                    raise RuntimeError(response)
                pcm, hz = sf.read(path, dtype="int16")
                if hz != 48000 or pcm.ndim != 1 or not pcm.any():
                    raise ValueError(f"Invalid audio: {path}")
                record = {
                    "model": model,
                    "voice": voice,
                    "index": idx,
                    "text": phrase,
                    "seconds": elapsed,
                    "duration": len(pcm) / hz,
                    "rss_max": peak,
                    "saturated": int(
                        np.count_nonzero((pcm == -32768) | (pcm == 32767))
                    ),
                }
                print(json.dumps(record, ensure_ascii=False), file=log, flush=True)

            read("maichi", 0, "Xin chào các bạn.")
            for voice in spec.voice_presets:
                if voice in {"__unconditioned__", "maichi_20260915"}:
                    continue
                for idx, phrase in enumerate(TEXTS, 1):
                    read(voice, idx, phrase)
                print(model, repeat, voice, "done", flush=True)
    finally:
        stop.set()
        sampler.join()
        proc.stdin.close()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        proc.stdout.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument(
        "--models", nargs="+", choices=list(MODELS), default=list(MODELS)
    )
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--start", type=int, default=1)
    parser.add_argument("--threads", type=int, default=4)
    args = parser.parse_args()
    for i in range(args.start, args.start + args.rounds):
        offset = (i - 1) % len(args.models)
        for key in args.models[offset:] + args.models[:offset]:
            measure(key, args.output.resolve() / f"{key}-{i}", i, args.threads)

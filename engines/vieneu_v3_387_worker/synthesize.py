"""Use the existing JSON-lines protocol with a separate, pinned VieNeu SDK."""

from __future__ import annotations

import hashlib
import os
import runpy
from importlib.metadata import version
from importlib.resources import files
from pathlib import Path


def _factory(mode, *, codec_dir=None, **kwargs):
    from vieneu.v3turbo import V3TurboVieNeuTTS

    if mode != "v3turbo":
        raise ValueError("Worker này chỉ chạy VieNeu 3.8.7 Turbo.")
    if kwargs.get("device") == "cuda":
        return V3TurboVieNeuTTS(**kwargs)
    if not codec_dir or not kwargs.get("onnx_dir"):
        raise ValueError("Thiếu đường dẫn ONNX/codec cục bộ của VieNeu 3.8.7.")
    from vieneu._v3_turbo_engine import onnx_runtime_lite as runtime

    # 3.8.7 exposes codec_dir only on its inner engine. Scope the adapter to
    # construction in this single-request subprocess. Never edit site-packages.
    original = runtime.OnnxV3LiteEngine

    class LocalEngine(original):
        def __init__(self, *args, **options):
            super().__init__(*args, codec_dir=codec_dir, **options)

        def _load_denoiser(self):
            # The SDK normally allocates a denoising session even for presets.
            return None

        def prepare_reference(self, *args, **options):
            if options.get("denoise", True) and self.denoiser is None:
                self.denoiser = super()._load_denoiser()
                if self.denoiser is None:
                    raise RuntimeError("Không nạp được bộ khử nhiễu VieNeu 3.8.7.")
            return super().prepare_reference(*args, **options)

    runtime.OnnxV3LiteEngine = LocalEngine
    try:
        return V3TurboVieNeuTTS(**kwargs)
    finally:
        runtime.OnnxV3LiteEngine = original


if __name__ == "__main__":
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
    catalog = files("vieneu").joinpath("assets/voices_v3_turbo.json")
    if version("vieneu") != "3.8.7" or hashlib.sha256(
        catalog.read_bytes()
    ).hexdigest() != (
        "16c4fb501f6ce07a3a39f6a85cc745c76879c163f1470b7ef579ffac2cef8832"
    ):
        raise SystemExit("Sai phiên bản bộ giọng. Hãy cài lại worker VieNeu 3.8.7.")
    protocol = (
        Path(__file__).resolve().parents[1] / "vieneu_v3_worker" / "synthesize.py"
    )
    runpy.run_path(str(protocol))["main"](
        factory=_factory,
        worker_name="vieneu_v3_387_worker",
        worker_label="VieNeu v3.8.7",
    )

# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = ["onnx==1.21.0", "onnxruntime==1.30.0", "numpy==2.5.3"]
# ///
"""Build only the three CPU graphs. ModelStorage verifies all hashes before use.

Run with uv so installing the quantizer never changes a synthesis worker.
See https://github.com/zeroweight-ai/ZeroTTS/blob/main/tools/quantize_onnx_int8.py
"""

import logging
import sys
import tempfile
from pathlib import Path

import onnxruntime as ort
from onnxruntime.quantization import QuantType, quantize_dynamic


def convert(source: Path, target: Path) -> None:
    if source.resolve() == target.resolve():
        raise ValueError("Không được nén vào thư mục gốc.")
    logging.getLogger().setLevel(logging.ERROR)
    target.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target) as staging:
        for filename in (
            "text_encoder.onnx",
            "prefix_step.onnx",
            "local_frame_decode.onnx",
        ):
            output = target / filename
            if output.exists():
                raise FileExistsError(output)
            # Fold Identity nodes before quantization to expose all weight matrices.
            folded = Path(staging) / filename
            options = ort.SessionOptions()
            options.intra_op_num_threads = 4
            options.graph_optimization_level = (
                ort.GraphOptimizationLevel.ORT_ENABLE_BASIC
            )
            options.optimized_model_filepath = str(folded)
            ort.InferenceSession(
                str(source / filename), options, providers=["CPUExecutionProvider"]
            )
            quantize_dynamic(
                str(folded),
                str(output),
                weight_type=QuantType.QInt8,
                op_types_to_quantize=["MatMul"],
            )
            folded.unlink()


if __name__ == "__main__":
    convert(Path(sys.argv[1]), Path(sys.argv[2]))

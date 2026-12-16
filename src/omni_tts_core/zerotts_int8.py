"""Assemble a separate, reproducible CPU model without touching existing voices."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from urllib.request import urlopen

import soundfile as sf
from filelock import FileLock

from omni_tts_core.model_registry import ModelSpec
from omni_tts_core.paths import project_path
from omni_tts_core.worker_installation import (
    portable_python_path,
    worker_site_packages,
    worker_venv_python,
)
from omni_tts_shared.errors import ModelDownloadError

BASE = "zeroweight-ai/ZeroTTS"
BASE_REV = "8a0c3c29f6f047011f5cae02d0b14475a690be86"
VOICE_REV = "18d6681518a4becaed3c125ceb3c7db59905fe86"
ALT = "maichi_20260915"
HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _matches(path: Path, expected: str) -> bool:
    if not path.is_file():
        return False
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest() == expected


def _fetch(repo: str, revision: str, name: str, dest: Path) -> None:
    if os.environ.get("HF_HUB_OFFLINE", "").lower() in {"1", "true", "on", "yes"}:
        raise ModelDownloadError(
            f"Thiếu {name}. Hãy tải đủ gói trước khi chạy ngoại tuyến."
        )
    url = f"https://huggingface.co/{repo}/resolve/{revision}/{name}"
    with urlopen(url, timeout=90) as src, dest.open("wb") as out:
        shutil.copyfileobj(src, out)


def _check_audio(root: Path, scratch: Path) -> None:
    python = worker_venv_python("zerotts_worker")
    env = {**os.environ, "HF_HUB_OFFLINE": "1", "PYTHONUTF8": "1"}
    site = worker_site_packages("zerotts_worker")
    if not python.is_file() and site.is_dir():
        python = portable_python_path()
        env["PYTHONPATH"] = os.pathsep.join((str(site.parent), str(site)))
    if not python.is_file():
        raise ModelDownloadError("Hãy cài worker ZeroTTS ONNX trước khi tải bản INT8.")
    wav = scratch / "check.wav"
    request = scratch / "request.json"
    request.write_text(
        json.dumps(
            {
                "model_root": str(root),
                "speaker_id": ALT,
                "language": "vi",
                "options": {"seed": 19},
                "runtime": {"separate_sentences": True},
                "chunks": [{"text": "Xin chào. Hẹn gặp lại.", "output_path": str(wav)}],
            }
        ),
        encoding="utf-8",
    )
    subprocess.run(
        [
            str(python),
            str(project_path("engines/zerotts_worker/synthesize.py")),
            "--request",
            str(request),
        ],
        env=env,
        check=True,
        timeout=180,
        capture_output=True,
        creationflags=HIDDEN,
    )
    audio, hz = sf.read(wav, dtype="int16")
    if hz != 48000 or audio.ndim != 1 or not audio.any():
        raise ModelDownloadError("Kiểm tra WAV 48 kHz của ZeroTTS INT8 thất bại.")


def _build_graphs(base: Path, root: Path, hashes: dict) -> None:
    script = project_path("scripts/quantize_zerotts.py")
    uv = shutil.which("uv")
    if not uv or not script.is_file():
        return
    if not all(
        _matches(base / name, hashes["base"][name])
        for name in hashes["int8"]
        if name.endswith(".onnx")
    ):
        return
    # Never install ONNX tooling in the TTS environment. Fall back to pinned
    # prebuilt graphs if the isolated converter isn't cached on this PC.
    try:
        subprocess.run(
            [
                uv,
                "run",
                "--offline",
                "--no-project",
                str(script),
                str(base / "onnx"),
                str(root / "onnx"),
            ],
            check=True,
            timeout=240,
            capture_output=True,
            creationflags=HIDDEN,
        )
    except (OSError, subprocess.SubprocessError):
        return


def install_int8(spec: ModelSpec, base: Path, *, prepared: Path | None = None) -> None:
    """A prebuilt source tree can be supplied for verified offline setup."""
    target = spec.local_path
    hashes = json.loads(
        project_path("config/zerotts_int8.json").read_text(encoding="utf-8")
    )
    target.parent.mkdir(parents=True, exist_ok=True)
    with FileLock(str(target) + ".lock", timeout=600):
        if target.exists() and any(target.iterdir()):
            raise ModelDownloadError(
                "Thư mục INT8 đã tồn tại. Hãy kiểm tra gói trước khi cài lại."
            )
        if shutil.disk_usage(target.parent).free < 1100 * 1024**2:
            raise ModelDownloadError(
                "Cần ít nhất 1.100 MiB trống để chuẩn bị ZeroTTS INT8."
            )
        with tempfile.TemporaryDirectory(
            dir=target.parent, prefix=".zero-int8-"
        ) as temp:
            scratch = Path(temp)
            folder = scratch / "model"
            folder.mkdir()
            if prepared is None:
                _build_graphs(base, folder, hashes)
            for group, repo, rev in (
                ("base", BASE, BASE_REV),
                ("int8", spec.hf_repo, spec.runtime["hf_revision"]),
                (ALT, BASE, VOICE_REV),
            ):
                for name, digest in hashes[group].items():
                    if group == "base" and name in hashes["int8"]:
                        continue
                    rel = (
                        name.replace("voices/maichi/", f"voices/{ALT}/")
                        if group == ALT
                        else name
                    )
                    dest = folder / rel
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    if group == "base" and _matches(base / name, digest):
                        shutil.copyfile(base / name, dest)
                    elif prepared and _matches(prepared / rel, digest):
                        shutil.copyfile(prepared / rel, dest)
                    if not _matches(dest, digest):
                        _fetch(repo, rev, name, dest)
                        if not _matches(dest, digest):
                            raise ModelDownloadError(
                                f"Sai SHA-256 của {name}. Đã dừng cài đặt."
                            )
            index = folder / "voices" / "index.json"
            catalog = json.loads(index.read_text(encoding="utf-8"))
            old = next(v for v in catalog["voices"] if v["name"] == "maichi")
            catalog["voices"].append(
                {**old, "name": ALT, "display_name": "Mai Chi (09/2026)"}
            )
            index.write_text(
                json.dumps(catalog, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            for name in spec.runtime["required_files"]:
                if not (folder / name).is_file():
                    raise ModelDownloadError(f"Gói ZeroTTS INT8 thiếu {name}.")
            _check_audio(folder, scratch)
            if target.exists():
                target.rmdir()  # Only remove an empty placeholder.
            folder.rename(target)

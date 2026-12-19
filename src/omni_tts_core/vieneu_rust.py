"""Pinned native VieNeu runtime. Never install into a Python worker or change HF refs."""

from __future__ import annotations

import hashlib
import os
import platform
import shutil
import tempfile
import zipfile
from functools import lru_cache
from pathlib import Path
from urllib.request import urlopen

from filelock import FileLock

from omni_tts_core.paths import project_path
from omni_tts_core.storage_paths import hf_hub_cache_root
from omni_tts_shared.errors import ConfigError, ModelDownloadError

MODEL_ID = "vieneu_v3_turbo_rust_q8"
WORKER = "vieneu_rust_worker"
VERSION = "0.2.0"
REPO = "pnnbao-ump/VieNeu-TTS-v3-Turbo"
REVISION = "b5daee790bf7f94da74232259b4d8388dd2b80a7"
GGUF = "gguf/vieneu-v3-turbo-q8_0.gguf"
VOICES = "assets/voices_v3_turbo.json"
DICT = "models/sea_g2p.bin"
EXE = "vieneu.exe"
ARCHIVE = "vieneu-windows-x86_64.zip"
ZIP_URL = (
    f"https://github.com/vuisme/VieNeu-TTS-Rust/releases/download/v{VERSION}/{ARCHIVE}"
)
DICT_URL = "https://github.com/pnnbao97/sea-g2p/releases/download/v0.11.0/sea_g2p.bin"
MODEL_URL = f"https://huggingface.co/{REPO}/resolve/{REVISION}/{GGUF}"
# A new bundle gets its own folder and model ID. No floating versions.
SHA256 = {
    ARCHIVE: "5784f7d35395120001a0e685c6735746739de9e59c93bc614f9ed4e9aced4ae7",
    EXE: "694cf6d80e90a214e5d2d6f02e25b40a67ae36f29cafc91dd5d24c20ee024e4f",
    VOICES: "e1f13cd2c2e0d29fdab5e15bfd7a30f3d7b768e6132bb43dd2b853f8efefdce9",
    DICT: "4346e690d0711ebc5231e7a42c5c88aaf6e40377e894b4617c018fd81c6f4096",
    GGUF: "a60569e5d7dd6f24cbb7bb2e7c472bb988ad19563a4e78f0cc67cc53fd189bb4",
    "LICENSE": "1eb85fc97224598dad1852b5d6483bbcf0aa8608790dcc657a5a2a761ae9c8c6",
}
RUNTIME_FILES = (EXE, VOICES, DICT, "LICENSE")
BATCH_VERSION = "scene600-v1"
SEED = 42
MAX_TEMPERATURE = 1.5
MAX_TOP_K = 100
MAX_SCENES = 60
MAX_CHARS = 600
SAMPLING = {"maxChars": 180, "topP": 0.95, "repetitionPenalty": 1.2}


def native_dir() -> Path:
    return project_path(f"engines/{WORKER}/native/bin/{VERSION}")


def model_file() -> Path:
    return (
        hf_hub_cache_root()
        / ("models--" + REPO.replace("/", "--"))
        / "snapshots"
        / REVISION
        / GGUF
    )


def supported() -> bool:
    return os.name == "nt" and platform.machine().lower() in {"amd64", "x86_64"}


def _digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


@lru_cache(maxsize=32)
def _cached_digest(path: Path, size: int, modified: int, file_id: int) -> str:
    return _digest(path)


def matches(path: Path, name: str, *, fresh: bool = False) -> bool:
    try:
        stat = path.stat()
        digest = (
            _digest(path)
            if fresh
            else _cached_digest(path, stat.st_size, stat.st_mtime_ns, stat.st_ino)
        )
        return digest == SHA256[name]
    except OSError:
        return False


def runtime_ready() -> bool:
    return supported() and all(
        matches(native_dir() / name, name) for name in RUNTIME_FILES
    )


def model_ready() -> bool:
    # Rust loads this second catalog after the configured one, replacing presets.
    return (
        matches(model_file(), GGUF)
        and not model_file().with_name("voices_v3_turbo.json").exists()
    )


def verify(native: Path, model: Path) -> None:
    if not supported():
        raise ConfigError("VieNeu Rust Q8 chỉ hỗ trợ Windows x64.")
    for name in (*RUNTIME_FILES, GGUF):
        path = model if name == GGUF else native / name
        if not matches(path, name, fresh=True):
            raise ConfigError(
                f"VieNeu Rust Q8 thiếu hoặc sai SHA-256 của {name}. Hãy khôi phục đúng phiên bản."
            )
    if model.with_name("voices_v3_turbo.json").exists():
        raise ConfigError("Thư mục GGUF có bộ giọng phụ có thể ghi đè giọng Rust Q8.")


def voice_identity(spec, voice: str, settings) -> dict:
    verify(native_dir(), model_file())
    return {
        "model": spec.model_id,
        "voice": voice,
        "worker": WORKER,
        "version": VERSION,
        "revision": REVISION,
        "sha256": SHA256[VOICES],
        "gguf": SHA256[GGUF],
        "exe": SHA256[EXE],
        "dictionary": SHA256[DICT],
        "batch_version": BATCH_VERSION,
        "seed": SEED,
        "max_scenes": MAX_SCENES,
        "max_chars": MAX_CHARS,
        "sampling": {
            **SAMPLING,
            "temperature": settings.temperature
            if settings.temperature is not None
            else spec.runtime["temperature"],
            "topK": settings.top_k
            if settings.top_k is not None
            else spec.runtime["top_k"],
            "repetitionWindow": spec.runtime["repetition_window"],
            "threads": spec.runtime["threads"],
        },
    }


def _fetch(url: str, dest: Path, name: str, source: Path | None) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if source is not None:
        shutil.copyfile(source, dest)
    else:
        if os.environ.get("HF_HUB_OFFLINE", "").lower() in {"1", "true", "yes", "on"}:
            raise ModelDownloadError(f"Thiếu {name} khi chạy ngoại tuyến.")
        with urlopen(url, timeout=120) as response, dest.open("wb") as out:
            shutil.copyfileobj(response, out)
    if not matches(dest, name, fresh=True):
        raise ModelDownloadError(f"Sai SHA-256 của {name}. Đã dừng cài đặt.")


def _check_space(parent: Path, mib: int) -> None:
    if shutil.disk_usage(parent).free < mib * 1024**2:
        raise ModelDownloadError(
            f"Cần ít nhất {mib} MiB trống tại {parent} để cài VieNeu Rust Q8."
        )


def _stage_runtime(stage: Path, prepared: Path | None) -> None:
    archive = stage.parent / ARCHIVE
    _fetch(ZIP_URL, archive, ARCHIVE, prepared / ARCHIVE if prepared else None)
    with zipfile.ZipFile(archive) as bundle:
        # Extract only pinned files. Candle Q8 does not need the ORT DLLs.
        for name in (EXE, VOICES, "LICENSE"):
            dest = stage / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            with bundle.open(name) as inp, dest.open("wb") as out:
                shutil.copyfileobj(inp, out)
            if not matches(dest, name, fresh=True):
                raise ModelDownloadError(
                    f"Sai SHA-256 của {name} trong bản phát hành Rust."
                )
    _fetch(DICT_URL, stage / DICT, DICT, prepared / DICT if prepared else None)


def install(spec, *, worker_only: bool = False, prepared: Path | None = None) -> None:
    """Install using official downloads or verified files in an offline bundle."""
    from omni_tts_core.engines.vieneu_rust_engine import check_installation

    if not supported():
        raise ModelDownloadError("VieNeu Rust Q8 chỉ hỗ trợ Windows x64.")
    target, gguf = native_dir(), model_file()
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with (
            FileLock(str(target) + ".lock", timeout=600),
            tempfile.TemporaryDirectory(dir=target.parent, prefix=".rust-") as scratch,
        ):
            native = target
            if not runtime_ready():
                if target.exists() and any(target.iterdir()):
                    raise ModelDownloadError(
                        f"Gói Rust hiện có sai phiên bản. Hãy kiểm tra {target}."
                    )
                _check_space(target.parent, 120)
                native = Path(scratch) / "runtime"
                _stage_runtime(native, prepared)
            if not worker_only:
                gguf.parent.mkdir(parents=True, exist_ok=True)
                with tempfile.TemporaryDirectory(
                    dir=gguf.parent, prefix=".q8-"
                ) as folder:
                    candidate = gguf
                    if not model_ready():
                        if (
                            gguf.exists()
                            or gguf.is_symlink()
                            or gguf.with_name("voices_v3_turbo.json").exists()
                        ):
                            raise ModelDownloadError(
                                f"Dữ liệu GGUF không khớp. Hãy kiểm tra {gguf.parent}."
                            )
                        _check_space(gguf.parent, 210)
                        candidate = Path(folder) / gguf.name
                        _fetch(
                            MODEL_URL,
                            candidate,
                            GGUF,
                            prepared / GGUF if prepared else None,
                        )
                    check_installation(spec, native, candidate)
                    if candidate != gguf:
                        candidate.rename(gguf)
            if native != target:
                if target.exists():
                    target.rmdir()  # empty placeholder only
                native.rename(target)
    except ModelDownloadError:
        raise
    except Exception as exc:
        raise ModelDownloadError(
            f"Không thể cài VieNeu Rust Q8 ({type(exc).__name__}). Kiểm tra tệp và kết nối."
        ) from exc

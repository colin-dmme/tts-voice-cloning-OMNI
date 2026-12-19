from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

from omni_tts_core import vieneu_rust
from omni_tts_core.paths import PROJECT_ROOT, project_path

if TYPE_CHECKING:
    from omni_tts_core.model_registry import ModelSpec


PROVIDER_WORKERS = {
    "vieneu": "vieneu_worker",
    "qwen": "qwen_worker",
    "valtec": "valtec_worker",
    "f5tts": "f5_worker",
    "chatterbox": "chatterbox_worker",
    "piper": "piper_worker",
    "kokoro_onnx": "kokoro_worker",
    "supertonic": "supertonic_worker",
    "zerotts": "zerotts_worker",
}

PROVIDER_LABELS = {
    "omnivoice": "OmniVoice",
    "vieneu": "VieNeu",
    "qwen": "Qwen",
    "valtec": "Valtec",
    "f5tts": "F5-TTS",
    "chatterbox": "Chatterbox",
    "piper": "Piper ONNX",
    "kokoro_onnx": "Kokoro ONNX",
    "supertonic": "Supertonic 3",
    "zerotts": "ZeroTTS",
}

# Providers that ship a CUDA installer script. Keep in sync with the script maps
# inside gpu_installer_for_provider().
GPU_INSTALL_PROVIDERS = frozenset({"omnivoice", "vieneu", "qwen", "f5tts", "chatterbox"})

_WINDOWS_BASE_INSTALLERS = {
    "omnivoice": "install_tts_deps.bat",
    "vieneu": "install_vieneu_worker.bat",
    "qwen": "install_qwen_worker.bat",
    "valtec": "install_valtec_worker.bat",
    "f5tts": "install_f5_worker.bat",
    "chatterbox": "install_chatterbox_worker.bat",
    "piper": "install_piper_worker.bat",
    "kokoro_onnx": "install_kokoro_worker.bat",
    "supertonic": "install_supertonic_worker.bat",
    "zerotts": "install_zerotts_worker.bat",
}

_LINUX_BASE_INSTALLERS = {
    "omnivoice": "scripts/install_tts_deps_linux.sh",
    "vieneu": "scripts/install_vieneu_worker_linux.sh",
    "qwen": "scripts/install_qwen_worker_linux.sh",
    "f5tts": "scripts/install_f5_worker_linux.sh",
    "chatterbox": "scripts/install_chatterbox_worker_linux.sh",
    "kokoro_onnx": "scripts/install_kokoro_worker_linux.sh",
    "supertonic": "scripts/install_supertonic_worker_linux.sh",
    "zerotts": "scripts/install_zerotts_worker_linux.sh",
}


def worker_venv_path(worker_name: str) -> Path:
    return project_path(f"engines/{worker_name}/.venv")


def worker_venv_python(worker_name: str) -> Path:
    venv = worker_venv_path(worker_name)
    windows_python = venv / "Scripts" / "python.exe"
    if windows_python.exists():
        return windows_python
    return venv / "bin" / "python"


def worker_site_packages(worker_name: str) -> Path:
    return project_path(f"engines/{worker_name}/site-packages")


def portable_python_path() -> Path:
    windows_python = project_path("runtime/python/python.exe")
    if windows_python.exists():
        return windows_python
    return project_path("runtime/python/bin/python")


def is_worker_installed(worker_name: str) -> bool:
    if worker_name == vieneu_rust.WORKER:
        return vieneu_rust.runtime_ready()
    if worker_venv_python(worker_name).exists():
        return _worker_artifacts_ready(worker_name)
    site_packages = worker_site_packages(worker_name)
    return (
        portable_python_path().exists()
        and site_packages.exists()
        and any(site_packages.iterdir())
        and _worker_artifacts_ready(worker_name)
    )


def _worker_artifacts_ready(worker_name: str) -> bool:
    if worker_name != "zerotts_gguf_worker":
        return True
    executable = (
        "omni-zerotts-gguf-server.exe"
        if os.name == "nt"
        else "omni-zerotts-gguf-server"
    )
    return project_path(
        f"engines/{worker_name}/native/bin/{executable}"
    ).is_file()


def worker_install_path(worker_name: str) -> Path:
    if worker_name == vieneu_rust.WORKER:
        return vieneu_rust.native_dir()
    if worker_venv_python(worker_name).exists():
        return worker_venv_path(worker_name)
    site_packages = worker_site_packages(worker_name)
    if site_packages.exists():
        return site_packages
    return worker_venv_path(worker_name)


def install_worker(worker_name: str) -> None:
    """Chạy uv sync để cài môi trường Python cho worker."""
    worker_dir = project_path(f"engines/{worker_name}")
    result = subprocess.run(
        ["uv", "sync", "--inexact"],
        cwd=str(worker_dir),
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        raise RuntimeError(f"Cài {worker_name} thất bại:\n{detail}")


def provider_label(provider: str) -> str:
    return PROVIDER_LABELS.get(provider, provider)


def worker_for_provider(provider: str) -> str | None:
    return PROVIDER_WORKERS.get(provider)


def worker_for_spec(spec: "ModelSpec") -> str | None:
    """Resolve an isolated worker for one model, with provider fallback.

    Newer model families can move to a dedicated runtime without changing the
    public provider id or disturbing older models from the same provider.
    """
    runtime = getattr(spec, "runtime", {}) or {}
    configured = str(runtime.get("worker_name") or "").strip()
    return configured or worker_for_provider(spec.provider)


def worker_label_for_spec(spec: "ModelSpec") -> str:
    runtime = getattr(spec, "runtime", {}) or {}
    configured = str(runtime.get("worker_label") or "").strip()
    if configured:
        return configured
    if spec.provider == "vieneu":
        mode = str(runtime.get("vieneu_mode") or "").lower()
        return "VieNeu v3" if mode == "v3turbo" else "VieNeu v2"
    return provider_label(spec.provider)


def provider_worker_installed(provider: str) -> bool | None:
    worker_name = worker_for_provider(provider)
    if not worker_name:
        return None
    return is_worker_installed(worker_name)


def base_installer_for_provider(provider: str) -> Path | None:
    script = (_WINDOWS_BASE_INSTALLERS if os.name == "nt" else _LINUX_BASE_INSTALLERS).get(provider)
    if not script:
        return None
    return PROJECT_ROOT / script


def base_installer_for_spec(spec: "ModelSpec") -> Path | None:
    key = "base_installer_windows" if os.name == "nt" else "base_installer_linux"
    script = str((getattr(spec, "runtime", {}) or {}).get(key) or "").strip()
    if script:
        return PROJECT_ROOT / script
    if worker_for_spec(spec) != worker_for_provider(spec.provider):
        return None
    return base_installer_for_provider(spec.provider)


def install_base_runtime(provider: str) -> str:
    script = base_installer_for_provider(provider)
    if script is not None and script.exists():
        _run_installer_script(script, f"Cài môi trường {provider_label(provider)}")
        return f"Đã chạy xong {script.name}."
    worker_name = worker_for_provider(provider)
    if worker_name:
        install_worker(worker_name)
        return f"Đã cài worker {worker_name}."
    raise RuntimeError(f"Provider {provider} chưa có tác vụ cài môi trường tự động.")


def install_base_runtime_for_spec(spec: "ModelSpec") -> str:
    if spec.model_id == vieneu_rust.MODEL_ID:
        vieneu_rust.install(spec, worker_only=True)
        return "Đã kiểm tra và cài bộ chạy VieNeu Rust Q8 cho Windows x64."
    script = base_installer_for_spec(spec)
    label = worker_label_for_spec(spec)
    if script is not None and script.exists():
        _run_installer_script(script, f"Cài môi trường {label}")
        return f"Đã cài môi trường {label} bằng {script.name}."
    worker_name = worker_for_spec(spec)
    if worker_name:
        install_worker(worker_name)
        return f"Đã cài worker {label} ({worker_name})."
    raise RuntimeError(f"Model {spec.display_name} chưa có tác vụ cài môi trường tự động.")


def provider_supports_gpu_install(provider: str) -> bool:
    """Cheap check used to enable/disable the 'Cài GPU/CUDA' action."""
    return provider in GPU_INSTALL_PROVIDERS


def provider_supports_base_install(provider: str) -> bool:
    """True when 'Cài worker/môi trường' has something to run for this provider."""
    installers = _WINDOWS_BASE_INSTALLERS if os.name == "nt" else _LINUX_BASE_INSTALLERS
    return provider in installers or worker_for_provider(provider) is not None


def gpu_installer_for_provider(provider: str) -> Path | None:
    # Checked first so callers never pay for the Blackwell probe on providers
    # (Piper, Valtec) that have no GPU installer at all.
    if not provider_supports_gpu_install(provider):
        return None
    if os.name == "nt":
        blackwell = _host_gpu_is_blackwell()
        script = {
            "omnivoice": "install_tts_deps_cuda128.bat" if blackwell else "install_tts_deps_cuda126.bat",
            "vieneu": "install_vieneu_worker_cuda.bat",
            "qwen": "install_qwen_worker_blackwell.bat" if blackwell else "install_qwen_worker.bat",
            "f5tts": "install_f5_worker_cuda.bat",
            "chatterbox": "install_chatterbox_worker_cuda.bat",
        }.get(provider)
    else:
        script = {
            "omnivoice": "scripts/install_tts_deps_cuda_linux.sh",
            "vieneu": "scripts/install_vieneu_worker_cuda_linux.sh",
            "qwen": "scripts/install_qwen_worker_cuda_linux.sh",
            "f5tts": "scripts/install_f5_worker_cuda_linux.sh",
            "chatterbox": "scripts/install_chatterbox_worker_cuda_linux.sh",
        }.get(provider)
    if not script:
        return None
    return PROJECT_ROOT / script


def gpu_installer_for_spec(spec: "ModelSpec") -> Path | None:
    key = "gpu_installer_windows" if os.name == "nt" else "gpu_installer_linux"
    script = str((getattr(spec, "runtime", {}) or {}).get(key) or "").strip()
    if script:
        return PROJECT_ROOT / script
    if worker_for_spec(spec) != worker_for_provider(spec.provider):
        return None
    return gpu_installer_for_provider(spec.provider)


def _host_gpu_is_blackwell() -> bool:
    try:
        result = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=name,compute_cap",
                "--format=csv,noheader",
            ],
            capture_output=True,
            text=True,
            timeout=10,
        )
    except Exception:
        return False
    if result.returncode != 0:
        return False
    text = (result.stdout or "").lower()
    return "rtx 50" in text or "5090" in text or "5080" in text or "12.0" in text


def install_gpu_acceleration(provider: str) -> str:
    script = gpu_installer_for_provider(provider)
    if script is None:
        raise RuntimeError(f"Provider {provider} chưa có script cài GPU tự động.")
    if not script.exists():
        raise RuntimeError(f"Không tìm thấy script cài GPU: {script.name}")
    _run_installer_script(script, f"Cài GPU cho {provider_label(provider)}")
    return f"Đã chạy xong {script.name}."


def install_gpu_acceleration_for_spec(spec: "ModelSpec") -> str:
    script = gpu_installer_for_spec(spec)
    label = worker_label_for_spec(spec)
    if script is None:
        raise RuntimeError(f"{label} chưa có script cài GPU tự động.")
    if not script.exists():
        raise RuntimeError(f"Không tìm thấy script cài GPU cho {label}: {script.name}")
    _run_installer_script(script, f"Cài GPU cho {label}")
    return f"Đã cài GPU cho {label} bằng {script.name}."


def host_gpu_summary() -> str:
    if not shutil.which("nvidia-smi"):
        return "Không thấy nvidia-smi; máy có thể chỉ dùng CPU hoặc driver NVIDIA chưa sẵn sàng."
    try:
        result = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=name,memory.total,compute_cap",
                "--format=csv,noheader",
            ],
            capture_output=True,
            text=True,
            timeout=10,
        )
    except Exception as exc:
        return f"Không kiểm tra được NVIDIA GPU: {exc}"
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        return f"nvidia-smi không chạy được: {detail}"
    lines = [line.strip() for line in (result.stdout or "").splitlines() if line.strip()]
    return "; ".join(lines) if lines else "Không thấy NVIDIA GPU trong nvidia-smi."


def _run_installer_script(script: Path, action_label: str) -> None:
    command = ["cmd", "/c", str(script)] if os.name == "nt" else ["bash", str(script)]
    result = subprocess.run(
        command,
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        raise RuntimeError(f"{action_label} thất bại:\n{detail}")

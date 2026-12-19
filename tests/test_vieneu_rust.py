"""Offline contract tests. No real downloads, native executable or user projects needed."""

import json
from dataclasses import replace
from pathlib import Path
from threading import Event
from types import SimpleNamespace

import numpy as np
import pytest
import soundfile as sf

from omni_tts_core import vieneu_rust as rust
from omni_tts_core.engines import vieneu_rust_engine as engine
from omni_tts_core.engines.base import TtsEngineRequest
from omni_tts_core.file_runs import _matches_inputs, input_identity
from omni_tts_core.model_registry import ModelRegistry
from omni_tts_core.model_storage import ModelStorage
from omni_tts_core.provider_registry import provider_descriptor
from omni_tts_core.runtime_devices import RuntimeDeviceDetector, supports_remote_cpu
from omni_tts_core.runtime_status import RuntimeStatusService
from omni_tts_core.service import TtsService, _validate_request_for_model
from omni_tts_core.ui_presenters.model_actions import INSTALL_GPU, build_action_policy
from omni_tts_core.ui_presenters.settings_state import GenerationSettings
from omni_tts_shared.errors import (
    ConfigError,
    GenerationCancelled,
    GenerationError,
    ModelDownloadError,
    OmniTtsError,
)

OLD = ("vieneu_v3_turbo", "vieneu_v3_turbo_387")
REQ = TtsEngineRequest("Mưa rơi.", "vi", None, None, "Hải Đăng", 1.0, 0.0)


@pytest.fixture(scope="module")
def registry():
    return ModelRegistry(extra_config_paths=())


@pytest.fixture(scope="module")
def spec(registry):
    return registry.get(rust.MODEL_ID)


def test_presets_routing_and_device_are_separate(spec, registry, monkeypatch):
    assert not spec.required and not supports_remote_cpu(spec)
    assert len(spec.voice_presets) == 25
    assert set(spec.voice_presets) == set(registry.get(OLD[1]).voice_presets)
    assert "Rust" in spec.voice_presets["Ngọc Huyền"]
    assert not spec.runtime.get("voice_aliases")
    factory = provider_descriptor("vieneu").engine_factory
    assert [
        type(factory(registry.get(k), None)).__name__ for k in (*OLD, spec.model_id)
    ] == ["VieneuRoutingEngine", "VieneuSubprocessEngine", "VieneuRustEngine"]
    monkeypatch.setattr(rust, "runtime_ready", lambda: True)
    monkeypatch.setattr(rust, "model_ready", lambda: True)
    assert RuntimeDeviceDetector().info_for_spec(spec).device_label == "CPU / Candle Q8"
    runtime = RuntimeStatusService(registry).status_for(spec.model_id)
    assert not runtime.gpu_available and runtime.device_name == "CPU / Candle Q8"
    storage = ModelStorage(registry)
    status = storage.status_for(spec)
    assert status.installed and not build_action_policy([status]).state(INSTALL_GPU)
    legacy = status.model_copy(
        update={"worker_name": "vieneu_v3_387_worker", "model_id": OLD[1]}
    )
    assert build_action_policy([status, legacy]).state(INSTALL_GPU).targets == (OLD[1],)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"runtime_target": "remote"},
        {"runtime_target": "cuda"},
        {"language": "en"},
        {"speaker_id": "không tồn tại"},
        {"temperature": 1.51},
        {"top_k": 101},
        {"reference_audio_path": Path("a.wav")},
        {"instruct": "đọc chậm"},
        {"pitch_shift": 1},
        {"speed": 1.1},
        {"emotion": "sad"},
        {"text": "[thở dài]"},
        {"text": "Xin [cười] chào."},
        {"text": " "},
        {"text": "v" * 601},
    ],
)
def test_reject_before_start(spec, kwargs, monkeypatch):
    runner = engine.VieneuRustEngine(spec)
    monkeypatch.setattr(
        runner, "_start", lambda: pytest.fail("started before preflight")
    )
    with pytest.raises(ConfigError):
        runner.generate_batch([REQ] * 60 + [replace(REQ, **kwargs)])


def test_service_guard_before_normalization_and_no_shared_tokenizer(
    spec, registry, monkeypatch
):
    settings = GenerationSettings(model_id=spec.model_id, speaker_id=REQ.speaker_id)
    with pytest.raises(ConfigError, match="cảm xúc"):
        _validate_request_for_model(settings.to_request("Xin chào [cười]."), spec)
    service = TtsService(registry=registry)
    monkeypatch.setattr(service.storage, "is_installed", lambda _: True)
    monkeypatch.setattr(
        service, "missing_required_models", lambda: pytest.fail("shared tokenizer")
    )
    service._ensure_request_can_generate(settings.to_request("Chào bạn."), spec)


@pytest.mark.parametrize(
    ("count", "sizes"), [(1, [1]), (60, [60]), (61, [60, 1]), (121, [60, 60, 1])]
)
def test_batch_limits(spec, count, sizes):
    assert [len(b) for b in engine.plan_batches([REQ] * count, spec)] == sizes


def test_voices_settings_and_boundaries(spec):
    reqs = [
        replace(REQ, text="a" * 599),
        replace(REQ, text="b" * 600),
        replace(REQ, text=("a " * 300) + "b"),
        replace(REQ, speaker_id="Quỳnh Anh"),
        replace(REQ, temperature=1.5, top_k=100),
        replace(REQ, temperature=0.1, top_k=1),
    ]
    batches = engine.plan_batches(reqs, spec)
    assert [len(b) for b in batches] == [4, 1, 1, 1]
    assert [s.index for b in batches for s in b] == [0, 1, 2, 2, 3, 4, 5]
    assert " ".join(s.text for s in batches[0][2:]) == reqs[2].text
    assert max(len(s.text) for b in batches for s in b) == 600


def fake_worker(spec, monkeypatch, problem="", now=None):
    runner = engine.VieneuRustEngine(spec)
    packets = []
    closed = []

    def write(line):
        assert len(line) <= 256000 and line.endswith(b"\n")
        p = json.loads(line)
        packets.append(p)
        directory = Path(p["directory"])

        def emit(event, **data):
            runner._events.put(
                json.dumps({"id": p["id"], "event": event, **data}).encode()
            )

        if problem == "timeout":
            return
        if problem == "crash":
            runner._events.put(None)
            return
        if problem == "malformed":
            runner._events.put(b"garbage")
            return
        if problem == "wrong-id":
            emit("loading", id="old-job")
            return
        if len(packets) == 1:
            emit("loading")
        emit(
            "loaded",
            backend="ONNX" if problem == "backend" else "Candle / CPU / Q8_0 (GGUF)",
            sampleRate=24000 if problem == "rate" else 48000,
        )
        for i, _scene in enumerate(p["scenes"]):
            if problem == "partial" and i == 1:
                emit("error", message="job truncated")
                return
            if problem == "early":
                break
            if problem != "missing":
                audio = np.full(
                    9600, 0 if problem == "silent" else 0.1, dtype=np.float32
                )
                if problem == "stereo":
                    audio = np.column_stack([audio, audio])
                sf.write(
                    directory / f"scene-{i}.wav",
                    audio,
                    24000 if problem == "wrong-wave" else 48000,
                )
            emit("timing", index=i)
            emit(
                "scene",
                index=i + 1 if problem == "order" else i,
                seconds=0.5 if problem == "length" else 0.2,
            )
            if problem == "duplicate":
                emit("scene", index=i, seconds=0.2)
        emit("complete")

    proc = SimpleNamespace(stdin=SimpleNamespace(write=write, flush=lambda: None))
    monkeypatch.setattr(runner, "_start", lambda: proc)
    monkeypatch.setattr(runner, "close", lambda: closed.append(True))
    if now is not None:
        monkeypatch.setattr(engine, "time", SimpleNamespace(monotonic=lambda: now[0]))
    return runner, packets, closed


@pytest.mark.parametrize(
    "problem",
    [
        "wrong-id",
        "malformed",
        "crash",
        "backend",
        "rate",
        "partial",
        "early",
        "missing",
        "order",
        "silent",
        "wrong-wave",
        "length",
        "duplicate",
        "stereo",
        "timeout",
    ],
)
def test_broken_response_cannot_publish_partial_batch(spec, monkeypatch, problem):
    if problem == "timeout":
        monkeypatch.setattr(engine, "TIMEOUT", 0)
    runner, packets, closed = fake_worker(spec, monkeypatch, problem)
    with pytest.raises(GenerationError):
        runner.generate_batch(
            [REQ, REQ], chunk_callback=lambda *_: pytest.fail("premature WAV")
        )
    assert closed and not Path(packets[0]["directory"]).exists()


def test_cross_batch_long_paragraph_and_renewed_deadline(spec, monkeypatch, tmp_path):
    now = [0]
    runner, packets, closed = fake_worker(spec, monkeypatch, now=now)
    progress, saved = [], []
    long = replace(REQ, text="Trời đã sáng. " * 50)

    def tick(n, total):
        progress.append((n, total))
        now[0] += 10

    def publish(i, path):
        assert path.is_file()
        saved.append((i, sf.info(path).frames))

    monkeypatch.setattr(engine.tempfile, "tempdir", str(tmp_path / "Thư mục thử"))
    (tmp_path / "Thư mục thử").mkdir()
    result = runner.generate_batch([REQ] * 59 + [long] + [REQ] * 61, tick, publish)
    assert len(result) == 121 and [i for i, _ in saved] == list(range(121))
    assert progress == [(i + 1, 121) for i in range(121)]
    assert saved[59][1] == len(result[59].audio) == 2 * 9600 + 24000
    assert [len(p["scenes"]) for p in packets] == [60, 60, 2]
    assert [p["options"]["seed"] for p in packets] == [42, 43, 44]
    assert len({p["directory"] for p in packets}) == 3
    assert not any(Path(p["directory"]).exists() for p in packets)
    assert not closed


def test_cancel_between_scenes(spec, monkeypatch):
    runner, packets, closed = fake_worker(spec, monkeypatch)
    cancel = Event()
    with pytest.raises(GenerationCancelled):
        runner.generate_batch(
            [replace(REQ, cancel_event=cancel)] * 2, lambda *_: cancel.set()
        )
    assert closed and not Path(packets[0]["directory"]).exists()


def test_memory_failure_has_recovery_message_and_no_fallback(spec, monkeypatch):
    runner, packets, closed = fake_worker(spec, monkeypatch, "crash")
    runner._stderr.append("memory allocation of 2506752 bytes failed")
    with pytest.raises(GenerationError, match="không cấp đủ bộ nhớ"):
        runner.generate_batch([REQ] * 61)
    assert closed and len(packets) == 1 and not Path(packets[0]["directory"]).exists()


def test_restore_pins_assets_and_parameters(spec, tmp_path, monkeypatch):
    source = tmp_path / "chương.txt"
    source.write_text(REQ.text, encoding="utf8")
    settings = GenerationSettings(
        model_id=spec.model_id, speaker_id="Ngọc Huyền", top_k=41
    )
    monkeypatch.setattr(rust, "verify", lambda *_: None)
    saved = input_identity(source, settings)
    assert saved["fixed_voice"]["sampling"]["topK"] == 41
    assert _matches_inputs(saved, source, settings)
    with pytest.raises(OmniTtsError, match="thiếu mã"):
        _matches_inputs({"files": saved["files"]}, source, settings)
    with pytest.raises(OmniTtsError):
        _matches_inputs(saved, source, replace(settings, top_k=33))
    monkeypatch.setitem(rust.SHA256, rust.VOICES, "bad")
    with pytest.raises(OmniTtsError):
        _matches_inputs(saved, source, settings)


def test_manifest_tracks_split_and_mixed_voice(spec, monkeypatch):
    monkeypatch.setattr(rust, "verify", lambda *_: None)
    manifest = engine.batch_manifest(
        [REQ] * 59
        + [replace(REQ, text="Mưa rơi. " * 80), replace(REQ, speaker_id="Quỳnh Anh")],
        spec,
    )
    first, second, third = manifest["batches"]
    assert [b["seed"] for b in manifest["batches"]] == [42, 43, 44]
    assert first["scenes"][-1]["chunk"] == second["scenes"][0]["chunk"] == 59
    assert third["scenes"][0]["chunk"] == 60 and third["voice"] == "Quỳnh Anh"
    assert manifest["identity"]["gguf"] == rust.SHA256[rust.GGUF]


def test_reject_sibling_voice_catalog(spec, tmp_path, monkeypatch):
    monkeypatch.setattr(rust, "supported", lambda: True)
    monkeypatch.setattr(rust, "matches", lambda *args, **kwargs: True)
    monkeypatch.setattr(rust, "model_file", lambda: tmp_path / "weights.gguf")
    (tmp_path / "voices_v3_turbo.json").write_bytes(b"{}")
    assert not rust.model_ready()
    with pytest.raises(ConfigError, match="ghi đè"):
        rust.verify(tmp_path, rust.model_file())


def test_invalid_archive_rejected_without_network(spec, tmp_path, monkeypatch):
    monkeypatch.setattr(rust, "supported", lambda: True)
    monkeypatch.setattr(rust, "native_dir", lambda: tmp_path / "bundle")
    monkeypatch.setattr(rust, "model_file", lambda: tmp_path / "weights" / "model.gguf")
    monkeypatch.setattr(rust, "urlopen", lambda *_: pytest.fail("download"))
    (tmp_path / rust.ARCHIVE).write_bytes(b"not trusted")
    with pytest.raises(ModelDownloadError, match="SHA-256"):
        rust.install(spec, prepared=tmp_path)
    assert not rust.native_dir().exists() and not rust.model_file().exists()


def test_remove_only_own_weight(registry, tmp_path, monkeypatch):
    monkeypatch.setenv("COLIN_TTS_HF_CACHE_ROOT", str(tmp_path))
    monkeypatch.setattr(rust, "runtime_ready", lambda: True)
    path = rust.model_file()
    assert path.is_relative_to(tmp_path)
    path.parent.mkdir(parents=True)
    path.write_bytes(b"q8")
    old = path.parents[2] / "previous" / "model.onnx"
    old.parent.mkdir()
    old.write_bytes(b"previous")
    status = ModelStorage(registry).remove(rust.MODEL_ID)
    assert not status.installed and not path.exists()
    assert old.read_bytes() == b"previous"
    assert next((tmp_path / ".trash").iterdir()).read_bytes() == b"q8"

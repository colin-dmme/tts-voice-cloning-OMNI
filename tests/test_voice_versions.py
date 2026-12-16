"""Local version isolation, installer integrity and preview selection contracts."""

import hashlib
import json
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest
import soundfile as sf

from omni_tts_core import zerotts_int8
from omni_tts_core.fixed_voices import fixed_voice_info, matches_voice, preview_path
from omni_tts_core.model_registry import ModelRegistry
from omni_tts_core.provider_options import normalize_provider_options
from omni_tts_core.provider_registry import provider_descriptor
from omni_tts_core.runtime_devices import supports_remote_cpu
from omni_tts_core.service import _check_local_voice_space, _validate_request_for_model
from omni_tts_core.worker_installation import base_installer_for_spec, worker_for_spec
from omni_tts_shared.errors import ConfigError, ModelDownloadError, OmniTtsError
from omni_tts_shared.schemas import GenerateSpeechRequest

INT8 = "zerotts_202m_onnx_int8"
OLD = "zerotts_202m_official"
TURBO = "vieneu_v3_turbo"
NEW = "vieneu_v3_turbo_387"


@pytest.fixture(scope="module")
def registry():
    return ModelRegistry()


def test_int8_is_a_separate_local_option(registry):
    old, new = registry.get(OLD), registry.get(INT8)
    assert old.default_voice_preset == new.default_voice_preset == "maichi"
    assert len(old.voice_presets) == 9
    assert new.voice_presets.keys() - old.voice_presets.keys() == {zerotts_int8.ALT}
    assert old.voice_presets.items() <= new.voice_presets.items()
    assert old.local_path != new.local_path
    assert worker_for_spec(new) == "zerotts_worker"
    assert len(normalize_provider_options(provider_descriptor(new.provider), {})) == 22
    assert not supports_remote_cpu(new)
    request = GenerateSpeechRequest(
        model_id=INT8,
        speaker_id=zerotts_int8.ALT,
        language="vi",
        text="Chào bạn.",
        runtime_target="cpu",
        voice_source_mode="fixed",
    )
    _validate_request_for_model(request, new)
    with pytest.raises(ConfigError, match="CPU"):
        _validate_request_for_model(
            request.model_copy(update={"runtime_target": "cuda"}), new
        )
    with pytest.raises(ConfigError):
        _validate_request_for_model(request.model_copy(update={"model_id": OLD}), old)


def test_vieneu_aliases_are_scoped_to_387(registry):
    old, new = registry.get(TURBO), registry.get(NEW)
    assert len(old.voice_presets) == 23 and old.default_voice_preset == "Minh Quân"
    assert len(new.voice_presets) == 25 and new.default_voice_preset == "Hải Đăng"
    assert worker_for_spec(old) == "vieneu_v3_worker"
    assert worker_for_spec(new) == "vieneu_v3_387_worker"
    assert base_installer_for_spec(new).name == "install_vieneu_v3_387_worker.bat"
    assert not supports_remote_cpu(new)
    assert new.runtime["precision"] == "fp32"
    resolved = set()
    for name in old.voice_presets:
        request = GenerateSpeechRequest(
            model_id=TURBO,
            speaker_id=name,
            language="vi",
            text="Chào bạn.",
            runtime_target="cpu",
            voice_source_mode="fixed",
        )
        _validate_request_for_model(request, old)
        assert request.speaker_id == name
        upgraded = request.model_copy(update={"model_id": NEW})
        _validate_request_for_model(upgraded, new)
        resolved.add(upgraded.speaker_id)
    assert len(resolved) == 23
    assert new.voice_presets.keys() - resolved == {"Adam bựa", "Thiền Tâm Đức"}


@pytest.fixture()
def sample_spec(registry, tmp_path):
    spec = replace(registry.get(OLD), local_path=tmp_path)
    sample = tmp_path / "voices/maichi/preview.wav"
    sample.parent.mkdir(parents=True)
    sf.write(str(sample), np.ones(120, dtype=np.float32) * 0.05, 48000)
    (tmp_path / "voices/index.json").write_text(
        json.dumps(
            {
                "voices": [
                    {"name": "maichi", "gender": "nữ", "tags": ["kể chuyện", "trẻ"]},
                    {"name": "../outside", "gender": "nam"},
                ]
            }
        ),
        encoding="utf-8",
    )
    return spec


def test_sample_is_local_optional_and_versioned(sample_spec):
    info = fixed_voice_info(sample_spec)
    assert len(info) == 8
    assert matches_voice("Mai Chi", "nu KE chuyen", info["maichi"])
    assert not matches_voice("Mai Chi", "nam", info["maichi"])
    assert info["maichi"].preview == preview_path(sample_spec, "maichi")
    assert info["maichi"].metadata()["preview_available"]
    for bad in ("../outside", "__unconditioned__", "giahuy", zerotts_int8.ALT):
        with pytest.raises(OmniTtsError):
            preview_path(sample_spec, bad)
    info["maichi"].preview.write_bytes(b"broken")
    assert not fixed_voice_info(sample_spec)["maichi"].preview
    with pytest.raises(OmniTtsError):
        preview_path(sample_spec, "maichi")


@pytest.mark.parametrize("bad", ["tạm", "xuất"])
def test_output_and_temporary_space_are_checked(registry, tmp_path, monkeypatch, bad):
    job, output = tmp_path / "tạm", tmp_path / "xuất"
    job.mkdir()
    output.mkdir()
    monkeypatch.setattr(
        "omni_tts_core.service.shutil.disk_usage",
        lambda path: SimpleNamespace(free=0 if path.name == bad else 10**10),
    )
    with pytest.raises(ConfigError, match="thư mục " + bad):
        _check_local_voice_space(
            registry.get(INT8),
            SimpleNamespace(runtime_target="cpu"),
            job,
            output,
            "Nội dung thử.",
        )
    assert not list(job.iterdir()) and not list(output.iterdir())


def test_bad_download_or_failed_smoke_test_leaves_both_models_untouched(
    sample_spec, registry, tmp_path, monkeypatch
):
    target = tmp_path / "new"
    spec = replace(
        registry.get(INT8),
        local_path=target,
        runtime={
            "hf_revision": "pinned",
            "required_files": ["model.onnx", "voices/index.json"],
        },
    )
    index = sample_spec.local_path / "voices/index.json"
    original = index.read_bytes()
    manifest = tmp_path / "manifest.json"
    digest = lambda data: hashlib.sha256(data).hexdigest()
    manifest.write_text(
        json.dumps(
            {
                "base": {"voices/index.json": digest(original)},
                "int8": {"model.onnx": digest(b"valid")},
                zerotts_int8.ALT: {},
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(zerotts_int8, "project_path", lambda _: manifest)
    monkeypatch.setattr(zerotts_int8, "_build_graphs", lambda *_: None)
    monkeypatch.setattr(
        zerotts_int8, "_fetch", lambda *args: args[-1].write_bytes(b"wrong")
    )
    monkeypatch.setattr(
        zerotts_int8, "_check_audio", Mock(side_effect=ModelDownloadError("WAV"))
    )
    with pytest.raises(ModelDownloadError, match="SHA-256"):
        zerotts_int8.install_int8(spec, sample_spec.local_path)
    monkeypatch.setattr(
        zerotts_int8, "_fetch", lambda *args: args[-1].write_bytes(b"valid")
    )
    with pytest.raises(ModelDownloadError, match="WAV"):
        zerotts_int8.install_int8(spec, sample_spec.local_path)
    assert not target.exists() and not list(tmp_path.glob(".zero-int8-*"))
    monkeypatch.setattr(zerotts_int8, "_check_audio", Mock())
    zerotts_int8.install_int8(spec, sample_spec.local_path)
    assert (target / "model.onnx").read_bytes() == b"valid"
    assert zerotts_int8.ALT in (target / "voices/index.json").read_text(
        encoding="utf-8"
    )
    with pytest.raises(ModelDownloadError, match="đã tồn tại"):
        zerotts_int8.install_int8(spec, sample_spec.local_path)
    assert original == index.read_bytes()


def test_qt_preview_and_filters_do_not_apply_a_voice(sample_spec, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    widgets = pytest.importorskip("PySide6.QtWidgets")
    from omni_tts_ui_qt.pages.studio_page import StudioPage

    app = widgets.QApplication.instance() or widgets.QApplication([])
    page = StudioPage.__new__(StudioPage)
    widgets.QWidget.__init__(page)
    page.ctrl = Mock()
    page.ctrl.voice_preset_choices.return_value = [
        ("Mai Chi", "maichi"),
        ("Gia Huy", "giahuy"),
    ]
    page.ctrl.higgs_custom_voice_choices.return_value = []
    page.ctrl.voice_profile_choices.return_value = []
    page.ctrl.service.fixed_voice_info.return_value = fixed_voice_info(sample_spec)
    page.settings_panel = Mock()
    page.settings_panel.current_model_id.return_value = OLD
    page._play_audio = lambda play: play()
    sidebar = page._build_sidebar()
    page._refresh_sidebar()
    page.voice_search.setText("Nu ke chuyen")
    page.voice_gender.setCurrentText("Nữ")
    page.voice_style.setCurrentText("Kể chuyện")
    page.voice_list.setCurrentRow(0)
    assert not page.voice_list.item(0).isHidden() and page.voice_list.item(1).isHidden()
    page.voice_list.itemClicked.emit(page.voice_list.item(0))
    page.voice_list.itemDoubleClicked.emit(page.voice_list.item(0))
    page.ctrl.play_fixed_voice_sample.assert_called_once_with(OLD, "maichi")
    page.settings_panel.set_fixed_voice.assert_not_called()
    page.apply_voice_button.click()
    page.settings_panel.set_fixed_voice.assert_called_once_with("maichi")
    page.settings_panel.current_model_id.return_value = TURBO
    page.ctrl.service.fixed_voice_info.return_value = {}
    page._refresh_sidebar()
    assert page.voice_gender.isHidden() and page.apply_voice_button.isHidden()
    assert not page.voice_preview_button.isEnabled()
    sidebar.close()
    page.close()
    app.processEvents()


def test_queue_uses_frozen_copy_of_voice_and_provider_settings(tmp_path, monkeypatch):
    pytest.importorskip("PySide6.QtCore")
    from omni_tts_core.file_queue import FileQueueStore
    from omni_tts_core.ui_presenters.settings_state import GenerationSettings
    from omni_tts_ui_qt.pages import queue_controller

    queue = queue_controller.QueueController(
        Mock(),
        history_store=Mock(),
        store=FileQueueStore(tmp_path / "q.db"),
        run_service=Mock(),
    )
    monkeypatch.setattr(queue, "_launch_worker", Mock())
    worker = Mock()
    monkeypatch.setattr(queue_controller, "GenerationWorker", worker)
    form = GenerationSettings(
        model_id=OLD, speaker_id="maichi", provider_options={"seed": 12}
    )
    task = SimpleNamespace(
        item_id="a", source_path=tmp_path / "a.txt", pronunciation=None
    )
    queue._start_tasks([task], form)
    form.model_id = INT8
    form.speaker_id = zerotts_int8.ALT
    form.provider_options["seed"] = 42
    locked = worker.call_args.args[2]
    assert locked.model_id == OLD and locked.speaker_id == "maichi"
    assert locked.provider_options["seed"] == 12
    assert queue._active_settings is locked

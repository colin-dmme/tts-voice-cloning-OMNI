from __future__ import annotations

import json
import zipfile
from pathlib import Path
from unittest.mock import Mock

import pytest
from pydantic import ValidationError

from colin_studio_tts_mcp.contracts import OutputOptions, TextGenerationInput, advanced_setting_fields
from omni_tts_core.file_queue import FileQueueOutputManifest, FileQueueStore, settings_fingerprint
from omni_tts_core.ui_presenters.results import result_output_manifest, result_output_paths
from omni_tts_core.ui_presenters.settings_state import GenerationSettings
from omni_tts_core.user_state import export_user_state, restore_user_state
from omni_tts_ui_tkinter.state import UiSettings
from omni_tts_shared.schemas import GenerateSpeechResult


def test_fine_subtitle_settings_survive_preferences_history_and_core_request():
    settings = GenerationSettings.from_preferences({"output_srt": True, "srt_granularity": "syllable"})
    assert settings.to_preferences().get("srt_granularity") == "syllable"
    restored = GenerationSettings.from_snapshot(settings.to_snapshot())
    assert restored.to_request("Mười hai tiếng.").srt_granularity == "syllable"
    assert GenerationSettings().to_request("Mặc định.").srt_granularity == "segment"
    segment = GenerationSettings.from_snapshot(restored.to_snapshot())
    segment.srt_granularity = "segment"
    assert settings_fingerprint(restored.to_snapshot()) != settings_fingerprint(segment.to_snapshot())


def test_tkinter_request_keeps_fine_subtitle_selection():
    settings = UiSettings()
    settings.output_srt = True
    settings.srt_granularity = "syllable"
    assert settings.to_request("Xin chào.").srt_granularity == "syllable"


def test_mcp_output_maps_fine_selection_and_rejects_unknown_units():
    request = TextGenerationInput(text="Xin chào.", model_id="omnivoice_vietnamese",
                                  output={"create_srt": True, "srt_granularity": "syllable"})
    assert request.to_settings().to_request(request.text).srt_granularity == "syllable"
    assert "srt_granularity" not in advanced_setting_fields()
    with pytest.raises(ValidationError):
        OutputOptions(srt_granularity="phoneme")


def test_portable_settings_restore_fine_subtitle_selection(tmp_path):
    config = tmp_path / "config"
    config.mkdir()
    (config / "ui_qt.json").write_text(json.dumps({"output_srt": True, "srt_granularity": "syllable"}), encoding="utf-8")
    export_user_state(tmp_path)
    (config / "ui_qt.json").unlink()
    restore_user_state(tmp_path, overwrite_settings=True)
    restored = json.loads((config / "ui_qt.json").read_text(encoding="utf-8"))
    assert restored.get("srt_granularity") == "syllable"


def _result(root: Path):
    return GenerateSpeechResult(
        audio_path=root / "story.wav", item_audio_paths=[root / "story_001.wav"],
        srt_path=root / "story.srt", item_srt_paths=[root / "story_001.srt"],
        syllable_srt_path=root / "story.syllables.srt",
        timing_json_path=root / "story.timing.json",
        item_syllable_srt_paths=[root / "story_001.syllables.srt"],
        item_timing_json_paths=[root / "story_001.timing.json"],
        reading_text_path=None, reading_report_path=None, references_path=None,
        job_dir=root / "job", job_id="job", segment_count=1, duration_seconds=2.0, message="Done",
    )


def test_result_sidecars_survive_queue_manifest_and_legacy_path_inference(tmp_path):
    result = _result(tmp_path)
    paths = result_output_paths(result)
    assert result.syllable_srt_path in paths
    assert result.timing_json_path in paths
    assert result.item_syllable_srt_paths[0] in paths
    assert result.item_timing_json_paths[0] in paths
    manifest = result_output_manifest(result)
    assert manifest.preferred_srt_path() == result.item_srt_paths[0]
    assert result.syllable_srt_path in manifest.paths_for("srt")
    assert result.timing_json_path in manifest.paths_for("all")
    source = tmp_path / "source.txt"
    source.write_text("Xin chào.", encoding="utf-8")
    queue = FileQueueStore(tmp_path / "queue.sqlite3")
    item, _ = queue.add(source, 9)
    queue.mark_done(item.item_id, job_id="job", output_paths=paths, fingerprint="v1", output_manifest=manifest)
    restored = FileQueueStore(tmp_path / "queue.sqlite3").get(item.item_id).output_manifest
    assert result.timing_json_path in restored.paths_for("all")
    inferred = FileQueueOutputManifest.from_flat_paths(iter(paths))
    assert result.timing_json_path in inferred.paths_for("all")
    assert result.syllable_srt_path in inferred.paths_for("srt")

    from omni_tts_core.generation_history import GenerationHistoryStore, HistoryStatus
    history = GenerationHistoryStore(tmp_path / "history.sqlite3")
    history.record(mode="file", source_label="source.txt", char_count=9,
                   model_id="omnivoice_vietnamese", provider_id="omnivoice", status=HistoryStatus.DONE,
                   result=result, settings_snapshot={"output_srt": True, "srt_granularity": "syllable"})
    historical = GenerationHistoryStore(tmp_path / "history.sqlite3").list_entries()[0]
    assert result.timing_json_path in historical.output_manifest.paths_for("all")
    assert historical.settings_snapshot["srt_granularity"] == "syllable"


def test_fine_srt_never_hijacks_default_coarse_srt_selection(tmp_path):
    fine = tmp_path / "story.syllables.srt"
    coarse = tmp_path / "story.srt"
    manifest = FileQueueOutputManifest.from_flat_paths([fine, coarse])
    assert manifest.preferred_srt_path() == coarse


def test_tkinter_artifact_helpers_keep_fine_subtitles(tmp_path):
    from omni_tts_ui_tkinter.app import _result_output_manifest, _result_output_paths

    result = _result(tmp_path)
    assert result.timing_json_path in _result_output_paths(result)
    assert result.item_timing_json_paths[0] in _result_output_manifest(result).paths_for("all")


def test_gradio_zip_includes_coarse_and_fine_subtitles(tmp_path):
    from omni_tts_ui_gradio.handlers import _zip_results

    result = _result(tmp_path)
    for path in [result.audio_path, *result.item_audio_paths, result.srt_path, *result.item_srt_paths,
                 result.syllable_srt_path, *result.item_syllable_srt_paths,
                 result.timing_json_path, *result.item_timing_json_paths]:
        path.write_text("fixture", encoding="utf-8")
    archive_path = _zip_results([result], tmp_path / "outputs.zip")
    with zipfile.ZipFile(archive_path) as archive:
        assert set(archive.namelist()) == {
            "story.wav", "story_001.wav", "story.srt", "story_001.srt",
            "story.syllables.srt", "story_001.syllables.srt", "story.timing.json", "story_001.timing.json",
        }


@pytest.fixture
def subtitle_panel(tmp_path, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from omni_tts_core.app_controller import AppController
    from omni_tts_ui_qt.context import AppContext
    from omni_tts_ui_qt.pages.settings_panel import SettingsPanel
    from omni_tts_ui_qt.preferences import QtPreferences

    app = QApplication.instance() or QApplication([])
    panel = SettingsPanel(AppContext(
        controller=AppController(), probe=Mock(), safety_gate=Mock(),
        preferences=QtPreferences(path=tmp_path / "qt.json"), log=Mock(),
        set_worker_status=Mock(), show_page=Mock(), register_settings_provider=Mock(),
    ))
    yield panel
    panel.close()
    app.processEvents()


def test_qt_remembers_fine_selection_and_enables_it_only_with_srt(subtitle_panel):
    panel = subtitle_panel
    panel.load_preferences({"output_srt": True, "srt_granularity": "syllable"})
    assert panel.current_settings().to_request("Xin chào.").srt_granularity == "syllable"
    assert panel.srt_granularity.isEnabled()
    panel.output_srt.setChecked(False)
    assert not panel.srt_granularity.isEnabled()
    assert panel.current_settings().to_preferences()["srt_granularity"] == "syllable"
    panel.output_srt.setChecked(True)
    assert panel.srt_granularity.isEnabled()


def test_mcp_discovery_exposes_fine_subtitle_contract():
    from colin_studio_tts_mcp.server import get_generation_contract

    contract = get_generation_contract("omnivoice_vietnamese")
    schema = contract.get("output_options_schema", {}).get("properties", {})
    assert schema.get("srt_granularity", {}).get("enum") == ["segment", "syllable"]
    assert contract.get("output_defaults", {}).get("srt_granularity") == "segment"


def test_result_summaries_expose_fine_subtitle_files(tmp_path):
    from omni_tts_core.ui_presenters.labels import format_result
    from omni_tts_ui_tkinter.controller import format_result as tkinter_result

    result = _result(tmp_path)
    for formatter in (format_result, tkinter_result):
        summary = formatter(result)
        assert str(result.syllable_srt_path) in summary
        assert str(result.timing_json_path) in summary
        assert str(result.item_timing_json_paths[0]) in summary


def test_epub_import_offers_remembered_fine_subtitles(subtitle_panel, tmp_path):
    from omni_tts_core.text.epub_reader import read_epub
    from omni_tts_ui_qt.widgets.epub_options import EpubImportDialog
    from tests.test_epub import make_epub

    source = tmp_path / "book.epub"
    make_epub(source)
    dialog = EpubImportDialog(read_epub(source), {}, subtitle_panel,
                              create_srt=True, srt_granularity="syllable")
    try:
        assert dialog.srt_granularity.currentData() == "syllable"
        assert dialog.srt_granularity.isEnabled()
        dialog.create_srt.setChecked(False)
        assert not dialog.srt_granularity.isEnabled()
        assert dialog.srt_granularity.currentData() == "syllable"
    finally:
        dialog.close()

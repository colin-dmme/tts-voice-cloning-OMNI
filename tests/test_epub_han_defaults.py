import json
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from omni_tts_shared.epub import EpubContentOptions, EpubOptions
from omni_tts_ui_qt.preferences import QtPreferences
from omni_tts_ui_tkinter.preferences import TkinterPreferences


def test_new_requests_default_to_skipping_han():
    assert EpubContentOptions().han_mode == "skip"
    assert EpubOptions().content.han_mode == "skip"
    assert (
        EpubContentOptions(han_mode="prefer_vietnamese").han_mode == "prefer_vietnamese"
    )


def test_old_history_default_is_repaired_once_without_changing_snapshot():
    from omni_tts_core.epub_preferences import migrate_epub_han_preferences
    from omni_tts_core.ui_presenters.settings_state import GenerationSettings

    original = {
        "epub_han_default_revision": 1,
        "epub_options": {"content": {"han_mode": "prefer_vietnamese"}},
    }
    saved = GenerationSettings.from_snapshot(original)
    migrated = migrate_epub_han_preferences(original)
    assert migrated["epub_options"]["content"]["han_mode"] == "skip"
    assert saved.epub_options["content"]["han_mode"] == "prefer_vietnamese"
    migrated["epub_options"]["content"]["han_mode"] = "prefer_vietnamese"
    assert migrate_epub_han_preferences(migrated) == migrated


@pytest.mark.parametrize("preferences_class", [QtPreferences, TkinterPreferences])
@pytest.mark.parametrize("old_mode", ["prefer_vietnamese", "warn", "keep", "skip"])
def test_old_default_migrates_once_and_later_choice_persists(
    tmp_path, preferences_class, old_mode
):
    path = tmp_path / "preferences.json"
    path.write_text(
        json.dumps(
            {
                "epub_options": {
                    "chapter_start": 2,
                    "music": {"volume_percent": 90},
                    "content": {"han_mode": old_mode, "read_notes": False},
                }
            }
        ),
        encoding="utf-8",
    )
    preferences = preferences_class(path)
    data = preferences.load()
    assert data["epub_options"]["content"]["han_mode"] == (
        "skip" if old_mode == "prefer_vietnamese" else old_mode
    )
    assert data["epub_options"]["chapter_start"] == 2
    assert data["epub_options"]["music"]["volume_percent"] == 90
    assert data["epub_options"]["content"]["read_notes"] is False
    data["epub_options"]["content"]["han_mode"] = "prefer_vietnamese"
    preferences.save(data)
    assert (
        preferences_class(path).load()["epub_options"]["content"]["han_mode"]
        == "prefer_vietnamese"
    )


@pytest.mark.parametrize("preferences_class", [QtPreferences, TkinterPreferences])
def test_first_launch_has_skip_default(tmp_path, preferences_class):
    preferences = preferences_class(tmp_path / "new.json")
    data = preferences.load()
    assert data["epub_options"]["content"]["han_mode"] == "skip"
    preferences.save(data)
    assert preferences.load()["epub_options"]["content"]["han_mode"] == "skip"


def test_web_preferences_and_helpers_use_skip_default(tmp_path):
    from omni_tts_ui_gradio import handlers

    config = tmp_path / "config"
    config.mkdir()
    (config / "ui_tkinter.json").write_text(
        json.dumps(
            {
                "epub_options": {"content": {"han_mode": "prefer_vietnamese"}},
            }
        ),
        encoding="utf-8",
    )
    with patch.object(
        handlers,
        "service",
        SimpleNamespace(settings=SimpleNamespace(project_root=tmp_path)),
    ):
        assert (
            handlers.ui_preferences()["epub_options"]["content"]["han_mode"] == "skip"
        )
    assert handlers.epub_content_options().han_mode == "skip"

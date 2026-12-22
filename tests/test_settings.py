# -*- coding: utf-8 -*-
"""Settings persistence, validation and model catalogue tests."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from aava.settings import (
    Settings,
    SettingsStore,
    VALID_ACTIVATION_MODES,
    VALID_MODES,
    VALID_SHORTCUTS,
)
from aava.transcription.models import MODEL_SPECS, recommended_model


def test_defaults_are_sane():
    s = Settings().validated()
    assert s.shortcut == "right_alt"
    assert s.activation_mode == "double_tap_esc"
    assert s.microphone is None
    assert s.run_at_startup is False
    assert s.processing_mode == "auto"
    assert s.model in MODEL_SPECS
    assert "right_alt" in VALID_SHORTCUTS
    assert set(VALID_MODES) == {"auto", "cuda", "cpu"}
    assert set(VALID_ACTIVATION_MODES) == {"double_tap_esc", "hold"}


def test_missing_file_loads_defaults_and_does_not_create_file(tmp_path: Path):
    path = tmp_path / "settings.json"
    store = SettingsStore(path, defaults=Settings(model="small"))
    assert not store.existed
    loaded = store.load()
    assert loaded.model == "small"
    assert not path.exists()
    assert not store.existed


def test_save_and_load_roundtrip_all_fields(app_paths):
    store = SettingsStore(app_paths.settings_file)
    original = Settings(
        shortcut="f8",
        activation_mode="hold",
        microphone="Windows WASAPI|Microphone (USB Audio Device)",
        run_at_startup=True,
        processing_mode="cpu",
        model="medium",
    )
    saved = store.save(original)
    assert saved == original.validated()
    assert app_paths.settings_file.is_file()
    # JSON is UTF-8 and human-readable
    raw = app_paths.settings_file.read_text(encoding="utf-8")
    assert "پردازش" not in raw  # only keys/values, not UI strings
    data = json.loads(raw)
    assert data["shortcut"] == "f8"
    assert data["activation_mode"] == "hold"
    assert data["model"] == "medium"
    assert not list(app_paths.settings_file.parent.glob("*.tmp"))

    reloaded_store = SettingsStore(app_paths.settings_file)
    assert reloaded_store.existed
    assert reloaded_store.load() == original


def test_invalid_values_are_sanitized(tmp_path: Path):
    path = tmp_path / "settings.json"
    path.write_text(
        json.dumps(
            {
                "shortcut": "ctrl+alt+delete",
                "activation_mode": "telepathy",
                "microphone": 12345,
                "run_at_startup": "yes",
                "processing_mode": "quantum",
                "model": "gpt-9",
                "unknown_key": True,
            }
        ),
        encoding="utf-8",
    )
    store = SettingsStore(path, defaults=Settings(model="small"))
    loaded = store.load()
    assert loaded.shortcut == "right_alt"
    assert loaded.activation_mode == "double_tap_esc"
    assert loaded.microphone is None
    assert loaded.run_at_startup is False
    assert loaded.processing_mode == "auto"
    # invalid model falls back to the store's hardware-aware default
    assert loaded.model == "small"
    # sanitised settings are written back immediately
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["shortcut"] == "right_alt"
    assert data["processing_mode"] == "auto"
    assert "unknown_key" not in data


@pytest.mark.parametrize("content", ["{not json", "[]", '"a string"', "null"])
def test_corrupt_or_non_object_json_falls_back_to_defaults(tmp_path: Path, content: str):
    path = tmp_path / "settings.json"
    path.write_text(content, encoding="utf-8")
    store = SettingsStore(path, defaults=Settings(shortcut="f9", model="small"))
    loaded = store.load()
    assert loaded.shortcut == "f9"
    assert loaded.model == "small"


def test_legacy_1_0_settings_without_activation_mode_default_to_double_tap(tmp_path: Path):
    # Existing 1.0.0 users have no activation_mode key; they must move to the
    # new double-tap + Esc interaction automatically.
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"shortcut": "f8", "processing_mode": "auto", "model": "small"}), encoding="utf-8")
    store = SettingsStore(path, defaults=Settings(model="small"))
    loaded = store.load()
    assert loaded.shortcut == "f8"
    assert loaded.activation_mode == "double_tap_esc"


def test_invalid_activation_mode_falls_back_to_store_default(tmp_path: Path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"activation_mode": "weird"}), encoding="utf-8")
    store = SettingsStore(path, defaults=Settings(activation_mode="hold"))
    assert store.load().activation_mode == "hold"


def test_utf8_bom_settings_written_by_notepad_load_correctly(tmp_path: Path):
    path = tmp_path / "settings.json"
    body = json.dumps(
        {"shortcut": "f9", "activation_mode": "hold", "model": "small", "processing_mode": "cpu"},
        ensure_ascii=False,
    )
    path.write_bytes(b"\xef\xbb\xbf" + body.encode("utf-8"))
    store = SettingsStore(path)
    loaded = store.load()
    assert loaded.shortcut == "f9" and loaded.model == "small" and loaded.processing_mode == "cpu"
    assert loaded.activation_mode == "hold"


def test_too_long_or_blank_microphone_key_is_rejected():
    assert Settings(microphone="").validated().microphone is None
    assert Settings(microphone="   ").validated().microphone is None
    assert Settings(microphone="x" * 1000).validated().microphone is None
    assert Settings(microphone="Windows WASAPI|Mic").validated().microphone == "Windows WASAPI|Mic"


def test_validated_does_not_mutate_original():
    bad = Settings(shortcut="nope", processing_mode="nope", model="nope")
    fixed = bad.validated()
    assert bad.shortcut == "nope"
    assert fixed.shortcut == "right_alt"


def test_save_overwrites_atomically(app_paths):
    store = SettingsStore(app_paths.settings_file)
    store.save(Settings(shortcut="f8"))
    store.save(Settings(shortcut="f9", model="small"))
    assert store.current.shortcut == "f9"
    assert store.current.model == "small"
    store2 = SettingsStore(app_paths.settings_file)
    assert store2.load().shortcut == "f9"
    assert not list(app_paths.settings_file.parent.glob("settings.json.*"))


def test_recommended_model_by_hardware():
    assert recommended_model(False) == "small"
    assert recommended_model(True) == "large-v3"
    assert MODEL_SPECS["large-v3"].repo_id == "Systran/faster-whisper-large-v3"
    assert MODEL_SPECS["large-v3-turbo"].repo_id == "mobiuslabsgmbh/faster-whisper-large-v3-turbo"
    assert MODEL_SPECS["small"].repo_id == "Systran/faster-whisper-small"
    assert set(MODEL_SPECS) == {"large-v3", "large-v3-turbo", "medium", "small"}
    assert "گیگابایت" in MODEL_SPECS["large-v3"].approx_label_fa
    assert "گیگابایت" in MODEL_SPECS["large-v3-turbo"].approx_label_fa
    assert "مگابایت" in MODEL_SPECS["small"].approx_label_fa

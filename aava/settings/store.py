"""Persistent, validated user settings (JSON, atomic writes)."""
from __future__ import annotations

import json
import logging
import os
import threading
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from typing import Any

from ..keyboard.shortcuts import ACTIVATION_MODES, ACTIVATION_HOLD
from ..transcription.models import DEFAULT_GPU_MODEL, MODEL_SPECS

logger = logging.getLogger("aava.settings")

VALID_MODES = ("auto", "cuda", "cpu")
VALID_SHORTCUTS = ("right_alt", "right_ctrl", "f8", "f9", "f10", "ctrl_space")
VALID_ACTIVATION_MODES = ACTIVATION_MODES
DEFAULT_ACTIVATION_MODE = ACTIVATION_HOLD
SETTINGS_REVISION = 2  # 2: hold-to-talk is the default again (one-time migration)
MAX_MICROPHONE_KEY_LEN = 512
MAX_HOTWORDS_LEN = 500


@dataclass
class Settings:
    shortcut: str = "right_alt"
    activation_mode: str = DEFAULT_ACTIVATION_MODE  # hold | double_tap_esc
    microphone: str | None = None       # device key; None = system default
    run_at_startup: bool = False
    processing_mode: str = "auto"       # auto | cuda | cpu
    model: str = DEFAULT_GPU_MODEL
    hotwords: str = ""                  # optional user vocabulary passed to Whisper
    settings_revision: int = SETTINGS_REVISION

    def validated(self) -> "Settings":
        shortcut = self.shortcut if self.shortcut in VALID_SHORTCUTS else "right_alt"
        activation_mode = (
            self.activation_mode if self.activation_mode in ACTIVATION_MODES else DEFAULT_ACTIVATION_MODE
        )
        mode = self.processing_mode if self.processing_mode in VALID_MODES else "auto"
        model = self.model if self.model in MODEL_SPECS else DEFAULT_GPU_MODEL
        mic = self.microphone
        if not isinstance(mic, str) or not mic.strip() or len(mic) > MAX_MICROPHONE_KEY_LEN:
            mic = None
        hotwords = self.hotwords if isinstance(self.hotwords, str) else ""
        hotwords = " ".join(hotwords.split())[:MAX_HOTWORDS_LEN]
        return Settings(
            shortcut=shortcut,
            activation_mode=activation_mode,
            microphone=mic,
            run_at_startup=self.run_at_startup if isinstance(self.run_at_startup, bool) else False,
            processing_mode=mode,
            model=model,
            hotwords=hotwords,
            settings_revision=SETTINGS_REVISION,
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class SettingsStore:
    def __init__(self, path: Path, defaults: Settings | None = None):
        self.path = Path(path)
        self.defaults = (defaults or Settings()).validated()
        self._lock = threading.RLock()
        self._settings = self.defaults
        self._existed = self.path.is_file()

    @property
    def existed(self) -> bool:
        """True if a settings file existed when the store was created."""
        return self._existed

    def load(self) -> Settings:
        with self._lock:
            data: dict[str, Any] = {}
            if self.path.is_file():
                try:
                    # utf-8-sig also accepts files re-saved by Notepad with a BOM.
                    raw = json.loads(self.path.read_text(encoding="utf-8-sig"))
                    if isinstance(raw, dict):
                        data = raw
                except (OSError, ValueError) as exc:
                    logger.warning("settings_corrupt", extra={"error": str(exc)})
            known = {f.name for f in fields(Settings)}
            filtered = {k: v for k, v in data.items() if k in known}
            raw_merged = {**asdict(self.defaults), **filtered}
            # One-time migration for users coming from 1.0-1.2: restore the
            # requested hold-to-talk interaction regardless of the stored
            # double-tap default from 1.1/1.2.
            try:
                stored_revision = int(data.get("settings_revision", 1))
            except (TypeError, ValueError):
                stored_revision = 1
            if stored_revision < SETTINGS_REVISION:
                raw_merged["activation_mode"] = ACTIVATION_HOLD
                raw_merged["settings_revision"] = SETTINGS_REVISION
            # Invalid enum values fall back to the hardware-aware store defaults.
            if raw_merged.get("model") not in MODEL_SPECS:
                raw_merged["model"] = self.defaults.model
            if raw_merged.get("shortcut") not in VALID_SHORTCUTS:
                raw_merged["shortcut"] = self.defaults.shortcut
            if raw_merged.get("activation_mode") not in ACTIVATION_MODES:
                raw_merged["activation_mode"] = self.defaults.activation_mode
            if raw_merged.get("processing_mode") not in VALID_MODES:
                raw_merged["processing_mode"] = self.defaults.processing_mode
            try:
                merged = Settings(**raw_merged).validated()
            except TypeError as exc:
                logger.warning("settings_invalid", extra={"error": str(exc)})
                merged = Settings(**asdict(self.defaults)).validated()
            self._settings = merged
            if data and merged.to_dict() != data:
                # Persist sanitised values so the file never drifts from behaviour.
                self.save(merged)
            return merged

    def save(self, settings: Settings) -> Settings:
        clean = settings.validated()
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(self.path.suffix + ".tmp")
            payload = json.dumps(clean.to_dict(), ensure_ascii=False, indent=2) + "\n"
            tmp.write_text(payload, encoding="utf-8")
            os.replace(tmp, self.path)
            self._settings = clean
            self._existed = True
        logger.info("settings_saved", extra={
            "shortcut": clean.shortcut, "activation_mode": clean.activation_mode,
            "mode": clean.processing_mode, "model": clean.model, "startup": clean.run_at_startup,
        })
        return clean

    @property
    def current(self) -> Settings:
        with self._lock:
            return self._settings

"""Filesystem locations used by AAVA.

All mutable data (settings, logs, downloaded models, temporary recordings) lives
under ``%LOCALAPPDATA%\\AAVA`` unless ``AAVA_DATA_DIR`` overrides it.  The
override is used by tests and by portable/development runs.
"""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path

DATA_DIR_ENV = "AAVA_DATA_DIR"


def _default_data_dir() -> Path:
    override = os.environ.get(DATA_DIR_ENV)
    if override:
        return Path(override).expanduser().resolve()
    local = os.environ.get("LOCALAPPDATA")
    if local:
        return Path(local) / "AAVA"
    return Path.home() / ".aava"


def resource_dir() -> Path:
    """Directory containing bundled read-only assets (icons, fonts)."""
    frozen = getattr(sys, "_MEIPASS", None)
    if frozen:
        base = Path(frozen)
        for candidate in (base / "assets", base / "aava" / "assets", base):
            if (candidate / "aava.ico").exists():
                return candidate
        return base / "assets"
    return Path(__file__).resolve().parent / "assets"


def install_dir() -> Path:
    """Directory containing the executable (frozen) or project root (source)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class AppPaths:
    data_dir: Path
    models_dir: Path
    temp_dir: Path
    pending_dir: Path
    logs_dir: Path
    settings_file: Path

    @classmethod
    def create(cls, data_dir: Path | str | None = None) -> "AppPaths":
        base = Path(data_dir).expanduser().resolve() if data_dir else _default_data_dir()
        paths = cls(
            data_dir=base,
            models_dir=base / "models",
            temp_dir=base / "tmp",
            pending_dir=base / "pending",
            logs_dir=base / "logs",
            settings_file=base / "settings.json",
        )
        paths.ensure()
        return paths

    def ensure(self) -> None:
        for folder in (self.data_dir, self.models_dir, self.temp_dir, self.pending_dir, self.logs_dir):
            folder.mkdir(parents=True, exist_ok=True)

    def model_dir(self, model_id: str) -> Path:
        return self.models_dir / model_id


def model_files_present(folder: Path) -> bool:
    """Return True when a complete CTranslate2 Whisper model is on disk."""
    required = ("config.json", "model.bin", "tokenizer.json")
    if not all((folder / name).is_file() for name in required):
        return False
    return any((folder / name).is_file() for name in ("vocabulary.json", "vocabulary.txt"))

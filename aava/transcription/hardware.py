"""Hardware detection and CUDA runtime DLL discovery for CTranslate2."""
from __future__ import annotations

import logging
import os
import sys
import sysconfig
import threading
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from .models import recommended_model

logger = logging.getLogger("aava.transcription.hardware")

_dll_lock = threading.Lock()
_dll_handles: list[object] = []
_prepared_paths: set[str] = set()


def nvidia_bin_dirs() -> list[Path]:
    """Candidate directories holding cuBLAS/cuDNN DLLs from pip wheels or bundle."""
    roots: list[Path] = []
    env_root = os.environ.get("AAVA_NVIDIA_DIR")
    if env_root:
        roots.append(Path(env_root))
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            roots.append(Path(meipass) / "nvidia")
        roots.append(Path(sys.executable).resolve().parent / "_internal" / "nvidia")
    try:
        paths = sysconfig.get_paths()
        for key in ("purelib", "platlib"):
            value = paths.get(key)
            if value:
                roots.append(Path(value) / "nvidia")
    except Exception:
        pass
    roots.extend([
        Path(sys.prefix) / "Lib" / "site-packages" / "nvidia",
        Path(sys.executable).resolve().parent / "Lib" / "site-packages" / "nvidia",
    ])

    result: list[Path] = []
    seen: set[str] = set()
    for root in roots:
        if not root.is_dir():
            continue
        for package in ("cublas", "cudnn", "cuda_nvrtc"):
            for candidate in (root / package / "bin", root / package):
                if candidate.is_dir() and any(candidate.glob("*.dll")):
                    key = str(candidate).lower()
                    if key not in seen:
                        seen.add(key)
                        result.append(candidate)
    return result


def prepare_cuda_dll_paths() -> list[Path]:
    """Make pip-installed NVIDIA runtime DLLs findable by the loader.

    Safe to call repeatedly. Must run before importing ctranslate2/faster_whisper
    on a machine where the DLL directories are not already on PATH.
    """
    with _dll_lock:
        dirs = nvidia_bin_dirs()
        if not dirs:
            return []
        path_entries = os.environ.get("PATH", "").split(os.pathsep)
        lower = {os.path.normcase(p.rstrip("\\/")) for p in path_entries if p}
        for directory in dirs:
            key = str(directory).lower()
            norm = os.path.normcase(str(directory).rstrip("\\/"))
            if norm not in lower:
                path_entries.insert(0, str(directory))
                lower.add(norm)
            if key not in _prepared_paths and hasattr(os, "add_dll_directory"):
                try:
                    _dll_handles.append(os.add_dll_directory(str(directory)))
                except OSError as exc:
                    logger.warning("add_dll_directory_failed", extra={"dir": str(directory), "error": str(exc)})
            _prepared_paths.add(key)
        os.environ["PATH"] = os.pathsep.join(path_entries)
        return dirs


@dataclass(frozen=True)
class HardwareInfo:
    cuda_device_count: int
    cuda_available: bool
    cuda_error: str | None
    cpu_count: int
    requested_mode: str
    recommended_model: str
    effective_device: str  # what we will try first

    @property
    def mode_label_fa(self) -> str:
        if self.requested_mode == "cpu":
            return "پردازش با CPU (دستی)"
        if self.effective_device == "cuda":
            return f"CUDA — {self.cuda_device_count} پردازنده گرافیکی"
        if self.requested_mode == "cuda":
            return "CPU (CUDA در دسترس نیست)"
        return "CPU (بدون CUDA)"


@lru_cache(maxsize=1)
def _probe_cuda_cached() -> tuple[int, str | None]:
    prepare_cuda_dll_paths()
    try:
        import ctranslate2  # type: ignore

        count = int(ctranslate2.get_cuda_device_count())
        return count, None
    except Exception as exc:
        return 0, str(exc)


def reset_hardware_cache() -> None:
    _probe_cuda_cached.cache_clear()


def cuda_device_count(refresh: bool = False) -> tuple[int, str | None]:
    if refresh:
        reset_hardware_cache()
    return _probe_cuda_cached()


def detect_hardware(mode: str = "auto", refresh: bool = False) -> HardwareInfo:
    count, error = cuda_device_count(refresh=refresh)
    available = count > 0
    if mode == "cpu":
        effective = "cpu"
    elif mode == "cuda":
        effective = "cuda"
    else:
        effective = "cuda" if available else "cpu"
    return HardwareInfo(
        cuda_device_count=count,
        cuda_available=available,
        cuda_error=error,
        cpu_count=os.cpu_count() or 1,
        requested_mode=mode,
        recommended_model=recommended_model(available),
        effective_device=effective,
    )

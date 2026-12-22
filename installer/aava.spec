# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for AAVA (Windows x64, onedir, bundled CUDA runtime).

The speech model itself is NOT bundled; it is downloaded once on first run into
%LOCALAPPDATA%\\AAVA\\models.  The CUDA 12 / cuDNN 9 runtime DLLs are bundled so
an NVIDIA GPU works without installing CUDA or Python separately.
"""
from __future__ import annotations

import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_all

ROOT = Path(SPECPATH).resolve().parent
SITE = Path(sys.prefix) / "Lib" / "site-packages"

datas = [(str(ROOT / "aava" / "assets"), "assets")]
binaries = []
hiddenimports = []

# Python packages with native libraries or dynamic imports that PyInstaller's
# static analysis may miss (huggingface_hub is imported only when downloading).
for package in (
    "faster_whisper", "ctranslate2", "tokenizers", "huggingface_hub", "hf_xet",
    "av", "onnxruntime", "sounddevice", "soxr", "psutil", "tqdm", "yaml",
    "httpx2", "httpcore2", "anyio", "certifi", "filelock", "fsspec",
    "flatbuffers", "google.protobuf", "click", "packaging", "typing_extensions",
):
    try:
        pkg_datas, pkg_binaries, pkg_hidden = collect_all(package)
    except Exception as exc:  # package optional / not installed
        print(f"[aava.spec] collect_all({package!r}) skipped: {exc}")
        continue
    datas += pkg_datas
    binaries += pkg_binaries
    hiddenimports += pkg_hidden

# NVIDIA CUDA runtime wheels (pip packages nvidia-cublas-cu12, nvidia-cudnn-cu12,
# nvidia-cuda-nvrtc-cu12).  hardware.py adds <_MEIPASS>/nvidia/*/bin to the DLL
# search path before CTranslate2 is imported.
nvidia_root = SITE / "nvidia"
for package in ("cublas", "cudnn", "cuda_nvrtc"):
    bin_dir = nvidia_root / package / "bin"
    if not bin_dir.is_dir():
        print(f"[aava.spec] WARNING: NVIDIA runtime directory missing: {bin_dir}")
        continue
    dlls = sorted(bin_dir.glob("*.dll"))
    if not dlls:
        print(f"[aava.spec] WARNING: no DLLs in {bin_dir}")
    for dll in dlls:
        binaries.append((str(dll), f"nvidia/{package}/bin"))
    print(f"[aava.spec] bundled {len(dlls)} DLLs from nvidia/{package}")

# Deduplicate hidden imports while preserving order.
hiddenimports = list(dict.fromkeys(hiddenimports))

a = Analysis(
    [str(ROOT / "app.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "tkinter", "pytest", "_pytest", "pytestqt", "PIL", "edge_tts", "IPython",
        "matplotlib", "pandas", "scipy", "PySide6.QtQml", "PySide6.QtQuick",
        "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineQuick",
        "PySide6.QtSql", "PySide6.QtTest", "PySide6.Qt3DCore", "PySide6.QtMultimedia",
    ],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="AAVA",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(ROOT / "aava" / "assets" / "aava.ico"),
    version=str(ROOT / "installer" / "version_info.txt"),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="AAVA",
)

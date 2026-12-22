"""AAVA entry point: Persian push-to-talk speech-to-text for Windows."""
from __future__ import annotations

import argparse
import logging
import os
import sys


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="AAVA", description="آوا — تبدیل گفتار فارسی به متن برای ویندوز")
    parser.add_argument("--hidden", action="store_true", help="start minimized to the system tray (used at Windows sign-in)")
    parser.add_argument("--data-dir", default=None, help="override the local data directory (development/testing)")
    parser.add_argument("--version", action="store_true", help="print version and exit")
    parser.add_argument("--self-check", default=None, metavar="JSON_PATH",
                        help=argparse.SUPPRESS)  # packaging/diagnostics: write environment report, no GUI
    parser.add_argument("--download-model", nargs="?", const="", default=None, metavar="MODEL",
                        help=argparse.SUPPRESS)  # headless pre-provisioning/testing: download a model and exit
    return parser.parse_args(argv)


def _write_console(text: str) -> None:
    """Write to an attached console when available; GUI builds may lack stdout."""
    stream = sys.stdout
    if stream is None and os.name == "nt":
        try:
            import ctypes

            if ctypes.windll.kernel32.AttachConsole(-1):
                stream = open("CONOUT$", "w", encoding="utf-8", errors="replace")
                sys.stdout = stream
        except Exception:
            stream = None
    if stream is not None:
        try:
            stream.write(text + "\n")
            stream.flush()
        except Exception:
            pass


def _self_check(output_path: str) -> int:
    """Diagnostics used by packaging tests; never opens a window or the network."""
    import json
    import time

    report: dict = {"ok": True, "checks": {}, "errors": []}

    def check(name: str, fn) -> None:
        try:
            report["checks"][name] = fn()
        except Exception as exc:
            report["ok"] = False
            report["errors"].append(f"{name}: {exc}")
            report["checks"][name] = {"error": str(exc)}

    def _paths():
        from aava.paths import AppPaths, resource_dir

        p = AppPaths.create(None)
        return {"data_dir": str(p.data_dir), "resource_dir": str(resource_dir()),
                "icon_present": (resource_dir() / "aava.ico").is_file()}

    def _libraries():
        import av
        import ctranslate2
        import faster_whisper
        import huggingface_hub
        import numpy
        import PySide6
        import sounddevice
        import soxr

        return {"python": sys.version.split()[0], "frozen": bool(getattr(sys, "frozen", False)),
                "faster_whisper": getattr(faster_whisper, "__version__", "?"),
                "ctranslate2": ctranslate2.__version__, "numpy": numpy.__version__,
                "sounddevice": sounddevice.__version__, "huggingface_hub": huggingface_hub.__version__,
                "av": av.__version__, "soxr": soxr.__version__,
                "pyside6_qt": getattr(PySide6, "__version__", None) or "6.x"}

    def _hardware():
        from aava.transcription.hardware import detect_hardware, nvidia_bin_dirs, prepare_cuda_dll_paths

        prepare_cuda_dll_paths()
        hw = detect_hardware("auto", refresh=True)
        return {"cuda_available": hw.cuda_available, "cuda_device_count": hw.cuda_device_count,
                "cuda_error": hw.cuda_error, "cpu_count": hw.cpu_count,
                "recommended_model": hw.recommended_model,
                "nvidia_bin_dirs": [str(d) for d in nvidia_bin_dirs()]}

    def _audio():
        from aava.audio.devices import list_input_devices

        devices = list_input_devices()
        return {"input_count": len(devices), "devices": [d.display_name for d in devices[:8]]}

    def _models():
        from aava.paths import AppPaths
        from aava.transcription.models import ModelManager

        mgr = ModelManager(AppPaths.create(None))
        return {"installed": mgr.installed_models()}

    started = time.perf_counter()
    check("paths", _paths)
    check("libraries", _libraries)
    check("hardware", _hardware)
    check("audio", _audio)
    check("models", _models)
    report["elapsed_s"] = round(time.perf_counter() - started, 2)
    try:
        with open(output_path, "w", encoding="utf-8") as handle:
            json.dump(report, handle, ensure_ascii=False, indent=2)
    except OSError as exc:
        _write_console(f"AAVA self-check could not write report: {exc}")
        return 2
    return 0 if report["ok"] else 1


def _headless_download(model_arg: str) -> int:
    """Download a model without starting the GUI (pre-provisioning / packaging test)."""
    from aava.paths import AppPaths
    from aava.transcription.models import MODEL_SPECS, ModelManager

    if model_arg not in MODEL_SPECS:
        _write_console("usage: AAVA --download-model [<model-id>] [--data-dir <dir>]")
        _write_console("models: " + ", ".join(MODEL_SPECS))
        return 2
    paths = AppPaths.create(os.environ.get("AAVA_DATA_DIR"))
    manager = ModelManager(paths)
    if manager.is_installed(model_arg):
        _write_console(f"AAVA model already installed: {manager.model_dir(model_arg)}")
        return 0
    _write_console(f"Downloading {model_arg} to {manager.model_dir(model_arg)} ...")
    try:
        manager.download(model_arg)
    except Exception as exc:
        _write_console(f"AAVA model download failed: {exc}")
        return 1
    _write_console(f"AAVA model ready: {manager.model_dir(model_arg)}")
    return 0


def main(argv: list[str] | None = None) -> int:
    raw_args = list(sys.argv[1:] if argv is None else argv)
    # Privacy: no telemetry from Hugging Face or tokenizers; no implicit tokens.
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
    os.environ.setdefault("HF_HUB_DISABLE_IMPLICIT_TOKEN", "1")
    os.environ.setdefault("DO_NOT_TRACK", "1")
    os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
    if "--data-dir" in raw_args:
        try:
            raw_data_dir = raw_args[raw_args.index("--data-dir") + 1]
            if raw_data_dir and not raw_data_dir.startswith("--"):
                os.environ["AAVA_DATA_DIR"] = raw_data_dir
        except IndexError:
            pass

    # Keep --version/--self-check/--download-model usable without loading Qt.
    if "--version" in raw_args:
        from aava import __version__

        _write_console(f"AAVA {__version__}")
        return 0
    if "--self-check" in raw_args:
        index = raw_args.index("--self-check")
        if index + 1 >= len(raw_args):
            _write_console("usage: AAVA --self-check <report.json>")
            return 2
        return _self_check(raw_args[index + 1])
    if "--download-model" in raw_args:
        index = raw_args.index("--download-model")
        value = ""
        if index + 1 < len(raw_args) and not raw_args[index + 1].startswith("--"):
            value = raw_args[index + 1]
        if not value:
            try:
                from aava.transcription.hardware import detect_hardware

                value = detect_hardware("auto").recommended_model
            except Exception as exc:
                _write_console(f"AAVA could not detect hardware for a default model: {exc}")
                return 1
        return _headless_download(value)
    args = _parse_args(raw_args)

    if args.data_dir:
        os.environ["AAVA_DATA_DIR"] = args.data_dir

    import ctypes

    from PySide6.QtWidgets import QApplication, QMessageBox

    from aava import APP_ID, APP_NAME_EN, __version__
    from aava.logging_setup import setup_logging
    from aava.paths import AppPaths

    if os.name == "nt":
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
        except Exception:
            pass

    app = QApplication(sys.argv[:1])
    app.setApplicationName(APP_NAME_EN)
    app.setApplicationDisplayName("آوا")
    app.setOrganizationName("Masepahi")
    app.setApplicationVersion(__version__)
    app.setQuitOnLastWindowClosed(False)

    from aava.single_instance import SingleInstanceServer, notify_existing_instance

    if notify_existing_instance():
        return 0
    single_server = SingleInstanceServer()

    paths = None
    logger = logging.getLogger("aava")
    try:
        from aava.controller import AppController
        from aava.settings import Settings, SettingsStore
        from aava.settings.startup import StartupManager
        from aava.transcription.hardware import detect_hardware
        from aava.transcription.models import ModelManager
        from aava.ui.app_ui import AppUI
        from aava.ui.icons import app_icon
        from aava.ui.theme import apply_theme

        paths = AppPaths.create(args.data_dir)
        setup_logging(paths.logs_dir)
        logger = logging.getLogger("aava.app")
        logger.info("aava_starting", extra={
            "version": __version__, "frozen": bool(getattr(sys, "frozen", False)),
            "data_dir": str(paths.data_dir),
        })

        family = apply_theme(app)
        app.setWindowIcon(app_icon("idle"))
        logger.info("theme_loaded", extra={"font_family": family})

        hardware = detect_hardware("auto", refresh=True)
        logger.info("hardware_detected", extra={
            "cuda_available": hardware.cuda_available, "cuda_count": hardware.cuda_device_count,
            "cpu_count": hardware.cpu_count, "recommended_model": hardware.recommended_model,
            "cuda_error": (hardware.cuda_error or "")[:300],
        })

        store = SettingsStore(paths.settings_file, defaults=Settings(model=hardware.recommended_model))
        store.load()
        models = ModelManager(paths)
        startup = StartupManager()
        controller = AppController(paths, store, models, startup, hardware)
        ui = AppUI(app, controller)
        single_server.show_requested.connect(ui.show_main)
        ui.start(show_window=not args.hidden)
        return int(app.exec())
    except Exception as exc:  # startup failure: show a readable Persian error
        try:
            if paths is not None:
                logging.getLogger("aava.app").exception("fatal_startup_error")
            else:
                logging.getLogger("aava").exception("fatal_startup_error")
        except Exception:
            pass
        try:
            from PySide6.QtCore import Qt

            box = QMessageBox()
            box.setIcon(QMessageBox.Icon.Critical)
            box.setWindowTitle("آوا")
            box.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
            box.setText("راه‌اندازی آوا ناموفق بود.")
            box.setInformativeText(
                "یک خطای غیرمنتظره رخ داد. جزئیات فنی در پوشه logs ذخیره شد.\n\n" + str(exc)[:500]
            )
            box.exec()
        except Exception:
            if sys.stderr is not None:
                print(f"AAVA fatal startup error: {exc}", file=sys.stderr)
        return 1
    finally:
        try:
            single_server.close()
        except Exception:
            pass


if __name__ == "__main__":
    raise SystemExit(main())

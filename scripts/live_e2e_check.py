# -*- coding: utf-8 -*-
"""Live end-to-end check: controller + real Whisper model + real injection.

The ``ptt_pressed``/``ptt_released`` signals are invoked directly (the physical
Right Alt key is not pressed); a real Persian WAV fixture is supplied in place
of microphone audio. Everything else is real: Qt event loop, background worker,
CTranslate2/Whisper model, WAV temp file, Win32 clipboard, SendInput Unicode
typing into a separate process, and verification of what that process received.

Usage:
    python scripts/live_e2e_check.py
"""
from __future__ import annotations

import ctypes
import json
import os
import subprocess
import sys
import tempfile
import time
from ctypes import wintypes
from pathlib import Path

# The controller does not need a native GUI for this check; the typing target is
# launched in a separate process with the real "windows" platform plugin.
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["PYTHONUTF8"] = "1"

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

from live_injection_check import force_foreground  # noqa: E402

EXPECTED = (
    "سلام، این یک آزمایش برای تبدیل گفتار فارسی به متن است. "
    "امروز هوا خیلی خوب است و من می‌خواهم به بازار بروم."
)


def main() -> int:
    from PySide6.QtWidgets import QApplication

    from aava.audio.recorder import RecordingResult
    from aava.audio.wav import read_wav
    from aava.clipboard import get_clipboard_text, set_clipboard_text
    from aava.controller import AppController
    from aava.paths import AppPaths
    from aava.settings import Settings, SettingsStore
    from aava.settings.startup import StartupManager
    from aava.text_injection import get_foreground_window, get_window_pid
    from aava.transcription.engine import WhisperEngine
    from aava.transcription.hardware import detect_hardware
    from aava.transcription.models import ModelManager

    model_id = os.environ.get("AAVA_E2E_MODEL", "large-v3-turbo")
    fixture = ROOT / "tests" / "fixtures" / "fa_sample.wav"
    if not fixture.is_file():
        print("FAIL: missing fixture", fixture)
        return 2
    audio, sr = read_wav(fixture)
    assert sr == 16000

    old_clipboard = get_clipboard_text()
    previous_foreground = get_foreground_window()
    temp_data = Path(tempfile.mkdtemp(prefix="aava_e2e_"))
    status_path = Path(tempfile.gettempdir()) / f"aava_e2e_target_{os.getpid()}.json"
    if status_path.exists():
        status_path.unlink()

    helper_env = dict(os.environ)
    helper_env["QT_QPA_PLATFORM"] = "windows"
    helper_env.pop("PYTHONPATH", None)
    proc = subprocess.Popen(
        [sys.executable, str(ROOT / "tests" / "helpers" / "typing_target.py"), str(status_path)],
        cwd=str(ROOT), env=helper_env,
    )
    app = QApplication(sys.argv[:1])
    controller = None
    try:
        status = None
        deadline = time.time() + 15
        while time.time() < deadline:
            if status_path.is_file():
                try:
                    status = json.loads(status_path.read_text(encoding="utf-8"))
                    if status.get("hwnd"):
                        break
                except (ValueError, OSError):
                    pass
            time.sleep(0.1)
        if not status:
            print("FAIL: typing helper window did not appear")
            return 2
        target_hwnd = int(status["hwnd"])
        focused = False
        for _attempt in range(6):
            force_foreground(target_hwnd)
            time.sleep(0.4)
            if get_foreground_window() == target_hwnd:
                focused = True
                break
            time.sleep(0.25)
        if not focused:
            print("FAIL: typing helper is not the foreground window; aborting without typing")
            return 2

        # Controller uses real models, real engine, real clipboard and real SendInput.
        default_paths = AppPaths.create()  # models live in the normal data dir
        models = ModelManager(default_paths)
        if not models.is_installed(model_id):
            print(f"FAIL: model {model_id} is not installed at {models.model_dir(model_id)}")
            return 2
        data_paths = AppPaths.create(temp_data)
        store = SettingsStore(data_paths.settings_file, defaults=Settings(model=model_id))
        settings = store.save(Settings(model=model_id, processing_mode="auto"))
        hardware = detect_hardware("auto")

        class FixtureRecorder:
            """Delivers the real Persian fixture instead of microphone audio."""
            def __init__(self, result: RecordingResult):
                self.result = result
                self.state = "idle"
                self.is_recording = False
                self.needs_stop = False
                self.device_lost = False
                self.auto_stopped = False

            def start(self, device_key=None):
                self.state = "recording"
                self.is_recording = True
                from aava.audio.devices import DeviceInfo

                return DeviceInfo(index=0, name="Fixture TTS", hostapi=0, hostapi_name="Test",
                                  default_samplerate=16000.0, max_input_channels=1)

            def stop(self, discard=False):
                self.state = "idle"
                self.is_recording = False
                return None if discard else self.result

            def discard(self):
                self.state = "idle"
                self.is_recording = False

            def force_idle(self):
                self.state = "idle"
                self.is_recording = False

        recorder = FixtureRecorder(RecordingResult(
            audio=audio, sample_rate=16000, raw_sample_rate=16000, duration=len(audio) / 16000.0,
            peak=float(abs(audio).max()), chunks=1, device_name="Fixture TTS", device_key="test|fixture",
        ))
        controller = AppController(
            data_paths, store, models, StartupManager(command='"C:\\AAVA\\AAVA.exe" --hidden'), hardware,
            recorder=recorder, install_hook=False,
            engine_factory=lambda path, mid, mode: WhisperEngine(path, mid, mode),
        )
        print(f"model={model_id} cuda_available={hardware.cuda_available} target_hwnd={target_hwnd} fg_pid={get_window_pid(target_hwnd)}")

        controller.ptt_pressed.emit()
        if controller.ui_state()["activity"] != "recording":
            print("FAIL: controller did not enter recording state")
            return 2
        controller.ptt_released.emit()
        started = time.time()
        state = controller.ui_state()
        while time.time() - started < 60:
            app.processEvents()
            state = controller.ui_state()
            if state["activity"] == "idle" and state["last_result"] is not None:
                break
            time.sleep(0.02)
        else:
            print("FAIL: transcription/injection timed out", state["last_message"])
            return 2

        time.sleep(0.5)
        app.processEvents()
        final = json.loads(status_path.read_text(encoding="utf-8"))
        received = final.get("text", "")
        clipboard = get_clipboard_text()
        result = state["last_result"] or {}
        print(f"status={result.get('status')} device={result.get('device')} processing_s={result.get('processing_s')} chars={result.get('chars')}")
        print(f"elapsed_s={time.time() - started:.2f} last_message={state['last_message']}")
        print("received == expected:", received == EXPECTED)
        print("clipboard == expected:", clipboard == EXPECTED)
        print("model loaded on:", state["engine"].get("device"), "fallback:", state["engine"].get("fallback"))
        ok = (
            result.get("status") == "typed" and received == EXPECTED and clipboard == EXPECTED
            and state["engine"].get("state") == "ready"
        )
        print("PASS" if ok else "FAIL")
        return 0 if ok else 1
    finally:
        if controller is not None:
            try:
                controller.shutdown()
            except Exception as exc:
                print("shutdown error:", exc)
        try:
            proc.terminate()
            proc.wait(timeout=3)
        except Exception:
            proc.kill()
        try:
            status_path.unlink()
        except OSError:
            pass
        try:
            set_clipboard_text(old_clipboard)
        except Exception:
            pass
        if previous_foreground:
            try:
                force_foreground(previous_foreground)
            except Exception:
                pass
        app.processEvents()


if __name__ == "__main__":
    raise SystemExit(main())

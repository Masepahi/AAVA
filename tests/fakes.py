# -*- coding: utf-8 -*-
"""Shared test doubles for controller and UI tests (no real microphone, hook or GPU)."""
from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

import numpy as np

from aava.audio.devices import AudioErrorInfo, DeviceInfo
from aava.audio.recorder import RecorderBusyError, RecordingError, RecordingResult
from aava.settings import Settings
from aava.text_injection.injector import STATUS_TYPED, InjectionOutcome, MESSAGES_FA
from aava.transcription.engine import TranscriptionError, TranscriptionResult

SR = 16000
FAKE_DEVICE = DeviceInfo(
    index=3, name="Fake Microphone", hostapi=0, hostapi_name="Windows WASAPI",
    default_samplerate=48000.0, max_input_channels=1, is_default=True,
)
FAKE_DEVICE_2 = DeviceInfo(
    index=4, name="Second Fake Mic", hostapi=1, hostapi_name="Windows DirectSound",
    default_samplerate=44100.0, max_input_channels=1, is_default=False,
)


def make_audio(seconds: float = 1.0, amplitude: float = 0.2, freq: float = 220.0) -> np.ndarray:
    t = np.arange(int(round(seconds * SR)), dtype=np.float64) / SR
    return (amplitude * np.sin(2 * np.pi * freq * t)).astype(np.float32)


def make_recording(seconds: float = 1.0, *, amplitude: float = 0.2, device: DeviceInfo = FAKE_DEVICE,
                   device_lost: bool = False, auto_stopped: bool = False, empty: bool = False) -> RecordingResult:
    audio = np.zeros(0, dtype=np.float32) if empty else make_audio(seconds, amplitude)
    return RecordingResult(
        audio=audio, sample_rate=SR, raw_sample_rate=48000, duration=0.0 if empty else seconds,
        peak=0.0 if empty else float(np.max(np.abs(audio))), chunks=0 if empty else 4,
        device_name=device.name, device_key=device.key, device_lost=device_lost, auto_stopped=auto_stopped,
    )


class FakeRecorder:
    def __init__(self, result: RecordingResult | None = None, start_error: Exception | None = None):
        self.result = result if result is not None else make_recording()
        self.start_error = start_error
        self.state = "idle"
        self.is_recording = False
        self.needs_stop = False
        self.device_lost = False
        self.auto_stopped = False
        self.starts: list[str | None] = []
        self.stop_calls: list[bool] = []
        self.discard_calls = 0
        self.force_calls = 0
        self.returned_device = FAKE_DEVICE

    def start(self, device_key: str | None = None) -> DeviceInfo:
        self.starts.append(device_key)
        if self.start_error is not None:
            raise self.start_error
        if self.state != "idle":
            raise RecorderBusyError()
        self.state = "recording"
        self.is_recording = True
        self.needs_stop = False
        self.device_lost = False
        self.auto_stopped = False
        return self.returned_device

    def stop(self, discard: bool = False) -> RecordingResult | None:
        self.stop_calls.append(discard)
        if self.state != "recording":
            return None
        self.state = "idle"
        self.is_recording = False
        self.needs_stop = False
        if discard:
            return None
        return self.result

    def discard(self) -> None:
        self.discard_calls += 1
        self.stop(discard=True)
        self.state = "idle"
        self.is_recording = False
        self.needs_stop = False

    def force_idle(self) -> None:
        self.force_calls += 1
        self.state = "idle"
        self.is_recording = False
        self.needs_stop = False


class FakeModels:
    def __init__(self, installed=("large-v3-turbo",), root: Path | None = None):
        self.installed = set(installed)
        self.root = root or Path("fake-models")
        self.download_calls: list[str] = []
        self.download_error: Exception | None = None
        self.download_gate = threading.Event()
        self.download_gate.set()
        self.download_started = threading.Event()

    def is_installed(self, model_id: str) -> bool:
        return model_id in self.installed

    def installed_models(self) -> list[str]:
        return sorted(self.installed)

    def model_dir(self, model_id: str) -> Path:
        return self.root / model_id

    def size_bytes(self, model_id: str) -> int:
        return 524_288 if model_id in self.installed else 0

    def download(self, model_id: str, progress=None) -> Path:
        self.download_calls.append(model_id)
        self.download_started.set()
        if not self.download_gate.wait(5.0):
            raise TimeoutError("download gate timeout in test")
        if self.download_error is not None:
            raise self.download_error
        self.installed.add(model_id)
        return self.model_dir(model_id)


class FakeEngineFactory:
    """Engine factory with scripted errors/results for controller tests."""

    def __init__(self, text: str = "سلام دنیا", errors: list[Exception] | None = None,
                 empty_reason: str | None = None, load_error: Exception | None = None):
        self.text = text
        self.errors = list(errors or [])
        self.empty_reason = empty_reason
        self.factory_load_error = load_error
        self.load_calls: list[tuple[str, str]] = []
        self.transcribe_calls: list[np.ndarray] = []
        self.unload_calls = 0

    def __call__(self, path, model_id, mode):
        factory = self

        class _Engine:
            def __init__(self):
                self.model_id = model_id
                self.mode = mode
                self.loaded = False
                self.device_used = None
                self.compute_type = None
                self.fallback_used = False
                self.fallback_reason = None

            def load(self):
                factory.load_calls.append((model_id, mode))
                if factory.factory_load_error is not None:
                    raise factory.factory_load_error
                self.loaded = True
                self.device_used = "cpu"
                self.compute_type = "int8"

            def transcribe(self, audio, sample_rate=SR):
                factory.transcribe_calls.append(np.array(audio, dtype=np.float32, copy=True))
                if factory.errors:
                    error = factory.errors.pop(0)
                    if error is not None:
                        raise error
                if factory.empty_reason:
                    return TranscriptionResult(
                        text="", raw_text="", duration=len(audio) / SR, processing_seconds=0.01,
                        chunks=1, device="cpu", compute_type="int8", model=model_id,
                        requested_mode=mode, empty_reason=factory.empty_reason,
                    )
                return TranscriptionResult(
                    text=factory.text, raw_text=factory.text, duration=len(audio) / SR,
                    processing_seconds=0.02, chunks=1, device="cpu", compute_type="int8",
                    model=model_id, requested_mode=mode, segments=1,
                )

            def unload(self):
                self.loaded = False
                factory.unload_calls += 1

        return _Engine()


class FakeInjector:
    def __init__(self, outcomes: list[InjectionOutcome] | None = None):
        self.calls: list[tuple[str, int | None]] = []
        self.outcomes = list(outcomes or [])
        self.raise_error: Exception | None = None

    def __call__(self, text: str, target_hwnd: int | None) -> InjectionOutcome:
        self.calls.append((text, target_hwnd))
        if self.raise_error is not None:
            raise self.raise_error
        if self.outcomes:
            return self.outcomes.pop(0)
        return InjectionOutcome(True, True, STATUS_TYPED, MESSAGES_FA[STATUS_TYPED], 10)


class FakeHook:
    def __init__(self, shortcut_id: str = "right_alt"):
        self.shortcut_id = shortcut_id
        self.started = False
        self.stopped = False
        self.start_calls = 0
        self.stop_calls = 0
        self.updates: list[str] = []
        self.activation_modes: list[str] = []
        self.activation_mode = "double_tap_esc"
        self.finish_calls = 0
        self.poll_count = 0
        self.start_error: Exception | None = None

    def start(self):
        self.start_calls += 1
        if self.start_error is not None:
            raise self.start_error
        self.started = True

    def stop(self):
        self.stop_calls += 1
        self.stopped = True
        self.started = False

    def poll_physical(self) -> bool:
        self.poll_count += 1
        return False

    def update_shortcut(self, shortcut_id: str, activation_mode: str | None = None) -> None:
        self.updates.append(shortcut_id)
        self.shortcut_id = shortcut_id
        if activation_mode is not None:
            self.activation_modes.append(activation_mode)
            self.activation_mode = activation_mode

    def interaction_finished(self) -> None:
        self.finish_calls += 1


class FakeStartup:
    def __init__(self):
        self.calls: list[bool] = []
        self.result: tuple[bool, str] = (True, "")
        self.flag = False

    def set_enabled(self, enabled: bool) -> tuple[bool, str]:
        self.calls.append(bool(enabled))
        if self.result[0]:
            self.flag = bool(enabled)
        return self.result

    def is_enabled(self) -> bool:
        return self.flag


def typed_outcome() -> InjectionOutcome:
    return InjectionOutcome(True, True, STATUS_TYPED, MESSAGES_FA[STATUS_TYPED], 10)


def clipboard_only_outcome(status: str = "clipboard_only_focus_changed") -> InjectionOutcome:
    return InjectionOutcome(False, True, status, MESSAGES_FA[status])

# -*- coding: utf-8 -*-
"""Audio recording lifecycle tests with a deterministic fake PortAudio stream."""
from __future__ import annotations

import math
import wave
from pathlib import Path

import numpy as np
import pytest

from aava.audio.devices import AudioErrorInfo, DeviceInfo, describe_audio_error
from aava.audio.recorder import (
    AudioRecorder,
    RecorderBusyError,
    RecordingError,
    RecordingResult,
)
from aava.audio.wav import read_wav, remove_file, resample_audio, save_wav

DEVICE_48K = DeviceInfo(
    index=5, name="Fake USB Mic", hostapi=0, hostapi_name="Windows WASAPI",
    default_samplerate=48000.0, max_input_channels=1, is_default=True,
)
DEVICE_16K = DeviceInfo(
    index=6, name="Fake 16k Mic", hostapi=0, hostapi_name="Windows WASAPI",
    default_samplerate=16000.0, max_input_channels=1,
)


class FakeStream:
    def __init__(self, factory: "FakeFactory", **kwargs):
        self.factory = factory
        self.kwargs = kwargs
        self.device = kwargs["device"]
        self.samplerate = kwargs["samplerate"]
        self.callback = kwargs["callback"]
        self.finished_callback = kwargs.get("finished_callback")
        self.started = False
        self.stopped = False
        self.closed = False
        self.stop_calls = 0

    def start(self):
        if self.samplerate in self.factory.fail_rates or self.factory.fail_all:
            raise RuntimeError("Invalid device")
        if self.factory.fail_on_start:
            raise RuntimeError("Device unavailable")
        self.started = True

    def feed(self, seconds: float, amplitude: float = 0.25, freq: float = 440.0, status=None):
        frames = int(round(seconds * self.samplerate))
        t = np.arange(frames, dtype=np.float64) / self.samplerate
        signal = (amplitude * np.sin(2 * math.pi * freq * t)).astype(np.float32).reshape(-1, 1)
        pos = 0
        block = 1024
        while pos < frames:
            chunk = signal[pos:pos + block]
            self.callback(chunk, len(chunk), None, status)
            pos += block

    def finish_from_device(self):
        """Simulate PortAudio's finished callback when the device disappears."""
        if self.finished_callback is not None:
            self.finished_callback()

    def stop(self):
        self.stop_calls += 1
        if self.factory.raise_on_stop or not self.started:
            raise RuntimeError("Stream is stopped")
        self.started = False
        self.stopped = True

    def close(self):
        self.closed = True


class FakeFactory:
    def __init__(self):
        self.streams: list[FakeStream] = []
        self.fail_rates: set[int] = set()
        self.fail_all = False
        self.fail_on_start = False
        self.raise_on_stop = False

    def __call__(self, **kwargs) -> FakeStream:
        stream = FakeStream(self, **kwargs)
        self.streams.append(stream)
        return stream


def provider(device: DeviceInfo | None = DEVICE_48K):
    return lambda key: device


def make_recorder(device: DeviceInfo | None = DEVICE_48K, max_seconds: float = 600.0):
    factory = FakeFactory()
    recorder = AudioRecorder(device_provider=provider(device), stream_factory=factory, max_seconds=max_seconds)
    return recorder, factory


# ---------------------------------------------------------------------------
# Basic lifecycle
# ---------------------------------------------------------------------------
def test_start_record_stop_releases_stream_and_resamples_48k_to_16k():
    recorder, factory = make_recorder()
    used = recorder.start(None)
    assert used is DEVICE_48K
    assert recorder.is_recording and recorder.state == "recording"
    assert len(factory.streams) == 1
    stream = factory.streams[0]
    assert stream.started and stream.kwargs["channels"] == 1
    assert stream.kwargs["dtype"] == "float32"
    assert stream.kwargs["samplerate"] == 48000
    assert stream.kwargs["device"] == 5
    stream.feed(1.0, amplitude=0.25)
    assert recorder.peak == pytest.approx(0.25, abs=0.01)
    result = recorder.stop()
    assert isinstance(result, RecordingResult)
    assert result.raw_sample_rate == 48000
    assert result.sample_rate == 16000
    assert result.duration == pytest.approx(1.0, abs=0.01)
    assert abs(result.audio.size - 16000) <= 2
    assert result.audio.dtype == np.float32
    assert result.audio.ndim == 1
    assert result.peak == pytest.approx(0.25, abs=0.01)
    assert result.rms == pytest.approx(0.25 / math.sqrt(2), abs=0.02)
    assert result.chunks > 10
    assert result.device_name == "Fake USB Mic"
    assert result.device_lost is False and result.auto_stopped is False
    assert stream.stopped and stream.closed
    assert recorder.state == "idle" and not recorder.is_recording


def test_native_16k_device_needs_no_resampling():
    recorder, factory = make_recorder(DEVICE_16K)
    recorder.start(None)
    stream = factory.streams[0]
    assert stream.kwargs["samplerate"] == 16000
    stream.feed(0.5, amplitude=0.5)
    result = recorder.stop()
    assert result.raw_sample_rate == 16000
    assert result.audio.size == 8000
    assert result.peak == pytest.approx(0.5, abs=0.02)


def test_samplerate_fallback_when_native_rate_rejected():
    recorder, factory = make_recorder(DEVICE_48K)
    factory.fail_rates = {48000}
    recorder.start(None)
    assert len(factory.streams) == 2
    assert factory.streams[0].samplerate == 48000 and factory.streams[0].closed
    assert factory.streams[1].samplerate == 16000
    factory.streams[1].feed(0.25)
    result = recorder.stop()
    assert result.raw_sample_rate == 16000
    assert result.audio.size == 4000
    assert result.duration == pytest.approx(0.25)


def test_all_samplerates_failing_raises_persian_recording_error_and_cleans_up():
    recorder, factory = make_recorder(DEVICE_48K)
    factory.fail_rates = {48000, 16000, 44100}
    with pytest.raises(RecordingError) as info:
        recorder.start(None)
    assert info.value.message_fa
    assert any("\u0600" <= ch <= "\u06ff" for ch in info.value.message_fa)
    assert len(factory.streams) == 3
    assert all(s.closed for s in factory.streams)
    assert recorder.state == "idle" and not recorder.is_recording


def test_stream_start_failure_is_handled():
    recorder, factory = make_recorder(DEVICE_48K)
    factory.fail_on_start = True
    with pytest.raises(RecordingError):
        recorder.start(None)
    assert all(s.closed for s in factory.streams)
    assert recorder.state == "idle"


def test_no_device_available_raises_clear_error_with_privacy_hint():
    recorder, factory = make_recorder(device=None)
    with pytest.raises(RecordingError) as info:
        recorder.start("Windows WASAPI|Gone Mic")
    assert "میکروفون" in info.value.message_fa
    assert info.value.info.open_privacy is True
    assert factory.streams == []
    assert recorder.state == "idle"


def test_stop_without_start_returns_none():
    recorder, _ = make_recorder()
    assert recorder.stop() is None
    assert recorder.state == "idle"


def test_discard_releases_microphone_and_returns_no_audio():
    recorder, factory = make_recorder()
    recorder.start(None)
    factory.streams[0].feed(0.5)
    assert recorder.discard() is None
    assert recorder.state == "idle" and not recorder.is_recording
    assert factory.streams[0].closed


# ---------------------------------------------------------------------------
# Duplicate recording prevention
# ---------------------------------------------------------------------------
def test_second_start_while_recording_is_rejected_without_opening_stream():
    recorder, factory = make_recorder()
    recorder.start(None)
    with pytest.raises(RecorderBusyError):
        recorder.start(None)
    with pytest.raises(RecorderBusyError):
        recorder.start("some-other")
    assert len(factory.streams) == 1
    factory.streams[0].feed(0.2)
    result = recorder.stop()
    assert result is not None and result.duration == pytest.approx(0.2)
    # After a proper stop a new recording is allowed.
    recorder.start(None)
    assert len(factory.streams) == 2
    recorder.discard()
    assert recorder.state == "idle"


# ---------------------------------------------------------------------------
# Auto-stop, device loss, stale callbacks
# ---------------------------------------------------------------------------
def test_max_duration_flag_requests_stop_and_marks_result():
    recorder, factory = make_recorder(DEVICE_48K, max_seconds=0.2)
    recorder.start(None)
    stream = factory.streams[0]
    stream.feed(0.1)
    assert recorder.needs_stop is False
    stream.feed(0.15)
    assert recorder.auto_stopped is True
    assert recorder.needs_stop is True
    result = recorder.stop()
    assert result is not None and result.auto_stopped is True
    assert result.device_lost is False
    assert result.duration == pytest.approx(0.25, abs=0.01)
    assert recorder.needs_stop is False


def test_device_disconnect_finished_callback_marks_lost_and_stop_still_returns_audio():
    recorder, factory = make_recorder()
    recorder.start(None)
    stream = factory.streams[0]
    stream.feed(0.5, amplitude=0.3)
    stream.finish_from_device()
    assert recorder.device_lost is True
    assert recorder.needs_stop is True
    # PortAudio may raise "Stream is stopped" when closing a vanished device.
    factory.raise_on_stop = True
    result = recorder.stop()
    assert result is not None
    assert result.device_lost is True
    assert result.audio.size == 8000
    assert stream.closed
    assert recorder.state == "idle"


def test_late_callbacks_from_old_stream_are_ignored_after_restart():
    recorder, factory = make_recorder()
    recorder.start(None)
    old = factory.streams[0]
    old.feed(0.2)
    recorder.discard()
    recorder.start(None)
    new = factory.streams[1]
    new.feed(0.3)
    old.feed(5.0)  # late callback from previous stream
    result = recorder.stop()
    assert result is not None
    assert result.duration == pytest.approx(0.3, abs=0.01)
    assert result.audio.size == 4800


def test_late_finished_callback_from_old_stream_is_ignored():
    recorder, factory = make_recorder()
    recorder.start(None)
    old = factory.streams[0]
    recorder.discard()
    recorder.start(None)
    old.finish_from_device()
    assert recorder.device_lost is False
    factory.streams[1].feed(0.2)
    result = recorder.stop()
    assert result is not None and result.device_lost is False


def test_portaudio_status_flag_is_captured_without_crashing():
    recorder, factory = make_recorder()
    recorder.start(None)
    factory.streams[0].feed(0.2, status="input overflow")
    assert "overflow" in recorder.last_status
    result = recorder.stop()
    assert result is not None and result.duration == pytest.approx(0.2)


def test_force_idle_releases_recording():
    recorder, factory = make_recorder()
    recorder.start(None)
    recorder.force_idle()
    assert recorder.state == "idle"
    assert factory.streams[0].closed


def test_empty_frames_recording_returns_empty_audio():
    recorder, factory = make_recorder()
    recorder.start(None)
    result = recorder.stop()
    assert result is not None
    assert result.audio.size == 0
    assert result.duration == 0.0
    assert result.peak == 0.0


def test_elapsed_seconds_and_state_properties():
    recorder, factory = make_recorder()
    assert recorder.elapsed_seconds == 0.0
    recorder.start(None)
    assert recorder.elapsed_seconds >= 0.0
    assert recorder.current_device is DEVICE_48K
    assert recorder.last_status == ""
    recorder.discard()


# ---------------------------------------------------------------------------
# WAV and resampling helpers
# ---------------------------------------------------------------------------
def test_wav_roundtrip_preserves_length_rate_and_amplitude(tmp_path: Path):
    t = np.arange(16000, dtype=np.float32) / 16000.0
    audio = (0.4 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)
    path = tmp_path / "nested" / "sample.wav"
    save_wav(path, audio, 16000)
    assert path.is_file()
    with wave.open(str(path), "rb") as wav:
        assert wav.getnchannels() == 1
        assert wav.getsampwidth() == 2
        assert wav.getframerate() == 16000
        assert wav.getnframes() == 16000
    loaded, rate = read_wav(path)
    assert rate == 16000 and loaded.size == 16000
    assert loaded.dtype == np.float32
    assert np.max(np.abs(loaded - audio)) < 1e-4


def test_wav_save_clips_and_sanitizes_invalid_samples(tmp_path: Path):
    audio = np.array([0.0, 5.0, -5.0, np.nan, np.inf, -np.inf], dtype=np.float32)
    path = save_wav(tmp_path / "clip.wav", audio, 16000)
    loaded, _ = read_wav(path)
    assert np.all(np.isfinite(loaded))
    assert loaded[1] == pytest.approx(1.0, abs=1e-4)
    assert loaded[2] == pytest.approx(-1.0, abs=1e-4)
    assert loaded[3] == 0.0


def test_resample_audio_handles_same_rate_empty_and_audio_quality():
    rng = np.random.default_rng(7)
    noise = rng.uniform(-0.2, 0.2, 48000).astype(np.float32)
    assert resample_audio(noise, 48000, 48000).size == 48000
    assert resample_audio(np.zeros(0, dtype=np.float32), 48000, 16000).size == 0
    out = resample_audio(noise, 48000, 16000)
    assert out.dtype == np.float32
    assert abs(out.size - 16000) <= 2
    assert float(np.max(np.abs(out))) < 0.3


def test_remove_file_handles_missing_and_existing(tmp_path: Path):
    path = tmp_path / "x.bin"
    path.write_bytes(b"x")
    assert remove_file(path) is True
    assert remove_file(path) is False
    assert remove_file(None) is False


def test_audio_error_descriptions_are_persian_and_actionable():
    no_device = describe_audio_error("Invalid device")
    assert not no_device.open_privacy
    assert "میکروفون" in no_device.message_fa
    denied = describe_audio_error("Unanticipated host error")
    assert denied.open_privacy
    assert "دسترسی" in denied.message_fa
    busy = describe_audio_error("Device unavailable")
    assert "در دسترس نیست" in busy.message_fa
    generic = describe_audio_error("something weird")
    assert "ضبط صدا" in generic.message_fa
    assert isinstance(AudioErrorInfo("x"), AudioErrorInfo)

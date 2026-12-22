"""Thread-safe microphone recorder built on sounddevice (PortAudio).

Audio is captured as mono float32 at the device's native sample rate and
resampled to 16 kHz only when the recording stops. The recorder never opens an
output stream and never records system playback.
"""
from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable

import numpy as np

from .devices import AudioErrorInfo, DeviceInfo, describe_audio_error, resolve_input_device
from .wav import TARGET_SAMPLE_RATE, resample_audio

logger = logging.getLogger("aava.audio.recorder")

MAX_RECORDING_SECONDS = 600.0


class RecordingError(Exception):
    def __init__(self, message_fa: str, info: AudioErrorInfo | None = None):
        super().__init__(message_fa)
        self.message_fa = message_fa
        self.info = info or AudioErrorInfo(message_fa)


class RecorderBusyError(RecordingError):
    def __init__(self) -> None:
        super().__init__("ضبط دیگری در حال انجام است.")


@dataclass
class RecordingResult:
    audio: np.ndarray = field(default_factory=lambda: np.zeros(0, dtype=np.float32))
    sample_rate: int = TARGET_SAMPLE_RATE
    raw_sample_rate: int = TARGET_SAMPLE_RATE
    duration: float = 0.0
    peak: float = 0.0
    chunks: int = 0
    device_name: str = ""
    device_key: str = ""
    device_lost: bool = False
    auto_stopped: bool = False

    @property
    def rms(self) -> float:
        if self.audio.size == 0:
            return 0.0
        return float(np.sqrt(np.mean(np.square(self.audio, dtype=np.float64))))


class AudioRecorder:
    def __init__(
        self,
        device_provider: Callable[[str | None], DeviceInfo | None] | None = None,
        stream_factory: Callable[..., Any] | None = None,
        target_sr: int = TARGET_SAMPLE_RATE,
        max_seconds: float = MAX_RECORDING_SECONDS,
    ):
        self._device_provider = device_provider or resolve_input_device
        self._stream_factory = stream_factory
        self._target_sr = target_sr
        self._max_seconds = max_seconds
        self._lock = threading.RLock()
        self._state = "idle"  # idle | starting | recording | stopping
        self._stream: Any = None
        self._token = 0
        self._chunks: list[np.ndarray] = []
        self._frames = 0
        self._capture_sr = target_sr
        self._peak = 0.0
        self._started_at = 0.0
        self._last_status = ""
        self._device_lost = False
        self._auto_stopped = False
        self._device: DeviceInfo | None = None

    # ---- introspection -------------------------------------------------
    @property
    def is_recording(self) -> bool:
        with self._lock:
            return self._state == "recording"

    @property
    def state(self) -> str:
        with self._lock:
            return self._state

    @property
    def device_lost(self) -> bool:
        with self._lock:
            return self._device_lost

    @property
    def auto_stopped(self) -> bool:
        with self._lock:
            return self._auto_stopped

    @property
    def needs_stop(self) -> bool:
        with self._lock:
            return self._state == "recording" and (self._device_lost or self._auto_stopped)

    @property
    def elapsed_seconds(self) -> float:
        with self._lock:
            if self._state != "recording":
                return 0.0
            return max(0.0, time.monotonic() - self._started_at)

    @property
    def peak(self) -> float:
        with self._lock:
            return self._peak

    @property
    def last_status(self) -> str:
        with self._lock:
            return self._last_status

    @property
    def current_device(self) -> DeviceInfo | None:
        with self._lock:
            return self._device

    # ---- callbacks -----------------------------------------------------
    def _audio_callback(self, token: int, indata, frames, time_info, status) -> None:
        try:
            with self._lock:
                if token != self._token or self._state != "recording":
                    return
                data = np.asarray(indata, dtype=np.float32)
                if data.ndim > 1:
                    mono = data[:, 0].astype(np.float32, copy=True)
                else:
                    mono = data.reshape(-1).astype(np.float32, copy=True)
                if mono.size == 0:
                    return
                if not np.all(np.isfinite(mono)):
                    mono = np.nan_to_num(mono, nan=0.0, posinf=1.0, neginf=-1.0)
                self._chunks.append(mono)
                self._frames += int(mono.size)
                peak = float(np.max(np.abs(mono)))
                if peak > self._peak:
                    self._peak = peak
                if status:
                    self._last_status = str(status)
                if self._frames >= int(self._max_seconds * self._capture_sr):
                    self._auto_stopped = True
        except Exception:  # never let an exception escape into PortAudio
            logger.exception("audio_callback_error")

    def _finished_callback(self, token: int) -> None:
        with self._lock:
            if token != self._token or self._state != "recording":
                return
            # The stream ended without stop() being called: unplugged/disabled mic.
            self._device_lost = True

    # ---- lifecycle -----------------------------------------------------
    def _make_stream(self, **kwargs):
        if self._stream_factory is None:
            import sounddevice as sd

            factory = sd.InputStream
        else:
            factory = self._stream_factory
        return factory(**kwargs)

    @staticmethod
    def _close_stream(stream: Any) -> None:
        if stream is None:
            return
        try:
            stream.stop()
        except Exception:
            pass
        try:
            stream.close()
        except Exception:
            pass

    def start(self, device_key: str | None = None) -> DeviceInfo:
        with self._lock:
            if self._state != "idle":
                raise RecorderBusyError()
            self._state = "starting"
            self._token += 1
            token = self._token
            self._chunks = []
            self._frames = 0
            self._peak = 0.0
            self._last_status = ""
            self._device_lost = False
            self._auto_stopped = False
            self._started_at = time.monotonic()
            self._device = None

        try:
            device = self._device_provider(device_key)
            if device is None:
                raise RecordingError(
                    "هیچ میکروفونی در دسترس نیست. اتصال میکروفون را بررسی کنید و دسترسی میکروفون را در تنظیمات ویندوز فعال کنید.",
                    AudioErrorInfo("هیچ میکروفونی در دسترس نیست.", open_privacy=True),
                )
            try:
                default_sr = int(round(float(device.default_samplerate)))
            except Exception:
                default_sr = 48000
            candidates: list[int] = []
            for sr in (default_sr, TARGET_SAMPLE_RATE, 44100, 48000):
                if sr > 0 and sr not in candidates:
                    candidates.append(sr)

            last_exc: Exception | None = None
            opened: Any = None
            opened_sr = 0
            for sr in candidates:
                callback = lambda indata, frames, time_info, status, t=token: self._audio_callback(  # noqa: E731
                    t, indata, frames, time_info, status
                )
                finished = lambda t=token: self._finished_callback(t)  # noqa: E731
                stream = None
                try:
                    stream = self._make_stream(
                        device=device.index,
                        channels=1,
                        samplerate=sr,
                        dtype="float32",
                        callback=callback,
                        finished_callback=finished,
                        latency="low",
                        blocksize=0,
                    )
                    with self._lock:
                        self._stream = stream
                        self._capture_sr = sr
                        self._state = "recording"
                    stream.start()
                    opened, opened_sr = stream, sr
                    break
                except Exception as exc:
                    last_exc = exc
                    with self._lock:
                        self._state = "starting"
                        self._stream = None
                    self._close_stream(stream)

            if opened is None:
                raise RecordingError(
                    describe_audio_error(last_exc or "no input stream").message_fa,
                    describe_audio_error(last_exc or "no input stream"),
                )

            with self._lock:
                if self._state != "recording" or token != self._token:
                    # Stopped concurrently while starting.
                    raise RecordingError("شروع ضبط لغو شد.")
                self._device = device
                self._stream = opened
                self._capture_sr = opened_sr
            logger.info(
                "recording_started",
                extra={"device": device.name, "hostapi": device.hostapi_name, "sample_rate": opened_sr},
            )
            return device
        except Exception:
            with self._lock:
                if self._token == token:
                    self._state = "idle"
                    self._stream = None
            raise

    def stop(self, discard: bool = False) -> RecordingResult | None:
        with self._lock:
            if self._state != "recording":
                return None
            self._state = "stopping"
            stream = self._stream
            self._stream = None
            token = self._token

        # PortAudio calls are made outside the lock so the audio callback can finish.
        self._close_stream(stream)

        with self._lock:
            chunks = self._chunks
            frames = self._frames
            capture_sr = self._capture_sr
            peak = self._peak
            device = self._device
            lost = self._device_lost
            auto = self._auto_stopped
            status = self._last_status
            self._chunks = []
            self._frames = 0
            self._auto_stopped = False
            self._device_lost = False
            self._last_status = ""
            self._state = "idle"
            if token != self._token:  # defensive; start() cannot run while stopping
                return None

        if discard:
            logger.info("recording_discarded", extra={"chunks": len(chunks)})
            return None

        if chunks and frames > 0:
            audio = np.concatenate(chunks).astype(np.float32, copy=False)
        else:
            audio = np.zeros(0, dtype=np.float32)
        raw_duration = frames / float(capture_sr) if capture_sr else 0.0
        if audio.size and capture_sr != self._target_sr:
            audio = resample_audio(audio, capture_sr, self._target_sr)
        else:
            audio = audio.astype(np.float32, copy=False)

        result = RecordingResult(
            audio=audio,
            sample_rate=self._target_sr,
            raw_sample_rate=capture_sr,
            duration=raw_duration,
            peak=peak,
            chunks=len(chunks),
            device_name=device.name if device else "",
            device_key=device.key if device else "",
            device_lost=lost,
            auto_stopped=auto,
        )
        log = logger.info if audio.size else logger.warning
        log(
            "recording_stopped",
            extra={
                "duration_s": round(result.duration, 3),
                "raw_sr": capture_sr,
                "frames": int(audio.size),
                "chunks": len(chunks),
                "peak": round(peak, 4),
                "device_lost": lost,
                "auto_stopped": auto,
                "status": status,
            },
        )
        return result

    def discard(self) -> None:
        self.stop(discard=True)

    def force_idle(self) -> None:
        """Release any OS stream (used on shutdown and after fatal errors)."""
        self.discard()
        with self._lock:
            self._state = "idle"
            self._stream = None

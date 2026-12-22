"""WAV persistence and sample-rate conversion helpers."""
from __future__ import annotations

import logging
import wave
from pathlib import Path

import numpy as np

logger = logging.getLogger("aava.audio.wav")

TARGET_SAMPLE_RATE = 16000


def resample_audio(audio: np.ndarray, orig_sr: int, target_sr: int = TARGET_SAMPLE_RATE) -> np.ndarray:
    """Resample mono float audio. Uses soxr when available, else linear interpolation."""
    samples = np.asarray(audio, dtype=np.float32).reshape(-1)
    if samples.size == 0 or orig_sr == target_sr:
        return samples.copy()
    if orig_sr <= 0 or target_sr <= 0:
        raise ValueError("sample rates must be positive")
    samples = np.nan_to_num(samples, nan=0.0, posinf=1.0, neginf=-1.0)
    try:
        import soxr  # type: ignore

        out = soxr.resample(samples, orig_sr, target_sr, quality="HQ")
        return np.asarray(out, dtype=np.float32).reshape(-1)
    except Exception as exc:  # pragma: no cover - soxr is a normal dependency
        logger.warning("soxr_unavailable_fallback_linear", extra={"error": str(exc)})
        out_len = max(1, int(round(samples.size * target_sr / orig_sr)))
        old_x = np.linspace(0.0, 1.0, num=samples.size, endpoint=False)
        new_x = np.linspace(0.0, 1.0, num=out_len, endpoint=False)
        return np.interp(new_x, old_x, samples).astype(np.float32)


def save_wav(path: Path | str, audio: np.ndarray, sample_rate: int = TARGET_SAMPLE_RATE) -> Path:
    """Write mono 16-bit PCM WAV. Input is expected in [-1, 1] float."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    samples = np.asarray(audio, dtype=np.float32).reshape(-1)
    samples = np.nan_to_num(samples, nan=0.0, posinf=1.0, neginf=-1.0)
    pcm = np.clip(np.round(samples * 32767.0), -32768, 32767).astype("<i2")
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(int(sample_rate))
        wav.writeframes(pcm.tobytes())
    return path


def read_wav(path: Path | str) -> tuple[np.ndarray, int]:
    """Read a mono 16-bit (or 8/32-bit PCM) WAV into float32 in [-1, 1]."""
    with wave.open(str(path), "rb") as wav:
        channels = wav.getnchannels()
        width = wav.getsampwidth()
        rate = wav.getframerate()
        frames = wav.readframes(wav.getnframes())
    if not frames:
        return np.zeros(0, dtype=np.float32), rate
    if width == 2:
        data = np.frombuffer(frames, dtype="<i2").astype(np.float32) / 32768.0
    elif width == 1:
        data = (np.frombuffer(frames, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
    elif width == 4:
        data = np.frombuffer(frames, dtype="<i4").astype(np.float32) / 2147483648.0
    else:
        raise ValueError(f"unsupported WAV sample width: {width}")
    if channels > 1:
        data = data.reshape(-1, channels).mean(axis=1)
    return data.astype(np.float32), rate


def remove_file(path: Path | str | None) -> bool:
    if not path:
        return False
    try:
        Path(path).unlink()
        return True
    except FileNotFoundError:
        return False
    except OSError as exc:
        logger.warning("file_delete_failed", extra={"error": str(exc)})
        return False

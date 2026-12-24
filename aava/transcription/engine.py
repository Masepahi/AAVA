"""Faster-Whisper (CTranslate2) Persian transcription engine.

* Persian is forced with ``language="fa", task="transcribe"``; no translation.
* CUDA (float16) is used when selected and available, otherwise CPU (int8).
* Long recordings are split at low-energy pauses; live recording is never
  finalized by the engine — only when the user releases the shortcut.
* Output is normalized with :func:`normalize_persian_text`.
"""
from __future__ import annotations

import gc
import logging
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterator

import numpy as np

from ..audio.wav import TARGET_SAMPLE_RATE, resample_audio
from .hardware import prepare_cuda_dll_paths
from .normalize import normalize_persian_text

logger = logging.getLogger("aava.transcription.engine")

PERSIAN_LANGUAGE = "fa"
MIN_SPEECH_SECONDS = 0.25
SPEECH_RMS_THRESHOLD = 0.002
SPEECH_PEAK_THRESHOLD = 0.004
CHUNK_TARGET_SECONDS = 20.0
CHUNK_MAX_SECONDS = 27.0
CHUNK_SEARCH_SECONDS = 4.5
CHUNK_FRAME_SECONDS = 0.05
CHUNK_QUIET_RMS = 0.012


class TranscriptionError(Exception):
    def __init__(self, message_fa: str, detail: str = "", code: str = "transcription_failed"):
        super().__init__(detail or message_fa)
        self.message_fa = message_fa
        self.detail = detail
        self.code = code


@dataclass
class TranscriptionResult:
    text: str = ""
    raw_text: str = ""
    duration: float = 0.0
    processing_seconds: float = 0.0
    chunks: int = 0
    device: str = "cpu"
    compute_type: str = ""
    model: str = ""
    requested_mode: str = "auto"
    language: str = PERSIAN_LANGUAGE
    empty_reason: str | None = None
    segments: int = 0


def _frame_rms(samples: np.ndarray, frame_len: int) -> np.ndarray:
    count = samples.size // frame_len
    if count <= 0:
        return np.zeros(0, dtype=np.float32)
    frames = samples[: count * frame_len].reshape(count, frame_len).astype(np.float32, copy=False)
    return np.sqrt(np.mean(np.square(frames, dtype=np.float64), axis=1)).astype(np.float32)


def has_speech(audio: np.ndarray, sample_rate: int = TARGET_SAMPLE_RATE) -> bool:
    """Cheap energy gate that detects silence without trimming any speech."""
    samples = np.asarray(audio, dtype=np.float32).reshape(-1)
    if samples.size == 0:
        return False
    if not np.all(np.isfinite(samples)):
        samples = np.nan_to_num(samples, nan=0.0, posinf=0.0, neginf=0.0)
    peak = float(np.max(np.abs(samples)))
    if peak < SPEECH_PEAK_THRESHOLD:
        return False
    frame_len = max(1, int(sample_rate * 0.02))
    rms = _frame_rms(samples, frame_len)
    return bool(rms.size and float(np.max(rms)) >= SPEECH_RMS_THRESHOLD)


def split_audio_chunks(
    audio: np.ndarray,
    sample_rate: int = TARGET_SAMPLE_RATE,
    target_seconds: float = CHUNK_TARGET_SECONDS,
    max_seconds: float = CHUNK_MAX_SECONDS,
    search_seconds: float = CHUNK_SEARCH_SECONDS,
    frame_seconds: float = CHUNK_FRAME_SECONDS,
    quiet_rms: float = CHUNK_QUIET_RMS,
) -> Iterator[np.ndarray]:
    """Yield contiguous chunks, splitting long audio at low-energy pauses.

    Short recordings are yielded untouched, including leading/trailing audio.
    No samples are removed, so soft word onsets and endings are never trimmed.
    """
    samples = np.asarray(audio, dtype=np.float32).reshape(-1)
    total = int(samples.size)
    if total == 0:
        return
    max_len = int(max_seconds * sample_rate)
    if total <= max_len:
        yield samples
        return

    target_len = int(target_seconds * sample_rate)
    search_len = int(search_seconds * sample_rate)
    frame_len = max(1, int(frame_seconds * sample_rate))
    pos = 0
    while total - pos > max_len:
        region_start = pos + max(0, target_len - search_len)
        region_end = min(total, region_start + 2 * search_len)
        region = samples[region_start:region_end]
        n_frames = region.size // frame_len
        split = pos + target_len
        if n_frames > 0:
            frames = region[: n_frames * frame_len].reshape(n_frames, frame_len)
            energies = np.sqrt(np.mean(np.square(frames, dtype=np.float64), axis=1))
            relative_target = (pos + target_len - region_start) / float(frame_len)
            centers = np.arange(n_frames) + 0.5
            quiet = np.where(energies < quiet_rms)[0]
            if quiet.size:
                # Any real pause is equally safe; choose the one nearest target.
                idx = int(quiet[np.argmin(np.abs(centers[quiet] - relative_target))])
            else:
                best = float(np.min(energies))
                candidates = np.where(energies <= best * 1.10 + 1e-9)[0]
                idx = int(candidates[np.argmin(np.abs(centers[candidates] - relative_target))])
            candidate = region_start + idx * frame_len + frame_len // 2
            # Never create a tiny chunk or fail to make progress.
            if pos + frame_len <= candidate <= total - frame_len:
                split = candidate
        if split <= pos or split >= total:
            split = min(total, pos + target_len)
        yield samples[pos:split]
        pos = split
    if pos < total:
        yield samples[pos:total]


class WhisperEngine:
    def __init__(self, model_dir: Path | str, model_id: str, mode: str = "auto", hotwords: str = ""):
        self.model_dir = Path(model_dir)
        self.model_id = model_id
        self.mode = mode if mode in ("auto", "cuda", "cpu") else "auto"
        self.hotwords = hotwords or ""
        self._model = None
        self.device_used: str | None = None
        self.compute_type: str | None = None
        self.fallback_used = False
        self.fallback_reason: str | None = None
        self.load_seconds = 0.0

    @property
    def loaded(self) -> bool:
        return self._model is not None

    @property
    def cpu_threads(self) -> int:
        return max(1, min(8, os.cpu_count() or 4))

    @property
    def cuda_compute_type(self) -> str:
        # Full Large V3 is ~3 GB in float16; int8 weights keep it comfortably
        # inside 8 GB GPUs (e.g. RTX 4060) and faster, with better accuracy
        # than Turbo for fast Persian speech. Other models use float16.
        return "int8_float16" if self.model_id == "large-v3" else "float16"

    def _cuda_count(self) -> int:
        prepare_cuda_dll_paths()
        try:
            import ctranslate2  # type: ignore

            return int(ctranslate2.get_cuda_device_count())
        except Exception as exc:
            logger.warning("cuda_probe_failed", extra={"error": str(exc)})
            return 0

    def load(self) -> "WhisperEngine":
        if self._model is not None:
            return self
        if not self.model_dir.is_dir() or not (self.model_dir / "model.bin").is_file():
            raise TranscriptionError(
                "مدل گفتار هنوز دریافت نشده است. در پنجره آوا روی «دریافت مدل» بزنید.",
                f"model directory missing or incomplete: {self.model_dir}",
                code="model_missing",
            )
        prepare_cuda_dll_paths()
        start = time.perf_counter()
        cuda_available = self._cuda_count() > 0

        attempts: list[tuple[str, str, str | None]] = []
        cuda_compute = self.cuda_compute_type
        cuda_attempts: list[tuple[str, str, str | None]] = [("cuda", cuda_compute, None)]
        if cuda_compute != "float16":
            # If the low-memory quantized load fails for any reason, still try
            # full-precision CUDA before giving up on the GPU.
            cuda_attempts.append(("cuda", "float16", None))
        if self.mode == "cpu":
            attempts.append(("cpu", "int8", None))
        elif self.mode == "cuda":
            if cuda_available:
                attempts.extend(cuda_attempts)
                attempts.append(("cpu", "int8", "cuda_load_failed"))
            else:
                attempts.append(("cpu", "int8", "cuda_unavailable"))
        else:  # auto
            if cuda_available:
                attempts.extend(cuda_attempts)
                attempts.append(("cpu", "int8", "cuda_load_failed"))
            else:
                attempts.append(("cpu", "int8", None))

        from faster_whisper import WhisperModel  # lazy, heavy import

        errors: list[str] = []
        for device, compute_type, fallback_reason in attempts:
            attempt_start = time.perf_counter()
            try:
                logger.info("whisper_model_loading", extra={
                    "model": self.model_id, "device": device, "compute_type": compute_type,
                    "requested_mode": self.mode,
                })
                model = WhisperModel(
                    str(self.model_dir),
                    device=device,
                    compute_type=compute_type,
                    device_index=0,
                    cpu_threads=self.cpu_threads,
                    num_workers=1,
                    local_files_only=True,
                )
                self._model = model
                self.device_used = device
                self.compute_type = compute_type
                requested_device = "cpu" if self.mode == "cpu" else "cuda"
                self.fallback_used = device != requested_device
                if self.mode == "auto" and not cuda_available:
                    # Auto on a CPU-only machine is not a fallback; it is the plan.
                    self.fallback_used = False
                self.fallback_reason = fallback_reason
                self.load_seconds = time.perf_counter() - start
                logger.info("whisper_model_ready", extra={
                    "model": self.model_id, "device": device, "compute_type": compute_type,
                    "fallback": self.fallback_used, "fallback_reason": fallback_reason,
                    "load_seconds": round(self.load_seconds, 2),
                })
                return self
            except Exception as exc:
                errors.append(f"{device}/{compute_type}: {exc}")
                logger.warning("whisper_model_load_attempt_failed", extra={
                    "model": self.model_id, "device": device, "compute_type": compute_type,
                    "error": str(exc), "attempt_seconds": round(time.perf_counter() - attempt_start, 2),
                })
                gc.collect()
                continue

        detail = " | ".join(errors)
        raise TranscriptionError(
            "بارگذاری موتور تبدیل گفتار ناموفق بود. پردازش با CPU نیز ممکن نشد؛ فایل‌های مدل را بررسی کنید یا مدل را دوباره دریافت کنید.",
            detail,
            code="engine_load",
        )

    def unload(self) -> None:
        self._model = None
        gc.collect()

    def transcribe(self, audio: np.ndarray, sample_rate: int = TARGET_SAMPLE_RATE) -> TranscriptionResult:
        if self._model is None or self.device_used is None:
            raise TranscriptionError(
                "موتور تبدیل گفتار هنوز آماده نیست.", "engine not loaded", code="engine_load"
            )
        samples = np.asarray(audio, dtype=np.float32).reshape(-1)
        if sample_rate != TARGET_SAMPLE_RATE:
            samples = resample_audio(samples, sample_rate, TARGET_SAMPLE_RATE)
        if samples.size:
            samples = np.nan_to_num(samples, nan=0.0, posinf=1.0, neginf=-1.0)
        duration = samples.size / float(TARGET_SAMPLE_RATE)
        base = TranscriptionResult(
            duration=duration,
            device=self.device_used,
            compute_type=self.compute_type or "",
            model=self.model_id,
            requested_mode=self.mode,
        )
        if duration < MIN_SPEECH_SECONDS:
            base.empty_reason = "too_short"
            return base
        if not has_speech(samples, TARGET_SAMPLE_RATE):
            base.empty_reason = "silence"
            return base

        started = time.perf_counter()
        raw_parts: list[str] = []
        segment_count = 0
        chunk_count = 0
        try:
            for chunk in split_audio_chunks(samples, TARGET_SAMPLE_RATE):
                if chunk.size == 0:
                    continue
                chunk_count += 1
                kwargs = dict(
                    language=PERSIAN_LANGUAGE,
                    task="transcribe",
                    beam_size=5,
                    best_of=5,
                    patience=1.0,
                    # Fixed greedy temperature avoids slow, non-deterministic
                    # sampling fallbacks that can drop repeated sentences.
                    temperature=0.0,
                    condition_on_previous_text=False,
                    vad_filter=False,
                    without_timestamps=True,
                    no_speech_threshold=0.6,
                    compression_ratio_threshold=2.4,
                    log_prob_threshold=-1.0,
                )
                hotwords = (self.hotwords or "").strip()
                if hotwords:
                    # faster-whisper 1.2 expects a single string of words/phrases.
                    kwargs["hotwords"] = " ".join(hotwords.split())
                segments, info = self._model.transcribe(chunk, **kwargs)
                if getattr(info, "language", PERSIAN_LANGUAGE) not in (None, PERSIAN_LANGUAGE):
                    logger.warning("unexpected_language_info", extra={"language": getattr(info, "language", "")})
                part_parts: list[str] = []
                for segment in segments:
                    segment_count += 1
                    piece = (segment.text or "").strip()
                    if piece:
                        part_parts.append(piece)
                if part_parts:
                    raw_parts.append(" ".join(part_parts))
        except TranscriptionError:
            raise
        except Exception as exc:
            logger.exception("transcription_failed")
            raise TranscriptionError(
                "تبدیل گفتار به متن ناموفق بود. صدا برای تلاش دوباره نگه داشته شد.",
                str(exc),
                code="transcription_failed",
            ) from exc

        raw_text = " ".join(part for part in raw_parts if part).strip()
        normalized = normalize_persian_text(raw_text)
        result = TranscriptionResult(
            text=normalized,
            raw_text=raw_text,
            duration=duration,
            processing_seconds=time.perf_counter() - started,
            chunks=chunk_count,
            device=self.device_used,
            compute_type=self.compute_type or "",
            model=self.model_id,
            requested_mode=self.mode,
            language=PERSIAN_LANGUAGE,
            segments=segment_count,
        )
        if not normalized or not any(ch.isalnum() for ch in normalized):
            result.text = ""
            result.empty_reason = "empty" if not raw_text else "no_speech"
        logger.info("transcription_complete", extra={
            "model": self.model_id,
            "device": self.device_used,
            "compute_type": self.compute_type,
            "duration_s": round(duration, 2),
            "processing_s": round(result.processing_seconds, 2),
            "chunks": chunk_count,
            "segments": segment_count,
            "chars": len(result.text),
            "empty_reason": result.empty_reason,
        })
        return result

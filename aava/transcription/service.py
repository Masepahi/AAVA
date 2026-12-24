"""Serial background worker + persistent Whisper service.

All model loading and transcription runs on one daemon worker thread, which
guarantees the CTranslate2 model is never used concurrently or reloaded for
every recording. Callbacks run on that worker thread; the GUI controller
re-emits them as Qt signals so widgets are only touched on the main thread.
"""
from __future__ import annotations

import gc
import logging
import queue
import threading
from typing import Any, Callable

from .engine import WhisperEngine, TranscriptionError
from .models import ModelManager

logger = logging.getLogger("aava.transcription.service")


class SerialWorker:
    def __init__(self, name: str):
        self._queue: queue.Queue = queue.Queue()
        self._thread = threading.Thread(target=self._run, name=name, daemon=True)
        self._closed = False
        self._thread.start()

    def submit(self, fn: Callable[[], Any], callback: Callable[[bool, Any], None] | None = None) -> None:
        if self._closed:
            raise RuntimeError("worker is closed")
        self._queue.put((fn, callback))

    def _run(self) -> None:
        while True:
            item = self._queue.get()
            if item is None:
                return
            fn, callback = item
            ok = True
            payload: Any = None
            try:
                payload = fn()
            except Exception as exc:
                ok = False
                payload = exc
                if isinstance(exc, TranscriptionError):
                    logger.warning("worker_job_failed", extra={"code": exc.code, "detail": exc.detail[:500]})
                else:
                    logger.exception("worker_job_crashed")
            if callback is not None:
                try:
                    callback(ok, payload)
                except Exception:
                    logger.exception("worker_callback_failed")

    def shutdown(self, discard_pending: bool = True) -> None:
        if self._closed:
            return
        self._closed = True
        if discard_pending:
            while True:
                try:
                    queued = self._queue.get_nowait()
                except queue.Empty:
                    break
                if queued is None:
                    self._queue.put(None)
                    return
        self._queue.put(None)


class WhisperService:
    def __init__(
        self,
        models: ModelManager,
        mode: str = "auto",
        model: str = "large-v3-turbo",
        on_event: Callable[[dict[str, Any]], None] | None = None,
        engine_factory: Callable[[Any, str, str], WhisperEngine] | None = None,
        hotwords: str = "",
    ):
        self._models = models
        self._lock = threading.RLock()
        self._mode = mode if mode in ("auto", "cuda", "cpu") else "auto"
        self._model = model
        self._hotwords = hotwords or ""
        self._engine = None
        self._on_event = on_event
        self._engine_factory = engine_factory or (lambda path, model_id, mode_: WhisperEngine(path, model_id, mode_))
        self._worker = SerialWorker("aava-whisper")

    # ---- configuration ------------------------------------------------
    def configure(self, mode: str, model: str, hotwords: str | None = None) -> None:
        with self._lock:
            self._mode = mode if mode in ("auto", "cuda", "cpu") else "auto"
            self._model = model
            if hotwords is not None:
                self._hotwords = hotwords or ""

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            engine = self._engine
            mode, model = self._mode, self._model
        return {
            "loaded": bool(engine and engine.loaded),
            "model": engine.model_id if engine else model,
            "configured_model": model,
            "requested_mode": mode,
            "device": engine.device_used if engine else None,
            "compute_type": engine.compute_type if engine else None,
            "fallback": engine.fallback_used if engine else False,
            "fallback_reason": engine.fallback_reason if engine else None,
        }

    # ---- events -------------------------------------------------------
    def _notify(self, event_type: str, **fields: Any) -> None:
        if self._on_event is None:
            return
        event = {"type": event_type, **fields}
        try:
            self._on_event(event)
        except Exception:
            logger.exception("service_event_callback_failed")

    # ---- engine lifecycle (worker thread only) ------------------------
    def _ensure_engine(self) -> WhisperEngine:
        for _ in range(3):
            with self._lock:
                mode, model = self._mode, self._model
                hotwords = self._hotwords
                engine = self._engine
            if engine is not None and engine.loaded and engine.mode == mode and engine.model_id == model:
                engine.hotwords = hotwords
                return engine

            if not self._models.is_installed(model):
                err = TranscriptionError(
                    "مدل گفتار هنوز دریافت نشده است. در پنجره آوا روی «دریافت مدل» بزنید.",
                    f"model not installed: {model}",
                    code="model_missing",
                )
                self._notify("engine_failed", model=model, requested_mode=mode, code=err.code, message=err.message_fa)
                raise err

            if engine is not None:
                engine.unload()
                with self._lock:
                    if self._engine is engine:
                        self._engine = None
                gc.collect()

            self._notify("engine_loading", model=model, requested_mode=mode)
            try:
                new_engine = self._engine_factory(self._models.model_dir(model), model, mode)
                new_engine.hotwords = hotwords
                new_engine.load()
            except Exception as exc:
                if isinstance(exc, TranscriptionError):
                    err = exc
                else:
                    err = TranscriptionError(
                        "بارگذاری موتور تبدیل گفتار ناموفق بود. پردازش با CPU نیز ممکن نشد؛ فایل‌های مدل را بررسی کنید.",
                        str(exc),
                        code="engine_load",
                    )
                self._notify("engine_failed", model=model, requested_mode=mode, code=err.code, message=err.message_fa)
                raise err

            with self._lock:
                still_current = (self._mode == mode and self._model == model)
                if still_current:
                    self._engine = new_engine
            if still_current:
                self._notify(
                    "engine_ready",
                    model=model,
                    requested_mode=mode,
                    device=new_engine.device_used,
                    compute_type=new_engine.compute_type,
                    fallback=new_engine.fallback_used,
                    fallback_reason=new_engine.fallback_reason,
                )
                logger.info("transcription_engine_ready", extra={
                    "model": model, "requested_mode": mode, "device": new_engine.device_used,
                    "compute_type": new_engine.compute_type, "fallback": new_engine.fallback_used,
                })
                return new_engine
            new_engine.unload()
            logger.info("transcription_engine_discarded_config_changed", extra={"model": model})

        raise TranscriptionError(
            "تنظیمات پردازش پشت سر هم تغییر کرد؛ لطفاً دوباره تلاش کنید.",
            "configuration changed while loading engine",
            code="config_changed",
        )

    # ---- public async API ---------------------------------------------
    def preload_async(self) -> None:
        """Warm the model in the background; failures are reported as events."""
        def job():
            self._ensure_engine()
            return True

        self._worker.submit(job, lambda ok, payload: None)

    def transcribe_async(self, audio, callback: Callable[[bool, Any], None]) -> None:
        """Queue an utterance behind any in-flight work; callback(ok, result|error)."""
        def job():
            engine = self._ensure_engine()
            return engine.transcribe(audio)

        self._worker.submit(job, callback)

    def shutdown(self) -> None:
        self._worker.shutdown(discard_pending=True)

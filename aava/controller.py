"""Application controller: coordinates PTT, audio, transcription, injection and UI."""
from __future__ import annotations

import json
import logging
import os
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

import numpy as np
from PySide6.QtCore import QObject, QTimer, Signal, Slot

from .audio.devices import (
    DeviceInfo,
    default_input_device,
    find_input_device,
    list_input_devices,
)
from .audio.recorder import (
    AudioRecorder,
    RecordingError,
    RecorderBusyError,
    RecordingResult,
)
from .audio.wav import TARGET_SAMPLE_RATE, read_wav, remove_file, resample_audio, save_wav
from .keyboard.hook import KeyboardHook
from .keyboard.shortcuts import (
    ACTIVATION_DOUBLE_TAP_ESC,
    ACTIVATION_HOLD,
    activation_mode_label_fa,
    get_shortcut,
    shortcut_label_fa,
    trigger_instruction_fa,
)
from .logging_setup import log_event
from .paths import AppPaths
from .settings import Settings, SettingsStore, VALID_SHORTCUTS
from .settings.startup import StartupManager
from .text_injection import (
    InjectionOutcome,
    inject_text,
    get_foreground_window,
)
from .transcription.engine import (
    MIN_SPEECH_SECONDS,
    TranscriptionError,
    TranscriptionResult,
    has_speech,
)
from .transcription.hardware import HardwareInfo
from .transcription.models import MODEL_SPECS, ModelManager, get_spec
from .transcription.service import WhisperService

logger = logging.getLogger("aava.controller")

RECORDING_OVERLAY_HOLD = "در حال ضبط…"
RECORDING_OVERLAY_DOUBLE_TAP = "در حال ضبط… — برای پایان Esc بزنید"
ACCURACY_UPGRADE_MODEL = "large-v3"


def _clone_engine_state(state: dict[str, Any]) -> dict[str, Any]:
    return dict(state)


class AppController(QObject):
    # Thread-safe bridge signals
    ptt_pressed = Signal()
    ptt_released = Signal()
    ptt_cancelled = Signal()
    engine_event = Signal(object)
    job_completed = Signal(object)
    job_failed = Signal(object)
    job_empty = Signal(object)

    # UI signals (always emitted on the GUI thread)
    overlay_requested = Signal(str, str)
    notification_requested = Signal(str, str, bool, bool)
    state_changed = Signal()
    show_window_requested = Signal()
    hide_main_requested = Signal()
    download_finished = Signal(bool, str, str)

    def __init__(
        self,
        paths: AppPaths,
        store: SettingsStore,
        models: ModelManager,
        startup: StartupManager,
        hardware: HardwareInfo,
        *,
        hook: KeyboardHook | None = None,
        recorder: AudioRecorder | None = None,
        engine_factory: Callable[[Any, str, str], Any] | None = None,
        inject_fn: Callable[[str, int | None], InjectionOutcome] | None = None,
        foreground_fn: Callable[[], int] | None = None,
        save_wav_fn: Callable[..., Any] = save_wav,
        read_wav_fn: Callable[..., Any] = read_wav,
        clock: Callable[[], float] = time.monotonic,
        device_lister: Callable[[], list[DeviceInfo]] | None = None,
        install_hook: bool = True,
        parent: QObject | None = None,
    ):
        super().__init__(parent)
        self.paths = paths
        self.store = store
        self.models = models
        self.startup = startup
        self.hardware = hardware
        self.settings: Settings = store.current.validated()
        # The installer can pre-register auto-start before settings.json exists;
        # reflect that in the first saved settings so the Settings checkbox is truthful.
        if not store.existed and not self.settings.run_at_startup:
            try:
                if startup.is_enabled():
                    self.settings = store.save(
                        Settings(**{**self.settings.to_dict(), "run_at_startup": True})
                    )
            except Exception:
                logger.warning("startup_state_detection_failed")
        self._clock = clock
        self._inject_fn = inject_fn or inject_text
        self._foreground_fn = foreground_fn or get_foreground_window
        self._save_wav_fn = save_wav_fn
        self._read_wav_fn = read_wav_fn
        self._device_lister = device_lister or list_input_devices
        self.recorder = recorder or AudioRecorder()
        self._install_hook = install_hook
        self._use_hook = bool(install_hook or hook is not None)
        if hook is None and install_hook:
            hook = KeyboardHook(
                shortcut_id=self.settings.shortcut,
                activation_mode=self.settings.activation_mode,
                on_press=self.ptt_pressed.emit,
                on_release=self.ptt_released.emit,
                on_cancel=self.ptt_cancelled.emit,
            )
        self.hook = hook
        self._hook_running = False

        self.service = WhisperService(
            models,
            mode=self.settings.processing_mode,
            model=self.settings.model,
            on_event=self.engine_event.emit,
            engine_factory=engine_factory,
            hotwords=self.settings.hotwords,
        )

        self._devices: list[DeviceInfo] = []
        self._recording = False
        self._recording_started = 0.0
        self._processing_count = 0
        self._next_job_id = 0
        self._active_jobs: set[int] = set()
        self._retry_in_progress = False
        self._pending_info: dict[str, Any] | None = None
        self._mic_test_active = False
        self._mic_test_started = 0.0
        self._mic_test_deadline = 0.0
        self._last_message = ""
        self._last_error_privacy = False
        self._last_result: dict[str, Any] | None = None
        self._last_mic_test: dict[str, Any] | None = None
        self._engine_state: dict[str, Any] = {"state": "pending"}
        self._fallback_notified: set[tuple[str, str]] = set()
        self._download_thread: threading.Thread | None = None
        self._download_model: str | None = None
        self._download_result: tuple[bool, str] | None = None
        self._download_bytes = 0
        self._upgrade_target: str | None = None
        self._started = False
        self._shutting_down = False

        self._ui_timer = QTimer(self)
        self._ui_timer.setInterval(50)
        self._ui_timer.timeout.connect(self._on_ui_tick)
        self._download_timer = QTimer(self)
        self._download_timer.setInterval(350)
        self._download_timer.timeout.connect(self._on_download_tick)

        self.ptt_pressed.connect(self._on_ptt_pressed)
        self.ptt_released.connect(self._on_ptt_released)
        self.ptt_cancelled.connect(self._on_ptt_cancelled)
        self.engine_event.connect(self._handle_engine_event)
        self.job_completed.connect(self._on_job_completed)
        self.job_failed.connect(self._on_job_failed)
        self.job_empty.connect(self._on_job_empty)

        self._refresh_pending_info()
        self._engine_state = self._initial_engine_state()

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------
    def _initial_engine_state(self) -> dict[str, Any]:
        if not self.models.is_installed(self.settings.model):
            return {"state": "missing", "model": self.settings.model}
        return {"state": "pending", "model": self.settings.model}

    def start(self) -> None:
        if self._started:
            return
        self._started = True
        self._cleanup_startup_files()
        self.refresh_devices()
        log_event(logger, logging.INFO, "app_started", settings=self.settings.to_dict(),
                  cuda=self.hardware.cuda_available, recommended=self.hardware.recommended_model)

        if self.settings.run_at_startup:
            ok, msg = self.startup.set_enabled(True)
            if not ok:
                logger.warning("startup_reconcile_failed", extra={"error": msg})
                # The registry is the source of truth if Windows refuses the write.
                try:
                    self.settings = self.store.save(
                        Settings(**{**self.settings.to_dict(), "run_at_startup": False})
                    )
                except OSError:
                    pass
                self._last_message = msg
                self.notification_requested.emit("آوا", msg, True, False)

        if self.hook is not None and self._install_hook:
            try:
                self.hook.start()
                self._hook_running = True
            except Exception as exc:
                logger.exception("keyboard_hook_start_failed")
                self._last_message = (
                    "ثبت میانبر سراسری ناموفق بود. برنامه دیگری ممکن است کلید را گرفته باشد؛ "
                    "آوا را دوباره اجرا کنید یا میانبر دیگری انتخاب کنید."
                )
                self.notification_requested.emit("آوا", self._last_message, True, False)
        self._ui_timer.start()
        if self.models.is_installed(self.settings.model):
            QTimer.singleShot(700, self._preload_model)
        self.state_changed.emit()

    def shutdown(self) -> None:
        if self._shutting_down:
            return
        self._shutting_down = True
        logger.info("app_shutdown_begin")
        self._ui_timer.stop()
        self._download_timer.stop()
        if self.hook is not None and self._hook_running:
            try:
                self.hook.stop()
            except Exception:
                logger.exception("keyboard_hook_stop_failed")
            self._hook_running = False
        try:
            if self.recorder.is_recording or self.recorder.state != "idle":
                self.recorder.force_idle()
        except Exception:
            logger.exception("recorder_force_idle_failed")
        self._recording = False
        self._mic_test_active = False
        try:
            self.service.shutdown()
        except Exception:
            logger.exception("service_shutdown_failed")
        # Temporary recordings are never kept after shutdown; failed pending audio
        # is retained separately for an explicit retry.
        self._clear_temp_dir()
        logger.info("app_shutdown_complete")

    def _preload_model(self) -> None:
        if self._shutting_down:
            return
        if not self.models.is_installed(self.settings.model):
            self._engine_state = {"state": "missing", "model": self.settings.model}
            self.state_changed.emit()
            return
        self.service.configure(self.settings.processing_mode, self.settings.model)
        self.service.preload_async()

    # ------------------------------------------------------------------
    # Files and temporary audio
    # ------------------------------------------------------------------
    @property
    def failed_audio_path(self) -> Path:
        return self.paths.pending_dir / "last_failed.wav"

    @property
    def failed_meta_path(self) -> Path:
        return self.paths.pending_dir / "last_failed.json"

    def _pending_available(self) -> bool:
        return self.failed_audio_path.is_file()

    def _read_meta(self, path: Path) -> dict[str, Any] | None:
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
            return data if isinstance(data, dict) else None
        except (OSError, ValueError):
            return None

    def _refresh_pending_info(self) -> None:
        if self._pending_available():
            meta = self._read_meta(self.failed_meta_path) or {}
            self._pending_info = meta
        else:
            self._pending_info = None

    def _cleanup_startup_files(self) -> None:
        self._clear_temp_dir()
        # Failed recordings are kept for retry but expire after seven days.
        try:
            if self.failed_audio_path.is_file():
                age = time.time() - self.failed_audio_path.stat().st_mtime
                if age > 7 * 24 * 3600:
                    remove_file(self.failed_audio_path)
                    remove_file(self.failed_meta_path)
                    logger.info("stale_pending_audio_removed")
            self._refresh_pending_info()
        except OSError as exc:
            logger.warning("pending_cleanup_failed", extra={"error": str(exc)})

    def _clear_temp_dir(self) -> None:
        removed = 0
        try:
            for path in self.paths.temp_dir.glob("*"):
                if path.is_file():
                    try:
                        path.unlink()
                        removed += 1
                    except OSError:
                        pass
        except OSError:
            pass
        if removed:
            logger.info("temporary_audio_cleaned", extra={"files": removed})

    @staticmethod
    def _remove_file(path: str | Path | None) -> None:
        if not path:
            return
        try:
            Path(path).unlink()
        except FileNotFoundError:
            pass
        except OSError as exc:
            logger.warning("temporary_audio_delete_failed", extra={"error": str(exc)})

    def _delete_pending_audio(self) -> None:
        self._remove_file(self.failed_audio_path)
        self._remove_file(self.failed_meta_path)

    def _retain_failed_audio(self, source: str | None, duration: float, reason: str) -> bool:
        """Move a failed recording to pending storage. Runs on the worker thread."""
        pending = self.failed_audio_path
        src = Path(source) if source else None
        if src is not None and src.is_file() and src.resolve() != pending.resolve():
            try:
                pending.parent.mkdir(parents=True, exist_ok=True)
                os.replace(src, pending)
            except OSError as exc:
                logger.warning("pending_audio_move_failed", extra={"error": str(exc)})
                return pending.is_file()
        if not pending.is_file():
            return False
        try:
            meta = {
                "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "duration_s": round(float(duration), 3),
                "reason": reason,
                "model": self.settings.model,
            }
            tmp = self.failed_meta_path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, self.failed_meta_path)
        except OSError as exc:
            logger.warning("pending_meta_write_failed", extra={"error": str(exc)})
        return True

    # ------------------------------------------------------------------
    # Device state
    # ------------------------------------------------------------------
    def refresh_devices(self) -> list[DeviceInfo]:
        try:
            self._devices = list(self._device_lister())
        except Exception as exc:
            logger.warning("device_list_failed", extra={"error": str(exc)})
            self._devices = []
        return list(self._devices)

    def device_list(self) -> list[DeviceInfo]:
        return list(self._devices)

    # ------------------------------------------------------------------
    # UI state snapshot
    # ------------------------------------------------------------------
    def _download_percent(self) -> int:
        if not self._download_model:
            return 0
        try:
            approx = max(1, get_spec(self._download_model).approx_bytes)
            return max(0, min(99, int(self._download_bytes * 100 / approx)))
        except Exception:
            return 0

    def ui_state(self) -> dict[str, Any]:
        s = self.settings
        installed = self.models.is_installed(s.model)
        spec = get_spec(s.model)
        dl_active = bool(self._download_thread is not None and self._download_thread.is_alive())
        dl_model = self._download_model
        dl_percent = 100 if (dl_model and not dl_active and installed and self._download_bytes) else self._download_percent()

        selected_missing = False
        if s.microphone:
            resolved = find_input_device(s.microphone, self._devices)
            selected_missing = resolved is None
            if resolved is None:
                resolved = default_input_device(self._devices)
        else:
            resolved = default_input_device(self._devices)
        has_mic = resolved is not None
        mic_label = resolved.name if resolved else "هیچ میکروفونی یافت نشد"
        mic_display = resolved.display_name if resolved else "—"

        if self._recording:
            activity = "recording"
            state_label = "در حال ضبط"
        elif self._mic_test_active:
            activity = "mic_test"
            state_label = "تست میکروفون"
        elif self._processing_count > 0:
            activity = "processing"
            state_label = "در حال پردازش"
        else:
            activity = "idle"
            state_label = "آماده"

        if self._download_model:
            dl_bytes = self._download_bytes if dl_active else 0
        else:
            dl_bytes = 0
        pending_available = self._pending_available()
        pending_duration = None
        if pending_available and self._pending_info:
            try:
                pending_duration = float(self._pending_info.get("duration_s"))
            except (TypeError, ValueError):
                pending_duration = None

        upgrade_spec = get_spec(ACCURACY_UPGRADE_MODEL)
        upgrade_installed = self.models.is_installed(ACCURACY_UPGRADE_MODEL)
        upgrade_available = bool(
            s.model == "large-v3-turbo"
            and self.hardware.cuda_available
            and s.processing_mode in ("auto", "cuda")
            and not dl_active
        )

        return {
            "activity": activity,
            "state_label_fa": state_label,
            "recording": self._recording,
            "mic_test_active": self._mic_test_active,
            "processing_count": self._processing_count,
            "recording_elapsed": max(0.0, self._clock() - self._recording_started) if self._recording else 0.0,
            "shortcut_id": s.shortcut,
            "shortcut_label_fa": shortcut_label_fa(s.shortcut),
            "shortcut_hint_fa": get_shortcut(s.shortcut).hint_fa,
            "activation_mode": s.activation_mode,
            "activation_mode_label_fa": activation_mode_label_fa(s.activation_mode),
            "activation_instruction_fa": trigger_instruction_fa(s.shortcut, s.activation_mode),
            "microphone_setting": s.microphone,
            "mic_label": mic_label,
            "mic_display": mic_display,
            "mic_connected": has_mic,
            "mic_selected_missing": selected_missing,
            "devices": list(self._devices),
            "model": s.model,
            "model_label_fa": spec.label_fa,
            "model_description_fa": spec.description_fa,
            "model_approx_label_fa": spec.approx_label_fa,
            "model_installed": installed,
            "model_dir": str(self.models.model_dir(s.model)),
            "downloading": dl_active,
            "download_model": dl_model,
            "download_percent": dl_percent,
            "download_bytes": dl_bytes,
            "download_approx_bytes": spec.approx_bytes,
            "accuracy_upgrade_available": upgrade_available,
            "accuracy_upgrade_installed": upgrade_installed,
            "accuracy_upgrade_model": ACCURACY_UPGRADE_MODEL,
            "accuracy_upgrade_label_fa": upgrade_spec.label_fa,
            "accuracy_upgrade_approx_label_fa": upgrade_spec.approx_label_fa,
            "hotwords": s.hotwords,
            "processing_mode": s.processing_mode,
            "processing_mode_label_fa": self._mode_label(),
            "engine": _clone_engine_state(self._engine_state),
            "hardware": {
                "cuda_available": self.hardware.cuda_available,
                "cuda_count": self.hardware.cuda_device_count,
                "cpu_count": self.hardware.cpu_count,
                "requested_mode": s.processing_mode,
                "effective_device": self._effective_device(),
            },
            "startup_enabled": s.run_at_startup,
            "data_dir": str(self.paths.data_dir),
            "pending_available": pending_available,
            "pending_duration": pending_duration,
            "retry_in_progress": self._retry_in_progress,
            "last_message": self._last_message,
            "last_error_privacy": self._last_error_privacy,
            "last_result": dict(self._last_result) if self._last_result else None,
            "last_mic_test": dict(self._last_mic_test) if self._last_mic_test else None,
        }

    def _effective_device(self) -> str:
        if self.settings.processing_mode == "cpu":
            return "cpu"
        if self.settings.processing_mode == "cuda":
            return "cuda" if self.hardware.cuda_available else "cpu"
        return "cuda" if self.hardware.cuda_available else "cpu"

    def _mode_label(self) -> str:
        mode = self.settings.processing_mode
        if mode == "cpu":
            return "CPU (دستی)"
        if mode == "cuda":
            if self.hardware.cuda_available:
                return f"CUDA ({self.hardware.cuda_device_count} GPU)"
            return "CPU (CUDA در دسترس نیست)"
        if self.hardware.cuda_available:
            return f"خودکار — CUDA ({self.hardware.cuda_device_count} GPU)"
        return "خودکار — CPU"

    # ------------------------------------------------------------------
    # Engine events
    # ------------------------------------------------------------------
    @Slot(object)
    def _handle_engine_event(self, event: dict[str, Any]) -> None:
        if not isinstance(event, dict):
            return
        kind = event.get("type")
        if kind == "engine_loading":
            self._engine_state = {
                "state": "loading",
                "model": event.get("model"),
                "requested_mode": event.get("requested_mode"),
            }
        elif kind == "engine_ready":
            self._engine_state = {
                "state": "ready",
                "model": event.get("model"),
                "requested_mode": event.get("requested_mode"),
                "device": event.get("device"),
                "compute_type": event.get("compute_type"),
                "fallback": bool(event.get("fallback")),
                "fallback_reason": event.get("fallback_reason"),
            }
            if self._engine_state["fallback"]:
                key = (str(event.get("model")), str(event.get("requested_mode")))
                if key not in self._fallback_notified:
                    self._fallback_notified.add(key)
                    self.notification_requested.emit(
                        "آوا",
                        "پردازش با پردازنده گرافیکی ممکن نشد؛ تبدیل گفتار با CPU انجام می‌شود.",
                        False,
                        False,
                    )
        elif kind == "engine_failed":
            self._engine_state = {
                "state": "failed",
                "model": event.get("model"),
                "requested_mode": event.get("requested_mode"),
                "code": event.get("code"),
                "message": event.get("message", "بارگذاری موتور گفتار ناموفق بود."),
            }
        self.state_changed.emit()

    # ------------------------------------------------------------------
    # Push-to-talk flow
    # ------------------------------------------------------------------
    def _notify_hook_finished(self) -> None:
        """Clear an unfulfilled double-tap/Esc interaction in the keyboard hook."""
        finish = getattr(self.hook, "interaction_finished", None) if self.hook is not None else None
        if callable(finish):
            try:
                finish()
            except Exception:
                logger.exception("hook_interaction_finished_failed")

    def _recording_overlay_message(self) -> str:
        if self.settings.activation_mode == ACTIVATION_DOUBLE_TAP_ESC:
            return RECORDING_OVERLAY_DOUBLE_TAP
        return RECORDING_OVERLAY_HOLD

    @Slot()
    def _on_ptt_pressed(self) -> None:
        if self._shutting_down:
            return
        if self._recording:
            logger.info("duplicate_ptt_press_ignored")
            return
        if not self.models.is_installed(self.settings.model):
            message = "مدل گفتار هنوز دریافت نشده است. در پنجره آوا روی «دریافت مدل» بزنید."
            self._notify_hook_finished()
            self._report_error(message, overlay=False, notify=True)
            self.show_window_requested.emit()
            return
        if self._mic_test_active:
            self._notify_hook_finished()
            self._report_error("میکروفون در حال تست است؛ لطفاً چند لحظه صبر کنید.", overlay=False, notify=False)
            return
        if self.recorder.state != "idle":
            logger.info("ptt_ignored_recorder_busy", extra={"recorder_state": self.recorder.state})
            self._notify_hook_finished()
            return
        try:
            device = self.recorder.start(self.settings.microphone)
        except RecorderBusyError:
            logger.info("duplicate_recording_prevented")
            self._notify_hook_finished()
            return
        except RecordingError as exc:
            self.refresh_devices()
            self._notify_hook_finished()
            self._report_audio_error(exc)
            return
        except Exception as exc:
            logger.exception("recording_start_failed")
            self.refresh_devices()
            self._notify_hook_finished()
            self._report_error("شروع ضبط صدا ناموفق بود. اتصال میکروفون را بررسی کنید.", overlay=True, notify=True, privacy=True)
            return

        self._recording = True
        self._recording_started = self._clock()
        self._last_error_privacy = False
        if self.settings.microphone and device is not None and device.key != self.settings.microphone:
            note = "میکروفون انتخاب‌شده در دسترس نبود؛ از میکروفون پیش‌فرض استفاده شد."
            self._last_message = note
            logger.warning("selected_microphone_missing_fallback_used")
            self.notification_requested.emit("آوا", note, False, False)
        else:
            self._last_message = ""
        self.overlay_requested.emit("recording", self._recording_overlay_message())
        self.state_changed.emit()

    @Slot()
    def _on_ptt_released(self) -> None:
        if not self._recording:
            self._notify_hook_finished()
            return
        self._finish_ptt_recording()

    @Slot()
    def _on_ptt_cancelled(self) -> None:
        if not self._recording:
            self._notify_hook_finished()
            return
        self._recording = False
        self._notify_hook_finished()
        try:
            self.recorder.discard()
        except Exception:
            logger.exception("recording_cancel_discard_failed")
            try:
                self.recorder.force_idle()
            except Exception:
                pass
        self._last_message = "ضبط لغو شد."
        self.overlay_requested.emit("info", "ضبط لغو شد.")
        logger.info("ptt_recording_cancelled")
        self.state_changed.emit()

    def _finish_ptt_recording(self) -> None:
        if not self._recording:
            return
        self._recording = False
        self._notify_hook_finished()
        started = self._recording_started
        result: RecordingResult | None = None
        try:
            result = self.recorder.stop()
        except Exception:
            logger.exception("recorder_stop_failed")
            try:
                self.recorder.force_idle()
            except Exception:
                pass
        wall = max(0.0, self._clock() - started)
        if result is None or result.audio.size == 0:
            message = "صدایی ضبط نشد. اتصال میکروفون را بررسی کنید و دوباره تلاش کنید."
            self._last_message = message
            self.refresh_devices()
            self._report_error(message, overlay=True, notify=False, privacy=True)
            return

        duration = float(result.audio.size) / float(result.sample_rate or TARGET_SAMPLE_RATE)
        if duration < MIN_SPEECH_SECONDS:
            message = "ضبط بسیار کوتاه بود؛ کلید را کمی بیشتر نگه دارید و صحبت کنید."
            self._last_message = message
            self.overlay_requested.emit("info", message)
            self.state_changed.emit()
            logger.info("recording_too_short", extra={"duration_s": round(duration, 3)})
            return

        if result.device_lost:
            self._last_message = "اتصال میکروفون هنگام ضبط قطع شد؛ بخش ضبط‌شده پردازش می‌شود."
            self.refresh_devices()
        elif result.auto_stopped:
            self._last_message = "حداکثر مدت ضبط (۱۰ دقیقه) پر شد؛ ضبط به‌صورت خودکار پایان یافت."
        else:
            self._last_message = ""

        log_event(
            logger, logging.INFO, "recording_finished",
            duration_s=round(duration, 3), wall_s=round(wall, 3),
            raw_sr=result.raw_sample_rate, chunks=result.chunks,
            peak=round(result.peak, 4), device_lost=result.device_lost,
            auto_stopped=result.auto_stopped,
        )

        self._next_job_id += 1
        job_id = self._next_job_id
        temp_path: Path | None = self.paths.temp_dir / f"recording_{job_id}_{uuid.uuid4().hex[:10]}.wav"
        try:
            self._save_wav_fn(temp_path, result.audio, TARGET_SAMPLE_RATE)
        except Exception as exc:
            logger.warning("temp_audio_save_failed", extra={"error": str(exc)})
            temp_path = None
        target = 0
        try:
            target = int(self._foreground_fn() or 0)
        except Exception:
            target = 0
        self._launch_job(
            job_id=job_id,
            audio=result.audio,
            source_path=temp_path,
            target_hwnd=target,
            duration=duration,
            is_retry=False,
            already_pending=False,
            reason="recording",
        )

    def _launch_job(
        self,
        *,
        job_id: int,
        audio: np.ndarray,
        source_path: Path | None,
        target_hwnd: int | None,
        duration: float,
        is_retry: bool,
        already_pending: bool,
        reason: str,
    ) -> None:
        self._processing_count += 1
        self._active_jobs.add(job_id)
        if is_retry:
            self._retry_in_progress = True
        self.overlay_requested.emit(
            "processing",
            "در حال تبدیل ضبط ذخیره‌شده به متن…" if is_retry else "در حال تبدیل گفتار به متن…",
        )
        self.state_changed.emit()

        def finalize(ok: bool, payload: Any) -> None:
            try:
                self._finalize_job_on_worker(
                    job_id=job_id, ok=ok, payload=payload, source_path=source_path,
                    target_hwnd=target_hwnd, duration=duration, is_retry=is_retry,
                    already_pending=already_pending, reason=reason,
                )
            except Exception as exc:  # last-resort guard: always notify the UI
                logger.exception("job_finalize_crashed")
                try:
                    self._retain_failed_audio(str(source_path) if source_path else None, duration, "finalize_error")
                except Exception:
                    pass
                self.job_failed.emit({
                    "job_id": job_id, "code": "finalize_error",
                    "message": "خطای غیرمنتظره‌ای در پردازش صدا رخ داد. صدا برای تلاش دوباره نگه داشته شد.",
                    "detail": str(exc), "duration": duration, "is_retry": is_retry,
                    "pending_available": self._pending_available(),
                })

        try:
            self.service.transcribe_async(audio, finalize)
        except Exception as exc:
            logger.exception("transcription_submit_failed")
            finalize(False, exc)

    def _finalize_job_on_worker(
        self,
        *,
        job_id: int,
        ok: bool,
        payload: Any,
        source_path: Path | None,
        target_hwnd: int | None,
        duration: float,
        is_retry: bool,
        already_pending: bool,
        reason: str,
    ) -> None:
        """Runs on the transcription worker thread: file handling + injection."""
        source = str(source_path) if source_path else None
        if not ok:
            if isinstance(payload, TranscriptionError):
                code, message, detail = payload.code, payload.message_fa, payload.detail
            else:
                code = "transcription_failed"
                message = "تبدیل گفتار به متن ناموفق بود. صدا برای تلاش دوباره نگه داشته شد."
                detail = str(payload)
            logger.warning("transcription_job_failed", extra={
                "job_id": job_id, "code": code, "detail": detail[:800], "is_retry": is_retry,
            })
            if already_pending:
                pending_ok = self._pending_available()
                pending_duration = duration if pending_ok else None
            else:
                pending_ok = self._retain_failed_audio(source, duration, code)
                # If the WAV could not be saved at all, keep any older pending file.
                pending_duration = duration if pending_ok else None
            self.job_failed.emit({
                "job_id": job_id, "code": code, "message": message, "detail": detail,
                "duration": duration, "is_retry": is_retry,
                "pending_available": pending_ok, "pending_duration": pending_duration,
            })
            return

        result = payload
        if not isinstance(result, TranscriptionResult):
            self._safe_fail_worker(job_id, "نتیجه تبدیل گفتار نامعتبر بود.", duration, is_retry, already_pending, source)
            return

        if not result.text:
            if already_pending:
                self._delete_pending_audio()
            else:
                self._remove_file(source)
            self.job_empty.emit({
                "job_id": job_id, "reason": result.empty_reason, "duration": duration,
                "processing_seconds": result.processing_seconds, "empty_reason": result.empty_reason,
                "is_retry": is_retry, "chunks": result.chunks, "device": result.device,
            })
            return

        text = result.text
        try:
            outcome = self._inject_fn(text, target_hwnd)
        except Exception as exc:
            logger.exception("text_injection_crashed")
            outcome = InjectionOutcome(
                typed=False, clipboard_ok=False, status="failed",
                message_fa="تایپ متن و کپی به کلیپ‌بورد ناموفق بود.",
            )
        # Audio is removed after a successful transcription in all cases.
        if already_pending:
            self._delete_pending_audio()
        else:
            self._remove_file(source)
        log_event(
            logger, logging.INFO, "text_processing_complete",
            job_id=job_id, chars=len(text), injection_status=outcome.status,
            typed=outcome.typed, clipboard_ok=outcome.clipboard_ok,
            device=result.device, compute_type=result.compute_type,
            model=result.model, duration_s=round(duration, 2),
            processing_s=round(result.processing_seconds, 2), chunks=result.chunks,
            chars_typed_events=outcome.sent_events,
        )
        self.job_completed.emit({
            "job_id": job_id, "is_retry": is_retry, "outcome": outcome,
            "duration": duration, "processing_seconds": result.processing_seconds,
            "device": result.device, "compute_type": result.compute_type,
            "model": result.model, "chunks": result.chunks,
            "text_chars": len(text), "raw_chars": len(result.raw_text),
            "empty_reason": None,
        })

    def _safe_fail_worker(self, job_id: int, message: str, duration: float, is_retry: bool,
                          already_pending: bool, source: str | None) -> None:
        pending_ok = self._pending_available() if already_pending else self._retain_failed_audio(source, duration, "invalid_result")
        self.job_failed.emit({
            "job_id": job_id, "code": "invalid_result", "message": message, "detail": "",
            "duration": duration, "is_retry": is_retry, "pending_available": pending_ok,
            "pending_duration": duration if pending_ok else None,
        })

    # ------------------------------------------------------------------
    # Worker result slots (GUI thread)
    # ------------------------------------------------------------------
    def _job_bookkeeping(self, payload: dict[str, Any]) -> None:
        job_id = payload.get("job_id")
        if job_id in self._active_jobs:
            self._active_jobs.discard(job_id)
            self._processing_count = max(0, self._processing_count - 1)
        if payload.get("is_retry"):
            self._retry_in_progress = False

    @Slot(object)
    def _on_job_completed(self, payload: dict[str, Any]) -> None:
        self._job_bookkeeping(payload)
        outcome: InjectionOutcome = payload["outcome"]
        self._last_error_privacy = False
        self._last_result = {
            "failed": False,
            "status": outcome.status,
            "chars": payload.get("text_chars", 0),
            "duration_s": payload.get("duration", 0.0),
            "processing_s": payload.get("processing_seconds", 0.0),
            "device": payload.get("device", ""),
            "model": payload.get("model", ""),
        }
        if outcome.status == "typed":
            self._last_message = "متن در برنامه مقصد تایپ و در کلیپ‌بورد کپی شد."
            self.overlay_requested.emit("success", "متن تایپ شد.")
            logger.info("job_completed", extra={"job_id": payload.get("job_id"), "status": outcome.status})
        elif outcome.status == "typed_no_clipboard":
            self._last_message = outcome.message_fa
            self.overlay_requested.emit("info", outcome.message_fa)
            self.notification_requested.emit("آوا", outcome.message_fa, True, False)
            logger.warning("job_completed_without_clipboard")
        else:
            self._last_message = outcome.message_fa
            is_error = outcome.status == "failed"
            self.overlay_requested.emit("error" if is_error else "info", outcome.message_fa)
            self.notification_requested.emit("آوا", outcome.message_fa, is_error, False)
            logger.info("job_completed_fallback", extra={"job_id": payload.get("job_id"), "status": outcome.status})
        self.state_changed.emit()

    @Slot(object)
    def _on_job_failed(self, payload: dict[str, Any]) -> None:
        self._job_bookkeeping(payload)
        message = payload.get("message") or "تبدیل گفتار به متن ناموفق بود."
        self._last_message = message
        self._last_error_privacy = False
        self._last_result = {
            "failed": True,
            "status": payload.get("code", "failed"),
            "chars": 0,
            "duration_s": payload.get("duration", 0.0),
            "processing_s": 0.0,
            "device": "",
            "model": self.settings.model,
        }
        if payload.get("pending_available"):
            self._pending_info = {"duration_s": payload.get("pending_duration")}
        elif payload.get("code") == "model_missing":
            self._pending_info = None
        self.overlay_requested.emit("error", message)
        self.notification_requested.emit("آوا", message, True, False)
        logger.warning("job_failed", extra={"job_id": payload.get("job_id"), "code": payload.get("code")})
        self.state_changed.emit()

    @Slot(object)
    def _on_job_empty(self, payload: dict[str, Any]) -> None:
        self._job_bookkeeping(payload)
        reason = payload.get("reason")
        if reason in ("silence", "too_short"):
            message = "صدایی برای تبدیل تشخیص داده نشد."
        else:
            message = "گفتاری برای تبدیل تشخیص داده نشد."
        self._last_message = message
        self._last_error_privacy = False
        self._last_result = {
            "failed": False,
            "status": "empty",
            "empty_reason": reason,
            "chars": 0,
            "duration_s": payload.get("duration", 0.0),
            "processing_s": payload.get("processing_seconds", 0.0),
            "device": payload.get("device", ""),
            "model": self.settings.model,
        }
        self.overlay_requested.emit("info", message)
        logger.info("job_empty", extra={"job_id": payload.get("job_id"), "reason": reason})
        self.state_changed.emit()

    # ------------------------------------------------------------------
    # Error reporting
    # ------------------------------------------------------------------
    def _report_error(self, message: str, *, overlay: bool = True, notify: bool = True, privacy: bool = False) -> None:
        self._last_message = message
        self._last_error_privacy = bool(privacy)
        if overlay:
            self.overlay_requested.emit("error", message)
        if notify:
            self.notification_requested.emit("آوا", message, True, bool(privacy))
        logger.warning("user_visible_error", extra={"privacy": bool(privacy)})
        self.state_changed.emit()

    def _report_audio_error(self, exc: RecordingError) -> None:
        self._report_error(exc.message_fa, overlay=True, notify=True, privacy=exc.info.open_privacy)

    # ------------------------------------------------------------------
    # Retry failed recording
    # ------------------------------------------------------------------
    def retry_failed(self) -> bool:
        if self._shutting_down:
            return False
        if self._retry_in_progress:
            return False
        if self._recording or self._mic_test_active:
            self._report_error("در حال ضبط هستید؛ پس از پایان ضبط دوباره تلاش کنید.", overlay=False, notify=False)
            return False
        if not self.models.is_installed(self.settings.model):
            message = "مدل گفتار هنوز دریافت نشده است. ابتدا مدل را دریافت کنید."
            self._report_error(message, overlay=True, notify=True)
            self.show_window_requested.emit()
            return False
        pending = self.failed_audio_path
        if not pending.is_file():
            self._pending_info = None
            self._report_error("ضبط ذخیره‌شده‌ای برای تلاش دوباره وجود ندارد.", overlay=False, notify=False)
            return False
        try:
            audio, sr = self._read_wav_fn(pending)
            if sr != TARGET_SAMPLE_RATE:
                audio = resample_audio(audio, sr, TARGET_SAMPLE_RATE)
            audio = np.asarray(audio, dtype=np.float32).reshape(-1)
            duration = float(audio.size) / TARGET_SAMPLE_RATE
            if audio.size == 0 or duration < MIN_SPEECH_SECONDS:
                raise ValueError("empty pending audio")
        except Exception as exc:
            logger.warning("pending_audio_unreadable", extra={"error": str(exc)})
            # Do not delete user data silently; retain the unreadable file but explain.
            self._report_error(
                "فایل ضبط ذخیره‌شده قابل خواندن نیست. می‌توانید فایل را از پوشه داده‌های آوا حذف کنید.",
                overlay=True, notify=True,
            )
            return False

        self._next_job_id += 1
        job_id = self._next_job_id
        self.hide_main_requested.emit()
        self._last_message = ""
        self._launch_job(
            job_id=job_id, audio=audio, source_path=pending, target_hwnd=None,
            duration=duration, is_retry=True, already_pending=True, reason="retry",
        )
        logger.info("retry_started", extra={"duration_s": round(duration, 2)})
        return True

    # ------------------------------------------------------------------
    # Microphone test
    # ------------------------------------------------------------------
    def start_microphone_test(self, seconds: float = 3.0) -> bool:
        if self._shutting_down:
            return False
        if self._recording:
            self._report_error("در حال ضبط هستید؛ پس از پایان ضبط تست کنید.", overlay=False, notify=False)
            return False
        if self._mic_test_active:
            return False
        try:
            self.recorder.start(self.settings.microphone)
        except RecorderBusyError:
            self._report_error("میکروفون در حال استفاده است؛ چند لحظه صبر کنید.", overlay=False, notify=False)
            return False
        except RecordingError as exc:
            self.refresh_devices()
            self._report_audio_error(exc)
            return False
        except Exception:
            logger.exception("mic_test_start_failed")
            self.refresh_devices()
            self._report_error("شروع تست میکروفون ناموفق بود.", overlay=True, notify=True, privacy=True)
            return False
        now = self._clock()
        self._mic_test_active = True
        self._mic_test_started = now
        self._mic_test_deadline = now + max(0.5, float(seconds))
        self._last_message = ""
        self._last_mic_test = None
        self.overlay_requested.emit("recording", "تست میکروفون…")
        self.state_changed.emit()
        logger.info("mic_test_started", extra={"seconds": seconds})
        return True

    def _finish_microphone_test(self) -> None:
        if not self._mic_test_active:
            return
        self._mic_test_active = False
        try:
            result = self.recorder.stop()
        except Exception:
            logger.exception("mic_test_stop_failed")
            try:
                self.recorder.force_idle()
            except Exception:
                pass
            result = None
        if result is None or result.audio.size == 0:
            self._last_mic_test = {"ok": False, "peak": 0.0, "rms": 0.0, "duration": 0.0}
            message = "صدایی از میکروفون دریافت نشد. اتصال و سطح ورودی میکروفون را بررسی کنید."
            self._last_message = message
            self._last_error_privacy = True
            self.overlay_requested.emit("error", message)
            self.state_changed.emit()
            return
        ok = bool(result.peak >= 0.002 and result.rms >= 0.0008)
        percent = max(1, min(100, int(round(result.peak * 100)))) if result.peak > 0 else 0
        self._last_mic_test = {
            "ok": ok, "peak": round(result.peak, 4), "rms": round(result.rms, 4),
            "duration": round(result.duration, 2), "level_percent": percent,
        }
        if ok:
            message = "تست میکروفون موفق بود؛ صدا دریافت شد."
            self._last_message = message
            self._last_error_privacy = False
            self.overlay_requested.emit("success", message)
        else:
            message = "صدای بسیار ضعیفی دریافت شد؛ سطح ورودی میکروفون را بررسی کنید."
            self._last_message = message
            self._last_error_privacy = True
            self.overlay_requested.emit("error", message)
        logger.info("mic_test_finished", extra={
            "ok": ok, "peak": round(result.peak, 4), "rms": round(result.rms, 4),
            "duration_s": round(result.duration, 2),
        })
        self.state_changed.emit()

    # ------------------------------------------------------------------
    # Periodic watchdog
    # ------------------------------------------------------------------
    def _on_ui_tick(self) -> None:
        if self._shutting_down:
            return
        if self.hook is not None and self._hook_running:
            try:
                self.hook.poll_physical()
            except Exception:
                logger.exception("keyboard_watchdog_failed")
        if self._recording:
            try:
                if self.recorder.needs_stop:
                    logger.info("recording_auto_stop", extra={
                        "device_lost": self.recorder.device_lost,
                        "auto_stopped": self.recorder.auto_stopped,
                    })
                    self._finish_ptt_recording()
            except Exception:
                logger.exception("recording_watchdog_failed")
        if self._mic_test_active and self._clock() >= self._mic_test_deadline:
            try:
                self._finish_microphone_test()
            except Exception:
                logger.exception("mic_test_finish_failed")
                self._mic_test_active = False
                self.state_changed.emit()

    # ------------------------------------------------------------------
    # Model download
    # ------------------------------------------------------------------
    def start_model_download(self, model_id: str | None = None) -> bool:
        if self._shutting_down:
            return False
        if self._download_thread is not None and self._download_thread.is_alive():
            return False
        if self._download_model is not None:
            return False
        target = model_id or self.settings.model
        if target not in MODEL_SPECS:
            return False
        if self.models.is_installed(target):
            self._last_message = "این مدل از قبل روی این رایانه نصب شده است."
            self.state_changed.emit()
            return False
        self._download_model = target
        self._download_result = None
        self._download_bytes = self.models.size_bytes(target)
        self._last_message = ""

        def worker() -> None:
            try:
                self.models.download(target)
                self._download_result = (True, "")
            except Exception as exc:
                logger.exception("model_download_failed")
                self._download_result = (False, str(exc))

        self._download_thread = threading.Thread(target=worker, name="aava-model-download", daemon=True)
        self._download_thread.start()
        self._download_timer.start()
        self.state_changed.emit()
        logger.info("model_download_ui_started", extra={"model": target})
        return True

    def start_accuracy_upgrade(self) -> bool:
        """One-click upgrade from turbo to the higher-accuracy large-v3 model."""
        if self._shutting_down:
            return False
        target = ACCURACY_UPGRADE_MODEL
        if self.settings.model == target:
            return False
        if self._recording or self._mic_test_active:
            self._report_error("در حال ضبط هستید؛ پس از پایان ضبط دوباره تلاش کنید.", overlay=False, notify=False)
            return False
        if self.models.is_installed(target):
            return self.apply_settings(Settings(**{**self.settings.to_dict(), "model": target}))[0]
        if self._download_model is not None:
            return False
        self._upgrade_target = target
        if not self.start_model_download(target):
            self._upgrade_target = None
            return False
        logger.info("accuracy_upgrade_download_started", extra={"model": target})
        return True

    def _on_download_tick(self) -> None:
        if self._download_model is None:
            self._download_timer.stop()
            return
        thread = self._download_thread
        if thread is not None and thread.is_alive():
            self._download_bytes = self.models.size_bytes(self._download_model)
            self.state_changed.emit()
            return
        self._download_timer.stop()
        if thread is not None:
            thread.join(timeout=0.3)
        model_id = self._download_model
        ok, error = self._download_result or (False, "download ended unexpectedly")
        self._download_thread = None
        self._download_model = None
        self._download_result = None
        self._download_bytes = 0
        upgrade_target = self._upgrade_target if self._upgrade_target == model_id else None
        self._upgrade_target = None
        if ok:
            switched = False
            if upgrade_target == model_id and not self._recording:
                try:
                    self.settings = self.store.save(
                        Settings(**{**self.settings.to_dict(), "model": model_id})
                    )
                    self.service.configure(self.settings.processing_mode, self.settings.model)
                    switched = True
                except OSError as exc:
                    logger.error("accuracy_upgrade_save_failed", extra={"error": str(exc)})
            self._engine_state = {"state": "pending", "model": self.settings.model}
            label = get_spec(model_id).label_fa
            if switched:
                self._last_message = f"مدل «{label}» دریافت و برای گفتار سریع فعال شد."
                self.notification_requested.emit(
                    "آوا", "مدل دقیق فعال شد؛ از این پس گفتار سریع دقیق‌تر تبدیل می‌شود.", False, False,
                )
                self.overlay_requested.emit("success", "مدل دقیق فعال شد.")
                self._last_error_privacy = False
                self.download_finished.emit(True, model_id, "")
                logger.info("accuracy_upgrade_activated", extra={"model": model_id})
            else:
                self._last_message = f"مدل «{label}» با موفقیت دریافت شد."
                self._last_error_privacy = False
                self.download_finished.emit(True, model_id, "")
                self.notification_requested.emit(
                    "آوا", "مدل گفتار آماده شد؛ اکنون می‌توانید با نگه داشتن میانبر صحبت کنید.", False, False,
                )
                self.overlay_requested.emit("success", "مدل گفتار آماده شد.")
            if model_id == self.settings.model and self.models.is_installed(model_id):
                QTimer.singleShot(50, self._preload_model)
        else:
            message = "دریافت مدل گفتار ناموفق بود. اتصال اینترنت را بررسی کنید و دوباره تلاش کنید."
            self._last_message = message
            self._last_error_privacy = False
            self.download_finished.emit(False, model_id, message)
            self.notification_requested.emit("آوا", message, True, False)
            self.overlay_requested.emit("error", message)
            logger.warning("model_download_ended_with_error", extra={"model": model_id, "error": str(error)[:500]})
        self.state_changed.emit()

    # ------------------------------------------------------------------
    # Settings
    # ------------------------------------------------------------------
    def apply_settings(self, new_settings: Settings) -> tuple[bool, str]:
        if self._shutting_down:
            return False, "برنامه در حال بسته شدن است."
        if self._recording:
            return False, "در حال ضبط هستید؛ ابتدا کلید میانبر را رها کنید."
        clean = new_settings.validated()
        old = self.settings
        startup_changed = clean.run_at_startup != old.run_at_startup
        if startup_changed:
            ok, message = self.startup.set_enabled(clean.run_at_startup)
            if not ok:
                return False, message
        try:
            saved = self.store.save(clean)
        except OSError as exc:
            logger.error("settings_save_failed", extra={"error": str(exc)})
            if startup_changed:
                try:
                    self.startup.set_enabled(old.run_at_startup)
                except Exception:
                    pass
            return False, "ذخیره تنظیمات ناموفق بود. دسترسی به پوشه داده‌های آوا را بررسی کنید."

        self.settings = saved
        if (saved.shortcut != old.shortcut or saved.activation_mode != old.activation_mode) and self.hook is not None:
            self.hook.update_shortcut(saved.shortcut, saved.activation_mode)
        engine_config_changed = (
            saved.processing_mode != old.processing_mode or saved.model != old.model
        )
        if engine_config_changed or saved.hotwords != old.hotwords:
            self.service.configure(saved.processing_mode, saved.model, saved.hotwords)
        if engine_config_changed:
            self._engine_state = self._initial_engine_state()
            if self.models.is_installed(saved.model):
                QTimer.singleShot(0, self._preload_model)
        self._last_message = "تنظیمات ذخیره شد."
        self._last_error_privacy = False
        self.state_changed.emit()
        return True, ""

    def update_shortcut_for_test(self, shortcut_id: str) -> None:
        if shortcut_id in VALID_SHORTCUTS and self.hook is not None:
            self.hook.update_shortcut(shortcut_id)

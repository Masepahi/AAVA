# -*- coding: utf-8 -*-
"""Controller orchestration tests: PTT, audio, transcription, injection, retry, settings."""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from fakes import (
    FAKE_DEVICE,
    FAKE_DEVICE_2,
    FakeEngineFactory,
    FakeHook,
    FakeInjector,
    FakeModels,
    FakeRecorder,
    FakeStartup,
    clipboard_only_outcome,
    make_audio,
    make_recording,
    typed_outcome,
)
from aava.audio.devices import AudioErrorInfo
from aava.audio.recorder import RecordingError
from aava.audio.wav import read_wav, save_wav
from aava.controller import AppController
from aava.keyboard.hook import HOOKPROC
from aava.settings import Settings, SettingsStore
from aava.settings.startup import StartupManager
from aava.text_injection.injector import (
    STATUS_CLIPBOARD_ONLY_FOCUS_CHANGED,
    STATUS_TYPED,
    InjectionOutcome,
    MESSAGES_FA,
)
from aava.transcription.engine import TranscriptionError
from aava.transcription.hardware import HardwareInfo

import sys

HARDWARE = HardwareInfo(
    cuda_device_count=1, cuda_available=True, cuda_error=None, cpu_count=8,
    requested_mode="auto", recommended_model="large-v3-turbo", effective_device="cuda",
)


@dataclass
class Harness:
    controller: AppController
    store: SettingsStore
    models: FakeModels
    recorder: FakeRecorder
    hook: FakeHook
    startup: FakeStartup
    factory: FakeEngineFactory
    injector: FakeInjector
    overlays: list
    notifications: list
    hide_events: list
    show_events: list
    download_finished: list
    foreground: list
    clock: list
    paths: object


@pytest.fixture
def make(app_paths, qtbot):
    created: list[AppController] = []

    def _make(
        *,
        settings: Settings | None = None,
        installed=("large-v3-turbo",),
        recorder: FakeRecorder | None = None,
        factory: FakeEngineFactory | None = None,
        injector: FakeInjector | None = None,
        startup: FakeStartup | None = None,
        hook: FakeHook | None = None,
        foreground: list | None = None,
        clock: list | None = None,
    ) -> Harness:
        store = SettingsStore(app_paths.settings_file, defaults=Settings(model="large-v3-turbo"))
        if settings is not None:
            store.save(settings)
        else:
            store.load()
        models = FakeModels(installed=installed)
        rec = recorder or FakeRecorder()
        fact = factory or FakeEngineFactory()
        inj = injector or FakeInjector()
        st = startup or FakeStartup()
        hk = hook or FakeHook()
        fg = foreground if foreground is not None else [4242]
        clk = clock if clock is not None else [100.0]
        controller = AppController(
            app_paths, store, models, st, HARDWARE,
            hook=hk, recorder=rec, engine_factory=fact, inject_fn=inj,
            foreground_fn=lambda: fg[0], save_wav_fn=save_wav, read_wav_fn=read_wav,
            clock=lambda: clk[0], device_lister=lambda: [FAKE_DEVICE, FAKE_DEVICE_2],
            install_hook=True,
        )
        created.append(controller)
        h = Harness(
            controller=controller, store=store, models=models, recorder=rec, hook=hk,
            startup=st, factory=fact, injector=inj, overlays=[], notifications=[],
            hide_events=[], show_events=[], download_finished=[], foreground=fg,
            clock=clk, paths=app_paths,
        )
        controller.overlay_requested.connect(lambda mode, msg: h.overlays.append((mode, msg)))
        controller.notification_requested.connect(
            lambda title, msg, is_error, privacy: h.notifications.append((title, msg, is_error, privacy))
        )
        controller.hide_main_requested.connect(lambda: h.hide_events.append(1))
        controller.show_window_requested.connect(lambda: h.show_events.append(1))
        controller.download_finished.connect(lambda ok, model, msg: h.download_finished.append((ok, model, msg)))
        return h

    yield _make
    for controller in created:
        try:
            controller.shutdown()
        except Exception:
            pass


def wait_idle(qtbot, h: Harness, timeout: int = 5000):
    qtbot.waitUntil(lambda: h.controller.ui_state()["activity"] == "idle", timeout=timeout)


# ---------------------------------------------------------------------------
# PTT happy path and guards
# ---------------------------------------------------------------------------
def test_ptt_success_end_to_end_types_normalized_text_to_target_and_deletes_temp(make, qtbot):
    h = make()
    c = h.controller
    # A release/cancel before any press is harmless.
    c.ptt_released.emit()
    c.ptt_cancelled.emit()
    assert h.recorder.stop_calls == [] and h.recorder.discard_calls == 0

    c.ptt_pressed.emit()
    assert h.recorder.starts == [None]
    assert c.ui_state()["activity"] == "recording"
    assert c.ui_state()["recording"] is True
    assert h.overlays[-1] == ("recording", "در حال ضبط…")
    state = c.ui_state()
    assert state["activation_mode"] == "hold"
    assert "نگه دارید" in state["activation_instruction_fa"]

    # Auto-repeat or duplicate press must never open a second recording.
    c.ptt_pressed.emit()
    c.ptt_pressed.emit()
    assert h.recorder.starts == [None]
    assert h.factory.transcribe_calls == []

    h.foreground[0] = 98765  # window focused when the key is released
    c.ptt_released.emit()
    assert h.recorder.stop_calls == [False]
    assert c.ui_state()["activity"] == "processing"
    assert h.overlays[-1] == ("processing", "در حال تبدیل گفتار به متن…")

    qtbot.waitUntil(lambda: len(h.injector.calls) == 1, timeout=5000)
    wait_idle(qtbot, h)
    qtbot.waitUntil(lambda: c.ui_state()["engine"]["state"] == "ready", timeout=3000)

    # Same text from the engine is injected to the window captured at release.
    assert h.injector.calls == [(h.factory.text, 98765)]
    assert len(h.factory.transcribe_calls) == 1
    assert np.allclose(h.factory.transcribe_calls[0], h.recorder.result.audio)
    state = c.ui_state()
    assert state["last_result"]["status"] == STATUS_TYPED
    assert state["last_result"]["failed"] is False
    assert state["last_result"]["chars"] == len(h.factory.text)
    assert state["last_message"] == "متن در برنامه مقصد تایپ و در کلیپ‌بورد کپی شد."
    assert state["pending_available"] is False
    assert list(h.paths.temp_dir.glob("*")) == []
    assert h.notifications == []
    assert ("success", "متن تایپ شد.") in h.overlays
    assert state["engine"]["state"] == "ready" and state["engine"]["device"] == "cpu"
    assert state["engine"]["model"] == "large-v3-turbo"
    assert state["activation_mode"] == "hold"
    assert state["engine"]["state"] == "ready" and state["engine"]["device"] == "cpu"
    assert state["engine"]["model"] == "large-v3-turbo"
    assert h.hook.finish_calls >= 1  # hook interaction is cleared when recording ends


def test_double_tap_mode_keeps_optional_overlay_and_escape_instruction(make, qtbot):
    h = make(settings=Settings(model="large-v3-turbo", activation_mode="double_tap_esc"))
    c = h.controller
    c.ptt_pressed.emit()
    assert h.overlays[-1] == ("recording", "در حال ضبط… — برای پایان Esc بزنید")
    state = c.ui_state()
    assert state["activation_mode"] == "double_tap_esc"
    assert "دو بار" in state["activation_instruction_fa"] and "Esc" in state["activation_instruction_fa"]
    c.ptt_released.emit()
    qtbot.waitUntil(lambda: len(h.injector.calls) == 1, timeout=5000)
    wait_idle(qtbot, h)


def test_clipboard_only_fallback_is_reported_without_claiming_typed(make, qtbot):
    inj = FakeInjector(outcomes=[
        InjectionOutcome(False, True, STATUS_CLIPBOARD_ONLY_FOCUS_CHANGED, MESSAGES_FA[STATUS_CLIPBOARD_ONLY_FOCUS_CHANGED])
    ])
    h = make(injector=inj)
    c = h.controller
    c.ptt_pressed.emit()
    c.ptt_released.emit()
    qtbot.waitUntil(lambda: len(inj.calls) == 1, timeout=5000)
    wait_idle(qtbot, h)
    state = c.ui_state()
    assert state["last_result"]["status"] == STATUS_CLIPBOARD_ONLY_FOCUS_CHANGED
    assert state["last_result"]["failed"] is False
    assert state["last_message"] == MESSAGES_FA[STATUS_CLIPBOARD_ONLY_FOCUS_CHANGED]
    assert h.overlays[-1][0] == "info"
    assert len(h.notifications) == 1
    title, msg, is_error, privacy = h.notifications[0]
    assert title == "آوا" and msg == state["last_message"] and is_error is False and privacy is False


def test_ptt_cancel_discards_audio_and_never_transcribes(make, qtbot):
    h = make()
    c = h.controller
    c.ptt_pressed.emit()
    assert c.ui_state()["recording"] is True
    c.ptt_cancelled.emit()
    assert h.recorder.discard_calls == 1
    assert h.hook.finish_calls == 1
    assert c.ui_state()["recording"] is False
    assert c.ui_state()["activity"] == "idle"
    assert h.overlays[-1] == ("info", "ضبط لغو شد.")
    assert c.ui_state()["last_message"] == "ضبط لغو شد."
    assert h.factory.transcribe_calls == [] and h.injector.calls == []
    # A late release after cancel is ignored.
    c.ptt_released.emit()
    assert h.recorder.stop_calls and all(x is True for x in h.recorder.stop_calls)
    assert h.injector.calls == []


def test_missing_model_blocks_recording_and_requests_main_window(make, qtbot):
    h = make(installed=())
    c = h.controller
    assert c.ui_state()["model_installed"] is False
    c.ptt_pressed.emit()
    assert h.recorder.starts == []
    assert c.ui_state()["recording"] is False
    assert h.hook.finish_calls == 1  # a rejected double-tap must not leave the hook armed
    assert len(h.show_events) == 1
    assert h.overlays == []  # no abrupt overlay; main window setup banner explains
    assert len(h.notifications) == 1
    title, msg, is_error, privacy = h.notifications[0]
    assert "مدل گفتار" in msg and "دریافت مدل" in msg and is_error is True
    assert c.ui_state()["last_message"] == msg
    assert h.factory.transcribe_calls == []


def test_recorder_failure_reports_privacy_error_and_does_not_enter_recording(make, qtbot):
    err = RecordingError(
        "دسترسی به میکروفون ممکن نشد؛ ممکن است میکروفون اشغال باشد یا دسترسی آن در تنظیمات ویندوز غیرفعال شده باشد.",
        AudioErrorInfo("دسترسی به میکروفون ممکن نشد.", open_privacy=True),
    )
    rec = FakeRecorder(start_error=err)
    h = make(recorder=rec)
    c = h.controller
    c.ptt_pressed.emit()
    assert c.ui_state()["recording"] is False
    assert c.ui_state()["activity"] == "idle"
    assert h.hook.finish_calls == 1
    state = c.ui_state()
    assert state["last_error_privacy"] is True
    assert state["last_message"] == err.message_fa
    assert h.overlays[-1] == ("error", err.message_fa)
    assert len(h.notifications) == 1 and h.notifications[0][2] is True and h.notifications[0][3] is True
    assert h.factory.transcribe_calls == []


def test_too_short_recording_is_discarded_without_transcription(make, qtbot):
    rec = FakeRecorder(result=make_recording(0.1))
    h = make(recorder=rec)
    c = h.controller
    c.ptt_pressed.emit()
    c.ptt_released.emit()
    assert h.factory.transcribe_calls == []
    assert h.injector.calls == []
    assert c.ui_state()["activity"] == "idle"
    assert "بسیار کوتاه" in c.ui_state()["last_message"]
    assert h.overlays[-1][0] == "info"
    assert list(h.paths.temp_dir.glob("*")) == []


def test_empty_recording_reports_error_and_privacy_hint(make, qtbot):
    rec = FakeRecorder(result=make_recording(empty=True))
    h = make(recorder=rec)
    c = h.controller
    c.ptt_pressed.emit()
    c.ptt_released.emit()
    assert h.factory.transcribe_calls == [] and h.injector.calls == []
    state = c.ui_state()
    assert state["last_error_privacy"] is True
    assert "صدایی ضبط نشد" in state["last_message"]
    assert h.overlays[-1][0] == "error"
    assert c.ui_state()["activity"] == "idle"


def test_recording_watchdog_finishes_on_device_loss(make, qtbot):
    rec = FakeRecorder(result=make_recording(0.8, device_lost=True))
    h = make(recorder=rec)
    c = h.controller
    c.ptt_pressed.emit()
    # Simulate PortAudio's finished callback + our UI watchdog tick.
    rec.needs_stop = True
    rec.device_lost = True
    c._on_ui_tick()
    qtbot.waitUntil(lambda: len(h.injector.calls) == 1, timeout=5000)
    wait_idle(qtbot, h)
    assert h.recorder.stop_calls == [False]
    assert h.hook.finish_calls == 1
    assert h.injector.calls == [(h.factory.text, 4242)]


# ---------------------------------------------------------------------------
# Failure retention and retry
# ---------------------------------------------------------------------------
def test_failed_transcription_retains_audio_and_retry_succeeds_after_another_failure(make, qtbot):
    error = TranscriptionError(
        "تبدیل گفتار به متن ناموفق بود. صدا برای تلاش دوباره نگه داشته شد.", "simulated 1", code="transcription_failed"
    )
    error2 = TranscriptionError(
        "تبدیل گفتار به متن ناموفق بود. صدا برای تلاش دوباره نگه داشته شد.", "simulated 2", code="transcription_failed"
    )
    factory = FakeEngineFactory(text="متن نهایی پس از تلاش دوباره", errors=[error, error2])
    h = make(factory=factory)
    c = h.controller
    audio_result = make_recording(0.75, amplitude=0.3)
    h.recorder.result = audio_result

    c.ptt_pressed.emit()
    c.ptt_released.emit()
    qtbot.waitUntil(
        lambda: c.ui_state()["pending_available"] and c.ui_state()["activity"] == "idle"
        and c.ui_state()["last_result"] is not None and c.ui_state()["last_result"]["failed"],
        timeout=5000,
    )
    pending = c.failed_audio_path
    assert pending.is_file() and c.failed_meta_path.is_file()
    retained, sr = read_wav(pending)
    assert sr == 16000
    assert retained.size == audio_result.audio.size
    assert np.allclose(retained, audio_result.audio, atol=1e-3)
    meta = __import__("json").loads(c.failed_meta_path.read_text(encoding="utf-8"))
    assert meta["duration_s"] == pytest.approx(0.75, abs=0.01)
    assert meta["reason"] == "transcription_failed"
    assert list(h.paths.temp_dir.glob("*.wav")) == []
    assert h.injector.calls == []
    state = c.ui_state()
    assert state["pending_available"] is True
    assert state["pending_duration"] == pytest.approx(0.75, abs=0.01)
    assert state["last_result"]["failed"] is True
    assert state["last_message"] == error.message_fa
    assert h.overlays[-1] == ("error", error.message_fa)
    assert len(h.notifications) == 1 and h.notifications[0][2] is True

    # First retry fails again; pending audio and meta must remain intact.
    assert c.retry_failed() is True
    assert h.hide_events == [1]
    assert c.ui_state()["retry_in_progress"] is True
    assert h.overlays[-1] == ("processing", "در حال تبدیل ضبط ذخیره‌شده به متن…")
    qtbot.waitUntil(
        lambda: c.ui_state()["activity"] == "idle" and c.ui_state()["retry_in_progress"] is False,
        timeout=5000,
    )
    assert pending.is_file() and c.failed_meta_path.is_file()
    assert h.injector.calls == []
    assert c.ui_state()["last_message"] == error2.message_fa

    # Second retry succeeds, injects into whichever window is focused at completion,
    # and removes the retained audio.
    assert c.retry_failed() is True
    assert len(h.hide_events) == 2
    qtbot.waitUntil(lambda: len(h.injector.calls) == 1, timeout=5000)
    wait_idle(qtbot, h)
    assert h.injector.calls == [("متن نهایی پس از تلاش دوباره", None)]
    assert not pending.exists() and not c.failed_meta_path.exists()
    state = c.ui_state()
    assert state["pending_available"] is False
    assert state["retry_in_progress"] is False
    assert state["last_result"]["status"] == STATUS_TYPED
    assert state["last_result"]["failed"] is False
    assert ("processing", "در حال تبدیل گفتار به متن…") not in h.overlays[-1:]  # last overlay is success
    assert h.overlays[-1] == ("success", "متن تایپ شد.")
    assert len(factory.transcribe_calls) == 3
    assert list(h.paths.temp_dir.glob("*")) == []


def test_retry_without_pending_file_is_rejected(make, qtbot):
    h = make()
    before = [m for m in h.overlays]
    assert h.controller.retry_failed() is False
    assert h.hide_events == []
    assert h.injector.calls == []
    assert h.factory.transcribe_calls == []
    assert h.overlays == before


def test_retry_with_missing_model_is_rejected_and_keeps_pending(make, qtbot):
    # First create a pending file manually via a failed recording.
    factory = FakeEngineFactory(errors=[TranscriptionError("ناموفق", "x", code="transcription_failed")])
    h = make(factory=factory)
    c = h.controller
    c.ptt_pressed.emit()
    c.ptt_released.emit()
    qtbot.waitUntil(lambda: c.ui_state()["pending_available"] and c.ui_state()["activity"] == "idle", timeout=5000)
    assert c.failed_audio_path.is_file()
    # Now the selected model disappears (e.g. files deleted while running).
    h.models.installed.clear()
    count = len(h.factory.transcribe_calls)
    assert c.retry_failed() is False
    assert h.injector.calls == []
    assert c.failed_audio_path.is_file()
    assert h.show_events[-1] == 1
    assert c.ui_state()["last_message"] and "مدل" in c.ui_state()["last_message"]
    assert len(h.factory.transcribe_calls) == count


def test_retry_empty_result_removes_pending_audio(make, qtbot):
    errors = [TranscriptionError("ناموفق", "x", code="transcription_failed")]
    factory = FakeEngineFactory(errors=errors, empty_reason="silence")
    h = make(factory=factory)
    c = h.controller
    c.ptt_pressed.emit()
    c.ptt_released.emit()
    qtbot.waitUntil(lambda: c.ui_state()["pending_available"] and c.ui_state()["activity"] == "idle", timeout=5000)
    assert c.failed_audio_path.is_file()
    # Next transcription succeeds but contains no speech.
    assert c.retry_failed() is True
    qtbot.waitUntil(lambda: c.ui_state()["activity"] == "idle" and not c.ui_state()["retry_in_progress"], timeout=5000)
    assert not c.failed_audio_path.exists() and not c.failed_meta_path.exists()
    assert h.injector.calls == []
    assert c.ui_state()["last_result"]["status"] == "empty"
    assert "تشخیص داده نشد" in c.ui_state()["last_message"]
    assert h.overlays[-1][0] == "info"


def test_unreadable_pending_file_reports_error_without_deleting_it(make, qtbot):
    h = make()
    c = h.controller
    c.failed_audio_path.parent.mkdir(parents=True, exist_ok=True)
    c.failed_audio_path.write_bytes(b"this is not a wav file")
    c._refresh_pending_info()
    assert c.retry_failed() is False
    assert c.failed_audio_path.is_file()  # never silently delete user data
    assert h.injector.calls == []
    assert "قابل خواندن نیست" in c.ui_state()["last_message"]


# ---------------------------------------------------------------------------
# Engine pipeline edge cases
# ---------------------------------------------------------------------------
def test_empty_transcription_does_not_inject_and_deletes_temp_audio(make, qtbot):
    factory = FakeEngineFactory(empty_reason="silence")
    h = make(factory=factory)
    c = h.controller
    c.ptt_pressed.emit()
    c.ptt_released.emit()
    qtbot.waitUntil(lambda: c.ui_state()["last_result"] is not None, timeout=5000)
    wait_idle(qtbot, h)
    assert h.injector.calls == []
    assert h.factory.transcribe_calls
    state = c.ui_state()
    assert state["last_result"]["status"] == "empty"
    assert state["last_result"]["empty_reason"] == "silence"
    assert state["last_message"] == "صدایی برای تبدیل تشخیص داده نشد."
    assert state["pending_available"] is False
    assert list(h.paths.temp_dir.glob("*")) == []
    assert h.overlays[-1] == ("info", "صدایی برای تبدیل تشخیص داده نشد.")
    assert h.notifications == []


def test_engine_load_failure_is_reported_as_job_failure_and_audio_retained(make, qtbot):
    factory = FakeEngineFactory()
    factory.factory_load_error = TranscriptionError("بارگذاری موتور ناموفق بود.", "simulated load", code="engine_load")
    h = make(factory=factory)
    c = h.controller
    c.ptt_pressed.emit()
    c.ptt_released.emit()
    qtbot.waitUntil(lambda: c.ui_state()["pending_available"] and c.ui_state()["activity"] == "idle", timeout=5000)
    assert c.ui_state()["engine"]["state"] == "failed"
    assert c.ui_state()["engine"]["code"] == "engine_load"
    state = c.ui_state()
    assert state["last_result"]["failed"] is True
    assert state["last_result"]["status"] == "engine_load"
    assert h.injector.calls == []
    assert c.failed_audio_path.is_file()
    assert h.overlays[-1][0] == "error"


def test_fallback_engine_ready_notification_is_sent_only_once(make, qtbot):
    h = make()
    c = h.controller
    event = {
        "type": "engine_ready", "model": "large-v3-turbo", "requested_mode": "auto",
        "device": "cpu", "compute_type": "int8", "fallback": True, "fallback_reason": "cuda_load_failed",
    }
    c._handle_engine_event(event)
    c._handle_engine_event(dict(event))  # duplicate after another reload
    fallback_notifications = [n for n in h.notifications if "CPU" in n[1]]
    assert len(fallback_notifications) == 1
    assert fallback_notifications[0][2] is False
    state = c.ui_state()
    assert state["engine"]["state"] == "ready"
    assert state["engine"]["fallback"] is True
    assert state["engine"]["fallback_reason"] == "cuda_load_failed"


# ---------------------------------------------------------------------------
# Microphone test
# ---------------------------------------------------------------------------
def test_microphone_test_records_for_three_seconds_and_reports_success(make, qtbot):
    clock = [100.0]
    rec = FakeRecorder(result=make_recording(3.0, amplitude=0.25))
    h = make(recorder=rec, clock=clock)
    c = h.controller

    assert c.start_microphone_test(3.0) is True
    assert h.recorder.starts == [None]
    assert c.ui_state()["activity"] == "mic_test"
    assert c.ui_state()["mic_test_active"] is True
    assert h.overlays[-1] == ("recording", "تست میکروفون…")

    # PTT is rejected (without starting another recording) during the test.
    c.ptt_pressed.emit()
    assert h.recorder.starts == [None]
    assert "تست" in c.ui_state()["last_message"] or "میکروفون" in c.ui_state()["last_message"]

    # Starting another test is a no-op while one is active.
    assert c.start_microphone_test(3.0) is False
    clock[0] = 102.9
    c._on_ui_tick()
    assert c.ui_state()["mic_test_active"] is True
    clock[0] = 103.05
    c._on_ui_tick()
    assert c.ui_state()["mic_test_active"] is False
    assert c.ui_state()["activity"] == "idle"
    assert h.recorder.stop_calls == [False]
    state = c.ui_state()
    assert state["last_mic_test"]["ok"] is True
    assert state["last_mic_test"]["level_percent"] >= 1
    assert "موفق" in state["last_message"]
    assert h.overlays[-1][0] == "success"
    assert state["last_result"] is None  # mic test is not a transcription


def test_microphone_test_with_no_signal_reports_error(make, qtbot):
    clock = [50.0]
    rec = FakeRecorder(result=make_recording(3.0, amplitude=0.0001))
    h = make(recorder=rec, clock=clock)
    c = h.controller
    assert c.start_microphone_test(3.0)
    clock[0] = 53.1
    c._on_ui_tick()
    state = c.ui_state()
    assert state["mic_test_active"] is False
    assert state["last_mic_test"]["ok"] is False
    assert state["last_error_privacy"] is True
    assert "صدای" in state["last_message"] and "ضعیف" in state["last_message"]
    assert h.overlays[-1][0] == "error"


def test_microphone_test_start_error_is_handled(make, qtbot):
    err = RecordingError("میکروفون در دسترس نیست.", AudioErrorInfo("میکروفون در دسترس نیست.", open_privacy=True))
    h = make(recorder=FakeRecorder(start_error=err))
    c = h.controller
    assert c.start_microphone_test(3.0) is False
    assert c.ui_state()["mic_test_active"] is False
    assert c.ui_state()["last_error_privacy"] is True
    assert h.notifications[-1][2] is True and h.notifications[-1][3] is True


# ---------------------------------------------------------------------------
# Settings and startup
# ---------------------------------------------------------------------------
def test_apply_settings_persists_updates_shortcut_startup_and_reloads_engine(make, qtbot):
    h = make(installed=("large-v3-turbo", "small"))
    c = h.controller
    c.refresh_devices()
    new = Settings(
        shortcut="f8",
        microphone=FAKE_DEVICE_2.key,
        run_at_startup=True,
        processing_mode="cpu",
        model="small",
    )
    ok, message = c.apply_settings(new)
    assert (ok, message) == (True, "")
    assert c.settings == new
    assert h.store.load() == new
    assert h.hook.updates == ["f8"]
    assert h.hook.activation_modes == ["hold"]
    assert h.startup.calls == [True]
    assert c.ui_state()["shortcut_label_fa"] == "F8"
    assert c.ui_state()["mic_label"] == FAKE_DEVICE_2.name
    assert c.ui_state()["mic_selected_missing"] is False
    assert c.ui_state()["processing_mode"] == "cpu"
    assert c.ui_state()["model"] == "small"
    assert c.ui_state()["last_message"] == "تنظیمات ذخیره شد."
    qtbot.waitUntil(lambda: c.ui_state()["engine"]["state"] == "ready", timeout=3000)
    assert c.ui_state()["engine"]["model"] == "small"
    assert ("small", "cpu") in h.factory.load_calls


def test_apply_settings_activation_mode_only_updates_hook_and_persists(make, qtbot):
    h = make()
    c = h.controller
    assert c.settings.activation_mode == "hold"
    new = Settings(activation_mode="double_tap_esc")  # shortcut and everything else stay default
    ok, message = c.apply_settings(new)
    assert (ok, message) == (True, "")
    assert c.settings.activation_mode == "double_tap_esc"
    assert h.store.load().activation_mode == "double_tap_esc"
    assert h.hook.updates == ["right_alt"]
    assert h.hook.activation_modes == ["double_tap_esc"]
    state = c.ui_state()
    assert state["activation_mode"] == "double_tap_esc"
    assert "دو بار" in state["activation_mode_label_fa"]
    assert "Esc" in state["activation_instruction_fa"]
    # Switching back to hold is also applied without a restart.
    ok2, _ = c.apply_settings(Settings(activation_mode="hold"))
    assert ok2 is True
    assert h.hook.activation_modes == ["double_tap_esc", "hold"]
    assert c.settings.activation_mode == "hold"
    assert "نگه دارید" in c.ui_state()["activation_instruction_fa"]


def test_apply_settings_hotwords_only_updates_service_without_model_reload(make, qtbot):
    h = make()
    c = h.controller
    assert c.settings.activation_mode == "hold"
    assert c.settings.hotwords == ""
    c.service.preload_async()
    qtbot.waitUntil(lambda: c.ui_state()["engine"]["state"] == "ready", timeout=3000)
    loads_before = list(h.factory.load_calls)
    assert loads_before == [("large-v3-turbo", "auto")]
    ok, message = c.apply_settings(Settings(model="large-v3-turbo", hotwords="قهوه"))
    assert (ok, message) == (True, "")
    assert h.store.load().hotwords == "قهوه"
    assert c.ui_state()["engine"]["state"] == "ready"
    assert h.factory.load_calls == loads_before  # hotwords must not reload the model
    ok, _ = c.apply_settings(Settings(model="large-v3-turbo", hotwords="قهوه، کافه"))
    assert ok is True
    assert h.store.load().hotwords == "قهوه، کافه"
    assert c.ui_state()["engine"]["state"] == "ready"
    assert h.factory.load_calls == loads_before
    # Next utterance still transcribes normally with the updated vocabulary.
    c.ptt_pressed.emit()
    c.ptt_released.emit()
    qtbot.waitUntil(lambda: len(h.injector.calls) == 1, timeout=5000)
    wait_idle(qtbot, h)


def test_apply_settings_startup_failure_changes_nothing(make, qtbot):
    h = make()
    c = h.controller
    h.startup.result = (False, "ثبت اجرای خودکار با ویندوز ناموفق بود. دسترسی را بررسی کنید.")
    new = Settings(shortcut="f9", run_at_startup=True, processing_mode="cpu", model="small")
    ok, message = c.apply_settings(new)
    assert ok is False
    assert message == h.startup.result[1]
    assert h.startup.calls == [True]
    assert c.settings.model == "large-v3-turbo" and c.settings.shortcut == "right_alt"
    assert h.hook.updates == []
    assert h.store.load().model == "large-v3-turbo"
    assert h.factory.load_calls == []


def test_apply_settings_is_blocked_while_recording(make, qtbot):
    h = make()
    c = h.controller
    c.ptt_pressed.emit()
    ok, message = c.apply_settings(Settings(shortcut="f8"))
    assert ok is False and "ضبط" in message
    assert c.settings.shortcut == "right_alt"
    assert h.hook.updates == []
    c.ptt_cancelled.emit()


def test_apply_settings_store_failure_reverts_startup_registration(make, qtbot, monkeypatch):
    h = make()
    c = h.controller

    def fail_save(settings):
        raise OSError("disk full simulated")

    monkeypatch.setattr(h.store, "save", fail_save)
    ok, message = c.apply_settings(Settings(run_at_startup=True, shortcut="f9"))
    assert ok is False and "ذخیره" in message
    # Registry change was rolled back to the previous value (False).
    assert h.startup.calls == [True, False]
    assert c.settings.run_at_startup is False


# ---------------------------------------------------------------------------
# Model download orchestration
# ---------------------------------------------------------------------------
def test_model_download_success_updates_state_and_preloads(make, qtbot):
    h = make(settings=Settings(model="small"), installed=("large-v3-turbo",))
    c = h.controller
    h.models.download_gate.clear()
    assert c.ui_state()["model_installed"] is False
    assert c.start_model_download() is True
    assert h.models.download_started.wait(2.0)
    assert c.start_model_download() is False  # already running
    state = c.ui_state()
    assert state["downloading"] is True and state["download_model"] == "small"
    # PTT during the model download must not record anything.
    c.ptt_pressed.emit()
    assert h.recorder.starts == []

    h.models.download_gate.set()
    qtbot.waitUntil(lambda: bool(h.download_finished), timeout=5000)
    assert h.download_finished[0] == (True, "small", "")
    assert h.models.download_calls == ["small"]
    qtbot.waitUntil(lambda: c.ui_state()["engine"]["state"] == "ready", timeout=3000)
    state = c.ui_state()
    assert state["downloading"] is False
    assert state["model_installed"] is True
    assert state["engine"]["model"] == "small"
    assert state["download_model"] is None
    assert ("success", "مدل گفتار آماده شد.") in h.overlays
    assert any(not n[2] and "آماده شد" in n[1] for n in h.notifications)


def test_model_download_failure_is_reported_and_retry_possible(make, qtbot):
    h = make(settings=Settings(model="small"), installed=("large-v3-turbo",))
    c = h.controller
    h.models.download_error = ConnectionError("network down")
    h.models.download_gate.clear()
    assert c.start_model_download() is True
    h.models.download_gate.set()
    qtbot.waitUntil(lambda: bool(h.download_finished), timeout=5000)
    ok, model_id, message = h.download_finished[0]
    assert ok is False and model_id == "small"
    assert "دریافت مدل" in message and "ناموفق" in message
    wait_idle(qtbot, h)
    state = c.ui_state()
    assert state["downloading"] is False
    assert state["model_installed"] is False
    assert state["last_message"] == message
    assert any(n[2] and "دریافت مدل" in n[1] for n in h.notifications)
    assert h.overlays[-1] == ("error", message)
    # An explicit second attempt is allowed after the failure.
    h.models.download_error = None
    h.models.download_gate.set()
    assert c.start_model_download() is True
    qtbot.waitUntil(lambda: len(h.download_finished) == 2, timeout=5000)
    assert h.download_finished[1][0] is True
    assert len(h.models.download_calls) == 2


def test_accuracy_upgrade_downloads_large_v3_switches_model_and_preloads(make, qtbot):
    h = make()  # default: turbo selected and installed, large-v3 not installed
    c = h.controller
    state = c.ui_state()
    assert state["model"] == "large-v3-turbo"
    assert state["accuracy_upgrade_available"] is True
    assert state["accuracy_upgrade_installed"] is False
    assert state["accuracy_upgrade_model"] == "large-v3"
    h.models.download_gate.clear()
    assert c.start_accuracy_upgrade() is True
    assert h.models.download_started.wait(2.0)
    state = c.ui_state()
    assert state["downloading"] is True and state["download_model"] == "large-v3"
    assert state["accuracy_upgrade_available"] is False
    assert c.start_accuracy_upgrade() is False  # already downloading

    h.models.download_gate.set()
    qtbot.waitUntil(
        lambda: c.settings.model == "large-v3" and not c.ui_state()["downloading"],
        timeout=5000,
    )
    assert h.store.load().model == "large-v3"
    assert h.models.is_installed("large-v3") is True
    assert h.models.download_calls == ["large-v3"]
    assert "فعال شد" in c.ui_state()["last_message"]
    assert any("مدل دقیق فعال شد" in n[1] for n in h.notifications)
    assert ("success", "مدل دقیق فعال شد.") in h.overlays
    qtbot.waitUntil(
        lambda: c.ui_state()["engine"]["state"] == "ready" and c.ui_state()["engine"]["model"] == "large-v3",
        timeout=3000,
    )
    assert ("large-v3", "auto") in h.factory.load_calls
    assert c.ui_state()["accuracy_upgrade_available"] is False
    assert c.ui_state()["model_installed"] is True


def test_accuracy_upgrade_activates_already_installed_large_v3_without_download(make, qtbot):
    h = make(installed=("large-v3-turbo", "large-v3"))
    c = h.controller
    state = c.ui_state()
    assert state["accuracy_upgrade_available"] is True
    assert state["accuracy_upgrade_installed"] is True
    assert c.start_accuracy_upgrade() is True
    assert c.settings.model == "large-v3"
    assert h.store.load().model == "large-v3"
    assert h.models.download_calls == []
    assert c.ui_state()["accuracy_upgrade_available"] is False
    qtbot.waitUntil(lambda: c.ui_state()["engine"]["state"] == "ready", timeout=3000)
    assert c.ui_state()["engine"]["model"] == "large-v3"


def test_accuracy_upgrade_failure_keeps_turbo_and_offers_retry(make, qtbot):
    h = make()
    c = h.controller
    h.models.download_error = ConnectionError("network down")
    h.models.download_gate.clear()
    assert c.start_accuracy_upgrade() is True
    h.models.download_gate.set()
    qtbot.waitUntil(lambda: bool(h.download_finished), timeout=5000)
    assert h.download_finished[0][0] is False
    assert c.settings.model == "large-v3-turbo"
    assert h.store.load().model == "large-v3-turbo"
    wait_idle(qtbot, h)
    state = c.ui_state()
    assert state["accuracy_upgrade_available"] is True
    assert state["downloading"] is False
    assert state["model"] == "large-v3-turbo"


def test_accuracy_upgrade_not_offered_on_cpu_mode_or_when_already_large_v3(make, qtbot):
    h_cpu = make(settings=Settings(processing_mode="cpu"))
    assert h_cpu.controller.ui_state()["accuracy_upgrade_available"] is False

    h_big = make(settings=Settings(model="large-v3"), installed=("large-v3",))
    c = h_big.controller
    assert c.ui_state()["accuracy_upgrade_available"] is False
    assert c.start_accuracy_upgrade() is False
    assert h_big.models.download_calls == []


def test_accuracy_upgrade_rejected_while_recording(make, qtbot):
    h = make()
    c = h.controller
    c.ptt_pressed.emit()
    assert c.start_accuracy_upgrade() is False
    assert h.models.download_calls == []
    assert "ضبط" in c.ui_state()["last_message"]
    c.ptt_cancelled.emit()


def test_start_model_download_noop_for_installed_or_unknown_model(make, qtbot):
    h = make()
    c = h.controller
    assert c.start_model_download() is False
    assert c.start_model_download("unknown-model") is False
    assert h.models.download_calls == []
    assert "نصب شده" in c.ui_state()["last_message"]


# ---------------------------------------------------------------------------
# Start / shutdown
# ---------------------------------------------------------------------------
def test_start_installs_hook_timers_and_shutdown_releases_everything(make, qtbot):
    h = make()
    c = h.controller
    c.start()
    assert h.hook.started is True
    assert c._ui_timer.isActive()
    c.ptt_pressed.emit()
    assert c.ui_state()["recording"] is True
    c.shutdown()
    assert h.hook.stopped is True
    assert h.recorder.force_calls >= 1
    assert not c._ui_timer.isActive()
    assert c._shutting_down is True
    # Idempotent shutdown must not raise or double-stop the hook.
    c.shutdown()
    assert h.hook.stop_calls == 1
    # Further PTT/reconfigure/retry requests are ignored after shutdown.
    c.ptt_pressed.emit()
    assert c.apply_settings(Settings(shortcut="f8"))[0] is False
    assert c.start_microphone_test(1.0) is False
    assert c.retry_failed() is False


def test_first_run_detects_installer_registered_startup_and_reflects_it_in_settings(make, qtbot):
    startup = FakeStartup()
    startup.flag = True
    h = make(startup=startup)
    # No settings.json existed, but the installer's HKCU Run entry does.
    assert h.controller.settings.run_at_startup is True
    assert h.store.existed is True
    assert h.store.load().run_at_startup is True
    assert h.startup.calls == []  # detection only; controller.start() not called


def test_start_reports_hook_failure_without_crashing(make, qtbot):
    h = make()
    h.hook.start_error = RuntimeError("hook denied")
    h.controller.start()
    state = h.controller.ui_state()
    assert "میانبر سراسری" in state["last_message"] or "میانبر سراسری" in (
        h.notifications[-1][1] if h.notifications else ""
    )
    assert any("میانبر" in n[1] and n[2] for n in h.notifications)
    assert h.controller._hook_running is False


def test_start_reconciles_startup_setting_and_disables_it_if_registry_write_fails(make, qtbot):
    h = make(settings=Settings(run_at_startup=True))
    h.startup.result = (False, "ثبت اجرای خودکار با ویندوز ناموفق بود.")
    h.controller.start()
    assert h.startup.calls == [True]
    assert h.controller.settings.run_at_startup is False
    assert h.store.load().run_at_startup is False
    assert any("ویندوز" in n[1] and n[2] for n in h.notifications)


def test_ui_state_reports_selected_microphone_missing_and_fallback(make, qtbot):
    h = make(settings=Settings(model="large-v3-turbo", microphone="Windows WASAPI|Unplugged Mic"))
    c = h.controller
    c.refresh_devices()
    state = c.ui_state()
    assert state["mic_connected"] is True
    assert state["mic_selected_missing"] is True
    assert state["mic_label"] == FAKE_DEVICE.name  # falls back to default device
    c.ptt_pressed.emit()
    assert h.recorder.starts == ["Windows WASAPI|Unplugged Mic"]
    assert h.recorder.returned_device is FAKE_DEVICE
    assert any("پیش‌فرض" in n[1] for n in h.notifications)
    c.ptt_cancelled.emit()


def test_ui_state_with_no_microphones(make, qtbot):
    h = make()
    c = h.controller
    c._device_lister = lambda: []
    c.refresh_devices()
    state = c.ui_state()
    assert state["mic_connected"] is False
    assert state["mic_label"] == "هیچ میکروفونی یافت نشد"
    c.ptt_pressed.emit()
    assert h.recorder.starts == [None]
    c.ptt_cancelled.emit()

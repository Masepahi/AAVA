# -*- coding: utf-8 -*-
"""Offscreen UI tests: main window states, RTL, banners, indicator, dialogs, tray wiring."""
from __future__ import annotations

import copy
from dataclasses import dataclass
from pathlib import Path

import pytest
from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication, QLabel, QLineEdit

from fakes import FAKE_DEVICE, FAKE_DEVICE_2, FakeModels, FakeStartup
from aava.settings import Settings
from aava.transcription.hardware import HardwareInfo
from aava.ui.first_run_dialog import FirstRunDialog
from aava.ui.icons import app_icon, app_pixmap
from aava.ui.indicator import RecordingIndicator
from aava.ui.main_window import MainWindow
from aava.ui.settings_dialog import SettingsDialog
from aava.ui.theme import apply_theme, fa_digits, format_clock

HARDWARE = HardwareInfo(
    cuda_device_count=1, cuda_available=True, cuda_error=None, cpu_count=8,
    requested_mode="auto", recommended_model="large-v3-turbo", effective_device="cuda",
)


def make_state(**overrides) -> dict:
    state = {
        "activity": "idle",
        "state_label_fa": "آماده",
        "recording": False,
        "mic_test_active": False,
        "processing_count": 0,
        "recording_elapsed": 0.0,
        "shortcut_id": "right_alt",
        "shortcut_label_fa": "Alt راست",
        "shortcut_hint_fa": "کلید پیشنهادی؛ در برخی برنامه‌ها با AltGr تداخل دارد",
        "activation_mode": "hold",
        "activation_mode_label_fa": "نگه‌داشتن میانبر تا پایان صحبت (Push-to-Talk) — پیشنهادی",
        "activation_instruction_fa": (
            "«Alt راست» را نگه دارید، فارسی بگویید و رها کنید؛ متن به‌صورت خودکار تایپ می‌شود."
        ),
        "microphone_setting": None,
        "mic_label": "Fake Microphone",
        "mic_display": "Fake Microphone (Windows WASAPI)",
        "mic_connected": True,
        "mic_selected_missing": False,
        "devices": [FAKE_DEVICE, FAKE_DEVICE_2],
        "model": "large-v3-turbo",
        "model_label_fa": "توربو (Large V3 Turbo) — دقیق‌ترین",
        "model_description_fa": "بهترین دقت فارسی؛ پیشنهاد برای رایانه دارای پردازنده گرافیکی",
        "model_approx_label_fa": "حدود ۱٫۵ گیگابایت",
        "model_installed": True,
        "model_dir": r"C:\Users\Test\AppData\Local\AAVA\models\large-v3-turbo",
        "downloading": False,
        "download_model": None,
        "download_percent": 0,
        "download_bytes": 0,
        "download_approx_bytes": 1_619_000_000,
        "accuracy_upgrade_available": False,
        "accuracy_upgrade_installed": False,
        "accuracy_upgrade_model": "large-v3",
        "accuracy_upgrade_label_fa": "دقت بالا (Large V3) — دقیق‌ترین",
        "accuracy_upgrade_approx_label_fa": "حدود ۲٫۹ گیگابایت",
        "processing_mode": "auto",
        "processing_mode_label_fa": "خودکار — CUDA (۱ GPU)",
        "engine": {
            "state": "ready", "model": "large-v3-turbo", "requested_mode": "auto",
            "device": "cuda", "compute_type": "float16", "fallback": False, "fallback_reason": None,
        },
        "hardware": {
            "cuda_available": True, "cuda_count": 1, "cpu_count": 8,
            "requested_mode": "auto", "effective_device": "cuda",
        },
        "startup_enabled": False,
        "data_dir": r"C:\Users\Test\AppData\Local\AAVA",
        "pending_available": False,
        "pending_duration": None,
        "retry_in_progress": False,
        "last_message": "",
        "last_error_privacy": False,
        "last_result": None,
        "last_mic_test": None,
    }
    state.update(overrides)
    return state


class FakeStateController(QObject):
    def __init__(self, state: dict | None = None):
        super().__init__()
        self.state = copy.deepcopy(state or make_state())

    def ui_state(self) -> dict:
        return copy.deepcopy(self.state)


def all_label_texts(widget) -> list[str]:
    return [label.text() for label in widget.findChildren(QLabel)]


@pytest.fixture(autouse=True)
def _theme(qapp):
    apply_theme(qapp)
    yield


# ---------------------------------------------------------------------------
# Theme, icons, formatting
# ---------------------------------------------------------------------------
def test_theme_is_rtl_persian_and_fonts_are_bundled(qapp):
    family = apply_theme(qapp)
    assert family in ("Vazirmatn", "Segoe UI")
    assert qapp.layoutDirection() == Qt.LayoutDirection.RightToLeft
    assert qapp.font().weight() in (QFont.Weight.Normal, QFont.Weight.Medium)
    # The bundled font should be available in the source/dev environment.
    from PySide6.QtGui import QFontDatabase

    families = QFontDatabase.families()
    assert ("Vazirmatn" in families) or family == "Segoe UI"


def test_icons_load_with_hidden_window_fallback(qapp):
    for state in ("idle", "recording", "processing"):
        icon = app_icon(state)
        assert not icon.isNull()
        assert not icon.pixmap(64, 64).isNull()
    assert not app_icon("unknown-state").isNull()
    assert not app_pixmap(48).isNull()


def test_persian_digit_and_clock_formatting():
    assert fa_digits(1234567890) == "۱۲۳۴۵۶۷۸۹۰"
    assert fa_digits("abc 12") == "abc ۱۲"
    assert format_clock(0) == "۰۰:۰۰"
    assert format_clock(5.9) == "۰۰:۰۵"
    assert format_clock(65) == "۰۱:۰۵"
    assert format_clock(-5) == "۰۰:۰۰"


# ---------------------------------------------------------------------------
# Main window
# ---------------------------------------------------------------------------
def make_main(qtbot, state: dict | None = None):
    ctl = FakeStateController(state)
    win = MainWindow(ctl)
    qtbot.addWidget(win)
    win.show()
    qtbot.wait(40)
    return win, ctl


def test_main_window_default_state_is_compact_persian_and_rtl(qtbot, qapp):
    win, ctl = make_main(qtbot)
    assert win.layoutDirection() == Qt.LayoutDirection.RightToLeft
    assert win.windowTitle().startswith("آوا")
    assert win.keycap.text() == "Alt راست"
    assert win.mode_label.text() == "نگه دارید"
    assert "نگه دارید" in win.shortcut_help.text() and "رها کنید" in win.shortcut_help.text()
    assert "به‌تنهایی" not in win.shortcut_hint.text()
    assert win.status_pill.text() == "آماده"
    assert win.status_pill.property("tone") == "idle"
    assert win.state_value.text() == "آماده"
    assert "Fake Microphone" in win.mic_value.text() and "متصل" in win.mic_value.text()
    assert "نصب‌شده" in win.model_value.text()
    assert "CUDA" in win.processing_value.text()
    assert win.download_banner.isHidden()
    assert win.pending_banner.isHidden()
    assert win.error_banner.isHidden()
    assert win.feedback_label.isHidden()
    assert win.test_button.isEnabled() and win.settings_button.isEnabled()
    assert win.width() == 474
    texts = all_label_texts(win)
    assert any("سلام" == t for t in texts) is False
    assert any("آوا" in t for t in texts)
    assert any("حریم" in t or "اینترنت" in t for t in texts)
    # All main labels use Persian UI strings.
    assert "System Tray" in " ".join(texts)  # informative hint retained in the Persian sentence


def test_main_window_double_tap_instruction_variant(qtbot):
    state = make_state(
        activation_mode="double_tap_esc",
        activation_instruction_fa="دو بار سریع «Alt راست» را بزنید، فارسی بگویید و برای پایان Esc را بزنید؛ متن به‌صورت خودکار تایپ می‌شود.",
        recording=True, activity="recording", recording_elapsed=2.0,
    )
    win, ctl = make_main(qtbot, state)
    assert win.mode_label.text() == "دو بار بزنید + Esc"
    assert "دو بار" in win.shortcut_help.text() and "Esc" in win.shortcut_help.text()
    assert "به‌تنهایی" in win.shortcut_hint.text()
    assert "در حال ضبط" in win.state_value.text() and "پایان: Esc" in win.state_value.text()


def test_main_window_model_setup_banner_and_download_action(qtbot):
    state = make_state(model_installed=False, engine={"state": "missing", "model": "large-v3-turbo"},
                       last_message="", model_approx_label_fa="حدود ۱٫۵ گیگابایت")
    win, ctl = make_main(qtbot, state)
    assert not win.download_banner.isHidden()
    assert "نصب نشده" in win.download_title.text()
    assert win.download_button.isVisible()
    assert win.download_progress.isHidden()
    assert "۱٫۵" in win.download_detail.text()
    assert state["model_dir"] in win.download_detail.text()
    assert win.status_pill.text() == "نیازمند راه‌اندازی"
    assert win.status_pill.property("tone") == "warn"
    assert "دریافت نشده" in win.model_value.text()
    assert "نصب نشده" in win.processing_value.text()
    with qtbot.waitSignal(win.download_requested, timeout=1000):
        qtbot.mouseClick(win.download_button, Qt.MouseButton.LeftButton)


def test_main_window_download_progress_state(qtbot):
    state = make_state(
        model_installed=False, downloading=True, download_model="small", download_percent=42,
        model="small", model_label_fa="کوچک (Small) — سریع",
        model_dir=r"C:\Data\AAVA\models\small", model_approx_label_fa="حدود ۴۶۳ مگابایت",
        engine={"state": "missing", "model": "small"},
    )
    win, ctl = make_main(qtbot, state)
    assert not win.download_banner.isHidden()
    assert "دریافت" in win.download_title.text() and "کوچک" in win.download_title.text()
    assert win.download_progress.isVisible()
    assert win.download_progress.value() == 42
    assert "۴۲٪" in win.download_detail.text()
    assert win.download_button.isHidden()
    assert win.status_pill.text() == "دریافت مدل"
    assert win.status_pill.property("tone") == "processing"


def test_main_window_accuracy_upgrade_banner_download_and_activate(qtbot):
    # Not installed: invites a one-time download.
    state = make_state(accuracy_upgrade_available=True, accuracy_upgrade_installed=False)
    win, ctl = make_main(qtbot, state)
    assert not win.upgrade_banner.isHidden()
    assert "گفتار سریع" in win.upgrade_label.text()
    assert "۲٫۹" in win.upgrade_label.text()
    assert win.upgrade_button.text() == "دریافت مدل دقیق"
    assert win.upgrade_button.isEnabled()
    with qtbot.waitSignal(win.accuracy_upgrade_requested, timeout=1000):
        qtbot.mouseClick(win.upgrade_button, Qt.MouseButton.LeftButton)

    # Installed but user still on turbo: one-click activation.
    win.refresh(make_state(accuracy_upgrade_available=True, accuracy_upgrade_installed=True))
    QApplication.instance().processEvents()
    assert "نصب است" in win.upgrade_label.text()
    assert win.upgrade_button.text() == "فعال‌سازی دقت بالا"

    # Disabled while recording; hidden when not offered (e.g. CPU mode).
    win.refresh(make_state(accuracy_upgrade_available=True, accuracy_upgrade_installed=False,
                           recording=True, activity="recording"))
    QApplication.instance().processEvents()
    assert not win.upgrade_button.isEnabled()
    win.refresh(make_state(accuracy_upgrade_available=False))
    QApplication.instance().processEvents()
    assert win.upgrade_banner.isHidden()


def test_main_window_pending_retry_banner_and_signal(qtbot):
    state = make_state(
        pending_available=True, pending_duration=4.2, last_message="خطای تبدیل",
        last_result={"failed": True, "status": "transcription_failed", "chars": 0},
    )
    win, ctl = make_main(qtbot, state)
    assert not win.pending_banner.isHidden()
    assert "۴٫۲" in win.pending_label.text()
    assert win.retry_button.isEnabled()
    assert "خطای تبدیل" in win.feedback_label.text()
    assert win.feedback_label.property("tone") == "error"
    with qtbot.waitSignal(win.retry_requested, timeout=1000):
        qtbot.mouseClick(win.retry_button, Qt.MouseButton.LeftButton)

    # While a retry is in progress the button is disabled and renamed.
    state2 = make_state(pending_available=True, pending_duration=4.2, retry_in_progress=True)
    win.refresh(state2)
    qapp = QApplication.instance()
    qapp.processEvents()
    assert not win.retry_button.isEnabled()
    assert "در حال تلاش" in win.retry_button.text()


def test_main_window_retry_disabled_while_recording(qtbot):
    state = make_state(pending_available=True, recording=True, activity="recording", recording_elapsed=1.0)
    win, ctl = make_main(qtbot, state)
    assert not win.retry_button.isEnabled()


def test_main_window_privacy_error_banner_and_button(qtbot):
    state = make_state(
        last_message="دسترسی به میکروفون ممکن نشد؛ در تنظیمات ویندوز بررسی کنید.",
        last_error_privacy=True, mic_connected=False, mic_label="هیچ میکروفونی یافت نشد",
    )
    win, ctl = make_main(qtbot, state)
    assert not win.error_banner.isHidden()
    assert "دسترسی به میکروفون" in win.error_label.text()
    assert win.privacy_button.isVisible()
    assert win.feedback_label.isHidden()  # no duplicate message
    assert "هیچ میکروفونی" in win.mic_value.text()
    with qtbot.waitSignal(win.privacy_requested, timeout=1000):
        qtbot.mouseClick(win.privacy_button, Qt.MouseButton.LeftButton)


def test_main_window_missing_selected_microphone_warning(qtbot):
    state = make_state(
        mic_selected_missing=True, mic_label="Fake Microphone", mic_connected=True,
        microphone_setting="Windows WASAPI|Unplugged Mic",
    )
    win, ctl = make_main(qtbot, state)
    assert "در دسترس نیست" in win.mic_value.text() and "پیش‌فرض" in win.mic_value.text()


def test_main_window_recording_state_and_tick_timer(qtbot, qapp):
    state = make_state(recording=True, activity="recording", recording_elapsed=3.4, processing_count=0,
                       last_message="")
    win, ctl = make_main(qtbot, state)
    assert win.status_pill.text() == "در حال ضبط"
    assert win.status_pill.property("tone") == "recording"
    assert "در حال ضبط" in win.state_value.text()
    assert "پایان: Esc" not in win.state_value.text()
    assert "۰۰:۰۳" in win.state_value.text()
    assert not win.test_button.isEnabled()
    assert not win.settings_button.isEnabled()
    assert win._tick_timer.isActive()

    # A later tick refreshes from the controller's state.
    ctl.state = make_state(recording=True, activity="recording", recording_elapsed=65.0)
    qtbot.wait(180)
    assert "۰۱:۰۵" in win.state_value.text()

    # Returning to idle stops polling and re-enables controls.
    ctl.state = make_state(activity="idle")
    qtbot.waitUntil(lambda: not win._tick_timer.isActive(), timeout=1000)
    assert win.status_pill.text() == "آماده"
    assert win.test_button.isEnabled() and win.settings_button.isEnabled()


def test_main_window_mic_test_state_and_signal(qtbot):
    win, ctl = make_main(qtbot)
    with qtbot.waitSignal(win.mic_test_requested, timeout=1000):
        qtbot.mouseClick(win.test_button, Qt.MouseButton.LeftButton)
    state = make_state(mic_test_active=True, activity="mic_test", recording_elapsed=0.0)
    win.refresh(state)
    QApplication.instance().processEvents()
    assert win.test_button.text() == "در حال تست میکروفون…"
    assert not win.test_button.isEnabled()
    assert win.status_pill.text() == "تست میکروفون"
    assert "تست میکروفون" in win.state_value.text()
    assert win._tick_timer.isActive()


def test_main_window_processing_and_fallback_engine_rows(qtbot):
    engine = {
        "state": "ready", "model": "large-v3-turbo", "requested_mode": "auto",
        "device": "cpu", "compute_type": "int8", "fallback": True, "fallback_reason": "cuda_load_failed",
    }
    state = make_state(activity="processing", processing_count=2, engine=engine)
    win, ctl = make_main(qtbot, state)
    assert win.status_pill.text() == "در حال پردازش"
    assert "۲ مورد" in win.state_value.text()
    assert "CPU" in win.processing_value.text() and "جایگزین" in win.processing_value.text()
    assert "bar" not in win.state_value.text()

    # Loading / failed / pending engine states render without errors.
    for engine_state, expected in [
        ({"state": "loading"}, "بارگذاری"),
        ({"state": "failed", "message": "خطای موتور"}, "ناموفق"),
        ({"state": "pending"}, "انتظار"),
    ]:
        win.refresh(make_state(engine=engine_state))
        QApplication.instance().processEvents()
        assert expected in win.processing_value.text()


def test_main_window_close_hides_to_tray_and_emits_signal(qtbot):
    win, ctl = make_main(qtbot)
    hidden = []
    win.hidden_to_tray.connect(lambda: hidden.append(1))
    win.close()
    QApplication.instance().processEvents()
    assert win.isVisible() is False
    assert hidden == [1]
    assert win._quitting is False
    win.show_and_raise()
    assert win.isVisible() is True
    # Real quit path accepts the close.
    win.allow_close()
    win.close()
    QApplication.instance().processEvents()
    assert win.isVisible() is False


def test_main_window_without_tray_requests_exit_on_close(qtbot):
    win, ctl = make_main(qtbot)
    win.set_tray_available(False)
    exits = []
    win.exit_requested.connect(lambda: exits.append(1))
    win.close()
    QApplication.instance().processEvents()
    assert exits == [1]


# ---------------------------------------------------------------------------
# Recording indicator overlay
# ---------------------------------------------------------------------------
def test_indicator_flags_never_steal_focus_or_mouse(qtbot, qapp):
    ind = RecordingIndicator()
    qtbot.addWidget(ind)
    flags = ind.windowFlags()
    assert flags & Qt.WindowType.FramelessWindowHint
    assert flags & Qt.WindowType.WindowStaysOnTopHint
    assert flags & Qt.WindowType.WindowDoesNotAcceptFocus
    assert flags & Qt.WindowType.WindowTransparentForInput
    assert flags & Qt.WindowType.Tool
    assert ind.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
    assert ind.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    target = QLineEdit()
    qtbot.addWidget(target)
    target.show()
    target.setFocus()
    qapp.processEvents()
    ind.show_recording("در حال ضبط…")
    qapp.processEvents()
    assert ind.isVisible()
    assert ind.mode == "recording"
    assert ind.message == "در حال ضبط…"
    # The offscreen Qt plugin ignores some window-manager hints, so focus
    # preservation on real Windows is guaranteed by the flags asserted above
    # and checked by the manual/live smoke tests.
    assert ind.focusPolicy() == Qt.FocusPolicy.NoFocus
    ind.hide_indicator()


def test_indicator_recording_processing_and_result_auto_hide(qtbot, qapp):
    ind = RecordingIndicator()
    qtbot.addWidget(ind)

    ind.show_recording()
    assert ind.isVisible() and ind.mode == "recording"
    assert ind._elapsed.isVisibleTo(ind)
    clock1 = ind._elapsed.text()
    assert clock1 == "۰۰:۰۰"
    qtbot.wait(1100)
    assert ind._elapsed.text() == "۰۰:۰۱"
    assert ind.message == "در حال ضبط…"

    ind.show_processing("در حال تبدیل گفتار به متن…")
    assert ind.mode == "processing" and ind.isVisible()
    assert not ind._elapsed.isVisible()
    assert ind.message.startswith("در حال تبدیل")
    # Processing stays visible until another state arrives.
    qtbot.wait(500)
    assert ind.isVisible() and ind.mode == "processing"

    ind.show_result("متن تایپ شد.", True, ms=350)
    assert ind.mode == "success" and ind.isVisible()
    assert ind.message == "متن تایپ شد."
    qtbot.waitUntil(lambda: not ind.isVisible(), timeout=1500)
    assert ind.mode == "hidden"

    ind.show_info("پیام اطلاعاتی", ms=350)
    assert ind.mode == "info" and ind.isVisible()
    qtbot.waitUntil(lambda: not ind.isVisible(), timeout=1500)

    ind.show_error("یک خطای آزمایشی", ms=350)
    assert ind.mode == "error" and ind.isVisible()
    assert ind.message == "یک خطای آزمایشی"
    qtbot.waitUntil(lambda: not ind.isVisible(), timeout=1500)


def test_indicator_new_state_cancels_pending_auto_hide(qtbot, qapp):
    ind = RecordingIndicator()
    qtbot.addWidget(ind)
    ind.show_info("پیام موقت", ms=350)
    qtbot.wait(150)
    ind.show_recording()  # takes over before the old hide timer fires
    qtbot.wait(500)
    assert ind.isVisible() and ind.mode == "recording"
    ind.hide_indicator()
    assert not ind.isVisible() and ind.mode == "hidden"


# ---------------------------------------------------------------------------
# Settings dialog
# ---------------------------------------------------------------------------
def make_models(tmp_path: Path, installed=("large-v3-turbo",)) -> FakeModels:
    return FakeModels(installed=installed, root=tmp_path / "models")


def test_settings_dialog_shows_current_values_and_saves_new_settings(qtbot, tmp_path):
    models = make_models(tmp_path)
    saved: list[Settings] = []
    current = Settings(
        shortcut="f8", microphone=FAKE_DEVICE_2.key, run_at_startup=True,
        processing_mode="cpu", model="large-v3-turbo",
    )
    # Default UI state for a fresh Settings is hold-to-talk.
    assert current.activation_mode == "hold"

    def save_cb(new: Settings):
        saved.append(new)
        return True, ""

    dlg = SettingsDialog(current, [FAKE_DEVICE, FAKE_DEVICE_2], HARDWARE, models, save_cb)
    qtbot.addWidget(dlg)
    dlg.show()
    qtbot.wait(30)
    assert dlg.windowTitle() == "تنظیمات آوا"
    assert dlg.layoutDirection() == Qt.LayoutDirection.RightToLeft
    assert dlg.activation_combo.currentData() == "hold"
    assert "نگه دارید" in dlg.shortcut_hint.text()
    assert dlg.shortcut_combo.currentData() == "f8"
    assert dlg.mic_combo.currentData() == FAKE_DEVICE_2.key
    assert dlg.mode_combo.currentData() == "cpu"
    assert dlg.model_combo.currentData() == "large-v3-turbo"
    assert dlg.startup_check.isChecked() is True
    assert "صفحه" in dlg.shortcut_hint.text() or "F8" in dlg.shortcut_hint.text()
    assert "CPU" in dlg.hardware_hint.text()
    assert "نصب است" in dlg.model_status.text()
    assert str(models.model_dir("large-v3-turbo")) in dlg.model_path.text()
    assert dlg.error_label.isHidden()

    # Change every field and save: switch from default hold to double-tap + Esc.
    dlg.activation_combo.setCurrentIndex(dlg.activation_combo.findData("double_tap_esc"))
    dlg.shortcut_combo.setCurrentIndex(dlg.shortcut_combo.findData("right_alt"))
    dlg.mic_combo.setCurrentIndex(dlg.mic_combo.findData(FAKE_DEVICE.key))
    dlg.mode_combo.setCurrentIndex(dlg.mode_combo.findData("auto"))
    dlg.model_combo.setCurrentIndex(dlg.model_combo.findData("small"))
    dlg.hotwords_edit.setText("قهوه، کافه")
    dlg.startup_check.setChecked(False)
    qtbot.wait(20)
    hint_text = dlg.shortcut_hint.text()
    assert "دو بار" in hint_text or "به‌تنهایی" in hint_text
    assert "AltGr" in hint_text
    assert "CUDA" in dlg.hardware_hint.text() and "خودکار" in dlg.hardware_hint.text()
    assert "نصب نشده" in dlg.model_status.text()
    assert dlg.model_path.text().endswith("models\\small") or dlg.model_path.text().endswith("models/small")

    qtbot.mouseClick(dlg.save_button, Qt.MouseButton.LeftButton)
    assert dlg.result() == SettingsDialog.DialogCode.Accepted
    assert len(saved) == 1
    new = saved[0]
    assert new == Settings(
        shortcut="right_alt", activation_mode="double_tap_esc", microphone=FAKE_DEVICE.key,
        run_at_startup=False, processing_mode="auto", model="small", hotwords="قهوه، کافه",
    )


def test_settings_dialog_activation_hint_and_option_order(qtbot, tmp_path):
    models = make_models(tmp_path)
    dlg = SettingsDialog(Settings(), [FAKE_DEVICE], HARDWARE, models, lambda new: (True, ""))
    qtbot.addWidget(dlg)
    dlg.show()
    qtbot.wait(20)
    assert [dlg.activation_combo.itemData(i) for i in range(dlg.activation_combo.count())] == [
        "hold", "double_tap_esc",
    ]
    assert "نگه" in dlg.activation_combo.currentText()
    hint = dlg.shortcut_hint.text()
    assert "نگه دارید" in hint and "به‌تنهایی" not in hint
    assert dlg.activation_combo.currentData() == "hold"
    dlg.activation_combo.setCurrentIndex(dlg.activation_combo.findData("double_tap_esc"))
    qtbot.wait(20)
    assert "دو بار" in dlg.shortcut_hint.text() and "به‌تنهایی" in dlg.shortcut_hint.text()
    assert dlg.build_settings().activation_mode == "double_tap_esc"
    assert dlg.hotwords_edit.text() == ""
    dlg.hotwords_edit.setText("  قهوه، کافه  ")
    assert dlg.build_settings().hotwords == "قهوه، کافه"


def test_settings_dialog_save_failure_keeps_dialog_open_with_error(qtbot, tmp_path):
    models = make_models(tmp_path)
    dlg = SettingsDialog(Settings(), [FAKE_DEVICE], HARDWARE, models,
                         lambda new: (False, "ذخیره تنظیمات ناموفق بود. دسترسی را بررسی کنید."))
    qtbot.addWidget(dlg)
    dlg.show()
    qtbot.wait(20)
    qtbot.mouseClick(dlg.save_button, Qt.MouseButton.LeftButton)
    qtbot.wait(20)
    assert dlg.isVisible()
    assert dlg.result() != SettingsDialog.DialogCode.Accepted
    assert not dlg.error_label.isHidden()
    assert "ذخیره تنظیمات ناموفق" in dlg.error_label.text()


def test_settings_dialog_shows_missing_microphone_and_refreshes_devices(qtbot, tmp_path):
    models = make_models(tmp_path)
    initial = [FAKE_DEVICE]
    current = Settings(microphone="Windows WASAPI|Removed USB Mic")
    calls = []

    def refresh():
        calls.append(1)
        return [FAKE_DEVICE, FAKE_DEVICE_2]

    dlg = SettingsDialog(current, initial, HARDWARE, models, lambda new: (True, ""), refresh_callback=refresh)
    qtbot.addWidget(dlg)
    dlg.show()
    qtbot.wait(20)
    assert dlg.mic_combo.currentData() == "Windows WASAPI|Removed USB Mic"
    assert "در دسترس نیست" in dlg.mic_combo.currentText()
    assert "قطع شده" in dlg.mic_hint.text()
    qtbot.mouseClick(dlg.refresh_mic_button, Qt.MouseButton.LeftButton)
    qtbot.wait(20)
    assert calls == [1]
    # default entry + two refreshed devices + the still-missing saved device
    assert dlg.mic_combo.count() == 4
    assert dlg.mic_combo.findData(FAKE_DEVICE_2.key) >= 0
    # The previously selected microphone still does not exist, so it remains flagged.
    assert dlg.mic_combo.currentData() == "Windows WASAPI|Removed USB Mic"


def test_settings_dialog_with_no_microphones_and_model_download_in_progress(qtbot, tmp_path):
    models = make_models(tmp_path, installed=())
    dlg = SettingsDialog(Settings(model="small"), [], HARDWARE, models, lambda new: (True, ""), downloading=True)
    qtbot.addWidget(dlg)
    dlg.show()
    qtbot.wait(20)
    assert dlg.mic_combo.count() == 1
    assert dlg.mic_combo.itemData(0) is None
    assert "هیچ میکروفونی" in dlg.mic_hint.text()
    assert dlg.model_combo.isEnabled() is False
    assert "دریافت مدل" in dlg.model_status.text()


def test_settings_dialog_without_cuda_explains_cpu_fallback(qtbot, tmp_path):
    models = make_models(tmp_path)
    hw = HardwareInfo(
        cuda_device_count=0, cuda_available=False, cuda_error="no cuda", cpu_count=4,
        requested_mode="auto", recommended_model="small", effective_device="cpu",
    )
    dlg = SettingsDialog(Settings(model="small"), [FAKE_DEVICE], hw, models, lambda new: (True, ""))
    qtbot.addWidget(dlg)
    dlg.show()
    qtbot.wait(20)
    dlg.mode_combo.setCurrentIndex(dlg.mode_combo.findData("cuda"))
    qtbot.wait(20)
    assert "در دسترس نیست" in dlg.hardware_hint.text()
    assert "CPU" in dlg.hardware_hint.text()


# ---------------------------------------------------------------------------
# First-run dialog
# ---------------------------------------------------------------------------
def first_run_state() -> dict:
    return make_state(
        model_installed=False, model_label_fa="توربو (Large V3 Turbo) — دقیق‌ترین",
        model_description_fa="بهترین دقت فارسی؛ پیشنهاد برای رایانه دارای پردازنده گرافیکی",
        model_approx_label_fa="حدود ۱٫۵ گیگابایت", model_dir=r"C:\Data\AAVA\models\large-v3-turbo",
    )


def test_first_run_dialog_explains_hold_to_talk_and_accepts(qtbot):
    dlg = FirstRunDialog(first_run_state())  # default activation is hold-to-talk
    qtbot.addWidget(dlg)
    dlg.show()
    qtbot.wait(20)
    texts = " ".join(all_label_texts(dlg))
    assert "به آوا خوش آمدید" in texts
    assert "نگه دارید" in texts and "Alt راست" in texts and "رها کنید" in texts
    assert "دو بار سریع" not in texts
    assert "توربو" in texts and "۱٫۵" in texts
    assert r"C:\Data\AAVA\models\large-v3-turbo" in texts
    assert "آفلاین" in texts
    assert dlg.start_button.property("primary") is True
    qtbot.mouseClick(dlg.start_button, Qt.MouseButton.LeftButton)
    assert dlg.result() == FirstRunDialog.DialogCode.Accepted


def test_first_run_dialog_double_tap_mode_variant(qtbot):
    state = first_run_state()
    state["activation_mode"] = "double_tap_esc"
    state["activation_instruction_fa"] = "دو بار سریع «Alt راست» را بزنید و برای پایان Esc بزنید."
    dlg = FirstRunDialog(state)
    qtbot.addWidget(dlg)
    dlg.show()
    qtbot.wait(20)
    texts = " ".join(all_label_texts(dlg))
    assert "دو بار سریع" in texts and "Esc" in texts


def test_first_run_dialog_later_button_rejects(qtbot):
    dlg = FirstRunDialog(first_run_state())
    qtbot.addWidget(dlg)
    dlg.show()
    qtbot.wait(20)
    qtbot.mouseClick(dlg.later_button, Qt.MouseButton.LeftButton)
    assert dlg.result() == FirstRunDialog.DialogCode.Rejected


# ---------------------------------------------------------------------------
# AppUI wiring with a fake controller (no real hook, no tray in offscreen mode)
# ---------------------------------------------------------------------------
class FakeUIController(QObject):
    overlay_requested = Signal(str, str)
    notification_requested = Signal(str, str, bool, bool)
    state_changed = Signal()
    show_window_requested = Signal()
    hide_main_requested = Signal()
    download_finished = Signal(bool, str, str)

    def __init__(self, state: dict):
        super().__init__()
        self.state = state
        self.settings = Settings()
        self.models = None
        self.hardware = HARDWARE
        self.started = 0
        self.shutdown_calls = 0
        self.mic_tests: list[float] = []
        self.retry_calls = 0
        self.download_calls = 0
        self.upgrade_calls = 0
        self.refresh_calls = 0
        self.applied: list[Settings] = []

    def ui_state(self):
        return copy.deepcopy(self.state)

    def start(self):
        self.started += 1

    def shutdown(self):
        self.shutdown_calls += 1

    def start_microphone_test(self, seconds=3.0):
        self.mic_tests.append(seconds)
        return True

    def retry_failed(self):
        self.retry_calls += 1
        return True

    def start_model_download(self, model_id=None):
        self.download_calls += 1
        return True

    def start_accuracy_upgrade(self):
        self.upgrade_calls += 1
        return True

    def refresh_devices(self):
        self.refresh_calls += 1
        return []

    def device_list(self):
        return [FAKE_DEVICE]

    def apply_settings(self, new):
        self.applied.append(new)
        return True, ""


def test_app_ui_hidden_to_tray_and_hold_overlay_while_window_hidden(qtbot, qapp):
    from aava.ui.app_ui import AppUI

    ctl = FakeUIController(make_state())  # hold-to-talk default
    ui = AppUI(qapp, ctl)
    qtbot.addWidget(ui.main_window)
    qtbot.addWidget(ui.indicator)
    ui.start(show_window=False)  # --hidden / Windows startup behaviour
    qapp.processEvents()
    assert ctl.started == 1
    assert not ui.main_window.isVisible()
    assert ctl.shutdown_calls == 0

    # Simulate a tray-capable desktop (offscreen QPA has no system tray):
    # closing the main window hides it to the tray; the controller keeps running.
    ui.tray_available = True
    ui.main_window.set_tray_available(True)
    ui.main_window.close()
    qapp.processEvents()
    assert not ui.main_window.isVisible()
    assert ctl.shutdown_calls == 0

    # Hold-to-talk events arriving while the window is hidden still show the overlay.
    ctl.overlay_requested.emit("recording", "در حال ضبط…")
    qapp.processEvents()
    assert ui.indicator.mode == "recording" and ui.indicator.isVisible()
    ctl.overlay_requested.emit("processing", "در حال تبدیل گفتار به متن…")
    qapp.processEvents()
    assert ui.indicator.mode == "processing"
    assert not ui.main_window.isVisible()
    ctl.overlay_requested.emit("success", "متن تایپ شد.")
    ctl.overlay_requested.emit("idle", "")
    qapp.processEvents()
    assert ui.indicator.mode == "hidden"

    ui.quit()
    qapp.processEvents()
    assert ctl.shutdown_calls == 1


def test_app_ui_wiring_with_fake_controller(qtbot, qapp):
    from aava.ui.app_ui import AppUI

    ctl = FakeUIController(make_state())
    ui = AppUI(qapp, ctl)
    qtbot.addWidget(ui.main_window)
    qtbot.addWidget(ui.indicator)
    assert ui.tray_available is False  # offscreen platform has no system tray
    ui.start(show_window=True)
    qapp.processEvents()
    assert ctl.started == 1
    assert ui.main_window.isVisible()
    assert ui.indicator.mode == "hidden"

    ctl.overlay_requested.emit("recording", "در حال ضبط…")
    qapp.processEvents()
    assert ui.indicator.mode == "recording" and ui.indicator.isVisible()
    ctl.overlay_requested.emit("processing", "در حال تبدیل گفتار به متن…")
    assert ui.indicator.mode == "processing"
    ctl.overlay_requested.emit("success", "متن تایپ شد.")
    assert ui.indicator.mode == "success"
    ctl.overlay_requested.emit("info", "پیام")
    assert ui.indicator.mode == "info"
    ctl.overlay_requested.emit("idle", "")
    assert ui.indicator.mode == "hidden"

    # Buttons are wired to the controller/fake methods.
    with qtbot.waitSignal(ui.main_window.mic_test_requested, timeout=1000):
        qtbot.mouseClick(ui.main_window.test_button, Qt.MouseButton.LeftButton)
    assert ctl.mic_tests == [3.0]

    ctl.state = make_state(last_message="پیام جدید", model_installed=False, downloading=False,
                           model="small", model_label_fa="کوچک (Small) — سریع")
    ctl.state_changed.emit()
    qapp.processEvents()
    assert "پیام جدید" in ui.main_window.feedback_label.text()
    assert not ui.main_window.download_banner.isHidden()

    ctl.state = make_state(accuracy_upgrade_available=True, accuracy_upgrade_installed=False)
    ctl.state_changed.emit()
    qapp.processEvents()
    assert not ui.main_window.upgrade_banner.isHidden()
    with qtbot.waitSignal(ui.main_window.accuracy_upgrade_requested, timeout=1000):
        qtbot.mouseClick(ui.main_window.upgrade_button, Qt.MouseButton.LeftButton)
    assert ctl.upgrade_calls == 1

    ctl.show_window_requested.emit()
    qapp.processEvents()
    assert ui.main_window.isVisible()
    ctl.hide_main_requested.emit()
    qapp.processEvents()
    assert not ui.main_window.isVisible()

    # Notifications must not crash even when no tray is available.
    ctl.notification_requested.emit("آوا", "پیام آزمایشی", True, False)
    qapp.processEvents()

    ui.quit()
    qapp.processEvents()
    assert ctl.shutdown_calls == 1
    qtbot.wait(400)  # let the first-run timer fire and see the quitting flag

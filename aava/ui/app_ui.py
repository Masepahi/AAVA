"""Top-level UI wiring: main window, tray icon, overlay indicator and dialogs."""
from __future__ import annotations

import logging

from PySide6.QtCore import QObject, QTimer, Qt, Slot
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from ..audio.devices import open_microphone_privacy_settings
from ..controller import AppController
from .first_run_dialog import FirstRunDialog
from .icons import app_icon
from .indicator import RecordingIndicator
from .main_window import MainWindow
from .settings_dialog import SettingsDialog

logger = logging.getLogger("aava.ui")


class AppUI(QObject):
    def __init__(self, app: QApplication, controller: AppController, parent: QObject | None = None):
        super().__init__(parent)
        self.app = app
        self.controller = controller
        self._quitting = False
        self._settings_dialog: SettingsDialog | None = None
        self._first_run_shown = False
        self._tray_notice_shown = False
        self._tray_icon_state = ""
        self._tray_tooltip = ""

        self.main_window = MainWindow(controller)
        self.indicator = RecordingIndicator()

        self.tray_available = bool(QSystemTrayIcon.isSystemTrayAvailable())
        self.tray = QSystemTrayIcon(app_icon("idle"), self)
        self._build_tray()
        self.main_window.set_tray_available(self.tray_available)

        # Main window user intents
        self.main_window.settings_requested.connect(self.open_settings)
        self.main_window.mic_test_requested.connect(self._on_mic_test)
        self.main_window.retry_requested.connect(self.controller.retry_failed)
        self.main_window.download_requested.connect(self._on_download_clicked)
        self.main_window.accuracy_upgrade_requested.connect(self._on_accuracy_upgrade_clicked)
        self.main_window.privacy_requested.connect(self._on_privacy_clicked)
        self.main_window.hidden_to_tray.connect(self._on_hidden_to_tray)
        self.main_window.exit_requested.connect(self.quit)

        # Controller events (all delivered on the GUI thread)
        self.controller.overlay_requested.connect(self._on_overlay)
        self.controller.notification_requested.connect(self._on_notification)
        self.controller.state_changed.connect(self._on_state_changed)
        self.controller.show_window_requested.connect(self.show_main)
        self.controller.hide_main_requested.connect(self.main_window.hide)
        self.controller.download_finished.connect(self._on_download_finished)

        self.app.aboutToQuit.connect(self._on_about_to_quit)

    # ------------------------------------------------------------------
    # Tray
    # ------------------------------------------------------------------
    def _build_tray(self) -> None:
        self.tray.setToolTip("آوا — آماده")
        menu = QMenu()
        self.show_action = QAction("نمایش آوا", menu)
        self.show_action.triggered.connect(self.show_main)
        menu.addAction(self.show_action)
        self.settings_action = QAction("تنظیمات", menu)
        self.settings_action.triggered.connect(self._on_tray_settings)
        menu.addAction(self.settings_action)
        menu.addSeparator()
        self.exit_action = QAction("خروج", menu)
        self.exit_action.triggered.connect(self.quit)
        menu.addAction(self.exit_action)
        self.tray.setContextMenu(menu)
        self._tray_menu = menu  # keep a Python reference
        self.tray.activated.connect(self._on_tray_activated)
        if self.tray_available:
            self.tray.show()
        else:
            logger.warning("system_tray_unavailable")

    def _update_tray(self, state: dict) -> None:
        if not self.tray_available:
            return
        activity = state.get("activity")
        if activity in ("recording", "mic_test"):
            icon_state = "recording"
            if activity == "recording" and state.get("activation_mode") == "double_tap_esc":
                tip = "آوا — در حال ضبط (برای پایان Esc بزنید)"
            else:
                tip = "آوا — در حال ضبط"
        elif activity == "processing":
            icon_state = "processing"
            tip = "آوا — در حال تبدیل گفتار به متن"
        elif state.get("downloading"):
            icon_state = "processing"
            tip = f"آوا — در حال دریافت مدل ({state.get('download_percent', 0)}٪)"
        else:
            icon_state = "idle"
            if state.get("pending_available"):
                tip = "آوا — آماده (یک ضبط ذخیره‌شده برای تلاش دوباره)"
            elif not state.get("model_installed"):
                tip = "آوا — مدل گفتار دریافت نشده است"
            else:
                tip = "آوا — آماده"
        if icon_state != self._tray_icon_state:
            self._tray_icon_state = icon_state
            self.tray.setIcon(app_icon(icon_state))
        if tip != self._tray_tooltip:
            self._tray_tooltip = tip
            self.tray.setToolTip(tip)

    @Slot(QSystemTrayIcon.ActivationReason)
    def _on_tray_activated(self, reason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
            QSystemTrayIcon.ActivationReason.MiddleClick,
        ):
            self.show_main()

    def _on_tray_settings(self) -> None:
        self.show_main()
        QTimer.singleShot(0, self.open_settings)

    # ------------------------------------------------------------------
    # Startup / shutdown
    # ------------------------------------------------------------------
    def start(self, show_window: bool = True) -> None:
        self.controller.start()
        if show_window:
            self.show_main()
        else:
            self._on_state_changed()
        QTimer.singleShot(350, self.maybe_show_first_run)

    def maybe_show_first_run(self) -> None:
        if self._quitting or self._first_run_shown:
            return
        if self._settings_dialog is not None and self._settings_dialog.isVisible():
            QTimer.singleShot(700, self.maybe_show_first_run)
            return
        state = self.controller.ui_state()
        if state["model_installed"] or state["downloading"]:
            return
        self._first_run_shown = True
        self.show_main()
        dialog = FirstRunDialog(state, self.main_window)
        if dialog.exec() == FirstRunDialog.DialogCode.Accepted:
            self.controller.start_model_download(state["model"])

    def show_main(self) -> None:
        if self._quitting:
            return
        self.main_window.refresh()
        self.main_window.show_and_raise()

    def quit(self) -> None:
        if self._quitting:
            return
        self._quitting = True
        logger.info("user_requested_exit")
        self.indicator.hide_indicator()
        self.main_window.allow_close()
        self.main_window.close()
        if self.tray_available:
            self.tray.hide()
        self.controller.shutdown()
        self.app.quit()

    @Slot()
    def _on_about_to_quit(self) -> None:
        if not self._quitting:
            self._quitting = True
            self.indicator.hide_indicator()
            self.controller.shutdown()
        if self.tray_available:
            self.tray.hide()

    # ------------------------------------------------------------------
    # Main window actions
    # ------------------------------------------------------------------
    @Slot()
    def _on_mic_test(self) -> None:
        self.controller.start_microphone_test(3.0)

    @Slot()
    def _on_download_clicked(self) -> None:
        self.controller.start_model_download()

    @Slot()
    def _on_accuracy_upgrade_clicked(self) -> None:
        self.controller.start_accuracy_upgrade()

    @Slot()
    def _on_privacy_clicked(self) -> None:
        if not open_microphone_privacy_settings():
            self.controller.notification_requested.emit(
                "آوا", "باز کردن تنظیمات میکروفون ویندوز ممکن نشد.", True, False
            )

    @Slot()
    def _on_hidden_to_tray(self) -> None:
        if self._tray_notice_shown or not self.tray_available:
            return
        self._tray_notice_shown = True
        self.tray.showMessage(
            "آوا",
            "آوا در پس‌زمینه فعال است. برای نمایش پنجره روی آیکون آوا کلیک کنید.",
            QSystemTrayIcon.MessageIcon.Information,
            5000,
        )

    @Slot()
    def open_settings(self) -> None:
        if self._quitting:
            return
        if self._settings_dialog is not None and self._settings_dialog.isVisible():
            self._settings_dialog.raise_()
            self._settings_dialog.activateWindow()
            return
        self.controller.refresh_devices()
        state = self.controller.ui_state()

        def refresh() -> list:
            self.controller.refresh_devices()
            return self.controller.device_list()

        dialog = SettingsDialog(
            self.controller.settings,
            self.controller.device_list(),
            self.controller.hardware,
            self.controller.models,
            self.controller.apply_settings,
            refresh_callback=refresh,
            downloading=bool(state["downloading"]),
            parent=self.main_window,
        )
        self._settings_dialog = dialog
        try:
            dialog.exec()
        finally:
            self._settings_dialog = None
        self._on_state_changed()

    # ------------------------------------------------------------------
    # Controller events
    # ------------------------------------------------------------------
    @Slot(str, str)
    def _on_overlay(self, mode: str, message: str) -> None:
        if self._quitting:
            return
        if mode == "recording":
            self.indicator.show_recording(message or "در حال ضبط…")
        elif mode == "processing":
            self.indicator.show_processing(message or "در حال تبدیل گفتار به متن…")
        elif mode == "success":
            self.indicator.show_success(message or "متن تایپ شد.")
        elif mode == "error":
            self.indicator.show_error(message)
        elif mode == "info":
            self.indicator.show_info(message)
        else:
            self.indicator.hide_indicator()

    @Slot(str, str, bool, bool)
    def _on_notification(self, title: str, message: str, is_error: bool, open_privacy: bool) -> None:
        if self._quitting:
            return
        if self.tray_available:
            icon = QSystemTrayIcon.MessageIcon.Warning if is_error else QSystemTrayIcon.MessageIcon.Information
            self.tray.showMessage(title, message, icon, 6500)
        elif is_error:
            # Without a tray the main window is the only way to tell the user.
            QTimer.singleShot(0, self.show_main)

    @Slot()
    def _on_state_changed(self) -> None:
        if self._quitting:
            return
        state = self.controller.ui_state()
        self.main_window.refresh(state)
        self._update_tray(state)

    @Slot(bool, str, str)
    def _on_download_finished(self, ok: bool, model_id: str, message: str) -> None:
        logger.info("download_finished_ui", extra={"ok": ok, "model": model_id})
        self._on_state_changed()

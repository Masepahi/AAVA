"""Compact Persian main window (RTL, dark, minimal)."""
from __future__ import annotations

from PySide6.QtCore import QEvent, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QCloseEvent, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ..controller import AppController
from ..transcription.models import MODEL_SPECS
from .icons import app_pixmap
from .theme import (
    ACCENT,
    DANGER,
    MUTED,
    SUCCESS,
    WARNING,
    fa_digits,
    format_clock,
    format_seconds,
    repolish,
)


class MainWindow(QMainWindow):
    settings_requested = Signal()
    mic_test_requested = Signal()
    retry_requested = Signal()
    download_requested = Signal()
    accuracy_upgrade_requested = Signal()
    privacy_requested = Signal()
    hidden_to_tray = Signal()
    exit_requested = Signal()

    def __init__(self, controller: AppController, parent: QWidget | None = None):
        super().__init__(parent)
        self.controller = controller
        self._quitting = False
        self._tray_available = True
        self._handling_minimize = False
        self._centered = False
        self._last_visibility_key: tuple | None = None
        self.setWindowTitle("آوا — تبدیل گفتار فارسی به متن")
        self.setWindowIcon(self._window_icon())
        self.setFixedWidth(474)
        self.setMinimumHeight(420)
        self._build_ui()
        self._tick_timer = QTimer(self)
        self._tick_timer.setInterval(120)
        self._tick_timer.timeout.connect(self._on_tick)
        self.refresh()

    @staticmethod
    def _window_icon():
        from .icons import app_icon

        return app_icon("idle")

    # ------------------------------------------------------------------
    # Construction
    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        central = QWidget(self)
        central.setObjectName("central")
        root = QVBoxLayout(central)
        root.setContentsMargins(24, 22, 24, 18)
        root.setSpacing(13)
        self.setCentralWidget(central)

        # Header ---------------------------------------------------------
        header = QHBoxLayout()
        header.setSpacing(12)
        icon_label = QLabel(self)
        pix = app_pixmap(54)
        icon_label.setPixmap(pix)
        icon_label.setFixedSize(54, 54)
        icon_label.setScaledContents(True)
        header.addWidget(icon_label, 0, Qt.AlignmentFlag.AlignVCenter)

        titles = QVBoxLayout()
        titles.setSpacing(2)
        title = QLabel("آوا", self)
        title.setObjectName("title")
        subtitle = QLabel("تبدیل گفتار فارسی به متن", self)
        subtitle.setObjectName("subtitle")
        titles.addWidget(title)
        titles.addWidget(subtitle)
        header.addLayout(titles)
        header.addStretch(1)

        self.status_pill = QLabel("آماده", self)
        self.status_pill.setObjectName("statusPill")
        self.status_pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status_pill.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        header.addWidget(self.status_pill, 0, Qt.AlignmentFlag.AlignVCenter)
        root.addLayout(header)

        # Push-to-talk hero card ----------------------------------------
        hero = QFrame(self)
        hero.setObjectName("card")
        hero_layout = QVBoxLayout(hero)
        hero_layout.setContentsMargins(18, 15, 18, 15)
        hero_layout.setSpacing(10)
        hero_top = QHBoxLayout()
        hero_top.setSpacing(10)
        hero_title = QLabel("میانبر گفتار", self)
        hero_title.setObjectName("fieldLabel")
        hero_top.addWidget(hero_title, 0, Qt.AlignmentFlag.AlignVCenter)
        self.keycap = QLabel("Alt راست", self)
        self.keycap.setObjectName("keycap")
        self.keycap.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hero_top.addWidget(self.keycap, 0, Qt.AlignmentFlag.AlignVCenter)
        hero_top.addStretch(1)
        self.mode_label = QLabel("دو بار بزنید + Esc", self)
        self.mode_label.setObjectName("muted")
        hero_top.addWidget(self.mode_label, 0, Qt.AlignmentFlag.AlignVCenter)
        hero_layout.addLayout(hero_top)

        self.shortcut_help = QLabel(
            "دو بار سریع «Alt راست» را بزنید، فارسی بگویید و برای پایان Esc را بزنید؛ "
            "متن به‌صورت خودکار تایپ می‌شود.",
            self,
        )
        self.shortcut_help.setWordWrap(True)
        self.shortcut_help.setStyleSheet("font-size: 13px; color: #DCE7F6; font-weight: 600;")
        hero_layout.addWidget(self.shortcut_help)
        self.shortcut_hint = QLabel("", self)
        self.shortcut_hint.setObjectName("hint")
        self.shortcut_hint.setWordWrap(True)
        hero_layout.addWidget(self.shortcut_hint)

        idle_hint = QLabel("برای استفاده روزمره لازم نیست این پنجره باز باشد؛ آوا در سامانه (System Tray) فعال می‌ماند.", self)
        idle_hint.setObjectName("muted")
        idle_hint.setWordWrap(True)
        hero_layout.addWidget(idle_hint)
        root.addWidget(hero)

        # Model download banner -----------------------------------------
        self.download_banner = QFrame(self)
        self.download_banner.setObjectName("banner")
        dl_layout = QVBoxLayout(self.download_banner)
        dl_layout.setContentsMargins(16, 12, 16, 12)
        dl_layout.setSpacing(8)
        self.download_title = QLabel("", self)
        self.download_title.setWordWrap(True)
        self.download_title.setStyleSheet("font-size: 13px; font-weight: 700; color: #DFF6FF;")
        dl_layout.addWidget(self.download_title)
        self.download_progress = QProgressBar(self)
        self.download_progress.setRange(0, 100)
        self.download_progress.setTextVisible(False)
        self.download_progress.setFixedHeight(10)
        dl_layout.addWidget(self.download_progress)
        dl_bottom = QHBoxLayout()
        dl_bottom.setSpacing(10)
        self.download_detail = QLabel("", self)
        self.download_detail.setObjectName("muted")
        self.download_detail.setWordWrap(True)
        self.download_detail.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        dl_bottom.addWidget(self.download_detail, 1)
        self.download_button = QPushButton("دریافت مدل", self)
        self.download_button.setProperty("primary", True)
        self.download_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.download_button.clicked.connect(self.download_requested.emit)
        dl_bottom.addWidget(self.download_button, 0, Qt.AlignmentFlag.AlignBottom)
        dl_layout.addLayout(dl_bottom)
        root.addWidget(self.download_banner)

        # Higher-accuracy model recommendation --------------------------
        self.upgrade_banner = QFrame(self)
        self.upgrade_banner.setObjectName("banner")
        up_layout = QHBoxLayout(self.upgrade_banner)
        up_layout.setContentsMargins(16, 11, 16, 11)
        up_layout.setSpacing(10)
        self.upgrade_label = QLabel("", self)
        self.upgrade_label.setWordWrap(True)
        self.upgrade_label.setStyleSheet("font-size: 12px; color: #D9F3F7;")
        up_layout.addWidget(self.upgrade_label, 1)
        self.upgrade_button = QPushButton("دریافت مدل دقیق", self)
        self.upgrade_button.setProperty("primary", True)
        self.upgrade_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.upgrade_button.clicked.connect(self.accuracy_upgrade_requested.emit)
        up_layout.addWidget(self.upgrade_button, 0, Qt.AlignmentFlag.AlignVCenter)
        root.addWidget(self.upgrade_banner)

        # Pending retry banner ------------------------------------------
        self.pending_banner = QFrame(self)
        self.pending_banner.setObjectName("bannerWarn")
        pend_layout = QHBoxLayout(self.pending_banner)
        pend_layout.setContentsMargins(16, 11, 16, 11)
        pend_layout.setSpacing(10)
        self.pending_label = QLabel("", self)
        self.pending_label.setWordWrap(True)
        self.pending_label.setStyleSheet("font-size: 12px; color: #FDE8B0;")
        pend_layout.addWidget(self.pending_label, 1)
        self.retry_button = QPushButton("تلاش دوباره", self)
        self.retry_button.setProperty("primary", True)
        self.retry_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.retry_button.clicked.connect(self.retry_requested.emit)
        pend_layout.addWidget(self.retry_button, 0, Qt.AlignmentFlag.AlignVCenter)
        root.addWidget(self.pending_banner)

        # Microphone privacy / error banner -----------------------------
        self.error_banner = QFrame(self)
        self.error_banner.setObjectName("bannerError")
        err_layout = QVBoxLayout(self.error_banner)
        err_layout.setContentsMargins(16, 11, 16, 11)
        err_layout.setSpacing(8)
        self.error_label = QLabel("", self)
        self.error_label.setWordWrap(True)
        self.error_label.setStyleSheet("font-size: 12px; color: #FECACA;")
        err_layout.addWidget(self.error_label)
        err_row = QHBoxLayout()
        err_row.addStretch(1)
        self.privacy_button = QPushButton("تنظیمات میکروفون ویندوز", self)
        self.privacy_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.privacy_button.clicked.connect(self.privacy_requested.emit)
        err_row.addWidget(self.privacy_button)
        err_layout.addLayout(err_row)
        root.addWidget(self.error_banner)

        # Stats card -----------------------------------------------------
        stats = QFrame(self)
        stats.setObjectName("card")
        grid = QGridLayout(stats)
        grid.setContentsMargins(18, 12, 18, 12)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(9)
        grid.setColumnStretch(1, 1)

        def add_row(row: int, title_text: str, value: QLabel) -> QLabel:
            label = QLabel(title_text, self)
            label.setObjectName("muted")
            label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)
            label.setMinimumWidth(86)
            grid.addWidget(label, row, 0, Qt.AlignmentFlag.AlignTop)
            value.setWordWrap(True)
            value.setStyleSheet("font-size: 12.5px; color: #DCE7F6;")
            value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            grid.addWidget(value, row, 1)
            return label

        self.state_value = QLabel("آماده", self)
        add_row(0, "وضعیت برنامه", self.state_value)

        self.mic_value = QLabel("—", self)
        add_row(1, "میکروفون", self.mic_value)
        self.mic_dot = QLabel("●", self)
        self.mic_dot.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.mic_dot.setFixedWidth(14)
        self.mic_dot.setStyleSheet(f"color: {SUCCESS}; font-size: 11px;")
        grid.addWidget(self.mic_dot, 1, 2, Qt.AlignmentFlag.AlignTop)

        self.model_value = QLabel("—", self)
        add_row(2, "مدل گفتار", self.model_value)

        self.processing_value = QLabel("—", self)
        add_row(3, "پردازش", self.processing_value)

        root.addWidget(stats)

        # Feedback line --------------------------------------------------
        self.feedback_label = QLabel("", self)
        self.feedback_label.setObjectName("feedback")
        self.feedback_label.setWordWrap(True)
        self.feedback_label.setAlignment(Qt.AlignmentFlag.AlignRight)
        root.addWidget(self.feedback_label)

        # Footer buttons ------------------------------------------------
        buttons = QHBoxLayout()
        buttons.setSpacing(10)
        self.test_button = QPushButton("تست میکروفون (۳ ثانیه)", self)
        self.test_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.test_button.clicked.connect(self.mic_test_requested.emit)
        buttons.addWidget(self.test_button, 1)
        self.settings_button = QPushButton("تنظیمات", self)
        self.settings_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.settings_button.clicked.connect(self.settings_requested.emit)
        buttons.addWidget(self.settings_button, 1)
        root.addLayout(buttons)

        privacy = QLabel("صدا و متن فقط روی همین رایانه پردازش می‌شوند و به اینترنت ارسال نمی‌شوند.", self)
        privacy.setObjectName("hint")
        privacy.setWordWrap(True)
        privacy.setAlignment(Qt.AlignmentFlag.AlignCenter)
        root.addWidget(privacy)

        self._set_banner_visible(self.download_banner, False)
        self._set_banner_visible(self.upgrade_banner, False)
        self._set_banner_visible(self.pending_banner, False)
        self._set_banner_visible(self.error_banner, False)
        self._set_banner_visible(self.feedback_label, False)

    # ------------------------------------------------------------------
    # Window behaviour
    # ------------------------------------------------------------------
    def set_tray_available(self, available: bool) -> None:
        self._tray_available = available

    def allow_close(self) -> None:
        self._quitting = True

    def show_and_raise(self) -> None:
        if not self._centered:
            screen = QApplication.primaryScreen()
            if screen is not None:
                area = screen.availableGeometry()
                self.adjustSize()
                self.move(area.x() + (area.width() - self.width()) // 2,
                          area.y() + max(20, (area.height() - self.height()) // 2 - 20))
            self._centered = True
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _hide_to_tray(self) -> None:
        if self._handling_minimize or self._quitting:
            return
        self._handling_minimize = True
        try:
            if self.isMinimized():
                self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
            self.hide()
            self.hidden_to_tray.emit()
        finally:
            self._handling_minimize = False

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        if self._quitting:
            event.accept()
            return
        event.ignore()
        if not self._tray_available:
            self.exit_requested.emit()
            return
        self.hide()
        self.hidden_to_tray.emit()

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802
        super().changeEvent(event)
        if (
            event.type() == QEvent.Type.WindowStateChange
            and self.isMinimized()
            and not self._quitting
            and self._tray_available
        ):
            QTimer.singleShot(0, self._hide_to_tray)

    # ------------------------------------------------------------------
    # Refresh from controller state
    # ------------------------------------------------------------------
    @staticmethod
    def _set_banner_visible(widget: QWidget, visible: bool) -> None:
        if widget.isVisibleTo(widget.parentWidget()) != visible:
            widget.setVisible(visible)

    def _on_tick(self) -> None:
        self.refresh()

    def refresh(self, state: dict | None = None) -> None:
        if self._quitting:
            return
        state = state or self.controller.ui_state()
        activity = state["activity"]
        installed = state["model_installed"]
        downloading = state["downloading"]

        # Header status pill
        if activity == "recording":
            pill_text, pill_tone = "در حال ضبط", "recording"
        elif activity == "mic_test":
            pill_text, pill_tone = "تست میکروفون", "recording"
        elif activity == "processing":
            pill_text, pill_tone = "در حال پردازش", "processing"
        elif not installed and downloading:
            pill_text, pill_tone = "دریافت مدل", "processing"
        elif not installed:
            pill_text, pill_tone = "نیازمند راه‌اندازی", "warn"
        else:
            pill_text, pill_tone = "آماده", "idle"
        self.status_pill.setText(pill_text)
        if self.status_pill.property("tone") != pill_tone:
            self.status_pill.setProperty("tone", pill_tone)
            repolish(self.status_pill)

        # Shortcut card
        self.keycap.setText(state["shortcut_label_fa"])
        activation_mode = state.get("activation_mode", "double_tap_esc")
        double_tap = activation_mode == "double_tap_esc"
        self.mode_label.setText("دو بار بزنید + Esc" if double_tap else "نگه دارید")
        self.shortcut_help.setText(
            state.get("activation_instruction_fa")
            or (
                f"دو بار سریع «{state['shortcut_label_fa']}» را بزنید، فارسی بگویید و برای پایان Esc را بزنید."
                if double_tap
                else f"«{state['shortcut_label_fa']}» را نگه دارید، فارسی بگویید و رها کنید."
            )
        )
        hint = state["shortcut_hint_fa"]
        if double_tap:
            hint = "نگه‌داشتن کلید به‌تنهایی ضبط را شروع نمی‌کند. " + hint
        self.shortcut_hint.setText(hint)

        # Model setup / download banner
        show_download = (not installed) or downloading
        if downloading:
            dl_model = state.get("download_model") or state["model"]
            spec = MODEL_SPECS.get(dl_model)
            label = spec.label_fa if spec else dl_model
            approx = spec.approx_label_fa if spec else state["model_approx_label_fa"]
            pct = int(state.get("download_percent", 0) or 0)
            self.download_title.setText(f"در حال دریافت مدل «{label}»")
            self.download_progress.setVisible(True)
            self.download_progress.setValue(pct)
            self.download_detail.setText(
                f"{fa_digits(pct)}٪ دریافت شد — حجم کل {approx} — مقصد: {state['model_dir']}"
            )
            self.download_button.setVisible(False)
        elif not installed:
            self.download_title.setText("مدل گفتار هنوز نصب نشده است")
            self.download_progress.setVisible(False)
            self.download_detail.setText(
                f"برای شروع، مدل «{state['model_label_fa']}» را یک‌بار دریافت کنید "
                f"({state['model_approx_label_fa']}). مدل اینجا ذخیره می‌شود: {state['model_dir']}"
            )
            self.download_button.setVisible(True)
            self.download_button.setText("دریافت مدل")
            self.download_button.setEnabled(True)
        self._set_banner_visible(self.download_banner, show_download)

        # Higher-accuracy upgrade / activation banner
        upgrade_available = bool(state.get("accuracy_upgrade_available", False)) and not show_download
        upgrade_installed = bool(state.get("accuracy_upgrade_installed", False))
        if upgrade_available:
            upgrade_label = state.get("accuracy_upgrade_label_fa", "دقت بالا (Large V3)")
            upgrade_approx = state.get("accuracy_upgrade_approx_label_fa", "حدود ۲٫۹ گیگابایت")
            if upgrade_installed:
                self.upgrade_label.setText(
                    f"مدل «{upgrade_label}» روی این رایانه نصب است؛ برای دقت بیشتر در گفتار سریع آن را فعال کنید."
                )
                self.upgrade_button.setText("فعال‌سازی دقت بالا")
            else:
                self.upgrade_label.setText(
                    f"گفتار سریع را دقیق‌تر کن: مدل «{upgrade_label}» را یک‌بار دریافت کنید ({upgrade_approx})."
                )
                self.upgrade_button.setText("دریافت مدل دقیق")
            self.upgrade_button.setEnabled(not state["recording"] and not state["mic_test_active"])
        self._set_banner_visible(self.upgrade_banner, upgrade_available)

        # Pending retry banner
        pending = bool(state["pending_available"])
        if pending:
            duration = state.get("pending_duration")
            if duration:
                self.pending_label.setText(
                    f"یک ضبط ناموفق ({format_seconds(float(duration))} ثانیه) برای تلاش دوباره نگه داشته شده است."
                )
            else:
                self.pending_label.setText("یک ضبط ناموفق برای تلاش دوباره نگه داشته شده است.")
            if state["retry_in_progress"]:
                self.retry_button.setText("در حال تلاش…")
                self.retry_button.setEnabled(False)
            else:
                self.retry_button.setText("تلاش دوباره")
                self.retry_button.setEnabled(not state["recording"] and not state["mic_test_active"])
        self._set_banner_visible(self.pending_banner, pending)

        # Privacy / microphone error banner
        privacy_error = bool(state.get("last_error_privacy")) and bool(state.get("last_message"))
        self._set_banner_visible(self.error_banner, privacy_error)
        if privacy_error:
            self.error_label.setText(state["last_message"])

        # Stats
        if activity == "recording":
            if state.get("activation_mode") == "hold":
                state_text = f"در حال ضبط — {format_clock(float(state['recording_elapsed']))}"
            else:
                state_text = f"در حال ضبط (پایان: Esc) — {format_clock(float(state['recording_elapsed']))}"
        elif activity == "mic_test":
            state_text = "در حال تست میکروفون…"
        elif activity == "processing":
            count = int(state.get("processing_count", 0) or 0)
            state_text = "در حال تبدیل گفتار به متن…" + (f" ({fa_digits(count)} مورد)" if count > 1 else "")
        else:
            state_text = "آماده"
        self.state_value.setText(state_text)

        # Microphone row
        if not state["mic_connected"]:
            self.mic_value.setText("هیچ میکروفونی در دسترس نیست")
            self.mic_dot.setStyleSheet(f"color: {DANGER}; font-size: 11px;")
            self.mic_value.setToolTip("میکروفون را وصل کنید و دسترسی میکروفون را در تنظیمات ویندوز فعال کنید.")
        elif state["mic_selected_missing"]:
            self.mic_value.setText(
                f"{state['mic_label']} — میکروفون انتخاب‌شده در دسترس نیست؛ میکروفون پیش‌فرض استفاده می‌شود"
            )
            self.mic_dot.setStyleSheet(f"color: {WARNING}; font-size: 11px;")
            self.mic_value.setToolTip(state["mic_display"])
        else:
            self.mic_value.setText(f"{state['mic_label']} — متصل")
            self.mic_dot.setStyleSheet(f"color: {SUCCESS}; font-size: 11px;")
            self.mic_value.setToolTip(state["mic_display"])

        # Model row
        if installed:
            model_state = "نصب‌شده"
        elif downloading:
            model_state = "در حال دریافت…"
        else:
            model_state = "دریافت نشده"
        self.model_value.setText(f"{state['model_label_fa']} — {model_state}")
        self.model_value.setToolTip(f"مسیر ذخیره مدل:\n{state['model_dir']}")

        # Processing row
        engine = state.get("engine") or {}
        e_state = engine.get("state")
        mode_label = state["processing_mode_label_fa"]
        if engine.get("state") == "ready":
            dev = "CUDA" if engine.get("device") == "cuda" else "CPU"
            compute = engine.get("compute_type") or ""
            extra = ""
            if engine.get("fallback"):
                extra = " — جایگزین خودکار با CPU"
            self.processing_value.setText(f"{mode_label} · موتور {dev} / {compute}{extra}")
        elif e_state == "loading":
            self.processing_value.setText(f"{mode_label} · در حال بارگذاری مدل…")
        elif e_state == "failed":
            self.processing_value.setText(f"{mode_label} · بارگذاری موتور ناموفق بود")
        elif e_state == "missing":
            self.processing_value.setText(f"{mode_label} · مدل نصب نشده است")
        else:
            self.processing_value.setText(f"{mode_label} · موتور در انتظار بارگذاری")
        self.processing_value.setToolTip(str(engine.get("message") or ""))

        # Feedback line
        message = state.get("last_message") or ""
        show_feedback = bool(message) and not privacy_error
        self._set_banner_visible(self.feedback_label, show_feedback)
        if show_feedback:
            last_result = state.get("last_result") or {}
            if last_result.get("failed") or state.get("last_error_privacy"):
                tone = "error"
            elif "ناموفق" in message or "در دسترس نیست" in message:
                tone = "warn" if "ناموفق" not in message else "error"
            elif last_result.get("status") == "typed" or "موفق" in message:
                tone = "ok"
            else:
                tone = ""
            if self.feedback_label.property("tone") != tone:
                self.feedback_label.setProperty("tone", tone)
                repolish(self.feedback_label)
            self.feedback_label.setText(message)

        # Buttons
        busy_recording = bool(state["recording"] or state["mic_test_active"])
        self.test_button.setEnabled(not busy_recording and int(state.get("processing_count", 0)) == 0)
        self.test_button.setText("در حال تست میکروفون…" if state["mic_test_active"] else "تست میکروفون (۳ ثانیه)")
        self.settings_button.setEnabled(not busy_recording)

        # Poll frequently only while a duration or mic test is changing.
        if busy_recording:
            if not self._tick_timer.isActive():
                self._tick_timer.start()
        elif self._tick_timer.isActive():
            self._tick_timer.stop()

        visibility_key = (
            show_download, upgrade_available, upgrade_installed,
            downloading and not self.download_button.isVisible(),
            pending, privacy_error, show_feedback,
        )
        if visibility_key != self._last_visibility_key:
            self._last_visibility_key = visibility_key
            QTimer.singleShot(0, self._adjust_size)

    def _adjust_size(self) -> None:
        if self._quitting:
            return
        self.adjustSize()

    def sizeHint(self) -> QSize:  # noqa: N802
        hint = super().sizeHint()
        return QSize(474, hint.height())

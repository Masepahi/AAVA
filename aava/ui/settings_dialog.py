"""Persian RTL settings dialog: shortcut, microphone, processing mode, model, startup."""
from __future__ import annotations

from typing import Callable

from PySide6.QtCore import Qt
from PySide6.QtGui import QShowEvent
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ..audio.devices import DeviceInfo
from ..keyboard.shortcuts import (
    ACTIVATION_DOUBLE_TAP_ESC,
    ACTIVATION_HOLD,
    ACTIVATION_LABELS_FA,
    SHORTCUTS,
)
from ..settings import Settings
from ..transcription.hardware import HardwareInfo
from ..transcription.models import MODEL_SPECS, ModelManager
from .icons import app_icon
from .theme import DANGER, SUCCESS, WARNING, fa_digits

MODE_OPTIONS = [
    ("auto", "خودکار (پیشنهادی)"),
    ("cuda", "پردازنده گرافیکی (CUDA)"),
    ("cpu", "پردازنده مرکزی (CPU)"),
]
ACTIVATION_OPTIONS = [
    (ACTIVATION_HOLD, ACTIVATION_LABELS_FA[ACTIVATION_HOLD]),
    (ACTIVATION_DOUBLE_TAP_ESC, ACTIVATION_LABELS_FA[ACTIVATION_DOUBLE_TAP_ESC]),
]


class SettingsDialog(QDialog):
    def __init__(
        self,
        settings: Settings,
        devices: list[DeviceInfo],
        hardware: HardwareInfo,
        models: ModelManager,
        save_callback: Callable[[Settings], tuple[bool, str]],
        refresh_callback: Callable[[], list[DeviceInfo]] | None = None,
        downloading: bool = False,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self._settings = settings.validated()
        self._devices = list(devices)
        self._hardware = hardware
        self._models = models
        self._save_callback = save_callback
        self._refresh_callback = refresh_callback
        self._downloading = downloading
        self._size_adjusted = False
        self.setWindowTitle("تنظیمات آوا")
        self.setWindowIcon(app_icon("idle"))
        self.setModal(True)
        self.resize(600, 820)
        self.setMinimumWidth(500)
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self._build_ui()
        self._populate_all()
        self._update_hints()

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802
        super().showEvent(event)
        if not self._size_adjusted:
            self._size_adjusted = True
            screen = self.screen() or QApplication.primaryScreen()
            if screen is not None:
                area = screen.availableGeometry()
                width = min(600, max(480, area.width() - 40))
                height = min(860, max(480, area.height() - 24))
                self.resize(width, height)

    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 16, 24, 12)
        outer.setSpacing(8)

        title = QLabel("تنظیمات", self)
        title.setStyleSheet("font-size: 21px; font-weight: 700; color: #EAF2FC;")
        subtitle = QLabel("تغییرات پس از زدن «ذخیره» اعمال می‌شوند.", self)
        subtitle.setObjectName("muted")
        outer.addWidget(title)
        outer.addWidget(subtitle)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setStyleSheet(
            "QScrollArea { background: transparent; }"
            "QScrollArea > QWidget > QWidget { background: transparent; }"
        )
        content = QWidget(scroll)
        form = QVBoxLayout(content)
        form.setContentsMargins(0, 4, 0, 2)
        form.setSpacing(5)

        # ---- Activation method ----------------------------------------
        form.addWidget(self._label("روش استفاده"))
        self.activation_combo = self._combo()
        for mode_id, label in ACTIVATION_OPTIONS:
            self.activation_combo.addItem(label, mode_id)
        self.activation_combo.currentIndexChanged.connect(self._update_hints)
        form.addWidget(self.activation_combo)
        form.addSpacing(5)

        # ---- Shortcut --------------------------------------------------
        form.addWidget(self._label("میانبر سراسری گفتار"))
        self.shortcut_combo = self._combo()
        for spec in SHORTCUTS.values():
            self.shortcut_combo.addItem(spec.fa_label, spec.id)
        self.shortcut_combo.currentIndexChanged.connect(self._update_hints)
        form.addWidget(self.shortcut_combo)
        self.shortcut_hint = self._hint()
        form.addWidget(self.shortcut_hint)
        form.addSpacing(5)

        # ---- Microphone ------------------------------------------------
        mic_row = QHBoxLayout()
        mic_row.setSpacing(6)
        mic_row.addWidget(self._label("میکروفون"))
        mic_row.addStretch(1)
        self.refresh_mic_button = QPushButton("بازخوانی دستگاه‌ها", self)
        self.refresh_mic_button.setProperty("flat", True)
        self.refresh_mic_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.refresh_mic_button.clicked.connect(self._on_refresh_devices)
        mic_row.addWidget(self.refresh_mic_button)
        form.addLayout(mic_row)
        self.mic_combo = self._combo()
        self.mic_combo.currentIndexChanged.connect(self._update_hints)
        form.addWidget(self.mic_combo)
        self.mic_hint = self._hint()
        form.addWidget(self.mic_hint)
        form.addSpacing(5)

        # ---- Processing mode ------------------------------------------
        form.addWidget(self._label("حالت پردازش"))
        self.mode_combo = self._combo()
        for mode_id, label in MODE_OPTIONS:
            self.mode_combo.addItem(label, mode_id)
        self.mode_combo.currentIndexChanged.connect(self._update_hints)
        form.addWidget(self.mode_combo)
        self.hardware_hint = self._hint()
        form.addWidget(self.hardware_hint)
        form.addSpacing(5)

        # ---- Model -----------------------------------------------------
        form.addWidget(self._label("مدل تبدیل گفتار فارسی"))
        self.model_combo = self._combo()
        for spec in MODEL_SPECS.values():
            self.model_combo.addItem(spec.label_fa, spec.id)
        self.model_combo.currentIndexChanged.connect(self._update_hints)
        self.model_combo.setEnabled(not self._downloading)
        form.addWidget(self.model_combo)
        self.model_hint = self._hint()
        form.addWidget(self.model_hint)
        self.model_status = QLabel("", self)
        self.model_status.setWordWrap(True)
        self.model_status.setStyleSheet("font-size: 12px; font-weight: 600;")
        form.addWidget(self.model_status)
        self.model_path = QLabel("", self)
        self.model_path.setObjectName("hint")
        self.model_path.setWordWrap(True)
        self.model_path.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        form.addWidget(self.model_path)
        form.addSpacing(4)

        # ---- Custom vocabulary / hotwords -----------------------------
        form.addWidget(self._label("واژه‌های خاص (اختیاری)"))
        self.hotwords_edit = QLineEdit(self)
        self.hotwords_edit.setMaxLength(500)
        self.hotwords_edit.setClearButtonEnabled(True)
        self.hotwords_edit.setPlaceholderText("مثلاً: قهوه، کافه، نام شما")
        form.addWidget(self.hotwords_edit)
        form.addWidget(self._hint("کلمات خاص را با ویرگول جدا کنید؛ هنگام تبدیل گفتار تقویت می‌شوند."))
        form.addSpacing(4)

        # ---- Startup ---------------------------------------------------
        self.startup_check = QCheckBox("اجرای خودکار آوا با شروع ویندوز", self)
        self.startup_check.setCursor(Qt.CursorShape.PointingHandCursor)
        form.addWidget(self.startup_check)
        startup_hint = self._hint("آوا در پس‌زمینه و بدون نمایش پنجره شروع می‌شود.")
        form.addWidget(startup_hint)
        form.addSpacing(6)

        divider = QFrame(self)
        divider.setObjectName("divider")
        divider.setFixedHeight(1)
        form.addWidget(divider)

        privacy = self._hint(
            "حریم خصوصی: صدا و متن فقط روی همین رایانه پردازش می‌شوند؛ هیچ صدایی آپلود نمی‌شود "
            "و تنها درخواست اینترنتی، دریافت مدل با تأیید شماست."
        )
        form.addWidget(privacy)
        form.addStretch(1)

        scroll.setWidget(content)
        outer.addWidget(scroll, 1)

        self.error_label = QLabel("", self)
        self.error_label.setWordWrap(True)
        self.error_label.setStyleSheet(f"color: {DANGER}; font-size: 12px;")
        self.error_label.hide()
        outer.addWidget(self.error_label)

        buttons = QHBoxLayout()
        buttons.setSpacing(10)
        self.save_button = QPushButton("ذخیره", self)
        self.save_button.setProperty("primary", True)
        self.save_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.save_button.setDefault(True)
        self.save_button.clicked.connect(self._on_save)
        self.cancel_button = QPushButton("انصراف", self)
        self.cancel_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.cancel_button.clicked.connect(self.reject)
        buttons.addWidget(self.save_button, 1)
        buttons.addWidget(self.cancel_button, 1)
        outer.addLayout(buttons)

    @staticmethod
    def _label(text: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName("fieldLabel")
        return label

    def _hint(self, text: str = "") -> QLabel:
        label = QLabel(text)
        label.setObjectName("hint")
        label.setWordWrap(True)
        return label

    def _combo(self) -> QComboBox:
        combo = QComboBox()
        combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        combo.setMinimumContentsLength(26)
        return combo

    # ------------------------------------------------------------------
    def _populate_all(self) -> None:
        idx = self.activation_combo.findData(self._settings.activation_mode)
        self.activation_combo.setCurrentIndex(max(0, idx))
        idx = self.shortcut_combo.findData(self._settings.shortcut)
        self.shortcut_combo.setCurrentIndex(max(0, idx))
        self._populate_microphones(self._devices, self._settings.microphone)
        idx = self.mode_combo.findData(self._settings.processing_mode)
        self.mode_combo.setCurrentIndex(max(0, idx))
        idx = self.model_combo.findData(self._settings.model)
        self.model_combo.setCurrentIndex(max(0, idx))
        self.hotwords_edit.setText(self._settings.hotwords)
        self.startup_check.setChecked(bool(self._settings.run_at_startup))

    def _populate_microphones(self, devices: list[DeviceInfo], selected_key: str | None) -> None:
        self._devices = list(devices)
        self.mic_combo.blockSignals(True)
        self.mic_combo.clear()
        self.mic_combo.addItem("میکروفون پیش‌فرض سیستم", None)
        found = selected_key is None
        for dev in self._devices:
            self.mic_combo.addItem(f"{dev.name} — {dev.hostapi_name}", dev.key)
            if dev.key == selected_key:
                found = True
        if selected_key is not None and not found:
            name = selected_key.split("|", 1)[-1] if "|" in selected_key else selected_key
            self.mic_combo.addItem(f"{name} — در دسترس نیست", selected_key)
            found = True
        idx = self.mic_combo.findData(selected_key)
        if idx < 0:
            idx = 0
        self.mic_combo.setCurrentIndex(idx)
        self.mic_combo.blockSignals(False)
        self._update_hints()

    def _on_refresh_devices(self) -> None:
        if self._refresh_callback is None:
            return
        current = self.mic_combo.currentData()
        try:
            fresh = self._refresh_callback() or []
        except Exception:
            fresh = []
        self._populate_microphones(fresh, current)

    # ------------------------------------------------------------------
    def _update_hints(self, *_args) -> None:
        sid = self.shortcut_combo.currentData() or "right_alt"
        spec = SHORTCUTS.get(sid)
        act_mode = getattr(self, "activation_combo", None)
        activation = (act_mode.currentData() if act_mode is not None else None) or ACTIVATION_HOLD
        if spec:
            if activation == ACTIVATION_DOUBLE_TAP_ESC:
                how = "دو بار زدن سریع = شروع، Esc = پایان؛ نگه‌داشتن کلید به‌تنهایی شروع نمی‌کند."
            else:
                how = "برای صحبت نگه دارید و پس از پایان رها کنید."
            if sid == "right_alt":
                extra = "اگر Alt راست با AltGr تداخل داشت، Ctrl راست یا یک کلید F را انتخاب کنید."
            else:
                extra = spec.hint_fa + "."
            self.shortcut_hint.setText(how + " " + extra)

        selected_mic = self.mic_combo.currentData()
        if not self._devices:
            self.mic_hint.setText(
                "هیچ میکروفونی شناسایی نشد. اتصال میکروفون را بررسی کنید و دکمه «بازخوانی دستگاه‌ها» را بزنید."
            )
        elif selected_mic is not None and self.mic_combo.findData(selected_mic) >= 0 and "در دسترس نیست" in self.mic_combo.currentText():
            self.mic_hint.setText(
                "میکروفون انتخاب‌شده قطع شده است؛ تا اتصال دوباره، آوا از میکروفون پیش‌فرض استفاده می‌کند."
            )
        else:
            self.mic_hint.setText("آوا فقط صدای میکروفون را ضبط می‌کند، نه صدای خروجی بلندگوها را.")

        mode = self.mode_combo.currentData() or "auto"
        if self._hardware.cuda_available:
            gpu = f"پردازنده گرافیکی CUDA در دسترس است ({fa_digits(self._hardware.cuda_device_count)} دستگاه)."
        else:
            gpu = "پردازنده گرافیکی CUDA در دسترس نیست؛ پردازش با CPU انجام می‌شود."
        if mode == "auto":
            self.hardware_hint.setText(
                gpu + " در حالت خودکار، اگر CUDA آماده باشد از آن استفاده می‌شود و در غیر این صورت CPU به‌کار می‌رود."
            )
        elif mode == "cuda":
            self.hardware_hint.setText(
                gpu + " در صورت ناموفق بودن CUDA، آوا به‌صورت خودکار با CPU ادامه می‌دهد."
            )
        else:
            self.hardware_hint.setText(
                "پردازش روی CPU انجام می‌شود؛ برای رایانه‌های بدون پردازنده گرافیکی سازگار مناسب است."
            )

        model_id = self.model_combo.currentData() or self._settings.model
        spec = MODEL_SPECS.get(model_id)
        if spec is not None:
            self.model_hint.setText(f"{spec.description_fa} · دانلود {spec.approx_label_fa}")
            installed = self._models.is_installed(model_id)
            if self._downloading:
                self.model_status.setText(
                    "دریافت مدل در حال انجام است؛ پس از پایان می‌توانید مدل را تغییر دهید."
                )
                self.model_status.setStyleSheet(f"font-size: 12px; font-weight: 600; color: {WARNING};")
            elif installed:
                self.model_status.setText("این مدل روی رایانه نصب است و بدون اینترنت کار می‌کند.")
                self.model_status.setStyleSheet(f"font-size: 12px; font-weight: 600; color: {SUCCESS};")
            else:
                self.model_status.setText(
                    "این مدل هنوز نصب نشده است؛ پس از ذخیره، از پنجره اصلی روی «دریافت مدل» بزنید."
                )
                self.model_status.setStyleSheet(f"font-size: 12px; font-weight: 600; color: {WARNING};")
            self.model_path.setText(
                f"محل ذخیره مدل: {self._models.model_dir(model_id)}"
            )

    # ------------------------------------------------------------------
    def build_settings(self) -> Settings:
        return Settings(
            shortcut=self.shortcut_combo.currentData() or "right_alt",
            activation_mode=self.activation_combo.currentData() or ACTIVATION_DOUBLE_TAP_ESC,
            microphone=self.mic_combo.currentData(),
            run_at_startup=self.startup_check.isChecked(),
            processing_mode=self.mode_combo.currentData() or "auto",
            model=self.model_combo.currentData() or self._settings.model,
            hotwords=self.hotwords_edit.text().strip(),
        ).validated()

    def _on_save(self) -> None:
        self.error_label.hide()
        new_settings = self.build_settings()
        try:
            ok, message = self._save_callback(new_settings)
        except Exception as exc:
            ok, message = False, f"ذخیره تنظیمات ناموفق بود: {exc}"
        if ok:
            self.accept()
        else:
            self.error_label.setText(message or "ذخیره تنظیمات ناموفق بود.")
            self.error_label.show()

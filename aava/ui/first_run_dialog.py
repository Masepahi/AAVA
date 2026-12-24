"""First-run welcome dialog explaining Push-to-Talk and the one-time model download."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .icons import app_pixmap
from .theme import fa_digits

def _build_steps(state: dict) -> list[tuple[str, str]]:
    shortcut = state.get("shortcut_label_fa") or "Alt راست"
    if state.get("activation_mode", "hold") != "double_tap_esc":
        return [
            ("۱", f"کلید «{shortcut}» را نگه دارید و فارسی صحبت کنید."),
            ("۲", "کلید را رها کنید؛ متن به‌صورت خودکار در برنامه فعال تایپ و در کلیپ‌بورد کپی می‌شود."),
            ("۳", "برای شروع، مدل گفتار فارسی را یک‌بار دریافت کنید. بعد از آن همه‌چیز آفلاین است."),
        ]
    return [
        ("۱", f"دو بار سریع کلید «{shortcut}» را بزنید و فارسی صحبت کنید."),
        ("۲", "برای پایان صحبت Esc را بزنید؛ متن به‌صورت خودکار در برنامه فعال تایپ و در کلیپ‌بورد کپی می‌شود."),
        ("۳", "برای شروع، مدل گفتار فارسی را یک‌بار دریافت کنید. بعد از آن همه‌چیز آفلاین است."),
    ]


class FirstRunDialog(QDialog):
    def __init__(self, state: dict, parent: QWidget | None = None):
        super().__init__(parent)
        self.state = state
        self.setWindowTitle("راه‌اندازی آوا")
        self.setModal(True)
        self.setFixedWidth(520)
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(26, 24, 26, 22)
        root.setSpacing(13)

        header = QHBoxLayout()
        header.setSpacing(12)
        icon = QLabel(self)
        icon.setPixmap(app_pixmap(52))
        icon.setFixedSize(52, 52)
        icon.setScaledContents(True)
        header.addWidget(icon)
        titles = QVBoxLayout()
        titles.setSpacing(2)
        title = QLabel("به آوا خوش آمدید", self)
        title.setStyleSheet("font-size: 21px; font-weight: 700; color: #EDF4FD;")
        subtitle = QLabel("تبدیل گفتار فارسی به متن، ساده و کاملاً آفلاین", self)
        subtitle.setObjectName("muted")
        titles.addWidget(title)
        titles.addWidget(subtitle)
        header.addLayout(titles, 1)
        root.addLayout(header)

        steps_card = QFrame(self)
        steps_card.setObjectName("card")
        steps_layout = QVBoxLayout(steps_card)
        steps_layout.setContentsMargins(16, 14, 16, 14)
        steps_layout.setSpacing(10)
        steps = _build_steps(self.state)
        for number, text in steps:
            row = QHBoxLayout()
            row.setSpacing(10)
            badge = QLabel(fa_digits(number), self)
            badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
            badge.setFixedSize(24, 24)
            badge.setStyleSheet(
                "background-color: #123B3C; color: #5EEAD4; border: 1px solid #1F5B5C;"
                " border-radius: 12px; font-size: 12px; font-weight: 700;"
            )
            row.addWidget(badge, 0, Qt.AlignmentFlag.AlignTop)
            label = QLabel(text, self)
            label.setWordWrap(True)
            label.setStyleSheet("font-size: 12.5px; color: #D8E4F4;")
            row.addWidget(label, 1)
            steps_layout.addLayout(row)
        root.addWidget(steps_card)

        model_card = QFrame(self)
        model_card.setObjectName("card")
        model_layout = QVBoxLayout(model_card)
        model_layout.setContentsMargins(16, 13, 16, 13)
        model_layout.setSpacing(6)
        model_title = QLabel("مدل پیشنهادی برای این رایانه", self)
        model_title.setObjectName("muted")
        model_layout.addWidget(model_title)
        state = self.state
        model_name = QLabel(state["model_label_fa"], self)
        model_name.setWordWrap(True)
        model_name.setStyleSheet("font-size: 13.5px; font-weight: 700; color: #E7F3FD;")
        model_layout.addWidget(model_name)
        model_desc = QLabel(
            f"{state['model_description_fa']} · حجم دانلود {state['model_approx_label_fa']}", self
        )
        model_desc.setWordWrap(True)
        model_desc.setObjectName("muted")
        model_layout.addWidget(model_desc)
        model_path = QLabel(f"محل ذخیره: {state['model_dir']}", self)
        model_path.setWordWrap(True)
        model_path.setObjectName("hint")
        model_path.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        model_layout.addWidget(model_path)
        root.addWidget(model_card)

        note = QLabel(
            "با زدن «دریافت مدل و شروع»، دانلود از Hugging Face آغاز می‌شود و مدل فقط یک‌بار روی "
            "همین رایانه ذخیره می‌ماند. پس از آن، آوا بدون نیاز به اینترنت کار می‌کند و هیچ صدایی "
            "از رایانه خارج نمی‌شود.",
            self,
        )
        note.setObjectName("muted")
        note.setWordWrap(True)
        root.addWidget(note)

        buttons = QHBoxLayout()
        buttons.setSpacing(10)
        self.start_button = QPushButton("دریافت مدل و شروع", self)
        self.start_button.setProperty("primary", True)
        self.start_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.start_button.setDefault(True)
        self.start_button.clicked.connect(self.accept)
        self.later_button = QPushButton("فعلاً نه", self)
        self.later_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.later_button.clicked.connect(self.reject)
        buttons.addWidget(self.start_button, 2)
        buttons.addWidget(self.later_button, 1)
        root.addLayout(buttons)

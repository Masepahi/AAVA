"""Unobtrusive always-on-top recording / processing pill.

The indicator never accepts focus or mouse input, so showing it cannot steal
the foreground window from the application that will receive the text.
"""
from __future__ import annotations

import math
import time

from PySide6.QtCore import QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QCursor, QFont, QGuiApplication, QPainter
from PySide6.QtWidgets import (
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from .theme import format_clock, make_font

_RECORD_COLOR = QColor("#F87171")
_PROCESS_COLOR = QColor("#FBBF24")
_SUCCESS_COLOR = QColor("#34D399")
_INFO_COLOR = QColor("#38BDF8")


class _PulseDot(QWidget):
    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setFixedSize(18, 18)
        self._color = _RECORD_COLOR
        self._pulse = 0.0

    def set_state(self, color: QColor, pulse: float = 0.0) -> None:
        self._color = QColor(color)
        self._pulse = max(0.0, min(1.0, pulse))
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        center_x = self.width() / 2.0
        center_y = self.height() / 2.0
        halo = QColor(self._color)
        halo.setAlpha(int(35 + 55 * self._pulse))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(halo)
        radius = 8.5 - 1.5 * self._pulse
        painter.drawEllipse(QRectF(center_x - radius, center_y - radius, radius * 2, radius * 2))
        painter.setBrush(self._color)
        painter.drawEllipse(QRectF(center_x - 4.2, center_y - 4.2, 8.4, 8.4))
        painter.end()


class RecordingIndicator(QWidget):
    FINAL_MODES = {"success", "info", "error"}

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.WindowDoesNotAcceptFocus
                         | Qt.WindowType.WindowTransparentForInput)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 12, 16, 20)
        outer.setSpacing(0)

        self._pill = QFrame(self)
        self._pill.setObjectName("indicatorPill")
        self._pill.setStyleSheet(
            "QFrame#indicatorPill { background-color: rgba(10, 17, 30, 245);"
            " border: 1px solid rgba(132, 158, 196, 82); border-radius: 23px; }"
        )
        self._pill.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        shadow = QGraphicsDropShadowEffect(self._pill)
        shadow.setBlurRadius(30)
        shadow.setOffset(0, 7)
        shadow.setColor(QColor(0, 0, 0, 160))
        self._pill.setGraphicsEffect(shadow)
        outer.addWidget(self._pill)

        row = QHBoxLayout(self._pill)
        row.setContentsMargins(18, 11, 18, 11)
        row.setSpacing(10)

        self._dot = _PulseDot(self._pill)
        row.addWidget(self._dot, 0, Qt.AlignmentFlag.AlignVCenter)

        self._message = QLabel("در حال ضبط…", self._pill)
        self._message.setWordWrap(True)
        self._message.setMaximumWidth(520)
        self._message.setFont(make_font(10.3, QFont.Weight.DemiBold))
        self._message.setStyleSheet("color: #EAF1FB; background: transparent;")
        self._message.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(self._message, 1)

        self._elapsed = QLabel("۰۰:۰۰", self._pill)
        self._elapsed.setFont(make_font(9.4, QFont.Weight.Medium))
        self._elapsed.setStyleSheet("color: #9FB2CC; background: transparent;")
        self._elapsed.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._elapsed.setMinimumWidth(42)
        row.addWidget(self._elapsed, 0, Qt.AlignmentFlag.AlignVCenter)

        self._mode = "hidden"
        self._started_at = 0.0
        self._pulse = 0.0
        self._last_clock_text = ""

        self._anim_timer = QTimer(self)
        self._anim_timer.setInterval(80)
        self._anim_timer.timeout.connect(self._tick)
        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self._auto_hide)

    @property
    def mode(self) -> str:
        return self._mode

    @property
    def message(self) -> str:
        return self._message.text()

    # ---- public API ----------------------------------------------------
    def show_recording(self, message: str = "در حال ضبط…") -> None:
        self._hide_timer.stop()
        self._mode = "recording"
        self._started_at = time.monotonic()
        self._last_clock_text = ""
        self._elapsed.setText(format_clock(0))
        self._elapsed.setVisible(True)
        self._message.setText(message)
        self._dot.set_state(_RECORD_COLOR, 0.0)
        self._show_self()
        self._anim_timer.start()

    def show_processing(self, message: str = "در حال تبدیل گفتار به متن…") -> None:
        self._hide_timer.stop()
        self._mode = "processing"
        self._started_at = time.monotonic()
        self._elapsed.setVisible(False)
        self._message.setText(message)
        self._dot.set_state(_PROCESS_COLOR, 0.0)
        self._show_self()
        self._anim_timer.start()

    def show_success(self, message: str, ms: int = 1500) -> None:
        self._show_final("success", message, _SUCCESS_COLOR, ms)

    def show_error(self, message: str, ms: int = 3800) -> None:
        self._show_final("error", message, _RECORD_COLOR, ms)

    def show_info(self, message: str, ms: int = 3200) -> None:
        self._show_final("info", message, _INFO_COLOR, ms)

    def show_result(self, message: str, ok: bool, ms: int | None = None) -> None:
        if ok:
            self.show_success(message, ms or 1500)
        else:
            self.show_error(message, ms or 3800)

    def hide_indicator(self) -> None:
        self._anim_timer.stop()
        self._hide_timer.stop()
        self._mode = "hidden"
        self.hide()

    def _show_final(self, mode: str, message: str, color: QColor, ms: int) -> None:
        self._mode = mode
        self._anim_timer.stop()
        self._elapsed.setVisible(False)
        self._message.setText(message)
        self._dot.set_state(color, 0.55)
        self._show_self()
        self._hide_timer.start(max(300, int(ms)))

    def _show_self(self) -> None:
        self._pill.adjustSize()
        self.adjustSize()
        self._position()
        if not self.isVisible():
            self.show()
        self.raise_()

    def _auto_hide(self) -> None:
        if self._mode in self.FINAL_MODES:
            self.hide_indicator()

    # ---- animation -----------------------------------------------------
    def _tick(self) -> None:
        if self._mode == "recording":
            elapsed = time.monotonic() - self._started_at
            clock = format_clock(elapsed)
            if clock != self._last_clock_text:
                self._last_clock_text = clock
                self._elapsed.setText(clock)
                self._pill.adjustSize()
            self._pulse = (math.sin(elapsed * 2.0 * math.pi / 0.9) + 1.0) / 2.0
            self._dot.set_state(_RECORD_COLOR, self._pulse)
        elif self._mode == "processing":
            elapsed = time.monotonic() - self._started_at
            self._pulse = (math.sin(elapsed * 2.0 * math.pi / 1.1) + 1.0) / 2.0
            self._dot.set_state(_PROCESS_COLOR, self._pulse)

    # ---- placement -----------------------------------------------------
    def _position(self) -> None:
        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        if screen is None:
            return
        area = screen.availableGeometry()
        x = area.x() + (area.width() - self.width()) // 2
        y = area.y() + area.height() - self.height() - 54
        self.move(max(area.x(), x), max(area.y(), y))

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._position()

    def sizeHint(self) -> QSize:  # noqa: N802
        return super().sizeHint()

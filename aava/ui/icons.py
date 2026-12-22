"""Application and tray icons loaded from bundled assets with a painted fallback."""
from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap

from ..paths import resource_dir

_ICON_FILES = {
    "idle": "aava.ico",
    "recording": "aava_recording.ico",
    "processing": "aava_processing.ico",
}


def asset_path(name: str):
    return resource_dir() / name


def app_pixmap(size: int = 64) -> QPixmap:
    pix = QPixmap(str(resource_dir() / "aava.png"))
    if not pix.isNull():
        return pix.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
    return _fallback_pixmap(size, "idle")


@lru_cache(maxsize=8)
def app_icon(state: str = "idle") -> QIcon:
    path = resource_dir() / _ICON_FILES.get(state, _ICON_FILES["idle"])
    icon = QIcon(str(path))
    if not icon.isNull():
        return icon
    icon = QIcon()
    for size in (16, 24, 32, 48, 64, 128, 256):
        icon.addPixmap(_fallback_pixmap(size, state))
    return icon


def _fallback_pixmap(size: int, state: str) -> QPixmap:
    pix = QPixmap(size, size)
    pix.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    colors = {
        "idle": ("#14B8A6", "#2563EB"),
        "recording": ("#F87171", "#B91C1C"),
        "processing": ("#FBBF24", "#D97706"),
    }.get(state, ("#14B8A6", "#2563EB"))
    gradient = QLinearGradient(0, 0, size, size)
    gradient.setColorAt(0.0, QColor(colors[0]))
    gradient.setColorAt(1.0, QColor(colors[1]))
    path = QPainterPath()
    radius = size * 0.23
    path.addRoundedRect(QRectF(0, 0, size, size), radius, radius)
    painter.fillPath(path, gradient)
    pen = QPen(QColor(255, 255, 255, 240))
    bar_w = max(1.4, size * 0.065)
    pen.setWidthF(bar_w)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    painter.setPen(pen)
    bars = [(0.235, 0.24), (0.355, 0.46), (0.5, 0.66), (0.645, 0.46), (0.765, 0.24)]
    for cx, height in bars:
        half = size * height / 2
        painter.drawLine(QPointF(size * cx, size / 2 - half), QPointF(size * cx, size / 2 + half))
    painter.end()
    return pix

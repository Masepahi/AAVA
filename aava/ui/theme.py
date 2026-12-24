"""Persian dark theme, bundled Vazirmatn typography and formatting helpers."""
from __future__ import annotations

import logging

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QFontDatabase
from PySide6.QtWidgets import QApplication

from ..paths import resource_dir

logger = logging.getLogger("aava.ui.theme")

# Palette
BG = "#0B1220"
BG_SOFT = "#0F1829"
SURFACE = "#111C2E"
SURFACE_2 = "#16243A"
BORDER = "#243553"
BORDER_SOFT = "#1B2A42"
TEXT = "#E9F0FA"
MUTED = "#93A6C2"
FAINT = "#6B7E9C"
ACCENT = "#2DD4BF"
ACCENT_BLUE = "#3B82F6"
SUCCESS = "#34D399"
WARNING = "#FBBF24"
DANGER = "#F87171"

_FONT_FAMILY = "Vazirmatn"
_FONTS_LOADED = False

PERSIAN_DIGITS = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")
ARABIC_TO_PERSIAN_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "۰۱۲۳۴۵۶۷۸۹")


def fa_digits(value: object) -> str:
    """Convert ASCII/Arabic-Indic digits in a string to Persian digits."""
    return str(value).translate(ARABIC_TO_PERSIAN_DIGITS).translate(PERSIAN_DIGITS)


def format_clock(seconds: float) -> str:
    total = max(0, int(seconds))
    minutes, secs = divmod(total, 60)
    return fa_digits(f"{minutes:02d}:{secs:02d}")


def format_seconds(seconds: float) -> str:
    return fa_digits(f"{max(0.0, seconds):.1f}").replace(".", "٫")


def load_fonts() -> str:
    """Register bundled Vazirmatn fonts; return the family actually available."""
    global _FONT_FAMILY, _FONTS_LOADED
    if _FONTS_LOADED:
        return _FONT_FAMILY
    _FONTS_LOADED = True
    fonts_dir = resource_dir() / "fonts"
    available: set[str] = set()
    if fonts_dir.is_dir():
        for path in sorted(fonts_dir.glob("*.ttf")):
            font_id = QFontDatabase.addApplicationFont(str(path))
            if font_id >= 0:
                for family in QFontDatabase.applicationFontFamilies(font_id):
                    available.add(family)
    for family in ("Vazirmatn", "Vazirmatn UI"):
        if family in available:
            _FONT_FAMILY = family
            break
    else:
        _FONT_FAMILY = "Segoe UI"
        logger.warning("vazirmatn_font_missing_fallback_segoe_ui")
    return _FONT_FAMILY


def font_family() -> str:
    return _FONT_FAMILY


def make_font(size: float = 10.0, weight: QFont.Weight = QFont.Weight.Normal) -> QFont:
    font = QFont(_FONT_FAMILY, -1)
    font.setPixelSize(max(8, int(round(size * 1.32))))
    font.setWeight(weight)
    return font


def _asset_url(name: str) -> str:
    return (resource_dir() / name).as_posix()


GLOBAL_QSS = f"""
* {{
    font-family: "{_FONT_FAMILY}", "Segoe UI", Tahoma, sans-serif;
    outline: none;
}}
QWidget {{
    color: {TEXT};
    font-size: 13px;
}}
QMainWindow, QDialog {{
    background-color: {BG};
}}
QToolTip {{
    background-color: #17243A;
    color: {TEXT};
    border: 1px solid {BORDER};
    border-radius: 6px;
    padding: 6px 8px;
}}
QLabel {{
    background: transparent;
}}
QLabel#title {{
    font-size: 25px;
    font-weight: 700;
    color: {TEXT};
}}
QLabel#subtitle {{
    font-size: 12px;
    color: {MUTED};
}}
QLabel#sectionTitle {{
    font-size: 13px;
    font-weight: 700;
    color: {TEXT};
    padding-top: 2px;
}}
QLabel#fieldLabel {{
    font-size: 12px;
    font-weight: 600;
    color: #C8D5E8;
}}
QLabel#muted {{
    color: {MUTED};
    font-size: 11px;
}}
QLabel#hint {{
    color: {FAINT};
    font-size: 11px;
}}
QLabel#feedback {{
    color: {MUTED};
    font-size: 12px;
}}
QLabel#feedback[tone="ok"] {{ color: {SUCCESS}; }}
QLabel#feedback[tone="error"] {{ color: {DANGER}; }}
QLabel#feedback[tone="warn"] {{ color: {WARNING}; }}
QLabel#keycap {{
    background-color: #172741;
    border: 1px solid #35517A;
    border-bottom: 3px solid #22395C;
    border-radius: 10px;
    padding: 8px 16px;
    font-size: 19px;
    font-weight: 700;
    color: #EAFBF8;
}}
QLabel#statusPill {{
    border-radius: 12px;
    padding: 5px 12px;
    font-size: 11px;
    font-weight: 700;
    background-color: #12251F;
    color: {SUCCESS};
    border: 1px solid #1E4A3D;
}}
QLabel#statusPill[tone="recording"] {{
    background-color: #321A1E;
    color: #FCA5A5;
    border: 1px solid #5B2A32;
}}
QLabel#statusPill[tone="processing"] {{
    background-color: #2D2413;
    color: #FCD34D;
    border: 1px solid #5A4520;
}}
QLabel#statusPill[tone="warn"] {{
    background-color: #2A2115;
    color: #FCD34D;
    border: 1px solid #56411F;
}}
QFrame#card {{
    background-color: {SURFACE};
    border: 1px solid {BORDER_SOFT};
    border-radius: 16px;
}}
QFrame#banner {{
    background-color: #102333;
    border: 1px solid #234A63;
    border-radius: 14px;
}}
QFrame#bannerWarn {{
    background-color: #251E11;
    border: 1px solid #4D3B1A;
    border-radius: 14px;
}}
QFrame#bannerError {{
    background-color: #2A171B;
    border: 1px solid #552A31;
    border-radius: 14px;
}}
QFrame#divider {{
    background-color: {BORDER_SOFT};
    max-height: 1px;
    min-height: 1px;
    border: none;
}}
QPushButton {{
    background-color: #17253C;
    color: {TEXT};
    border: 1px solid #2A3D5E;
    border-radius: 10px;
    padding: 8px 16px;
    font-weight: 600;
    min-height: 20px;
}}
QPushButton:hover {{
    background-color: #1D2E4A;
    border-color: #3A557F;
}}
QPushButton:pressed {{
    background-color: #142137;
}}
QPushButton:disabled {{
    color: #5C6F8D;
    background-color: #111B2C;
    border-color: #1B2940;
}}
QPushButton[primary="true"] {{
    background-color: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #2DD4BF, stop:1 #38BDF8);
    color: #05202A;
    border: none;
    font-weight: 700;
}}
QPushButton[primary="true"]:hover {{
    background-color: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #5EEAD4, stop:1 #7DD3FC);
}}
QPushButton[primary="true"]:disabled {{
    background-color: #1A3440;
    color: #62838A;
}}
QPushButton[danger="true"] {{
    background-color: #3A1D22;
    color: #FCA5A5;
    border-color: #5C2A33;
}}
QPushButton[flat="true"] {{
    background: transparent;
    border: none;
    color: {MUTED};
    padding: 4px 8px;
    font-weight: 500;
}}
QPushButton[flat="true"]:hover {{
    color: {TEXT};
    background-color: #142035;
}}
QLineEdit {{
    background-color: #0E1829;
    border: 1px solid #283B5A;
    border-radius: 10px;
    padding: 8px 12px;
    color: {TEXT};
    selection-background-color: #1C3A5C;
    selection-color: #FFFFFF;
    min-height: 21px;
}}
QLineEdit:hover {{ border-color: #3A557F; }}
QLineEdit:focus {{ border-color: {ACCENT}; }}
QComboBox {{
    background-color: #0E1829;
    border: 1px solid #283B5A;
    border-radius: 10px;
    padding: 8px 12px;
    padding-left: 30px;
    min-height: 21px;
    color: {TEXT};
}}
QComboBox:hover {{ border-color: #3A557F; }}
QComboBox:focus {{ border-color: {ACCENT}; }}
QComboBox:disabled {{ color: {FAINT}; background-color: #0D1522; border-color: #1C2A40; }}
QComboBox::drop-down {{
    subcontrol-origin: padding;
    subcontrol-position: center left;
    width: 28px;
    border: none;
}}
QComboBox::down-arrow {{
    image: url({_asset_url("chevron-down.png")});
    width: 14px;
    height: 14px;
    margin-left: 9px;
}}
QComboBox QAbstractItemView {{
    background-color: #111D31;
    color: {TEXT};
    border: 1px solid #2B405F;
    border-radius: 8px;
    selection-background-color: #1C3A5C;
    selection-color: #FFFFFF;
    padding: 5px;
    outline: none;
}}
QCheckBox {{
    spacing: 9px;
    color: {TEXT};
    font-size: 13px;
}}
QCheckBox::indicator {{
    width: 19px;
    height: 19px;
    border-radius: 6px;
    border: 1px solid #3C567C;
    background-color: #0E1829;
}}
QCheckBox::indicator:hover {{ border-color: {ACCENT}; }}
QCheckBox::indicator:checked {{
    background-color: {ACCENT};
    border: 1px solid {ACCENT};
    image: url({_asset_url("check.png")});
}}
QProgressBar {{
    background-color: #0C1626;
    border: 1px solid #263B5A;
    border-radius: 7px;
    max-height: 10px;
    min-height: 10px;
    text-align: center;
    color: transparent;
}}
QProgressBar::chunk {{
    border-radius: 6px;
    background-color: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #2DD4BF, stop:1 #3B82F6);
}}
QMenu {{
    background-color: #111C2E;
    border: 1px solid #2B405F;
    border-radius: 10px;
    padding: 6px;
}}
QMenu::item {{
    padding: 8px 22px 8px 30px;
    border-radius: 6px;
    color: {TEXT};
}}
QMenu::item:selected {{
    background-color: #1C3352;
}}
QMenu::item:disabled {{ color: {FAINT}; }}
QMenu::separator {{
    height: 1px;
    background: #263955;
    margin: 5px 10px;
}}
QScrollBar:vertical {{
    background: transparent;
    width: 6px;
    margin: 2px;
}}
QScrollBar::handle:vertical {{
    background: #2B405F;
    border-radius: 3px;
    min-height: 28px;
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; background: none; }}
QToolButton {{
    background: transparent;
    border: none;
    border-radius: 6px;
    padding: 4px;
}}
"""


def apply_theme(app: QApplication) -> str:
    load_fonts()
    app.setStyle("Fusion")
    app.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
    app.setFont(make_font(10.0))
    app.setStyleSheet(GLOBAL_QSS)
    return _FONT_FAMILY


def repolish(widget) -> None:
    widget.style().unpolish(widget)
    widget.style().polish(widget)
    widget.update()

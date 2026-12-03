"""Application-wide Qt style, font, and theme stylesheet loading."""

import sys
from pathlib import Path

from PySide6.QtGui import QFont, QFontDatabase
from PySide6.QtWidgets import QApplication

THEMES = Path(__file__).parent / "themes"

_WINDOWS_FONTS = ("Segoe UI Variable Text", "Segoe UI")
_FALLBACK_FONTS = (
    ".AppleSystemUIFont",
    "Helvetica Neue",
    "Noto Sans",
    "DejaVu Sans",
    "Arial",
)


def preferred_font_family() -> str:
    """Fluent font on Windows; the platform's own UI font elsewhere."""
    families = set(QFontDatabase.families())
    system = QFontDatabase.systemFont(QFontDatabase.SystemFont.GeneralFont).family()
    candidates = (*_WINDOWS_FONTS, system) if sys.platform == "win32" else (system,)
    for family in (*candidates, *_FALLBACK_FONTS):
        if family in families:
            return family
    return system


def apply_platform_style(app: QApplication) -> None:
    """Use Fusion so stylesheets render the same on Windows and macOS."""
    app.setStyle("Fusion")
    font = QFont(app.font())
    font.setFamily(preferred_font_family())
    app.setFont(font)


def stylesheet(theme: str) -> str:
    if theme not in ("dark", "light"):
        theme = "dark"
    text = (THEMES / f"{theme}.qss").read_text(encoding="utf-8")
    return text.replace("{icons}", (THEMES / "icons").as_posix())

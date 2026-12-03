import os
import re

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pathlib import Path

from PySide6.QtWidgets import QApplication

from slime_automation.ui.style import (
    apply_platform_style,
    preferred_font_family,
    stylesheet,
)


def test_stylesheets_have_no_hardcoded_font_and_resolve_icons():
    for theme in ("light", "dark"):
        sheet = stylesheet(theme)
        assert "Segoe UI" not in sheet
        assert "{icons}" not in sheet
        for url in re.findall(r"url\(([^)]+)\)", sheet):
            assert Path(url.strip("\"'")).is_file(), url


def test_stylesheet_styles_spin_and_combo_subcontrols():
    sheet = stylesheet("light")
    for selector in (
        "::up-button",
        "::down-button",
        "::drop-down",
        "::up-arrow",
        "::down-arrow",
    ):
        assert selector in sheet


def test_preferred_font_family_is_installed():
    QApplication.instance() or QApplication([])
    from PySide6.QtGui import QFontDatabase

    assert preferred_font_family() in QFontDatabase.families()


def test_apply_platform_style_uses_fusion():
    app = QApplication.instance() or QApplication([])
    apply_platform_style(app)
    assert app.style().name().lower() == "fusion"
    assert app.font().family() == preferred_font_family()

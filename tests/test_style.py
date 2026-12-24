import os
import re

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pathlib import Path

import pytest
from PySide6.QtGui import QFont, QFontDatabase
from PySide6.QtWidgets import QApplication

from slime_automation.ui import style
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


@pytest.mark.parametrize(
    ("platform", "installed", "expected"),
    [
        (
            "win32",
            ["Arial", "Segoe UI", "Segoe UI Variable Text"],
            "Segoe UI Variable Text",
        ),
        ("win32", ["Arial", "Segoe UI"], "Segoe UI"),
        ("darwin", ["Arial", "Segoe UI", "System"], "System"),
        ("linux", ["Arial", "Noto Sans"], "Noto Sans"),
        ("win32", [], "System"),
    ],
)
def test_preferred_font_family_is_installed(monkeypatch, platform, installed, expected):
    # The offscreen platform on Windows lists no fonts, so supply them here.
    class Fonts:
        SystemFont = QFontDatabase.SystemFont

        @staticmethod
        def families():
            return installed

        @staticmethod
        def systemFont(_kind):
            return QFont("System")

    monkeypatch.setattr(style, "QFontDatabase", Fonts)
    monkeypatch.setattr(style.sys, "platform", platform)
    assert preferred_font_family() == expected


def test_apply_platform_style_uses_fusion():
    app = QApplication.instance() or QApplication([])
    apply_platform_style(app)
    assert app.style().name().lower() == "fusion"
    assert app.font().family() == preferred_font_family()

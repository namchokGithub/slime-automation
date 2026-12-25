import os
import re

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pathlib import Path

import pytest
from PySide6.QtGui import QFont, QFontDatabase
from PySide6.QtWidgets import QApplication, QWidget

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


@pytest.mark.parametrize("theme", ["dark", "light"])
def test_every_page_uses_the_same_page_and_surface_colours(theme):
    from slime_automation.ui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    window.show()
    window.apply_theme(theme)

    def colour(name, widget, x=2, y=2):
        window._navigate(name)
        app.processEvents()
        return widget.grab().toImage().pixelColor(x, y).name()

    builder = window.flow_builder_page
    pages = {
        name: colour(name, page)
        for name, page in window.page_by_name.items()
        if name not in ("Run", "Build Flow")
    }
    pages["Run"] = colour("Run", window.run_page.findChild(QWidget, "runStageBody"))
    canvas = colour("Build Flow", builder.findChild(QWidget, "builderCanvas"))
    surfaces = {
        "bar": colour("Run", window.workspace_bar),
        "flow list": colour("Run", window.run_page.findChild(QWidget, "runLibrary")),
        "activity": colour("Run", window.run_page.findChild(QWidget, "runActivity")),
        "toolbar": colour("Build Flow", builder.findChild(QWidget, "builderToolbar")),
        "pane": colour("Build Flow", builder.findChild(QWidget, "builderPane")),
        "card": colour("Settings", window.settings_page.findChild(QWidget, "card"), 20, 5),
    }
    window.close()
    assert len(set(pages.values())) == 1, pages
    assert len(set(surfaces.values())) == 1, surfaces
    assert set(pages.values()) != set(surfaces.values())
    # The image area of Build Flow stands apart from the panes beside it.
    assert canvas not in {*pages.values(), *surfaces.values()}

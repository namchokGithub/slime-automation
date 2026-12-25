"""Library lists Screens, Buttons, and other images with the flows that use them."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QMessageBox
from test_flow_builder_page import png
from test_flow_builder_screens import home, page  # noqa: F401
from test_workspace_details import window  # noqa: F401

from slime_automation.ui.widgets import template_library
from slime_automation.ui.widgets.template_library import TemplateLibrary


@pytest.fixture
def library(page, tmp_path, monkeypatch):  # noqa: F811
    """Two Buttons on Home, one other image; `daily` uses Daily and the image."""
    monkeypatch.chdir(tmp_path)  # keep the bundled workflows out of the test
    home(page)
    page.templates.create(png(20, 20), "old_icon", "", 0.8)
    page.new_flow("daily", "Daily routine")
    page.add_step("tap_point")
    page._clicked(120, 115)
    assert page.save()
    page.workflows.create(
        {
            "id": "old",
            "name": "Old flow",
            "steps": [{"id": "a", "action": "detect", "template": "old_icon"}],
        }
    )
    widget = TemplateLibrary(page.templates)
    yield widget
    widget.deleteLater()


def rows(library):
    return [library.items.item(i).text().strip() for i in range(library.items.count())]


def choose(library, text):
    library.items.setCurrentRow(rows(library).index(text))


def test_buttons_are_listed_under_their_screen(library):
    assert rows(library) == [
        "Home · 1280 × 720",
        "Home › Daily",
        "Home › Shop",
        "old_icon",
    ]


@pytest.mark.parametrize(
    ("row", "users"),
    [
        ("Home · 1280 × 720", "Used by: Daily routine"),
        ("Home › Daily", "Used by: Daily routine"),
        ("Home › Shop", "Not used by any saved flow"),
        ("old_icon", "Used by: Old flow"),
    ],
)
def test_details_name_the_flows(library, row, users):
    choose(library, row)
    assert users in library.details.text()
    assert not library.preview.pixmap().isNull()


def test_an_image_in_use_cannot_be_deleted(library, page, monkeypatch):  # noqa: F811
    monkeypatch.setattr(
        template_library.QMessageBox,
        "question",
        lambda *args: QMessageBox.StandardButton.Yes,
    )
    choose(library, "old_icon")
    library.delete_selected()
    assert "old_icon" in rows(library)
    assert "Old flow" in library.message.text()
    for path in page.workflows.directory.glob("*.json"):
        path.unlink()
    library.delete_selected()
    assert "old_icon" not in rows(library)


def test_a_screen_has_no_image_actions(library):
    choose(library, "Home · 1280 × 720")
    for button in (
        library.use_button,
        library.compare_button,
        library.edit_button,
        library.crop_button,
        library.delete_button,
    ):
        assert not button.isEnabled()
    assert library.open_button.isEnabled()


def test_changes_made_elsewhere_appear_when_shown(library, page):  # noqa: F811
    choose(library, "Home › Shop")
    page.templates.create(png(20, 20), "new_icon", "", 0.8)
    library.show()
    QApplication.processEvents()
    assert "new_icon" in rows(library)
    assert library.selected().name == "Shop"
    library.hide()


def test_used_names_cannot_be_changed(library):
    records = {r.name: r for r in library.records}
    with pytest.raises(ValueError, match="Old flow"):
        library.save_details(records["old_icon"], "renamed", "", 0.8)
    library.save_details(records["old_icon"], "old_icon", "Icons", 0.9)
    assert next(r for r in library.store.list() if r.name == "old_icon").threshold == 0.9
    # Flows refer to a Button by key, but two on one Screen need different names.
    with pytest.raises(ValueError, match="already"):
        library.save_details(records["Daily"], "Shop", "Home", 0.8)
    library.save_details(records["Daily"], "Quests", "Home", 0.8)
    assert "Quests" in {r.name for r in library.store.list()}


def test_library_opens_a_screen_in_build_flow(window):  # noqa: F811
    builder, library = window.flow_builder_page, window.vision_page.library
    home(builder)
    builder.new_image = False
    screen = builder.screen
    builder.screen = None
    window._navigate("Library")
    choose(library, "Home › Shop")
    library.open_button.click()
    assert window.pages.currentWidget() is builder
    assert builder.screen.id == screen.id


def test_tools_menu(window):  # noqa: F811
    assert [a.text() for a in window.tools_menu.actions()] == [
        "Dry run & retry check",
        "Library",
        "Logs",
        "Settings",
    ]


def test_build_flow_lists_files_it_cannot_read(page):  # noqa: F811
    page.workflows.directory.mkdir(parents=True, exist_ok=True)
    (page.workflows.directory / "broken.json").write_text("{}")
    page.refresh()
    (item,) = page.flow_select.flows.rows()
    assert item.text() == "broken.json" and item.toolTip()
    assert not item.flags() & Qt.ItemFlag.ItemIsEnabled


@pytest.mark.parametrize("width", [960, 1180])
def test_buttons_under_the_image_are_not_clipped(window, width):  # noqa: F811
    builder = window.flow_builder_page
    window._navigate("Build Flow")
    window.resize(width, 820)
    builder.set_target_resolution((1280, 720))
    builder.load_image_bytes(png(1280, 720))
    builder.new_flow("daily", "Daily")
    window.show()
    QApplication.processEvents()
    for button in (
        builder.open_button,
        builder.capture_button,
        builder.button_menu_button,
        builder.screen_menu_button,
        builder.size_button,
        builder.select_tool,
        builder.draw_tool,
    ):
        assert button.width() >= button.sizeHint().width(), button.text()

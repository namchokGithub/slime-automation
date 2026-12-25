"""Capture once, then build flows by clicking saved Buttons."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import cv2
import numpy as np
import pytest
from builder_steps import add_wait, type_name
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from test_flow_builder_page import DevicePage, png

from slime_automation.engine.adapter import AdbVisionDevice
from slime_automation.engine.dryrun import prepare_dry_run
from slime_automation.engine.runner import WorkflowRunner
from slime_automation.storage.templates import TemplateStore
from slime_automation.storage.workflows import WorkflowStore
from slime_automation.ui.dialogs.step_editor import StepEditor
from slime_automation.ui.pages.flow_builder import FlowBuilderPage
from slime_automation.ui.widgets.template_library import TemplateLibrary


def make_page(tmp_path):
    widget = FlowBuilderPage(
        DevicePage(),
        WorkflowStore(tmp_path / "workflows", tmp_path / "builtin"),
        TemplateStore(tmp_path / "templates"),
        settings_path=tmp_path / "preferences.json",
    )
    widget.confirm_discard = lambda: True
    widget.confirm_change = lambda text: True
    widget.confirm_delete = lambda label: True
    return widget


@pytest.fixture
def page(tmp_path):
    QApplication.instance() or QApplication([])
    widget = make_page(tmp_path)
    yield widget
    widget.deleteLater()


def answer(page, *names):
    replies = list(names)
    page.ask_text = lambda title, label, default="": replies.pop(0)


def drag(page, rect, role="new"):
    page.set_draw_role(role)
    page._dragged(rect)


def home(page):
    """A saved Screen with two Buttons."""
    page.load_capture(png(1280, 720))
    answer(page, "Home", "Daily", "Shop")
    drag(page, (100, 100, 40, 30))
    drag(page, (400, 300, 60, 40))
    page._clear_boxes()


def steps(page):
    return page.workflows.read(page.entry_path).steps


def test_second_flow_needs_no_capture_and_no_drawing(page, tmp_path):
    home(page)
    page.new_flow("first", "First")
    page.add_step("tap_image")
    page._clicked(120, 115)
    assert page.save()
    first = steps(page)

    later = make_page(tmp_path)
    later._capture = later.load_image_bytes = later._dragged = None
    later.new_flow("second", "Second")
    (screen,) = later.library.screens.list()
    later.select_screen(screen.id)
    later.add_step("tap_image")
    later._clicked(120, 115)
    assert later.save()
    assert steps(later) == first
    assert first[1].roi == [60, 60, 120, 110]
    assert later.workflows.read(later.entry_path).resolution == [1280, 720]
    assert len(later.templates.list()) == 2
    assert "Home › Daily" in later.step_list.item(0).text(0)
    later.deleteLater()


def test_cancelling_a_name_saves_nothing(page):
    page.load_capture(png(1280, 720))
    answer(page, "Home", None)
    drag(page, (100, 100, 40, 30))
    assert page.library.screens.list() == [] and page.templates.list() == []


def test_marker_becomes_the_screen_check(page):
    home(page)
    page._clicked(430, 320)
    page._use_as_marker()
    page._clear_boxes()
    page.new_flow("daily", "Daily")
    for kind in ("tap_image", "tap_point"):
        page.add_step(kind)
        page._clicked(120, 115)
        assert page.check_other.isChecked()
    assert page.save()
    daily, shop = page.library.buttons(page.screen.id)
    saved = steps(page)
    assert (saved[1].template, saved[1].expected_state) == (daily.key, shop.key)
    assert (saved[3].x, saved[3].y, saved[3].expected_state) == (120, 115, shop.key)
    page.open_flow(page.entry_path)
    assert [i.kind for i in page.draft.items] == ["tap_image", "tap_point"]
    page.step_list.setCurrentRow(1)
    assert page.check_other.isChecked()
    page.check_other.click()  # the step then looks for its own target
    assert page.save()
    assert steps(page)[3].expected_state == daily.key


def test_next_screen_can_come_from_another_screen(page):
    home(page)
    first = page.screen
    page.load_capture(png(1280, 720, 90))
    answer(page, "Menu", "Title")
    drag(page, (10, 10, 50, 20))
    title = page.current_button
    page._clear_boxes()
    page.new_flow("daily", "Daily")
    page.select_screen(first.id)
    page.add_step("tap_image")
    page._clicked(120, 115)
    page.has_next.setChecked(True)
    page.select_screen(title.screen)  # the next click is still for the next screen
    page._clicked(30, 20)
    assert page.save()
    assert steps(page)[1].expected_next == title.key
    assert steps(page)[1].template != title.key


def test_condition_uses_a_button(page):
    home(page)
    page.new_flow("daily", "Daily")
    page.add_step("condition")
    page._clicked(120, 115)
    assert page.save()
    assert steps(page)[0].template == page.library.buttons(page.screen.id)[0].key


def test_settings_update_keeps_the_button(page):
    home(page)
    page.new_flow("daily", "Daily")
    page.add_step("tap_image")
    page._clicked(120, 115)
    page.step_list.setCurrentRow(0)
    page.step_timeout.setValue(12)
    before = page.draft.items[0]
    assert before.timeout == 12 and before.roi and before.refs
    page.set_action("tap_point")
    assert page.draft.items[0].point == (120, 115)


def test_button_from_another_resolution_is_rejected(page):
    home(page)
    page.load_capture(png(1920, 1080))
    page.new_flow("daily", "Daily")
    page.add_step("tap_image")
    page.set_box("target", (10, 10, 50, 50))
    (screen,) = page.library.screens.list()
    page.select_screen(screen.id)
    page.add_step("tap_image")
    page._clicked(120, 115)
    assert page._needs_target(page.draft.items[1])
    assert "1920 × 1080" in page.status.text()


def test_moving_a_button_updates_the_open_flow_and_saved_flows(page):
    home(page)
    for name in ("first", "second"):
        page.new_flow(name, name)
        page.add_step("tap_point")
        page._clicked(120, 115)
        assert page.save()
    add_wait(page, 1.0)
    asked = []
    page.confirm_change = lambda text: asked.append(text) or True
    page._clicked(120, 115)
    page._start_redraw()
    drag(page, (200, 200, 40, 30))
    assert "first" in asked[0] and "second" in asked[0]
    assert page.draft.items[0].point == (220, 215)
    assert page.save(), page.status.text()
    for entry in page.workflows.list():
        assert (entry.workflow.steps[1].x, entry.workflow.steps[1].y) == (220, 215)


def test_declined_move_changes_nothing(page):
    home(page)
    before = page.templates.list()
    page._clicked(120, 115)
    page.confirm_change = lambda text: False
    page._start_redraw()
    drag(page, (200, 200, 40, 30))
    assert page.templates.list() == before


def test_button_in_an_unsaved_flow_cannot_be_deleted(page):
    home(page)
    page.new_flow("daily", "Daily")
    page.add_step("tap_image")
    page._clicked(120, 115)
    page._clicked(120, 115)
    page._delete_button()
    assert "daily" in page.status.text()
    page._delete_screen()
    assert len(page.templates.list()) == 2 and page.library.screens.list()
    page.delete_step(0)
    page._clicked(120, 115)
    page._delete_button()
    assert [b.name for b in page.templates.list()] == ["Shop"]


def test_new_capture_can_replace_a_screen_image(page):
    home(page)
    screen = page.screen
    data = png(1280, 720, 120)
    page.load_capture(data)
    page.choose_screen = lambda screens: screens[0]
    page._replace_screen_image()
    assert page.screen.id == screen.id
    assert (
        cv2.imdecode(np.frombuffer(screen.path.read_bytes(), np.uint8), 1)[0, 0, 0]
        == 120
    )
    assert len(page.library.buttons(screen.id)) == 2


def test_real_click_and_drag_on_the_image(page):
    home(page)
    page.resize(1200, 900)
    page.show()
    page.view.fit()
    app = QApplication.instance()
    app.processEvents()
    viewport = page.view.viewport()
    QTest.mouseClick(
        viewport, Qt.MouseButton.LeftButton, pos=page.view.mapFromScene(120, 115)
    )
    assert page.current_button.name == "Daily"
    answer(page, "Event")
    page.set_draw_role("new")
    start, end = page.view.mapFromScene(700, 100), page.view.mapFromScene(800, 200)
    QTest.mousePress(viewport, Qt.MouseButton.LeftButton, pos=start)
    QTest.mouseMove(viewport, end)
    QTest.mouseRelease(viewport, Qt.MouseButton.LeftButton, pos=QPoint(end))
    assert "Event" in [b.name for b in page.library.buttons(page.screen.id)]


def test_library_protects_buttons(page):
    home(page)
    library = TemplateLibrary(page.templates)
    library.items.setCurrentRow(1)  # the Screen comes first
    assert library.edit_button.isEnabled()
    assert not library.delete_button.isEnabled()
    assert not library.crop_button.isEnabled()


def test_step_editor_shows_button_labels_and_saves_keys():
    QApplication.instance() or QApplication([])
    step = {"id": "a", "action": "detect", "template": "btn_0123456789ab"}
    names = {"btn_0123456789ab": "Home › Daily", "old": "old"}
    editor = StepEditor(step, template_names=names)
    assert editor.template.currentText() == "Home › Daily"
    editor.validate_and_accept()
    assert editor.result_step["template"] == "btn_0123456789ab"


def test_library_actions_keep_the_step_being_edited(page):
    home(page)
    page.new_flow("daily", "Daily")
    page.add_step("tap_image")
    page._clicked(430, 320)
    type_name(page, "Open shop")
    answer(page, "Store")
    page._rename_button()
    assert page.target_select.currentText() == "Store"
    assert page.step_name.text() == "Open shop"
    assert page.step_list.currentRow() == 0


@pytest.mark.parametrize("multi_scale", [True, False])
def test_button_flow_taps_the_real_match(page, multi_scale):
    screenshot = png(1280, 720)
    home(page)
    answer(page, "Corner", "Box")
    drag(page, (120, 110, 40, 40))
    page._use_as_marker()
    page._clear_boxes()
    page.new_flow("daily", "Daily")
    page.add_step("tap_image")
    drag(page, (90, 90, 80, 60))
    assert page.save()
    workflow = page.workflows.read(page.entry_path)

    class Adb:
        def __init__(self):
            self.taps = []

        def devices(self):
            return [type("Device", (), {"serial": "x", "state": "device"})]

        def screenshot(self, serial):
            return screenshot

        def resolution(self, serial):
            return 1280, 720

        def tap(self, serial, x, y):
            self.taps.append((x, y))

    adb = Adb()
    paths, _ = prepare_dry_run(workflow, {}, page.templates.list())
    device = AdbVisionDevice(adb, paths, multi_scale=multi_scale)
    WorkflowRunner(device).run(workflow, "x", dry_run=False)
    assert adb.taps == [(130, 120)]

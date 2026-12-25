"""What Build Flow shows, and hides, for the current state."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from builder_steps import add_wait
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from test_flow_builder_page import png
from test_flow_builder_run import add_steps, finish, setup  # noqa: F401
from test_flow_builder_screens import home, page  # noqa: F401


@pytest.fixture
def shown(page):  # noqa: F811
    page.resize(1180, 800)
    page.show()
    return page


# ----- empty states ---------------------------------------------------------------


def test_each_pane_says_how_to_start(shown):
    assert shown.no_flow_box.isVisible() and shown.no_settings_box.isVisible()
    assert shown.image_placeholder.isVisible()
    assert not shown.canvas_tools.isVisible() and not shown.add_button.isVisible()
    shown.new_flow("daily", "Daily")
    assert shown.no_steps_box.isVisible() and not shown.add_button.isVisible()
    assert not shown.no_flow_box.isVisible() and not shown.inspector.isVisible()
    add_wait(shown, 1)
    assert shown.step_list.isVisible() and not shown.no_steps_box.isVisible()
    assert shown.add_button.isVisible()
    assert shown.inspector.isVisible() and not shown.no_settings_box.isVisible()
    shown.load_capture(png(1280, 720))
    assert shown.canvas_tools.isVisible() and not shown.image_placeholder.isVisible()


def test_edit_button_appears_with_a_chosen_button(shown):
    home(shown)
    shown.select_screen(shown.screen.id)
    assert not shown.button_menu_button.isVisible()
    shown._clicked(120, 115)
    assert shown.button_menu_button.isVisible()


# ----- step commands --------------------------------------------------------------


def test_shortcuts_move_copy_and_delete_the_selected_step(shown):
    shown.confirm_delete = lambda label: True
    shown.new_flow("daily", "Daily")
    for seconds in (1, 2, 3):
        add_wait(shown, seconds)

    def order():
        return [item.seconds for item in shown.draft.items]

    keys, alt = shown.step_list, Qt.KeyboardModifier.AltModifier
    shown.activateWindow()
    keys.setFocus()
    QApplication.processEvents()
    QTest.keyClick(keys, Qt.Key.Key_Up, alt)
    assert order() == [1, 3, 2]
    QTest.keyClick(keys, Qt.Key.Key_Down, alt)
    assert order() == [1, 2, 3]
    QTest.keyClick(keys, Qt.Key.Key_D, Qt.KeyboardModifier.ControlModifier)
    assert order() == [1, 2, 3, 3]
    QTest.keyClick(keys, Qt.Key.Key_Delete)
    assert order() == [1, 2, 3]


def test_step_commands_match_the_selected_row(shown):
    shown.new_flow("daily", "Daily")
    add_wait(shown, 1)
    add_wait(shown, 2)
    shown.step_list.setCurrentRow(0)
    assert not shown.up_action.isEnabled() and shown.down_action.isEnabled()
    shown.step_list.setCurrentRow(1)
    assert shown.up_action.isEnabled() and not shown.down_action.isEnabled()


# ----- drawing --------------------------------------------------------------------


def test_an_area_for_one_step_is_drawn_once(shown):
    home(shown)
    shown.new_flow("daily", "Daily")
    shown.add_step("tap_image")
    shown._clicked(120, 115)
    shown.select_tool.click()
    shown.advanced_button.setChecked(True)
    shown.role_buttons["check"].click()
    assert shown.draw_tool.isChecked()  # drawing needs the drawing tool
    shown._dragged((10, 10, 50, 20))
    assert shown.boxes["check"] == (10, 10, 50, 20) and shown.check_other.isChecked()
    assert not shown.role_buttons["check"].isChecked()
    assert shown.draw_role == "new"


def test_select_cancels_a_pending_area(shown):
    home(shown)
    shown.new_flow("daily", "Daily")
    shown.add_step("tap_image")
    shown.role_buttons["next"].click()
    shown.select_tool.click()
    assert shown.draw_role == "new" and not shown.role_buttons["next"].isChecked()


def test_redraw_switches_to_the_drawing_tool(shown):
    home(shown)
    shown._clicked(120, 115)
    shown.select_tool.click()
    shown._start_redraw()
    assert shown.draw_tool.isChecked() and shown.redrawing is not None


# ----- device size ----------------------------------------------------------------


def test_the_first_image_asks_for_the_device_size(page):  # noqa: F811
    asked = []
    page.ask_size = lambda size: asked.append(size)
    page.load_image_bytes(png(1280, 720))
    assert asked == [(1280, 720)] and page.view is None
    page.ask_size = lambda size: size
    page.load_image_bytes(png(1280, 720))
    assert page.view is not None
    assert page.size_button.text() == "1280 × 720"


@pytest.mark.parametrize("works", [True, False])
def test_the_size_of_a_connected_device_is_used(page, monkeypatch, works):  # noqa: F811
    from slime_automation.adb.client import AdbClient

    def resolution(self, serial):
        if not works:
            raise RuntimeError("offline")
        return 640, 360

    monkeypatch.setattr(AdbClient, "resolution", resolution)
    page.devices.device_list.value = "game:5555"
    asked = []
    page.ask_size = lambda size: asked.append(size) or size
    page.load_image_bytes(png(1280, 720))
    worker = page.adb_worker
    assert worker.wait(5000)
    for _ in range(5):
        QApplication.processEvents()
    assert page.target_resolution() == ((640, 360) if works else (1280, 720))
    assert asked == ([] if works else [(1280, 720)])
    assert page.view is not None


# ----- run bar --------------------------------------------------------------------


def test_stop_takes_the_place_of_run(setup):  # noqa: F811
    app, page, adapter, _ = setup  # noqa: F811
    adapter.delay = 0.05
    add_steps(page, 1)
    assert page.stop_button.isHidden() and page.diagnostic_button.isHidden()
    page.run_flow()
    assert page.run_button.isHidden() and not page.stop_button.isHidden()
    finish(app, page)
    assert page.stop_button.isHidden() and not page.run_button.isHidden()


def test_dry_run_checks_images_and_sends_no_taps(setup):  # noqa: F811
    app, page, adapter, confirms = setup  # noqa: F811
    add_steps(page, 2)
    page.dry_run_button.click()
    finish(app, page)
    assert page.last_outcome == "completed"
    assert "No taps were sent" in page.status.text()
    assert adapter.taps == [] and confirms == []


@pytest.mark.parametrize("missing, explained", [(1, False), (2, True)])
def test_dry_run_explains_a_screen_that_did_not_change(
    setup,  # noqa: F811
    missing,
    explained,
):
    app, page, adapter, _ = setup  # noqa: F811
    add_steps(page, 2)
    for row in (0, 1):
        page.step_list.setCurrentRow(row)
        page.step_timeout.setValue(0.5)
    adapter.missing = {f"daily__s0{missing}_target"}
    page.run_flow(dry_run=True)
    finish(app, page)
    assert page.last_outcome == "failed"
    assert ("stays on the same screen" in page.status.text()) == explained
    assert adapter.taps == []

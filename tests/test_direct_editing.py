"""Changing the selected step at once, and undoing the changes."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from builder_steps import add_wait, type_name
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from test_flow_builder_page import png
from test_flow_builder_run import add_steps, finish, setup  # noqa: F401
from test_flow_builder_screens import answer, drag, home, page, steps  # noqa: F401

from slime_automation.engine.dryrun import prepare_dry_run


@pytest.fixture
def daily(page):  # noqa: F811
    """An open flow, and a Screen with the Buttons Daily and Shop."""
    home(page)
    page.new_flow("daily", "Daily")
    return page


def target(page, row=0):  # noqa: F811
    records = page._step_images()
    button = page._step_buttons(page.draft.items[row], records).get("target")
    return button.name if button else None


def order(page):  # noqa: F811
    return [item.seconds for item in page.draft.items]


# ----- adding ---------------------------------------------------------------------


def test_steps_are_added_after_the_selected_one_or_where_asked(page):  # noqa: F811
    page.new_flow("daily", "Daily")
    for seconds in (1, 2):
        add_wait(page, seconds)
    page.step_list.setCurrentRow(0)
    add_wait(page, 3)
    assert order(page) == [1, 3, 2]
    before, after = page.insert_actions
    page.step_list.setCurrentRow(0)
    before.menu().actions()[5].trigger()  # Wait
    page.wait_seconds.setValue(4)
    page.step_list.setCurrentRow(3)
    after.menu().actions()[5].trigger()
    page.wait_seconds.setValue(5)
    assert order(page) == [4, 1, 3, 2, 5]
    assert page.step_list.currentRow() == 4


def test_a_new_step_does_not_get_the_image_of_a_deleted_one(setup):  # noqa: F811
    _, page, _, _ = setup  # noqa: F811
    add_steps(page, 2)
    assert page.save()
    page.delete_step(1)
    page.add_step("tap_image")
    assert page._needs_target(page.draft.items[1])


# ----- Buttons and the selected step ----------------------------------------------


def test_clicking_a_button_changes_the_target_at_once(daily):
    daily.add_step("tap_image")
    daily._clicked(120, 115)
    assert target(daily) == "Daily"
    daily._clicked(430, 320)
    assert target(daily) == "Shop"
    assert "Shop" in daily.step_list.item(0).text(0)
    daily.undo()
    assert target(daily) == "Daily"


def test_a_new_button_is_used_only_by_a_step_without_a_target(daily):
    answer(daily, "Event", "Mail")
    daily.add_step("tap_image")
    drag(daily, (700, 100, 60, 40))
    assert target(daily) == "Event"
    drag(daily, (700, 300, 60, 40))
    assert target(daily) == "Event"
    daily.add_step("tap_image")
    assert target(daily, 1) == "Mail"


def test_right_click_opens_the_button_menu_and_keeps_the_target(daily):
    daily.add_step("tap_image")
    daily._clicked(120, 115)
    menu = daily.button_menu_button.menu()
    daily.show()
    daily.view.menu_requested.emit(430, 320, QPoint(5, 5))
    assert menu.isVisible() and daily.current_button.name == "Shop"
    menu.close()
    assert target(daily) == "Daily"


def test_a_check_the_user_chose_stays_when_the_target_changes(daily):
    answer(daily, "Event")
    drag(daily, (700, 100, 60, 40))
    daily.add_step("tap_image")
    daily._clicked(120, 115)
    daily.set_draw_role("check")
    daily._clicked(710, 110)
    daily._clicked(430, 320)
    step = daily.draft.items[0]
    event = next(b for b in daily.screen_buttons if b.name == "Event")
    assert step.has_check and step.refs["check"] == event.key


@pytest.mark.parametrize("kind", ["tap_point", "wait_image", "condition"])
def test_the_target_survives_a_change_of_action(daily, kind):
    daily.add_step("tap_image")
    daily._clicked(120, 115)
    daily.set_action(kind)
    assert target(daily) == "Daily"
    assert daily.save(), daily.status.text()
    daily.set_action("tap_image")
    assert target(daily) == "Daily"
    assert daily.save(), daily.status.text()


# ----- Undo -----------------------------------------------------------------------


def test_undo_and_redo_go_through_every_change(page):  # noqa: F811
    page.new_flow("daily", "Daily")
    assert not page.undo_button.isEnabled()
    add_wait(page, 1)
    add_wait(page, 2)
    page.move_step(1, -1)
    page.delete_step(0)
    assert order(page) == [1]
    seen = []
    while page.undo_stack:
        page.undo()
        seen.append(order(page))
    assert seen == [[2, 1], [1, 2], [1, 1], [1], []]
    while page.redo_stack:
        page.redo()
    assert order(page) == [1]
    page.undo()
    add_wait(page, 9)
    assert not page.redo_stack


def test_typing_a_name_is_one_change(page):  # noqa: F811
    page.new_flow("daily", "Daily")
    page.add_step("wait")
    page.show()
    page.activateWindow()
    page.step_name.setFocus()
    QApplication.processEvents()
    QTest.keyClicks(page.step_name, "Pause")
    assert page.draft.items[0].label == "Pause"
    # The shortcut works while the field has the focus.
    QTest.keyClick(page.step_name, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert page.draft.items[0].label == "" and page.step_name.text() == ""


def test_undo_after_save_brings_back_deleted_and_replaced_images(setup):  # noqa: F811
    _, page, _, _ = setup  # noqa: F811
    add_steps(page, 2)
    assert page.save()

    def stored():
        return {t.ref: t.path.read_bytes() for t in page.templates.list()}

    original = stored()
    page.step_list.setCurrentRow(0)
    page.set_box("target", (300, 300, 50, 50))
    page.delete_step(1)
    assert page.save()
    assert stored().keys() == {"daily__s01_target"}
    assert stored()["daily__s01_target"] != original["daily__s01_target"]
    page.undo()
    page.undo()
    assert page.save(), page.status.text()
    assert stored() == original
    root = page.workflows.read(page.entry_path)
    assert prepare_dry_run(root, {}, page.templates.list())[0]


def test_undo_keeps_a_moved_button_where_it_is(daily):
    daily.add_step("tap_point")
    daily._clicked(120, 115)
    daily.step_timeout.setValue(9)
    daily._start_redraw()
    drag(daily, (200, 200, 40, 30))
    daily.undo()
    assert daily.draft.items[0].timeout == 30
    assert daily.draft.items[0].point == (220, 215)
    assert daily.save(), daily.status.text()


def test_opening_another_flow_forgets_the_changes(page):  # noqa: F811
    page.new_flow("daily", "Daily")
    add_wait(page, 1)
    page.new_flow("weekly", "Weekly")
    page.undo()
    assert page.draft.items == [] and page.draft.flow_id == "weekly"


def test_nothing_changes_during_a_run(setup):  # noqa: F811
    app, page, adapter, _ = setup  # noqa: F811
    adapter.delay = 0.05
    add_steps(page, 1)
    page.run_flow()
    before = page.draft.items[0]
    page.undo()
    page._clicked(120, 115)
    assert not page.undo_button.isEnabled()
    assert page.draft.items == [before]
    finish(app, page)
    assert page.undo_button.isEnabled()


# ----- fields ---------------------------------------------------------------------


def test_the_wheel_does_not_change_a_setting(page):  # noqa: F811
    page.new_flow("daily", "Daily")
    page.add_step("wait")
    page.show()
    for field in (page.action, page.wait_seconds):
        event = QWheelEvent(
            QPointF(5, 5),
            QPointF(5, 5),
            QPoint(0, -120),
            QPoint(0, -120),
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
            Qt.ScrollPhase.NoScrollPhase,
            False,
        )
        QApplication.sendEvent(field, event)
    assert page.draft.items[0].kind == "wait" and page.draft.items[0].seconds == 1


def test_a_name_is_kept_with_the_step(daily):
    daily.add_step("tap_image")
    type_name(daily, "Open Daily")
    daily._clicked(120, 115)
    assert daily.save()
    assert steps(daily)[1].name == "Open Daily"


@pytest.mark.parametrize("source", ["button", "area"])
def test_a_tap_point_keeps_the_resolution_of_its_check(page, source):  # noqa: F811
    home(page)
    screen = page.screen.id
    page.load_capture(png(1920, 1080))
    page.new_flow("daily", "Daily")
    page.add_step("tap_point")
    page.set_box("target", (10, 10, 50, 50))
    page.set_box("check", (100, 100, 50, 50))
    point = page.draft.items[0].point
    page.select_screen(screen)  # a Screen of 1280 × 720
    if source == "button":
        page._clicked(120, 115)
    else:
        page.set_box("target", (300, 300, 50, 50))
    assert page.draft.items[0].point == point
    assert "1920 × 1080" in page.status.text()

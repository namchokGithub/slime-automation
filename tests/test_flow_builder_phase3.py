"""Wait for Image steps, Advanced settings, and Screen recognition."""

import cv2
import numpy as np
import pytest
from test_flow_builder_page import png as flat_png
from test_flow_builder_screens import answer, drag, page, steps  # noqa: F401

from slime_automation.engine.flow_builder import (
    FlowDraft,
    LockedStep,
    VisualStep,
    from_workflow,
    to_workflow_data,
)
from slime_automation.engine.models import Workflow


def screenshot(title, *, popup=False):
    image = np.full((720, 1280, 3), 60, np.uint8)
    cv2.putText(image, title, (30, 70), 0, 2, (255, 255, 255), 4)
    cv2.putText(image, "GO", (620, 420), 0, 2, (255, 255, 255), 4)
    if popup:
        cv2.rectangle(image, (900, 100), (1200, 300), (0, 0, 200), -1)
    return cv2.imencode(".png", image)[1].tobytes()


TITLE = (20, 15, 300, 70)
GO = (610, 360, 110, 70)


def save_screen(page, name, *, marker=True):  # noqa: F811
    page.load_capture(screenshot(name))
    if page.screen is not None:
        page.select_screen(None)
    answer(page, name, "Title", "Go")
    drag(page, TITLE)
    if marker:
        page._use_as_marker()
    page._clear_boxes()
    drag(page, GO)
    page._clear_boxes()
    return page.screen


# ----- Wait for Image --------------------------------------------------------


@pytest.mark.parametrize(
    "extra", [{}, {"refs": {"check": "btn_a"}, "roi": (1, 2, 90, 90)}]
)
def test_wait_for_image_round_trips(extra):
    wait = VisualStep(
        1, "wait_image", timeout=12.0, threshold=0.9, label="Loaded", **extra
    )
    tap = VisualStep(2, "tap_image")
    draft = FlowDraft("f", "f", items=[wait, tap])
    data = to_workflow_data(draft)
    assert [s["id"] for s in data["steps"]] == ["s01_wait", "s02_wait", "s02_tap"]
    assert from_workflow(Workflow.model_validate(data)) == draft


@pytest.mark.parametrize("change", [{"retry_limit": 2}, {"threshold": 0.7}])
def test_unsupported_wait_for_stays_locked(change):
    step = {"id": "s01_wait", "action": "wait_for", "template": "x", **change}
    flow = Workflow.model_validate({"id": "f", "name": "f", "steps": [step]})
    assert isinstance(from_workflow(flow).items[0], LockedStep)


def test_add_wait_for_image_from_button_and_from_box(page):  # noqa: F811
    save_screen(page, "HOME")
    page.new_flow("daily", "Daily")
    page.add_step("wait_image")
    page.step_timeout.setValue(45)
    page._clicked(660, 400)
    page.add_step("wait_image")
    page.threshold.setValue(0.9)
    page.set_box("target", TITLE)
    assert page.save(), page.status.text()
    button, own = steps(page)
    go = next(b for b in page.screen_buttons if b.name == "Go")
    assert (button.action, button.template, button.timeout) == (
        "wait_for",
        go.key,
        45,
    )
    assert button.roi is not None
    assert (own.template, own.threshold) == ("daily__s02_check", 0.9)
    stored = next(t for t in page.templates.list() if t.name == own.template)
    assert stored.threshold == 0.9
    assert "Wait for HOME › Go" in page.step_list.item(0).text(0)
    page.open_flow(page.entry_path)
    page.step_list.setCurrentRow(0)
    assert page.action.currentData() == "wait_image" and page.step_timeout.value() == 45


@pytest.mark.parametrize("source", ["button", "box"])
def test_find_and_tap_can_become_wait_for_image(page, source):  # noqa: F811
    save_screen(page, "HOME")
    page.new_flow("daily", "Daily")
    page.add_step("tap_image")
    if source == "button":
        page._clicked(660, 400)  # also picks the marker as the screen check
    else:
        page.set_box("target", GO)
    page.set_action("wait_image")
    assert page.save(), page.status.text()
    (step,) = steps(page)
    go = next(b for b in page.screen_buttons if b.name == "Go")
    record = next(t for t in page.templates.list() if t.ref == step.template)
    assert record.path.read_bytes() == go.path.read_bytes()


# ----- Advanced settings -----------------------------------------------------


def test_advanced_settings_are_hidden_but_changes_are_named(page):  # noqa: F811
    save_screen(page, "HOME", marker=False)
    page.new_flow("daily", "Daily")
    page.add_step("tap_image")
    page._clicked(660, 400)
    assert page.advanced_box.isHidden()
    assert page.advanced_summary.isHidden()
    page.threshold.setValue(0.9)
    page.set_draw_role("next")
    page._clicked(60, 50)
    text = page.advanced_summary.text()
    assert "threshold 0.90" in text and "next screen" in text
    assert page.advanced_box.isHidden()
    page.advanced_button.click()
    assert not page.advanced_box.isHidden()


def test_choosing_an_area_turns_on_its_setting(page):  # noqa: F811
    save_screen(page, "HOME", marker=False)
    page.new_flow("daily", "Daily")
    page.add_step("tap_image")
    page._clicked(660, 400)
    for role in ("check", "next"):
        page.set_draw_role(role)
        page._clicked(60, 50)
    assert page.check_other.isChecked() and page.has_next.isChecked()
    assert page.save()
    title = next(b for b in page.screen_buttons if b.name == "Title")
    tap = steps(page)[1]
    assert (tap.expected_state, tap.expected_next) == (title.key, title.key)


# ----- Screen recognition ----------------------------------------------------


@pytest.mark.parametrize("marker", [True, False])
def test_capture_recognizes_a_saved_screen(page, marker):  # noqa: F811
    home = save_screen(page, "HOME", marker=marker)
    menu = save_screen(page, "MENU", marker=marker)
    page.load_capture(screenshot("HOME", popup=True))
    assert page.screen.id == home.id
    assert "HOME" in page.status.text()
    assert page.image[200, 1000].tolist() == [0, 0, 200]
    assert cv2.imread(str(home.path))[200, 1000].tolist() == [60, 60, 60]
    page.load_capture(screenshot("MENU"))
    assert page.screen.id == menu.id
    page.load_capture(screenshot("OTHER"))
    assert page.screen is None


def test_recognized_capture_can_still_become_a_new_screen(page):  # noqa: F811
    save_screen(page, "HOME")
    page.load_capture(screenshot("HOME", popup=True))
    assert "New Screen" in page.screen_select.itemText(0)
    page.select_screen(None)
    assert page.screen is None and page.screen_buttons == []
    answer(page, "Popup", "Close")
    drag(page, (880, 90, 200, 100))
    assert {s.name for s in page.library.screens.list()} == {"HOME", "Popup"}


def test_ambiguous_capture_is_left_to_the_user(page):  # noqa: F811
    save_screen(page, "HOME")
    page.load_capture(screenshot("HOME", popup=True))
    page.select_screen(None)
    answer(page, "Popup", "Title")
    drag(page, TITLE)
    page.load_capture(screenshot("HOME"))
    assert page.screen is None
    assert "HOME" in page.status.text() and "Popup" in page.status.text()


def test_new_button_and_image_come_from_the_recognized_capture(page):  # noqa: F811
    home = save_screen(page, "HOME")
    page.load_capture(screenshot("HOME", popup=True))
    answer(page, "Popup")
    drag(page, (880, 90, 200, 100))
    assert page.current_button.screen == home.id
    image = cv2.imread(str(page.current_button.path))
    assert image[60, 100].tolist() == [0, 0, 200]
    asked = []
    page.confirm_change = lambda text: asked.append(text) or True
    page._replace_screen_image()
    assert "HOME" in asked[0]
    assert cv2.imread(str(home.path))[200, 1000].tolist() == [0, 0, 200]


def test_screen_with_another_resolution_is_not_recognized(page):  # noqa: F811
    save_screen(page, "HOME")
    page.load_capture(flat_png(1920, 1080))
    assert page.screen is None


def test_next_step_does_not_inherit_hidden_area_settings(page):  # noqa: F811
    save_screen(page, "HOME", marker=False)
    page.new_flow("daily", "Daily")
    page.add_step("tap_image")
    page._clicked(660, 400)
    for role in ("check", "next"):
        page.set_draw_role(role)
        page._clicked(60, 50)
    page.add_step("tap_image")
    page._clicked(60, 50)
    first, second = page.draft.items
    assert not second.has_check and not second.has_next
    assert first.has_check and first.has_next


def test_an_area_that_is_turned_on_is_drawn_next(page):  # noqa: F811
    save_screen(page, "HOME", marker=False)
    page.new_flow("daily", "Daily")
    page.add_step("tap_image")
    page._clicked(660, 400)
    page.has_next.click()
    assert page.draw_role == "next" and not page.advanced_box.isHidden()
    assert "next screen" in page.problem_label.text()
    assert not page.save()
    page.has_next.click()
    assert page.draw_role == "new" and page.problem_label.isHidden()
    assert page.save(), page.status.text()

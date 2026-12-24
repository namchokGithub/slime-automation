"""Action and Target lists, and branch steps shown in the step list."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from test_flow_builder_screens import answer, drag, home, page, steps  # noqa: F401

from slime_automation.engine.flow_builder import describe_step


def choose_target(page, name):  # noqa: F811
    index = page.target_select.findText(name)
    assert index >= 0
    page.target_select.setCurrentIndex(index)
    page.target_select.activated.emit(index)


def key(page, name):  # noqa: F811
    return next(b.key for b in page.screen_buttons if b.name == name)


def names(page):  # noqa: F811
    return [page.target_select.itemText(i) for i in range(page.target_select.count())]


def test_action_list_shows_only_the_fields_it_needs(page):  # noqa: F811
    shown = {}
    for index in range(page.action.count()):
        page.action.setCurrentIndex(index)
        shown[page.action.currentText()] = tuple(
            not widget.isHidden()
            for widget in (
                page.target_select,
                page.wait_seconds,
                page.condition_box,
                page.advanced_button,
                page.flow_choice,
                page.repeat_box,
                page.key_choice,
            )
        )
    assert shown == {
        "Find & Tap": (True, False, False, True, False, False, False),
        "Tap Position": (True, False, False, True, False, False, False),
        "Tap Center": (False, False, False, False, False, False, False),
        "Press Key": (False, False, False, False, False, False, True),
        "Wait for Image": (True, False, False, True, False, False, False),
        "Wait": (False, True, False, False, False, False, False),
        "Condition": (True, False, True, True, False, False, False),
        "Repeat": (False, False, False, False, False, True, False),
        "Run Flow": (False, False, False, False, True, False, False),
    }


def test_wait_is_added_like_any_other_step(page):  # noqa: F811
    page.new_flow("daily", "Daily")
    page.set_action("wait")
    page.wait_seconds.setValue(2.5)
    page.add_step()
    assert page.save(), page.status.text()
    assert [(s.action, s.seconds) for s in steps(page)] == [("wait", 2.5)]


def test_steps_can_change_to_and_from_wait(page):  # noqa: F811
    home(page)
    page.new_flow("daily", "Daily")
    page.set_action("wait")
    page.add_step()
    page.set_action("tap_image")
    choose_target(page, "Daily")
    page.update_step()
    assert page.draft.items[0].refs["target"] == key(page, "Daily")
    page.set_action("wait")
    page.update_step()
    assert page.save(), page.status.text()
    assert [s.action for s in steps(page)] == ["wait"]


def test_wait_does_not_change_to_a_tap_without_a_target(page):  # noqa: F811
    home(page)
    page.new_flow("daily", "Daily")
    page.set_action("wait")
    page.add_step()
    page.set_action("tap_image")
    page.update_step()
    assert page.draft.items[0].kind == "wait"


@pytest.mark.parametrize("source", ["click", "box"])
def test_choosing_an_area_after_a_wait_makes_a_tap(page, source):  # noqa: F811
    home(page)
    page.new_flow("daily", "Daily")
    page.set_action("wait")
    page.add_step()
    if source == "click":
        page._clicked(120, 115)
    else:
        drag(page, (100, 100, 40, 30), "target")
    assert page.action.currentData() == "tap_image"


@pytest.mark.parametrize(
    "action", ["tap_image", "tap_point", "wait_image", "condition"]
)
def test_target_list_matches_clicking_the_image(page, action):  # noqa: F811
    home(page)
    page.new_flow("daily", "Daily")
    page.set_action(action)
    assert names(page) == ["Daily", "Shop"]
    choose_target(page, "Shop")
    page.add_step()
    page.set_action(action)
    page._clicked(430, 320)
    assert page.target_select.currentText() == "Shop"
    page.add_step()
    first, second = page.draft.items
    second.number = first.number
    assert first == second


def test_target_list_names_what_the_selected_step_uses(page):  # noqa: F811
    home(page)
    page.new_flow("daily", "Daily")
    choose_target(page, "Shop")
    page.add_step()
    assert page.target_select.currentIndex() == -1
    assert "Home › Shop" in page.target_select.placeholderText()
    page.add_step()  # nothing was chosen for a new step
    assert len(page.draft.items) == 1
    drag(page, (100, 100, 40, 30), "target")
    assert "drawn" in page.target_select.placeholderText().casefold()


def test_target_list_follows_buttons_and_screens(page):  # noqa: F811
    home(page)
    answer(page, "Extra")
    drag(page, (700, 300, 60, 40))
    assert page.target_select.currentText() == "Extra"
    page._delete_button()
    assert names(page) == ["Daily", "Shop"]
    page.select_screen(None)
    page.new_image = True
    page.select_screen(None)
    assert names(page) == []


def test_branch_steps_appear_under_the_condition(page):  # noqa: F811
    home(page)
    page.new_flow("daily", "Daily")
    page.set_action("condition")
    choose_target(page, "Daily")
    shop = key(page, "Shop")
    page.cond_then = [
        {"id": "a", "action": "wait_for", "template": shop},
        {
            "id": "b",
            "name": "Open shop",
            "action": "tap_template",
            "template": shop,
            "expected_state": shop,
        },
    ]
    page.add_step()
    text = page.step_list.item(0).text()
    assert [line.strip() for line in text.splitlines()] == [
        "01 · If Home › Daily",
        "Then",
        "Wait for Home › Shop",
        "Open shop (Tap Home › Shop)",
        "Else",
        "No steps",
    ]
    labels = []
    page.confirm_delete = lambda label: labels.append(label)
    page._confirm_delete_step()
    assert labels == ["01 · If Home › Daily"]
    page.set_action("wait")
    page.add_step()
    page.move_step(1, -1)
    assert [item.kind for item in page.draft.items] == ["wait", "condition"]
    assert page.step_list.count() == 2


@pytest.mark.parametrize(
    ("step", "expected"),
    [
        ({"action": "tap", "x": 3, "y": 4}, "Tap at 3, 4"),
        ({"action": "wait", "seconds": 1.0}, "Wait 1 s"),
        ({"action": "loop", "count": 3, "steps": [{}, {}]}, "Repeat 3 × 2 step(s)"),
        ({"action": "run_workflow", "workflow": "daily"}, "Run daily"),
        (
            {"action": "condition", "template": "t", "then": [{}], "otherwise": []},
            "If t · Then 1 / Else 0",
        ),
        ({"action": "stop"}, "Stop"),
        ({"action": "swipe"}, "Swipe"),
    ],
)
def test_describe_step(step, expected):
    assert describe_step(step, {}) == expected

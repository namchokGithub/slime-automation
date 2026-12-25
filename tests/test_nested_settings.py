"""Steps inside Then, Else, and Repeat are changed like main steps."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from builder_steps import add_wait, type_name
from test_flow_builder_screens import answer, home, page, steps  # noqa: F401

from slime_automation.engine.flow_builder import (
    describe_step,
    nested_data,
    nested_visual,
)
from slime_automation.engine.models import Workflow

INNER = {"id": "z", "action": "wait", "seconds": 1.0}
TAP = {"id": "a", "action": "tap_template", "template": "b1", "expected_state": "b1"}
SHOWN = [
    TAP,
    {**TAP, "expected_state": "home", "expected_next": "shop", "timeout": 5.0},
    {**TAP, "roi": [1, 2, 30, 40], "threshold": 0.9, "name": "Open", "enabled": False},
    {"id": "a", "action": "tap", "x": 0, "y": 7, "expected_state": "home"},
    {"id": "a", "action": "tap_center"},
    {"id": "a", "action": "press_key", "key": "BACK"},
    {"id": "a", "action": "wait_for", "template": "b1", "timeout": 9.0},
    {"id": "a", "action": "wait", "seconds": 2.5},
    {
        "id": "a",
        "action": "condition",
        "template": "b1",
        "timeout": 5.0,
        "then": [INNER],
        "otherwise": [],
    },
    {"id": "a", "action": "loop", "count": 3, "steps": [INNER]},
    {"id": "a", "action": "run_workflow", "workflow": "other"},
]


@pytest.mark.parametrize("step", SHOWN, ids=lambda step: step["action"])
def test_settings_keep_every_field_of_a_nested_step(step):
    assert nested_data(nested_visual(step), step) == step
    flow = Workflow.model_validate({"id": "f", "name": "F", "steps": [step]})
    (saved,) = flow.model_dump(mode="json")["steps"]  # with the empty fields
    assert nested_data(nested_visual(saved), saved) == saved


@pytest.mark.parametrize(
    "step",
    [
        {"id": "a", "action": "stop"},
        {"id": "a", "action": "detect", "template": "b1"},
        {"id": "a", "action": "wait_for", "template": "b1", "retry_limit": 2},
    ],
)
def test_other_steps_need_the_form(step):
    assert nested_visual(step) is None


@pytest.mark.parametrize(
    "step",
    [
        {"id": "a", "action": "tap_template"},
        {"id": "a", "action": "tap_template", "expected_state": ""},
        {**TAP, "expected_state": "", "expected_next": ""},
        {"id": "a", "action": "tap"},
        {"id": "a", "action": "tap", "x": 1, "y": 2, "expected_state": ""},
        {"id": "a", "action": "run_workflow"},
    ],
)
def test_an_unfinished_step_keeps_what_is_missing(step):
    assert nested_data(nested_visual(step), step) == step
    assert "None" not in describe_step(step, {})


# ----- Build Flow -----------------------------------------------------------------

THEN = (0, "then_steps")


@pytest.fixture
def branch(page):  # noqa: F811
    """A flow with one condition, and its Then heading selected."""
    home(page)
    page.new_flow("daily", "Daily")
    page.add_step("condition")
    page._clicked(120, 115)
    page.step_list.select(THEN)
    return page


def inside(page):  # noqa: F811
    return page.draft.items[0].then_steps


def test_a_nested_tap_is_made_on_the_image(branch):
    branch.add_step("tap_image")
    assert branch.step_list.path() == (*THEN, 0)
    assert "⚠ Choose a Target" in branch.step_list.currentItem().text(0)
    assert not branch.problem_label.isHidden()
    branch._clicked(430, 320)
    (step,) = inside(branch)
    button = branch.screen_buttons[1]
    assert step["template"] == button.ref and step["roi"]
    assert "⚠" not in branch.step_list.currentItem().text(0)
    assert branch.target_select.currentData() == button.ref
    assert branch.save(), branch.status.text()
    (saved,) = steps(branch)[0].then
    assert saved.template == button.ref


def test_a_button_clicked_before_the_step_is_used_by_it(branch):
    branch._clicked(430, 320)
    branch.add_step("tap_point")
    (step,) = inside(branch)
    assert "x" in step and step["expected_state"]
    assert branch.problem_label.isHidden()


def test_drawing_makes_a_button_for_the_nested_step(branch):
    branch.add_step("wait_image")
    answer(branch, "Gift")
    branch._dragged((300, 200, 60, 40))
    gift = next(b for b in branch.screen_buttons if b.name == "Gift")
    assert inside(branch)[0]["template"] == gift.ref
    branch.set_action("tap_image")
    assert inside(branch)[0]["template"] == gift.ref  # the target is kept
    branch.has_next.click()
    assert inside(branch)[0]["expected_next"] == ""
    assert not branch.save()
    answer(branch, "Shop page")
    branch._dragged((200, 200, 60, 40))  # for the next screen, which was missing
    page_button = next(b for b in branch.screen_buttons if b.name == "Shop page")
    assert inside(branch)[0]["expected_next"] == page_button.ref
    assert inside(branch)[0]["template"] == gift.ref
    assert not branch.pending_images
    assert branch.save(), branch.status.text()


def test_typing_a_name_is_one_undo_and_keeps_the_field(branch):
    add_wait(branch, 2)
    for text in ("O", "Op", "Open "):
        type_name(branch, text)
    assert branch.step_name.text() == "Open "
    assert inside(branch)[0]["name"] == "Open "
    assert "Open" in branch.step_list.currentItem().text(0)
    branch.undo()
    assert not inside(branch)[0].get("name")
    assert branch.step_list.path() == (*THEN, 0)


def test_a_nested_tap_does_not_offer_a_wait_that_it_does_not_do(branch):
    branch._clicked(430, 320)
    branch.add_step("tap_image")
    assert branch.step_timeout.isHidden()
    assert not branch.nested_tap_hint.isHidden()
    assert branch.role_buttons["target"].isHidden()
    branch.has_next.click()
    assert not branch.step_timeout.isHidden()
    assert branch.step_timeout_label.text() == "Wait for next screen"
    branch.step_list.setCurrentRow(0)
    assert branch.nested_tap_hint.isHidden() and branch.form_button.isHidden()
    assert not branch.role_buttons["target"].isHidden()


def test_an_unfinished_nested_step_stops_save_and_test(branch):
    branch.add_step("repeat")
    branch.step_list.setCurrentRow(0)
    assert not branch.save()
    assert branch.step_list.path() == (*THEN, 0)
    assert "inside step 01" in branch.status.text()
    branch.test_step(0)
    assert "at least one step" in branch.status.text()
    branch.test_step(0, ("then_steps", 0))
    assert "at least one step" in branch.status.text()
    branch.step_list.select((*THEN, 0, "steps"))
    add_wait(branch, 3)  # two levels down
    assert inside(branch)[0]["steps"][0]["seconds"] == 3
    assert branch.save(), branch.status.text()


def test_steps_that_the_settings_cannot_show_keep_the_form(branch):
    special = [
        {"id": "a", "action": "stop"},
        {"id": "b", "action": "wait", "seconds": 0.001},
    ]
    branch._edit_steps = lambda *_: special
    branch.step_list.setCurrentRow(0)
    branch.edit_then_button.click()
    for at in range(2):
        branch.step_list.select((*THEN, at))
        assert branch.inspector.isHidden()
        assert not branch.nested_edit_button.isHidden()
    assert inside(branch) == special


def test_opening_and_selecting_does_not_change_the_flow(branch):
    branch._clicked(430, 320)
    branch.add_step("tap_image")
    add_wait(branch, 2)
    assert branch.save()
    before = branch.entry_path.read_bytes()
    branch.open_flow(branch.entry_path)
    for at in range(2):
        branch.step_list.select((*THEN, at))
    assert not branch.dirty
    assert branch.save() and branch.entry_path.read_bytes() == before

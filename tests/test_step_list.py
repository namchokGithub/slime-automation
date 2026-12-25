"""The step list: rows inside a step, dragging, disabling, and the running step."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from builder_steps import add_wait, row_texts
from PySide6.QtCore import QMimeData, QPointF, Qt
from PySide6.QtGui import QDropEvent
from test_flow_builder_run import add_steps, finish, setup  # noqa: F401
from test_flow_builder_screens import answer, home, page, steps  # noqa: F401

from slime_automation.engine.runner import StepProgress
from slime_automation.ui.dialogs.step_editor import StepEditor


def pause(identifier, seconds):
    return {"id": identifier, "action": "wait", "seconds": float(seconds)}


def fill(page, button, steps):  # noqa: F811
    page._edit_steps = lambda _title, _current: steps
    button.click()


def form(page, *results):  # noqa: F811
    """Answer the nested step form; returns the steps that it was opened with."""
    opened, answers = [], list(results)

    def ask(step, _title):
        opened.append(step)
        result = answers.pop(0)
        return result and {**step, **result}

    page._ask_nested_step = ask
    return opened


@pytest.fixture
def nested(page):  # noqa: F811
    """Wait, a condition with two Then steps, a loop with a loop inside, and Wait."""
    home(page)
    page.confirm_delete = lambda _label: True
    page.new_flow("daily", "Daily")
    add_wait(page, 1)
    page.add_step("condition")
    page._clicked(120, 115)
    fill(page, page.edit_then_button, [pause("a", 2), pause("b", 3)])
    page.add_step("repeat")
    inner = {"id": "d", "action": "loop", "count": 2, "steps": [pause("e", 5)]}
    fill(page, page.repeat_button, [pause("c", 4), inner])
    add_wait(page, 6)
    return page


THEN, LOOP = (1, "then_steps"), (2, "repeat_steps")


def seconds(page, path):  # noqa: F811
    return [step.get("seconds") for step in page._branch((*path, 0))]


# ----- nested rows ----------------------------------------------------------------


def test_steps_inside_a_step_have_their_own_rows(nested):
    assert row_texts(nested.step_list.item(1))[1:] == [
        "Then",
        "Wait 2 s",
        "Wait 3 s",
        "Else · no steps",
    ]
    assert row_texts(nested.step_list.item(2))[1:] == [
        "Wait 4 s",
        "Repeat 2 × 1 step(s)",
        "Wait 5 s",
    ]
    nested.step_list.select((*LOOP, 1, "steps", 0))
    assert nested.step_list.currentItem().text(0) == "Wait 5 s"


def test_a_nested_row_does_not_change_the_step_around_it(nested):
    before = nested.draft.items[1]
    nested.step_list.select((*THEN, 0))
    assert nested.inspector.isHidden()
    assert not nested.nested_edit_button.isHidden()
    assert nested.nested_add_button.isHidden()
    nested._clicked(430, 320)  # another Button on the image
    nested.wait_seconds.setValue(9)
    assert nested.draft.items[1] is before
    nested.step_list.setCurrentRow(1)
    assert not nested.inspector.isHidden()


def test_nested_steps_are_added_edited_and_undone(nested):
    nested.step_list.select((*THEN, 0))
    opened = form(nested, {"seconds": 7.0}, {"seconds": 8.0}, {"seconds": 9.0}, None)
    nested.add_step("wait")  # after the selected one
    assert seconds(nested, THEN) == [2, 7, 3]
    assert nested.step_list.path() == (*THEN, 1)
    nested.insert_actions[0].menu().actions()[5].trigger()  # Insert before, Wait
    assert seconds(nested, THEN) == [2, 8, 7, 3]
    nested._edit_nested()
    assert seconds(nested, THEN) == [2, 9, 7, 3]
    nested._edit_nested()  # cancelled
    assert seconds(nested, THEN) == [2, 9, 7, 3]
    assert opened[0]["action"] == "wait" and opened[0]["id"] != opened[1]["id"]
    for _ in range(3):
        nested.undo()
    assert seconds(nested, THEN) == [2, 3]
    assert nested.save(), nested.status.text()


def test_the_form_opens_for_the_chosen_action(nested, monkeypatch):
    def accept(form):
        assert form.action.currentText() == "wait"
        form.seconds.setValue(7)
        form.validate_and_accept()
        return form.result()

    monkeypatch.setattr(StepEditor, "exec", accept)
    nested.step_list.select((*THEN, 1))
    nested.add_step("wait")
    assert seconds(nested, THEN) == [2, 3, 7]
    assert nested.save(), nested.status.text()


def test_a_heading_adds_to_the_end_of_its_branch(nested):
    form(nested, {"seconds": 7.0}, {"seconds": 8.0})
    nested.step_list.select((1, "else_steps"))
    assert not nested.nested_add_button.isHidden()
    assert not nested.delete_action.isEnabled()
    nested.add_step("wait")
    assert seconds(nested, (1, "else_steps")) == [7]
    nested.step_list.select(THEN)
    nested.add_step("wait")
    assert seconds(nested, THEN) == [2, 3, 8]
    nested._confirm_delete_step()
    nested.step_list.select(THEN)
    nested._confirm_delete_step()  # a heading cannot be deleted
    assert seconds(nested, THEN) == [2, 3]
    assert len(nested.draft.items) == 4


def test_nested_steps_move_only_inside_their_branch(nested):
    nested.step_list.select((*THEN, 0))
    assert not nested.up_action.isEnabled() and nested.down_action.isEnabled()
    nested.down_action.trigger()
    assert seconds(nested, THEN) == [3, 2]
    assert nested.step_list.path() == (*THEN, 1)
    assert not nested.down_action.isEnabled()
    nested._move_selected(1)
    assert seconds(nested, THEN) == [3, 2]


def test_a_nested_copy_gets_new_ids(nested):
    nested.step_list.select((*LOOP, 1))
    nested.duplicate_action.trigger()
    assert nested.step_list.path() == (*LOOP, 2)
    assert nested.save(), nested.status.text()  # refuses IDs that are used twice
    assert len(steps(nested)[2].steps) == 3


def test_deleting_selects_the_next_nested_step(nested):
    nested.step_list.select((*THEN, 0))
    nested.delete_action.trigger()
    assert nested.step_list.currentItem().text(0) == "Wait 3 s"
    nested.delete_action.trigger()
    assert nested.step_list.currentItem().text(0) == "Then · no steps"
    assert len(nested.draft.items) == 4


# ----- dragging -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("source", "over", "part", "result"),
    [
        (0, 1, 0.9, [1, 0, 2, 3]),  # over the rows inside the condition
        (0, 1, 0.1, [0, 1, 2, 3]),
        (3, 0, 0.1, [3, 0, 1, 2]),
        (1, 3, 0.9, [0, 2, 3, 1]),
    ],
)
def test_a_main_step_is_dropped_between_main_steps(
    nested, monkeypatch, source, over, part, result
):
    view = nested.step_list
    nested.resize(1180, 1400)
    nested.show()
    before = list(nested.draft.items)
    view.setCurrentRow(source)
    block = view._block(over)
    event = QDropEvent(
        QPointF(40, block.top() + block.height() * part),
        Qt.DropAction.MoveAction,
        QMimeData(),
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    monkeypatch.setattr(QDropEvent, "source", lambda _self: view)
    view.dropEvent(event)
    assert [before.index(item) for item in nested.draft.items] == result
    assert nested.draft.items[view.currentRow()] is before[source]
    if result != [0, 1, 2, 3]:
        nested.undo()
    assert nested.draft.items == before


def test_only_main_steps_can_be_dragged(nested):
    view = nested.step_list
    drag = Qt.ItemFlag.ItemIsDragEnabled
    assert view.item(1).flags() & drag
    assert not view.find((*THEN, 0)).flags() & drag


# ----- disabling ------------------------------------------------------------------


def test_disabled_steps_are_kept_and_shown(nested):
    nested.step_list.setCurrentRow(0)
    nested.enable_action.trigger()
    assert nested.enable_action.text() == "Enable"
    assert "Disabled" in nested.step_list.item(0).text(0)
    nested.step_list.select((*THEN, 1))
    nested.enable_action.trigger()
    assert "Disabled" in nested.step_list.currentItem().text(0)
    assert nested.save(), nested.status.text()
    saved = steps(nested)
    assert [s.enabled for s in saved] == [False, True, True, True]
    assert [s.enabled for s in saved[1].then] == [True, False]
    nested.open_flow(nested.entry_path)
    assert "Disabled" in nested.step_list.item(0).text(0)
    nested.step_list.setCurrentRow(0)
    nested.enable_action.trigger()
    nested.step_list.select((*THEN, 1))
    nested.enable_action.trigger()
    assert nested.save()
    assert "enabled" not in nested.entry_path.read_text(encoding="utf-8")


def test_a_run_skips_a_disabled_step_but_test_step_runs_it(setup):  # noqa: F811
    app, page, adapter, _ = setup  # noqa: F811
    add_steps(page, 2)
    page.step_list.setCurrentRow(0)
    page.toggle_step()
    page.run_flow()
    finish(app, page)
    assert page.last_outcome == "completed" and len(adapter.taps) == 1
    page.test_step(0)
    finish(app, page)
    assert page.last_outcome == "completed" and len(adapter.taps) == 2


def test_test_step_runs_only_the_selected_nested_step(setup):  # noqa: F811
    app, page, adapter, _ = setup  # noqa: F811
    page.dirty = False
    page.new_flow("daily", "Daily")
    page.add_step("repeat")
    center = {"id": "a", "action": "tap_center"}
    fill(page, page.repeat_button, [center, pause("b", 0.01)])
    page.step_list.select((0, "repeat_steps", 0))
    page.test_button.click()
    finish(app, page)
    assert page.last_outcome == "completed" and len(adapter.taps) == 1


# ----- the running step -----------------------------------------------------------


def test_the_running_step_is_marked(setup, monkeypatch):  # noqa: F811
    app, page, _, _ = setup  # noqa: F811
    add_steps(page, 1)  # two engine steps
    page.add_step("repeat")
    fill(page, page.repeat_button, [pause("a", 0.01), pause("b", 0.01)])
    seen = []
    mark = page._mark_running
    monkeypatch.setattr(
        page,
        "_mark_running",
        lambda progress: (mark(progress), seen.append(page.step_list.running_path())),
    )
    page.run_flow()
    finish(app, page)
    loop = (1, "repeat_steps")
    once = [(*loop, 0), (*loop, 1)]
    assert seen == [(0,), (0,), (1,), *once, *once]
    assert page.step_list.running_path() == ()


def test_a_called_flow_marks_the_step_that_runs_it(nested):
    from slime_automation.engine.models import RunWorkflow, Wait

    call = RunWorkflow(id="b", action="run_workflow", workflow="other")
    inside = Wait(id="a", action="wait", seconds=1)  # also an ID in the open flow
    nested.run_owners = [0, 1, 2, 3]
    nested._mark_running(StepProgress(1, inside, ((call, 0),)))
    assert nested.step_list.running_path() == (*THEN, 1)


def test_a_run_of_another_flow_marks_nothing(setup):  # noqa: F811
    app, page, _, _ = setup  # noqa: F811
    page.dirty = False
    page.new_flow("other", "Other")
    add_wait(page, 0.01)
    assert page.save()
    other = page.entry_path
    page.new_flow("daily", "Daily")
    add_wait(page, 0.01)
    page.run_saved_flow(other, page.status)
    assert page.run_owners == []
    finish(app, page)
    assert page.last_outcome == "completed"

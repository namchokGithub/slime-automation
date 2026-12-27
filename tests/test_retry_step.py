"""Retry: run steps again until an image appears, up to a number of tries."""

import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from builder_steps import add_wait, row_texts
from test_flow_builder_screens import answer, home, page, steps  # noqa: F401
from test_workflow_runner import FakeDevice, make_workflow

from slime_automation.engine.dryrun import DryRunError, prepare_dry_run
from slime_automation.engine.flow_builder import (
    from_workflow,
    nested_data,
    nested_visual,
    to_workflow_data,
)
from slime_automation.engine.models import Workflow
from slime_automation.engine.runner import (
    WorkflowError,
    WorkflowRunner,
    WorkflowStopped,
)
from slime_automation.ui.dialogs.step_editor import StepEditor

TAP = {
    "id": "go",
    "action": "tap_template",
    "template": "button",
    "expected_state": "button",
}


class Game(FakeDevice):
    """`goal` appears after a number of taps."""

    def __init__(self, taps_needed=None, *, connected=True):
        super().__init__()
        self.taps_needed = taps_needed

    def detect(self, serial, template, threshold, roi=None):
        if template == "goal":
            needed = self.taps_needed
            return (1, 1) if needed is not None and len(self.actions) >= needed else None
        return super().detect(serial, template, threshold, roi)


def retry(**extra):
    return {
        "id": "s01_retry",
        "action": "retry",
        "template": "goal",
        "count": 3,
        "steps": [TAP],
        **extra,
    }


def run(device, *flow_steps, dry_run=False, on_step=None, **flow):
    seen = []
    runner = WorkflowRunner(
        device,
        poll_interval=0.01,
        on_progress=seen.append,
        on_step=on_step and (lambda *_: on_step(runner)),
    )
    runner.run(make_workflow(list(flow_steps), **flow), "dev1", dry_run=dry_run)
    return seen


def test_it_ends_as_soon_as_the_image_appears():
    device = Game(taps_needed=2)
    after = {"id": "after", "action": "wait", "seconds": 0.001}
    seen = run(device, retry(), after)
    assert len(device.actions) == 2
    assert seen[-1].step.id == "after"
    tries = [p.within[-1][1] for p in seen if p.step.id == "go"]
    assert tries == [1, 2]


def test_nothing_runs_when_the_image_is_already_there():
    device = Game(taps_needed=0)
    run(device, retry())
    assert device.actions == []


def test_the_run_stops_after_the_last_try():
    device = Game()
    with pytest.raises(WorkflowError, match="goal did not appear after 3 tries"):
        run(device, retry())
    assert len(device.actions) == 3


def test_it_can_continue_after_the_last_try():
    device = Game()
    after = {**TAP, "id": "after"}
    run(device, retry(on_failure="continue"), after)
    assert len(device.actions) == 4


@pytest.mark.parametrize(
    "inner",
    [
        {**TAP, "template": "gone", "expected_state": "gone"},
        {**TAP, "expected_state": "gone"},
        {"id": "go", "action": "detect", "template": "gone"},
        {"id": "go", "action": "wait_for", "template": "gone", "timeout": 0.02},
        {**TAP, "expected_next": "gone", "timeout": 0.02},
    ],
    ids=["target", "screen", "detect", "wait_for", "next"],
)
def test_an_image_that_an_inner_step_misses_is_a_failed_try(inner):
    device = Game()
    seen = run(device, retry(steps=[inner], on_failure="continue"))
    assert [p.within[-1][1] for p in seen if p.step.id == "go"] == [1, 2, 3]
    with pytest.raises(WorkflowError, match="after 3 tries"):
        run(device, retry(steps=[inner]))


def test_the_image_is_waited_for_after_each_try():
    class Slow(Game):
        def tap(self, *args):
            super().tap(*args)
            self.tapped = time.monotonic()

        def detect(self, serial, template, threshold, roi=None):
            if template == "goal":
                late = self.actions and time.monotonic() - self.tapped > 0.05
                return (1, 1) if late else None
            return super().detect(serial, template, threshold, roi)

    device = Slow()
    run(device, retry(timeout=5.0))
    assert len(device.actions) == 1


def test_other_problems_still_stop_the_run():
    device = Game()
    with pytest.raises(WorkflowError, match="Maximum step limit"):
        run(device, retry(count=50, on_failure="continue"), max_steps=5)
    missing = {"id": "go", "action": "wait_for", "template": "gone", "timeout": 30.0}
    with pytest.raises(WorkflowError, match="timed out"):
        run(Game(), retry(steps=[missing], on_failure="continue"), timeout=0.1)
    with pytest.raises(WorkflowStopped):
        run(Game(), retry(on_failure="continue"), on_step=lambda r: r.stop())
    with pytest.raises(WorkflowStopped):
        run(Game(), retry(steps=[{"id": "x", "action": "stop"}]))

    class Unplugged(Game):
        def tap(self, *args):
            super().tap(*args)
            self.connected = False

    device = Unplugged()
    with pytest.raises(WorkflowError, match="disconnected"):
        run(device, retry(on_failure="continue"))
    assert len(device.actions) == 1


def test_a_failed_retry_inside_a_retry_is_a_failed_try():
    device = Game()
    inner = retry(id="inner", count=2)
    run(device, retry(steps=[inner], on_failure="continue"))
    assert len(device.actions) == 6


def test_a_dry_run_does_one_try_and_sends_nothing():
    device = Game()
    seen = run(device, retry(timeout=30.0), dry_run=True)
    assert device.actions == []
    assert [p.step.id for p in seen] == ["s01_retry", "go"]


def test_its_image_and_inner_steps_are_checked_before_a_run():
    with pytest.raises(DryRunError, match="button"):
        prepare_dry_run(make_workflow([retry()]), {}, [])
    goal_only = retry(steps=[{"id": "w", "action": "wait", "seconds": 1.0}])
    with pytest.raises(DryRunError, match="goal"):
        prepare_dry_run(make_workflow([goal_only]), {}, [])
    call = {"id": "c", "action": "run_workflow", "workflow": "none"}
    with pytest.raises(DryRunError, match="none"):
        prepare_dry_run(make_workflow([retry(steps=[call])]), {}, [])
    with pytest.raises(ValueError, match="Duplicate step id"):
        make_workflow([retry(), {**TAP}])


@pytest.mark.parametrize(
    "extra", [{}, {"timeout": 5.0, "roi": [1, 2, 3, 4], "on_failure": "continue"}]
)
def test_round_trips(extra):
    flow = make_workflow([retry(name="Start", threshold=0.9, enabled=False, **extra)])
    draft = from_workflow(flow)
    assert draft.items[0].kind == "retry"
    assert Workflow.model_validate(to_workflow_data(draft)).steps == flow.steps
    (saved,) = flow.model_dump(mode="json")["steps"]
    assert nested_data(nested_visual(saved), saved) == saved
    assert nested_data(nested_visual(retry(**extra)), retry(**extra)) == retry(**extra)
    editor_step = {"name": "", "threshold": 0.8, "timeout": 0, **retry(**extra)}
    assert StepEditor(editor_step).build_step() == {
        "on_failure": "stop",
        **editor_step,
    }


@pytest.fixture(autouse=True)
def app():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


# ----- Build Flow -----------------------------------------------------------------


def add_retry(page):  # noqa: F811
    home(page)
    page.new_flow("daily", "Daily")
    page.add_step("retry")


def test_a_retry_is_made_on_the_image(page):  # noqa: F811
    add_retry(page)
    assert "Until" in page.problem_label.text()
    page._clicked(120, 115)
    assert "at least one step" in page.problem_label.text()
    assert not page.save()
    page.step_list.select((0, "repeat_steps"))
    page._clicked(430, 320)
    page.add_step("tap_image")
    assert page.save(), page.status.text()
    (step,) = steps(page)
    daily, shop = page.library.buttons(page.screen.id)
    assert (step.id, step.template, step.count) == ("s01_retry", daily.key, 3)
    assert (step.timeout, step.on_failure) == (5, "stop")
    assert step.steps[0].template == shop.key
    assert row_texts(page.step_list.item(0)) == [
        "01 · Retry until Home › Daily (max 3)",
        "Tap Home › Shop",
    ]


def test_its_settings_are_shown_and_saved(page):  # noqa: F811
    add_retry(page)
    page._clicked(120, 115)
    assert page.target_label.text() == "Until"
    assert page.count_label.text() == "Tries"
    assert page.step_timeout.isHidden() and page.condition_box.isHidden()
    page.repeat_count.setValue(7)
    page.retry_wait.setValue(9)
    page.retry_failure.setCurrentIndex(1)
    page.step_list.select((0, "repeat_steps"))
    add_wait(page, 1)
    assert page.save(), page.status.text()
    page.open_flow(page.entry_path)
    page.step_list.setCurrentRow(0)
    assert page.repeat_count.value() == 7 and page.retry_wait.value() == 9
    assert page.retry_failure.currentText().startswith("Continue")
    assert not page.dirty


def test_repeat_and_retry_keep_the_steps_inside(page):  # noqa: F811
    home(page)
    page.new_flow("daily", "Daily")
    page.add_step("repeat")
    assert page.count_label.text() == "Number of times"
    assert page.retry_wait.isHidden()
    page.step_list.select((0, "repeat_steps"))
    add_wait(page, 1)
    page.step_list.setCurrentRow(0)
    page.set_action("retry")
    assert page.repeat_count.value() == 3 and len(page.draft.items[0].repeat_steps) == 1
    page.set_action("repeat")
    assert len(page.draft.items[0].repeat_steps) == 1
    page.set_action("condition")
    assert not page.draft.items[0].repeat_steps


def test_a_retry_inside_a_condition(page):  # noqa: F811
    home(page)
    page.new_flow("daily", "Daily")
    page.add_step("condition")
    page._clicked(120, 115)
    page.step_list.select((0, "then_steps"))
    page.add_step("retry")
    page._clicked(430, 320)
    page.retry_wait.setValue(2)
    page.retry_failure.setCurrentIndex(1)
    page.step_list.select((0, "then_steps", 0, "steps"))
    add_wait(page, 1)
    assert page.save(), page.status.text()
    (inner,) = steps(page)[0].then
    assert (inner.count, inner.timeout, inner.on_failure) == (3, 2, "continue")


def test_the_form_suggests_values_for_a_new_retry():
    editor = StepEditor()
    editor.action.setCurrentText("retry")
    assert (editor.timeout.value(), editor.count.value()) == (5, 3)
    assert not editor.failure.isHidden()
    editor.action.setCurrentText("loop")
    assert editor.count.value() == 1 and editor.failure.isHidden()

"""A condition waits for its image before it takes the Else branch."""

import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from test_flow_builder_screens import home, page, steps  # noqa: F401
from test_workflow_runner import FakeDevice, make_workflow

from slime_automation.engine.flow_builder import from_workflow, to_workflow_data
from slime_automation.engine.models import Workflow
from slime_automation.engine.runner import (
    WorkflowError,
    WorkflowRunner,
    WorkflowStopped,
)
from slime_automation.ui.dialogs.step_editor import StepEditor


class SlowScreen(FakeDevice):
    """The image appears at the given check."""

    def __init__(self, appears_at=None):
        super().__init__()
        self.appears_at, self.checks = appears_at, 0

    def detect(self, serial, template, threshold, roi=None):
        self.checks += 1
        found = self.appears_at is not None and self.checks >= self.appears_at
        return (1, 1) if found else None


def pause(identifier):
    return {"id": identifier, "action": "wait", "seconds": 0.001}


def condition(**extra):
    return {
        "id": "s01_cond",
        "action": "condition",
        "template": "home",
        "then": [pause("then")],
        "otherwise": [pause("else")],
        **extra,
    }


def run(device, step, on_step=lambda *_: None, **flow):
    started = []

    def note(step_id, *_):
        started.append(step_id)
        on_step(runner)

    runner = WorkflowRunner(device, poll_interval=0.01, on_step=note)
    began = time.monotonic()
    try:
        runner.run(make_workflow([step], **flow), "dev1", dry_run=False)
    finally:
        device.seconds = time.monotonic() - began
    return started[1:]


def test_then_starts_as_soon_as_the_image_appears():
    device = SlowScreen(appears_at=4)
    assert run(device, condition(timeout=30.0)) == ["then"]
    assert device.checks == 4 and device.seconds < 5


def test_else_starts_when_the_time_ends():
    device = SlowScreen()
    assert run(device, condition(timeout=0.1)) == ["else"]
    assert device.checks > 2 and device.seconds >= 0.1


def test_without_a_time_the_screen_is_checked_once():
    device = SlowScreen(appears_at=2)
    assert run(device, condition()) == ["else"]
    assert device.checks == 1


def test_the_wait_ends_with_the_flow_limit_and_with_stop():
    with pytest.raises(WorkflowError, match="timed out"):
        run(SlowScreen(), condition(timeout=30.0), timeout=0.1)
    with pytest.raises(WorkflowStopped):
        run(SlowScreen(), condition(timeout=30.0), lambda runner: runner.stop())


def test_the_time_is_saved_only_when_it_is_set():
    flow = make_workflow([condition()])
    assert '"timeout":0' not in flow.steps[0].model_dump_json()
    assert "timeout" not in flow.steps[0].model_dump()  # older versions refuse it
    off = make_workflow([condition(timeout=5.0, enabled=False)])
    assert off.steps[0].model_dump()["timeout"] == 5
    assert off.steps[0].model_dump()["enabled"] is False
    for workflow in (flow, off):
        data = to_workflow_data(from_workflow(workflow))
        assert Workflow.model_validate(data).steps == workflow.steps


# ----- Build Flow -----------------------------------------------------------------


def test_a_new_condition_waits_and_the_time_can_be_changed(page):  # noqa: F811
    home(page)
    page.new_flow("daily", "Daily")
    page.add_step("condition")
    page._clicked(120, 115)
    assert page.condition_wait.value() == 5
    page.condition_wait.setValue(12)
    assert page.save(), page.status.text()
    assert steps(page)[0].timeout == 12
    page.condition_wait.setValue(0)
    assert page.condition_wait.text() == "Check once"
    assert page.save()
    page.open_flow(page.entry_path)
    page.step_list.setCurrentRow(0)
    assert page.condition_wait.value() == 0  # saved flows keep checking once
    page.set_action("wait_image")
    page.set_action("condition")
    assert page.condition_wait.value() == 5


# ----- the form for nested steps ---------------------------------------------------


def test_the_form_keeps_a_saved_condition_as_it_is(page):  # noqa: F811
    step = condition(name="", threshold=0.8)
    assert StepEditor(step).build_step() == step
    step["timeout"] = 7.0
    editor = StepEditor(step)
    assert editor.build_step() == step
    editor.timeout.setValue(0)
    assert "timeout" not in editor.build_step()


def test_the_form_suggests_a_time_for_the_chosen_action(page):  # noqa: F811
    editor = StepEditor()
    editor.action.setCurrentText("wait_for")
    usual = editor.timeout.value()
    editor.action.setCurrentText("condition")
    assert editor.timeout.value() == 5
    editor.action.setCurrentText("wait_for")
    assert editor.timeout.value() == usual
    editor.timeout.setValue(9)
    editor.action.setCurrentText("condition")
    assert editor.timeout.value() == 9  # typed by the user

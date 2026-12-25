"""A tap inside Then, Else, or Repeat waits for its target like a main tap."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from test_condition_wait import SlowScreen, run
from test_flow_builder_screens import page, steps  # noqa: F401
from test_nested_settings import TAP, branch, inside  # noqa: F401
from test_workflow_runner import make_workflow

from slime_automation.engine.flow_builder import (
    LockedStep,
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

POINT = {"id": "a", "action": "tap", "x": 3, "y": 4, "expected_state": "home"}
OTHER = {**TAP, "expected_state": "home"}  # its own screen check


def taps(device):
    return [call for call in device.actions if call[0] == "tap"]


@pytest.mark.parametrize("step", [TAP, OTHER, POINT], ids=["image", "check", "point"])
def test_the_tap_is_sent_once_when_the_target_appears(step):
    device = SlowScreen(appears_at=4)
    run(device, {**step, "wait_limit": 30.0})
    assert len(taps(device)) == 1
    assert device.checks >= 4 and device.seconds < 5


@pytest.mark.parametrize("step", [TAP, POINT], ids=["image", "point"])
def test_no_tap_is_sent_when_the_time_ends(step):
    device = SlowScreen()
    with pytest.raises(WorkflowError, match="not detected"):
        run(device, {**step, "wait_limit": 0.1})
    assert device.checks > 2 and device.seconds >= 0.1
    assert not taps(device)


def test_the_screen_check_alone_is_not_enough():
    class NoTarget(SlowScreen):
        def detect(self, serial, template, threshold, roi=None):
            self.checks += 1
            return (1, 1) if template == "home" else None

    device = NoTarget()
    with pytest.raises(WorkflowError, match="Template not detected: b1"):
        run(device, {**OTHER, "wait_limit": 0.1})
    assert device.checks > 2 and not taps(device)


def test_without_a_time_the_tap_checks_once():
    device = SlowScreen(appears_at=2)
    with pytest.raises(WorkflowError, match="not detected"):
        run(device, TAP)
    assert device.checks == 1 and not taps(device)


def test_the_wait_ends_with_the_flow_limit_and_with_stop():
    step = {**TAP, "wait_limit": 30.0}
    with pytest.raises(WorkflowError, match="timed out"):
        run(SlowScreen(), step, timeout=0.1)
    with pytest.raises(WorkflowStopped):
        run(SlowScreen(), step, lambda runner: runner.stop())


def test_a_dry_run_waits_and_sends_nothing():
    device = SlowScreen(appears_at=3)
    runner = WorkflowRunner(device, poll_interval=0.01)
    runner.run(make_workflow([{**TAP, "wait_limit": 30.0}]), "dev1", dry_run=True)
    assert device.checks == 3 and not taps(device)


def test_the_time_is_saved_only_when_it_is_set():
    (old,) = make_workflow([TAP]).steps
    assert "wait_limit" not in old.model_dump()  # older versions refuse it
    for step in ({**TAP, "wait_limit": 5.0}, {**POINT, "wait_limit": 5.0}):
        (saved,) = make_workflow([step]).model_dump(mode="json")["steps"]
        assert saved["wait_limit"] == 5
        assert nested_data(nested_visual(saved), saved) == saved


def test_a_main_tap_with_this_time_is_kept_as_it_is():
    wait = {"id": "s01_wait", "action": "wait_for", "template": "b1"}
    tap = {**TAP, "id": "s01_tap", "wait_limit": 5.0}
    flow = make_workflow([wait, tap])
    draft = from_workflow(flow)
    assert isinstance(draft.items[-1], LockedStep)
    assert Workflow.model_validate(to_workflow_data(draft)).steps == flow.steps


# ----- Build Flow -----------------------------------------------------------------


@pytest.mark.parametrize("kind", ["tap_image", "tap_point"])
def test_a_new_nested_tap_waits_and_the_time_can_be_changed(branch, kind):  # noqa: F811
    branch._clicked(430, 320)
    branch.add_step(kind)
    assert branch.tap_wait.value() == 30 and not branch.tap_wait.isHidden()
    assert branch.nested_tap_hint.isHidden()
    assert branch.advanced_summary.isHidden()
    branch.tap_wait.setValue(12)
    assert "wait 12 s" in branch.advanced_summary.text()
    assert branch.save(), branch.status.text()
    assert steps(branch)[0].then[0].wait_limit == 12
    branch.tap_wait.setValue(0)
    assert branch.tap_wait.text() == "Check once"
    assert "checks once" in branch.advanced_summary.text()
    assert not branch.nested_tap_hint.isHidden()
    assert "wait_limit" not in inside(branch)[0]


def test_a_saved_tap_without_a_time_keeps_checking_once(branch):  # noqa: F811
    branch._clicked(430, 320)
    branch.add_step("tap_image")
    branch.tap_wait.setValue(0)
    assert branch.save()
    branch.open_flow(branch.entry_path)
    branch.step_list.select((0, "then_steps", 0))
    assert branch.tap_wait.value() == 0
    branch.set_action("tap_point")
    assert branch.tap_wait.value() == 0  # both are taps
    branch.set_action("wait_image")
    branch.set_action("tap_image")
    assert branch.tap_wait.value() == 30


def test_main_taps_do_not_get_the_field(branch):  # noqa: F811
    branch.step_list.setCurrentRow(0)
    branch.set_action("tap_image")
    assert branch.tap_wait.isHidden() and not branch.step_timeout.isHidden()
    assert branch.save(), branch.status.text()
    assert steps(branch)[1].wait_limit == 0


# ----- the form -------------------------------------------------------------------


def test_the_form_keeps_a_saved_tap_as_it_is(page):  # noqa: F811
    step = {**TAP, "name": "", "threshold": 0.8, "timeout": 30.0}
    assert StepEditor(step).build_step() == step
    step["wait_limit"] = 7.0
    editor = StepEditor(step)
    assert editor.build_step() == step
    editor.wait_limit.setValue(0)
    assert "wait_limit" not in editor.build_step()


def test_the_form_suggests_a_wait_for_a_new_tap(page):  # noqa: F811
    editor = StepEditor({"id": "a", "action": "detect", "template": "b1"})
    editor.action.setCurrentText("tap_template")
    assert editor.wait_limit.value() == 30
    assert not editor.wait_limit.isHidden()
    editor.action.setCurrentText("swipe")
    assert editor.wait_limit.isHidden()
    saved = StepEditor(TAP)
    saved.action.setCurrentText("tap")
    assert saved.wait_limit.value() == 0  # it checked once before

"""Steps that stay in a flow but are skipped when it runs."""

import pytest
from test_workflow_runner import FakeDevice, make_workflow

from slime_automation.engine.dryrun import prepare_dry_run
from slime_automation.engine.flow_builder import (
    FlowDraft,
    VisualStep,
    from_workflow,
    to_workflow_data,
)
from slime_automation.engine.models import Workflow
from slime_automation.engine.runner import WorkflowError, WorkflowRunner
from slime_automation.ui.dialogs.step_editor import StepEditor


def pause(identifier, **extra):
    return {"id": identifier, "action": "wait", "seconds": 0.01, **extra}


OFF = {"enabled": False}


def run(steps, **workflows):
    device, started = FakeDevice(), []
    runner = WorkflowRunner(
        device, workflows, on_step=lambda step_id, *_: started.append(step_id)
    )
    runner.run(make_workflow(steps), "dev1", dry_run=False)
    return started


def test_disabled_steps_are_skipped_at_every_level():
    loop = {"id": "l", "action": "loop", "count": 2}
    assert run(
        [
            pause("a", **OFF),
            loop | {"steps": [pause("b", **OFF), pause("c")]},
            loop | {"id": "m", "steps": [pause("d")], **OFF},
            pause("e"),
        ]
    ) == ["l", "c", "c", "e"]


def test_what_only_a_disabled_step_needs_is_not_required():
    steps = [
        {"id": "r", "action": "run_workflow", "workflow": "gone", **OFF},
        {"id": "w", "action": "wait_for", "template": "gone", **OFF},
        pause("a"),
    ]
    assert prepare_dry_run(make_workflow(steps), {}, []) == ({}, {})
    assert run(steps) == ["a"]


def test_a_flow_with_only_disabled_steps_does_not_run():
    with pytest.raises(WorkflowError, match="disabled"):
        run([pause("a", **OFF)])


def test_enabled_is_saved_only_for_disabled_steps():
    flow = make_workflow(
        [pause("a"), {"id": "l", "action": "loop", "count": 1, "steps": [pause("b")]}]
    )
    assert "enabled" not in flow.model_dump_json()  # older versions refuse the field
    flow = make_workflow([pause("a", **OFF), pause("b")])
    assert flow.model_dump_json().count("enabled") == 1
    assert Workflow.model_validate_json(flow.model_dump_json()) == flow


@pytest.mark.parametrize("kind", ["tap_image", "tap_point", "wait", "wait_image"])
def test_a_builder_step_keeps_being_disabled(kind):
    step = VisualStep(number=1, kind=kind, point=(5, 5), enabled=False)
    if kind != "tap_point":
        step.point = None
    data = to_workflow_data(FlowDraft("daily", "Daily", items=[step]))
    assert all(s["enabled"] is False for s in data["steps"])
    assert from_workflow(Workflow.model_validate(data)).items == [step]


def test_a_pair_that_is_half_disabled_is_not_a_builder_step():
    step = VisualStep(number=1, kind="tap_image")
    data = to_workflow_data(FlowDraft("daily", "Daily", items=[step]))
    data["steps"][1]["enabled"] = False
    draft = from_workflow(Workflow.model_validate(data))
    assert to_workflow_data(draft)["steps"][1]["enabled"] is False


def test_the_step_form_keeps_a_step_disabled(qapp_for_forms):
    step = pause("a", name="", **OFF)
    assert StepEditor(step).build_step() == step


@pytest.fixture
def qapp_for_forms(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])

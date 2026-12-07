import pytest

from slime_automation.engine.flow_builder import (
    FlowDraft,
    LockedStep,
    VisualStep,
    from_workflow,
    next_number,
    required_templates,
    template_name,
    to_workflow_data,
)
from slime_automation.engine.models import Workflow


def draft(*items, flow_id="daily"):
    return FlowDraft(flow_id=flow_id, name="Daily", items=list(items))


def ids(data):
    return [step["id"] for step in data["steps"]]


def test_tap_image_round_trip():
    original = draft(
        VisualStep(number=1, kind="tap_image", timeout=12.0, threshold=0.9)
    )
    data = to_workflow_data(original)
    assert ids(data) == ["s01_wait", "s01_tap"]
    assert data["steps"][0]["action"] == "wait_for"
    assert data["steps"][0]["template"] == "daily__s01_target"
    assert data["steps"][0]["timeout"] == 12.0
    assert data["steps"][1]["action"] == "tap_template"
    assert data["steps"][1]["template"] == "daily__s01_target"
    assert data["steps"][1]["expected_state"] == "daily__s01_target"
    assert data["steps"][1]["threshold"] == 0.9
    assert from_workflow(Workflow.model_validate(data)) == original


def test_tap_image_with_check_and_next():
    original = draft(
        VisualStep(number=2, kind="tap_image", has_check=True, has_next=True)
    )
    data = to_workflow_data(original)
    assert data["steps"][1]["expected_state"] == "daily__s02_check"
    assert data["steps"][1]["expected_next"] == "daily__s02_next"
    assert from_workflow(Workflow.model_validate(data)) == original


def test_tap_point_uses_check_template():
    original = draft(VisualStep(number=1, kind="tap_point", point=(640, 360)))
    data = to_workflow_data(original)
    assert data["steps"][0]["template"] == "daily__s01_check"
    tap = data["steps"][1]
    assert tap["action"] == "tap"
    assert (tap["x"], tap["y"]) == (640, 360)
    assert tap["expected_state"] == "daily__s01_check"
    parsed = from_workflow(Workflow.model_validate(data))
    assert parsed.items[0].point == (640, 360)
    assert parsed.items[0].kind == "tap_point"


def test_wait_step():
    data = to_workflow_data(draft(VisualStep(number=3, kind="wait", seconds=2.5)))
    assert data["steps"] == [{"id": "s03_delay", "action": "wait", "seconds": 2.5}]


def test_reorder_keeps_ids():
    first = VisualStep(number=1, kind="tap_image")
    second = VisualStep(number=2, kind="tap_image")
    data = to_workflow_data(draft(second, first))
    assert ids(data) == ["s02_wait", "s02_tap", "s01_wait", "s01_tap"]


def test_locked_steps_preserved():
    builder = to_workflow_data(
        draft(
            VisualStep(number=1, kind="tap_image"),
            VisualStep(number=2, kind="tap_image"),
        )
    )["steps"]
    loop = {
        "id": "repeat",
        "action": "loop",
        "count": 2,
        "steps": [{"id": "inner", "action": "wait", "seconds": 1.0}],
    }
    detect = {"id": "look", "action": "detect", "template": "x", "threshold": 0.8}
    steps = builder[:2] + [loop, detect] + builder[2:]
    workflow = Workflow.model_validate({"id": "daily", "name": "Daily", "steps": steps})
    parsed = from_workflow(workflow)
    assert [type(item) for item in parsed.items] == [
        VisualStep,
        LockedStep,
        LockedStep,
        VisualStep,
    ]
    assert Workflow.model_validate(to_workflow_data(parsed)) == workflow


def test_threshold_below_point_eight_rejected():
    with pytest.raises(ValueError):
        to_workflow_data(draft(VisualStep(number=1, kind="tap_image", threshold=0.79)))


def test_flow_id_pattern():
    for bad in ("a" * 65, "a b"):
        with pytest.raises(ValueError):
            to_workflow_data(draft(VisualStep(number=1, kind="wait"), flow_id=bad))
    longest = template_name("a" * 64, 99, "target")
    assert len(longest) <= 80


def test_next_number():
    assert next_number(draft()) == 1
    assert (
        next_number(
            draft(VisualStep(number=1, kind="wait"), VisualStep(number=4, kind="wait"))
        )
        == 5
    )
    with pytest.raises(ValueError):
        next_number(draft(VisualStep(number=99, kind="wait")))


def test_required_templates():
    flow = draft(
        VisualStep(number=1, kind="tap_image", has_next=True),
        VisualStep(number=2, kind="tap_point", point=(1, 1)),
        VisualStep(number=3, kind="wait"),
        flow_id="f",
    )
    assert required_templates(flow) == {"f__s01_target", "f__s01_next", "f__s02_check"}


def test_step_labels_roundtrip():
    flow = draft(
        VisualStep(number=1, kind="tap_image", label="Open Daily"),
        VisualStep(number=2, kind="wait", seconds=2.5, label="Wait load"),
        flow_id="labeled",
    )
    parsed = from_workflow(Workflow.model_validate(to_workflow_data(flow)))
    assert [item.label for item in parsed.items] == ["Open Daily", "Wait load"]


def test_condition_step_roundtrip_and_templates():
    flow = draft(
        VisualStep(
            number=1,
            kind="condition",
            threshold=0.85,
            label="Check retry",
            then_steps=[{"id": "wait_ok", "action": "wait", "seconds": 1.0}],
            else_steps=[{"id": "stop_done", "action": "stop"}],
        ),
        flow_id="cond_flow",
    )
    assert required_templates(flow) == {"cond_flow__s01_check"}
    wf = Workflow.model_validate(to_workflow_data(flow))
    parsed = from_workflow(wf)
    (step,) = parsed.items
    assert isinstance(step, VisualStep)
    assert step.kind == "condition"
    assert step.label == "Check retry"
    assert step.threshold == 0.85
    assert len(step.then_steps) == 1
    assert len(step.else_steps) == 1

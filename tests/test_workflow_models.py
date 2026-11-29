import json

import pytest
from pydantic import ValidationError

from slime_automation.engine.models import Workflow


def test_valid_workflow_json_and_schema():
    data = {
        "id": "daily",
        "name": "Daily",
        "steps": [
            {
                "id": "open",
                "action": "tap",
                "expected_state": "home",
                "x": 10,
                "y": 20,
                "expected_next": "menu",
            },
            {
                "id": "repeat",
                "action": "loop",
                "count": 2,
                "steps": [{"id": "delay", "action": "wait", "seconds": 0.1}],
            },
        ],
    }
    workflow = Workflow.model_validate_json(json.dumps(data))
    assert workflow.steps[0].expected_state == "home"
    assert "properties" in Workflow.model_json_schema()
    assert Workflow.model_validate_json(workflow.model_dump_json()) == workflow


@pytest.mark.parametrize(
    "step",
    [
        {"id": "x", "action": "tap", "x": 1, "y": 2},
        {"id": "x", "action": "tap", "expected_state": "home", "x": -1, "y": 2},
        {"id": "x", "action": "loop", "count": 0, "steps": []},
        {"id": "x", "action": "wait_for", "template": "home", "timeout": 0},
        {"id": "x", "action": "run_workflow", "workflow": "../bad"},
        {"id": "x", "action": "wait", "seconds": 1, "extra": 42},
    ],
)
def test_invalid_step_rejected(step):
    with pytest.raises(ValidationError):
        Workflow.model_validate({"id": "w", "name": "test", "steps": [step]})


def test_duplicate_step_ids_rejected():
    with pytest.raises(ValidationError):
        Workflow.model_validate(
            {
                "id": "w",
                "name": "test",
                "steps": [
                    {"id": "same", "action": "wait", "seconds": 1},
                    {"id": "same", "action": "wait", "seconds": 1},
                ],
            }
        )

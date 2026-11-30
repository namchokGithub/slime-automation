from pathlib import Path

import pytest

from slime_automation.engine.models import Workflow
from slime_automation.engine.runner import WorkflowError, WorkflowRunner

ROOT = Path(__file__).resolve().parents[1] / "workflows" / "predator_observe"
CASES = {
    "daily_home": ["daily"],
    "daily_menu": ["daily_menu"],
    "quest_selection": ["quest_selection"],
    "team_selection": ["team_selection"],
    "battle": ["in_battle"],
    "rating": ["predator_rating"],
    "result_available": ["battle_result", "retry_available"],
    "result_exhausted": ["battle_result", "retry_exhausted"],
    "team_result": ["team_result"],
}


class FakeScreens:
    def __init__(self, visible):
        self.visible = set(visible)

    def is_connected(self, serial):
        return True

    def detect(self, serial, template, threshold, roi=None):
        return (1, 1) if template in self.visible else None

    def tap(self, *args):
        pytest.fail("Observation workflow attempted a tap")

    def swipe(self, *args):
        pytest.fail("Observation workflow attempted a swipe")


@pytest.mark.parametrize(("name", "visible"), CASES.items())
def test_observation_requires_each_screen_marker_and_never_sends_input(name, visible):
    workflow = Workflow.model_validate_json(
        (ROOT / f"{name}.json").read_text(encoding="utf-8")
    )
    assert all(step.action == "detect" for step in workflow.steps)
    WorkflowRunner(FakeScreens(visible)).run(workflow, "fake", dry_run=True)
    with pytest.raises(WorkflowError, match="not detected"):
        WorkflowRunner(FakeScreens(visible[:-1])).run(workflow, "fake", dry_run=True)


def test_opposite_retry_markers_fail_closed():
    for name, markers in [
        ("result_available", ["battle_result", "retry_exhausted"]),
        ("result_exhausted", ["battle_result", "retry_available"]),
    ]:
        workflow = Workflow.model_validate_json(
            (ROOT / f"{name}.json").read_text(encoding="utf-8")
        )
        with pytest.raises(WorkflowError, match="not detected"):
            WorkflowRunner(FakeScreens(markers)).run(workflow, "fake", dry_run=True)

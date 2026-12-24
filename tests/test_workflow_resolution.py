"""A workflow only runs on the screen resolution it was made for."""

import json
from pathlib import Path

import cv2
import numpy as np
import pytest
from pydantic import ValidationError

from slime_automation.engine.adapter import AdbVisionDevice
from slime_automation.engine.models import Workflow
from slime_automation.engine.runner import WorkflowError, WorkflowRunner


class Device:
    def __init__(self, size=(1280, 720)):
        self.size = size
        self.taps = []
        self.size_reads = 0

    def is_connected(self, serial):
        return True

    def screen_size(self, serial):
        self.size_reads += 1
        return self.size

    def detect(self, serial, template, threshold, roi=None):
        return 5, 5

    def tap(self, serial, x, y):
        self.taps.append((x, y))


def tap(step_id):
    return {"id": step_id, "action": "tap", "x": 9, "y": 9, "expected_state": "home"}


def flow(flow_id, steps, resolution=None):
    data = {"id": flow_id, "name": flow_id, "steps": steps}
    if resolution:
        data["resolution"] = resolution
    return Workflow.model_validate(data)


def test_matching_resolution_runs():
    device = Device()
    WorkflowRunner(device).run(flow("a", [tap("t")], [1280, 720]), "x", dry_run=False)
    assert device.taps == [(9, 9)]


@pytest.mark.parametrize("dry_run", [True, False])
@pytest.mark.parametrize("size", [(1920, 1080), (720, 1280)])
def test_other_resolution_stops_before_any_step(size, dry_run):
    device = Device(size)
    started = []
    runner = WorkflowRunner(device, on_step=lambda *args: started.append(args))
    with pytest.raises(WorkflowError, match="1280 × 720"):
        runner.run(flow("a", [tap("t")], [1280, 720]), "x", dry_run=dry_run)
    assert device.taps == [] and started == []


def test_nested_workflow_resolution_is_checked_before_the_first_tap():
    device = Device()
    child = flow("child", [tap("c")], [1920, 1080])
    root = flow(
        "root",
        [
            tap("t"),
            {
                "id": "loop",
                "action": "loop",
                "count": 1,
                "steps": [{"id": "r", "action": "run_workflow", "workflow": "child"}],
            },
        ],
        [1280, 720],
    )
    with pytest.raises(WorkflowError, match="child"):
        WorkflowRunner(device, {"child": child}).run(root, "x", dry_run=False)
    assert device.taps == []


def test_workflow_without_resolution_runs_unchecked():
    device = Device((1920, 1080))
    WorkflowRunner(device).run(flow("a", [tap("t")]), "x", dry_run=False)
    assert device.taps == [(9, 9)] and device.size_reads == 0


@pytest.mark.parametrize("value", [[1280], [0, 720], [1280, 720, 1]])
def test_invalid_resolution_is_rejected(value):
    with pytest.raises(ValidationError):
        flow("a", [tap("t")], value)


def test_adapter_reports_screenshot_size():
    png = cv2.imencode(".png", np.zeros((72, 128, 3), np.uint8))[1].tobytes()

    class Adb:
        def screenshot(self, serial):
            return png

    assert AdbVisionDevice(Adb(), {}).screen_size("x") == (128, 72)


def test_schema_snapshot_is_current():
    path = Path(__file__).parents[1] / "docs" / "workflow.schema.json"
    assert (
        json.loads(path.read_text(encoding="utf-8-sig")) == Workflow.model_json_schema()
    )

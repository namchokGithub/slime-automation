import cv2
import numpy as np
import pytest

from slime_automation.engine.adapter import AdbVisionDevice
from slime_automation.engine.runner import WorkflowError


class FakeAdb:
    def __init__(self, screenshot):
        self.image = screenshot
        self.actions = []

    def screenshot(self, serial):
        return self.image

    def devices(self):
        from slime_automation.adb.client import Device

        return [Device("chosen", "device")]

    def resolution(self, serial):
        return (80, 60)

    def tap(self, serial, x, y):
        self.actions.append((serial, x, y))


def test_adapter_detects_and_checks_bounds(tmp_path):
    image = np.random.default_rng(9).integers(0, 256, (60, 80, 3), dtype=np.uint8)
    _, raw = cv2.imencode(".png", image)
    path = tmp_path / "icon.png"
    path.write_bytes(cv2.imencode(".png", image[10:25, 20:35])[1].tobytes())
    adb = FakeAdb(raw.tobytes())
    adapter = AdbVisionDevice(adb, {"home": path})
    assert adapter.is_connected("chosen")
    assert not adapter.is_connected("other")
    assert adapter.detect("chosen", "home", 0.99) == (27, 17)
    adapter.tap("chosen", 30, 20)
    with pytest.raises(WorkflowError, match="outside"):
        adapter.tap("chosen", 80, 20)
    assert adb.actions == [("chosen", 30, 20)]
    with pytest.raises(WorkflowError, match="Unknown template"):
        adapter.detect("chosen", "unknown", 0.8)


def test_runner_with_adb_vision_adapter_uses_no_inputs_in_dry_run(tmp_path):
    from slime_automation.engine.models import Workflow
    from slime_automation.engine.runner import WorkflowRunner

    image = np.random.default_rng(18).integers(0, 256, (60, 80, 3), dtype=np.uint8)
    _, encoded = cv2.imencode(".png", image)
    path = tmp_path / "home.png"
    path.write_bytes(cv2.imencode(".png", image[10:25, 20:35])[1].tobytes())
    adb = FakeAdb(encoded.tobytes())
    runner = WorkflowRunner(AdbVisionDevice(adb, {"home": path}))
    workflow = Workflow.model_validate(
        {
            "id": "sample",
            "name": "Sample",
            "steps": [
                {
                    "id": "tap",
                    "action": "tap_template",
                    "expected_state": "home",
                    "template": "home",
                    "threshold": 0.99,
                }
            ],
        }
    )
    runner.run(workflow, "chosen", dry_run=True)
    assert adb.actions == []
    runner.run(workflow, "chosen", dry_run=False)
    assert adb.actions == [("chosen", 27, 17)]

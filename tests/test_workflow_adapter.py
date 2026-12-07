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


def test_shared_frame_detect_pair_captures_once_and_caches_templates(
    tmp_path, monkeypatch
):
    from slime_automation.engine import adapter as adapter_module
    from slime_automation.engine.models import Workflow
    from slime_automation.engine.runner import WorkflowRunner

    image = np.random.default_rng(42).integers(0, 256, (60, 80, 3), dtype=np.uint8)
    _, encoded = cv2.imencode(".png", image)
    state_path = tmp_path / "state.png"
    target_path = tmp_path / "target.png"
    state_path.write_bytes(cv2.imencode(".png", image[5:20, 5:20])[1].tobytes())
    target_path.write_bytes(cv2.imencode(".png", image[30:45, 40:55])[1].tobytes())

    screenshots = 0

    class CountingAdb(FakeAdb):
        def screenshot(self, serial):
            nonlocal screenshots
            screenshots += 1
            return super().screenshot(serial)

    loads = 0
    orig_load = adapter_module.load_png

    def counting_load(path):
        nonlocal loads
        loads += 1
        return orig_load(path)

    monkeypatch.setattr(adapter_module, "load_png", counting_load)
    adb = CountingAdb(encoded.tobytes())
    adapter = AdbVisionDevice(adb, {"state": state_path, "target": target_path})
    workflow = Workflow.model_validate(
        {
            "id": "pair_test",
            "name": "Pair Test",
            "steps": [
                {
                    "id": "tap1",
                    "action": "tap_template",
                    "expected_state": "state",
                    "template": "target",
                    "threshold": 0.99,
                },
                {
                    "id": "tap2",
                    "action": "tap_template",
                    "expected_state": "state",
                    "template": "target",
                    "threshold": 0.99,
                },
            ],
        }
    )
    WorkflowRunner(adapter).run(workflow, "chosen", dry_run=False)
    assert screenshots == 2  # 1 frame per tap_template step, not 2
    assert loads == 2  # each template loaded once and cached for tap2
    assert adb.actions == [("chosen", 47, 37), ("chosen", 47, 37)]


def test_adapter_passes_cancelled_callback_and_runner_wires_it(tmp_path):
    from slime_automation.engine.models import Workflow
    from slime_automation.engine.runner import WorkflowRunner

    image = np.random.default_rng(7).integers(0, 256, (60, 80, 3), dtype=np.uint8)
    _, encoded = cv2.imencode(".png", image)
    path = tmp_path / "home.png"
    path.write_bytes(cv2.imencode(".png", image[10:25, 20:35])[1].tobytes())
    adb = FakeAdb(encoded.tobytes())

    cancelled_adapter = AdbVisionDevice(adb, {"home": path}, cancelled=lambda: True)
    assert cancelled_adapter.detect("chosen", "home", 0.9) is None

    adapter = AdbVisionDevice(adb, {"home": path})
    seen_callback = []
    orig_detect = adapter.detect

    def spy_detect(*args, **kwargs):
        seen_callback.append(adapter.cancelled)
        return orig_detect(*args, **kwargs)

    adapter.detect = spy_detect
    workflow = Workflow.model_validate(
        {
            "id": "cancel_wire",
            "name": "Cancel Wire",
            "steps": [{"id": "d1", "action": "detect", "template": "home"}],
        }
    )
    WorkflowRunner(adapter).run(workflow, "chosen", dry_run=True)
    assert seen_callback and callable(seen_callback[0])
    assert adapter.cancelled is None

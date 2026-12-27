"""The quick search finds what the full search finds, with fewer ADB calls."""

import logging

import cv2
import numpy as np
import pytest

from slime_automation.adb.client import AdbError, Device
from slime_automation.engine import adapter as adapter_module
from slime_automation.engine.adapter import AdbVisionDevice
from slime_automation.engine.models import Workflow
from slime_automation.engine.runner import WorkflowError, WorkflowRunner
from slime_automation.vision import matching
from slime_automation.vision.matching import find_templates


def screen(rng, width=640, height=360):
    """A soft background with boxes and text, like a game menu."""
    small = rng.integers(0, 255, (height // 24, width // 24, 3), np.uint8)
    image = cv2.resize(small, (width, height), interpolation=cv2.INTER_CUBIC)
    for _ in range(12):
        x, y = int(rng.integers(0, width - 160)), int(rng.integers(0, height - 60))
        colour = tuple(int(v) for v in rng.integers(0, 255, 3))
        size = (x + int(rng.integers(50, 160)), y + int(rng.integers(24, 60)))
        cv2.rectangle(image, (x, y), size, colour, -1)
        text = "".join(chr(rng.integers(65, 90)) for _ in range(5))
        cv2.putText(image, text, (x + 6, y + 20), 0, 0.7, (255, 255, 255), 2)
    return np.clip(image + rng.normal(0, 3, image.shape), 0, 255).astype(np.uint8)


def resized(image, factor):
    height, width = image.shape[:2]
    size = (max(8, round(width * factor)), max(8, round(height * factor)))
    kind = cv2.INTER_AREA if factor < 1 else cv2.INTER_LINEAR
    return cv2.resize(image, size, interpolation=kind)


def full_search(monkeypatch, *args, **options):
    with monkeypatch.context() as patch:
        patch.setattr(matching, "_shrink_factor", lambda *_: 1)
        return find_templates(*args, multi_scale=True, early_exit=True, **options)


@pytest.mark.parametrize("seed", range(12))
def test_the_result_is_the_same_as_that_of_a_full_search(seed, monkeypatch):
    rng = np.random.default_rng(seed)
    image = screen(rng)
    width, height = int(rng.integers(24, 150)), int(rng.integers(20, 80))
    x = int(rng.integers(0, 640 - width))
    y = int(rng.integers(0, 360 - height))
    source = screen(rng) if seed % 3 == 0 else image  # every third one is not there
    template = resized(source[y : y + height, x : x + width], 1 / rng.uniform(0.6, 1.8))
    for roi in (None, (max(0, x - 50), max(0, y - 50), 200, 150)):
        if roi and (roi[0] + roi[2] > 640 or roi[1] + roi[3] > 360):
            continue
        expected = full_search(monkeypatch, image, {"a": template}, 0.8, roi)
        found = find_templates(
            image, {"a": template}, 0.8, roi, multi_scale=True, early_exit=True
        )
        assert bool(found) == bool(expected)
        if found:
            assert found[0].score >= 0.8
            for new, old in zip(found[0].center, expected[0].center, strict=True):
                assert abs(new - old) <= 3


def test_detail_that_a_small_image_loses_is_still_found(monkeypatch):
    rng = np.random.default_rng(5)
    image = np.full((240, 400, 3), 120, np.uint8)
    lines = np.where(np.arange(90) % 4 < 2, 0, 255).astype(np.uint8)
    pattern = np.repeat(np.tile(lines, (60, 1))[..., None], 3, axis=2)
    pattern[:, :: int(rng.integers(20, 30))] = 60
    image[100:160, 200:290] = pattern
    template = resized(pattern, 1 / 1.5)
    options = {"multi_scale": True, "early_exit": True}
    expected = full_search(monkeypatch, image, {"a": template}, 0.6)
    found = find_templates(image, {"a": template}, 0.6, **options)
    assert bool(found) == bool(expected)


def test_most_of_the_full_size_work_is_skipped(monkeypatch):
    rng = np.random.default_rng(1)
    image, template = screen(rng), screen(rng)[100:160, 100:220]
    work = []
    real = cv2.matchTemplate

    def counted(area, part, method):
        work.append(area.shape[0] * area.shape[1])
        return real(area, part, method)

    monkeypatch.setattr(matching.cv2, "matchTemplate", counted)
    find_templates(image, {"a": template}, multi_scale=True, early_exit=True)
    quick, work[:] = sum(work), []
    full_search(monkeypatch, image, {"a": template})
    assert quick < sum(work) / 4


# ----- ADB calls -------------------------------------------------------------------


class Adb:
    def __init__(self, image):
        self.png = cv2.imencode(".png", image)[1].tobytes()
        self.calls, self.connected, self.broken = [], True, False

    def devices(self):
        self.calls.append("devices")
        return [Device("d", "device")] if self.connected else []

    def screenshot(self, serial):
        self.calls.append("screenshot")
        if not self.connected or self.broken:
            raise AdbError("device 'd' not found")
        return self.png

    def resolution(self, serial):
        return 640, 360

    def tap(self, serial, x, y):
        self.calls.append("tap")


@pytest.fixture
def setup(tmp_path, monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(adapter_module, "monotonic", lambda: clock[0])
    image = screen(np.random.default_rng(2))
    path = tmp_path / "b.png"
    path.write_bytes(cv2.imencode(".png", image[60:100, 100:180])[1].tobytes())
    adb = Adb(image)
    return adb, AdbVisionDevice(adb, {"b": path}), clock


def test_a_device_that_just_answered_is_not_asked_again(setup):
    adb, device, clock = setup
    assert device.is_connected("d") and device.is_connected("d")
    assert adb.calls == ["devices"]
    clock[0] += 0.9
    device.detect("d", "b", 0.8)  # a screenshot is an answer too
    clock[0] += 0.9
    assert device.is_connected("d")
    assert adb.calls == ["devices", "screenshot"]
    adb.connected = False
    clock[0] += 0.2
    assert not device.is_connected("d")
    assert not device.is_connected("d")
    assert not device.is_connected("other")


def test_a_lost_device_is_named_at_the_next_screenshot(setup):
    adb, device, _ = setup
    assert device.is_connected("d")
    adb.connected = False
    with pytest.raises(WorkflowError, match="Device disconnected"):
        device.detect("d", "b", 0.8)
    adb.connected = adb.broken = True
    with pytest.raises(AdbError, match="not found"):  # connected, but it failed
        device.detect("d", "b", 0.8)


def test_a_run_logs_where_the_time_went(setup, caplog):
    adb, device, _ = setup
    flow = Workflow.model_validate(
        {
            "id": "f",
            "name": "F",
            "steps": [
                {"id": "w", "action": "wait_for", "template": "b"},
                {
                    "id": "t",
                    "action": "tap_template",
                    "template": "b",
                    "expected_state": "b",
                },
            ],
        }
    )
    with caplog.at_level(logging.INFO, logger="slime_automation.engine"):
        WorkflowRunner(device).run(flow, "d", dry_run=False)
        (line,) = [r.getMessage() for r in caplog.records if "Image checks" in r.msg]
        assert "Image checks: 2" in line
        for part in ("screenshot", "decode", "search"):
            assert part in line
        caplog.clear()
        wait = {"id": "w", "action": "wait", "seconds": 0.001}
        waits = Workflow.model_validate({"id": "f", "name": "F", "steps": [wait]})
        WorkflowRunner(device).run(waits, "d", dry_run=False)
        assert not [r for r in caplog.records if "Image checks" in r.msg]
    assert adb.calls.count("devices") == 1

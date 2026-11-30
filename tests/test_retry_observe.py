import numpy as np

from slime_automation.engine.retry_state import RetryState, classify_result_retry


def test_retry_observation_requires_result_screen_and_unique_state():
    rng = np.random.default_rng(234)
    pixels = rng.integers(0, 256, (120, 180, 3), dtype=np.uint8)
    result = pixels[5:20, 5:20].copy()
    available = pixels[30:45, 30:45].copy()
    exhausted = pixels[60:75, 80:95].copy()
    noise = np.random.default_rng(235).integers(0, 256, pixels.shape, dtype=np.uint8)

    def screen(*parts):
        out = noise.copy()
        for y, x, data in parts:
            out[y : y + 15, x : x + 15] = data
        return out

    assert (
        classify_result_retry(
            screen((5, 5, result), (30, 30, available)),
            result,
            available,
            exhausted,
            0.99,
        )
        == RetryState.AVAILABLE
    )
    assert (
        classify_result_retry(
            screen((5, 5, result), (60, 80, exhausted)),
            result,
            available,
            exhausted,
            0.99,
        )
        == RetryState.EXHAUSTED
    )
    assert (
        classify_result_retry(
            screen((5, 5, result), (30, 30, available), (60, 80, exhausted)),
            result,
            available,
            exhausted,
            0.99,
        )
        == RetryState.AMBIGUOUS
    )
    assert (
        classify_result_retry(
            screen((30, 30, available)), result, available, exhausted, 0.99
        )
        == RetryState.UNKNOWN
    )
    assert (
        classify_result_retry(
            screen((5, 5, result)), result, available, exhausted, 0.99
        )
        == RetryState.UNKNOWN
    )


def test_read_only_retry_check_uses_one_screenshot_and_no_input(tmp_path):
    import cv2

    from slime_automation.adb.client import Device
    from slime_automation.engine.retry_observe import inspect_retry
    from slime_automation.storage.templates import Template

    image = np.random.default_rng(50).integers(0, 256, (90, 120, 3), dtype=np.uint8)
    images = {
        "battle_result": image[0:15, 0:15],
        "retry_available": image[25:40, 35:50],
        "retry_exhausted": np.random.default_rng(51).integers(
            0, 256, (15, 15, 3), dtype=np.uint8
        ),
    }
    records = []
    for name, fragment in images.items():
        path = tmp_path / (name + ".png")
        path.write_bytes(cv2.imencode(".png", fragment)[1].tobytes())
        records.append(Template(name, name, "", 0.8, path))

    class FakeAdb:
        count = 0

        def devices(self):
            return [Device("device", "device")]

        def screenshot(self, serial):
            self.count += 1
            return cv2.imencode(".png", image)[1].tobytes()

        def tap(self, *args):
            raise AssertionError("unexpected input")

    adb = FakeAdb()
    state = inspect_retry(adb, "device", records, threshold=0.99, multi_scale=False)
    assert state == RetryState.AVAILABLE
    assert adb.count == 1


def test_missing_or_duplicate_templates_fail_before_contacting_device(tmp_path):
    import pytest

    from slime_automation.engine.retry_observe import inspect_retry
    from slime_automation.engine.runner import WorkflowError
    from slime_automation.storage.templates import Template

    class NoAdb:
        def devices(self):
            pytest.fail("Should not contact device with invalid templates")

    item = Template("x", "battle_result", "", 0.8, tmp_path / "image.png")
    with pytest.raises(WorkflowError, match="Missing template"):
        inspect_retry(NoAdb(), "device", [])
    with pytest.raises(WorkflowError, match="Multiple template"):
        inspect_retry(NoAdb(), "device", [item, item])

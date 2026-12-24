"""Bridge between the workflow runner, ADB and image matching."""

from collections.abc import Callable, Mapping
from pathlib import Path

import numpy as np
from numpy.typing import NDArray

from slime_automation.adb.client import AdbClient
from slime_automation.engine.runner import WorkflowError
from slime_automation.vision.matching import decode_png, find_templates, load_png


class AdbVisionDevice:
    def __init__(
        self,
        adb: AdbClient,
        templates: Mapping[str, Path],
        *,
        multi_scale: bool = False,
        cancelled: Callable[[], bool] | None = None,
    ) -> None:
        self.adb = adb
        self.templates = dict(templates)
        self.multi_scale = multi_scale
        self.cancelled = cancelled
        self._cache: dict[Path, tuple[int, NDArray[np.uint8]]] = {}

    def _load_template(self, path: Path) -> NDArray[np.uint8]:
        try:
            mtime = path.stat().st_mtime_ns
        except OSError:
            return load_png(path)
        cached = self._cache.get(path)
        if cached is not None and cached[0] == mtime:
            return cached[1]
        image = load_png(path)
        self._cache[path] = (mtime, image)
        return image

    def screen_size(self, serial: str) -> tuple[int, int]:
        """Size of a real capture, so it follows the current screen orientation."""
        height, width = decode_png(self.adb.screenshot(serial)).shape[:2]
        return width, height

    def capture_diagnostic(self, serial: str) -> bytes:
        return self.adb.screenshot(serial)

    def is_connected(self, serial: str) -> bool:
        return any(
            device.serial == serial and device.state == "device"
            for device in self.adb.devices()
        )

    def _match_on_frame(
        self,
        screenshot: NDArray[np.uint8],
        template: str,
        threshold: float,
        roi: tuple[int, int, int, int] | None = None,
    ) -> tuple[int, int] | None:
        path = self.templates.get(template)
        if path is None:
            raise WorkflowError(f"Unknown template: {template}")
        matches = find_templates(
            screenshot,
            {template: self._load_template(path)},
            threshold,
            roi,
            multi_scale=self.multi_scale,
            early_exit=True,
            cancelled=self.cancelled,
        )
        return matches[0].center if matches else None

    def detect(
        self,
        serial: str,
        template: str,
        threshold: float,
        roi: tuple[int, int, int, int] | None = None,
    ) -> tuple[int, int] | None:
        if template not in self.templates:
            raise WorkflowError(f"Unknown template: {template}")
        screenshot = decode_png(self.adb.screenshot(serial))
        return self._match_on_frame(screenshot, template, threshold, roi)

    def detect_pair(
        self,
        serial: str,
        state_template: str,
        state_threshold: float,
        target_template: str,
        target_threshold: float,
        target_roi: tuple[int, int, int, int] | None = None,
    ) -> tuple[tuple[int, int] | None, tuple[int, int] | None]:
        """Detect required screen state and tap target on one captured frame."""
        if state_template not in self.templates:
            raise WorkflowError(f"Unknown template: {state_template}")
        if target_template not in self.templates:
            raise WorkflowError(f"Unknown template: {target_template}")
        screenshot = decode_png(self.adb.screenshot(serial))
        if (
            state_template == target_template
            and target_roi is None
            and target_threshold >= state_threshold
        ):
            target = self._match_on_frame(screenshot, target_template, target_threshold)
            if target is not None or target_threshold == state_threshold:
                return target, target
            state = self._match_on_frame(screenshot, state_template, state_threshold)
            return state, None
        state = self._match_on_frame(screenshot, state_template, state_threshold)
        if state is None or (self.cancelled and self.cancelled()):
            return None, None
        target = self._match_on_frame(
            screenshot, target_template, target_threshold, target_roi
        )
        return state, target

    def _bounds(self, serial: str, *points: tuple[int, int]) -> None:
        width, height = self.adb.resolution(serial)
        if any(not (0 <= x < width and 0 <= y < height) for x, y in points):
            raise WorkflowError("Input coordinates are outside the device screen.")

    def tap(self, serial: str, x: int, y: int) -> None:
        self._bounds(serial, (x, y))
        self.adb.tap(serial, x, y)

    def press_key(self, serial: str, key: str) -> None:
        self.adb.press_key(serial, key)

    def swipe(
        self, serial: str, x1: int, y1: int, x2: int, y2: int, duration: int
    ) -> None:
        self._bounds(serial, (x1, y1), (x2, y2))
        self.adb.swipe(serial, x1, y1, x2, y2, duration)

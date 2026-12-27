"""Bridge between the workflow runner, ADB and image matching."""

import logging
from collections.abc import Callable, Mapping
from pathlib import Path
from time import monotonic, perf_counter

import numpy as np
from numpy.typing import NDArray

from slime_automation.adb.client import AdbClient, AdbError
from slime_automation.engine.runner import WorkflowError
from slime_automation.vision.matching import decode_png, find_templates, load_png

logger = logging.getLogger("slime_automation.engine")

# A device that answered this many seconds ago is not asked again. Each question starts
# an ADB process.
CONNECTED_FOR = 1.0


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
        self._answered: tuple[str, float] | None = None
        self._times: dict[str, list[float]] = {}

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
        if self._answered is not None:
            known, when = self._answered
            if known == serial and monotonic() - when < CONNECTED_FOR:
                return True
        connected = any(
            device.serial == serial and device.state == "device"
            for device in self.adb.devices()
        )
        self._answered = (serial, monotonic()) if connected else None
        return connected

    def _timed(self, name: str, started: float) -> None:
        self._times.setdefault(name, []).append(perf_counter() - started)

    def _frame(self, serial: str) -> NDArray[np.uint8]:
        """The current screen."""
        started = perf_counter()
        try:
            png = self.adb.screenshot(serial)
        except AdbError as exc:
            self._answered = None
            if not self.is_connected(serial):
                raise WorkflowError("Device disconnected.") from exc
            raise
        self._answered = (serial, monotonic())
        self._timed("screenshot", started)
        started = perf_counter()
        image = decode_png(png)
        self._timed("decode", started)
        return image

    def log_times(self) -> None:
        """Log how long the image checks took since the last call."""
        times, self._times = self._times, {}
        if not times.get("search"):
            return
        parts = [
            f"{name} {1000 * sum(values) / len(values):.0f} ms "
            f"(longest {1000 * max(values):.0f})"
            for name, values in times.items()
        ]
        logger.info(
            "Image checks: %d. Average times: %s.",
            len(times["screenshot"]),
            ", ".join(parts),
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
        started = perf_counter()
        matches = find_templates(
            screenshot,
            {template: self._load_template(path)},
            threshold,
            roi,
            multi_scale=self.multi_scale,
            early_exit=True,
            cancelled=self.cancelled,
        )
        self._timed("search", started)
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
        screenshot = self._frame(serial)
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
        screenshot = self._frame(serial)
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

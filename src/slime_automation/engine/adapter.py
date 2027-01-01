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
# A screenshot on which an image was found can also show the next image. It is used for
# this many seconds, and never after input, a wait, or a pause.
FRAME_FOR = 0.5

# Keys of saved Buttons start with this. The `roi` of a Button is where it was drawn.
BUTTON_PREFIX = "btn_"

Frame = tuple[str, float, NDArray[np.uint8]]  # serial, time, screenshot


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
        self._kept: Frame | None = None
        self._size: tuple[str, tuple[int, int]] | None = None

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
        self._size = (serial, (width, height))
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

    def forget_frame(self) -> None:
        """Take a new screenshot for the next check, because the screen can change."""
        self._kept = None

    def _recent_frame(self, serial: str) -> Frame | None:
        frame, self._kept = self._kept, None
        if frame and frame[0] == serial and monotonic() - frame[1] < FRAME_FOR:
            return frame
        return None

    def _frame(self, serial: str) -> Frame:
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
        self._size = (serial, (image.shape[1], image.shape[0]))
        return serial, self._answered[1], image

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
            "Image checks: %d on %d screenshots. Average times: %s.",
            len(times["search"]),
            len(times.get("screenshot", ())),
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
        # A Button can move, so look on the whole screen when it is not near its place.
        # The `roi` of any other image is a limit that the workflow sets.
        areas = [roi]
        if roi is not None and template.startswith(BUTTON_PREFIX):
            areas.append(None)
        matches = []
        for area in areas:
            matches = find_templates(
                screenshot,
                {template: self._load_template(path)},
                threshold,
                area,
                multi_scale=self.multi_scale,
                early_exit=True,
                cancelled=self.cancelled,
            )
            if matches or (self.cancelled and self.cancelled()):
                break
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
        # Only a found image is trusted on a kept frame: a missing one can have
        # appeared since then.
        for take in (self._recent_frame, self._frame):
            frame = take(serial)
            if frame is None:
                continue
            match = self._match_on_frame(frame[2], template, threshold, roi)
            if match is not None:
                self._kept = frame
                return match
        return None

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
        found = None, None
        for take in (self._recent_frame, self._frame):
            frame = take(serial)
            if frame is None:
                continue
            found = self._pair_on_frame(
                frame[2],
                state_template,
                state_threshold,
                target_template,
                target_threshold,
                target_roi,
            )
            if None not in found:
                break
        return found

    def _pair_on_frame(
        self,
        screenshot: NDArray[np.uint8],
        state_template: str,
        state_threshold: float,
        target_template: str,
        target_threshold: float,
        target_roi: tuple[int, int, int, int] | None,
    ) -> tuple[tuple[int, int] | None, tuple[int, int] | None]:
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
        # The last screenshot has the size, and asking the device takes a while.
        if self._size is not None and self._size[0] == serial:
            width, height = self._size[1]
        else:
            width, height = self.adb.resolution(serial)
        if any(not (0 <= x < width and 0 <= y < height) for x, y in points):
            raise WorkflowError("Input coordinates are outside the device screen.")

    def tap(self, serial: str, x: int, y: int) -> None:
        self.forget_frame()
        self._bounds(serial, (x, y))
        self.adb.tap(serial, x, y)

    def press_key(self, serial: str, key: str) -> None:
        self.forget_frame()
        self.adb.press_key(serial, key)

    def swipe(
        self, serial: str, x1: int, y1: int, x2: int, y2: int, duration: int
    ) -> None:
        self.forget_frame()
        self._bounds(serial, (x1, y1), (x2, y2))
        self.adb.swipe(serial, x1, y1, x2, y2, duration)

"""Bridge between the workflow runner, ADB and image matching."""

from collections.abc import Mapping
from pathlib import Path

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
    ) -> None:
        self.adb = adb
        self.templates = dict(templates)
        self.multi_scale = multi_scale

    def capture_diagnostic(self, serial: str) -> bytes:
        return self.adb.screenshot(serial)

    def is_connected(self, serial: str) -> bool:
        return any(
            device.serial == serial and device.state == "device"
            for device in self.adb.devices()
        )

    def detect(
        self,
        serial: str,
        template: str,
        threshold: float,
        roi: tuple[int, int, int, int] | None = None,
    ) -> tuple[int, int] | None:
        path = self.templates.get(template)
        if path is None:
            raise WorkflowError(f"Unknown template: {template}")
        screenshot = decode_png(self.adb.screenshot(serial))
        matches = find_templates(
            screenshot,
            {template: load_png(path)},
            threshold,
            roi,
            multi_scale=self.multi_scale,
        )
        return matches[0].center if matches else None

    def _bounds(self, serial: str, *points: tuple[int, int]) -> None:
        width, height = self.adb.resolution(serial)
        if any(not (0 <= x < width and 0 <= y < height) for x, y in points):
            raise WorkflowError("Input coordinates are outside the device screen.")

    def tap(self, serial: str, x: int, y: int) -> None:
        self._bounds(serial, (x, y))
        self.adb.tap(serial, x, y)

    def swipe(
        self, serial: str, x1: int, y1: int, x2: int, y2: int, duration: int
    ) -> None:
        self._bounds(serial, (x1, y1), (x2, y2))
        self.adb.swipe(serial, x1, y1, x2, y2, duration)

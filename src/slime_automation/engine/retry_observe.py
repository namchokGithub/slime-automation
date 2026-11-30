"""Read-only retry classification on one explicitly selected device frame."""

from collections.abc import Sequence

from slime_automation.adb.client import AdbClient
from slime_automation.engine.device_lock import DeviceLocks
from slime_automation.engine.retry_state import RetryState, classify_result_retry
from slime_automation.engine.runner import WorkflowError
from slime_automation.storage.templates import Template
from slime_automation.vision.matching import decode_png, load_png

REQUIRED = ("battle_result", "retry_available", "retry_exhausted")


def inspect_retry(
    adb: AdbClient,
    serial: str,
    records: Sequence[Template],
    *,
    threshold: float = 0.8,
    multi_scale: bool = True,
) -> RetryState:
    if not serial or serial.startswith("-") or any(c.isspace() for c in serial):
        raise WorkflowError("Select an online device first.")
    if not 0 <= threshold <= 1:
        raise WorkflowError("Threshold must be between 0 and 1.")
    images = {}
    for name in REQUIRED:
        found = [record for record in records if record.name.casefold() == name]
        if len(found) != 1:
            reason = "Missing" if not found else "Multiple"
            raise WorkflowError(f"{reason} template: {name}")
        images[name] = load_png(found[0].path)
    with DeviceLocks().acquire(serial):
        if not any(
            device.serial == serial and device.state == "device"
            for device in adb.devices()
        ):
            raise WorkflowError("Selected device is disconnected.")
        screenshot = decode_png(adb.screenshot(serial))
        return classify_result_retry(
            screenshot,
            images["battle_result"],
            images["retry_available"],
            images["retry_exhausted"],
            threshold,
            multi_scale=multi_scale,
        )

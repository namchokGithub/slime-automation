"""Run a predefined, read-only Predator screen observation."""

import argparse
import json
import sys
from pathlib import Path

from pydantic import ValidationError

from slime_automation.adb.client import AdbClient, AdbError
from slime_automation.engine.adapter import AdbVisionDevice
from slime_automation.engine.device_lock import DeviceBusyError
from slime_automation.engine.models import Detect, Workflow
from slime_automation.engine.runner import WorkflowError, WorkflowRunner
from slime_automation.storage.templates import Template, TemplateStore
from slime_automation.vision.matching import MatchError


class ObservationError(ValueError):
    """An observation or required template cannot be resolved."""


OBSERVATIONS = (
    "daily_home",
    "daily_menu",
    "quest_selection",
    "team_selection",
    "battle",
    "rating",
    "result_available",
    "result_exhausted",
    "team_result",
)


def load_observation(name: str) -> Workflow:
    if name not in OBSERVATIONS:
        raise ObservationError("Unknown observation.")
    path = Path.cwd() / "workflows" / "predator_observe" / f"{name}.json"
    try:
        workflow = Workflow.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValidationError) as exc:
        raise ObservationError(f"Cannot load observation: {name}.") from exc
    if not all(isinstance(step, Detect) for step in workflow.steps):
        raise ObservationError("Observation must contain detection steps only.")
    return workflow


def resolve_templates(workflow: Workflow, records: list[Template]) -> dict[str, Path]:
    result = {}
    for step in workflow.steps:
        if not isinstance(step, Detect):
            raise ObservationError("Observation must contain detection steps only.")
        found = [
            item for item in records if item.name.casefold() == step.template.casefold()
        ]
        if not found:
            raise ObservationError(f"Missing template: {step.template}")
        if len(found) != 1:
            raise ObservationError(f"multiple templates named: {step.template}")
        result[step.template] = found[0].path
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Read-only Predator screen observation; never sends input."
    )
    parser.add_argument("observation", choices=OBSERVATIONS)
    parser.add_argument(
        "--serial", required=True, help="Explicitly selected ADB device serial"
    )
    parser.add_argument("--adb", required=True, help="ADB executable path")
    args = parser.parse_args(argv)
    try:
        workflow = load_observation(args.observation)
        templates = resolve_templates(
            workflow,
            TemplateStore(Path.cwd() / ".slime-automation" / "templates").list(),
        )
        device = AdbVisionDevice(AdbClient(args.adb), templates, multi_scale=True)
        WorkflowRunner(device).run(workflow, args.serial, dry_run=True)
    except (
        ObservationError,
        WorkflowError,
        DeviceBusyError,
        AdbError,
        MatchError,
        OSError,
        ValueError,
    ) as exc:
        sys.stderr.write(
            json.dumps({"status": "failed", "reason": str(exc)}, ensure_ascii=False)
            + "\n"
        )
        return 1
    sys.stdout.write(
        json.dumps(
            {"status": "detected", "observation": args.observation}, ensure_ascii=False
        )
        + "\n"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

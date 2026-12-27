"""Preflight references before starting a dry run."""

from collections.abc import Mapping
from pathlib import Path

from slime_automation.engine.models import (
    Condition,
    Detect,
    Loop,
    Retry,
    RunWorkflow,
    Swipe,
    Tap,
    TapTemplate,
    WaitFor,
    Workflow,
)
from slime_automation.storage.templates import Template


class DryRunError(ValueError):
    """A required workflow or template cannot be resolved safely."""


def prepare_dry_run(
    root: Workflow, workflows: Mapping[str, Workflow], records: list[Template]
) -> tuple[dict[str, Path], dict[str, Workflow]]:
    names = set()
    children = {}

    def visit(flow: Workflow, active: set[str]) -> None:
        if flow.id in active:
            raise DryRunError("Recursive workflow reference.")
        active = active | {flow.id}

        def walk(steps):
            for step in steps:
                if not step.enabled:
                    continue
                if isinstance(step, (Detect, WaitFor, Condition, Retry, TapTemplate)):
                    names.add(step.template)
                if isinstance(step, (Tap, TapTemplate, Swipe)):
                    names.add(step.expected_state)
                    if step.expected_next:
                        names.add(step.expected_next)
                if isinstance(step, Condition):
                    walk(step.then)
                    walk(step.otherwise)
                elif isinstance(step, (Loop, Retry)):
                    walk(step.steps)
                elif isinstance(step, RunWorkflow):
                    child = workflows.get(step.workflow)
                    if child is None or child.id != step.workflow:
                        raise DryRunError(f"Missing workflow: {step.workflow}")
                    children[child.id] = child
                    visit(child, active)

        walk(flow.steps)

    visit(root, set())
    resolved = {}
    for name in sorted(names):
        matches = [t for t in records if t.ref.casefold() == name.casefold()]
        if not matches:
            raise DryRunError(f"Missing template: {name}")
        if len(matches) != 1:
            raise DryRunError(f"Multiple templates named: {name}")
        if not matches[0].path.is_file():
            raise DryRunError(f"Template file is missing: {name}")
        resolved[name] = matches[0].path
    return resolved, children

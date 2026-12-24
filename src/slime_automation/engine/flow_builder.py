"""Convert Flow Builder visual steps to and from ordinary workflow steps.

Pure functions only: no Qt, ADB, or storage access.
"""

import re
from dataclasses import dataclass, field
from typing import Literal

from pydantic import ValidationError

from slime_automation.engine.models import (
    Condition,
    Tap,
    TapTemplate,
    Wait,
    WaitFor,
    Workflow,
)

FLOW_ID_PATTERN = r"^[A-Za-z0-9_-]{1,64}$"
SCREEN_THRESHOLD = 0.8
MAX_NUMBER = 99

Role = Literal["target", "check", "next"]
StepKind = Literal["tap_image", "tap_point", "wait", "condition"]

_GROUP_ID = re.compile(r"^s(\d{2})_(wait|tap|delay|cond)$")


@dataclass
class VisualStep:
    number: int
    kind: StepKind
    timeout: float = 30.0
    threshold: float = 0.8
    seconds: float = 1.0
    point: tuple[int, int] | None = None
    has_check: bool = False
    has_next: bool = False
    label: str = ""
    then_steps: list[dict] = field(default_factory=list)
    else_steps: list[dict] = field(default_factory=list)


@dataclass
class LockedStep:
    """A step Flow Builder did not create; kept exactly as it is."""

    data: dict


@dataclass
class FlowDraft:
    flow_id: str
    name: str
    timeout: float = 600.0
    items: list[VisualStep | LockedStep] = field(default_factory=list)
    resolution: tuple[int, int] | None = None


def template_name(flow_id: str, number: int, role: Role) -> str:
    return f"{flow_id}__s{number:02d}_{role}"


def box_center(x: int, y: int, w: int, h: int) -> tuple[int, int]:
    return x + w // 2, y + h // 2


def _visual(draft: FlowDraft) -> list[VisualStep]:
    return [item for item in draft.items if isinstance(item, VisualStep)]


def next_number(draft: FlowDraft) -> int:
    number = max((item.number for item in _visual(draft)), default=0) + 1
    if number > MAX_NUMBER:
        raise ValueError(f"A flow can have at most {MAX_NUMBER} builder steps.")
    return number


def step_templates(flow_id: str, step: VisualStep) -> dict[Role, str]:
    """Template names a visual step references, keyed by role."""
    names: dict[Role, str] = {}
    if step.kind == "tap_image":
        names["target"] = template_name(flow_id, step.number, "target")
        if step.has_check:
            names["check"] = template_name(flow_id, step.number, "check")
    elif step.kind in ("tap_point", "condition"):
        names["check"] = template_name(flow_id, step.number, "check")
    if step.kind in ("tap_image", "tap_point") and step.has_next:
        names["next"] = template_name(flow_id, step.number, "next")
    return names


def required_templates(draft: FlowDraft) -> set[str]:
    return {
        name
        for step in _visual(draft)
        for name in step_templates(draft.flow_id, step).values()
    }


def step_data(flow_id: str, step: VisualStep) -> list[dict]:
    """Workflow step dicts generated for one visual step."""
    if not 1 <= step.number <= MAX_NUMBER:
        raise ValueError(f"Step number must be between 1 and {MAX_NUMBER}.")
    prefix = f"s{step.number:02d}"
    label = step.label.strip()
    if step.kind == "wait":
        delay: dict = {
            "id": f"{prefix}_delay",
            "action": "wait",
            "seconds": float(step.seconds),
        }
        if label:
            delay["name"] = label
        return [delay]
    if step.kind == "condition":
        if not SCREEN_THRESHOLD <= step.threshold <= 1:
            raise ValueError("Threshold must be between 0.80 and 1.00.")
        cond: dict = {
            "id": f"{prefix}_cond",
            "action": "condition",
            "template": template_name(flow_id, step.number, "check"),
            "threshold": float(step.threshold),
            "then": list(step.then_steps),
            "otherwise": list(step.else_steps),
        }
        if label:
            cond["name"] = label
        return [cond]
    if not SCREEN_THRESHOLD <= step.threshold <= 1:
        raise ValueError("Threshold must be between 0.80 and 1.00.")
    names = step_templates(flow_id, step)
    timeout = float(step.timeout)
    if step.kind == "tap_image":
        target = names["target"]
        wait = {
            "id": f"{prefix}_wait",
            "action": "wait_for",
            "template": target,
            "timeout": timeout,
            "threshold": float(step.threshold),
        }
        tap = {
            "id": f"{prefix}_tap",
            "action": "tap_template",
            "template": target,
            "threshold": float(step.threshold),
            "expected_state": names.get("check", target),
            "timeout": timeout,
        }
    elif step.kind == "tap_point":
        if step.point is None:
            raise ValueError("A coordinate step needs a tap point.")
        check = names["check"]
        wait = {
            "id": f"{prefix}_wait",
            "action": "wait_for",
            "template": check,
            "timeout": timeout,
            "threshold": SCREEN_THRESHOLD,
        }
        tap = {
            "id": f"{prefix}_tap",
            "action": "tap",
            "x": int(step.point[0]),
            "y": int(step.point[1]),
            "expected_state": check,
            "timeout": timeout,
        }
    else:
        raise ValueError(f"Unknown step kind: {step.kind}")
    if "next" in names:
        tap["expected_next"] = names["next"]
    if label:
        tap["name"] = label
    return [wait, tap]


def to_workflow_data(draft: FlowDraft) -> dict:
    if not re.fullmatch(FLOW_ID_PATTERN, draft.flow_id or ""):
        raise ValueError("Flow ID must be 1–64 letters, digits, '_' or '-'.")
    steps: list[dict] = []
    for item in draft.items:
        if isinstance(item, LockedStep):
            steps.append(item.data)
        else:
            steps.extend(step_data(draft.flow_id, item))
    data = {
        "id": draft.flow_id,
        "name": draft.name,
        "timeout": float(draft.timeout),
        "steps": steps,
    }
    if draft.resolution is not None:
        data["resolution"] = list(draft.resolution)
    try:
        Workflow.model_validate(data)
    except ValidationError as exc:
        raise ValueError(str(exc)) from exc
    return data


def _plain(step) -> bool:
    return getattr(step, "roi", None) is None


def _parse_pair(flow_id: str, number: int, wait, tap) -> VisualStep | None:
    names = {
        role: template_name(flow_id, number, role)
        for role in ("target", "check", "next")
    }
    if not (
        isinstance(wait, WaitFor)
        and _plain(wait)
        and _plain(tap)
        and wait.name in ("", tap.name)
        and wait.retry_limit == 0
        and wait.timeout == tap.timeout
        and tap.expected_next in (None, names["next"])
    ):
        return None
    has_next = tap.expected_next is not None
    if isinstance(tap, TapTemplate):
        if (
            wait.template == tap.template == names["target"]
            and wait.threshold == tap.threshold
            and tap.expected_state in (names["target"], names["check"])
        ):
            return VisualStep(
                number=number,
                kind="tap_image",
                timeout=tap.timeout,
                threshold=tap.threshold,
                has_check=tap.expected_state == names["check"],
                has_next=has_next,
                label=tap.name,
            )
    elif isinstance(tap, Tap) and (
        wait.template == tap.expected_state == names["check"]
        and wait.threshold == SCREEN_THRESHOLD
    ):
        return VisualStep(
            number=number,
            kind="tap_point",
            timeout=tap.timeout,
            point=(tap.x, tap.y),
            has_next=has_next,
            label=tap.name,
        )
    return None


def from_workflow(workflow: Workflow) -> FlowDraft:
    items: list[VisualStep | LockedStep] = []
    steps = list(workflow.steps)
    index = 0
    while index < len(steps):
        step = steps[index]
        match = _GROUP_ID.match(step.id)
        parsed: VisualStep | None = None
        consumed = 1
        if match and match.group(2) == "delay" and isinstance(step, Wait):
            parsed = VisualStep(
                number=int(match.group(1)),
                kind="wait",
                seconds=step.seconds,
                label=step.name,
            )
        elif (
            match
            and match.group(2) == "cond"
            and isinstance(step, Condition)
            and _plain(step)
            and step.template == template_name(workflow.id, int(match.group(1)), "check")
            and SCREEN_THRESHOLD <= step.threshold <= 1
        ):
            parsed = VisualStep(
                number=int(match.group(1)),
                kind="condition",
                threshold=step.threshold,
                label=step.name,
                then_steps=[s.model_dump(mode="json") for s in step.then],
                else_steps=[s.model_dump(mode="json") for s in step.otherwise],
            )
        elif match and match.group(2) == "wait" and index + 1 < len(steps):
            number = int(match.group(1))
            follower = steps[index + 1]
            if follower.id == f"s{number:02d}_tap":
                parsed = _parse_pair(workflow.id, number, step, follower)
                consumed = 2
        if parsed is None:
            items.append(LockedStep(step.model_dump(mode="json")))
            index += 1
        else:
            items.append(parsed)
            index += consumed
    return FlowDraft(
        flow_id=workflow.id,
        name=workflow.name,
        timeout=workflow.timeout,
        items=items,
        resolution=tuple(workflow.resolution) if workflow.resolution else None,
    )


Rect = tuple[int, int, int, int]
Size = tuple[int, int]


def normalization_mode(
    image_size: Size, target: Size
) -> Literal["same", "scale", "crop"]:
    """How a loaded image must be adjusted to match the device resolution."""
    if tuple(image_size) == tuple(target):
        return "same"
    image_ratio = image_size[0] / image_size[1]
    target_ratio = target[0] / target[1]
    if abs(image_ratio - target_ratio) / target_ratio <= 0.01:
        return "scale"
    return "crop"


def lock_aspect(rect: Rect, target: Size, bounds: Size) -> Rect:
    """Shrink a selection around its top-left corner to the target aspect ratio."""
    x = min(max(0, rect[0]), bounds[0] - 1)
    y = min(max(0, rect[1]), bounds[1] - 1)
    width = max(1, min(rect[2], bounds[0] - x))
    height = max(1, min(rect[3], bounds[1] - y))
    ratio = target[0] / target[1]
    if width / height > ratio:
        width = max(1, round(height * ratio))
    else:
        height = max(1, round(width / ratio))
    return x, y, width, height


def validate_box(rect: Rect, bounds: Size) -> None:
    x, y, width, height = rect
    if width < 2 or height < 2:
        raise ValueError("Select an area of at least 2 × 2 pixels.")
    if x < 0 or y < 0 or x + width > bounds[0] or y + height > bounds[1]:
        raise ValueError("The selected area must be inside the image.")


def is_builder_template(flow_id: str, name: str) -> bool:
    """True only for names Flow Builder generates for this flow."""
    pattern = rf"{re.escape(flow_id)}__s\d{{2}}_(target|check|next)"
    return re.fullmatch(pattern, name) is not None


def locked_templates(draft: FlowDraft) -> set[str]:
    """Template names referenced by steps Flow Builder did not create."""
    names: set[str] = set()

    def walk(step: dict) -> None:
        for key in ("template", "expected_state", "expected_next"):
            if isinstance(step.get(key), str):
                names.add(step[key])
        for key in ("steps", "then", "otherwise"):
            for child in step.get(key) or []:
                if isinstance(child, dict):
                    walk(child)

    for item in draft.items:
        if isinstance(item, LockedStep):
            walk(item.data)
        elif item.kind == "condition":
            for child in item.then_steps:
                walk(child)
            for child in item.else_steps:
                walk(child)
    return names

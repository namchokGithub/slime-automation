"""Convert Flow Builder visual steps to and from ordinary workflow steps.

Pure functions only: no Qt, ADB, or storage access.
"""

import re
from collections.abc import Iterable, Iterator, Mapping
from copy import deepcopy
from dataclasses import dataclass, field, replace
from itertools import count
from typing import Literal

from pydantic import ValidationError

from slime_automation.engine.models import (
    KEYS,
    Condition,
    Loop,
    PressKey,
    Retry,
    RunWorkflow,
    Tap,
    TapCenter,
    TapTemplate,
    Wait,
    WaitFor,
    Workflow,
)

FLOW_ID_PATTERN = r"^[A-Za-z0-9_-]{1,64}$"
SCREEN_THRESHOLD = 0.8
MAX_NUMBER = 99

Rect = tuple[int, int, int, int]
Size = tuple[int, int]
MIN_SEARCH_MARGIN = 40

Role = Literal["target", "check", "next"]
StepKind = Literal[
    "tap_image",
    "tap_point",
    "tap_center",
    "press_key",
    "wait",
    "wait_image",
    "condition",
    "repeat",
    "retry",
    "run_flow",
]
IMAGE_KINDS = ("tap_image", "tap_point", "wait_image", "condition", "retry")
# Kinds that send input without checking the screen first.
UNCHECKED_KINDS = ("tap_center", "press_key")

_TEMPLATE_KEYS = ("template", "expected_state", "expected_next")
_GROUP_ID = re.compile(r"^s(\d{2})_(wait|tap|delay|cond|loop|retry|flow|center|key)$")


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
    # Saved templates used instead of images that belong to this step.
    refs: dict[Role, str] = field(default_factory=dict)
    roi: Rect | None = None
    count: int = 1
    repeat_steps: list[dict] = field(default_factory=list)
    workflow: str = ""
    key: str = "BACK"
    enabled: bool = True
    # For a condition, which takes the Else branch at the end of this time, for a
    # retry, which then tries again, and for a nested tap. A main tap has a `wait_for` step before it instead.
    wait_limit: float = 0.0

    # Only for a retry: whether the run goes on when the image never appears.
    go_on: bool = False

    @property
    def nested(self) -> list[dict]:
        return [*self.then_steps, *self.else_steps, *self.repeat_steps]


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
    max_steps: int = 1000


def template_name(flow_id: str, number: int, role: Role) -> str:
    return f"{flow_id}__s{number:02d}_{role}"


def describe_step(
    step: dict, labels: dict[str, str], flows: Mapping[str, str] | None = None
) -> str:
    """One line for an engine step.

    `labels` maps template references to names, and `flows` maps flow IDs to names.
    """
    action = step.get("action")
    image = labels.get(step.get("template"), step.get("template")) or "image"
    if action == "tap_template":
        detail = f"Tap {image}"
    elif action == "tap" and "x" not in step:
        detail = "Tap Position"
    elif action == "tap":
        detail = f"Tap at {step.get('x')}, {step.get('y')}"
    elif action == "tap_center":
        detail = "Tap the center of the screen"
    elif action == "press_key":
        detail = f"Press {KEYS.get(step.get('key'), step.get('key'))}"
    elif action == "wait":
        detail = f"Wait {step.get('seconds', 0):g} s"
    elif action == "wait_for":
        detail = f"Wait for {image}"
    elif action == "detect":
        detail = f"Find {image}"
    elif action == "condition":
        then, otherwise = step.get("then") or [], step.get("otherwise") or []
        detail = f"If {image} · Then {len(then)} / Else {len(otherwise)}"
    elif action == "loop":
        count = len(step.get("steps") or [])
        detail = f"Repeat {step.get('count')} × {count} step(s)"
    elif action == "retry":
        detail = f"Retry until {image} (max {step.get('count')})"
    elif action == "run_workflow":
        workflow = step.get("workflow")
        detail = f"Run {(flows or {}).get(workflow, workflow) or 'a flow'}"
    else:
        detail = str(action).replace("_", " ").capitalize()
    return f"{step['name']} ({detail})" if step.get("name") else detail


def box_center(x: int, y: int, w: int, h: int) -> tuple[int, int]:
    return x + w // 2, y + h // 2


def _visual(draft: FlowDraft) -> list[VisualStep]:
    return [item for item in draft.items if isinstance(item, VisualStep)]


def next_number(draft: FlowDraft, extra: int = 0, images: Iterable[str] = ()) -> int:
    """The number for a new step when `extra` other steps are also being added.

    Numbers in the names of `images` are taken: a deleted step keeps its images until
    the flow is saved, and a new step must not pick them up.
    """
    prefix = f"{draft.flow_id}__s"
    taken = [item.number for item in _visual(draft)] + [
        int(name[len(prefix) :][:2])
        for name in images
        if is_builder_template(draft.flow_id, name)
    ]
    number = max(taken, default=0) + 1 + extra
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
    elif step.kind in ("tap_point", "wait_image", "condition", "retry"):
        names["check"] = template_name(flow_id, step.number, "check")
    if step.kind in ("tap_image", "tap_point") and step.has_next:
        names["next"] = template_name(flow_id, step.number, "next")
    return {role: step.refs.get(role, name) for role, name in names.items()}


def required_templates(draft: FlowDraft) -> set[str]:
    """Images that belong to this flow."""
    return {
        name
        for step in _visual(draft)
        for role, name in step_templates(draft.flow_id, step).items()
        if role not in step.refs
    }


def shared_templates(draft: FlowDraft) -> set[str]:
    """Saved templates, such as Buttons, that this flow uses but does not own."""
    return {
        name
        for step in _visual(draft)
        for role, name in step_templates(draft.flow_id, step).items()
        if role in step.refs
    }


def search_area(rect: Rect, size: Size) -> Rect:
    """The Button area plus a margin, kept inside the screen."""
    x, y, width, height = rect
    margin_x = max(MIN_SEARCH_MARGIN, width // 2)
    margin_y = max(MIN_SEARCH_MARGIN, height // 2)
    left, top = max(0, x - margin_x), max(0, y - margin_y)
    right = min(size[0], x + width + margin_x)
    bottom = min(size[1], y + height + margin_y)
    return left, top, right - left, bottom - top


@dataclass(frozen=True)
class ButtonArea:
    """A Button's key and position, and the keys of all Buttons on its Screen."""

    key: str
    rect: Rect
    screen_keys: frozenset[str]

    def taps(self, point: tuple | None, state: str | None) -> bool:
        """Whether a coordinate tap was made from this Button."""
        return point == box_center(*self.rect) and state in self.screen_keys


_BRANCHES = ("steps", "then", "otherwise")  # in any action


def walk_steps(steps: list[dict]) -> Iterator[dict]:
    """Every step, including the ones inside conditions and loops."""
    for step in steps:
        yield step
        for branch in _BRANCHES:
            yield from walk_steps(step.get(branch) or [])


def template_refs(steps: list[dict]) -> set[str]:
    return {
        step[key]
        for step in walk_steps(steps)
        for key in _TEMPLATE_KEYS
        if isinstance(step.get(key), str) and step[key]
    }


def workflow_refs(steps: list[dict]) -> set[str]:
    return {
        step["workflow"]
        for step in walk_steps(steps)
        if isinstance(step.get("workflow"), str)
    }


def replace_refs(
    steps: list[dict], templates: Mapping[str, str], workflows: Mapping[str, str]
) -> list[dict]:
    """Copy steps with new names for the given templates and flows."""
    result = []
    for step in steps:
        step = dict(step)
        for key in _TEMPLATE_KEYS:
            if step.get(key) in templates:
                step[key] = templates[step[key]]
        if step.get("workflow") in workflows:
            step["workflow"] = workflows[step["workflow"]]
        for branch in _BRANCHES:
            if step.get(branch):
                step[branch] = replace_refs(step[branch], templates, workflows)
        result.append(step)
    return result


def steps_use(steps: list[dict], button: ButtonArea) -> bool:
    return any(
        button.key in (step.get(k) for k in _TEMPLATE_KEYS)
        or button.taps((step.get("x"), step.get("y")), step.get("expected_state"))
        or any(steps_use(step.get(branch) or [], button) for branch in _BRANCHES)
        for step in steps
    )


def move_steps(
    steps: list[dict], button: ButtonArea, rect: Rect, size: Size
) -> list[dict]:
    """Copy workflow steps with this Button's position changed to `rect`."""
    result = []
    for step in steps:
        step = dict(step)
        if step.get("template") == button.key and step.get("roi"):
            step["roi"] = list(search_area(rect, size))
        if button.taps((step.get("x"), step.get("y")), step.get("expected_state")):
            step["x"], step["y"] = box_center(*rect)
        for branch in _BRANCHES:
            if step.get(branch):
                step[branch] = move_steps(step[branch], button, rect, size)
        result.append(step)
    return result


def draft_uses(draft: FlowDraft, button: ButtonArea) -> bool:
    for item in draft.items:
        if isinstance(item, LockedStep):
            if steps_use([item.data], button):
                return True
            continue
        names = step_templates(draft.flow_id, item)
        if (
            button.key in names.values()
            or button.taps(item.point, names.get("check"))
            or steps_use(item.nested, button)
        ):
            return True
    return False


def move_in_draft(draft: FlowDraft, button: ButtonArea, rect: Rect, size: Size) -> None:
    for item in draft.items:
        if isinstance(item, LockedStep):
            (item.data,) = move_steps([item.data], button, rect, size)
            continue
        names = step_templates(draft.flow_id, item)
        if item.roi and names.get("target", names.get("check")) == button.key:
            item.roi = search_area(rect, size)
        if button.taps(item.point, names.get("check")):
            item.point = box_center(*rect)
        item.then_steps = move_steps(item.then_steps, button, rect, size)
        item.else_steps = move_steps(item.else_steps, button, rect, size)
        item.repeat_steps = move_steps(item.repeat_steps, button, rect, size)


def _drop_button(step: VisualStep, flow_id: str, button: ButtonArea) -> None:
    names = step_templates(flow_id, step)
    if names.get("target", names.get("check")) == button.key:
        step.roi = None
    if button.taps(step.point, names.get("check")):
        step.point = None
    step.refs = {role: name for role, name in step.refs.items() if name != button.key}
    for branch in ("then_steps", "else_steps", "repeat_steps"):
        setattr(
            step, branch, [_nested_without(d, button) for d in getattr(step, branch)]
        )


def _nested_without(data: dict, button: ButtonArea) -> dict:
    if not steps_use([data], button):
        return data
    step = nested_visual(data)
    if step is None:
        raise ValueError(
            f"Step '{data.get('id')}' uses this Button. Change it in its form first."
        )
    _drop_button(step, "", button)
    return nested_data(step, data)


def items_without(
    draft: FlowDraft, button: ButtonArea
) -> list[VisualStep | LockedStep]:
    """Copy the steps without this Button; the steps that used it need another one."""
    result = []
    for item in draft.items:
        if isinstance(item, LockedStep):
            if steps_use([item.data], button):
                raise ValueError(
                    f"Step '{item.data.get('id')}' was not made here and uses this "
                    "Button. Delete the step first."
                )
        else:
            item = deepcopy(item)
            _drop_button(item, draft.flow_id, button)
        result.append(item)
    return result


# The lists of steps inside a step, with the text to show for each one: fields of a
# `VisualStep` by kind, and keys of a workflow step by action.
BRANCHES = {
    "condition": {"then": "Then", "otherwise": "Else"},
    "loop": {"steps": "Steps"},
    "retry": {"steps": "Steps"},
}
VISUAL_BRANCHES = {
    "condition": {"then_steps": "Then", "else_steps": "Else"},
    "repeat": {"repeat_steps": "Steps"},
    "retry": {"repeat_steps": "Steps"},
}
# Where a nested step is: names of branches and positions in them, by turns.
BranchPath = tuple[str | int, ...]


def branches(step: VisualStep | dict) -> dict[str, str]:
    if isinstance(step, VisualStep):
        return VISUAL_BRANCHES.get(step.kind, {})
    return BRANCHES.get(step.get("action"), {})


def nested_at(step: VisualStep | dict, path: BranchPath) -> list[dict] | dict:
    """The branch or the nested step at a path inside a step."""
    found = step
    for part in path:
        if isinstance(found, VisualStep):
            found = getattr(found, part)
        elif isinstance(part, str):
            found = found.setdefault(part, [])
        else:
            found = found[part]
    return found


def steps_inside(
    step: VisualStep | dict, path: BranchPath = ()
) -> Iterator[tuple[BranchPath, dict]]:
    """Every step inside a step, with its path."""
    for name in branches(step):
        for position, nested in enumerate(nested_at(step, (name,))):
            at = (*path, name, position)
            yield at, nested
            yield from steps_inside(nested, at)


# ----- one nested step as the settings of a step ------------------------------------
#
# A nested step is always one workflow step, while a main tap is two. While it is
# being made, a missing key is a target that is not chosen yet, and an empty
# `expected_state` or `expected_next` is an extra area that is on but not chosen.

NESTED_ACTIONS: dict[StepKind, str] = {
    "tap_image": "tap_template",
    "tap_point": "tap",
    "tap_center": "tap_center",
    "press_key": "press_key",
    "wait_image": "wait_for",
    "wait": "wait",
    "condition": "condition",
    "repeat": "loop",
    "retry": "retry",
    "run_flow": "run_workflow",
}
_NESTED_KINDS = {action: kind for kind, action in NESTED_ACTIONS.items()}


def nested_visual(data: dict) -> VisualStep | None:
    """The settings of a nested step, or None when only the form can show them.

    Its images are all in `refs`: number 0 has no images of its own.
    """
    kind = _NESTED_KINDS.get(data.get("action"))
    if kind is None or data.get("retry_limit"):
        return None
    step = VisualStep(
        number=0,
        kind=kind,
        label=data.get("name", ""),
        enabled=data.get("enabled", True),
        threshold=data.get("threshold", 0.8),
        roi=tuple(data["roi"]) if data.get("roi") else None,
    )
    template, state = data.get("template"), data.get("expected_state")
    refs = {"target" if kind == "tap_image" else "check": template}
    if kind == "condition":
        step.wait_limit = data.get("timeout", 0.0)
        step.then_steps = data.get("then", [])
        step.else_steps = data.get("otherwise", [])
    elif kind == "retry":
        step.wait_limit = data.get("timeout", 0.0)
        step.go_on = data.get("on_failure") == "continue"
    else:
        step.timeout = data.get("timeout", 30.0)
    if kind in ("tap_image", "tap_point"):
        step.wait_limit = data.get("wait_limit", 0.0)
        if kind == "tap_image":
            step.has_check = state != template
        else:
            step.has_check = state == ""
            if "x" in data:
                step.point = (data["x"], data["y"])
        if step.has_check or kind == "tap_point":
            refs["check"] = state
        step.has_next = data.get("expected_next") is not None
        refs["next"] = data.get("expected_next")
    elif kind == "wait":
        step.seconds = data["seconds"]
    elif kind == "press_key":
        step.key = data["key"]
    elif kind in ("repeat", "retry"):
        step.count = data["count"]
        step.repeat_steps = data.get("steps", [])
    elif kind == "run_flow":
        step.workflow = data.get("workflow", "")
    step.refs = {role: name for role, name in refs.items() if name}
    return step


def nested_data(step: VisualStep, old: dict) -> dict:
    """The nested step `old` with these settings; other fields stay as they were."""
    action = NESTED_ACTIONS[step.kind]
    if old.get("action") == action:
        data = dict(old)
    else:
        data = {key: old[key] for key in ("id", "enabled") if key in old}
        data["action"] = action

    def put(key: str, value, default) -> None:
        if value != default or key in data:
            data[key] = value

    def choose(key: str, value) -> None:
        if value is None:
            data.pop(key, None)
        else:
            data[key] = value

    put("name", step.label, "")
    if step.kind in ("tap_image", "wait_image", "condition", "retry"):
        role = "target" if step.kind == "tap_image" else "check"
        choose("template", step.refs.get(role))
        put("threshold", step.threshold, 0.8)
        put("roi", list(step.roi) if step.roi else None, None)
    if step.kind in ("tap_image", "tap_point"):
        state = step.refs.get("check", "" if step.has_check else None)
        if step.kind == "tap_image" and not step.has_check:
            state = step.refs.get("target")
        choose("expected_state", state)
        choose("wait_limit", step.wait_limit or None)
        put(
            "expected_next",
            step.refs.get("next", "") if step.has_next else None,
            None,
        )
    if step.kind in ("tap_image", "tap_point", "wait_image"):
        put("timeout", step.timeout, 30.0)
    if step.kind == "tap_point":
        choose("x", step.point and step.point[0])
        choose("y", step.point and step.point[1])
    elif step.kind == "condition":
        choose("timeout", step.wait_limit or None)
        data["then"], data["otherwise"] = step.then_steps, step.else_steps
    elif step.kind == "wait":
        data["seconds"] = step.seconds
    elif step.kind == "press_key":
        data["key"] = step.key
    elif step.kind in ("repeat", "retry"):
        data["count"], data["steps"] = step.count, step.repeat_steps
        if step.kind == "retry":
            put("timeout", step.wait_limit, 0.0)
            put("on_failure", "continue" if step.go_on else "stop", "stop")
    elif step.kind == "run_flow":
        choose("workflow", step.workflow or None)
    return data


def new_step_ids(draft: FlowDraft, number: int) -> Iterator[str]:
    """IDs for steps inside step `number` that the flow does not use yet."""
    nested = [
        step
        for item in draft.items
        for step in ([item.data] if isinstance(item, LockedStep) else item.nested)
    ]
    taken = {step.get("id") for step in walk_steps(nested)}
    names = (f"s{number:02d}_step{index}" for index in count(1))
    return (name for name in names if name not in taken)


def step_data(flow_id: str, step: VisualStep) -> list[dict]:
    """Workflow step dicts generated for one visual step."""
    data = _enabled_step_data(flow_id, step)
    if not step.enabled:
        for part in data:
            part["enabled"] = False
    return data


def _enabled_step_data(flow_id: str, step: VisualStep) -> list[dict]:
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
    if step.kind in UNCHECKED_KINDS:
        direct: dict = {"id": f"{prefix}_center", "action": "tap_center"}
        if step.kind == "press_key":
            direct = {"id": f"{prefix}_key", "action": "press_key", "key": step.key}
        if label:
            direct["name"] = label
        return [direct]
    if step.kind == "run_flow":
        if not step.workflow:
            raise ValueError("Choose a flow to run.")
        call: dict = {
            "id": f"{prefix}_flow",
            "action": "run_workflow",
            "workflow": step.workflow,
        }
        if label:
            call["name"] = label
        return [call]
    if step.kind == "repeat":
        if not step.repeat_steps:
            raise ValueError("Add at least one step to repeat.")
        loop: dict = {
            "id": f"{prefix}_loop",
            "action": "loop",
            "count": int(step.count),
            "steps": list(step.repeat_steps),
        }
        if label:
            loop["name"] = label
        return [loop]
    if step.kind == "retry":
        if not SCREEN_THRESHOLD <= step.threshold <= 1:
            raise ValueError("Threshold must be between 0.80 and 1.00.")
        if not step.repeat_steps:
            raise ValueError("Add at least one step to try.")
        retry: dict = {
            "id": f"{prefix}_retry",
            "action": "retry",
            "template": step_templates(flow_id, step)["check"],
            "threshold": float(step.threshold),
            "timeout": float(step.wait_limit),
            "count": int(step.count),
            "steps": list(step.repeat_steps),
            "on_failure": "continue" if step.go_on else "stop",
        }
        if step.roi:
            retry["roi"] = list(step.roi)
        if label:
            retry["name"] = label
        return [retry]
    if step.kind == "condition":
        if not SCREEN_THRESHOLD <= step.threshold <= 1:
            raise ValueError("Threshold must be between 0.80 and 1.00.")
        cond: dict = {
            "id": f"{prefix}_cond",
            "action": "condition",
            "template": step_templates(flow_id, step)["check"],
            "threshold": float(step.threshold),
            "then": list(step.then_steps),
            "otherwise": list(step.else_steps),
        }
        if step.roi:
            cond["roi"] = list(step.roi)
        if step.wait_limit:
            cond["timeout"] = float(step.wait_limit)
        if label:
            cond["name"] = label
        return [cond]
    if not SCREEN_THRESHOLD <= step.threshold <= 1:
        raise ValueError("Threshold must be between 0.80 and 1.00.")
    names = step_templates(flow_id, step)
    timeout = float(step.timeout)
    if step.kind == "wait_image":
        wait = {
            "id": f"{prefix}_wait",
            "action": "wait_for",
            "template": names["check"],
            "timeout": timeout,
            "threshold": float(step.threshold),
        }
        if step.roi:
            wait["roi"] = list(step.roi)
        if label:
            wait["name"] = label
        return [wait]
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
        if step.roi:
            wait["roi"] = list(step.roi)
            tap["roi"] = list(step.roi)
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


def uses_screen(steps: list[dict]) -> bool:
    """Whether the steps depend on the device resolution."""
    neutral = ("wait", "loop", "run_workflow", "stop", *UNCHECKED_KINDS)
    return any(step.get("action") not in neutral for step in walk_steps(steps))


def copy_step(
    step: VisualStep, source_id: str, flow_id: str, number: int, private: set[str]
) -> tuple[VisualStep, dict[str, str]]:
    """Copy a step of flow `source_id` into flow `flow_id`.

    `private` holds the images that belong to a step rather than being shared. The
    second result maps the names of the images to create to the images to copy.
    """
    refs: dict[Role, str] = {}
    images: dict[str, str] = {}
    for role, name in step_templates(source_id, step).items():
        if name in private:
            images[template_name(flow_id, number, role)] = name
        else:
            refs[role] = name
    nested = {
        name: f"{flow_id}__s{number:02d}_step{index}"
        for index, name in enumerate(
            sorted(template_refs(step.nested) & private), start=1
        )
    }
    images |= {new: old for old, new in nested.items()}
    ids = count(1)

    def copy(steps: list[dict]) -> list[dict]:
        # Step IDs are unique in a workflow, so nested steps need new ones.
        result = deepcopy(replace_refs(steps, nested, {}))
        for inner in walk_steps(result):
            inner["id"] = f"s{number:02d}_step{next(ids)}"
        return result

    copied = replace(
        step,
        number=number,
        refs=refs,
        then_steps=copy(step.then_steps),
        else_steps=copy(step.else_steps),
        repeat_steps=copy(step.repeat_steps),
    )
    return copied, images


def step_owners(draft: FlowDraft) -> list[int]:
    """The index in `draft.items` that each step of the workflow belongs to."""
    return [
        index
        for index, item in enumerate(draft.items)
        for _ in (
            step_data(draft.flow_id, item) if isinstance(item, VisualStep) else (item,)
        )
    ]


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
        "max_steps": draft.max_steps,
        "steps": steps,
    }
    if draft.resolution is not None:
        data["resolution"] = list(draft.resolution)
    try:
        Workflow.model_validate(data)
    except ValidationError as exc:
        raise ValueError(str(exc)) from exc
    return data


def _roi(step) -> Rect | None:
    roi = getattr(step, "roi", None)
    return tuple(roi) if roi is not None else None


def _refs(flow_id: str, number: int, **names: str | None) -> dict[Role, str]:
    """Names that differ from the ones Flow Builder generates for this step."""
    return {
        role: name
        for role, name in names.items()
        if name is not None and name != template_name(flow_id, number, role)
    }


def _parse_pair(flow_id: str, number: int, wait, tap) -> VisualStep | None:
    if not (
        isinstance(wait, WaitFor)
        and _roi(wait) == _roi(tap)
        and wait.name in ("", tap.name)
        and wait.retry_limit == 0
        and wait.timeout == tap.timeout
        and wait.enabled == tap.enabled
        and not getattr(tap, "wait_limit", 0)  # only nested taps show this time
    ):
        return None
    has_next = tap.expected_next is not None
    if isinstance(tap, TapTemplate):
        if (
            wait.template == tap.template
            and wait.threshold == tap.threshold >= SCREEN_THRESHOLD
        ):
            has_check = tap.expected_state != tap.template
            return VisualStep(
                number=number,
                kind="tap_image",
                timeout=tap.timeout,
                threshold=tap.threshold,
                has_check=has_check,
                has_next=has_next,
                label=tap.name,
                refs=_refs(
                    flow_id,
                    number,
                    target=tap.template,
                    check=tap.expected_state if has_check else None,
                    next=tap.expected_next,
                ),
                roi=_roi(tap),
            )
    elif isinstance(tap, Tap) and (
        wait.template == tap.expected_state
        and wait.threshold == SCREEN_THRESHOLD
    ):
        return VisualStep(
            number=number,
            kind="tap_point",
            timeout=tap.timeout,
            point=(tap.x, tap.y),
            has_next=has_next,
            label=tap.name,
            refs=_refs(
                flow_id, number, check=tap.expected_state, next=tap.expected_next
            ),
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
        elif match and match.group(2) == "center" and isinstance(step, TapCenter):
            parsed = VisualStep(
                number=int(match.group(1)), kind="tap_center", label=step.name
            )
        elif match and match.group(2) == "key" and isinstance(step, PressKey):
            parsed = VisualStep(
                number=int(match.group(1)),
                kind="press_key",
                key=step.key,
                label=step.name,
            )
        elif match and match.group(2) == "flow" and isinstance(step, RunWorkflow):
            parsed = VisualStep(
                number=int(match.group(1)),
                kind="run_flow",
                workflow=step.workflow,
                label=step.name,
            )
        elif match and match.group(2) == "loop" and isinstance(step, Loop):
            parsed = VisualStep(
                number=int(match.group(1)),
                kind="repeat",
                count=step.count,
                repeat_steps=[s.model_dump(mode="json") for s in step.steps],
                label=step.name,
            )
        elif (
            match
            and match.group(2) == "cond"
            and isinstance(step, Condition)
            and SCREEN_THRESHOLD <= step.threshold <= 1
        ):
            parsed = VisualStep(
                number=int(match.group(1)),
                kind="condition",
                threshold=step.threshold,
                wait_limit=step.timeout,
                label=step.name,
                then_steps=[s.model_dump(mode="json") for s in step.then],
                else_steps=[s.model_dump(mode="json") for s in step.otherwise],
                refs=_refs(workflow.id, int(match.group(1)), check=step.template),
                roi=_roi(step),
            )
        elif (
            match
            and match.group(2) == "retry"
            and isinstance(step, Retry)
            and SCREEN_THRESHOLD <= step.threshold <= 1
        ):
            parsed = VisualStep(
                number=int(match.group(1)),
                kind="retry",
                threshold=step.threshold,
                wait_limit=step.timeout,
                count=step.count,
                go_on=step.on_failure == "continue",
                repeat_steps=[s.model_dump(mode="json") for s in step.steps],
                label=step.name,
                refs=_refs(workflow.id, int(match.group(1)), check=step.template),
                roi=_roi(step),
            )
        elif match and match.group(2) == "wait":
            number = int(match.group(1))
            follower = steps[index + 1] if index + 1 < len(steps) else None
            if follower is not None and follower.id == f"s{number:02d}_tap":
                parsed = _parse_pair(workflow.id, number, step, follower)
                consumed = 2
            elif (
                isinstance(step, WaitFor)
                and step.retry_limit == 0
                and step.threshold >= SCREEN_THRESHOLD
            ):
                parsed = VisualStep(
                    number=number,
                    kind="wait_image",
                    timeout=step.timeout,
                    threshold=step.threshold,
                    label=step.name,
                    refs=_refs(workflow.id, number, check=step.template),
                    roi=_roi(step),
                )
        if parsed is None:
            items.append(LockedStep(step.model_dump(mode="json")))
            index += 1
        else:
            parsed.enabled = step.enabled
            items.append(parsed)
            index += consumed
    return FlowDraft(
        flow_id=workflow.id,
        name=workflow.name,
        timeout=workflow.timeout,
        items=items,
        resolution=tuple(workflow.resolution) if workflow.resolution else None,
        max_steps=workflow.max_steps,
    )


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
    pattern = rf"{re.escape(flow_id)}__s\d{{2}}_(target|check|next|step\d{{1,3}})"
    return re.fullmatch(pattern, name) is not None


def locked_templates(draft: FlowDraft) -> set[str]:
    """Template names referenced by steps Flow Builder did not create."""
    return template_refs(
        [
            step
            for item in draft.items
            for step in ([item.data] if isinstance(item, LockedStep) else item.nested)
        ]
    )

"""Create validated template-based workflow steps without executing them."""

from pydantic import TypeAdapter

from slime_automation.engine.models import Workflow, WorkflowStep


def build_step(
    action: str,
    step_id: str,
    template: str,
    threshold: float,
    *,
    expected_state: str = "",
    expected_next: str = "",
    timeout: float = 30,
    retry_limit: int = 0,
):
    if action not in {"detect", "wait_for", "tap_template"}:
        raise ValueError("Choose a supported template action.")
    data = {
        "id": step_id,
        "action": action,
        "template": template,
        "threshold": threshold,
    }
    if action == "tap_template":
        if not expected_state:
            raise ValueError("A screen-state template is required before tapping.")
        data["expected_state"] = expected_state
        if expected_next:
            data["expected_next"] = expected_next
        data["timeout"] = timeout
    elif action == "wait_for":
        data["timeout"] = timeout
        data["retry_limit"] = retry_limit
    return TypeAdapter(WorkflowStep).validate_python(data)


def append_step(workflow: Workflow, step) -> Workflow:
    data = workflow.model_dump(mode="json")
    data["steps"].append(step.model_dump(mode="json"))
    return Workflow.model_validate(data)

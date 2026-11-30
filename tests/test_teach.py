import pytest

from slime_automation.engine.models import Workflow
from slime_automation.engine.teach import append_step, build_step


def base():
    return Workflow.model_validate(
        {
            "id": "w",
            "name": "test",
            "steps": [{"id": "existing", "action": "detect", "template": "home"}],
        }
    )


def test_build_and_append_template_action():
    step = build_step(
        "tap_template",
        "tap_daily",
        "daily",
        0.9,
        expected_state="home",
        expected_next="menu",
    )
    updated = append_step(base(), step)
    assert updated.steps[-1].template == "daily"
    assert updated.steps[-1].expected_state == "home"
    assert updated.steps[-1].expected_next == "menu"
    assert len(base().steps) == 1


def test_taught_wait_for_uses_retry_limit():
    step = build_step("wait_for", "wait_home", "home", 0.8, timeout=45, retry_limit=3)
    assert step.timeout == 45
    assert step.retry_limit == 3


def test_reject_duplicate_and_missing_guard():
    with pytest.raises(ValueError):
        build_step("tap_template", "tap", "daily", 0.8)
    with pytest.raises(ValueError):
        append_step(base(), build_step("detect", "existing", "home", 0.8))

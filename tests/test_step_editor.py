import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import pytest
from PySide6.QtWidgets import QApplication

from slime_automation.ui.dialogs.step_editor import StepEditor, StepFormError


def test_new_step_defaults_do_not_change_existing_steps(tmp_path, monkeypatch):
    import json

    app = QApplication.instance() or QApplication([])
    monkeypatch.chdir(tmp_path)
    prefs = tmp_path / ".slime-automation" / "preferences.json"
    prefs.parent.mkdir()
    prefs.write_text(
        json.dumps({"action_timeout": 42, "default_retry_limit": 3}), encoding="utf-8"
    )
    new = StepEditor()
    new.action.setCurrentText("wait_for")
    new.id.setText("new")
    new.template.setCurrentText("home")
    assert new.build_step()["timeout"] == 42
    assert new.build_step()["retry_limit"] == 3
    existing = StepEditor({"id": "old", "action": "wait_for", "template": "home"})
    assert existing.build_step()["timeout"] == 30
    assert existing.build_step()["retry_limit"] == 0
    new.close()
    existing.close()
    app.processEvents()


def test_edit_wait_for_uses_form_and_preserves_roi():
    app = QApplication.instance() or QApplication([])
    step = {
        "id": "wait_home",
        "name": "Wait",
        "action": "wait_for",
        "template": "home",
        "timeout": 10.0,
        "retry_limit": 2,
        "threshold": 0.9,
        "roi": [1, 2, 30, 40],
    }
    editor = StepEditor(step, template_names=["home"])
    editor.timeout.setValue(20)
    result = editor.build_step()
    assert result["timeout"] == 20
    assert result["roi"] == [1, 2, 30, 40]
    assert result["retry_limit"] == 2
    editor.close()
    app.processEvents()


def test_missing_template_and_screen_guard_rejected():
    app = QApplication.instance() or QApplication([])
    editor = StepEditor(
        {
            "id": "tap",
            "action": "tap_template",
            "template": "target",
            "expected_state": "home",
        },
        template_names=["target", "home"],
    )
    editor.state.setCurrentText("")
    with pytest.raises(StepFormError):
        editor.build_step()
    editor.close()
    app.processEvents()


def test_condition_keeps_existing_branches():
    app = QApplication.instance() or QApplication([])
    step = {
        "id": "branch",
        "action": "condition",
        "template": "home",
        "then": [{"id": "one", "action": "detect", "template": "home"}],
        "otherwise": [{"id": "two", "action": "wait", "seconds": 1.0}],
    }
    editor = StepEditor(step, template_names=["home"])
    result = editor.build_step()
    assert result["then"][0]["id"] == "one"
    assert result["otherwise"][0]["id"] == "two"
    editor.close()
    app.processEvents()


def test_unchanged_valid_precision_and_name_are_preserved():
    app = QApplication.instance() or QApplication([])
    step = {
        "id": "d",
        "name": "  Exact name  ",
        "action": "wait_for",
        "template": "home",
        "threshold": 0.87654,
        "timeout": 0.001234,
        "retry_limit": 0,
    }
    editor = StepEditor(step, template_names=["home"])
    result = editor.build_step()
    assert result["name"] == step["name"]
    assert result["threshold"] == step["threshold"]
    assert result["timeout"] == step["timeout"]
    editor.close()
    app.processEvents()


@pytest.mark.parametrize(
    "step",
    [
        {
            "id": "a",
            "action": "detect",
            "template": "home",
            "threshold": 0.77,
            "roi": [0, 0, 20, 25],
        },
        {
            "id": "a",
            "action": "wait_for",
            "template": "home",
            "threshold": 0.8,
            "timeout": 2.2,
            "retry_limit": 3,
        },
        {
            "id": "a",
            "action": "tap_template",
            "template": "target",
            "expected_state": "home",
            "expected_next": "next",
            "timeout": 15.0,
        },
        {"id": "a", "action": "tap", "expected_state": "home", "x": 0, "y": 25},
        {
            "id": "a",
            "action": "swipe",
            "expected_state": "home",
            "x1": 0,
            "y1": 1,
            "x2": 22,
            "y2": 33,
            "duration_ms": 500,
        },
        {"id": "a", "action": "wait", "seconds": 0.05},
        {
            "id": "a",
            "action": "condition",
            "template": "home",
            "then": [{"id": "b", "action": "stop"}],
            "otherwise": [],
        },
        {
            "id": "a",
            "action": "loop",
            "count": 2,
            "steps": [{"id": "b", "action": "stop"}],
        },
        {"id": "a", "action": "run_workflow", "workflow": "child"},
        {"id": "a", "action": "stop"},
    ],
)
def test_all_actions_round_trip_without_losing_values(step):
    from pydantic import TypeAdapter

    from slime_automation.engine.models import WorkflowStep

    app = QApplication.instance() or QApplication([])
    normalized = TypeAdapter(WorkflowStep).validate_python(step).model_dump(mode="json")
    editor = StepEditor(
        normalized, template_names=["home", "target", "next"], workflow_ids=["child"]
    )
    result = (
        TypeAdapter(WorkflowStep)
        .validate_python(editor.build_step())
        .model_dump(mode="json")
    )
    assert result == normalized
    editor.close()
    app.processEvents()


def test_action_change_requires_confirmation_before_discarding_branch(monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    app = QApplication.instance() or QApplication([])
    step = {
        "id": "condition",
        "action": "condition",
        "template": "home",
        "then": [{"id": "end", "action": "stop"}],
    }
    editor = StepEditor(step, template_names=["home"])
    editor.action.setCurrentText("detect")
    monkeypatch.setattr(
        QMessageBox, "question", lambda *args, **kwargs: QMessageBox.StandardButton.No
    )
    editor.validate_and_accept()
    assert editor.result() != editor.DialogCode.Accepted
    assert editor.branches["then"][0]["id"] == "end"
    editor.action.setCurrentText("condition")
    assert editor.build_step()["then"][0]["id"] == "end"
    editor.close()
    app.processEvents()


def test_condition_branch_edits_are_returned_to_parent_form(monkeypatch):
    from PySide6.QtWidgets import QDialog

    import slime_automation.ui.dialogs.step_order as module

    app = QApplication.instance() or QApplication([])

    class BranchEditor:
        def __init__(self, steps, *args, **kwargs):
            self.allow_empty = kwargs["allow_empty"]

        def exec(self):
            return QDialog.DialogCode.Accepted

        def steps(self):
            return [{"id": "found_step", "action": "detect", "template": "home"}]

    monkeypatch.setattr(module, "StepOrderDialog", BranchEditor)
    editor = StepEditor(
        {
            "id": "branch",
            "action": "condition",
            "template": "home",
            "then": [],
            "otherwise": [],
        },
        template_names=["home"],
    )
    editor.edit_branch("then")
    result = editor.build_step()
    assert result["then"][0]["id"] == "found_step"
    assert result["otherwise"] == []
    editor.close()
    app.processEvents()


def test_invalid_coordinate_text_is_reported_not_crash():
    app = QApplication.instance() or QApplication([])
    editor = StepEditor(
        {"id": "tap", "action": "tap", "expected_state": "home", "x": 1, "y": 2},
        template_names=["home"],
    )
    editor.coords["x"].setText("not a number")
    with pytest.raises(StepFormError):
        editor.build_step()
    editor.close()
    app.processEvents()

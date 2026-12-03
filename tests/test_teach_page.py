import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication

from slime_automation.storage.templates import Template
from slime_automation.storage.workflows import WorkflowStore
from slime_automation.ui.pages.teach import TeachPage


def test_teach_adds_validated_step_without_executing(tmp_path):
    app = QApplication.instance() or QApplication([])
    ws = WorkflowStore(tmp_path / "flows", tmp_path / "builtin")
    saved = ws.create(
        {
            "id": "w",
            "name": "Workflow",
            "steps": [{"id": "first", "action": "detect", "template": "home"}],
        }
    )

    class Templates:
        def list(self):
            return [Template("x", "home", "", 0.85, tmp_path / "home.png")]

    page = TeachPage(ws, Templates())
    page.workflow.setCurrentIndex(0)
    page.template.setCurrentIndex(0)
    page.step_id.setText("observe_home")
    page.add_step()
    updated = ws.read(saved.path)
    assert updated.steps[-1].id == "observe_home"
    assert updated.steps[-1].template == "home"
    assert "added" in page.status.text().lower()
    page.close()
    app.processEvents()


def test_teach_wait_for_uses_saved_defaults(tmp_path, monkeypatch):
    import json

    app = QApplication.instance() or QApplication([])
    monkeypatch.chdir(tmp_path)
    preferences = tmp_path / ".slime-automation" / "preferences.json"
    preferences.parent.mkdir()
    preferences.write_text(
        json.dumps({"action_timeout": 45, "default_retry_limit": 2}), encoding="utf-8"
    )
    ws = WorkflowStore(tmp_path / "flows", tmp_path / "builtin")
    saved = ws.create(
        {
            "id": "w",
            "name": "Workflow",
            "steps": [{"id": "first", "action": "detect", "template": "home"}],
        }
    )

    class Templates:
        def list(self):
            return [Template("x", "home", "", 0.85, tmp_path / "home.png")]

    page = TeachPage(ws, Templates())
    page.action.setCurrentIndex(page.action.findData("wait_for"))
    page.step_id.setText("wait_home")
    page.add_step()
    updated = ws.read(saved.path)
    assert updated.steps[-1].timeout == 45
    assert updated.steps[-1].retry_limit == 2
    assert updated.steps[0].id == "first"
    page.close()
    app.processEvents()


def test_teach_notifies_warning_when_nothing_selected(tmp_path):
    from slime_automation.ui.widgets.notifications import NotificationHost

    app = QApplication.instance() or QApplication([])
    ws = WorkflowStore(tmp_path / "flows", tmp_path / "builtin")

    class Templates:
        def list(self):
            return []

    page = TeachPage(ws, Templates())
    host = NotificationHost(page)
    page.add_step()
    bars = host.bars()
    assert [bar.level for bar in bars] == ["warning"]
    assert bars[0].text == page.status.text()
    page.close()
    app.processEvents()

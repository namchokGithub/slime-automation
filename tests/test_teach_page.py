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

import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from slime_automation.storage.workflows import WorkflowStore
from slime_automation.ui.pages.workflows import WorkflowsPage


def test_page_displays_valid_and_invalid_entries(tmp_path):
    app = QApplication.instance() or QApplication([])
    folder = tmp_path / "workflows"
    folder.mkdir()
    (folder / "ok.json").write_text(
        json.dumps(
            {
                "id": "valid",
                "name": "Example",
                "steps": [{"id": "d", "action": "detect", "template": "home"}],
            }
        ),
        encoding="utf-8",
    )
    (folder / "bad.json").write_text("{invalid", encoding="utf-8")
    page = WorkflowsPage(store=WorkflowStore(folder, tmp_path / "empty"))
    assert page.items.count() == 2
    good = next(i for i, entry in enumerate(page.entries) if entry.workflow)
    bad = 1 - good
    page.items.setCurrentRow(good)
    assert "Example" in page.details.text()
    assert page.export_button.isEnabled()
    page.items.setCurrentRow(bad)
    assert "Invalid" in page.details.text()
    assert not page.export_button.isEnabled()
    page.close()
    app.processEvents()


def test_main_window_uses_workflow_page():
    from slime_automation.ui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    window.navigation.setCurrentRow(2)
    assert window.pages.currentWidget() is window.workflows_page
    window.close()
    app.processEvents()


def test_page_import_and_export(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog

    app = QApplication.instance() or QApplication([])
    source = tmp_path / "source.json"
    source.write_text(
        json.dumps(
            {
                "id": "daily",
                "name": "Daily",
                "steps": [{"id": "d", "action": "detect", "template": "home"}],
            }
        ),
        encoding="utf-8",
    )
    destination = tmp_path / "output.json"
    page = WorkflowsPage(store=WorkflowStore(tmp_path / "saved", tmp_path / "empty"))
    monkeypatch.setattr(
        QFileDialog, "getOpenFileName", lambda *args, **kwargs: (str(source), "JSON")
    )
    monkeypatch.setattr(
        QFileDialog,
        "getSaveFileName",
        lambda *args, **kwargs: (str(destination), "JSON"),
    )
    page.import_workflow()
    assert page.items.count() == 1
    assert "imported" in page.status.text().lower()
    page.export_workflow()
    assert json.loads(destination.read_text(encoding="utf-8"))["id"] == "daily"
    page.export_workflow()
    assert "already exists" in page.status.text()
    page.close()
    app.processEvents()


def test_validation_reloads_changed_file(tmp_path):
    app = QApplication.instance() or QApplication([])
    root = tmp_path / "saved"
    root.mkdir()
    path = root / "workflow.json"
    path.write_text(
        json.dumps(
            {
                "id": "valid",
                "name": "Example",
                "steps": [{"id": "d", "action": "detect", "template": "home"}],
            }
        ),
        encoding="utf-8",
    )
    page = WorkflowsPage(store=WorkflowStore(root, tmp_path / "empty"))
    page.items.setCurrentRow(0)
    assert page.export_button.isEnabled()
    path.write_text("{broken", encoding="utf-8")
    page.validate_selected()
    assert "Validation failed" in page.status.text()
    assert not page.export_button.isEnabled()
    page.close()
    app.processEvents()


def test_builtin_is_read_only_but_can_duplicate(tmp_path):
    app = QApplication.instance() or QApplication([])
    folder = tmp_path / "builtin"
    folder.mkdir()
    (folder / "sample.json").write_text(
        json.dumps(
            {
                "id": "sample",
                "name": "Sample",
                "steps": [{"id": "d", "action": "detect", "template": "home"}],
            }
        ),
        encoding="utf-8",
    )
    page = WorkflowsPage(store=WorkflowStore(tmp_path / "saved", folder))
    page.items.setCurrentRow(0)
    assert not page.edit_button.isEnabled()
    assert not page.delete_button.isEnabled()
    page.duplicate_workflow()
    assert page.items.count() == 2
    assert page.selected().workflow.id == "sample_copy"
    assert page.edit_button.isEnabled()
    page.close()
    app.processEvents()

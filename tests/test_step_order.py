import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication

from slime_automation.ui.dialogs.step_order import StepOrderDialog


def test_step_order_moves_and_removes_without_mutating_source():
    app = QApplication.instance() or QApplication([])
    source = [
        {"id": "one", "action": "detect", "template": "a"},
        {"id": "two", "action": "detect", "template": "b"},
    ]
    dialog = StepOrderDialog(source)
    dialog.items.setCurrentRow(1)
    dialog.move_up()
    assert [s["id"] for s in dialog.steps()] == ["two", "one"]
    dialog.remove_current()
    assert [s["id"] for s in dialog.steps()] == ["one"]
    assert [s["id"] for s in source] == ["one", "two"]
    dialog.close()
    app.processEvents()


def test_order_dialog_adds_and_edits_steps_through_form(monkeypatch):
    from PySide6.QtWidgets import QDialog

    import slime_automation.ui.dialogs.step_editor as module

    app = QApplication.instance() or QApplication([])

    class Editor:
        counter = 0

        def __init__(self, step=None, *args, **kwargs):
            self.result_step = {
                "id": "edited" if step else "added",
                "action": "detect",
                "template": "home",
            }

        def exec(self):
            return QDialog.DialogCode.Accepted

    monkeypatch.setattr(module, "StepEditor", Editor)
    dialog = StepOrderDialog(
        [{"id": "one", "action": "detect", "template": "home"}], template_names=["home"]
    )
    dialog.items.setCurrentRow(0)
    dialog.edit_current()
    dialog.add_step()
    assert [step["id"] for step in dialog.steps()] == ["edited", "added"]
    dialog.close()
    app.processEvents()


def test_condition_branches_can_be_empty():
    app = QApplication.instance() or QApplication([])
    dialog = StepOrderDialog([], allow_empty=True)
    dialog.validate_and_accept()
    assert dialog.result() == dialog.DialogCode.Accepted
    dialog.close()
    app.processEvents()

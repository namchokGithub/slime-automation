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

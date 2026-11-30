"""Reorder or remove top-level workflow steps."""

import json

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
)


class StepOrderDialog(QDialog):
    def __init__(
        self,
        steps: list[dict],
        parent=None,
        *,
        allow_empty=False,
        template_names=(),
        workflow_ids=(),
        on_save=None,
    ):
        super().__init__(parent)
        self.allow_empty = allow_empty
        self.template_names = tuple(template_names)
        self.workflow_ids = tuple(workflow_ids)
        self.on_save = on_save
        self.setWindowTitle("Arrange workflow steps")
        self.resize(650, 500)
        layout = QVBoxLayout(self)
        info = QLabel(
            "Add or edit steps, then drag or use the buttons to arrange them. Changes are applied only when saved."
        )
        info.setWordWrap(True)
        layout.addWidget(info)
        self.items = QListWidget()
        self.items.setAccessibleName("Workflow steps")
        self.items.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.items.itemDoubleClicked.connect(self.edit_current)
        for step in steps:
            item = QListWidgetItem(f"{step['id']} · {step['action']}")
            item.setData(Qt.ItemDataRole.UserRole, json.dumps(step, ensure_ascii=False))
            self.items.addItem(item)
        layout.addWidget(self.items)
        edit_row = QHBoxLayout()
        for title, action in [
            ("Add step", self.add_step),
            ("Edit selected step", self.edit_current),
        ]:
            button = QPushButton(title)
            button.clicked.connect(action)
            edit_row.addWidget(button)
        layout.addLayout(edit_row)
        row = QHBoxLayout()
        for title, action in [
            ("Move up", self.move_up),
            ("Move down", self.move_down),
            ("Remove step", self.remove_current),
        ]:
            button = QPushButton(title)
            button.clicked.connect(action)
            row.addWidget(button)
        layout.addLayout(row)
        self.error = QLabel("")
        layout.addWidget(self.error)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save
            | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.validate_and_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _move(self, delta):
        row = self.items.currentRow()
        dest = row + delta
        if row < 0 or dest < 0 or dest >= self.items.count():
            return
        item = self.items.takeItem(row)
        self.items.insertItem(dest, item)
        self.items.setCurrentRow(dest)

    def add_step(self):
        from slime_automation.ui.dialogs.step_editor import StepEditor

        editor = StepEditor(
            parent=self,
            template_names=self.template_names,
            workflow_ids=self.workflow_ids,
        )
        if editor.exec() == QDialog.DialogCode.Accepted:
            step = editor.result_step
            item = QListWidgetItem(f"{step['id']} · {step['action']}")
            item.setData(Qt.ItemDataRole.UserRole, json.dumps(step, ensure_ascii=False))
            self.items.addItem(item)
            self.items.setCurrentItem(item)

    def edit_current(self, *_args):
        from slime_automation.ui.dialogs.step_editor import StepEditor

        item = self.items.currentItem()
        if not item:
            return
        editor = StepEditor(
            json.loads(item.data(Qt.ItemDataRole.UserRole)),
            self,
            template_names=self.template_names,
            workflow_ids=self.workflow_ids,
        )
        if editor.exec() == QDialog.DialogCode.Accepted:
            step = editor.result_step
            item.setText(f"{step['id']} · {step['action']}")
            item.setData(Qt.ItemDataRole.UserRole, json.dumps(step, ensure_ascii=False))

    def move_up(self):
        self._move(-1)

    def move_down(self):
        self._move(1)

    def remove_current(self):
        row = self.items.currentRow()
        if row >= 0:
            self.items.takeItem(row)

    def steps(self):
        return [
            json.loads(self.items.item(i).data(Qt.ItemDataRole.UserRole))
            for i in range(self.items.count())
        ]

    def validate_and_accept(self):
        if self.items.count() == 0 and not self.allow_empty:
            self.error.setText("A workflow must contain at least one step.")
            return
        if self.on_save:
            try:
                self.on_save(self.steps())
            except (ValueError, OSError) as exc:
                self.error.setText(str(exc))
                return
        self.accept()

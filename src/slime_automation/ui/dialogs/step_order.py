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
    def __init__(self, steps: list[dict], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Arrange workflow steps")
        self.resize(650, 500)
        layout = QVBoxLayout(self)
        info = QLabel(
            "Drag top-level steps or use the buttons. Changes are applied only when saved; nested steps can be edited in JSON."
        )
        info.setWordWrap(True)
        layout.addWidget(info)
        self.items = QListWidget()
        self.items.setAccessibleName("Workflow steps")
        self.items.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        for step in steps:
            item = QListWidgetItem(f"{step['id']} · {step['action']}")
            item.setData(Qt.ItemDataRole.UserRole, json.dumps(step, ensure_ascii=False))
            self.items.addItem(item)
        layout.addWidget(self.items)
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
        if self.items.count() == 0:
            self.error.setText("A workflow must contain at least one step.")
        else:
            self.accept()

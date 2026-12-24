"""Edit a flow's JSON; the dialog stays open until the text can be saved."""

import json
from collections.abc import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QLabel,
    QPlainTextEdit,
    QVBoxLayout,
)


class FlowJsonDialog(QDialog):
    def __init__(
        self, data: dict, on_save: Callable[[dict], None], parent=None
    ) -> None:
        super().__init__(parent)
        self.on_save = on_save
        self.setWindowTitle("Edit JSON")
        self.resize(700, 600)
        layout = QVBoxLayout(self)
        self.text = QPlainTextEdit(json.dumps(data, indent=2, ensure_ascii=False))
        self.text.setAccessibleName("Flow JSON")
        layout.addWidget(self.text)
        self.error = QLabel("")
        self.error.setWordWrap(True)
        self.error.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.error)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save
            | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.save)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def save(self) -> None:
        try:
            data = json.loads(self.text.toPlainText())
            if not isinstance(data, dict):
                raise TypeError("The JSON must be an object.")
            self.on_save(data)
        except (TypeError, ValueError, OSError) as exc:
            self.error.setText(str(exc))
            return
        self.accept()

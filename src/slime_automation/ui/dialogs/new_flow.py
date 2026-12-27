"""Name a new flow."""

import re

from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QVBoxLayout,
)

from slime_automation.engine.flow_builder import FLOW_ID_PATTERN


class NewFlowDialog(QDialog):
    """Single-step dialog for creating a flow with inline validation."""

    def __init__(
        self,
        taken_ids: set[str],
        parent=None,
        *,
        title: str = "New flow",
        flow_id: str = "",
        name: str = "",
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(380)
        self._taken = {item.casefold() for item in taken_ids}
        self.flow_id = ""
        self.flow_name = ""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(10)
        heading = QLabel(title)
        heading.setObjectName("sectionTitle")
        layout.addWidget(heading)
        form = QFormLayout()
        form.setSpacing(8)
        self.id_input = QLineEdit(flow_id)
        self.id_input.setPlaceholderText("e.g. daily_predator")
        self.name_input = QLineEdit(name)
        self.name_input.setMaxLength(120)
        self.name_input.setPlaceholderText("Optional display name")
        form.addRow("Flow ID", self.id_input)
        form.addRow("Flow name", self.name_input)
        layout.addLayout(form)
        self.warning = QLabel("")
        self.warning.setWordWrap(True)
        self.warning.setStyleSheet("color: #E06C75; font-size: 12px;")
        self.warning.hide()
        layout.addWidget(self.warning)
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        self.buttons.accepted.connect(self._submit)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        self.id_input.textChanged.connect(self._validate_live)
        self.id_input.setFocus()

    def _error_for(self, raw_id: str) -> str:
        flow_id = raw_id.strip()
        if not flow_id:
            return "Enter a Flow ID (letters, digits, '_' or '-', up to 64)."
        if not re.fullmatch(FLOW_ID_PATTERN, flow_id):
            return "Flow ID must be 1–64 letters, digits, '_' or '-'."
        if flow_id.casefold() in self._taken:
            return f"A workflow with ID '{flow_id}' already exists."
        return ""

    def _validate_live(self, text: str) -> None:
        if not text.strip():
            self.warning.hide()
            return
        error = self._error_for(text)
        if error:
            self.warning.setText(error)
            self.warning.show()
        else:
            self.warning.hide()

    def _submit(self) -> None:
        error = self._error_for(self.id_input.text())
        if error:
            self.warning.setText(error)
            self.warning.show()
            self.id_input.setFocus()
            return
        self.flow_id = self.id_input.text().strip()
        self.flow_name = self.name_input.text().strip() or self.flow_id
        self.accept()

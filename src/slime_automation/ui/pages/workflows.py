"""Browse, import, validate and export workflow JSON."""

import json
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from slime_automation.storage.templates import TemplateStore
from slime_automation.storage.workflows import WorkflowStore, WorkflowStoreError
from slime_automation.ui.dialogs.step_order import StepOrderDialog


class WorkflowsPage(QWidget):
    def __init__(
        self, store: WorkflowStore | None = None, templates: TemplateStore | None = None
    ) -> None:
        super().__init__()
        self.setWindowTitle("Workflows")
        self.setObjectName("workflowsPage")
        self.store = store or WorkflowStore(
            Path.cwd() / ".slime-automation" / "workflows", Path.cwd() / "workflows"
        )
        self.templates = templates or TemplateStore(
            Path.cwd() / ".slime-automation" / "templates"
        )
        self.entries = []
        outer = QVBoxLayout(self)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        outer.addWidget(scroll)
        content = QWidget()
        scroll.setWidget(content)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(24, 24, 24, 24)
        eyebrow = QLabel("WORKFLOW LIBRARY")
        eyebrow.setObjectName("eyebrow")
        layout.addWidget(eyebrow)
        title = QLabel("Workflows")
        title.setObjectName("pageTitle")
        layout.addWidget(title)
        subtitle = QLabel("Browse and validate workflows before using them.")
        subtitle.setWordWrap(True)
        layout.addWidget(subtitle)
        actions = QHBoxLayout()
        self.import_button = QPushButton("Import JSON")
        self.refresh_button = QPushButton("Refresh")
        self.export_button = QPushButton("Export JSON")
        self.import_button.clicked.connect(self.import_workflow)
        self.refresh_button.clicked.connect(self.refresh)
        self.export_button.clicked.connect(self.export_workflow)
        for button in (self.import_button, self.refresh_button, self.export_button):
            actions.addWidget(button)
        layout.addLayout(actions)
        editing = QHBoxLayout()
        self.new_button = QPushButton("New workflow")
        self.edit_button = QPushButton("Edit JSON")
        self.duplicate_button = QPushButton("Duplicate")
        self.delete_button = QPushButton("Delete")
        self.new_button.clicked.connect(self.new_workflow)
        self.edit_button.clicked.connect(self.edit_workflow)
        self.duplicate_button.clicked.connect(self.duplicate_workflow)
        self.delete_button.clicked.connect(self.delete_workflow)
        for button in (
            self.new_button,
            self.edit_button,
            self.duplicate_button,
            self.delete_button,
        ):
            editing.addWidget(button)
        layout.addLayout(editing)
        self.items = QListWidget()
        self.items.setAccessibleName("Workflow list")
        self.items.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.items.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.items.setMinimumHeight(180)
        self.items.currentRowChanged.connect(self.show_selected)
        layout.addWidget(self.items, 1)
        self.details = QLabel("Select a workflow to see its details.")
        self.details.setTextFormat(Qt.TextFormat.PlainText)
        self.details.setWordWrap(True)
        self.details.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
            | Qt.TextInteractionFlag.TextSelectableByKeyboard
        )
        layout.addWidget(self.details)
        self.validate_button = QPushButton("Validate selected")
        self.validate_button.clicked.connect(self.validate_selected)
        self.arrange_button = QPushButton("Edit / arrange steps")
        self.arrange_button.clicked.connect(self.arrange_workflow)
        controls = QHBoxLayout()
        controls.addWidget(self.validate_button)
        controls.addWidget(self.arrange_button)
        layout.addLayout(controls)
        self.status = QLabel("")
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        layout.addStretch()
        self.refresh()

    def refresh(self, *_args, selected: Path | None = None) -> None:
        current = selected or (
            self.entries[self.items.currentRow()].path
            if 0 <= self.items.currentRow() < len(self.entries)
            else None
        )
        try:
            self.entries = self.store.list()
        except OSError as exc:
            self.entries = []
            self.status.setText(f"Cannot read workflow library: {exc}")
        else:
            self.status.setText(
                f"{len(self.entries)} workflow file(s). Import a JSON file or select one to inspect."
            )
        self.items.clear()
        for entry in self.entries:
            if entry.workflow:
                label = f"{entry.workflow.name}  ·  {entry.workflow.id}"
            else:
                label = f"Invalid  ·  {entry.path.name}"
            self.items.addItem(
                label + ("  ·  Example" if entry.builtin else "  ·  Imported")
            )
        for index, entry in enumerate(self.entries):
            if entry.path == current:
                self.items.setCurrentRow(index)
                break
        self.show_selected()

    def selected(self):
        index = self.items.currentRow()
        return self.entries[index] if 0 <= index < len(self.entries) else None

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.refresh()

    def show_selected(self, *_args) -> None:
        entry = self.selected()
        self.export_button.setEnabled(bool(entry and entry.workflow))
        self.validate_button.setEnabled(entry is not None)
        self.duplicate_button.setEnabled(bool(entry and entry.workflow))
        self.edit_button.setEnabled(
            bool(entry and not entry.builtin and entry.workflow)
        )
        self.arrange_button.setEnabled(
            bool(entry and not entry.builtin and entry.workflow)
        )
        self.delete_button.setEnabled(bool(entry and not entry.builtin))
        if not entry:
            self.details.setText("Select a workflow to see its details.")
        elif not entry.workflow:
            self.details.setText(f"Invalid workflow\n{entry.path.name}\n{entry.error}")
        else:
            workflow = entry.workflow
            self.details.setText(
                f"{workflow.name}\nID: {workflow.id} · {len(workflow.steps)} top-level step(s) · limit {workflow.max_steps} steps · timeout {workflow.timeout:g}s\nStructure valid. Referenced templates and sub-workflows are not checked here."
            )

    def validate_selected(self) -> None:
        entry = self.selected()
        if not entry:
            return
        path = entry.path
        self.refresh(selected=path)
        current = self.selected()
        if current and current.workflow:
            self.status.setText(
                "Structure is valid. Referenced templates and sub-workflows are not checked."
            )
        elif current:
            self.status.setText("Validation failed. See details below the list.")
        else:
            self.status.setText("Workflow file is no longer available.")

    def import_workflow(self) -> None:
        filename, _ = QFileDialog.getOpenFileName(
            self, "Import workflow", "", "JSON files (*.json)"
        )
        if not filename:
            return
        try:
            entry = self.store.import_file(Path(filename))
        except WorkflowStoreError as exc:
            self.status.setText(str(exc))
            return
        self.refresh(selected=entry.path)
        self.status.setText(
            "Workflow imported. Structure is valid; references have not been checked."
        )

    def export_workflow(self) -> None:
        entry = self.selected()
        if not entry or not entry.workflow:
            return
        filename, _ = QFileDialog.getSaveFileName(
            self,
            "Export workflow",
            f"{entry.workflow.id}.json",
            "JSON files (*.json)",
            options=QFileDialog.Option.DontConfirmOverwrite,
        )
        if not filename:
            return
        try:
            self.store.export_file(entry.path, Path(filename))
        except WorkflowStoreError as exc:
            self.status.setText(str(exc))
            return
        self.status.setText("Workflow exported.")

    def _editor(
        self, data: dict, path: Path | None = None, expected: bytes | None = None
    ) -> None:
        dialog = QDialog(self)
        dialog.setWindowTitle("Edit workflow JSON" if path else "New workflow")
        dialog.resize(700, 600)
        layout = QVBoxLayout(dialog)
        info = QLabel(
            "Edit JSON and save after validation. Template references are not checked here."
        )
        info.setWordWrap(True)
        layout.addWidget(info)
        text = QPlainTextEdit(json.dumps(data, indent=2, ensure_ascii=False))
        text.setAccessibleName("Workflow JSON")
        layout.addWidget(text)
        error = QLabel("")
        error.setWordWrap(True)
        error.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(error)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save
            | QDialogButtonBox.StandardButton.Cancel
        )
        result = []

        def save():
            try:
                parsed = json.loads(text.toPlainText())
                entry = (
                    self.store.update(path, parsed, expected)
                    if path is not None
                    else self.store.create(parsed)
                )
            except (ValueError, WorkflowStoreError) as exc:
                error.setText(str(exc))
                return
            result.append(entry)
            dialog.accept()

        buttons.accepted.connect(save)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if dialog.exec() == QDialog.DialogCode.Accepted and result:
            self.refresh(selected=result[0].path)
            self.status.setText("Workflow saved. References have not been checked.")

    def new_workflow(self) -> None:
        self._editor(
            {
                "id": "new_workflow",
                "name": "New workflow",
                "steps": [
                    {"id": "first_step", "action": "detect", "template": "template_id"}
                ],
            }
        )

    def edit_workflow(self) -> None:
        entry = self.selected()
        if not entry or not entry.workflow or entry.builtin:
            return
        try:
            expected = entry.path.read_bytes()
            workflow = self.store.read(entry.path)
        except (OSError, WorkflowStoreError) as exc:
            self.status.setText(str(exc))
            return
        self._editor(workflow.model_dump(mode="json"), entry.path, expected)

    def duplicate_workflow(self) -> None:
        entry = self.selected()
        if not entry or not entry.workflow:
            return
        try:
            source = self.store.read(entry.path)
            data = source.model_dump(mode="json")
            existing = {item.workflow.id for item in self.store.list() if item.workflow}
            base = source.id[:70] + "_copy"
            identifier = base
            suffix = 2
            while identifier in existing:
                identifier = f"{base[:74]}_{suffix}"
                suffix += 1
            data["id"] = identifier
            data["name"] = source.name[:110] + " copy"
            created = self.store.create(data)
        except (WorkflowStoreError, OSError) as exc:
            self.status.setText(str(exc))
            return
        self.refresh(selected=created.path)
        self.status.setText("Workflow duplicated. References have not been checked.")

    def arrange_workflow(self) -> None:
        entry = self.selected()
        if not entry or not entry.workflow or entry.builtin:
            return
        try:
            expected = entry.path.read_bytes()
            workflow = self.store.read(entry.path)
        except (OSError, WorkflowStoreError) as exc:
            self.status.setText(str(exc))
            return
        data = workflow.model_dump(mode="json")
        try:
            template_names = [item.name for item in self.templates.list()]
            workflow_ids = [
                item.workflow.id for item in self.store.list() if item.workflow
            ]
        except OSError as exc:
            self.status.setText(f"Cannot read local references: {exc}")
            return

        def save_steps(steps):
            updated = dict(data)
            updated["steps"] = steps
            self.store.update(entry.path, updated, expected)

        dialog = StepOrderDialog(
            data["steps"],
            self,
            template_names=template_names,
            workflow_ids=workflow_ids,
            on_save=save_steps,
        )
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.refresh(selected=entry.path)
            self.status.setText("Workflow steps saved.")

    def delete_workflow(self) -> None:
        entry = self.selected()
        if not entry or entry.builtin:
            return
        try:
            expected = entry.path.read_bytes()
        except OSError as exc:
            self.status.setText(str(exc))
            return
        label = entry.workflow.name if entry.workflow else entry.path.name
        choice = QMessageBox.question(
            self,
            "Delete workflow",
            f"Delete {label}?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if choice != QMessageBox.StandardButton.Yes:
            return
        try:
            self.store.delete(entry.path, expected)
        except (OSError, WorkflowStoreError) as exc:
            self.status.setText(str(exc))
            return
        self.refresh()
        self.status.setText("Workflow deleted.")

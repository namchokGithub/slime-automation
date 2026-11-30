"""Browse, import, validate and export workflow JSON."""

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from slime_automation.storage.workflows import WorkflowStore, WorkflowStoreError


class WorkflowsPage(QWidget):
    def __init__(self, store: WorkflowStore | None = None) -> None:
        super().__init__()
        self.setWindowTitle("Workflows")
        self.setObjectName("workflowsPage")
        self.store = store or WorkflowStore(
            Path.cwd() / ".slime-automation" / "workflows", Path.cwd() / "workflows"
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
        layout.addWidget(self.validate_button)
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

    def show_selected(self, *_args) -> None:
        entry = self.selected()
        self.export_button.setEnabled(bool(entry and entry.workflow))
        self.validate_button.setEnabled(entry is not None)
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

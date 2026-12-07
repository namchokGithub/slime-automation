"""Build template-based steps without performing game input."""

from pathlib import Path

from PySide6.QtCore import QLocale, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from slime_automation.engine.teach import append_step, build_step
from slime_automation.storage.templates import TemplateStore
from slime_automation.storage.workflows import WorkflowStore, WorkflowStoreError
from slime_automation.ui.pages.settings import (
    read_creation_defaults,
    read_retry_default,
)
from slime_automation.ui.widgets.notifications import notify, strip_paths


class TeachPage(QWidget):
    navigate = Signal(str)

    def __init__(self, workflows=None, templates=None):
        super().__init__()
        self.setWindowTitle("Teach Mode")
        self.workflows = workflows or WorkflowStore(
            Path.cwd() / ".slime-automation" / "workflows", Path.cwd() / "workflows"
        )
        self.templates = templates or TemplateStore(
            Path.cwd() / ".slime-automation" / "templates"
        )
        outer = QVBoxLayout(self)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        outer.addWidget(scroll)
        content = QWidget()
        scroll.setWidget(content)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(24, 24, 24, 24)
        title = QLabel("Teach Mode")
        title.setObjectName("pageTitle")
        layout.addWidget(title)
        intro = QLabel(
            "Capture a screen on Devices, crop a template on Templates, then add a step here. Nothing is executed when you save."
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)
        row = QHBoxLayout()
        for label, destination in [
            ("Devices", "Devices"),
            ("Templates", "Templates"),
            ("Workflows", "Workflows"),
        ]:
            button = QPushButton(label)
            button.clicked.connect(
                lambda checked=False, name=destination: self.navigate.emit(name)
            )
            row.addWidget(button)
        layout.addLayout(row)
        refresh = QPushButton("Refresh workflows and templates")
        refresh.clicked.connect(self.refresh)
        layout.addWidget(refresh)
        form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.workflow = QComboBox()
        self.template = QComboBox()
        self.action = QComboBox()
        self.action.addItem("Detect template", "detect")
        self.action.addItem("Wait for template", "wait_for")
        self.action.addItem("Tap template (dry-run only in GUI)", "tap_template")
        self.action.currentIndexChanged.connect(self._action_changed)
        self.step_id = QLineEdit()
        self.step_id.setPlaceholderText("e.g. detect_daily")
        self.state = QComboBox()
        self.next_state = QComboBox()
        for combo in (
            self.workflow,
            self.template,
            self.action,
            self.state,
            self.next_state,
        ):
            combo.setSizeAdjustPolicy(
                QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
            )
            combo.setMinimumContentsLength(8)
        self.timeout = QDoubleSpinBox()
        self.timeout.setLocale(QLocale.c())
        self.timeout.setRange(0.01, 3600)
        self.timeout.setValue(
            read_creation_defaults(
                Path.cwd() / ".slime-automation" / "preferences.json"
            )[1]
        )
        self.timeout.setSuffix(" s")
        self.retry = QSpinBox()
        self.retry.setLocale(QLocale.c())
        self.retry.setRange(0, 10)
        self.retry.setValue(
            read_retry_default(Path.cwd() / ".slime-automation" / "preferences.json")
        )
        form.addRow("Editable workflow", self.workflow)
        form.addRow("Step ID", self.step_id)
        form.addRow("Action", self.action)
        form.addRow("Target template", self.template)
        form.addRow("Required screen before tap", self.state)
        form.addRow("Expected screen after tap (optional)", self.next_state)
        form.addRow("Timeout", self.timeout)
        form.addRow("Additional retries (wait-for)", self.retry)
        layout.addLayout(form)
        add = QPushButton("Add step to workflow")
        add.clicked.connect(self.add_step)
        layout.addWidget(add)
        self.status = QLabel(
            "Select an editable workflow and template. IDs must use letters, numbers, underscores or hyphens."
        )
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        layout.addStretch()
        self.refresh()
        self._action_changed()

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()

    def refresh(self):
        selected = self.workflow.currentData()
        selected_template = self.template.currentData()
        self.workflow.clear()
        self.template.clear()
        self.state.clear()
        self.next_state.clear()
        self.state.addItem("Select a screen template", None)
        self.next_state.addItem("None", None)
        try:
            self.entries = [
                entry
                for entry in self.workflows.list()
                if entry.workflow and not entry.builtin
            ]
            records = self.templates.list()
            for entry in self.entries:
                self.workflow.addItem(
                    f"{entry.workflow.name} · {entry.workflow.id}", str(entry.path)
                )
            for template in records:
                self.template.addItem(template.name, template.name)
                self.state.addItem(template.name, template.name)
                self.next_state.addItem(template.name, template.name)
            self.records = records
            for combo, value in (
                (self.workflow, selected),
                (self.template, selected_template),
            ):
                index = combo.findData(value)
                if index >= 0:
                    combo.setCurrentIndex(index)
        except OSError as exc:
            self.records = []
            self.status.setText(strip_paths(f"Could not load local data: {exc}"))

    def _action_changed(self):
        action = self.action.currentData()
        self.state.setEnabled(action == "tap_template")
        self.next_state.setEnabled(action == "tap_template")
        self.timeout.setEnabled(action in ("tap_template", "wait_for"))
        self.retry.setEnabled(action == "wait_for")

    def add_step(self):
        selected = self.workflow.currentData()
        name = self.template.currentData()
        if not selected or not name:
            notify(
                self,
                "Create or duplicate a workflow and save a template first.",
                "warning",
                status=self.status,
            )
            return
        matches = [
            item for item in self.records if item.name.casefold() == name.casefold()
        ]
        if len(matches) != 1:
            notify(
                self,
                "Template names must be unique before adding a step.",
                "warning",
                status=self.status,
            )
            return
        path = Path(selected)
        try:
            expected = path.read_bytes()
            workflow = self.workflows.read(path)
            step = build_step(
                self.action.currentData(),
                self.step_id.text().strip(),
                name,
                matches[0].threshold,
                expected_state=self.state.currentData() or "",
                expected_next=self.next_state.currentData() or "",
                timeout=self.timeout.value(),
                retry_limit=self.retry.value(),
            )
            changed = append_step(workflow, step)
            self.workflows.update(path, changed.model_dump(mode="json"), expected)
        except (OSError, WorkflowStoreError, ValueError) as exc:
            notify(self, f"Cannot add step: {exc}", "error", status=self.status)
            return
        notify(
            self,
            "Step added. Review and dry-run before real use.",
            "success",
            status=self.status,
        )

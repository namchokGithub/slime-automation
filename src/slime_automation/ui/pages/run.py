"""Select and run a saved workflow through the shared live runner."""

from pathlib import Path

from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from slime_automation.engine.flow_builder import (
    describe_step,
    from_workflow,
    step_owners,
)
from slime_automation.engine.models import Condition, Loop, Workflow
from slime_automation.engine.runner import StepProgress
from slime_automation.storage.bundles import BundleError
from slime_automation.storage.workflows import WorkflowEntry, WorkflowStoreError
from slime_automation.ui.pages.flow_builder import FlowBuilderPage
from slime_automation.ui.widgets.notifications import notify
from slime_automation.ui.widgets.run_steps import RunSteps

IDLE_ACTIVITY = "The result of the run will appear here."


class RunPage(QWidget):
    navigate = Signal(str)
    edit_requested = Signal(Path)

    def __init__(self, builder: FlowBuilderPage) -> None:
        super().__init__()
        self.setWindowTitle("Run")
        self.builder = builder

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        library = QWidget()
        library.setObjectName("runLibrary")
        library.setMinimumWidth(225)
        library.setMaximumWidth(340)
        library_box = QVBoxLayout(library)
        library_box.setContentsMargins(16, 20, 16, 16)
        header = QHBoxLayout()
        header.addWidget(self._label("Saved flows", "sectionTitle"), 1)
        self.build_button = QPushButton("Build a flow")
        self.build_button.clicked.connect(lambda: self.navigate.emit("Build Flow"))
        header.addWidget(self.build_button)
        library_box.addLayout(header)
        self.flows = QListWidget()
        self.flows.setObjectName("savedFlows")
        self.flows.setAccessibleName("Saved flows")
        self.flows.currentItemChanged.connect(self.update_controls)
        library_box.addWidget(self.flows, 1)
        self.library_hint = self._label(
            "Save a flow in Build Flow to run it here.", "hint"
        )
        library_box.addWidget(self.library_hint)
        self.import_button = QPushButton("Import…")
        self.import_button.setToolTip("Add a flow from an exported ZIP file.")
        self.import_button.clicked.connect(self.import_flow)
        self.export_button = QPushButton("Export…")
        self.export_button.setToolTip(
            "Save the selected flow and its images as a ZIP file."
        )
        self.export_button.clicked.connect(self.export_flow)
        files = QHBoxLayout()
        files.addWidget(self.import_button)
        files.addWidget(self.export_button)
        library_box.addLayout(files)
        layout.addWidget(library, 2)

        workspace = QWidget()
        workspace.setObjectName("runWorkspace")
        workspace_box = QVBoxLayout(workspace)
        workspace_box.setContentsMargins(0, 0, 0, 0)
        workspace_box.setSpacing(0)
        stage = QWidget()
        stage.setObjectName("runStageBody")
        stage_box = QVBoxLayout(stage)
        stage_box.setContentsMargins(24, 20, 24, 12)
        stage_box.setSpacing(12)
        controls = QWidget()
        controls.setObjectName("runControls")
        box = QVBoxLayout(controls)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(8)
        self.state = self._label("", "runState")
        self.state.setWordWrap(False)
        self.heading = self._label("", "runTitle")
        title_row = QHBoxLayout()
        title_row.addWidget(self.heading, 1)
        title_row.addWidget(self.state, alignment=Qt.AlignmentFlag.AlignTop)
        box.addLayout(title_row)
        self.details = self._label("", "runDetails")
        box.addWidget(self.details)
        buttons = QHBoxLayout()
        self.start_button = QPushButton("Run flow")
        self.start_button.setObjectName("primaryButton")
        self.start_button.clicked.connect(self.start)
        self.stop_button = QPushButton("Stop run")
        self.stop_button.setObjectName("dangerButton")
        self.stop_button.clicked.connect(builder.stop)
        self.connect_button = QPushButton("Connect a device")
        self.connect_button.clicked.connect(lambda: self.navigate.emit("Connect"))
        self.edit_button = QPushButton("Edit flow")
        self.edit_button.clicked.connect(self.edit)
        for button in (
            self.start_button,
            self.stop_button,
            self.connect_button,
            self.edit_button,
        ):
            buttons.addWidget(button)
        buttons.addStretch(1)
        box.addLayout(buttons)
        self.hint = self._label("", "hint")
        box.addWidget(self.hint)
        stage_box.addWidget(controls)
        self.steps = RunSteps()
        stage_box.addWidget(self.steps, 1)
        workspace_box.addWidget(stage, 1)

        activity = QWidget()
        activity.setObjectName("runActivity")
        activity_box = QVBoxLayout(activity)
        activity_box.setContentsMargins(24, 14, 24, 16)
        status_row = QHBoxLayout()
        status_row.addWidget(self._label("Run activity", "sectionTitle"))
        status_row.addStretch(1)
        self.elapsed = self._label("", "hint")
        status_row.addWidget(self.elapsed)
        self.result = self._label("Idle", "runState")
        self._set_state(self.result, "Idle", "neutral")
        status_row.addWidget(self.result)
        activity_box.addLayout(status_row)
        self.activity = self._label(IDLE_ACTIVITY, "hint")
        activity_box.addWidget(self.activity)
        self.failure_image = QPushButton("View failure image")
        self.failure_image.clicked.connect(builder.view_diagnostic)
        activity_box.addWidget(self.failure_image, alignment=Qt.AlignmentFlag.AlignLeft)
        workspace_box.addWidget(activity)
        layout.addWidget(workspace, 5)

        self.shown: Workflow | None = None  # the flow in the step list
        self.owners: list[int] = []
        self.names: tuple[dict[str, str], dict[str, str]] = ({}, {})
        self.position = ""
        self.branch = ""
        self.has_result = False
        builder.running_changed.connect(self._running_changed)
        builder.step_progress.connect(self._show_progress)
        builder.activity_changed.connect(self._show_activity)
        builder.elapsed_changed.connect(self._show_elapsed)
        self.refresh()

    @staticmethod
    def _label(text: str, name: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName(name)
        label.setWordWrap(True)
        label.setTextFormat(Qt.TextFormat.PlainText)
        return label

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self.builder.run_worker is None:
            self.refresh()

    def _entry(self) -> WorkflowEntry | None:
        item = self.flows.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item is not None else None

    def refresh(self, flow_id: str | None = None) -> None:
        """Read the saved flows again; select `flow_id` or keep the selection."""
        previous = self._entry()
        try:
            entries = [
                entry
                for entry in self.builder.workflows.list()
                if entry.workflow is not None and not entry.builtin
            ]
            entries.sort(
                key=lambda entry: entry.workflow.name.casefold() if entry.workflow else ""
            )
        except OSError as exc:
            entries = []
            notify(self, f"Cannot read workflows: {exc}", "error", status=self.activity)
        with QSignalBlocker(self.flows):
            self.flows.clear()
            for entry in entries:
                workflow = entry.workflow
                if workflow is None:
                    continue
                item = QListWidgetItem(workflow.name)
                item.setToolTip(workflow.id)
                item.setData(Qt.ItemDataRole.UserRole, entry)
                self.flows.addItem(item)
                if previous is not None and entry.path == previous.path:
                    self.flows.setCurrentItem(item)
            for row in range(self.flows.count()):
                if self.flows.item(row).toolTip() == flow_id:
                    self.flows.setCurrentRow(row)
            if self.flows.currentItem() is None and self.flows.count():
                self.flows.setCurrentRow(0)
        self.library_hint.setVisible(not self.flows.count())
        self.update_controls()

    def update_controls(self) -> None:
        entry = self._entry()
        worker = self.builder.run_worker
        workflow = worker.workflow if worker else (entry.workflow if entry else None)
        serial = (
            worker.serial if worker else self.builder.devices.device_list.currentData()
        )
        busy = (
            self.builder.busy
            or self.builder.devices.busy
            or self.builder.is_other_busy()
        )
        if workflow != self.shown:
            self._show_flow(workflow)
        self.heading.setText(workflow.name if workflow else "Run a flow")
        if workflow:
            count = len(self.steps.rows)  # the steps Build Flow shows
            steps = f"{count} {'step' if count == 1 else 'steps'}"
            self.details.setText(
                f"{serial or 'No device selected'}   ·   {steps}   ·   {workflow.timeout:g} s limit"
            )
        else:
            self.details.clear()
        if worker is not None:
            state = "Running" if self.builder.stop_button.isEnabled() else "Stopping"
        else:
            state = "Ready" if serial else "Device required"
        self._set_state(self.state, state, "success" if state == "Ready" else "neutral")
        self.state.setVisible(workflow is not None)
        self.hint.setText(
            "Save a flow to get started."
            if workflow is None
            else "Select an online device to start."
            if not serial
            else "A device operation is in progress."
            if busy and not worker
            else "The flow checks the expected screen before sending input."
        )
        self.flows.setEnabled(worker is None)
        self.import_button.setEnabled(worker is None and not busy)
        self.export_button.setEnabled(
            entry is not None and worker is None and not busy
        )
        self.start_button.setVisible(
            worker is None and bool(serial) and workflow is not None
        )
        self.start_button.setEnabled(not busy)
        self.stop_button.setVisible(worker is not None)
        self.stop_button.setEnabled(self.builder.stop_button.isEnabled())
        self.connect_button.setVisible(not serial)
        self.edit_button.setVisible(entry is not None and worker is None)
        self.edit_button.setEnabled(not busy)
        self.failure_image.setVisible(
            worker is None
            and self.has_result
            and self.builder.diagnostic_record is not None
        )

    # ----- progress -------------------------------------------------------------

    def _show_flow(self, workflow: Workflow | None) -> None:
        """List a flow's steps and clear the result of the last run."""
        self.shown = workflow
        self.has_result = False
        self.position = ""
        self.elapsed.clear()
        self.activity.setText(IDLE_ACTIVITY)
        self._set_state(self.result, "Idle", "neutral")
        if workflow is None:
            self.owners = []
            self.steps.show_steps([])
            return
        draft = from_workflow(workflow)
        self.owners = step_owners(draft)
        self.names = self.builder.step_names()
        self.steps.show_steps(self.builder.step_overview(draft))

    def _running_changed(self, running: bool) -> None:
        if running:
            self._show_flow(self.builder.run_worker.workflow)
            self.refresh(self.shown.id)
        else:
            self.update_controls()

    def _show_elapsed(self, text: str) -> None:
        if self.builder.run_worker is not None:
            self.elapsed.setText(text)
            self.steps.tick()

    def _where(self, progress: StepProgress) -> list[str]:
        """The rounds, branches, and flows around a nested step."""
        parts = []
        for step, number in progress.within:
            if isinstance(step, Loop):
                parts.append(f"Round {number} of {step.count}")
            elif isinstance(step, Condition):
                parts.append("Then" if number else "Else")
            else:
                parts.append(self.names[1].get(step.workflow, step.workflow))
        return parts

    def _show_progress(self, progress: StepProgress) -> None:
        index = self.owners[progress.index]
        where = self._where(progress)
        # A main step made of one engine step is already described by its title.
        nested = progress.within and progress.within[-1][0] is not progress.step
        if nested or self.owners.count(index) > 1:
            where.append(
                describe_step(progress.step.model_dump(mode="json"), *self.names)
            )
        if index != self.steps.current:
            self._leave_step()
        self.steps.advance(index, " · ".join(where))
        self.branch = where[0] if progress.within else ""
        # Row numbers are not positions once steps are reordered, so add the name.
        name = self.steps.rows[index].title.text().partition(" · ")[2]
        self.position = f"Step {index + 1} of {len(self.steps.rows)} ({name})"
        if self.builder.stop_button.isEnabled():
            self.activity.setText(self.position)

    def _leave_step(self) -> None:
        """Mark the running step as done, keeping its last round or branch."""
        self.steps.finish("success", self.branch)

    def _show_activity(self, state: str, message: str) -> None:
        if state == "running":
            message = self.position or message
        elif state == "completed":
            self._leave_step()
            count = sum(row.state != "disabled" for row in self.steps.rows)
            message = f"{message} {count} of {count} steps done."
        elif state in ("failed", "stopped"):
            self.steps.finish("error" if state == "failed" else "stopped")
            if self.position:
                message = f"{self.position}: {message}"
        self.has_result = state in ("completed", "failed", "stopped")
        self.activity.setText(message)
        tone = {"completed": "success", "failed": "error"}.get(state, "neutral")
        self._set_state(self.result, state.title(), tone)
        self.update_controls()

    @staticmethod
    def _set_state(label: QLabel, text: str, tone: str) -> None:
        label.setText(text)
        if label.property("tone") != tone:
            label.setProperty("tone", tone)
            label.style().unpolish(label)
            label.style().polish(label)

    def start(self) -> None:
        entry = self._entry()
        if entry is not None:
            self.builder.run_saved_flow(entry.path, self.activity)

    def edit(self) -> None:
        entry = self._entry()
        if entry is not None:
            self.edit_requested.emit(entry.path)

    # These report without the activity line, which keeps the last run result.

    def import_flow(self) -> None:
        source = self.builder.ask_import_path(self)
        if source is None:
            return
        try:
            entry, message, level = self.builder.add_flow_file(source)
        except (BundleError, WorkflowStoreError, OSError) as exc:
            notify(self, f"Not imported: {exc}", "error")
            return
        self.refresh()
        for row in range(self.flows.count()):
            item = self.flows.item(row)
            if item.data(Qt.ItemDataRole.UserRole).path == entry.path:
                self.flows.setCurrentItem(item)
        notify(self, message, level)

    def export_flow(self) -> None:
        entry = self._entry()
        if entry is None or entry.workflow is None:
            return
        flow_id = entry.workflow.id
        destination = self.builder.ask_export_path(self, flow_id)
        if destination is None:
            return
        try:
            self.builder.export_saved_flow(entry.path, destination)
        except (BundleError, WorkflowStoreError) as exc:
            notify(self, f"Not exported: {exc}", "error")
            return
        message = f"Exported '{flow_id}' with its images."
        if self.builder.dirty and self.builder.entry_path == entry.path:
            notify(
                self,
                f"{message} Unsaved changes in Build Flow are not included.",
                "warning",
            )
        else:
            notify(self, message, "success")

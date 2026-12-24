"""Dashboard for explicitly started, input-free workflow dry runs."""

import logging
import time
from contextlib import suppress
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

from PySide6.QtCore import QThread, QTimer, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from slime_automation.adb.client import AdbClient
from slime_automation.engine.adapter import AdbVisionDevice
from slime_automation.engine.dryrun import DryRunError, prepare_dry_run
from slime_automation.engine.retry_observe import inspect_retry
from slime_automation.engine.retry_state import RetryState
from slime_automation.engine.runner import (
    WorkflowRunner,
    WorkflowStopped,
)
from slime_automation.storage.templates import Template, TemplateStore, describe_refs
from slime_automation.storage.workflows import WorkflowStore, WorkflowStoreError
from slime_automation.ui.dialogs.diagnostic import DiagnosticRecord, DiagnosticViewer
from slime_automation.ui.widgets.notifications import notify

logger = logging.getLogger("slime_automation.dashboard")


class DryRunWorker(QThread):
    progress = Signal(str, str, int)
    outcome = Signal(str, str)
    diagnostic = Signal(bytes, str, str)
    detection = Signal(object)

    def __init__(
        self, adapter, workflow, serial, children, parent=None, *, poll_interval=0.25
    ):
        super().__init__(parent)
        self.workflow, self.serial = workflow, serial
        self.current_step_id = ""
        self.runner = WorkflowRunner(
            adapter,
            children,
            on_step=self._step_started,
            on_detection=self.detection.emit,
            poll_interval=poll_interval,
        )

    def _step_started(self, step_id, action, count):
        self.current_step_id = step_id
        self.progress.emit(step_id, action, count)

    def run(self):
        try:
            self.runner.run(self.workflow, self.serial, dry_run=True)
        except WorkflowStopped:
            self.outcome.emit("stopped", "Dry run stopped.")
        except Exception as exc:  # noqa: BLE001 - report worker errors without crashing Qt
            if self.runner.last_diagnostic:
                self.diagnostic.emit(
                    self.runner.last_diagnostic, self.current_step_id, str(exc)
                )
            self.outcome.emit("failed", str(exc) or "Dry run failed.")
        else:
            self.outcome.emit("completed", "Dry run completed.")


class RetryCheckWorker(QThread):
    outcome = Signal(str, str)

    def __init__(self, operation, parent=None):
        super().__init__(parent)
        self.operation = operation

    def run(self):
        try:
            if self.isInterruptionRequested():
                self.outcome.emit("stopped", "Retry check stopped. No action sent.")
                return
            state = self.operation()
            if self.isInterruptionRequested():
                self.outcome.emit("stopped", "Retry check stopped. No action sent.")
                return
            labels = {
                RetryState.AVAILABLE: "Retry appears available",
                RetryState.EXHAUSTED: "Retry appears exhausted",
                RetryState.AMBIGUOUS: "Ambiguous: both retry states match",
                RetryState.UNKNOWN: "Unknown: result or retry state not detected",
            }
            self.outcome.emit(
                "completed",
                labels[state]
                + ". No action sent; templates are not yet calibrated for live use.",
            )
        except Exception as exc:  # noqa: BLE001 - report worker errors without crashing Qt
            self.outcome.emit("failed", f"Retry check failed: {exc}. No action sent.")


class DashboardPage(QWidget):
    idle = Signal()
    diagnostic_changed = Signal(object)

    def __init__(
        self,
        devices,
        workflows=None,
        templates=None,
        *,
        adapter_factory=None,
        preferences=None,
        diagnostics_directory: Path | None = None,
        retry_inspector=None,
    ):
        super().__init__()
        self.setWindowTitle("Dry run & retry check")
        self.devices = devices
        self.workflows = workflows or WorkflowStore(
            Path.cwd() / ".slime-automation" / "workflows", Path.cwd() / "workflows"
        )
        self.records: list[Template] = []
        self.templates = templates or TemplateStore(
            Path.cwd() / ".slime-automation" / "templates"
        )
        self.adapter_factory = adapter_factory
        self.preferences = preferences or (lambda: (0.25, True))
        self.retry_inspector = retry_inspector or (
            lambda executable, serial, records, multi: inspect_retry(
                AdbClient(executable), serial, records, multi_scale=multi
            )
        )
        self.diagnostics_directory = (
            diagnostics_directory or Path.cwd() / ".slime-automation" / "diagnostics"
        )
        self.is_live_busy = lambda: False
        self.worker = None
        self.diagnostic_record = None
        self.started = 0.0
        outer = QVBoxLayout(self)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        outer.addWidget(scroll)
        content = QWidget()
        scroll.setWidget(content)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(32, 28, 32, 28)
        title = QLabel("Dry run & retry check")
        title.setObjectName("pageTitle")
        layout.addWidget(title)
        intro = QLabel("Run a workflow without sending game input.")
        intro.setObjectName("intro")
        layout.addWidget(intro)
        self.device = QLabel("Select a device on the Connect page.")
        self.device.setWordWrap(True)
        layout.addWidget(self.device)
        self.workflow_select = QComboBox()
        self.workflow_select.setAccessibleName("Workflow to test")
        layout.addWidget(self.workflow_select)
        self.refresh_button = QPushButton("Refresh workflows")
        self.refresh_button.clicked.connect(self.refresh)
        layout.addWidget(self.refresh_button)
        buttons = QHBoxLayout()
        self.start_button = QPushButton("Start dry run")
        self.pause_button = QPushButton("Pause")
        self.resume_button = QPushButton("Resume")
        self.stop_button = QPushButton("Stop")
        for button in (
            self.start_button,
            self.pause_button,
            self.resume_button,
            self.stop_button,
        ):
            buttons.addWidget(button)
        self.start_button.clicked.connect(self.start)
        self.pause_button.clicked.connect(self.pause)
        self.resume_button.clicked.connect(self.resume)
        self.stop_button.clicked.connect(self.cancel)
        layout.addLayout(buttons)
        self.retry_button = QPushButton("Check retry state (read-only)")
        self.retry_button.clicked.connect(self.check_retry)
        layout.addWidget(self.retry_button)
        self.status = QLabel("Ready. Dry runs do not tap or swipe.")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.step = QLabel("Current step: —")
        self.step.setWordWrap(True)
        layout.addWidget(self.step)
        layout.addWidget(QLabel("Image checks for this run (last 300)"))
        self.results = QPlainTextEdit()
        self.results.setReadOnly(True)
        self.results.setAccessibleName("Image detection results")
        self.results.setPlaceholderText(
            "Image check results appear here during a dry run."
        )
        self.results.setMinimumHeight(100)
        self.results.setMaximumHeight(150)
        self.results.document().setMaximumBlockCount(300)
        layout.addWidget(self.results)
        self.diagnostic_label = QLabel("No diagnostic screenshot for this run.")
        self.diagnostic_label.setWordWrap(True)
        layout.addWidget(self.diagnostic_label)
        self.diagnostic_button = QPushButton("View diagnostic screenshot")
        self.diagnostic_button.setEnabled(False)
        self.diagnostic_button.clicked.connect(self.view_diagnostic)
        layout.addWidget(self.diagnostic_button)
        self.duration = QLabel("Elapsed: 0.0 s")
        layout.addWidget(self.duration)
        layout.addStretch()
        self.timer = QTimer(self)
        self.timer.setInterval(200)
        self.timer.timeout.connect(self._tick)
        self.refresh()
        self._controls(False)

    @property
    def busy(self):
        return self.worker is not None

    def showEvent(self, event):
        super().showEvent(event)
        if not self.busy:
            self.refresh()
        serial = self.devices.device_list.currentData()
        self.device.setText(
            f"Selected device: {serial}"
            if serial
            else "Select a device on the Connect page."
        )

    def refresh(self):
        previous = self.workflow_select.currentData()
        self.workflow_select.clear()
        try:
            self.entries = [entry for entry in self.workflows.list() if entry.workflow]
            for entry in self.entries:
                self.workflow_select.addItem(
                    f"{entry.workflow.name} · {entry.workflow.id}", str(entry.path)
                )
            index = self.workflow_select.findData(previous)
            if index >= 0:
                self.workflow_select.setCurrentIndex(index)
        except OSError as exc:
            notify(self, f"Cannot read workflows: {exc}", "error", status=self.status)

    def _controls(self, running, paused=False):
        self.start_button.setEnabled(not running and not self.is_live_busy())
        self.refresh_button.setEnabled(not running)
        self.workflow_select.setEnabled(not running)
        self.pause_button.setEnabled(running and not paused)
        self.resume_button.setEnabled(running and paused)
        self.stop_button.setEnabled(running)
        self.retry_button.setEnabled(not running and not self.is_live_busy())

    def check_retry(self):
        if self.busy:
            return
        if self.devices.busy or self.is_live_busy():
            notify(
                self,
                "Wait for the current device operation to finish.",
                "warning",
                status=self.status,
            )
            return
        self._reset_results()
        serial = self.devices.device_list.currentData()
        if not serial:
            notify(
                self,
                "Select an online device on Connect first.",
                "warning",
                status=self.status,
            )
            return
        try:
            records = self.templates.list()
            _, multi_scale = self.preferences()
        except (OSError, ValueError) as exc:
            notify(self, str(exc), "error", status=self.status)
            return
        executable = self.devices.adb_path.text()
        self.worker = RetryCheckWorker(
            lambda: self.retry_inspector(executable, serial, records, multi_scale), self
        )
        self.worker.outcome.connect(self._outcome)
        self.worker.finished.connect(self._finished)
        self.devices.setEnabled(False)
        self._controls(True)
        self.pause_button.setEnabled(False)
        self.resume_button.setEnabled(False)
        self.started = time.monotonic()
        self.step.setText("Current step: checking retry state")
        self.status.setText("Checking one screenshot; no game input is sent.")
        self.timer.start()
        self.worker.start()

    def start(self):
        if self.busy:
            return
        if self.devices.busy or self.is_live_busy():
            notify(
                self,
                "Wait for the current device operation to finish.",
                "warning",
                status=self.status,
            )
            return
        self._reset_results()
        serial = self.devices.device_list.currentData()
        selected = self.workflow_select.currentData()
        if not serial or not selected:
            notify(
                self,
                "Select an online device on Connect and a workflow here.",
                "warning",
                status=self.status,
            )
            return
        try:
            root = self.workflows.read(Path(selected))
            entries = self.workflows.list()
            flows = {}
            for entry in entries:
                if entry.workflow:
                    if entry.workflow.id in flows:
                        raise DryRunError(f"Duplicate workflow ID: {entry.workflow.id}")
                    flows[entry.workflow.id] = entry.workflow
            self.records = self.templates.list()
            paths, children = prepare_dry_run(root, flows, self.records)
            poll_interval, multi_scale = self.preferences()
            adapter = (
                self.adapter_factory(self.devices.adb_path.text(), paths)
                if self.adapter_factory
                else AdbVisionDevice(
                    AdbClient(self.devices.adb_path.text()),
                    paths,
                    multi_scale=multi_scale,
                )
            )
        except (DryRunError, WorkflowStoreError, OSError, ValueError) as exc:
            notify(self, str(exc), "error", status=self.status)
            logger.warning("Dry run preflight failed: %s", exc)
            return
        self.worker = DryRunWorker(
            adapter, root, serial, children, self, poll_interval=poll_interval
        )
        self.worker.progress.connect(self._progress)
        self.worker.detection.connect(self._detection)
        self.worker.outcome.connect(self._outcome)
        self.worker.diagnostic.connect(self._save_diagnostic)
        self.worker.finished.connect(self._finished)
        self.devices.setEnabled(False)
        self._controls(True)
        self.started = time.monotonic()
        self.step.setText("Current step: starting…")
        self.status.setText("Dry run running. No game input is sent.")
        logger.info("Dry run started for workflow %s", root.id)
        self.timer.start()
        self.worker.start()

    def _progress(self, step_id, action, count):
        self.step.setText(f"Current step: {step_id} · {action} · #{count}")
        logger.info("Dry run step %s (%s), count %s", step_id, action, count)

    def _detection(self, event):
        labels = {
            "found": "Found",
            "not_found": "Not found",
            "not_confirmed": "Not confirmed before timeout",
            "skipped": "Skipped (no input sent)",
        }
        detail = f"#{event.count} {event.step_id} · {event.role} · {event.template}: {labels[event.status]}"
        detail = describe_refs(detail, self.records)
        if event.status != "skipped":
            detail += f" · threshold {event.threshold:.2f}"
        if event.center is not None:
            detail += f" · center {event.center}"
        self.results.appendPlainText(detail)
        logger.info("Image check: %s", detail)

    def _reset_results(self):
        self.results.clear()
        self.diagnostic_record = None
        self.diagnostic_button.setEnabled(False)
        self.diagnostic_label.setText("No diagnostic screenshot for this run.")
        self.diagnostic_changed.emit(None)

    def _outcome(self, state, message):
        message = describe_refs(message, self.records)
        if state == "failed":
            notify(self, message, "error", status=self.status)
            if (
                isinstance(self.worker, DryRunWorker)
                and self.diagnostic_record is None
                and self.diagnostic_label.text()
                == "No diagnostic screenshot for this run."
            ):
                self.diagnostic_label.setText(
                    "No diagnostic screenshot was available for this failure."
                )
        elif state == "stopped":
            notify(self, message, "info", status=self.status)
        else:
            notify(self, message, "success", status=self.status)

    def _save_diagnostic(
        self, data: bytes, step_id: str = "", reason: str = ""
    ) -> None:
        try:
            record = DiagnosticRecord.from_png(
                data,
                None,
                step_id=step_id,
                reason=describe_refs(reason, self.records),
            )
        except ValueError:
            self.diagnostic_label.setText("The diagnostic screenshot was invalid.")
            logger.warning("Diagnostic screenshot was invalid.")
            return
        saved = None
        created = False
        try:
            self.diagnostics_directory.mkdir(parents=True, exist_ok=True)
            path = self.diagnostics_directory / f"{uuid4().hex}.png"
            with path.open("xb") as handle:
                created = True
                handle.write(data)
            saved = path
        except OSError:
            if created:
                with suppress(OSError):
                    path.unlink(missing_ok=True)
            logger.warning("Could not save diagnostic screenshot.")
        else:
            logger.info("Diagnostic screenshot saved in local diagnostics folder.")
        if saved is not None:
            record = replace(record, path=saved)
        self.diagnostic_record = record
        self.diagnostic_label.setText(
            f"Diagnostic captured after failure · {record.width} × {record.height} pixels"
            + (" · saved locally" if saved else " · memory only")
        )
        self.diagnostic_button.setEnabled(True)
        self.diagnostic_changed.emit(record)

    def view_diagnostic(self):
        if self.diagnostic_record:
            DiagnosticViewer(self.diagnostic_record, self).exec()

    def _tick(self):
        self.duration.setText(f"Elapsed: {time.monotonic() - self.started:.1f} s")

    def _finished(self):
        self._tick()
        self.timer.stop()
        worker, self.worker = self.worker, None
        if worker:
            worker.deleteLater()
        self.devices.setEnabled(True)
        self._controls(False)
        self.idle.emit()

    def pause(self):
        if isinstance(self.worker, DryRunWorker):
            self.worker.runner.pause()
            self.status.setText("Paused. The workflow timeout continues.")
            self._controls(True, paused=True)

    def resume(self):
        if isinstance(self.worker, DryRunWorker):
            self.worker.runner.resume()
            self.status.setText("Dry run running. No game input is sent.")
            self._controls(True)

    def cancel(self):
        if self.worker:
            if isinstance(self.worker, DryRunWorker):
                self.worker.runner.stop()
            else:
                self.worker.requestInterruption()
            self.status.setText("Stopping after the current operation…")
            self._controls(True, paused=True)
            self.resume_button.setEnabled(False)
            self.stop_button.setEnabled(False)

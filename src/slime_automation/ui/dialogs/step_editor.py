"""Validated form for editing a workflow step and nested branches."""

from collections.abc import Mapping
from copy import deepcopy
from pathlib import Path

from pydantic import TypeAdapter, ValidationError
from PySide6.QtCore import QLocale, Qt
from PySide6.QtGui import QIntValidator
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from slime_automation.engine.models import CONDITION_WAIT, KEYS, WorkflowStep
from slime_automation.ui.pages.settings import (
    read_creation_defaults,
    read_retry_default,
)

TAPS = ("tap", "tap_template")
CHECKS = ("condition", "retry")  # their timeout can be 0, which checks once


class StepFormError(ValueError):
    """The form cannot produce a valid step."""


class StepEditor(QDialog):
    ACTIONS = (
        "detect",
        "wait_for",
        "tap_template",
        "tap",
        "swipe",
        "tap_center",
        "press_key",
        "wait",
        "condition",
        "loop",
        "retry",
        "run_workflow",
        "stop",
    )

    def __init__(
        self,
        step: dict | None = None,
        parent=None,
        *,
        template_names=(),
        workflow_ids=(),
    ):
        super().__init__(parent)
        self.original = deepcopy(step) if step else None
        self._dirty_numbers = set()
        # Saved reference -> text to show; plain names stand for themselves.
        self.template_names = (
            dict(template_names)
            if isinstance(template_names, Mapping)
            else {name: name for name in template_names}
        )
        self.workflow_ids = tuple(workflow_ids)
        source = deepcopy(step or {"id": "", "action": "detect"})
        self.branches = {
            key: deepcopy(source.get(key, [])) for key in ("then", "otherwise", "steps")
        }
        self.setWindowTitle("Edit step" if step else "Add step")
        self.resize(700, 720)
        outer = QVBoxLayout(self)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        outer.addWidget(scroll)
        content = QWidget()
        scroll.setWidget(content)
        layout = QVBoxLayout(content)
        info = QLabel(
            "Configure the step. Changes take effect only after the workflow is saved. References are checked when starting a dry run."
        )
        info.setWordWrap(True)
        layout.addWidget(info)
        self.form = QFormLayout()
        self.form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        layout.addLayout(self.form)
        self.rows = {}
        self.id = QLineEdit(source.get("id", ""))
        self.name = QLineEdit(source.get("name", ""))
        self.action = QComboBox()
        self.action.addItems(self.ACTIONS)
        self.action.setCurrentText(source.get("action", "detect"))
        self.form.addRow("Step ID", self.id)
        self.form.addRow("Name (optional)", self.name)
        self.form.addRow("Action", self.action)
        self.template, self.state, self.next_state = (
            self._choice(
                self.template_names.values(),
                self.template_names.get(source.get(key), source.get(key) or ""),
            )
            for key in ("template", "expected_state", "expected_next")
        )
        self.workflow = self._choice(self.workflow_ids, source.get("workflow", ""))
        self._row("template", "Template", self.template)
        self._row("state", "Required screen before input", self.state)
        self._row(
            "next_state", "Expected screen after input (optional)", self.next_state
        )
        self.threshold = self._decimal(0, 1, 0.8, source.get("threshold", 0.8))
        preferences = Path.cwd() / ".slime-automation" / "preferences.json"
        default_timeout = read_creation_defaults(preferences)[1] if step is None else 30
        default_retry = read_retry_default(preferences) if step is None else 0
        self.default_timeout = default_timeout
        self.timeout = self._decimal(
            0, 3600, 30, source.get("timeout", self._usual_timeout())
        )
        self._limit_timeout()
        self.wait_limit = self._decimal(
            0, 3600, 0, source.get("wait_limit", self._usual_wait_limit())
        )
        self.wait_limit.setSingleStep(1)
        self.seconds = self._decimal(0.000001, 3600, 1, source.get("seconds", 1))
        self.threshold.setSingleStep(0.05)
        self.timeout.setSingleStep(1)
        self.seconds.setSingleStep(0.1)
        self._row("threshold", "Matching threshold", self.threshold)
        self._row(
            "wait_limit",
            "Wait for the target up to (seconds, 0 checks once)",
            self.wait_limit,
        )
        self._row("timeout", "Timeout (seconds)", self.timeout)
        self._row("seconds", "Wait (seconds)", self.seconds)
        self.retry = self._integer(0, 10, source.get("retry_limit", default_retry))
        self.count = self._integer(1, 100, source.get("count", 1))
        self.duration = self._integer(1, 60000, source.get("duration_ms", 300))
        self.failure = QComboBox()
        self.failure.addItem("Stop the run", "stop")
        self.failure.addItem("Continue", "continue")
        self.failure.setCurrentIndex(
            max(0, self.failure.findData(source.get("on_failure")))
        )
        self._row("retry", "Detection retry limit", self.retry)
        self._row("count", "Loop count", self.count)
        self._row("failure", "If the image never appears", self.failure)
        self._row("duration", "Swipe duration (milliseconds)", self.duration)
        self.coords = {}
        for key, label in (
            ("x", "X"),
            ("y", "Y"),
            ("x1", "Start X"),
            ("y1", "Start Y"),
            ("x2", "End X"),
            ("y2", "End Y"),
        ):
            field = QLineEdit(str(source[key]) if key in source else "")
            field.setValidator(QIntValidator(0, 100000, field))
            field.validator().setLocale(QLocale.c())
            self.coords[key] = field
            self._row(key, label, field)
        self.key = QComboBox()
        for key, label in KEYS.items():
            self.key.addItem(label, key)
        self.key.setCurrentIndex(max(0, self.key.findData(source.get("key"))))
        self._row("key", "Key", self.key)
        roi_widget = QWidget()
        roi_layout = QHBoxLayout(roi_widget)
        roi_layout.setContentsMargins(0, 0, 0, 0)
        self.roi = []
        for i, label in enumerate(("X", "Y", "Width", "Height")):
            values = source.get("roi") or []
            field = QLineEdit(str(values[i]) if len(values) == 4 else "")
            field.setPlaceholderText(label)
            field.setAccessibleName("ROI " + label)
            validator = QIntValidator(0, 100000, field)
            validator.setLocale(QLocale.c())
            field.setValidator(validator)
            self.roi.append(field)
            roi_layout.addWidget(field)
        self._row("roi", "Search region (optional)", roi_widget)
        self._row("workflow", "Workflow to run", self.workflow)
        self.then_button = QPushButton("Edit steps when template is found")
        self.otherwise_button = QPushButton("Edit steps when template is not found")
        self.loop_button = QPushButton("Edit loop steps")
        self.then_button.clicked.connect(lambda: self.edit_branch("then"))
        self.otherwise_button.clicked.connect(lambda: self.edit_branch("otherwise"))
        self.loop_button.clicked.connect(lambda: self.edit_branch("steps"))
        self._row("then", "If found", self.then_button)
        self._row("otherwise", "If not found", self.otherwise_button)
        self._row("loop_steps", "Loop body", self.loop_button)
        self.error = QLabel("")
        self.error.setTextFormat(Qt.TextFormat.PlainText)
        self.error.setWordWrap(True)
        layout.addWidget(self.error)
        layout.addStretch()
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save
            | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.validate_and_accept)
        buttons.rejected.connect(self.reject)
        outer.addWidget(buttons)
        self.action.currentTextChanged.connect(self._action_changed)
        for key, spin in (
            ("threshold", self.threshold),
            ("timeout", self.timeout),
            ("wait_limit", self.wait_limit),
            ("seconds", self.seconds),
            ("retry_limit", self.retry),
            ("count", self.count),
            ("duration_ms", self.duration),
        ):
            spin.valueChanged.connect(
                lambda _value, name=key: self._dirty_numbers.add(name)
            )
        if self.original and any(
            key in self.original and float(self.original[key]) != spin.value()
            for key, spin in (
                ("threshold", self.threshold),
                ("timeout", self.timeout),
                ("wait_limit", self.wait_limit),
                ("seconds", self.seconds),
            )
        ):
            self.error.setText(
                "Some values exceed displayed precision. Unchanged values are preserved; edit a field to replace its value."
            )
        self._update_visibility()

    def _usual_timeout(self) -> float:
        """The time to show when the step does not say how long it waits."""
        action = self.action.currentText()
        if action not in CHECKS:
            return self.default_timeout
        saved = self.original and self.original.get("action") == action
        return 0 if saved else CONDITION_WAIT  # a saved one without it checks once

    def _usual_wait_limit(self) -> float:
        """The time to show for a tap that does not say how long it waits."""
        original = self.original or {}
        if original.get("action") in TAPS:
            return original.get("wait_limit", 0)  # one without it checks once
        return self.default_timeout

    def _limit_timeout(self) -> None:
        can_check_once = self.action.currentText() in CHECKS
        self.timeout.setMinimum(0 if can_check_once else 0.000001)

    def _action_changed(self, action: str) -> None:
        self._limit_timeout()
        if "timeout" not in self._dirty_numbers:
            original = self.original or {}
            same = original.get("action") == action and "timeout" in original
            self.timeout.setValue(
                original["timeout"] if same else self._usual_timeout()
            )
            self._dirty_numbers.discard("timeout")
        if "count" not in self._dirty_numbers and "count" not in (self.original or {}):
            self.count.setValue(3 if action == "retry" else 1)
            self._dirty_numbers.discard("count")
        self._update_visibility()

    def _reference(self, combo) -> str:
        text = combo.currentText().strip()
        return next(
            (ref for ref, label in self.template_names.items() if label == text), text
        )

    @staticmethod
    def _choice(names, value):
        combo = QComboBox()
        combo.setEditable(True)
        combo.addItem("")
        for name in names:
            if combo.findText(name) < 0:
                combo.addItem(name)
        combo.setCurrentText(value)
        return combo

    @staticmethod
    def _decimal(low, high, default, value):
        spin = QDoubleSpinBox()
        spin.setLocale(QLocale.c())
        spin.setDecimals(6)
        spin.setRange(low, high)
        spin.setValue(value if value is not None else default)
        return spin

    @staticmethod
    def _integer(low, high, value):
        spin = QSpinBox()
        spin.setLocale(QLocale.c())
        spin.setRange(low, high)
        spin.setValue(value)
        return spin

    def _row(self, key, label, widget):
        self.form.addRow(label, widget)
        self.rows[key] = (self.form.labelForField(widget), widget)

    def _update_visibility(self):
        action = self.action.currentText()
        keys = {
            "detect": {"template", "threshold", "roi"},
            "wait_for": {"template", "threshold", "roi", "timeout", "retry"},
            "tap_template": {
                "template",
                "state",
                "next_state",
                "threshold",
                "roi",
                "timeout",
                "wait_limit",
            },
            "tap": {"state", "next_state", "timeout", "wait_limit", "x", "y"},
            "swipe": {
                "state",
                "next_state",
                "timeout",
                "x1",
                "y1",
                "x2",
                "y2",
                "duration",
            },
            "tap_center": set(),
            "press_key": {"key"},
            "wait": {"seconds"},
            "condition": {
                "template",
                "threshold",
                "roi",
                "timeout",
                "then",
                "otherwise",
            },
            "loop": {"count", "loop_steps"},
            "retry": {
                "template",
                "threshold",
                "roi",
                "timeout",
                "count",
                "failure",
                "loop_steps",
            },
            "run_workflow": {"workflow"},
            "stop": set(),
        }[action]
        self.rows["timeout"][0].setText(
            "Wait up to (seconds, 0 checks once)"
            if action in CHECKS
            else "Timeout (seconds)"
        )
        self.rows["count"][0].setText("Tries" if action == "retry" else "Loop count")
        for key, (label, widget) in self.rows.items():
            label.setVisible(key in keys)
            widget.setVisible(key in keys)
        for key, button in (
            ("then", self.then_button),
            ("otherwise", self.otherwise_button),
            ("steps", self.loop_button),
        ):
            prefix = {
                "then": "When found",
                "otherwise": "When not found",
                "steps": "Loop steps",
            }[key]
            button.setText(f"{prefix}: {len(self.branches[key])} step(s) · Edit")

    def edit_branch(self, key):
        from slime_automation.ui.dialogs.step_order import StepOrderDialog

        dialog = StepOrderDialog(
            self.branches[key],
            self,
            allow_empty=key != "steps",
            template_names=self.template_names,
            workflow_ids=self.workflow_ids,
        )
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.branches[key] = dialog.steps()
            self._update_visibility()

    def _number(self, key, spin):
        if (
            self.original
            and self.original.get("action") == self.action.currentText()
            and key in self.original
            and key not in self._dirty_numbers
        ):
            return self.original[key]
        return spin.value()

    def build_step(self) -> dict:
        action = self.action.currentText()
        data = {
            "id": self.id.text().strip(),
            "name": self.name.text(),
            "action": action,
        }
        if action in ("detect", "wait_for", "condition", "retry", "tap_template"):
            data.update(
                template=self._reference(self.template),
                threshold=self._number("threshold", self.threshold),
            )
            values = [field.text().strip() for field in self.roi]
            if any(values):
                if not all(values):
                    raise StepFormError("Fill all ROI values or leave all blank.")
                if not all(field.hasAcceptableInput() for field in self.roi):
                    raise StepFormError(
                        "ROI values must be non-negative whole numbers."
                    )
                data["roi"] = [int(value) for value in values]
        if action in ("tap", "tap_template", "swipe"):
            data["expected_state"] = self._reference(self.state)
            if next_state := self._reference(self.next_state):
                data["expected_next"] = next_state
            data["timeout"] = self._number("timeout", self.timeout)
        if action in TAPS:
            data["wait_limit"] = self._number("wait_limit", self.wait_limit)
        if action == "wait_for":
            data.update(
                timeout=self._number("timeout", self.timeout),
                retry_limit=self._number("retry_limit", self.retry),
            )
        if action == "press_key":
            data["key"] = self.key.currentData()
        if action == "wait":
            data["seconds"] = self._number("seconds", self.seconds)
        if action in ("tap", "swipe"):
            keys = ("x", "y") if action == "tap" else ("x1", "y1", "x2", "y2")
            if any(not self.coords[key].text().strip() for key in keys):
                raise StepFormError("Enter all coordinates for this action.")
            if any(not self.coords[key].hasAcceptableInput() for key in keys):
                raise StepFormError("Coordinates must be non-negative whole numbers.")
            data.update({key: int(self.coords[key].text()) for key in keys})
            if action == "swipe":
                data["duration_ms"] = self._number("duration_ms", self.duration)
        if action == "condition":
            data.update(
                timeout=self._number("timeout", self.timeout),
                then=deepcopy(self.branches["then"]),
                otherwise=deepcopy(self.branches["otherwise"]),
            )
        if action == "retry":
            data.update(
                timeout=self._number("timeout", self.timeout),
                on_failure=self.failure.currentData(),
            )
        if action in ("loop", "retry"):
            data.update(
                count=self._number("count", self.count),
                steps=deepcopy(self.branches["steps"]),
            )
        if action == "run_workflow":
            data["workflow"] = self.workflow.currentText().strip()
        if self.original and self.original.get("enabled") is False:
            data["enabled"] = False
        try:
            model = TypeAdapter(WorkflowStep).validate_python(data)
        except ValidationError as exc:
            details = "; ".join(
                f"{'.'.join(str(part) for part in err['loc'])}: {err['msg']}"
                for err in exc.errors(include_url=False, include_input=False)[:3]
            )
            raise StepFormError(details) from exc
        return model.model_dump(mode="json", exclude_unset=True)

    def validate_and_accept(self):
        try:
            self.result_step = self.build_step()
        except StepFormError as exc:
            self.error.setText(str(exc))
            return
        if self.original and self.original.get("action") != self.result_step["action"]:
            choice = QMessageBox.question(
                self,
                "Change action",
                "Changing the action removes fields and nested steps that do not apply. Continue?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if choice != QMessageBox.StandardButton.Yes:
                return
        self.accept()

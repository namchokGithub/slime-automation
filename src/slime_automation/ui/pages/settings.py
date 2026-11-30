"""Application preferences for workflow dry runs."""

import json
import math
from contextlib import suppress
from pathlib import Path
from uuid import uuid4

from PySide6.QtCore import QLocale, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QDoubleSpinBox,
    QFormLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


def read_preferences(path: Path) -> tuple[float, bool]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise TypeError
        poll = data.get("poll_interval", 0.25)
        multi = data.get("multi_scale", True)
        if (
            isinstance(poll, bool)
            or not isinstance(poll, (int, float))
            or not math.isfinite(poll)
            or not 0.01 <= poll <= 10
            or not isinstance(multi, bool)
        ):
            raise ValueError
        return float(poll), multi
    except OSError, ValueError, TypeError:
        return 0.25, True


def read_creation_defaults(path: Path) -> tuple[float, float]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        threshold = data.get("default_threshold", 0.8)
        timeout = data.get("action_timeout", 30.0)
        for value, low, high in ((threshold, 0, 1), (timeout, 0.01, 3600)):
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
                or not low <= value <= high
            ):
                raise ValueError
        return float(threshold), float(timeout)
    except OSError, ValueError, TypeError, AttributeError:
        return 0.8, 30.0


class SettingsPage(QWidget):
    changed = Signal(float, bool)

    def __init__(self, path: Path | None = None):
        super().__init__()
        self.setWindowTitle("Settings")
        self.path = path or Path.cwd() / ".slime-automation" / "preferences.json"
        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 28, 32, 28)
        title = QLabel("Settings")
        title.setObjectName("pageTitle")
        layout.addWidget(title)
        description = QLabel(
            "These settings apply to new dry runs. Device connection settings remain on the Devices page."
        )
        description.setWordWrap(True)
        layout.addWidget(description)
        form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.poll = QDoubleSpinBox()
        self.poll.setLocale(QLocale.c())
        self.poll.setRange(0.01, 10)
        self.poll.setDecimals(2)
        self.poll.setSingleStep(0.05)
        self.poll.setSuffix(" s")
        self.multiscale = QCheckBox("Search sizes 50%–200%")
        self.default_threshold = QDoubleSpinBox()
        self.default_threshold.setLocale(QLocale.c())
        self.default_threshold.setRange(0, 1)
        self.default_threshold.setSingleStep(0.05)
        self.action_timeout = QDoubleSpinBox()
        self.action_timeout.setLocale(QLocale.c())
        self.action_timeout.setRange(0.01, 3600)
        self.action_timeout.setSuffix(" s")
        self.default_threshold.setValue(read_creation_defaults(self.path)[0])
        self.action_timeout.setValue(read_creation_defaults(self.path)[1])
        self.poll.setValue(read_preferences(self.path)[0])
        self.multiscale.setChecked(read_preferences(self.path)[1])
        form.addRow("Screenshot polling interval", self.poll)
        form.addRow("Image matching", self.multiscale)
        form.addRow("Default threshold for new templates", self.default_threshold)
        form.addRow("Default timeout for new taught steps", self.action_timeout)
        layout.addLayout(form)
        button = QPushButton("Save settings")
        button.clicked.connect(self.save)
        layout.addWidget(button)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        layout.addStretch()

    def save(self):
        try:
            existing = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(existing, dict):
                raise TypeError("Settings must contain a JSON object.")
        except FileNotFoundError:
            existing = {}
        except (OSError, ValueError, TypeError) as exc:
            self.status.setText(f"Could not read existing settings: {exc}")
            return
        values = {
            **existing,
            "poll_interval": self.poll.value(),
            "multi_scale": self.multiscale.isChecked(),
            "default_threshold": self.default_threshold.value(),
            "action_timeout": self.action_timeout.value(),
        }
        temporary = self.path.with_name(f".{self.path.name}.{uuid4().hex}.tmp")
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary.write_text(json.dumps(values, indent=2), encoding="utf-8")
            temporary.replace(self.path)
        except OSError as exc:
            self.status.setText(f"Could not save settings: {exc}")
            return
        finally:
            with suppress(OSError):
                temporary.unlink(missing_ok=True)
        self.status.setText(
            "Settings saved. New dry runs and newly created items will use them."
        )
        self.changed.emit(values["poll_interval"], values["multi_scale"])

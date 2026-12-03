"""Application preferences for workflow dry runs."""

import json
import logging
import math
from contextlib import suppress
from pathlib import Path
from uuid import uuid4

from PySide6.QtCore import QLocale, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QLabel,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from slime_automation.ui.widgets.notifications import notify

logger = logging.getLogger("slime_automation.settings")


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


def read_retry_default(path: Path) -> int:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        value = data.get("default_retry_limit", 0)
        if (
            isinstance(value, bool)
            or not isinstance(value, int)
            or not 0 <= value <= 10
        ):
            raise ValueError
        return value
    except OSError, ValueError, TypeError, AttributeError:
        return 0


def read_theme(path: Path) -> str:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        theme = data.get("theme", "dark")
        return theme if theme in ("dark", "light") else "dark"
    except (OSError, ValueError, TypeError, AttributeError):
        return "dark"


def read_target_resolution(path: Path) -> tuple[int, int] | None:
    """Last device resolution used to normalize Flow Builder images."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        value = data.get("target_resolution")
        if (
            not isinstance(value, list)
            or len(value) != 2
            or any(
                isinstance(v, bool) or not isinstance(v, int) or not 1 <= v <= 10000
                for v in value
            )
        ):
            return None
        return value[0], value[1]
    except (OSError, ValueError, TypeError, AttributeError):
        return None


def write_target_resolution(path: Path, size: tuple[int, int]) -> None:
    """Merge the resolution into the settings file atomically."""
    try:
        existing = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(existing, dict):
            raise TypeError("Settings must contain a JSON object.")
    except FileNotFoundError:
        existing = {}
    except (OSError, ValueError, TypeError):
        logger.warning("Settings file unreadable; target resolution not saved.")
        return
    values = {**existing, "target_resolution": [int(size[0]), int(size[1])]}
    temporary = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary.write_text(json.dumps(values, indent=2), encoding="utf-8")
        temporary.replace(path)
    finally:
        with suppress(OSError):
            temporary.unlink(missing_ok=True)


class SettingsPage(QWidget):
    changed = Signal(float, bool)

    def __init__(self, path: Path | None = None):
        super().__init__()
        self.setWindowTitle("Settings")
        self.path = path or Path.cwd() / ".slime-automation" / "preferences.json"
        outer = QVBoxLayout(self)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        outer.addWidget(scroll)
        content = QWidget()
        scroll.setWidget(content)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(32, 28, 32, 28)
        title = QLabel("Settings")
        title.setObjectName("pageTitle")
        layout.addWidget(title)
        description = QLabel(
            "Dry-run settings apply to new runs. Step defaults apply only when creating steps; existing workflows are unchanged."
        )
        description.setObjectName("intro")
        description.setWordWrap(True)
        layout.addWidget(description)
        card = QFrame()
        card.setObjectName("card")
        card.setMaximumWidth(760)
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(18, 16, 18, 16)
        form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        form.setFormAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.FieldsStayAtSizeHint)
        form.setHorizontalSpacing(24)
        form.setVerticalSpacing(10)
        self.theme = QComboBox()
        self.theme.addItem("Dark", "dark")
        self.theme.addItem("Light", "light")
        self.theme.setCurrentIndex(self.theme.findData(read_theme(self.path)))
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
        self.default_retry = QSpinBox()
        self.default_retry.setLocale(QLocale.c())
        self.default_retry.setRange(0, 10)
        self.default_retry.setValue(read_retry_default(self.path))
        self.default_retry.setToolTip(
            "Additional attempts for new wait-for steps after the first attempt times out."
        )
        for field in (
            self.theme,
            self.poll,
            self.default_threshold,
            self.action_timeout,
            self.default_retry,
        ):
            field.setMinimumWidth(140)
        self.default_threshold.setValue(read_creation_defaults(self.path)[0])
        self.action_timeout.setValue(read_creation_defaults(self.path)[1])
        self.poll.setValue(read_preferences(self.path)[0])
        self.multiscale.setChecked(read_preferences(self.path)[1])
        form.addRow("Theme", self.theme)
        form.addRow("Screenshot polling interval", self.poll)
        form.addRow("Image matching", self.multiscale)
        form.addRow("Default threshold for new templates", self.default_threshold)
        form.addRow("Default timeout for new steps", self.action_timeout)
        form.addRow("Default retries for new wait-for steps", self.default_retry)
        help_text = QLabel(
            "Retries are additional wait-for attempts after a timeout; 0 means one attempt. Each attempt uses the step timeout, subject to the workflow timeout."
        )
        help_text.setObjectName("hint")
        help_text.setWordWrap(True)
        form.addRow("", help_text)
        card_layout.addLayout(form)
        layout.addWidget(card)
        button = QPushButton("Save settings")
        button.setObjectName("primaryButton")
        button.setMaximumWidth(200)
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
            notify(
                self,
                f"Could not read existing settings: {exc}",
                "error",
                status=self.status,
            )
            return
        values = {
            **existing,
            "poll_interval": self.poll.value(),
            "multi_scale": self.multiscale.isChecked(),
            "default_threshold": self.default_threshold.value(),
            "action_timeout": self.action_timeout.value(),
            "default_retry_limit": self.default_retry.value(),
            "theme": self.theme.currentData(),
        }
        temporary = self.path.with_name(f".{self.path.name}.{uuid4().hex}.tmp")
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary.write_text(json.dumps(values, indent=2), encoding="utf-8")
            temporary.replace(self.path)
        except OSError as exc:
            notify(self, f"Could not save settings: {exc}", "error", status=self.status)
            return
        finally:
            with suppress(OSError):
                temporary.unlink(missing_ok=True)
        notify(
            self,
            "Settings saved. Theme applied; new dry runs and newly created items will use their defaults.",
            "success",
            status=self.status,
        )
        self.changed.emit(values["poll_interval"], values["multi_scale"])

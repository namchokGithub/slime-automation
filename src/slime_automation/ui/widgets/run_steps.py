"""Read-only list of a flow's steps with the state of each one in a run."""

import time
from collections.abc import Iterable
from typing import Literal

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from slime_automation.ui.style import THEMES

State = Literal["pending", "running", "success", "error", "stopped", "disabled"]
STATE_NAMES: dict[State, str] = {
    "pending": "Not started",
    "running": "Running",
    "success": "Done",
    "error": "Failed",
    "stopped": "Stopped",
    "disabled": "Disabled",
}
IMAGE_SIZE = QSize(52, 34)


class StepRow(QFrame):
    def __init__(self, title: str, image: QIcon) -> None:
        super().__init__()
        self.setObjectName("runStep")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 6, 12, 6)
        layout.setSpacing(10)
        self.icon = QLabel()
        self.icon.setFixedSize(16, 16)
        self.image = QLabel()
        self.image.setFixedSize(IMAGE_SIZE)
        self.image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        if not image.isNull():
            self.image.setPixmap(image.pixmap(IMAGE_SIZE))
        self.title = self._label("runStepTitle", title)
        self.detail = self._label("hint")
        text = QVBoxLayout()
        text.setSpacing(1)
        text.addWidget(self.title)
        text.addWidget(self.detail)
        self.time = QLabel()
        self.time.setObjectName("hint")
        layout.addWidget(self.icon)
        layout.addWidget(self.image)
        layout.addLayout(text, 1)
        layout.addWidget(self.time)
        self.state: State = "pending"
        self.set_state("pending")
        self.set_detail("")

    @staticmethod
    def _label(name: str, text: str = "") -> QLabel:
        label = QLabel(text)
        label.setObjectName(name)
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setWordWrap(True)
        return label

    def set_state(self, state: State) -> None:
        self.state = state
        name = STATE_NAMES[state]
        icon = QIcon(str(THEMES / "icons" / f"step-{state}.svg"))
        self.icon.setPixmap(icon.pixmap(16, 16))
        self.icon.setToolTip(name)
        self.setAccessibleName(f"{self.title.text()}: {name}")
        self.setProperty("state", state)
        self.style().unpolish(self)
        self.style().polish(self)

    def set_detail(self, text: str) -> None:
        self.detail.setText(text)
        self.detail.setVisible(bool(text))


class RunSteps(QScrollArea):
    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("runSteps")
        self.setAccessibleName("Flow steps")
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setMinimumHeight(90)
        self.rows: list[StepRow] = []
        self.current: int | None = None
        self._last: StepRow | None = None
        self._started = 0.0

    def show_steps(self, steps: Iterable[tuple[str, QIcon, bool]]) -> None:
        """List the steps of a flow, none of them started; runs skip disabled ones."""
        body = QWidget()
        body.setObjectName("runStepsBody")
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        self.rows = []
        for title, image, enabled in steps:
            row = StepRow(title, image)
            if not enabled:
                row.set_state("disabled")
                row.set_detail("Disabled")
            self.rows.append(row)
            layout.addWidget(row)
        layout.addStretch(1)
        self.current = None
        self._last = None
        self.setWidget(body)  # deletes the previous list

    def advance(self, index: int, detail: str) -> None:
        """Show that step `index` is running; the steps before it are done."""
        if index != self.current:
            self.finish("success")
            self.current = index
            self._started = time.monotonic()
            self.rows[index].set_state("running")
            self.tick()
        self.rows[index].set_detail(detail)
        self._last = self.rows[index]
        self._show_last()

    def _show_last(self) -> None:
        if self._last is not None:
            self.widget().layout().activate()
            self.ensureWidgetVisible(self._last, 0, 40)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._show_last()  # the result below the list can take some of its height

    def tick(self) -> None:
        if self.current is not None:
            seconds = time.monotonic() - self._started
            self.rows[self.current].time.setText(f"{seconds:.1f} s")

    def finish(self, state: State, detail: str | None = None) -> None:
        """End the running step, if any."""
        if self.current is None:
            return
        self.tick()
        row = self.rows[self.current]
        row.set_state(state)
        if detail is not None:
            row.set_detail(detail)
        self.current = None

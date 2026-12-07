"""Preview a diagnostic screenshot captured after a failed run."""

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
)

from slime_automation.ui.widgets.notifications import strip_paths


@dataclass(frozen=True)
class DiagnosticRecord:
    data: bytes
    path: Path | None
    width: int
    height: int
    recorded_at: datetime
    step_id: str = ""
    reason: str = ""

    @classmethod
    def from_png(
        cls, data: bytes, path: Path | None, *, step_id: str = "", reason: str = ""
    ):
        image = QImage.fromData(data, "PNG")
        if image.isNull():
            raise ValueError("Diagnostic screenshot is not a valid PNG.")
        return cls(
            data,
            path,
            image.width(),
            image.height(),
            datetime.now().astimezone(),
            step_id,
            reason[:500],
        )


class DiagnosticViewer(QDialog):
    def __init__(self, record: DiagnosticRecord, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Diagnostic screenshot")
        self.resize(900, 650)
        self.record = record
        self.original = QPixmap()
        if not self.original.loadFromData(record.data, "PNG"):
            raise ValueError("Diagnostic screenshot is not a valid PNG.")
        self.fit_mode = True
        layout = QVBoxLayout(self)
        location = (
            f"Saved locally: {record.path.name}"
            if record.path
            else "Memory only; saving the file failed."
        )
        reason = strip_paths(record.reason) if record.reason else "not recorded"
        failure = f"Last started step: {record.step_id or 'none'} · Reason: {reason}"
        self.details = QLabel(
            f"{record.width} × {record.height} pixels · recorded {record.recorded_at:%Y-%m-%d %H:%M:%S %Z}\n{failure}\n{location}\nCaptured after failure; the image may differ from the frame used for matching."
        )
        self.details.setTextFormat(Qt.TextFormat.PlainText)
        self.details.setWordWrap(True)
        self.details.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
            | Qt.TextInteractionFlag.TextSelectableByKeyboard
        )
        layout.addWidget(self.details)
        buttons = QHBoxLayout()
        fit = QPushButton("Fit to window")
        original = QPushButton("Actual size")
        close = QPushButton("Close")
        fit.clicked.connect(self.show_fit)
        original.clicked.connect(self.show_original)
        close.clicked.connect(self.accept)
        buttons.addWidget(fit)
        buttons.addWidget(original)
        buttons.addStretch()
        buttons.addWidget(close)
        layout.addLayout(buttons)
        self.scroll = QScrollArea()
        self.scroll.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.image = QLabel()
        self.image.setAccessibleName("Diagnostic screenshot preview")
        self.scroll.setWidget(self.image)
        layout.addWidget(self.scroll, 1)
        self.show_fit()

    def show_fit(self):
        self.fit_mode = True
        size = self.scroll.viewport().size()
        if size.width() < 10 or size.height() < 10:
            size = self.size()
        self.image.setPixmap(
            self.original.scaled(
                size,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        )
        self.image.adjustSize()

    def show_original(self):
        self.fit_mode = False
        self.image.setPixmap(self.original)
        self.image.adjustSize()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "scroll") and self.fit_mode:
            QTimer.singleShot(0, self._refresh_fit)

    def showEvent(self, event):
        super().showEvent(event)
        QTimer.singleShot(0, self._refresh_fit)

    def _refresh_fit(self):
        if self.fit_mode:
            self.show_fit()

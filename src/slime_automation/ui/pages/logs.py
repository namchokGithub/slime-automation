"""In-memory execution log viewer."""

import logging
from collections import deque
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from slime_automation.ui.dialogs.diagnostic import DiagnosticViewer
from slime_automation.ui.widgets.notifications import notify


class LogEmitter(QObject):
    record = Signal(int, str)


class QtLogHandler(logging.Handler):
    def __init__(self):
        super().__init__()
        self.emitter = LogEmitter()

    def emit(self, record):
        timestamp = datetime.fromtimestamp(record.created).strftime("%Y-%m-%d %H:%M:%S")
        self.emitter.record.emit(
            record.levelno, f"{timestamp} · {record.levelname} · {record.getMessage()}"
        )


class LogsPage(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Logs")
        self.records = deque(maxlen=1000)
        self.diagnostic_record = None
        self.handler = QtLogHandler()
        self.handler.emitter.record.connect(self._append)
        logging.getLogger("slime_automation").addHandler(self.handler)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 28, 32, 28)
        title = QLabel("Logs")
        title.setObjectName("pageTitle")
        layout.addWidget(title)
        intro = QLabel(
            "Recent application activity. Logs remain in memory until cleared or closed."
        )
        intro.setObjectName("intro")
        intro.setWordWrap(True)
        layout.addWidget(intro)
        row = QHBoxLayout()
        row.addWidget(QLabel("Severity"))
        self.level = QComboBox()
        self.level.addItems(["ALL", "INFO", "WARNING", "ERROR"])
        self.level.currentTextChanged.connect(self._render)
        row.addWidget(self.level)
        clear = QPushButton("Clear")
        clear.clicked.connect(self.clear_logs)
        export = QPushButton("Export visible")
        export.setToolTip("Export the currently visible log entries.")
        export.clicked.connect(self.export_dialog)
        row.addWidget(clear)
        row.addWidget(export)
        layout.addLayout(row)
        self.diagnostic_button = QPushButton("View latest diagnostic screenshot")
        self.diagnostic_button.setEnabled(False)
        self.diagnostic_button.clicked.connect(self.view_diagnostic)
        layout.addWidget(self.diagnostic_button)
        self.diagnostic_label = QLabel("No diagnostic screenshot for the current run.")
        self.diagnostic_label.setWordWrap(True)
        layout.addWidget(self.diagnostic_label)
        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        self.text.setAccessibleName("Application log")
        layout.addWidget(self.text, 1)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)

    def _append(self, level, text):
        self.records.append((level, text))
        self._render()

    def _render(self):
        levels = {
            "ALL": 0,
            "INFO": logging.INFO,
            "WARNING": logging.WARNING,
            "ERROR": logging.ERROR,
        }
        minimum = levels[self.level.currentText()]
        self.text.setPlainText(
            "\n".join(text for level, text in self.records if level >= minimum)
        )
        self.text.verticalScrollBar().setValue(self.text.verticalScrollBar().maximum())

    def clear_logs(self):
        notify(self, "Logs cleared.", "success", status=self.status)
        self.records.clear()
        self._render()

    def set_diagnostic(self, record):
        self.diagnostic_record = record
        self.diagnostic_button.setEnabled(record is not None)
        if record:
            self.diagnostic_label.setText(
                f"Diagnostic captured after failure · {record.width} × {record.height} pixels"
                + (" · saved locally" if record.path else " · memory only")
            )
        else:
            self.diagnostic_label.setText(
                "No diagnostic screenshot for the current run."
            )

    def view_diagnostic(self):
        if self.diagnostic_record:
            DiagnosticViewer(self.diagnostic_record, self).exec()

    def export_to(self, path: Path):
        with path.open("x", encoding="utf-8") as handle:
            handle.write(self.text.toPlainText() + "\n")

    def export_dialog(self):
        filename, _ = QFileDialog.getSaveFileName(
            self,
            "Export visible logs",
            "logs.txt",
            "Text files (*.txt)",
            options=QFileDialog.Option.DontConfirmOverwrite,
        )
        if not filename:
            return
        try:
            self.export_to(Path(filename))
        except OSError as exc:
            notify(self, f"Could not export logs: {exc}", "error", status=self.status)
        else:
            notify(self, "Visible logs exported.", "success", status=self.status)

    def dispose(self):
        logging.getLogger("slime_automation").removeHandler(self.handler)

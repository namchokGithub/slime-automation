"""Application startup and logging configuration."""

import json
import logging
import sys

from PySide6.QtWidgets import QApplication

from slime_automation.ui.main_window import MainWindow, application_icon


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return json.dumps(
            {
                "time": self.formatTime(record),
                "level": record.levelname,
                "message": record.getMessage(),
            }
        )


def configure_logging() -> None:
    logger = logging.getLogger("slime_automation")
    logger.setLevel(logging.INFO)
    if not any(
        getattr(handler, "_slime_handler", False) for handler in logger.handlers
    ):
        handler = logging.StreamHandler()
        handler._slime_handler = True
        handler.setFormatter(JsonFormatter())
        logger.addHandler(handler)
    logger.propagate = False


def main() -> int:
    configure_logging()
    app = QApplication.instance() or QApplication(sys.argv)
    app.setWindowIcon(application_icon())
    window = MainWindow()
    window.show()
    return app.exec()

"""Application startup and logging configuration."""

import json
import logging
import sys

from PySide6.QtWidgets import QApplication

from slime_automation.ui.main_window import MainWindow, application_icon
from slime_automation.ui.style import apply_platform_style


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


def set_windows_app_id() -> None:
    """Identify the desktop app separately from its Python host on the taskbar."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        result = ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            "SlimeAutomation.Desktop.App"
        )
        if result != 0:
            logging.getLogger("slime_automation").warning(
                "Could not set Windows taskbar identity (HRESULT %#x).", result & 0xFFFFFFFF
            )
    except (AttributeError, OSError):
        logging.getLogger("slime_automation").warning(
            "Could not set Windows taskbar identity."
        )


def main() -> int:
    configure_logging()
    if QApplication.instance() is None:
        set_windows_app_id()
    app = QApplication.instance() or QApplication(sys.argv)
    apply_platform_style(app)
    app.setWindowIcon(application_icon())
    window = MainWindow()
    window.show()
    return app.exec()

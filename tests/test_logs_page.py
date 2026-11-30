import logging
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication

from slime_automation.ui.pages.logs import LogsPage


def test_logs_capture_filter_clear_and_export(tmp_path):
    app = QApplication.instance() or QApplication([])
    page = LogsPage()
    logger = logging.getLogger("slime_automation.test_logs")
    logger.warning("warning example")
    app.processEvents()
    assert "warning example" in page.text.toPlainText()
    page.level.setCurrentText("ERROR")
    assert "warning example" not in page.text.toPlainText()
    page.level.setCurrentText("ALL")
    dest = tmp_path / "logs.txt"
    page.export_to(dest)
    assert "warning example" in dest.read_text(encoding="utf-8")
    page.clear_logs()
    assert not page.text.toPlainText()
    page.dispose()
    page.close()

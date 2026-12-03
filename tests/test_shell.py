import logging
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from slime_automation.app import configure_logging
from slime_automation.ui.main_window import MainWindow


def test_navigation_displays_each_page():
    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    assert window.pages.currentIndex() == 0
    assert window.navigation.count() == 8
    names = [window.navigation.item(i).text() for i in range(8)]
    assert names.index("Flow Builder") == names.index("Workflows") + 1
    for index in range(window.navigation.count()):
        window.navigation.setCurrentRow(index)
        app.processEvents()
        assert window.pages.currentIndex() == index
        assert (
            window.pages.currentWidget().windowTitle()
            == window.navigation.item(index).text()
        )
    window.close()


def test_flow_builder_running_disables_dashboard_start():
    QApplication.instance() or QApplication([])
    window = MainWindow()
    window.flow_builder_page.running_changed.emit(True)
    assert not window.dashboard_page.start_button.isEnabled()
    window.flow_builder_page.running_changed.emit(False)
    assert window.dashboard_page.start_button.isEnabled()
    window.close()


def test_configure_logging_is_idempotent():
    configure_logging()
    configure_logging()
    logger = logging.getLogger("slime_automation")
    assert (
        len(
            [
                handler
                for handler in logger.handlers
                if getattr(handler, "_slime_handler", False)
            ]
        )
        == 1
    )

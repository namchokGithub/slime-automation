import logging
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from slime_automation.app import configure_logging
from slime_automation.ui.main_window import MainWindow


def test_navigation_displays_each_page():
    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    assert window.pages.currentWidget() is window.run_page
    tabs = {button.text(): button for button in window.navigation.buttons()}
    assert tuple(tabs) == ("Run", "Build Flow", "Connect", "Tools")
    for name, page in (
        ("Connect", window.devices_page),
        ("Build Flow", window.flow_builder_page),
        ("Run", window.run_page),
    ):
        tabs[name].click()
        app.processEvents()
        assert window.pages.currentWidget() is page
        assert tabs[name].isChecked()
    for action in window.tools_menu.actions():
        action.trigger()
        app.processEvents()
        assert window.pages.currentWidget() is window.page_by_name[action.text()]
        assert tabs["Tools"].isChecked()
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

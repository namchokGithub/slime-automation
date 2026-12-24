import logging
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from slime_automation.app import configure_logging
from slime_automation.ui import main_window
from slime_automation.ui.main_window import MainWindow, application_icon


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


def test_windows_icon_has_the_sizes_the_taskbar_uses(monkeypatch):
    QApplication.instance() or QApplication([])
    monkeypatch.setattr(main_window.sys, "platform", "win32")
    sizes = {size.width() for size in application_icon().availableSizes()}
    assert {16, 24, 32, 48, 256} <= sizes


def test_missing_icon_files_are_logged(monkeypatch, tmp_path, caplog):
    QApplication.instance() or QApplication([])
    monkeypatch.setattr(main_window, "branding_images", lambda: tmp_path)
    logger = logging.getLogger("slime_automation")
    monkeypatch.setattr(logger, "propagate", True)
    application_icon()
    assert "icon" in caplog.text.lower()

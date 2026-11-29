import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from slime_automation.adb.client import Device
from slime_automation.ui.pages.devices import DevicesPage


class FakeAdb:
    def devices(self):
        return [Device("emulator-1", "device", "model:Test")]

    def info(self, serial):
        return "Test model"

    def resolution(self, serial):
        return (1280, 720)


def wait_for_page(app, page):
    deadline = time.monotonic() + 3
    while page.busy and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.005)
    app.processEvents()
    assert not page.busy


def test_devices_refresh_and_selection():
    app = QApplication.instance() or QApplication([])
    page = DevicesPage(client_factory=lambda path: FakeAdb())
    page.refresh_devices()
    wait_for_page(app, page)
    assert page.device_list.count() == 1
    assert page.device_list.currentIndex() == -1
    page.device_list.setCurrentIndex(0)
    assert page.device_list.currentData() == "emulator-1"
    page.refresh_info()
    wait_for_page(app, page)
    assert "Test model" in page.info_label.text()
    assert "1280 × 720" in page.info_label.text()
    page.close()


def test_offline_device_does_not_enable_actions():
    app = QApplication.instance() or QApplication([])

    class OfflineAdb:
        def devices(self):
            return [Device("offline-1", "offline")]

    page = DevicesPage(client_factory=lambda path: OfflineAdb())
    page.refresh_devices()
    wait_for_page(app, page)
    page.device_list.setCurrentIndex(0)
    assert page.device_list.currentData() is None
    assert all(not button.isEnabled() for button in page.buttons[2:])
    page.close()


def test_close_waits_for_worker_then_closes():
    from slime_automation.ui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    window.show()
    window.devices_page._start(lambda worker: time.sleep(0.1), lambda result: None)
    window.close()
    assert window.isVisible()
    wait_for_page(app, window.devices_page)
    app.processEvents()
    assert not window.isVisible()


def test_invalid_screenshot_reports_error():
    app = QApplication.instance() or QApplication([])

    class BadImageAdb(FakeAdb):
        def screenshot(self, serial):
            return b"not a png"

    page = DevicesPage(client_factory=lambda path: BadImageAdb())
    page.refresh_devices()
    wait_for_page(app, page)
    page.device_list.setCurrentIndex(0)
    page.capture()
    wait_for_page(app, page)
    assert "invalid screenshot" in page.status.text()
    assert page.image.isNull()
    page.close()

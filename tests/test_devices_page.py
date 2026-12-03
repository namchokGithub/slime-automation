import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from slime_automation.adb.client import Device
from slime_automation.ui.pages.devices import DevicesPage
from slime_automation.ui.widgets.notifications import NotificationHost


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


def test_device_settings_survive_reopening(tmp_path):
    app = QApplication.instance() or QApplication([])
    path = tmp_path / "settings.json"
    first = DevicesPage(settings_path=path)
    first.adb_path.setText(r"C:\Tools\adb.exe")
    first.host.setText("127.0.0.1")
    first.port.setValue(6610)
    first.save_settings()
    first.close()
    second = DevicesPage(settings_path=path)
    assert second.adb_path.text() == r"C:\Tools\adb.exe"
    assert second.host.text() == "127.0.0.1"
    assert second.port.value() == 6610
    assert second.device_list.currentIndex() == -1
    second.close()
    app.processEvents()


def test_bad_settings_are_safe(tmp_path):
    app = QApplication.instance() or QApplication([])
    path = tmp_path / "settings.json"
    path.write_text('{"adb_path": 12, "host": [], "port": 90000}', encoding="utf-8")
    page = DevicesPage(settings_path=path)
    assert page.adb_path.text() == "adb"
    assert page.host.text() == ""
    assert page.port.value() == 5555
    page.close()
    app.processEvents()


def test_settings_save_when_field_edit_finishes(tmp_path):
    app = QApplication.instance() or QApplication([])
    path = tmp_path / "settings.json"
    page = DevicesPage(settings_path=path)
    page.host.setText("example.local")
    page.host.editingFinished.emit()
    restored = DevicesPage(settings_path=path)
    assert restored.host.text() == "example.local"
    page.close()
    restored.close()
    app.processEvents()


def test_settings_write_failure_is_visible(tmp_path):
    app = QApplication.instance() or QApplication([])
    parent = tmp_path / "not_a_folder"
    parent.write_text("file", encoding="utf-8")
    page = DevicesPage(settings_path=parent / "settings.json")
    page.save_settings()
    assert "Could not save" in page.status.text()
    page.close()
    app.processEvents()


def test_save_device_screenshot_never_overwrites_existing(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog

    app = QApplication.instance() or QApplication([])
    page = DevicesPage()
    page.screenshot_data = b"example png"
    destination = tmp_path / "capture.png"
    monkeypatch.setattr(
        QFileDialog,
        "getSaveFileName",
        lambda *args, **kwargs: (str(destination), "PNG"),
    )
    page.save_screenshot()
    assert destination.read_bytes() == b"example png"
    page.save_screenshot()
    assert "already exists" in page.status.text().lower()
    assert destination.read_bytes() == b"example png"
    page.close()
    app.processEvents()


def test_settings_write_failure_notifies_error(tmp_path):
    app = QApplication.instance() or QApplication([])
    parent = tmp_path / "not_a_folder"
    parent.write_text("file", encoding="utf-8")
    page = DevicesPage(settings_path=parent / "settings.json")
    host = NotificationHost(page)
    page.save_settings()
    (bar,) = host.bars()
    assert bar.level == "error"
    page.close()
    app.processEvents()

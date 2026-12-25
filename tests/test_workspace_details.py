"""Links, menus, and lists of the redesigned workspace."""

import os
import time
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from builder_steps import add_wait
from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from test_flow_builder_page import png

from slime_automation.ui.main_window import MainWindow


class Adb:
    def __init__(self, _path="adb"):
        pass

    def devices(self):
        return [
            SimpleNamespace(serial="other:5555", state="device", details=""),
            SimpleNamespace(serial="game:5555", state="device", details=""),
            SimpleNamespace(serial="old:5555", state="offline", details=""),
        ]

    def connect(self, host, port):
        return f"connected to {host}:{port}"


@pytest.fixture
def window(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    app = QApplication.instance() or QApplication([])
    result = MainWindow()
    result.devices_page.client_factory = Adb
    result.show()
    app.processEvents()
    yield result
    result.close()
    result.deleteLater()


def wait_for_device(window):
    deadline = time.monotonic() + 5
    while window.devices_page.busy and time.monotonic() < deadline:
        QApplication.processEvents()
        time.sleep(0.01)
    assert not window.devices_page.busy


def save_flow(window):
    page = window.flow_builder_page
    page.set_target_resolution((1280, 720))
    page.load_image_bytes(png(1280, 720))
    page.new_flow("daily", "Daily")
    page.add_step("tap_image")
    page.set_box("target", (90, 90, 80, 60))
    add_wait(page, 2)
    assert page.save(), page.status.text()
    return page


def checked_tabs(window):
    return [b.text() for b in window.navigation.buttons() if b.isChecked()]


def test_closing_the_tools_menu_keeps_the_current_tab(window):
    tools = next(b for b in window.navigation.buttons() if b.text() == "Tools")
    QTimer.singleShot(50, window.tools_menu.close)
    QTest.mouseClick(tools, Qt.MouseButton.LeftButton)
    QTest.qWait(100)
    assert checked_tabs(window) == ["Run"]
    tools.setChecked(True)  # the menu closed before the click ended
    tools.clicked.emit()
    assert checked_tabs(window) == ["Run"]
    window.tools_menu.actions()[0].trigger()
    assert checked_tabs(window) == ["Tools"]


def test_offline_devices_cannot_be_selected(window):
    devices = window.devices_page
    devices.refresh_devices()
    wait_for_device(window)
    model = devices.device_list.model()
    enabled = [
        bool(model.item(row).flags() & Qt.ItemFlag.ItemIsEnabled) for row in range(3)
    ]
    assert enabled == [True, True, False]
    assert devices.device_list.currentIndex() == -1


@pytest.mark.parametrize(
    ("host", "expected"), [("game", "game:5555"), ("missing", None)]
)
def test_manual_connection_selects_the_named_device(window, host, expected):
    devices = window.devices_page
    devices.host.setText(host)
    devices.connect_device()
    wait_for_device(window)
    assert devices.device_list.currentData() == expected
    connected = "connected" in window.connection_button.text()
    assert connected == (expected is not None)


def test_run_page_counts_steps_like_the_builder(window):
    window._navigate("Build Flow")
    page = save_flow(window)
    window._navigate("Run")
    assert page.step_list.count() == 2
    assert "2 steps" in window.run_page.details.text()


def test_open_flow_deleted_elsewhere_can_be_saved_again(window):
    page = save_flow(window)
    window._navigate("Library")
    page.entry_path.unlink()
    window._navigate("Build Flow")
    assert "(unsaved)" in page.flow_select.currentText()
    assert page.dirty
    assert page.save(), page.status.text()
    assert page.entry_path.is_file()


def test_builder_text_fits_at_the_default_size(window):
    page = save_flow(window)
    window._navigate("Build Flow")
    page.has_next.setChecked(True)
    page.step_timeout.setValue(45)
    page.step_list.setCurrentRow(0)
    page.has_next.setChecked(True)
    QApplication.processEvents()
    for button in (
        page.zoom_in_button,
        page.zoom_out_button,
        page.undo_button,
        page.select_tool,
        page.draw_tool,
        page.add_button,
    ):
        assert button.width() >= button.sizeHint().width(), button.text()
    assert page.inspector.horizontalScrollBar().maximum() == 0
    assert page.step_list.horizontalScrollBar().maximum() == 0
    assert page.step_list.item(0).toolTip(0) == page.step_list.item(0).text(0)
    page.set_action("condition")
    page.advanced_button.setChecked(True)
    QApplication.processEvents()
    page.set_action("tap_image")
    QApplication.processEvents()
    assert page.inspector.horizontalScrollBar().maximum() == 0
    assert not page.add_button.visibleRegion().isEmpty()
    assert (
        page.add_button.visibleRegion().boundingRect().size() == page.add_button.size()
    )


def test_header_fits_at_the_minimum_size(window):
    window.devices_page.device_list.addItem("game", "game:5555")
    window.devices_page.device_list.setCurrentIndex(0)
    window.resize(window.minimumSize())
    QApplication.processEvents()
    for button in (*window.navigation.buttons(), window.connection_button):
        assert button.width() >= button.sizeHint().width(), button.text()


# ----- Export and Import on Run -------------------------------------------------


def other_window(tmp_path, monkeypatch):
    folder = tmp_path / "other"
    folder.mkdir()
    monkeypatch.chdir(folder)
    window = MainWindow()
    window.show()
    QApplication.processEvents()
    return window


def pick_file(monkeypatch, method, path):
    from PySide6.QtWidgets import QFileDialog

    monkeypatch.setattr(QFileDialog, method, lambda *_args: (str(path), ""))


def last_notification(window):
    return window.notifications.bars()[0]


def test_run_exports_the_selected_flow_and_imports_it_elsewhere(
    window, tmp_path, monkeypatch
):
    window._navigate("Build Flow")
    save_flow(window)
    window.flow_builder_page.new_flow("weekly", "Weekly")
    add_wait(window.flow_builder_page, 1)
    window.flow_builder_page.save()
    window._navigate("Run")
    run = window.run_page
    run.flows.setCurrentRow(1)  # Weekly was saved last and comes first
    assert run.flows.currentItem().text() == "Daily"
    pick_file(monkeypatch, "getSaveFileName", tmp_path / "daily")
    run.export_button.click()
    assert (tmp_path / "daily.zip").is_file()
    assert last_notification(window).level == "success"
    # The flow open in Build Flow is another one and stays open.
    assert window.flow_builder_page.draft.flow_id == "weekly"

    other = other_window(tmp_path, monkeypatch)
    builder = other.flow_builder_page
    builder.new_flow("mine", "Mine")
    add_wait(builder, 1)
    pick_file(monkeypatch, "getOpenFileName", tmp_path / "daily.zip")
    other.run_page.import_button.click()
    assert other.run_page.flows.currentItem().text() == "Daily"
    assert builder.templates.list()
    # An unsaved flow in Build Flow is neither replaced nor saved.
    assert builder.draft.flow_id == "mine"
    assert builder.dirty
    assert "Daily" in [row.text() for row in builder.flow_select.flows.rows()]
    other.close()


def test_run_export_says_when_open_changes_are_left_out(window, tmp_path, monkeypatch):
    window._navigate("Build Flow")
    save_flow(window)
    builder = window.flow_builder_page
    add_wait(builder, 3)
    window._navigate("Run")
    pick_file(monkeypatch, "getSaveFileName", tmp_path / "daily.zip")
    window.run_page.export_button.click()
    assert (tmp_path / "daily.zip").is_file()
    assert last_notification(window).level == "warning"
    assert "Unsaved changes" in last_notification(window).text
    assert builder.dirty


def test_run_import_reports_a_bad_file_and_keeps_the_run_result(
    window, tmp_path, monkeypatch
):
    bad = tmp_path / "bad.zip"
    bad.write_bytes(b"not a zip")
    before = window.run_page.activity.text()
    pick_file(monkeypatch, "getOpenFileName", bad)
    window.run_page.import_button.click()
    assert last_notification(window).level == "error"
    assert window.run_page.activity.text() == before
    assert window.run_page.flows.count() == 0


def test_run_export_and_import_are_off_when_they_cannot_work(window):
    run = window.run_page
    assert not run.export_button.isEnabled()  # nothing to export
    assert run.import_button.isEnabled()
    window._navigate("Build Flow")
    save_flow(window)
    window._navigate("Run")
    assert run.export_button.isEnabled()
    window.flow_builder_page.run_worker = SimpleNamespace(
        workflow=run._entry().workflow, serial="game:5555"
    )
    run.update_controls()
    assert not run.export_button.isEnabled()
    assert not run.import_button.isEnabled()
    window.flow_builder_page.run_worker = None
    run.update_controls()
    assert run.import_button.isEnabled()

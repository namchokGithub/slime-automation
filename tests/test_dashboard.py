import json
import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication

from slime_automation.storage.templates import TemplateStore
from slime_automation.storage.workflows import WorkflowStore
from slime_automation.ui.pages.dashboard import DashboardPage


class DevicePage:
    class Control:
        def setEnabled(self, value):
            self.enabled = value

        def currentData(self):
            return "test-serial"

        def text(self):
            return "adb"

    def __init__(self):
        self.device_list = self.Control()
        self.adb_path = self.Control()
        self.control = self.Control()

    def setEnabled(self, value):
        self.control.setEnabled(value)

    @property
    def busy(self):
        return False


class Adapter:
    def is_connected(self, serial):
        return True

    def detect(self, serial, template, threshold, roi=None):
        return (5, 5)

    def tap(self, *args):
        raise AssertionError("Dry run attempted input")

    def swipe(self, *args):
        raise AssertionError("Dry run attempted input")


def test_dashboard_runs_selected_workflow_only_in_dryrun(tmp_path):
    import cv2
    import numpy as np

    app = QApplication.instance() or QApplication([])
    root = tmp_path / "workflows"
    root.mkdir()
    (root / "sample.json").write_text(
        json.dumps(
            {
                "id": "sample",
                "name": "Sample",
                "steps": [
                    {
                        "id": "go",
                        "action": "tap_template",
                        "template": "home",
                        "expected_state": "home",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    store = TemplateStore(tmp_path / "templates")
    data = cv2.imencode(".png", np.arange(1200, dtype=np.uint8).reshape(20, 20, 3))[
        1
    ].tobytes()
    store.create(data, "home", "", 0.8)
    devices = DevicePage()
    page = DashboardPage(
        devices,
        WorkflowStore(tmp_path / "saved", root),
        store,
        adapter_factory=lambda *_: Adapter(),
    )
    page.workflow_select.setCurrentIndex(0)
    page.start()
    deadline = time.monotonic() + 3
    while page.busy and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.005)
    app.processEvents()
    assert not page.busy
    assert "completed" in page.status.text().lower()
    assert "go" in page.step.text()
    assert devices.control.enabled
    page.close()


def test_main_window_uses_dashboard():
    from slime_automation.ui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    assert window.pages.widget(0) is window.dashboard_page
    window.close()
    app.processEvents()


def test_dashboard_saves_diagnostic_screenshot_on_failure(tmp_path):
    import cv2
    import numpy as np

    app = QApplication.instance() or QApplication([])
    root = tmp_path / "flows"
    root.mkdir()
    (root / "sample.json").write_text(
        json.dumps(
            {
                "id": "sample",
                "name": "Sample",
                "steps": [{"id": "d", "action": "detect", "template": "home"}],
            }
        ),
        encoding="utf-8",
    )
    store = TemplateStore(tmp_path / "templates")
    png = cv2.imencode(".png", np.arange(1200, dtype=np.uint8).reshape(20, 20, 3))[
        1
    ].tobytes()
    store.create(png, "home", "", 0.8)

    class Failing(Adapter):
        def detect(self, serial, template, threshold, roi=None):
            return None

        def capture_diagnostic(self, serial):
            return png

    page = DashboardPage(
        DevicePage(),
        WorkflowStore(tmp_path / "saved", root),
        store,
        adapter_factory=lambda *_: Failing(),
        diagnostics_directory=tmp_path / "diagnostics",
    )
    page.start()
    deadline = time.monotonic() + 3
    while page.busy and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.005)
    app.processEvents()
    assert "not detected" in page.status.text().lower()
    assert len(list((tmp_path / "diagnostics").glob("*.png"))) == 1
    page.close()


def test_retry_check_reports_ambiguous_without_enabling_input(tmp_path):
    from slime_automation.engine.retry_state import RetryState

    app = QApplication.instance() or QApplication([])
    page = DashboardPage(
        DevicePage(),
        WorkflowStore(tmp_path / "saved", tmp_path / "builtin"),
        TemplateStore(tmp_path / "templates"),
        retry_inspector=lambda *args: RetryState.AMBIGUOUS,
    )
    page.check_retry()
    deadline = time.monotonic() + 3
    while page.busy and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.005)
    app.processEvents()
    assert not page.busy
    assert "ambiguous" in page.status.text().lower()
    assert "no action" in page.status.text().lower()
    page.close()

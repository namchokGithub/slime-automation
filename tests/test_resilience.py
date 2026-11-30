"""Failure-path checks using local files and simulated devices only."""

import os
import threading
import time

import cv2
import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication

from slime_automation.adb.client import Device
from slime_automation.engine.adapter import AdbVisionDevice
from slime_automation.engine.models import Workflow
from slime_automation.engine.runner import WorkflowError, WorkflowRunner
from slime_automation.storage.workflows import WorkflowStore, WorkflowStoreError
from slime_automation.ui.main_window import MainWindow
from slime_automation.ui.pages.dashboard import DashboardPage


def make_workflow():
    return {
        "id": "resilience",
        "name": "Resilience",
        "steps": [{"id": "check", "action": "detect", "template": "home"}],
    }


def wait_until(app, predicate, timeout=3):
    deadline = time.monotonic() + timeout
    while not predicate() and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.005)
    app.processEvents()
    return predicate()


def test_close_window_waits_for_matching_to_stop(tmp_path, monkeypatch):
    from slime_automation.ui.pages import vision

    app = QApplication.instance() or QApplication([])
    monkeypatch.chdir(tmp_path)
    started, release, interrupted = (
        threading.Event(),
        threading.Event(),
        threading.Event(),
    )
    image = np.random.default_rng(21).integers(0, 256, (40, 40, 3), dtype=np.uint8)
    png = cv2.imencode(".png", image)[1].tobytes()
    template = tmp_path / "template.png"
    template.write_bytes(cv2.imencode(".png", image[:10, :10])[1].tobytes())

    def slow_match(*args, cancelled, **kwargs):
        started.set()
        while not release.wait(0.005):
            if cancelled():
                interrupted.set()
                release.wait(2)
                break
        return []

    monkeypatch.setattr(vision, "find_templates", slow_match)
    window = MainWindow()
    window.show()
    window.vision_page.set_screenshot(png)
    window.vision_page.set_templates([template])
    window.vision_page.run_match()
    try:
        assert wait_until(app, started.is_set)
        window.close()
        assert wait_until(app, interrupted.is_set)
        assert window.isVisible()
        assert window.vision_page.busy
    finally:
        release.set()
        assert wait_until(app, lambda: not window.vision_page.busy)
        assert wait_until(app, lambda: not window.isVisible())
        window.close()


def test_disconnect_during_detection_discards_match_and_sends_no_input():
    class DeviceDuringDetection:
        def __init__(self):
            self.connected = True
            self.actions = []

        def is_connected(self, serial):
            return self.connected

        def detect(self, serial, template, threshold, roi=None):
            self.connected = False
            return (10, 10)

        def tap(self, *args):
            self.actions.append(args)

    device = DeviceDuringDetection()
    flow = Workflow.model_validate(
        {
            "id": "w",
            "name": "test",
            "steps": [
                {
                    "id": "tap",
                    "action": "tap_template",
                    "template": "home",
                    "expected_state": "home",
                }
            ],
        }
    )
    runner = WorkflowRunner(device)
    with pytest.raises(WorkflowError, match="disconnected"):
        runner.run(flow, "selected", dry_run=True)
    assert device.actions == []
    assert not runner.running


def test_deleted_template_fails_detection_and_never_sends_input(tmp_path):
    image = np.random.default_rng(22).integers(0, 256, (40, 40, 3), dtype=np.uint8)
    png = cv2.imencode(".png", image)[1].tobytes()
    path = tmp_path / "home.png"
    path.write_bytes(png)

    class Adb:
        def __init__(self):
            self.actions = []

        def devices(self):
            return [Device("selected", "device")]

        def screenshot(self, serial):
            path.unlink(missing_ok=True)
            return png

        def tap(self, *args):
            self.actions.append(args)

    adb = Adb()
    runner = WorkflowRunner(AdbVisionDevice(adb, {"home": path}))
    with pytest.raises(ValueError, match="Cannot read image"):
        runner.run(Workflow.model_validate(make_workflow()), "selected", dry_run=True)
    assert adb.actions == []


def test_changed_workflow_is_not_overwritten_or_deleted(tmp_path):
    store = WorkflowStore(tmp_path / "workflows", tmp_path / "builtin")
    entry = store.create(make_workflow())
    initial = entry.path.read_bytes()
    external = initial.replace(b"Resilience", b"External edit")
    entry.path.write_bytes(external)
    local = make_workflow()
    local["name"] = "Local edit"
    with pytest.raises(WorkflowStoreError, match="changed on disk"):
        store.update(entry.path, local, initial)
    assert entry.path.read_bytes() == external
    with pytest.raises(WorkflowStoreError, match="changed on disk"):
        store.delete(entry.path, initial)
    assert entry.path.read_bytes() == external


def test_dry_run_keeps_workflow_snapshot_if_file_changes(tmp_path):
    store = WorkflowStore(tmp_path / "workflows", tmp_path / "builtin")
    data = make_workflow()
    data["steps"].append({"id": "second", "action": "detect", "template": "next"})
    entry = store.create(data)
    loaded = store.read(entry.path)
    seen = []

    class DeviceAdapter:
        def is_connected(self, serial):
            return True

        def detect(self, serial, template, threshold, roi=None):
            seen.append(template)
            if len(seen) == 1:
                entry.path.write_text("{invalid external edit", encoding="utf-8")
            return (1, 1)

    WorkflowRunner(DeviceAdapter()).run(loaded, "selected", dry_run=True)
    assert seen == ["home", "next"]
    assert entry.path.read_text(encoding="utf-8") == "{invalid external edit"


def test_dashboard_reports_disconnect_and_restores_device_controls(tmp_path):
    from slime_automation.storage.templates import TemplateStore

    app = QApplication.instance() or QApplication([])
    store = WorkflowStore(tmp_path / "workflows", tmp_path / "builtin")
    store.create(make_workflow())
    templates = TemplateStore(tmp_path / "templates")
    image = np.random.default_rng(23).integers(0, 256, (20, 20, 3), dtype=np.uint8)
    templates.create(cv2.imencode(".png", image)[1].tobytes(), "home", "", 0.8)

    class Control:
        def currentData(self):
            return "selected"

        def text(self):
            return "unused"

    class Devices:
        busy = False
        device_list = Control()
        adb_path = Control()
        enabled = True

        def setEnabled(self, enabled):
            self.enabled = enabled

    class Disconnecting:
        connected = True

        def is_connected(self, serial):
            return self.connected

        def detect(self, serial, template, threshold, roi=None):
            self.connected = False
            return (1, 1)

    devices = Devices()
    page = DashboardPage(
        devices, store, templates, adapter_factory=lambda *_: Disconnecting()
    )
    page.start()
    try:
        assert wait_until(app, lambda: not page.busy)
        assert "disconnected" in page.status.text().lower()
        assert devices.enabled
        assert "Found" not in page.results.toPlainText()
    finally:
        page.close()
        app.processEvents()

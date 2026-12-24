import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import cv2
import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

from slime_automation.storage.templates import TemplateStore
from slime_automation.storage.workflows import WorkflowStore
from slime_automation.ui.pages.flow_builder import FlowBuilderPage
from slime_automation.ui.pages.run import RunPage
from slime_automation.ui.widgets.notifications import NotificationHost


class DevicePage:
    class Control:
        def setEnabled(self, value):
            pass

        def currentData(self):
            return "test-serial"

        def text(self):
            return "adb"

    def __init__(self):
        self.device_list = self.Control()
        self.adb_path = self.Control()
        self.enabled = True

    def setEnabled(self, value):
        self.enabled = value

    @property
    def busy(self):
        return False


class Adapter:
    def __init__(self, missing=(), delay=0.0):
        self.taps = []
        self.missing = set(missing)
        self.delay = delay
        self.templates = {}
        self.size = (1280, 720)

    def is_connected(self, serial):
        return True

    def screen_size(self, serial):
        return self.size

    def detect(self, serial, template, threshold, roi=None):
        if self.delay:
            time.sleep(self.delay)
        assert template in self.templates and self.templates[template].is_file()
        return None if template in self.missing else (5, 5)

    def tap(self, serial, x, y):
        self.taps.append((serial, x, y))

    def swipe(self, *args):
        raise AssertionError("unexpected swipe")

    def capture_diagnostic(self, serial):
        return cv2.imencode(".png", np.zeros((4, 4, 3), np.uint8))[1].tobytes()


def png():
    image = np.full((720, 1280, 3), 60, np.uint8)
    cv2.rectangle(image, (100, 100), (140, 130), (255, 255, 255), -1)
    return cv2.imencode(".png", image)[1].tobytes()


@pytest.fixture
def setup(tmp_path):
    app = QApplication.instance() or QApplication([])
    adapter = Adapter()
    confirms = []

    def factory(executable, paths):
        adapter.templates = dict(paths)
        return adapter

    def confirm(serial):
        confirms.append(serial)
        return True

    builtin = tmp_path / "builtin"
    builtin.mkdir()
    page = FlowBuilderPage(
        DevicePage(),
        WorkflowStore(tmp_path / "workflows", builtin),
        TemplateStore(tmp_path / "templates"),
        settings_path=tmp_path / "preferences.json",
        adapter_factory=factory,
        preferences=lambda: (0.01, False),
        diagnostics_directory=tmp_path / "diagnostics",
        confirm_live=confirm,
    )
    page.set_target_resolution((1280, 720))
    page.load_image_bytes(png())
    page.new_flow("daily", "Daily")
    yield app, page, adapter, confirms
    page.deleteLater()


def add_steps(page, count):
    for _ in range(count):
        page.set_box("target", (100, 100, 40, 30))
        page.add_step()


def finish(app, page):
    worker = page.run_worker
    assert worker is not None
    assert worker.wait(5000)
    deadline = time.monotonic() + 5
    while page.run_worker is not None and time.monotonic() < deadline:
        app.processEvents()
    assert page.run_worker is None


def test_run_flow_sends_live_taps(setup):
    app, page, adapter, _ = setup
    add_steps(page, 1)
    page.run_flow()
    finish(app, page)
    assert adapter.taps == [("test-serial", 5, 5)]
    assert page.last_outcome == "completed"


def test_run_page_executes_saved_flow_and_keeps_unsaved_editor_changes(setup):
    app, builder, adapter, confirms = setup
    add_steps(builder, 1)
    assert builder.save()
    add_steps(builder, 1)
    run_page = RunPage(builder)
    run_page.start_button.click()
    assert builder.run_worker.workflow.name == "Daily"
    assert not run_page.stop_button.isHidden()
    finish(app, builder)
    assert adapter.taps == [("test-serial", 5, 5)]
    assert confirms == ["test-serial"]
    assert builder.dirty
    assert len(builder.draft.items) == 2
    assert run_page.result.text() == "Completed"

    adapter.delay = 0.2
    run_page.start_button.click()
    run_page.stop_button.click()
    finish(app, builder)
    assert run_page.result.text() == "Stopped"
    assert adapter.taps == [("test-serial", 5, 5)]
    assert confirms == ["test-serial"]
    run_page.close()


def test_run_requires_confirmation(setup):
    _, page, adapter, confirms = setup
    page.confirm_live = lambda serial: confirms.append(serial) or False
    add_steps(page, 1)
    page.run_flow()
    assert page.run_worker is None
    assert confirms == ["test-serial"]
    assert adapter.taps == []


def test_confirmation_asked_once_per_session(setup):
    app, page, adapter, confirms = setup
    add_steps(page, 1)
    page.run_flow()
    finish(app, page)
    page.run_flow()
    finish(app, page)
    assert confirms == ["test-serial"]
    assert len(adapter.taps) == 2


def test_test_step_runs_only_that_step(setup):
    app, page, adapter, _ = setup
    add_steps(page, 2)
    page.mode_point.setChecked(True)
    page.set_box("target", (200, 200, 10, 10))
    page.add_step()
    page.test_step(2)
    finish(app, page)
    assert adapter.taps == [("test-serial", 205, 205)]


def test_test_step_unsaved_uses_temp_and_cleans_up(setup):
    app, page, adapter, _ = setup
    add_steps(page, 1)
    page.test_step(0)
    finish(app, page)
    assert adapter.taps == [("test-serial", 5, 5)]
    assert page.templates.list() == []
    assert list(page.temp_directory.glob("*.png")) == []
    assert page.entry_path is None


def test_test_step_cleanup_on_failure(setup):
    app, page, adapter, _ = setup
    page.step_timeout.setValue(0.5)
    add_steps(page, 1)
    adapter.missing = {"daily__s01_target"}
    page.test_step(0)
    finish(app, page)
    assert page.last_outcome == "failed"
    assert list(page.temp_directory.glob("*.png")) == []
    assert adapter.taps == []


def test_stop(setup):
    app, page, adapter, _ = setup
    adapter.delay = 0.2
    add_steps(page, 3)
    page.run_flow()
    page.stop()
    finish(app, page)
    assert page.last_outcome == "stopped"


def test_unexpected_screen_no_tap(setup):
    app, page, adapter, _ = setup
    page.check_other.setChecked(True)
    page.set_box("check", (0, 0, 20, 20))
    add_steps(page, 1)
    assert page.save()
    adapter.missing = {"daily__s01_check"}
    page.run_flow()
    finish(app, page)
    assert page.last_outcome == "failed"
    assert "not detected" in page.status.text()
    assert adapter.taps == []
    assert page.diagnostic_button.isEnabled()


def test_refuses_when_other_page_busy(setup):
    _, page, _, confirms = setup
    page.is_other_busy = lambda: True
    add_steps(page, 1)
    page.run_flow()
    assert page.run_worker is None
    assert confirms == []


def test_running_disables_editing(setup):
    app, page, adapter, _ = setup
    adapter.delay = 0.05
    states = []
    page.running_changed.connect(states.append)
    add_steps(page, 1)
    page.run_flow()
    assert not page.add_button.isEnabled()
    finish(app, page)
    assert page.add_button.isEnabled()
    assert states == [True, False]


def test_failed_run_notifies_error(setup):
    app, page, adapter, _ = setup
    host = NotificationHost(page)
    page.step_timeout.setValue(0.5)
    add_steps(page, 1)
    adapter.missing = {"daily__s01_target"}
    page.run_flow()
    finish(app, page)
    assert host.bars()[0].level == "error"


@pytest.mark.parametrize("start", ["run_flow", "test_step"])
def test_changed_device_resolution_sends_no_taps(setup, start):
    app, page, adapter, _ = setup
    add_steps(page, 1)
    adapter.size = (1920, 1080)
    page.run_flow() if start == "run_flow" else page.test_step(0)
    finish(app, page)
    assert adapter.taps == []
    assert page.last_outcome == "failed"
    assert "1280 × 720" in page.status.text()
    assert "1920 × 1080" in page.status.text()

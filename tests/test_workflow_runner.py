import threading
import time

import pytest

from slime_automation.engine.models import Workflow
from slime_automation.engine.runner import (
    WorkflowError,
    WorkflowRunner,
    WorkflowStopped,
)


class FakeDevice:
    def __init__(self):
        self.current = {"home": (10, 20), "button": (40, 50)}
        self.actions = []
        self.connected = True

    def detect(self, serial, template, threshold, roi=None):
        return self.current.get(template)

    def tap(self, serial, x, y):
        self.actions.append(("tap", serial, x, y))

    def swipe(self, serial, x1, y1, x2, y2, duration):
        self.actions.append(("swipe", serial, x1, y1, x2, y2, duration))

    def is_connected(self, serial):
        return self.connected


def make_workflow(steps, **kw):
    return Workflow.model_validate({"id": "test", "name": "Test", "steps": steps, **kw})


def test_dry_run_and_guard():
    device = FakeDevice()
    wf = make_workflow(
        [
            {
                "id": "t",
                "action": "tap_template",
                "expected_state": "home",
                "template": "button",
            }
        ]
    )
    WorkflowRunner(device).run(wf, "dev1", dry_run=True)
    assert device.actions == []
    WorkflowRunner(device).run(wf, "dev1", dry_run=False)
    assert device.actions == [("tap", "dev1", 40, 50)]
    device.current.pop("home")
    with pytest.raises(WorkflowError, match="Unexpected"):
        WorkflowRunner(device).run(wf, "dev1", dry_run=False)
    assert len(device.actions) == 1


def test_condition_loop_subworkflow_and_limits():
    device = FakeDevice()
    child = Workflow.model_validate(
        {
            "id": "child",
            "name": "Child",
            "steps": [{"id": "child_detect", "action": "detect", "template": "home"}],
        }
    )
    wf = make_workflow(
        [
            {
                "id": "c",
                "action": "condition",
                "template": "home",
                "then": [
                    {
                        "id": "l",
                        "action": "loop",
                        "count": 2,
                        "steps": [
                            {
                                "id": "call",
                                "action": "run_workflow",
                                "workflow": "child",
                            }
                        ],
                    }
                ],
                "otherwise": [],
            }
        ],
        max_steps=3,
    )
    with pytest.raises(WorkflowError, match="step limit"):
        WorkflowRunner(device, {"child": child}).run(wf, "dev1", dry_run=True)


def test_disconnect_and_wait_timeout_stop():
    device = FakeDevice()
    device.connected = False
    wf = make_workflow([{"id": "wait", "action": "wait", "seconds": 0.01}])
    with pytest.raises(WorkflowError, match="disconnected"):
        WorkflowRunner(device).run(wf, "dev1", dry_run=True)
    device.connected = True
    wf = make_workflow(
        [{"id": "find", "action": "wait_for", "template": "missing", "timeout": 0.05}]
    )
    with pytest.raises(WorkflowError, match="timed out"):
        WorkflowRunner(device, poll_interval=0.01).run(wf, "dev1", dry_run=True)


def test_pause_resume_revalidates_state_before_input():
    device = FakeDevice()
    runner = WorkflowRunner(device, poll_interval=0.01)
    wf = make_workflow(
        [
            {"id": "wait", "action": "wait", "seconds": 0.1},
            {"id": "tap", "action": "tap", "expected_state": "home", "x": 1, "y": 2},
        ]
    )
    errors = []

    def run():
        try:
            runner.run(wf, "dev1", dry_run=False)
        except WorkflowError as exc:
            errors.append(str(exc))

    thread = threading.Thread(target=run)
    thread.start()
    time.sleep(0.02)
    runner.pause()
    device.current.pop("home")
    runner.resume()
    thread.join(2)
    assert not thread.is_alive()
    assert errors and "Unexpected" in errors[0]
    assert not device.actions


def test_stop_interrupts_wait():
    runner = WorkflowRunner(FakeDevice(), poll_interval=0.01)
    wf = make_workflow([{"id": "wait", "action": "wait", "seconds": 10}])
    errors = []

    def run():
        try:
            runner.run(wf, "dev1", dry_run=True)
        except WorkflowStopped:
            errors.append("stopped")

    thread = threading.Thread(target=run)
    thread.start()
    time.sleep(0.05)
    runner.stop()
    thread.join(2)
    assert errors == ["stopped"]


def test_pause_during_state_detection_does_not_use_stale_match():
    started, release = threading.Event(), threading.Event()

    class BlockingDevice(FakeDevice):
        def detect(self, serial, template, threshold, roi=None):
            result = self.current.get(template)
            if template == "home" and not started.is_set():
                started.set()
                assert release.wait(2)
            return result

    device = BlockingDevice()
    runner = WorkflowRunner(device, poll_interval=0.01)
    wf = make_workflow(
        [{"id": "tap", "action": "tap", "expected_state": "home", "x": 1, "y": 2}]
    )
    errors = []

    def run():
        try:
            runner.run(wf, "dev1", dry_run=False)
        except WorkflowError as exc:
            errors.append(str(exc))

    thread = threading.Thread(target=run)
    thread.start()
    assert started.wait(2)
    runner.pause()
    device.current.pop("home")
    release.set()
    runner.resume()
    thread.join(2)
    assert errors and "Unexpected" in errors[0]
    assert device.actions == []


def test_wait_for_retries_bounded_and_finds_eventual_match():
    class Delayed(FakeDevice):
        def __init__(self):
            super().__init__()
            self.calls = 0

        def detect(self, serial, template, threshold, roi=None):
            self.calls += 1
            return (1, 1) if self.calls >= 4 else None

    device = Delayed()
    wf = make_workflow(
        [
            {
                "id": "find",
                "action": "wait_for",
                "template": "home",
                "timeout": 0.025,
                "retry_limit": 2,
            }
        ]
    )
    WorkflowRunner(device, poll_interval=0.01).run(wf, "dev1", dry_run=True)
    assert device.calls >= 4


def test_recursive_and_missing_workflows_fail_before_input():
    wf = make_workflow([{"id": "call", "action": "run_workflow", "workflow": "child"}])
    device = FakeDevice()
    with pytest.raises(WorkflowError, match="not found"):
        WorkflowRunner(device).run(wf, "dev1", dry_run=False)
    child = Workflow.model_validate(
        {
            "id": "child",
            "name": "Child",
            "steps": [{"id": "loop", "action": "run_workflow", "workflow": "test"}],
        }
    )
    with pytest.raises(WorkflowError, match="Recursive"):
        WorkflowRunner(device, {"child": child, "test": wf}).run(
            wf, "dev1", dry_run=False
        )
    assert not device.actions


def test_mutated_workflow_is_revalidated_before_execution():
    from pydantic import ValidationError

    wf = make_workflow([{"id": "w", "action": "wait", "seconds": 0.01}])
    wf.steps.append({"id": "unsafe", "action": "tap", "x": 1, "y": 1})
    device = FakeDevice()
    with pytest.raises((WorkflowError, ValidationError)):
        WorkflowRunner(device).run(wf, "dev1", dry_run=False)
    assert not device.actions


def test_step_limit_and_real_input_never_repeat_after_next_state_timeout():
    device = FakeDevice()
    wf = make_workflow(
        [
            {
                "id": "t",
                "action": "tap",
                "expected_state": "home",
                "expected_next": "never",
                "timeout": 0.03,
                "x": 1,
                "y": 2,
            }
        ]
    )
    with pytest.raises(WorkflowError, match="timed out"):
        WorkflowRunner(device, poll_interval=0.01).run(wf, "dev1", dry_run=False)
    assert device.actions == [("tap", "dev1", 1, 2)]


def test_two_runners_cannot_control_one_device_concurrently():
    from slime_automation.engine.device_lock import DeviceBusyError

    started, release = threading.Event(), threading.Event()

    class Blocked(FakeDevice):
        def detect(self, serial, template, threshold, roi=None):
            started.set()
            assert release.wait(2)
            return super().detect(serial, template, threshold)

    device = Blocked()
    wf = make_workflow([{"id": "d", "action": "detect", "template": "home"}])
    thread = threading.Thread(
        target=lambda: WorkflowRunner(device).run(wf, "dev1", dry_run=True)
    )
    thread.start()
    assert started.wait(2)
    try:
        with pytest.raises(DeviceBusyError):
            WorkflowRunner(device).run(wf, "dev1", dry_run=True)
    finally:
        release.set()
        thread.join(2)
    assert not thread.is_alive()


def test_detection_roi_is_forwarded():
    class Regions(FakeDevice):
        def __init__(self):
            super().__init__()
            self.regions = []

        def detect(self, serial, template, threshold, roi=None):
            self.regions.append(roi)
            return super().detect(serial, template, threshold)

    device = Regions()
    wf = make_workflow(
        [{"id": "d", "action": "detect", "template": "home", "roi": [1, 2, 30, 40]}]
    )
    WorkflowRunner(device).run(wf, "dev1", dry_run=True)
    assert device.regions == [(1, 2, 30, 40)]


def test_failure_retains_diagnostic_if_adapter_offers_it():
    class DiagnosticDevice(FakeDevice):
        def capture_diagnostic(self, serial):
            return b"png bytes"

    device = DiagnosticDevice()
    wf = make_workflow([{"id": "d", "action": "detect", "template": "missing"}])
    runner = WorkflowRunner(device)
    with pytest.raises(WorkflowError):
        runner.run(wf, "dev1", dry_run=True)
    assert runner.last_diagnostic == b"png bytes"


def test_stop_before_run_is_not_lost():
    runner = WorkflowRunner(FakeDevice())
    runner.stop()
    wf = make_workflow([{"id": "wait", "action": "wait", "seconds": 0.01}])
    with pytest.raises(WorkflowStopped):
        runner.run(wf, "dev1", dry_run=True)


def test_step_progress_callback_receives_action_and_id():
    progress = []
    runner = WorkflowRunner(
        FakeDevice(),
        on_step=lambda step_id, action, count: progress.append(
            (step_id, action, count)
        ),
    )
    wf = make_workflow([{"id": "detect_home", "action": "detect", "template": "home"}])
    runner.run(wf, "dev1", dry_run=True)
    assert progress == [("detect_home", "detect", 1)]


def test_pause_before_run_remains_paused_until_resume():
    device = FakeDevice()
    runner = WorkflowRunner(device, poll_interval=0.01)
    runner.pause()
    wf = make_workflow(
        [{"id": "tap", "action": "tap", "expected_state": "home", "x": 1, "y": 2}]
    )
    thread = threading.Thread(target=lambda: runner.run(wf, "dev1", dry_run=False))
    thread.start()
    time.sleep(0.05)
    assert not device.actions
    runner.resume()
    thread.join(2)
    assert device.actions == [("tap", "dev1", 1, 2)]


def test_detection_events_report_found_missing_and_branch_without_input():
    events = []
    device = FakeDevice()
    wf = make_workflow(
        [
            {"id": "exists", "action": "detect", "template": "home", "threshold": 0.9},
            {
                "id": "branch",
                "action": "condition",
                "template": "missing",
                "threshold": 0.7,
                "then": [],
                "otherwise": [{"id": "last", "action": "detect", "template": "button"}],
            },
        ]
    )
    runner = WorkflowRunner(device, on_detection=events.append)
    runner.run(wf, "dev1", dry_run=True)
    assert [(e.step_id, e.template, e.status, e.threshold) for e in events] == [
        ("exists", "home", "found", 0.9),
        ("branch", "missing", "not_found", 0.7),
        ("last", "button", "found", 0.8),
    ]
    assert events[0].center == (10, 20)
    assert not device.actions


def test_missing_detection_and_wait_timeout_are_reported_once():
    device = FakeDevice()
    events = []
    wf = make_workflow(
        [
            {
                "id": "find",
                "action": "wait_for",
                "template": "missing",
                "timeout": 0.025,
                "retry_limit": 1,
            }
        ]
    )
    runner = WorkflowRunner(device, poll_interval=0.01, on_detection=events.append)
    with pytest.raises(WorkflowError, match="timed out"):
        runner.run(wf, "dev1", dry_run=True)
    assert len(events) == 1
    assert events[0].status == "not_confirmed"
    assert events[0].template == "missing"


def test_dry_run_reports_expected_next_skipped():
    device = FakeDevice()
    events = []
    wf = make_workflow(
        [
            {
                "id": "tap",
                "action": "tap_template",
                "expected_state": "home",
                "template": "button",
                "expected_next": "next",
            }
        ]
    )
    WorkflowRunner(device, on_detection=events.append).run(wf, "dev1", dry_run=True)
    assert [(e.template, e.status) for e in events] == [
        ("home", "found"),
        ("button", "found"),
        ("next", "skipped"),
    ]
    assert not device.actions


def test_wait_for_reports_found_center_once():
    device = FakeDevice()
    events = []
    wf = make_workflow(
        [{"id": "wait", "action": "wait_for", "template": "home", "timeout": 1.0}]
    )
    WorkflowRunner(device, on_detection=events.append).run(wf, "dev1", dry_run=True)
    assert len(events) == 1
    assert events[0].status == "found"
    assert events[0].center == (10, 20)


def test_detection_roles_distinguish_state_target_and_skipped_next():
    device = FakeDevice()
    events = []
    wf = make_workflow(
        [
            {
                "id": "tap",
                "action": "tap_template",
                "expected_state": "home",
                "template": "button",
                "expected_next": "next",
            }
        ]
    )
    WorkflowRunner(device, on_detection=events.append).run(wf, "dev1", dry_run=True)
    assert [event.role for event in events] == [
        "required screen",
        "tap target",
        "expected next screen",
    ]

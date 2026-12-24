"""Tap Center and Press Key, duplicating a step, and the step name field."""

import os
import subprocess

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from pydantic import ValidationError
from test_flow_builder_run import add_steps, finish, setup  # noqa: F401
from test_flow_builder_screens import make_page, page  # noqa: F401
from test_workflow_runner import FakeDevice, make_workflow

from slime_automation.adb.client import AdbClient, AdbError
from slime_automation.engine.dryrun import prepare_dry_run
from slime_automation.engine.runner import WorkflowRunner, WorkflowStopped
from slime_automation.ui.dialogs.step_editor import StepEditor

CENTER = {"id": "c", "action": "tap_center"}
BACK = {"id": "k", "action": "press_key", "key": "BACK"}


class Device(FakeDevice):
    def screen_size(self, serial):
        return 1281, 720

    def press_key(self, serial, key):
        self.actions.append(("key", serial, key))


def test_runner_taps_the_centre_and_presses_keys_without_an_image():
    device = Device()
    device.current = {}
    flow = make_workflow([CENTER, BACK])
    WorkflowRunner(device).run(flow, "dev1", dry_run=True)
    assert device.actions == []
    WorkflowRunner(device).run(flow, "dev1", dry_run=False)
    assert device.actions == [("tap", "dev1", 640, 360), ("key", "dev1", "BACK")]


@pytest.mark.parametrize("step", [CENTER, BACK])
def test_a_stop_during_the_size_check_sends_nothing(step):
    device = Device()
    runner = WorkflowRunner(device)
    original = device.is_connected

    def connected(serial):
        runner.stop()
        return original(serial)

    device.is_connected = connected
    with pytest.raises(WorkflowStopped):
        runner.run(make_workflow([step]), "dev1", dry_run=False)
    assert device.actions == []


@pytest.mark.parametrize("key", ["POWER", "back", "A; reboot", ""])
def test_other_keys_are_refused(key):
    with pytest.raises(ValidationError):
        make_workflow([BACK | {"key": key}])


def test_adb_sends_the_key_to_the_chosen_device(monkeypatch):
    calls = []

    def run(args, **kwargs):
        calls.append(args)
        return subprocess.CompletedProcess(args, 0, b"", b"")

    monkeypatch.setattr(subprocess, "run", run)
    AdbClient().press_key("serial-1", "DPAD_UP")
    assert calls == [
        ["adb", "-s", "serial-1", "shell", "input", "keyevent", "KEYCODE_DPAD_UP"]
    ]
    with pytest.raises(AdbError):
        AdbClient().press_key("serial-1", "A; reboot")
    assert len(calls) == 1


def test_build_save_reopen_and_run(setup):  # noqa: F811
    app, page, adapter, _ = setup  # noqa: F811
    keys = []
    adapter.press_key = lambda serial, key: keys.append((serial, key))
    page.set_action("tap_center")
    assert not page.no_check_hint.isHidden()
    assert page.target_select.isHidden()
    page.add_step()
    page.set_action("press_key")
    page.key_choice.setCurrentIndex(page.key_choice.findData("SPACE"))
    page.add_step()
    assert page.save(), page.status.text()
    page.open_flow(page.entry_path)
    assert [i.kind for i in page.draft.items] == ["tap_center", "press_key"]
    rows = [page.step_list.item(i).text() for i in range(2)]
    assert rows == ["01 · Tap the center of the screen", "02 · Press Space"]
    page.key_choice.setCurrentIndex(0)
    page.step_list.setCurrentRow(1)
    assert page.key_choice.currentData() == "SPACE"
    page.set_action("wait")
    assert page.no_check_hint.isHidden()
    page.run_flow()
    finish(app, page)
    assert adapter.taps == [("test-serial", 640, 360)]
    assert keys == [("test-serial", "SPACE")]


def test_direct_input_does_not_fix_the_flow_resolution(page):  # noqa: F811
    page.new_flow("daily", "Daily")
    page.set_action("tap_center")
    page.add_step()
    assert page.draft.resolution is None
    assert not page._has_screen_steps()


@pytest.mark.parametrize("step", [CENTER, BACK | {"key": "F"}])
def test_nested_step_editor_keeps_direct_input(step):
    editor = StepEditor(step)
    assert editor.build_step() == {**step, "name": ""}


# ----- Duplicate ----------------------------------------------------------------


def test_duplicate_puts_a_complete_copy_after_the_step(page):  # noqa: F811
    from test_flow_builder_page import png

    page.set_target_resolution((1280, 720))
    page.load_image_bytes(png(1280, 720))
    page.new_flow("daily", "Daily")
    page.step_name.setText("Press OK")
    page.step_timeout.setValue(7)
    add_steps(page, 1)
    page.add_wait(1)
    page.step_list.setCurrentRow(0)
    page.duplicate_button.click()  # the step and its image are not saved yet
    first, copy, last = page.draft.items
    assert (copy.label, copy.timeout, copy.number) == ("Press OK", 7, 3)
    assert last.kind == "wait"
    assert page.step_list.currentRow() == 1
    assert page.save(), page.status.text()
    page.delete_step(0)
    assert page.save(), page.status.text()  # the copy has its own image
    root = page.workflows.read(page.entry_path)
    assert prepare_dry_run(root, {}, page.templates.list())[0]
    assert first.number == 1


def test_duplicate_needs_a_step(page):  # noqa: F811
    page.new_flow("daily", "Daily")
    page.duplicate_button.click()
    assert "Select a step" in page.status.text()


# ----- step name ----------------------------------------------------------------


def named_step(page):  # noqa: F811
    page.new_flow("daily", "Daily")
    page.set_action("wait")
    page.step_name.setText("Let it load")
    page.add_step()


def test_changing_the_action_clears_the_name_of_the_selected_step(page):  # noqa: F811
    named_step(page)
    assert page.step_name.text() == "Let it load"
    page.set_action("tap_center")
    assert page.step_name.text() == ""


def test_changing_the_action_keeps_a_name_typed_for_the_new_step(page):  # noqa: F811
    named_step(page)
    page.step_name.setText("Skip the intro")
    page.set_action("tap_center")
    assert page.step_name.text() == "Skip the intro"


def test_the_next_step_does_not_inherit_the_name(page):  # noqa: F811
    named_step(page)
    page.add_step()
    assert [i.label for i in page.draft.items] == ["Let it load", ""]
    page.step_list.setCurrentRow(0)
    page.wait_seconds.setValue(5)
    page.update_step()  # updating the step itself keeps its name
    assert page.draft.items[0].label == "Let it load"
    assert page.draft.items[0].seconds == 5

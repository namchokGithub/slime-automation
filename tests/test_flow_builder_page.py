import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import cv2
import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

from slime_automation.storage.templates import TemplateStore
from slime_automation.storage.workflows import WorkflowStore
from slime_automation.ui.pages.flow_builder import FlowBuilderPage
from slime_automation.ui.widgets.notifications import NotificationHost


class DevicePage:
    class Control:
        def __init__(self, value=None):
            self.value = value

        def setEnabled(self, value):
            self.enabled = value

        def currentData(self):
            return self.value

        def text(self):
            return "adb"

    def __init__(self, serial=None):
        self.device_list = self.Control(serial)
        self.adb_path = self.Control()
        self.enabled = True

    def setEnabled(self, value):
        self.enabled = value

    @property
    def busy(self):
        return False


def png(width, height, value=60):
    image = np.full((height, width, 3), value, np.uint8)
    cv2.rectangle(image, (100, 100), (140, 130), (255, 255, 255), -1)
    return cv2.imencode(".png", image)[1].tobytes()


@pytest.fixture
def page(tmp_path):
    QApplication.instance() or QApplication([])
    builtin = tmp_path / "builtin"
    builtin.mkdir()
    widget = FlowBuilderPage(
        DevicePage(),
        WorkflowStore(tmp_path / "workflows", builtin),
        TemplateStore(tmp_path / "templates"),
        settings_path=tmp_path / "preferences.json",
    )
    widget.set_target_resolution((1280, 720))
    yield widget
    widget.deleteLater()


def saved_steps(page):
    return [
        step.model_dump(mode="json")
        for step in page.workflows.read(page.entry_path).steps
    ]


def add_image_step(page, rect=(100, 100, 40, 30)):
    page.set_action("tap_image")
    page.set_box("target", rect)
    page.add_step()


def test_add_tap_image_step_and_save(page):
    page.load_image_bytes(png(1280, 720))
    page.new_flow("daily", "Daily")
    add_image_step(page)
    assert page.save() is True
    assert [s["id"] for s in saved_steps(page)] == ["s01_wait", "s01_tap"]
    (template,) = page.templates.list()
    assert template.name == "daily__s01_target"
    assert cv2.imread(str(template.path)).shape == (30, 40, 3)


def test_tap_point_centre(page):
    page.load_image_bytes(png(1280, 720))
    page.new_flow("daily", "Daily")
    page.set_action("tap_point")
    page.set_box("target", (100, 100, 41, 31))
    page.add_step()
    assert page.save()
    tap = saved_steps(page)[1]
    assert (tap["action"], tap["x"], tap["y"]) == ("tap", 120, 115)
    assert tap["expected_state"] == "daily__s01_check"


def test_scale_on_load(page):
    page.load_image_bytes(png(1920, 1080))
    assert page.image.shape == (720, 1280, 3)
    assert "scaled" in page.status.text().lower()


def test_crop_required_on_mismatched_aspect(page):
    page.ask_game_area = lambda image, target: (8, 31, 1280, 720)
    page.load_image_bytes(png(1296, 759))
    assert page.image.shape == (720, 1280, 3)


def test_crop_cancelled_keeps_no_image(page):
    page.ask_game_area = lambda image, target: None
    page.load_image_bytes(png(1296, 759))
    assert page.image is None


def test_reject_tiny_box(page):
    page.load_image_bytes(png(1280, 720))
    page.new_flow("daily", "Daily")
    page.set_box("target", (0, 0, 1, 1))
    page.add_step()
    assert page.draft.items == []
    assert "2 × 2" in page.status.text()


def test_reorder_and_delete(page):
    page.load_image_bytes(png(1280, 720))
    page.new_flow("daily", "Daily")
    for _ in range(3):
        add_image_step(page)
    page.move_step(2, -1)
    page.delete_step(0)
    assert page.save()
    assert [s["id"] for s in saved_steps(page)] == [
        "s03_wait",
        "s03_tap",
        "s02_wait",
        "s02_tap",
    ]


def test_wait_step(page):
    page.new_flow("daily", "Daily")
    page.add_wait(2.5)
    assert page.save()
    assert saved_steps(page) == [
        {"id": "s01_delay", "name": "", "action": "wait", "seconds": 2.5}
    ]


def test_locked_steps_survive_edit(page, tmp_path):
    entry = page.workflows.create(
        {
            "id": "legacy",
            "name": "Legacy",
            "steps": [
                {
                    "id": "repeat",
                    "action": "loop",
                    "count": 2,
                    "steps": [{"id": "inner", "action": "wait", "seconds": 1.0}],
                }
            ],
        }
    )
    page.refresh()
    page.open_flow(entry.path)
    page.load_image_bytes(png(1280, 720))
    add_image_step(page)
    assert page.save()
    steps = saved_steps(page)
    assert steps[0]["action"] == "loop"
    assert [s["id"] for s in steps[1:]] == ["s01_wait", "s01_tap"]


def test_new_flow_rejects_bad_id(page):
    page.new_flow("a b", "Bad")
    assert page.draft is None
    assert "Flow ID" in page.status.text()


def test_jpg_notice(page):
    image = np.full((720, 1280, 3), 60, np.uint8)
    page.load_image_bytes(cv2.imencode(".jpg", image)[1].tobytes())
    assert "JPG" in page.status.text()


def test_missing_target_resolution_blocks_load(page):
    page.set_target_resolution(None)
    page.ask_size = lambda size: None
    page.load_image_bytes(png(1280, 720))
    assert page.image is None
    assert "device size" in page.status.text()


def test_partial_save_updates_state(page, monkeypatch):
    from slime_automation.storage.templates import TemplateError

    page.load_image_bytes(png(1280, 720))
    page.new_flow("daily", "Daily")
    add_image_step(page)
    assert page.save()

    def locked(*args):
        raise TemplateError("file is locked")

    monkeypatch.setattr(page.templates, "replace_image", locked)
    page.step_list.setCurrentRow(0)
    page.step_timeout.setValue(20)
    page.set_box("target", (100, 100, 40, 30))
    page.update_step()
    assert page.save() is False
    assert "could not be updated" in page.status.text()
    assert page.expected == page.entry_path.read_bytes()
    monkeypatch.undo()
    page.add_wait(1.0)
    assert page.save() is True


def test_switching_flow_asks_before_discarding(page):
    asked = []
    page.confirm_discard = lambda: asked.append(True) or False
    page.load_image_bytes(png(1280, 720))
    page.new_flow("daily", "Daily")
    add_image_step(page)
    page.new_flow("other", "Other")
    assert asked == [True]
    assert page.draft.flow_id == "daily"
    page.confirm_discard = lambda: True
    page.new_flow("other", "Other")
    assert page.draft.flow_id == "other"


def test_new_flow_id_taken_is_case_insensitive(page):
    page.new_flow("daily", "Daily")
    page.add_wait(1.0)
    assert page.save()
    page.new_flow("DAILY", "Again")
    assert page.draft.flow_id == "daily"
    assert "already exists" in page.status.text()


def test_select_step_loads_settings_and_updates_without_image(page):
    page.load_image_bytes(png(1280, 720))
    page.new_flow("daily", "Daily")
    page.step_timeout.setValue(12)
    page.threshold.setValue(0.9)
    add_image_step(page)
    assert page.save()
    page.step_timeout.setValue(30)
    page.threshold.setValue(0.8)
    page.step_list.setCurrentRow(0)
    assert page.step_timeout.value() == 12
    assert page.threshold.value() == pytest.approx(0.9)
    page.boxes = {}
    page.step_timeout.setValue(45)
    page.update_step()
    assert page.save()
    assert saved_steps(page)[1]["timeout"] == 45


def test_blocked_action_notifies_warning(page):
    page.devices.device_list.value = "test-serial"
    host = NotificationHost(page)
    page.run_flow()
    assert [(b.level, b.text) for b in host.bars()] == [
        ("warning", "Create or open a flow first.")
    ]


def test_save_notifies_success(page):
    page.load_image_bytes(png(1280, 720))
    page.new_flow("daily", "Daily")
    add_image_step(page)
    host = NotificationHost(page)
    assert page.save() is True
    assert [b.level for b in host.bars()] == ["success"]


def test_tiny_box_notifies_warning(page):
    page.load_image_bytes(png(1280, 720))
    page.new_flow("daily", "Daily")
    host = NotificationHost(page)
    page.set_box("target", (0, 0, 1, 1))
    page.add_step()
    assert [b.level for b in host.bars()] == ["warning"]


def test_run_without_flow_or_device_warns_once(page):
    host = NotificationHost(page)
    page.run_flow()
    assert [(b.level, b.text) for b in host.bars()] == [
        ("warning", "Create or open a flow first.")
    ]


def test_run_while_busy_warns(page):
    page.devices.device_list.value = "test-serial"
    page.new_flow("daily", "Daily")
    page.add_wait(1.0)
    host = NotificationHost(page)

    class Busy:
        def isRunning(self):
            return True

    page.adb_worker = Busy()
    page.run_flow()
    page.adb_worker = None
    assert [b.level for b in host.bars()] == ["warning"]
    assert "finish" in host.bars()[0].text


def test_new_flow_dialog_shows_inline_warning_and_updates_select(page):
    from slime_automation.ui.pages.flow_builder import NewFlowDialog

    dialog = NewFlowDialog({"existing"}, page)
    dialog.id_input.setText("bad id")
    assert not dialog.warning.isHidden()
    dialog._submit()
    assert dialog.flow_id == ""
    dialog.id_input.setText("EXISTING")
    assert "already exists" in dialog.warning.text()
    dialog.id_input.setText("predator_run")
    dialog.name_input.setText("Predator Run")
    assert dialog.warning.isHidden()
    dialog._submit()
    assert dialog.flow_id == "predator_run"
    assert dialog.flow_name == "Predator Run"

    page.new_flow(dialog.flow_id, dialog.flow_name)
    assert "Predator Run · predator_run (unsaved)" in page.flow_select.currentText()


def test_delete_button_confirms_and_zoom_controls_work(page):
    page.load_image_bytes(png(1280, 720))
    page.new_flow("daily", "Daily")
    page.add_wait(1.0)
    page.step_list.setCurrentRow(0)
    asked = []
    page.confirm_delete = lambda label: (asked.append(label), False)[1]
    page.delete_action.trigger()
    assert len(asked) == 1
    assert len(page.draft.items) == 1
    page.confirm_delete = lambda _label: True
    page.delete_action.trigger()
    assert len(page.draft.items) == 0

    page._zoom(1.25)
    assert not page.view.fit_mode
    page._zoom_fit()
    assert page.view.fit_mode
    page._zoom_100()
    assert not page.view.fit_mode
    assert page.view.transform().m11() == pytest.approx(1.0)


def test_elapsed_shows_time_limit(page):
    page.new_flow("daily", "Daily")
    page.flow_timeout.setValue(120)
    page._tick()
    assert "/ 120 s" in page.elapsed.text()


def test_edit_wait_step_and_step_name_and_preview_images(page):
    page.load_image_bytes(png(1280, 720))
    page.new_flow("daily", "Daily")
    page.step_name.setText("Pause")
    page.add_wait(1.5)
    assert page.draft.items[0].label == "Pause"
    assert "Pause" in page.step_list.item(0).text()

    page.step_list.setCurrentRow(0)
    page.wait_seconds.setValue(4.0)
    page.step_name.setText("Long pause")
    page.update_step()
    assert page.draft.items[0].seconds == 4.0
    assert page.draft.items[0].label == "Long pause"

    page.step_name.setText("Tap Start")
    page.set_box("target", (20, 20, 60, 40))
    page.has_next.setChecked(True)
    page.set_box("next", (100, 100, 60, 40))
    page.add_step()
    page.step_list.setCurrentRow(1)
    assert not page.step_preview_box.isHidden()
    assert not page.step_preview_cards["target"].isHidden()
    assert not page.step_preview_cards["next"].isHidden()

    # Replace only target box while keeping existing next image
    old_next = page.pending_images["daily__s02_next"]
    page.boxes = {}
    page.set_box("target", (40, 40, 60, 40))
    page.step_name.setText("Tap Start 2")
    page.update_step()
    assert page.draft.items[1].label == "Tap Start 2"
    assert page.pending_images["daily__s02_next"] == old_next


def test_condition_step_add_save_reload_and_edit(page):
    page.load_image_bytes(png(1280, 720))
    page.new_flow("cond_ui", "Cond UI")
    page.set_action("condition")
    assert not page.condition_box.isHidden()
    assert not page.step_timeout.isEnabled()
    page.step_name.setText("Retry available")
    page.cond_then = [{"id": "w1", "action": "wait", "seconds": 1.0}]
    page.cond_else = [{"id": "s1", "action": "stop"}]
    page._update_branch_labels()
    page.set_box("check", (30, 30, 80, 40))
    page.add_step()
    assert "Retry available" in page.step_list.item(0).text()
    lines = [line.strip() for line in page.step_list.item(0).text().splitlines()]
    assert lines[1:] == ["Then", "Wait 1 s", "Else", "Stop"]
    assert page.save() is True

    path = page.entry_path
    page.open_flow(path)
    page.step_list.setCurrentRow(0)
    assert page.action.currentData() == "condition"
    assert len(page.cond_then) == 1
    assert len(page.cond_else) == 1
    assert not page.step_preview_cards["check"].isHidden()

    # Switching flows resets editor state and boxes
    page.new_flow("fresh", "Fresh")
    assert page.cond_then == []
    assert page.cond_else == []
    assert page.step_name.text() == ""
    assert page.boxes == {}
    assert page.step_preview_box.isHidden()


def test_saved_flow_records_screenshot_resolution(page):
    page.load_image_bytes(png(1280, 720))
    page.new_flow("daily", "Daily")
    add_image_step(page)
    assert page.save() is True
    path = page.entry_path
    assert page.workflows.read(path).resolution == [1280, 720]
    page.set_target_resolution((1920, 1080))
    page.open_flow(path)
    assert page.target_resolution() == (1280, 720)
    page.add_wait(1.0)
    assert page.save() is True
    assert page.workflows.read(path).resolution == [1280, 720]


def test_flow_rejects_a_step_from_another_resolution(page):
    page.load_image_bytes(png(1280, 720))
    page.new_flow("daily", "Daily")
    add_image_step(page)
    page.load_capture(png(1920, 1080))
    add_image_step(page)
    assert len(page.draft.items) == 1
    assert page.draft.resolution == (1280, 720)
    assert "1280 × 720" in page.status.text()


def test_flow_without_image_steps_can_change_resolution(page):
    page.load_image_bytes(png(1280, 720))
    page.new_flow("daily", "Daily")
    add_image_step(page)
    page.delete_step(0)
    page.add_wait(1.0)
    page.load_capture(png(1920, 1080))
    add_image_step(page)
    assert len(page.draft.items) == 2
    assert page.draft.resolution == (1920, 1080)


def test_opening_flow_without_resolution_warns(page):
    page.load_image_bytes(png(1280, 720))
    page.new_flow("daily", "Daily")
    add_image_step(page)
    page.draft.resolution = None
    assert page.save() is True
    page.open_flow(page.entry_path)
    assert "no recorded resolution" in page.status.text()

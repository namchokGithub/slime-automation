"""Run Flow and Repeat steps, and the Edit Flow menu."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pathlib import Path

import pytest
from PySide6.QtWidgets import QDialog
from test_flow_builder_run import add_steps, finish, setup  # noqa: F401
from test_flow_builder_screens import answer, home, make_page, page, steps  # noqa: F401

from slime_automation.engine.flow_builder import from_workflow, to_workflow_data
from slime_automation.engine.models import Workflow
from slime_automation.ui.pages import flow_builder

WAIT = {"id": "pause", "action": "wait", "seconds": 0.1}


def wait_flow(page, flow_id, name=None):  # noqa: F811
    page.new_flow(flow_id, name or flow_id)
    page.set_action("wait")
    page.wait_seconds.setValue(0.1)
    page.add_step()
    assert page.save(), page.status.text()
    return page.entry_path


def choices(page):  # noqa: F811
    return [page.flow_choice.itemData(i) for i in range(page.flow_choice.count())]


def add_run_flow(page, flow_id):  # noqa: F811
    page.set_action("run_flow")
    page.flow_choice.setCurrentIndex(page.flow_choice.findData(flow_id))
    page.add_step()


def edit_steps(monkeypatch, result):
    class Dialog:
        def __init__(self, *args, **kwargs):
            pass

        def setWindowTitle(self, title):
            pass

        def exec(self):
            return QDialog.DialogCode.Accepted

        def steps(self):
            return result

    monkeypatch.setattr(flow_builder, "StepOrderDialog", Dialog)


def test_run_flow_and_repeat_round_trip():
    workflow = Workflow.model_validate(
        {
            "id": "main",
            "name": "Main",
            "steps": [
                {"id": "s01_flow", "action": "run_workflow", "workflow": "daily"},
                {
                    "id": "s02_loop",
                    "name": "Twice",
                    "action": "loop",
                    "count": 2,
                    "steps": [WAIT],
                },
            ],
        }
    )
    draft = from_workflow(workflow)
    assert [i.kind for i in draft.items] == ["run_flow", "repeat"]
    assert Workflow.model_validate(to_workflow_data(draft)) == workflow


def test_combined_flow_runs_the_other_flows(page):  # noqa: F811
    wait_flow(page, "daily", "Daily quest")
    page.new_flow("main", "Main")
    add_run_flow(page, "daily")
    assert page.save(), page.status.text()
    assert [(s.action, s.workflow) for s in steps(page)] == [("run_workflow", "daily")]
    assert page.step_list.item(0).text() == "01 · Run Daily quest"


def test_run_flow_needs_a_flow(page):  # noqa: F811
    page.new_flow("main", "Main")
    page.set_action("run_flow")
    page.add_step()
    assert page.draft.items == []


def test_flows_that_would_call_themselves_are_not_offered(page):  # noqa: F811
    daily = wait_flow(page, "daily")
    wait_flow(page, "shop")
    page.new_flow("main", "Main")
    add_run_flow(page, "daily")
    assert page.save()
    page.open_flow(daily)
    page.set_action("run_flow")
    assert choices(page) == ["shop"]


def test_repeat_runs_its_steps_again(page, monkeypatch):  # noqa: F811
    page.new_flow("main", "Main")
    page.set_action("repeat")
    page.repeat_count.setValue(3)
    page.add_step()
    assert page.draft.items == []  # nothing to repeat yet
    edit_steps(monkeypatch, [WAIT])
    page.repeat_button.click()
    page.add_step()
    assert page.save(), page.status.text()
    (step,) = steps(page)
    assert (step.action, step.count, len(step.steps)) == ("loop", 3, 1)
    lines = [line.strip() for line in page.step_list.item(0).text().splitlines()]
    assert lines == ["01 · Repeat 3 times", "Wait 0.1 s"]


def test_selecting_a_step_shows_what_it_does(page, monkeypatch):  # noqa: F811
    wait_flow(page, "daily")
    page.new_flow("main", "Main")
    add_run_flow(page, "daily")
    edit_steps(monkeypatch, [WAIT])
    page.set_action("repeat")
    page.repeat_button.click()
    page.repeat_count.setValue(4)
    page.add_step()
    page.set_action("wait")
    page.repeat_count.setValue(1)
    page.step_list.setCurrentRow(-1)
    page.step_list.setCurrentRow(1)
    assert page.action.currentData() == "repeat"
    assert (page.repeat_count.value(), page.repeat_steps) == (4, [WAIT])
    page.step_list.setCurrentRow(0)
    assert page.action.currentData() == "run_flow"
    assert page.flow_choice.currentData() == "daily"
    page.set_action("wait_image")
    page.update_step()  # no image to look for: the step must stay as it is
    assert page.draft.items[0].kind == "run_flow"


def test_repeat_with_buttons_records_their_resolution(page, monkeypatch):  # noqa: F811
    home(page)
    button = page.screen_buttons[0]
    page.new_flow("main", "Main")
    edit_steps(
        monkeypatch, [{"id": "a", "action": "detect", "template": button.key}]
    )
    page.set_action("repeat")
    page.repeat_button.click()
    page.add_step()
    assert page.draft.resolution == (1280, 720)
    page._delete_button()
    page.current_button = button
    page._delete_button()
    assert button.key in {b.key for b in page.library.buttons(page.screen.id)}


def test_test_step_runs_the_flow_it_calls(setup):  # noqa: F811
    app, page, adapter, _ = setup  # noqa: F811
    add_steps(page, 1)
    assert page.save()
    page.new_flow("main", "Main")
    add_run_flow(page, "daily")
    page.test_step(0)
    finish(app, page)
    assert (page.last_outcome, len(adapter.taps)) == ("completed", 1)


def test_test_step_reports_a_missing_flow(setup):  # noqa: F811
    _, page, _, confirms = setup  # noqa: F811
    add_steps(page, 1)
    assert page.save()
    daily = page.entry_path
    page.new_flow("main", "Main")
    add_run_flow(page, "daily")
    daily.unlink()
    page.test_step(0)
    assert page.run_worker is None and confirms == []
    assert "daily" in page.status.text()


def test_rename_keeps_unsaved_steps_unsaved(page):  # noqa: F811
    path = wait_flow(page, "daily", "Daily")
    page.add_step()
    answer(page, "Morning")
    page._rename_flow()
    saved = page.workflows.read(path)
    assert (saved.name, len(saved.steps)) == ("Morning", 1)
    assert page.dirty and len(page.draft.items) == 2
    assert page.flow_select.currentText() == "Morning · daily"
    assert page.save()


def test_duplicate_opens_the_copy(page):  # noqa: F811
    wait_flow(page, "daily", "Daily")
    page.duplicate_flow("daily_2", "Daily 2")
    assert (page.draft.flow_id, page.draft.name) == ("daily_2", "Daily 2")
    assert page.save()


def test_delete_flow(page):  # noqa: F811
    path = wait_flow(page, "daily")
    page.confirm_change = lambda text: False
    page._delete_flow()
    assert path.exists() and page.draft is not None
    page.confirm_change = lambda text: True
    page._delete_flow()
    assert not path.exists() and page.draft is None
    assert page.flow_select.currentIndex() == 0


def test_flow_in_use_stays_open_after_delete_is_refused(page):  # noqa: F811
    daily = wait_flow(page, "daily")
    page.new_flow("main", "Main")
    add_run_flow(page, "daily")
    assert page.save()
    page.open_flow(daily)
    page._delete_flow()
    assert daily.exists() and page.entry_path == daily
    assert "Main" in page.status.text()


def test_export_and_import_on_another_computer(page, tmp_path):  # noqa: F811
    home(page)
    page.new_flow("daily", "Daily")
    page._clicked(120, 115)
    page.add_step()
    page.export_flow(tmp_path / "daily.zip")  # saves first
    assert not page.dirty

    (tmp_path / "other").mkdir()
    other = make_page(tmp_path / "other")
    other.import_flow(tmp_path / "daily.zip")
    assert other.draft.flow_id == "daily"
    assert "Home › Daily" in other.step_list.item(0).text()
    assert other.screen_select.findText("Home · 1280 × 720") >= 0
    other.deleteLater()


def test_import_json_names_missing_images(page, tmp_path):  # noqa: F811
    home(page)
    page.new_flow("daily", "Daily")
    page._clicked(120, 115)
    page.add_step()
    assert page.save()
    (tmp_path / "other").mkdir()
    other = make_page(tmp_path / "other")
    other.import_flow(page.entry_path)
    assert other.draft.flow_id == "daily"
    assert "Missing template" in other.status.text()
    other.deleteLater()


def test_edit_json(page, monkeypatch):  # noqa: F811
    path = wait_flow(page, "daily")
    errors = []

    class Dialog:
        def __init__(self, data, on_save, parent=None):
            self.data, self.on_save = data, on_save

        def exec(self):
            for change in ({"id": "other"}, {"steps": []}, {"max_steps": 5}):
                try:
                    self.on_save(self.data | change)
                except ValueError as exc:
                    errors.append(str(exc))
            return QDialog.DialogCode.Accepted

    monkeypatch.setattr(flow_builder, "FlowJsonDialog", Dialog)
    page._edit_json()
    assert len(errors) == 2
    assert (page.draft.flow_id, page.draft.max_steps) == ("daily", 5)
    assert page.workflows.read(path).max_steps == 5


def test_json_dialog_stays_open_on_an_error(page):  # noqa: F811
    from slime_automation.ui.dialogs.flow_json import FlowJsonDialog

    saved = []
    dialog = FlowJsonDialog({"id": "daily"}, saved.append)
    dialog.text.setPlainText("{")
    dialog.save()
    assert dialog.error.text() and not saved
    dialog.text.setPlainText('{"id": "x"}')
    dialog.save()
    assert saved == [{"id": "x"}]
    assert dialog.result() == QDialog.DialogCode.Accepted


@pytest.mark.parametrize(
    "action",
    ["_rename_flow", "_ask_duplicate_flow", "_delete_flow", "_ask_export", "_edit_json"],
)
def test_menu_needs_an_open_flow(page, action):  # noqa: F811
    getattr(page, action)()
    assert "Create or open a flow first." in page.status.text()
    assert not list(Path(page.workflows.directory).glob("*"))

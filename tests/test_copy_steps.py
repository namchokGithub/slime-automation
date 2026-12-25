"""Add from flow: copy steps of other flows into the open one."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from builder_steps import add_wait, type_name
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from test_flow_builder_run import add_steps, finish, setup  # noqa: F401
from test_flow_builder_screens import answer, home, make_page, page, steps  # noqa: F401

from slime_automation.engine.dryrun import prepare_dry_run
from slime_automation.engine.flow_builder import template_refs, walk_steps
from slime_automation.ui.dialogs.step_picker import StepPickerDialog


def picker(page):  # noqa: F811
    return StepPickerDialog(page.step_choices(), page)


def rows(dialog):
    """The visible steps: title, and why it cannot be added."""
    found = {}
    for row in range(dialog.list.count()):
        item = dialog.list.item(row)
        choice = item.data(Qt.ItemDataRole.UserRole)
        if choice is not None and not item.isHidden():
            found[choice.title] = choice.problem
    return found


def pick(page, *titles):  # noqa: F811
    dialog = picker(page)
    for row in range(dialog.list.count()):
        item = dialog.list.item(row)
        choice = item.data(Qt.ItemDataRole.UserRole)
        if choice is not None and any(t in choice.title for t in titles):
            dialog.toggle(item)
    page.add_copies(dialog.chosen())
    return dialog


def new_wait_flow(page, flow_id):  # noqa: F811
    page.new_flow(flow_id, flow_id.title())
    add_wait(page, 0.01)


def runs(page):  # noqa: F811
    assert page.save(), page.status.text()
    root = page.workflows.read(page.entry_path)
    return prepare_dry_run(root, page._flows_by_id(), page.templates.list())


def test_a_drawn_image_is_copied_and_survives_its_first_flow(setup):  # noqa: F811
    app, page, adapter, _ = setup  # noqa: F811
    add_steps(page, 1)
    page.add_step("tap_image")
    page.step_timeout.setValue(7)
    page.has_next.setChecked(True)
    page.set_box("target", (90, 90, 80, 60))
    page.set_box("next", (100, 100, 40, 30))
    assert page.save()
    source, before = page.entry_path, page.entry_path.read_bytes()

    new_wait_flow(page, "weekly")
    pick(page, "02 ·")
    assert page.dirty
    assert [i.number for i in page.draft.items] == [1, 2]
    copied = page.draft.items[1]
    assert copied.timeout == 7
    assert copied.has_next
    assert not copied.refs
    runs(page)
    assert source.read_bytes() == before

    page.confirm_change = lambda _text: True
    page.confirm_discard = lambda: True
    page.open_flow(source)
    page._delete_flow()
    assert not source.exists()
    weekly = next(e for e in page.workflows.list() if e.workflow)
    page.open_flow(weekly.path)
    page.run_flow()
    finish(app, page)
    assert page.last_outcome == "completed"
    assert adapter.taps


def test_a_button_stays_shared(page):  # noqa: F811
    home(page)
    page.new_flow("daily", "Daily")
    page.add_step("tap_image")
    page._clicked(120, 115)
    assert page.save()
    images = len(page.templates.list())
    new_wait_flow(page, "weekly")
    pick(page, "Home › Daily")
    runs(page)
    button = next(t for t in page.templates.list() if t.name == "Daily")
    assert page.draft.items[1].refs["target"] == button.key
    assert len(page.templates.list()) == images


def test_copies_go_after_the_selected_step(page):  # noqa: F811
    page.new_flow("daily", "Daily")
    add_wait(page, 5)
    add_wait(page, 6)
    assert page.save()
    page.new_flow("weekly", "Weekly")
    add_wait(page, 1)
    add_wait(page, 2)
    page.step_list.setCurrentRow(0)
    pick(page, "Wait 5", "Wait 6")
    assert [i.seconds for i in page.draft.items] == [1, 5, 6, 2]
    assert [i.number for i in page.draft.items] == [1, 3, 4, 2]
    assert page.step_list.currentRow() == 2


def test_images_inside_a_condition_are_copied(setup):  # noqa: F811
    _, page, _, _ = setup  # noqa: F811
    add_steps(page, 1)
    assert page.save()
    path = page.entry_path
    data = page.workflows.read(path).model_dump(mode="json")
    image = data["steps"][0]["template"]
    tap = {
        "id": "ok",
        "action": "tap_template",
        "template": image,
        "expected_state": image,
    }
    data["steps"].append(
        {
            "id": "s02_cond",
            "action": "condition",
            "template": image,
            "then": [{"id": "l", "action": "loop", "count": 2, "steps": [tap]}],
            "otherwise": [],
        }
    )
    page.workflows.update(path, data, path.read_bytes())
    new_wait_flow(page, "weekly")
    pick(page, "02 ·")
    # Changing the copied step before the first save keeps its images.
    page.step_list.setCurrentRow(1)
    runs(page)
    saved = page.workflows.read(page.entry_path).model_dump(mode="json")["steps"]
    refs = template_refs(saved)
    assert refs and all(ref.startswith("weekly__s02_") for ref in refs)
    assert sum(s["action"] == "tap_template" for s in walk_steps(saved)) == 1

    # The copies belong to the new flow: they are removed with the step.
    page.delete_step(1)
    assert page.save()
    assert not [t for t in page.templates.list() if t.category == "weekly"]


def test_steps_that_cannot_be_added_say_why(page):  # noqa: F811
    home(page)
    page.new_flow("daily", "Daily")
    page.add_step("tap_image")
    page._clicked(120, 115)
    assert page.save()
    daily = page.entry_path
    data = page.workflows.read(daily).model_dump(mode="json")
    data["steps"] += [
        {"id": "s02_flow", "action": "run_workflow", "workflow": "weekly"},
        {"id": "custom", "action": "wait", "seconds": 1},
        {"id": "s03_wait", "action": "wait_for", "template": "gone"},
    ]
    new_wait_flow(page, "weekly")
    assert page.save()
    page.workflows.update(daily, data, daily.read_bytes())
    found = rows(picker(page))
    problems = {title.split(" · ")[0]: problem for title, problem in found.items()}
    assert problems["01"] == ""
    assert "itself" in problems["02"]
    assert "Build Flow" in problems["custom"]
    assert "missing" in problems["03"]
    dialog = pick(page, "02", "custom", "03")
    assert dialog.chosen() == []


def other_size_flow(page):  # noqa: F811
    """A second flow for a different screen size."""
    page.set_target_resolution((720, 1280))
    from test_flow_builder_page import png

    page.load_image_bytes(png(720, 1280))
    page.new_flow("portrait", "Portrait")
    page.add_step("tap_image")
    page.set_box("target", (90, 90, 80, 60))
    assert page.save(), page.status.text()


def test_other_resolutions_are_not_mixed(page):  # noqa: F811
    home(page)
    page.new_flow("daily", "Daily")
    page.add_step("tap_image")
    page._clicked(120, 115)
    assert page.save()
    daily = page.entry_path
    other_size_flow(page)
    page.open_flow(daily)
    (problem,) = rows(picker(page)).values()
    assert "720 × 1280" in problem

    # An empty flow can take either size, but not both.
    page.new_flow("weekly", "Weekly")
    dialog = picker(page)
    items = [dialog.list.item(i) for i in range(dialog.list.count())]
    items = [i for i in items if i.data(Qt.ItemDataRole.UserRole)]
    dialog.toggle(items[0])
    assert dialog.add_button.isEnabled()
    dialog.toggle(items[1])
    assert not dialog.add_button.isEnabled()
    assert "resolution" in dialog.hint.text()
    dialog.toggle(items[1])
    page.add_copies(dialog.chosen())
    assert page.draft.resolution == dialog.chosen()[0].resolution
    runs(page)


def test_search_and_flow_filter(page):  # noqa: F811
    home(page)
    page.new_flow("daily", "Daily")
    page.add_step("tap_image")
    page._clicked(120, 115)
    add_wait(page, 3)
    assert page.save()
    page.new_flow("boss", "Boss")
    type_name(page, "Next after win")
    add_wait(page, 4)
    assert page.save()
    page.new_flow("weekly", "Weekly")
    dialog = picker(page)
    assert len(rows(dialog)) == 3
    dialog.search.setText("next")
    assert [t for t in rows(dialog) if "Next after win" in t] == list(rows(dialog))
    dialog.search.setText("DAILY")  # also finds the flow name
    assert len(rows(dialog)) == 2
    dialog.search.clear()
    dialog.flow.setCurrentIndex(dialog.flow.findData("boss"))
    assert len(rows(dialog)) == 1
    dialog.close()


def test_mouse_and_keyboard_choose_a_step(page):  # noqa: F811
    page.new_flow("daily", "Daily")
    add_wait(page, 3)
    assert page.save()
    page.new_flow("weekly", "Weekly")
    dialog = picker(page)
    dialog.show()
    assert not dialog.add_button.isEnabled()
    item = dialog.list.item(1)
    where = dialog.list.visualItemRect(item).center()
    QTest.mouseClick(
        dialog.list.viewport(), Qt.MouseButton.LeftButton, pos=where
    )
    assert dialog.add_button.text() == "Add 1 step"
    QTest.keyClick(dialog.list, Qt.Key.Key_Space)
    assert dialog.chosen() == []
    dialog.close()


def test_nothing_to_add_is_explained(page):  # noqa: F811
    page._ask_copies()
    assert "Create or open a flow" in page.status.text()
    page.new_flow("weekly", "Weekly")
    page._ask_copies()
    assert "No other saved flow" in page.status.text()


def test_an_unreadable_image_changes_nothing(setup, monkeypatch):  # noqa: F811
    _, page, _, _ = setup  # noqa: F811
    add_steps(page, 1)
    assert page.save()
    new_wait_flow(page, "weekly")
    choices = [c for _, _, found in page.step_choices() for c in found]
    for record in page.templates.list():
        record.path.unlink()
    page.add_copies(choices)
    assert len(page.draft.items) == 1
    assert "Not added" in page.status.text()



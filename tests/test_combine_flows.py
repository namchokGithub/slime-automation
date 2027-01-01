"""Combine flows: copy the steps of several flows into a new one."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from builder_steps import add_wait
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialogButtonBox
from test_flow_builder_run import add_steps, finish, setup  # noqa: F401
from test_flow_builder_screens import home, page  # noqa: F401

from slime_automation.engine.dryrun import prepare_dry_run
from slime_automation.engine.flow_builder import template_refs
from slime_automation.ui.dialogs.combine_flows import CombineFlowsDialog
from slime_automation.ui.widgets.flow_list import DETAIL, ENTRY


def saved_waits(page, flow_id, *seconds, timeout=600):  # noqa: F811
    page.new_flow(flow_id, flow_id.title())
    for value in seconds:
        add_wait(page, value)
    page.flow_timeout.setValue(timeout)
    assert page.save(), page.status.text()
    return page.entry_path


def dialog_for(page):  # noqa: F811
    return CombineFlowsDialog(page.flow_parts(), {"daily"}, page)


def row(dialog, flow_id):
    return next(
        item
        for item in dialog.flows.rows()
        if item.data(ENTRY).workflow and item.data(ENTRY).workflow.id == flow_id
    )


def add(dialog, *flow_ids):
    for flow_id in flow_ids:
        dialog.flows.list.itemClicked.emit(row(dialog, flow_id))


def create_button(dialog):
    return dialog.buttons.button(QDialogButtonBox.StandardButton.Ok)


def order(dialog):
    return [part.workflow.id for part in dialog.chosen()]


def combine(page, *flow_ids):  # noqa: F811
    dialog = dialog_for(page)
    add(dialog, *flow_ids)
    assert create_button(dialog).isEnabled(), dialog.hint.text()
    page.combine_flows("all", "All", dialog.chosen())


def test_the_new_flow_has_the_steps_of_each_flow_in_order(page):  # noqa: F811
    paths = [
        saved_waits(page, "login", 1, 2, timeout=100),
        saved_waits(page, "daily", 3, timeout=50),
    ]
    before = [path.read_bytes() for path in paths]
    combine(page, "daily", "login", "daily")
    assert (page.draft.flow_id, page.draft.name) == ("all", "All")
    assert [i.seconds for i in page.draft.items] == [3, 1, 2, 3]
    assert [i.number for i in page.draft.items] == [1, 2, 3, 4]
    assert page.draft.timeout == page.flow_timeout.value() == 200
    assert page.entry_path is None and page.dirty
    assert page.step_list.currentRow() == 0
    assert not page.undo_stack  # undo cannot empty the new flow
    page.wait_seconds.setValue(9)
    assert page.save(), page.status.text()
    assert [path.read_bytes() for path in paths] == before


def test_the_time_and_step_limits_have_a_maximum(page):  # noqa: F811
    saved_waits(page, "one", 1, timeout=50000)
    combine(page, "one", "one")
    assert page.draft.timeout == 86400
    assert page.draft.max_steps == 2000
    assert page.save(), page.status.text()


def test_drawn_images_are_copied_and_the_flow_runs(setup):  # noqa: F811
    app, page, adapter, _ = setup  # noqa: F811
    add_steps(page, 1)
    page.add_step("tap_image")
    page.set_box("target", (90, 90, 80, 60))
    assert page.save()
    source = page.draft.flow_id
    saved_waits(page, "pause", 0.1)
    combine(page, source, "pause", source)
    assert page.save(), page.status.text()
    root = page.workflows.read(page.entry_path)
    refs = template_refs(root.model_dump(mode="json")["steps"])
    assert refs and all(ref.startswith("all__s") for ref in refs)
    prepare_dry_run(root, page._flows_by_id(), page.templates.list())
    page.run_flow()
    finish(app, page)
    assert page.last_outcome == "completed", page.status.text()
    assert adapter.taps


def test_buttons_stay_shared_and_the_resolution_is_kept(page):  # noqa: F811
    home(page)
    page.new_flow("daily", "Daily")
    page.add_step("tap_image")
    page._clicked(120, 115)
    assert page.save()
    saved_waits(page, "pause", 1)
    images = len(page.templates.list())
    combine(page, "pause", "daily")
    assert page.draft.resolution == (1280, 720)
    assert page.save(), page.status.text()
    assert len(page.templates.list()) == images


# ----- choosing the flows ----------------------------------------------------------


def test_the_order_can_be_changed(page):  # noqa: F811
    for name in ("a", "b", "c"):
        saved_waits(page, name, 1)
    dialog = dialog_for(page)
    assert not create_button(dialog).isEnabled()
    add(dialog, "a")
    assert not create_button(dialog).isEnabled()  # one flow is not a combination
    add(dialog, "b", "c")
    assert create_button(dialog).isEnabled()
    assert dialog.order.item(0).text() == "1. A"
    assert not dialog.down_button.isEnabled()
    dialog.up_button.click()
    assert order(dialog) == ["a", "c", "b"]
    assert dialog.order.currentRow() == 1
    dialog.remove_button.click()
    assert order(dialog) == ["a", "b"]
    assert dialog.order.item(1).text() == "2. B"


def test_enter_in_the_search_adds_a_flow_and_keeps_the_dialog_open(page):  # noqa: F811
    saved_waits(page, "login", 1)
    saved_waits(page, "shop", 1)
    dialog = dialog_for(page)
    dialog.id_input.setText("all")
    dialog.show()
    dialog.activateWindow()
    dialog.flows.search.setFocus()
    QApplication.processEvents()
    dialog.flows.search.setText("log")
    for _ in range(3):
        QTest.keyClick(dialog.flows.search, Qt.Key.Key_Return)
    assert order(dialog) == ["login"] * 3
    assert dialog.isVisible()
    dialog.id_input.setFocus()
    QTest.keyClick(dialog.id_input, Qt.Key.Key_Return)
    assert not dialog.isVisible() and dialog.flow_id == "all"


def test_more_steps_than_a_flow_can_have_are_refused(page):  # noqa: F811
    saved_waits(page, "long", *[1] * 50)
    dialog = dialog_for(page)
    add(dialog, "long", "long")  # 100 lines fit in a file, but not 100 step numbers
    assert not create_button(dialog).isEnabled()
    assert "Run Flow" in dialog.hint.text()
    dialog.remove_button.click()
    saved_waits(page, "short", *[1] * 49)
    dialog = dialog_for(page)
    add(dialog, "long", "short")
    assert create_button(dialog).isEnabled()


def test_a_flow_that_cannot_be_copied_says_why(page):  # noqa: F811
    path = saved_waits(page, "other", 1)
    data = page.workflows.read(path).model_dump(mode="json")
    data["steps"].append({"id": "x", "action": "stop"})
    page.workflows.update(path, data, path.read_bytes())
    home(page)
    for flow_id in ("small", "large"):
        page.new_flow(flow_id, flow_id)
        page.add_step("tap_image")
        page._clicked(120, 115)
        assert page.save()
    data = page.workflows.read(page.entry_path).model_dump(mode="json")
    data["resolution"] = [1920, 1080]
    page.workflows.update(page.entry_path, data, page.entry_path.read_bytes())

    dialog = dialog_for(page)
    assert "not made in Build Flow" in row(dialog, "other").data(DETAIL)
    add(dialog, "other")
    assert order(dialog) == []
    add(dialog, "small")
    large = row(dialog, "large")
    assert not large.flags() & Qt.ItemFlag.ItemIsEnabled
    assert "1920 × 1080" in large.data(DETAIL)
    dialog.remove_button.click()
    assert large.flags() & Qt.ItemFlag.ItemIsEnabled


def test_a_missing_image_or_flow_is_named(page):  # noqa: F811
    child = saved_waits(page, "child", 1)
    page.new_flow("parent", "Parent")
    page.add_step("run_flow")
    page.flow_choice.setCurrentIndex(page.flow_choice.findData("child"))
    assert page.save()
    child.unlink()
    home(page)
    page.new_flow("tap", "Tap")
    page.add_step("tap_image")
    page._clicked(120, 115)
    assert page.save()
    for record in page.templates.list():
        record.path.unlink()
    dialog = dialog_for(page)
    assert "flow it runs is missing" in row(dialog, "parent").data(DETAIL)
    assert "image" in row(dialog, "tap").data(DETAIL)


# ----- the command -----------------------------------------------------------------


def test_the_menu_makes_the_flow_unless_unsaved_changes_are_kept(
    page, monkeypatch  # noqa: F811
):
    saved_waits(page, "a", 1)
    add_wait(page, 5)

    def accept(dialog):
        add(dialog, "a", "a")
        dialog.id_input.setText("a")
        create_button(dialog).click()
        assert "already exists" in dialog.warning.text()
        dialog.id_input.setText("both")
        create_button(dialog).click()
        return dialog.result()

    monkeypatch.setattr(CombineFlowsDialog, "exec", accept)
    command = next(
        a for a in page.flow_menu_button.menu().actions() if "Combine" in a.text()
    )
    page.confirm_discard = lambda: False
    command.trigger()
    assert page.draft.flow_id == "a" and len(page.draft.items) == 2
    page.confirm_discard = lambda: True
    command.trigger()
    assert page.draft.flow_id == "both"
    assert [i.seconds for i in page.draft.items] == [1, 1]  # as last saved


def test_a_read_error_keeps_the_open_flow(page):  # noqa: F811
    home(page)
    page.new_flow("tap", "Tap")
    page.add_step("tap_image")
    page.set_box("target", (90, 90, 80, 60))
    assert page.save(), page.status.text()
    parts = [p for p in page.flow_parts() if not p.problem] * 2
    saved_waits(page, "open", 1)
    for record in page.templates.list():
        record.path.unlink()
    page.combine_flows("both", "Both", parts)
    assert page.draft.flow_id == "open" and not page.dirty
    assert "Not combined" in page.status.text()

"""Finding a saved flow: order, search, and the panel in Build Flow."""

import os
from datetime import date

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from builder_steps import add_wait
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from test_flow_builder_run import finish, setup  # noqa: F401
from test_flow_builder_screens import page  # noqa: F401

from slime_automation.ui.pages.run import RunPage
from slime_automation.ui.widgets.flow_list import DETAIL, NO_FLOW, OPEN, day_text


def save(page, flow_id, name, age, steps=1):  # noqa: F811
    page.dirty = False
    page.new_flow(flow_id, name)
    for _ in range(steps):
        add_wait(page, 0.01)
    assert page.save(), page.status.text()
    changed = page.entry_path.stat().st_mtime - age
    os.utime(page.entry_path, (changed, changed))
    return page.entry_path


def shown(flows):
    return [row.text() for row in flows.rows() if not row.isHidden()]


@pytest.fixture
def three(page):  # noqa: F811
    """Three saved flows, not saved in the order of their age; Shop is open."""
    page.paths = {
        "Predator Battle": save(page, "predator", "Predator Battle", 50, steps=2),
        "Daily": save(page, "daily", "Daily", 10),
        "Shop": save(page, "shop", "Shop", 90),
    }
    page.refresh()
    page.resize(1180, 800)
    page.show()
    return page


def test_the_last_changed_flow_comes_first_with_its_details(three):
    flows = three.flow_select.flows
    assert shown(flows) == ["Daily", "Predator Battle", "Shop"]
    details = [row.data(DETAIL) for row in flows.rows()]
    assert details[0].startswith("daily · 1 step · ")
    assert details[1].startswith("predator · 2 steps · ")
    assert [bool(row.data(OPEN)) for row in flows.rows()] == [False, False, True]


@pytest.mark.parametrize(
    ("text", "result"),
    [
        ("dai", ["Daily"]),
        ("BATTLE pred", ["Predator Battle"]),
        ("shop", ["Shop"]),
        ("zzz", []),
        ("", ["Daily", "Predator Battle", "Shop"]),
    ],
)
def test_search_finds_names_and_ids(three, text, result):
    flows = three.flow_select.flows
    flows.search.setText(text)
    assert shown(flows) == result
    assert flows.message.isHidden() == bool(result)


def test_the_panel_opens_a_flow_with_the_keyboard(three):
    picker = three.flow_select
    picker.flows.search.setText("old search")
    picker.showPopup()
    assert picker.panel.isVisible() and picker.flows.search.text() == ""
    assert picker.flows.list.currentItem().text() == "Shop"  # the open one
    QTest.keyClicks(picker.flows.search, "a")
    assert shown(picker.flows) == ["Daily", "Predator Battle"]
    QTest.keyClick(picker.flows.search, Qt.Key.Key_Down)
    QTest.keyClick(picker.flows.search, Qt.Key.Key_Down)
    QTest.keyClick(picker.flows.search, Qt.Key.Key_Return)
    assert not picker.panel.isVisible()
    assert three.entry_path == three.paths["Predator Battle"]
    assert picker.currentText() == "Predator Battle"
    opened = [row.text() for row in picker.flows.rows() if row.data(OPEN)]
    assert opened == ["Predator Battle"]


def test_a_click_opens_a_flow_and_a_refusal_keeps_the_open_one(three):
    picker = three.flow_select
    picker.showPopup()
    view = picker.flows.list
    place = view.visualItemRect(view.item(0)).center()
    QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=place)
    assert three.entry_path == three.paths["Daily"]
    three.wait_seconds.setValue(5)
    add_wait(three, 1)
    three.confirm_discard = lambda: False
    picker.flows.list.itemClicked.emit(view.item(2))
    assert three.entry_path == three.paths["Daily"]
    assert picker.currentText() == "Daily"


def test_without_flows_the_panel_says_what_to_do(page):  # noqa: F811
    page.show()
    assert page.flow_select.currentText() == NO_FLOW
    page.flow_select.showPopup()
    flows = page.flow_select.flows
    assert flows.search.isHidden() and "New flow" in flows.message.text()
    QTest.keyClick(page.flow_select.panel, Qt.Key.Key_Escape)
    assert not page.flow_select.panel.isVisible()


def test_run_searches_the_same_list_and_keeps_the_selected_flow(three):
    run = RunPage(three)
    assert shown(run.flow_list) == ["Daily", "Predator Battle", "Shop"]
    run.flows.setCurrentRow(2)
    run.flow_list.search.setText("pred")
    assert shown(run.flow_list) == ["Predator Battle"]
    assert run.heading.text() == "Shop"  # searching does not change what will run
    run.refresh()
    assert shown(run.flow_list) == ["Predator Battle"]
    assert run.heading.text() == "Shop"
    QTest.keyClick(run.flow_list.search, Qt.Key.Key_Return)
    assert run.heading.text() == "Predator Battle"
    assert three.run_worker is None  # Enter only selects


def test_day_text():
    today = date(2026, 1, 2)
    days = [today, date(2026, 1, 1), date(2025, 12, 3)]
    assert [day_text(d, today) for d in days] == ["today", "yesterday", "3 Dec 2025"]

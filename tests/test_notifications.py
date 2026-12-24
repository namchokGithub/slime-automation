import logging
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication, QLabel, QVBoxLayout, QWidget

from slime_automation.ui.widgets.notifications import (
    DURATIONS,
    MAX_VISIBLE,
    NotificationHost,
    notify,
    strip_paths,
)


@pytest.fixture
def window():
    app = QApplication.instance() or QApplication([])
    root = QWidget()
    root.resize(800, 600)
    layout = QVBoxLayout(root)
    child = QLabel("page", root)
    layout.addWidget(child)
    host = NotificationHost(root)
    root.show()
    app.processEvents()
    yield app, root, child, host
    root.close()
    root.deleteLater()


def test_notify_from_any_child_shows_bar(window):
    app, _, child, host = window
    notify(child, "Select a device first.", "warning")
    app.processEvents()
    (bar,) = host.bars()
    assert bar.level == "warning"
    assert bar.message.text() == "Select a device first."
    assert bar.isVisible()


def test_notify_also_updates_status_label(window):
    _, _, child, _ = window
    status = QLabel()
    notify(child, "Saved.", "success", status=status)
    assert status.text() == "Saved."


def test_bars_stack_and_cap(window):
    _, _, child, host = window
    for index in range(MAX_VISIBLE + 2):
        notify(child, f"message {index}", "info")
    messages = [bar.message.text() for bar in host.bars()]
    assert len(messages) == MAX_VISIBLE
    assert messages[0] == f"message {MAX_VISIBLE + 1}"


def test_duplicate_message_is_merged(window):
    _, _, child, host = window
    notify(child, "Same", "warning")
    notify(child, "Same", "warning")
    assert len(host.bars()) == 1
    bar = host.bars()[0]
    assert bar.count == 2
    assert bar.message.text() == "Same"
    assert bar.count_badge.text() == "×2"
    assert not bar.count_badge.isHidden()


def test_long_and_html_like_messages_are_formatted_safely(window):
    _, _, child, host = window
    raw = "<b>Line 1</b>\n\nLine 2\nLine 3\nLine 4"
    notify(child, raw, "error")
    (bar,) = host.bars()
    assert bar.message.text() == "<b>Line 1</b>\nLine 2\nLine 3…"
    assert bar.message.toolTip() == raw


def test_drive_paths_are_stripped_from_notifications(window):
    _, _, child, host = window
    status = QLabel()
    notify(
        child,
        r"Cannot read 'D:\coding\my app\missing.png' or C:/Users/me/test.json",
        "error",
        status=status,
    )
    (bar,) = host.bars()
    assert bar.message.text() == "Cannot read 'missing.png' or test.json"
    assert status.text() == "Cannot read 'missing.png' or test.json"
    assert strip_paths(r"Failed on \\server\share\dir\file.png") == "Failed on file.png"
    assert strip_paths(r"Device 127.0.0.1:5555 offline") == "Device 127.0.0.1:5555 offline"


def test_durations():
    assert DURATIONS["info"] == 4000
    assert DURATIONS["success"] == 4000
    assert DURATIONS["warning"] == 6000
    assert DURATIONS["error"] == 8000


def test_all_levels_expire(window):
    app, _, child, host = window
    notify(child, "Broken", "error")
    notify(child, "Fine", "info")
    info = next(bar for bar in host.bars() if bar.level == "info")
    error = next(bar for bar in host.bars() if bar.level == "error")
    assert error.timer.isActive()
    assert info.timer.isActive()
    info.timer.timeout.emit()
    app.processEvents()
    assert [bar.level for bar in host.bars()] == ["error"]
    error.timer.timeout.emit()
    app.processEvents()
    assert host.bars() == []


def test_hover_pauses_timer(window):
    _, _, child, host = window
    notify(child, "Hover me", "info")
    (bar,) = host.bars()
    bar.pause()
    assert not bar.timer.isActive()
    bar.resume()
    assert bar.timer.isActive()


def test_close_button_dismisses(window):
    app, _, child, host = window
    notify(child, "Broken", "error")
    host.bars()[0].close_button.click()
    app.processEvents()
    assert host.bars() == []


def test_notify_without_host_only_logs(caplog):
    QApplication.instance() or QApplication([])
    lonely = QWidget()
    with caplog.at_level(logging.WARNING, logger="slime_automation"):
        notify(lonely, "Nobody listens", "warning")
    assert "Nobody listens" in caplog.text


def test_host_sits_bottom_centre_and_follows_resize(window):
    app, root, child, host = window
    notify(child, "Hello", "info")
    for size in ((800, 600), (1200, 700)):
        root.resize(*size)
        app.processEvents()
        assert abs(host.geometry().center().x() - root.rect().center().x()) <= 1
        assert root.height() - 60 <= host.geometry().bottom() < root.height()


def test_newest_bar_is_at_the_bottom_even_when_repeated(window):
    app, _, child, host = window
    for message in ("first", "second", "first"):
        notify(child, message, "info")
    app.processEvents()
    lowest = max(host.bars(), key=lambda bar: bar.y())
    assert lowest.message.text() == "first"
    assert len(host.bars()) == 2


def test_bars_are_tall_enough_to_read(window):
    app, _, child, host = window
    notify(child, "Select a device first.", "warning")
    notify(child, "Run failed: " + "long message " * 12, "error")
    app.processEvents()
    for bar in host.bars():
        assert bar.height() >= bar.message.heightForWidth(bar.message.width())
        assert bar.height() >= 32
    assert host.height() >= sum(bar.height() for bar in host.bars())

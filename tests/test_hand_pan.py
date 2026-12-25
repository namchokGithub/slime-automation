"""Moving a zoomed screenshot in Build Flow by dragging it."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from test_flow_builder_page import png
from test_flow_builder_screens import page  # noqa: F401

LEFT = Qt.MouseButton.LeftButton
MIDDLE = Qt.MouseButton.MiddleButton


@pytest.fixture
def zoomed(page):  # noqa: F811
    page.resize(1100, 700)
    page.show()
    page.set_target_resolution((1280, 720))
    page.load_image_bytes(png(1280, 720))
    QApplication.processEvents()
    page._zoom_100()
    page._zoom(2)
    page.view.horizontalScrollBar().setValue(300)
    page.view.verticalScrollBar().setValue(300)
    page.drawn = []
    page.view.selection.connect(page.drawn.append)
    page._dragged = lambda rect: None
    return page


def pull(page, button):  # noqa: F811
    area = page.view.viewport()
    QTest.mousePress(area, button, pos=QPoint(150, 120))
    QTest.mouseMove(area, QPoint(110, 90))
    QTest.mouseRelease(area, button, pos=QPoint(110, 90))


def position(page):  # noqa: F811
    view = page.view
    return view.horizontalScrollBar().value(), view.verticalScrollBar().value()


def test_select_moves_the_image_and_draws_nothing(zoomed):
    zoomed.select_tool.click()
    assert zoomed.view.viewport().cursor().shape() == Qt.CursorShape.OpenHandCursor
    pull(zoomed, LEFT)
    assert position(zoomed) == (340, 330)
    assert zoomed.drawn == []
    assert zoomed.view.viewport().cursor().shape() == Qt.CursorShape.OpenHandCursor


def test_draw_target_draws(zoomed):
    zoomed.select_tool.click()
    zoomed.draw_tool.click()
    assert zoomed.view.viewport().cursor().shape() == Qt.CursorShape.CrossCursor
    pull(zoomed, LEFT)
    assert position(zoomed) == (300, 300)
    assert len(zoomed.drawn) == 1


@pytest.mark.parametrize("select", [False, True])
def test_the_middle_button_always_moves_the_image(zoomed, select):
    (zoomed.select_tool if select else zoomed.draw_tool).click()
    pull(zoomed, MIDDLE)
    assert position(zoomed) == (340, 330)
    assert zoomed.drawn == []


def test_a_click_still_picks_a_button_with_select(zoomed):
    clicks = []
    zoomed.view.clicked.connect(lambda x, y: clicks.append((x, y)))
    zoomed.select_tool.click()
    QTest.mouseClick(zoomed.view.viewport(), LEFT, pos=QPoint(100, 80))
    assert clicks == [(200, 190)]
    pull(zoomed, LEFT)
    assert len(clicks) == 1


def test_select_stays_on_for_the_next_image(zoomed):
    zoomed.select_tool.click()
    zoomed.load_image_bytes(png(1280, 720))
    assert zoomed.view.hand
    assert zoomed.view.viewport().cursor().shape() == Qt.CursorShape.OpenHandCursor

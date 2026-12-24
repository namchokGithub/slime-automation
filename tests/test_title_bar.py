import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, QSize, Qt
from PySide6.QtWidgets import QApplication, QLabel

from slime_automation.ui.widgets.title_bar import resize_edges


def edges(x, y):
    return resize_edges(QPoint(x, y), QSize(800, 600), 6)


def test_resize_edges_corners_and_sides():
    E = Qt.Edge
    assert edges(400, 300) == Qt.Edge(0)
    assert edges(2, 300) == E.LeftEdge
    assert edges(797, 300) == E.RightEdge
    assert edges(400, 1) == E.TopEdge
    assert edges(400, 598) == E.BottomEdge
    assert edges(1, 1) == E.LeftEdge | E.TopEdge
    assert edges(799, 599) == E.RightEdge | E.BottomEdge


def test_main_window_is_frameless_with_title_bar():
    from slime_automation.ui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    window.show()
    app.processEvents()
    assert window.windowFlags() & Qt.WindowType.FramelessWindowHint
    bar = window.title_bar
    assert window.windowTitle() == "Slime Automation"
    assert not [label for label in bar.findChildren(QLabel) if label.isVisible()]
    bar.maximize_button.click()
    app.processEvents()
    assert window.isMaximized()
    bar.maximize_button.click()
    app.processEvents()
    assert not window.isMaximized()
    bar.close_button.click()
    app.processEvents()
    assert not window.isVisible()


def test_title_bar_follows_theme():
    from slime_automation.ui.main_window import MainWindow

    QApplication.instance() or QApplication([])
    window = MainWindow()
    window.apply_theme("light")
    assert window.title_bar.theme == "light"
    window.apply_theme("dark")
    assert window.title_bar.theme == "dark"
    window.close()


def test_workspace_bar_spans_the_window_above_the_pages():
    from PySide6.QtCore import QPoint

    from slime_automation.ui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    window.show()
    app.processEvents()
    assert window.workspace_bar.mapTo(window, QPoint(0, 0)) == QPoint(0, 0)
    assert window.workspace_bar.width() == window.centralWidget().width()
    assert window.title_bar.parentWidget() is window.workspace_bar
    assert window.pages.mapTo(window, QPoint(0, 0)).y() == window.workspace_bar.height()
    window.close()


def test_notifications_do_not_cover_the_run_buttons():
    from slime_automation.ui.main_window import MainWindow
    from slime_automation.ui.widgets.notifications import notify

    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    window.show()
    app.processEvents()
    window._navigate("Build Flow")
    notify(window.flow_builder_page, "Saved.", "success")
    app.processEvents()
    (bar,) = window.notifications.bars()
    assert bar.isVisible()
    page = window.flow_builder_page
    buttons = page.run_button.mapTo(window, QPoint(0, 0)).y()
    assert bar.mapTo(window, QPoint(0, bar.height())).y() <= buttons
    window.close()


def test_app_modals_are_frameless_except_file_dialogs():
    from PySide6.QtWidgets import QDialog, QFileDialog, QInputDialog, QMessageBox

    from slime_automation.ui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    for dialog in (QDialog(window), QMessageBox(window), QInputDialog(window)):
        dialog.show()
        app.processEvents()
        assert dialog.windowFlags() & Qt.WindowType.FramelessWindowHint
        dialog.close()
    picker = QFileDialog(window)
    picker.setOption(QFileDialog.Option.DontUseNativeDialog, True)
    picker.show()
    app.processEvents()
    assert not (picker.windowFlags() & Qt.WindowType.FramelessWindowHint)
    picker.close()
    window.close()


def test_window_buttons_fill_the_bar_and_reach_the_window_corner():
    from slime_automation.ui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    window.show()
    app.processEvents()
    bar = window.title_bar
    for button in (bar.minimize_button, bar.maximize_button, bar.close_button):
        assert button.mapTo(window, QPoint(0, 0)).y() == 0
        assert button.height() >= window.workspace_bar.height() - 1
    close = bar.close_button
    assert close.mapTo(window, QPoint(close.width(), 0)).x() == window.width()
    window.close()


def test_close_works_at_the_window_corner():
    from PySide6.QtTest import QTest

    from slime_automation.ui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    window.show()
    app.processEvents()
    button = window.title_bar.close_button
    corner = QPoint(button.width() - 1, 0)
    QTest.mouseClick(button, Qt.MouseButton.LeftButton, pos=corner)
    app.processEvents()
    assert not window.isVisible()


def test_corners_are_drawn_by_the_app_when_windows_does_not(monkeypatch):
    from slime_automation.ui.main_window import MainWindow
    from slime_automation.ui.widgets import title_bar

    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(title_bar, "round_windows_corners", lambda _id: False)
    window = MainWindow()
    window.show()
    app.processEvents()
    for size in ((900, 600), (1000, 700)):
        window.resize(*size)
        app.processEvents()
        mask = window.mask()
        assert mask.boundingRect() == window.rect()
        assert not mask.contains(QPoint(0, 0))
        assert not mask.contains(window.rect().bottomRight())
        assert mask.contains(window.rect().center())
    window.showMaximized()
    app.processEvents()
    assert window.mask().isEmpty()
    window.close()


def test_windows_corners_are_left_to_windows_when_it_accepts(monkeypatch):
    from slime_automation.ui.main_window import MainWindow
    from slime_automation.ui.widgets import title_bar

    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(title_bar, "round_windows_corners", lambda _id: True)
    window = MainWindow()
    window.show()
    app.processEvents()
    assert window.mask().isEmpty()
    window.close()

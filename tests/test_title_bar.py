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


def test_sidebar_runs_full_height_and_title_bar_sits_over_content():
    from PySide6.QtCore import QPoint

    from slime_automation.ui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    window.show()
    app.processEvents()
    assert window.sidebar.mapTo(window, QPoint(0, 0)) == QPoint(0, 0)
    assert window.sidebar.height() == window.centralWidget().height()
    bar_origin = window.title_bar.mapTo(window, QPoint(0, 0))
    assert bar_origin == QPoint(window.sidebar.width(), 0)
    window.close()


def test_main_window_hosts_notifications_below_title_bar():
    from slime_automation.ui.main_window import MainWindow
    from slime_automation.ui.widgets.notifications import notify
    from slime_automation.ui.widgets.title_bar import TITLE_BAR_HEIGHT

    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    window.show()
    app.processEvents()
    notify(window.settings_page, "Saved.", "success")
    app.processEvents()
    (bar,) = window.notifications.bars()
    assert bar.isVisible()
    assert window.notifications.y() >= TITLE_BAR_HEIGHT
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

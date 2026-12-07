"""Frameless window title bar that follows the app theme."""

import logging
import sys

from PySide6.QtCore import QEvent, QObject, QPoint, QSize, Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QDialog, QFileDialog, QHBoxLayout, QToolButton, QWidget

from slime_automation.ui.style import THEMES

logger = logging.getLogger("slime_automation.ui")

TITLE_BAR_HEIGHT = 36
RESIZE_MARGIN = 6


def resize_edges(pos: QPoint, size: QSize, margin: int) -> Qt.Edge:
    """Window edges under `pos`; empty when it is not within `margin` of an edge."""
    edges = Qt.Edge(0)
    if pos.x() < margin:
        edges |= Qt.Edge.LeftEdge
    elif pos.x() >= size.width() - margin:
        edges |= Qt.Edge.RightEdge
    if pos.y() < margin:
        edges |= Qt.Edge.TopEdge
    elif pos.y() >= size.height() - margin:
        edges |= Qt.Edge.BottomEdge
    return edges


def round_windows_corners(window_id: int) -> None:
    """Ask Windows 11 to round a frameless window's corners; no-op elsewhere."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        DWMWA_WINDOW_CORNER_PREFERENCE = 33
        DWMWCP_ROUND = ctypes.c_int(2)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            ctypes.c_void_p(window_id),
            DWMWA_WINDOW_CORNER_PREFERENCE,
            ctypes.byref(DWMWCP_ROUND),
            ctypes.sizeof(DWMWCP_ROUND),
        )
    except AttributeError, OSError:
        logger.info("Rounded window corners are not available on this Windows version.")


class FramelessDialogFilter(QObject):
    """Make application modals titleless with rounded Windows 11 corners."""

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if isinstance(watched, QDialog) and not isinstance(watched, QFileDialog):
            kind = event.type()
            if kind == QEvent.Type.Polish:
                if not (watched.windowFlags() & Qt.WindowType.FramelessWindowHint):
                    watched.setWindowFlags(
                        watched.windowFlags() | Qt.WindowType.FramelessWindowHint
                    )
            elif kind == QEvent.Type.Show:
                if not (watched.windowFlags() & Qt.WindowType.FramelessWindowHint):
                    watched.setWindowFlags(
                        watched.windowFlags() | Qt.WindowType.FramelessWindowHint
                    )
                    watched.show()
                    return True
                round_windows_corners(int(watched.winId()))
            elif (
                kind == QEvent.Type.MouseButtonPress
                and event.button() == Qt.MouseButton.LeftButton
            ):
                handle = watched.windowHandle()
                if handle is not None and handle.startSystemMove():
                    return True
        return super().eventFilter(watched, event)


def _icon(name: str, theme: str) -> QIcon:
    return QIcon(str(THEMES / "icons" / f"{name}-{theme}.svg"))


class TitleBar(QWidget):
    """Minimize/maximize/close buttons; drag the empty bar to move the window.

    The sidebar already shows the logo and name, so the bar shows neither; the
    window title is still set for the taskbar and accessibility.
    """

    def __init__(self, window: QWidget) -> None:
        super().__init__(window)
        self.window_ = window
        self.theme = "dark"
        self.setObjectName("titleBar")
        self.setFixedHeight(TITLE_BAR_HEIGHT)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addStretch()
        self.minimize_button = self._button("Minimize", window.showMinimized)
        self.maximize_button = self._button("Maximize", self.toggle_maximized)
        self.close_button = self._button("Close", window.close)
        self.close_button.setObjectName("closeButton")
        for button in (self.minimize_button, self.maximize_button, self.close_button):
            layout.addWidget(button)
        self.set_theme(self.theme)

    def _button(self, name: str, slot) -> QToolButton:
        button = QToolButton(self)
        button.setObjectName("titleButton")
        button.setAccessibleName(name)
        button.setToolTip(name)
        button.setAutoRaise(True)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        button.setFixedSize(46, TITLE_BAR_HEIGHT)
        button.setIconSize(QSize(10, 10))
        button.clicked.connect(slot)
        return button

    def set_theme(self, theme: str) -> None:
        self.theme = theme
        self.minimize_button.setIcon(_icon("minimize", theme))
        close = _icon("close", theme)
        close.addFile(
            str(THEMES / "icons" / "close-white.svg"), QSize(), QIcon.Mode.Active
        )
        self.close_button.setIcon(close)
        self.update_state()

    def update_state(self) -> None:
        maximized = self.window_.isMaximized()
        self.maximize_button.setIcon(
            _icon("restore" if maximized else "maximize", self.theme)
        )
        name = "Restore" if maximized else "Maximize"
        self.maximize_button.setToolTip(name)
        self.maximize_button.setAccessibleName(name)

    def toggle_maximized(self) -> None:
        if self.window_.isMaximized():
            self.window_.showNormal()
        else:
            self.window_.showMaximized()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            handle = self.window_.windowHandle()
            if handle is not None and handle.startSystemMove():
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.toggle_maximized()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

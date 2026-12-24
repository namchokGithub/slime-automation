"""Frameless window title bar that follows the app theme."""

import logging
import sys

from PySide6.QtCore import QEvent, QObject, QPoint, QRectF, QSize, Qt
from PySide6.QtGui import QIcon, QPainterPath, QRegion
from PySide6.QtWidgets import QDialog, QFileDialog, QHBoxLayout, QToolButton, QWidget

from slime_automation.ui.style import THEMES

logger = logging.getLogger("slime_automation.ui")

TITLE_BUTTON_WIDTH = 46
RESIZE_MARGIN = 6
CORNER_RADIUS = 8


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


def round_windows_corners(window_id: int) -> bool:
    """Ask Windows 11 to round a frameless window; return whether it accepted."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes

        DWMWA_WINDOW_CORNER_PREFERENCE = 33
        DWMWCP_ROUND = ctypes.c_int(2)
        result = ctypes.windll.dwmapi.DwmSetWindowAttribute(
            ctypes.c_void_p(window_id),
            DWMWA_WINDOW_CORNER_PREFERENCE,
            ctypes.byref(DWMWCP_ROUND),
            ctypes.sizeof(DWMWCP_ROUND),
        )
    except AttributeError, OSError:
        logger.info("Rounded window corners are not available on this Windows version.")
        return False
    if result != 0:
        logger.info(
            "Windows did not round the corners (HRESULT %#x).", result & 0xFFFFFFFF
        )
    return result == 0


def mask_corners(window: QWidget) -> None:
    """Cut rounded corners out of a window; maximized windows stay square."""
    if window.isMaximized() or window.isFullScreen():
        window.clearMask()
        return
    path = QPainterPath()
    path.addRoundedRect(QRectF(window.rect()), CORNER_RADIUS, CORNER_RADIUS)
    window.setMask(QRegion(path.toFillPolygon().toPolygon()))


def round_corners(window: QWidget) -> bool:
    """Round a window; return whether the app must redo the mask when it resizes."""
    if round_windows_corners(int(window.winId())):
        return False
    mask_corners(window)
    return True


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
                round_corners(watched)
            elif kind == QEvent.Type.Resize and not watched.mask().isEmpty():
                mask_corners(watched)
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

    The workspace header shows the logo and name. The window title remains
    available to the taskbar and assistive technologies.
    """

    def __init__(self, window: QWidget, height: int) -> None:
        super().__init__(window)
        self.window_ = window
        self.theme = "dark"
        self.setObjectName("titleBar")
        self.setFixedHeight(height)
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
        button.setFixedSize(TITLE_BUTTON_WIDTH, self.height())
        button.setIconSize(QSize(10, 10))
        button.clicked.connect(slot)
        return button

    def is_button(self, widget: QWidget) -> bool:
        return widget in (self.minimize_button, self.maximize_button, self.close_button)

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

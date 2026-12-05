"""Fluent-style InfoBar notifications stacked at the top right of a window."""

import logging
from typing import Literal

from PySide6.QtCore import QEvent, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from slime_automation.ui.style import THEMES

Level = Literal["info", "success", "warning", "error"]

DURATIONS: dict[str, int | None] = {
    "info": 4000,
    "success": 4000,
    "warning": 6000,
    "error": None,
}
MAX_VISIBLE = 3
BAR_WIDTH = 380

logger = logging.getLogger("slime_automation.notifications")
_LOG_LEVELS = {
    "info": logging.INFO,
    "success": logging.INFO,
    "warning": logging.WARNING,
    "error": logging.ERROR,
}


class InfoBar(QFrame):
    """One notification: level icon, message, and a close button."""

    dismissed = Signal(object)

    def __init__(self, message: str, level: Level, parent: QWidget) -> None:
        super().__init__(parent)
        self.level = level
        self.text = message
        self.count = 1
        self.setObjectName("infoBar")
        self.setProperty("level", level)
        self.setAccessibleName(f"{level.title()} notification")
        self.setAccessibleDescription(message)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 10, 6, 10)
        layout.setSpacing(10)
        icon = QLabel()
        icon.setObjectName("infoBarIcon")
        icon.setPixmap(
            QIcon(str(THEMES / "icons" / f"level-{level}.svg")).pixmap(16, 16)
        )
        icon.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.message = QLabel(message)
        self.message.setObjectName("infoBarText")
        self.message.setWordWrap(True)
        self.message.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self.close_button = QToolButton()
        self.close_button.setObjectName("infoBarClose")
        self.close_button.setAccessibleName("Dismiss notification")
        self.close_button.setText("✕")
        self.close_button.setAutoRaise(True)
        self.close_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.close_button.clicked.connect(self.dismiss)
        layout.addWidget(icon)
        layout.addWidget(self.message, 1)
        layout.addWidget(self.close_button, 0, Qt.AlignmentFlag.AlignTop)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.dismiss)
        self.restart()

    def restart(self) -> None:
        duration = DURATIONS[self.level]
        if duration is not None:
            self.timer.start(duration)

    def repeat(self) -> None:
        self.count += 1
        self.message.setText(f"{self.text}  (×{self.count})")
        self.restart()

    def pause(self) -> None:
        self.timer.stop()

    def resume(self) -> None:
        self.restart()

    def enterEvent(self, event) -> None:
        self.pause()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self.resume()
        super().leaveEvent(event)

    def dismiss(self) -> None:
        self.timer.stop()
        self.dismissed.emit(self)


class NotificationHost(QWidget):
    """Overlay that keeps the newest notifications at the top right of `parent`."""

    def __init__(self, parent: QWidget, *, top_margin: int = 12) -> None:
        super().__init__(parent)
        self.setObjectName("notificationHost")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self.top_margin = top_margin
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(8)
        self._bars: list[InfoBar] = []
        parent.installEventFilter(self)
        self.hide()

    def bars(self) -> list[InfoBar]:
        return list(self._bars)

    def show_message(self, message: str, level: Level) -> InfoBar:
        for bar in self._bars:
            if bar.text == message and bar.level == level:
                bar.repeat()
                self._move_to_top(bar)
                return bar
        bar = InfoBar(message, level, self)
        bar.dismissed.connect(self._remove)
        self._bars.insert(0, bar)
        self._layout.insertWidget(0, bar)
        while len(self._bars) > MAX_VISIBLE:
            self._remove(self._bars[-1])
        self._place()
        return bar

    def _move_to_top(self, bar: InfoBar) -> None:
        self._bars.remove(bar)
        self._bars.insert(0, bar)
        self._layout.removeWidget(bar)
        self._layout.insertWidget(0, bar)
        self._place()

    def _remove(self, bar: InfoBar) -> None:
        if bar in self._bars:
            self._bars.remove(bar)
            self._layout.removeWidget(bar)
            bar.hide()
            bar.deleteLater()
        self._place()

    def _place(self) -> None:
        parent = self.parentWidget()
        if not self._bars or parent is None:
            self.hide()
            return
        width = min(BAR_WIDTH, max(200, parent.width() - 32))
        self.setFixedWidth(width)
        self.show()
        for bar in self._bars:
            bar.show()
            bar.ensurePolished()
        self._layout.invalidate()
        # adjustSize() ignores word-wrapped height-for-width, so size explicitly.
        self.setFixedHeight(self._layout.totalHeightForWidth(width))
        self.move(parent.width() - width - 16, self.top_margin)
        self.raise_()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if watched is self.parentWidget() and event.type() == QEvent.Type.Resize:
            self._place()
        return super().eventFilter(watched, event)


def notify(
    widget: QWidget | None,
    message: str,
    level: Level = "info",
    *,
    status: QLabel | None = None,
) -> None:
    """Show `message` in the window's notification area and log it.

    `status`, if given, also receives the text so the page keeps its last message.
    """
    if status is not None:
        status.setText(message)
    logger.log(_LOG_LEVELS[level], "%s", message)
    if widget is None:
        return
    window = widget.window()
    host = (
        window
        if isinstance(window, NotificationHost)
        else window.findChild(NotificationHost)
    )
    if host is not None:
        host.show_message(message, level)

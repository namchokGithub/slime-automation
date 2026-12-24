"""Fluent-style InfoBar notifications stacked at the bottom centre of a window."""

import logging
import re
from pathlib import PureWindowsPath
from typing import Literal

from PySide6.QtCore import QEvent, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QIcon
from PySide6.QtWidgets import (
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from slime_automation.ui.style import THEMES

Level = Literal["info", "success", "warning", "error"]

DURATIONS: dict[str, int] = {
    "info": 4000,
    "success": 4000,
    "warning": 6000,
    "error": 8000,
}
MAX_VISIBLE = 3
BAR_WIDTH = 380
MAX_MESSAGE_CHARS = 220
MAX_MESSAGE_LINES = 3
_SHADOW_MARGINS = (8, 4, 8, 12)
_QUOTED_PATH_RE = re.compile(
    r"""(?P<quote>['"])(?P<path>(?:[A-Za-z]:[\\/]|\\\\[^\\/\s'"]+[\\/])[^'"\r\n]*)(?P=quote)"""
)
_UNQUOTED_PATH_RE = re.compile(
    r"""(?<![A-Za-z0-9_])(?:[A-Za-z]:[\\/]|\\\\[^\\/\s'"]+[\\/])[^\s'"<>|;,)\]]*"""
)


def _basename_only(raw: str) -> str:
    cleaned = raw.rstrip("\\/")
    name = PureWindowsPath(cleaned).name
    return name or "local folder"


def strip_paths(message: str) -> str:
    """Replace Windows drive and UNC paths with file or folder names only."""
    text = _QUOTED_PATH_RE.sub(
        lambda m: f"{m.group('quote')}{_basename_only(m.group('path'))}{m.group('quote')}",
        message,
    )
    return _UNQUOTED_PATH_RE.sub(lambda m: _basename_only(m.group(0)), text)


def _format_message(message: str) -> str:
    lines = [" ".join(line.split()) for line in message.splitlines()]
    lines = [line for line in lines if line]
    if not lines:
        return ""
    truncated = len(lines) > MAX_MESSAGE_LINES
    text = "\n".join(lines[:MAX_MESSAGE_LINES])
    if len(text) > MAX_MESSAGE_CHARS:
        text = text[: MAX_MESSAGE_CHARS - 1].rstrip()
        truncated = True
    return f"{text}…" if truncated else text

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
        layout.setContentsMargins(12, 10, 8, 10)
        layout.setSpacing(10)
        icon = QLabel()
        icon.setObjectName("infoBarIcon")
        icon.setPixmap(
            QIcon(str(THEMES / "icons" / f"level-{level}.svg")).pixmap(16, 16)
        )
        icon.setFixedSize(16, 18)
        icon.setContentsMargins(0, 2, 0, 0)
        icon.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter)
        display_text = _format_message(message)
        self.message = QLabel(display_text)
        self.message.setObjectName("infoBarText")
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop
        )
        self.message.setWordWrap(True)
        self.message.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        if display_text != message:
            self.message.setToolTip(message)
        self.count_badge = QLabel()
        self.count_badge.setObjectName("infoBarCount")
        self.count_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.count_badge.hide()
        self.close_button = QToolButton()
        self.close_button.setObjectName("infoBarClose")
        self.close_button.setAccessibleName("Dismiss notification")
        self.close_button.setToolTip("Dismiss")
        self.close_button.setFixedSize(24, 24)
        self.close_button.setAutoRaise(True)
        self.close_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.close_button.clicked.connect(self.dismiss)
        layout.addWidget(icon, 0, Qt.AlignmentFlag.AlignTop)
        layout.addWidget(self.message, 1)
        layout.addWidget(self.count_badge, 0, Qt.AlignmentFlag.AlignTop)
        layout.addWidget(self.close_button, 0, Qt.AlignmentFlag.AlignTop)
        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(14)
        shadow.setOffset(0, 4)
        shadow.setColor(QColor(0, 0, 0, 70))
        self.setGraphicsEffect(shadow)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.dismiss)
        self.restart()

    def restart(self) -> None:
        self.timer.start(DURATIONS[self.level])

    def repeat(self) -> None:
        self.count += 1
        self.count_badge.setText(f"×{self.count}")
        self.count_badge.show()
        if not self.underMouse():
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
    """Overlay that keeps the newest notifications at the bottom centre of `parent`."""

    def __init__(self, parent: QWidget, *, bottom_margin: int = 12) -> None:
        super().__init__(parent)
        self.setObjectName("notificationHost")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self.bottom_margin = bottom_margin
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(*_SHADOW_MARGINS)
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
                self._move_to_front(bar)
                return bar
        bar = InfoBar(message, level, self)
        bar.dismissed.connect(self._remove)
        self._bars.insert(0, bar)
        self._layout.addWidget(bar)
        while len(self._bars) > MAX_VISIBLE:
            self._remove(self._bars[-1])
        self._place()
        return bar

    def _move_to_front(self, bar: InfoBar) -> None:
        self._bars.remove(bar)
        self._bars.insert(0, bar)
        self._layout.removeWidget(bar)
        self._layout.addWidget(bar)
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
        left, _, right, bottom = _SHADOW_MARGINS
        bar_width = min(BAR_WIDTH, max(200, parent.width() - 32))
        width = bar_width + left + right
        self.setFixedWidth(width)
        for bar in self._bars:
            bar.show()
            bar.ensurePolished()
        self._layout.invalidate()
        # adjustSize() ignores word-wrapped height-for-width, so size explicitly.
        height = self._layout.totalHeightForWidth(width)
        self.setFixedHeight(height)
        self.move(
            (parent.width() - width) // 2,
            max(0, parent.height() - self.bottom_margin + bottom - height),
        )
        self.show()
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
    clean = strip_paths(message)
    if status is not None:
        status.setText(clean)
    logger.log(_LOG_LEVELS[level], "%s", clean)
    if widget is None:
        return
    window = widget.window()
    host = (
        window
        if isinstance(window, NotificationHost)
        else window.findChild(NotificationHost)
    )
    if host is not None:
        host.show_message(clean, level)

"""Find a saved flow by name or ID, in a list or in a panel under a field."""

from datetime import date, timedelta
from pathlib import Path

from PySide6.QtCore import QEvent, QPoint, QSize, Qt, Signal
from PySide6.QtGui import QFont, QFontMetrics
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFrame,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QVBoxLayout,
    QWidget,
)

from slime_automation.engine.flow_builder import from_workflow
from slime_automation.storage.workflows import WorkflowEntry

ENTRY = Qt.ItemDataRole.UserRole
DETAIL = Qt.ItemDataRole.UserRole + 1
OPEN = Qt.ItemDataRole.UserRole + 2  # the flow that is open now
PADDING = QSize(12, 8)
NO_FLOW = "Select a flow…"


def _changed(path: Path) -> float:
    try:
        return path.stat().st_mtime
    except OSError:
        return 0.0


def day_text(day: date, today: date) -> str:
    if day == today:
        return "today"
    if day == today - timedelta(days=1):
        return "yesterday"
    text = f"{day.day} {day:%b}"
    return text if day.year == today.year else f"{text} {day.year}"


class _FlowDelegate(QStyledItemDelegate):
    """Draws the name with the details of the flow in small text below it."""

    @staticmethod
    def _fonts(option) -> tuple[QFont, QFont]:
        small = QFont(option.font)
        small.setBold(False)
        if small.pixelSize() > 0:
            small.setPixelSize(max(9, small.pixelSize() - 2))
        else:
            small.setPointSizeF(small.pointSizeF() * 0.85)
        return option.font, small

    def sizeHint(self, option, index) -> QSize:
        heights = [QFontMetrics(font).height() for font in self._fonts(option)]
        return QSize(0, sum(heights) + 2 * PADDING.height() + 4)

    def paint(self, painter, option, index) -> None:
        option = QStyleOptionViewItem(option)
        self.initStyleOption(option, index)
        name, option.text = option.text, ""
        style = option.widget.style() if option.widget else QApplication.style()
        style.drawControl(
            QStyle.ControlElement.CE_ItemViewItem, option, painter, option.widget
        )
        if index.data(OPEN):
            name = f"✓ {name}"
        area = option.rect.adjusted(
            PADDING.width(), PADDING.height(), -PADDING.width(), -PADDING.height()
        )
        usable = option.state & QStyle.StateFlag.State_Enabled
        painter.save()
        painter.setPen(option.widget.palette().text().color())
        for font, text, strength in zip(
            self._fonts(option), (name, index.data(DETAIL)), (1.0, 0.7), strict=True
        ):
            metrics = QFontMetrics(font)
            painter.setFont(font)
            painter.setOpacity(strength if usable else 0.5)
            painter.drawText(
                area,
                Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft,
                metrics.elidedText(text, Qt.TextElideMode.ElideRight, area.width()),
            )
            area.setTop(area.top() + metrics.height() + 2)
        painter.restore()


class FlowList(QWidget):
    """Saved flows, the last changed one first, with a search field above them."""

    chosen = Signal(object)  # WorkflowEntry; Enter in the search field, or a click

    def __init__(self, empty_text: str) -> None:
        super().__init__()
        self.setObjectName("flowList")
        self.empty_text = empty_text
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search flows")
        self.search.setAccessibleName("Search flows by name or ID")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._filter)
        self.search.returnPressed.connect(self._choose_current)
        self.search.installEventFilter(self)
        layout.addWidget(self.search)
        self.list = QListWidget()
        self.list.setObjectName("savedFlows")
        self.list.setAccessibleName("Saved flows")
        self.list.setItemDelegate(_FlowDelegate(self.list))
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.itemClicked.connect(self._choose)
        layout.addWidget(self.list, 1)
        self.message = QLabel()
        self.message.setObjectName("hint")
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setWordWrap(True)
        self.message.setAlignment(Qt.AlignmentFlag.AlignTop)
        layout.addWidget(self.message)
        self._filter()

    def rows(self) -> list[QListWidgetItem]:
        return [self.list.item(row) for row in range(self.list.count())]

    def show_entries(
        self, entries: list[WorkflowEntry], opened: Path | None = None
    ) -> None:
        """List flows; files that cannot be read come last and cannot be chosen."""
        self.list.clear()
        today = date.today()
        times = {entry.path: _changed(entry.path) for entry in entries}
        for entry in sorted(
            entries, key=lambda e: (e.workflow is None, -times[e.path], e.path.name)
        ):
            workflow = entry.workflow
            item = QListWidgetItem(workflow.name if workflow else entry.path.name)
            item.setData(ENTRY, entry)
            if workflow is None:
                item.setData(DETAIL, "Cannot be read")
                item.setToolTip(entry.error)
                item.setFlags(Qt.ItemFlag.NoItemFlags)
            else:
                count = len(from_workflow(workflow).items)
                day = date.fromtimestamp(times[entry.path])
                item.setData(
                    DETAIL,
                    f"{workflow.id} · {count} {'step' if count == 1 else 'steps'}"
                    f" · {day_text(day, today)}",
                )
                item.setToolTip(workflow.id)
                item.setData(OPEN, entry.path == opened)
            self.list.addItem(item)
        self._filter()

    def _filter(self) -> None:
        words = self.search.text().casefold().split()
        found = 0
        for item in self.rows():
            entry = item.data(ENTRY)
            text = f"{item.text()} {entry.workflow.id if entry.workflow else ''}"
            hidden = not all(word in text.casefold() for word in words)
            item.setHidden(hidden)
            found += not hidden
        self.search.setVisible(bool(self.list.count()))
        self.message.setText(
            "No flow matches the search." if self.list.count() else self.empty_text
        )
        self.message.setVisible(not found)
        self.list.setVisible(bool(found))

    def _choose(self, item: QListWidgetItem | None) -> None:
        if (
            item is not None
            and not item.isHidden()
            and item.flags() & Qt.ItemFlag.ItemIsEnabled
        ):
            self.chosen.emit(item.data(ENTRY))

    def select_first(self) -> None:
        """Select the first flow that the search shows, if the selected one is not."""
        current = self.list.currentItem()
        if current is not None and not current.isHidden():
            return
        for item in self.rows():
            if not item.isHidden() and item.flags() & Qt.ItemFlag.ItemIsEnabled:
                self.list.setCurrentItem(item)
                return

    def _choose_current(self) -> None:
        self.select_first()
        self._choose(self.list.currentItem())

    def eventFilter(self, watched, event) -> bool:
        """Move through the list while the search field keeps the focus."""
        if event.type() == QEvent.Type.KeyPress and event.key() in (
            Qt.Key.Key_Up,
            Qt.Key.Key_Down,
            Qt.Key.Key_PageUp,
            Qt.Key.Key_PageDown,
        ):
            current = self.list.currentItem()
            if current is None or current.isHidden():
                self.select_first()
            else:
                QApplication.sendEvent(self.list, event)
            return True
        return super().eventFilter(watched, event)


class FlowPicker(QComboBox):
    """Shows the open flow, and a panel to find another one when it is clicked."""

    chosen = Signal(object)  # WorkflowEntry

    def __init__(self) -> None:
        super().__init__()
        self.setMinimumContentsLength(10)
        self.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.addItem(NO_FLOW)
        self.panel = QFrame(self, Qt.WindowType.Popup)
        self.panel.setObjectName("flowPanel")
        # A click on the field closes the panel; it must not open it again.
        self.panel.setAttribute(Qt.WidgetAttribute.WA_NoMouseReplay)
        layout = QVBoxLayout(self.panel)
        layout.setContentsMargins(8, 8, 8, 8)
        self.flows = FlowList("No saved flows yet. Choose New flow to make one.")
        self.flows.list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.flows.chosen.connect(self._choose)
        layout.addWidget(self.flows)

    def show_text(self, text: str = "", detail: str = "") -> None:
        self.setItemText(0, text or NO_FLOW)
        self.setToolTip(detail)

    def showPopup(self) -> None:
        if self.panel.parentWidget() is not self.parentWidget():
            # The style sheet does not paint a frame that belongs to a combo box.
            self.panel.setParent(self.parentWidget(), Qt.WindowType.Popup)
        self.flows.search.clear()
        opened = next((i for i in self.flows.rows() if i.data(OPEN)), None)
        self.flows.list.setCurrentItem(opened)
        rows = self.flows.list
        height = sum(max(0, rows.sizeHintForRow(r)) + 2 for r in range(rows.count()))
        height = height + 70 if height else 48
        corner = self.mapToGlobal(QPoint(0, self.height() + 2))
        space = self.screen().availableGeometry().bottom() - corner.y() - 8
        self.panel.setGeometry(
            corner.x(), corner.y(), self.width(), max(48, min(height, 440, space))
        )
        self.panel.show()
        self.flows.search.setFocus()
        if opened is not None:
            rows.scrollToItem(opened)

    def hidePopup(self) -> None:
        self.panel.hide()
        super().hidePopup()

    def _choose(self, entry: WorkflowEntry) -> None:
        self.panel.hide()
        self.chosen.emit(entry)

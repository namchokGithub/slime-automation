"""The steps of a flow, with the steps inside conditions and loops below them."""

from PySide6.QtCore import QRect, QSignalBlocker, QSize, Qt, Signal
from PySide6.QtGui import QColor, QDrag, QDragLeaveEvent, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractItemView,
    QTreeWidget,
    QTreeWidgetItem,
)

from slime_automation.engine.flow_builder import BranchPath

# Main step number, then the path inside that step. Empty when nothing is selected.
StepPath = tuple[int, *BranchPath] | tuple[()]

RUNNING = QColor("#2E9E5B")
MUTED = QColor("#8193A2")


class StepRow(QTreeWidgetItem):
    """A step, or the heading of a branch when `path` ends in a name."""

    def __init__(self, path: StepPath, step_id: str = "") -> None:
        super().__init__()
        self.path = path
        self.step_id = step_id  # only for a step inside another one
        flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        if len(path) == 1:
            flags |= Qt.ItemFlag.ItemIsDragEnabled
        self.setFlags(flags)

    def show(self, text: str, *, enabled: bool = True, muted: bool = False) -> None:
        self.setText(0, text if enabled else f"{text}\nDisabled")
        self.setToolTip(0, self.text(0))
        font = self.font(0)
        font.setItalic(not enabled)
        self.setFont(0, font)
        self.setData(
            0,
            Qt.ItemDataRole.ForegroundRole,
            MUTED if muted or not enabled else None,
        )


class StepList(QTreeWidget):
    """Main steps can be dragged; the rows inside them only move with commands."""

    step_moved = Signal(int, int)  # from, to

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("stepList")
        self.setAccessibleName("Steps")
        self.setHeaderHidden(True)
        self.setRootIsDecorated(False)
        self.setItemsExpandable(False)
        self.setExpandsOnDoubleClick(False)
        self.setIndentation(16)
        self.setIconSize(QSize(52, 34))
        # Keep the end of a long row: it names the Button.
        self.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.setDropIndicatorShown(False)  # drawn here, only between main steps
        self._gap: int | None = None
        self._running: StepRow | None = None

    # ----- rows -----------------------------------------------------------------

    def count(self) -> int:
        """The number of main steps."""
        return self.topLevelItemCount()

    def item(self, index: int) -> StepRow | None:
        return self.topLevelItem(index)

    def show_count(self, count: int) -> None:
        """Start again with empty rows for this many main steps."""
        self._running = None
        self.clear()
        self.addTopLevelItems([StepRow((index,)) for index in range(count)])

    def path(self) -> StepPath:
        row = self.currentItem()
        return row.path if row is not None else ()

    def currentRow(self) -> int:
        """The selected main step, or the one around the selected nested step."""
        path = self.path()
        return path[0] if path else -1

    def setCurrentRow(self, index: int) -> None:
        self.setCurrentItem(self.item(index))

    def find(self, path: StepPath) -> StepRow | None:
        """The row at a path, or the closest one before or around it."""
        if not path:
            return None
        row = self.item(path[0])
        while row is not None:
            inside = [
                child
                for child in (row.child(i) for i in range(row.childCount()))
                if self._leads_to(child.path, path)
            ]
            if not inside:
                return row
            row = inside[-1]
        return None

    @staticmethod
    def _leads_to(candidate: StepPath, path: StepPath) -> bool:
        *around, last = candidate
        if len(candidate) > len(path) or tuple(around) != path[: len(around)]:
            return False
        wanted = path[len(around)]
        if isinstance(last, int):
            return last <= wanted  # the last step, when the one at the path is gone
        return last == wanted

    def select(self, path: StepPath) -> None:
        self.setCurrentItem(self.find(path))

    # ----- the running step -----------------------------------------------------

    def set_running(self, index: int | None, step_id: str = "") -> None:
        """Mark the step inside main step `index` with this ID, or the main step."""
        row = self.item(index) if index is not None else None
        rows = [row] if row is not None else []
        while rows:
            inside = rows.pop()
            if step_id and inside.step_id == step_id:
                row = inside
                break
            rows += [inside.child(i) for i in range(inside.childCount())]
        self._running = row
        if row is not None:
            self.scrollToItem(row)
        self.viewport().update()

    def running_path(self) -> StepPath:
        return self._running.path if self._running is not None else ()

    def drawRow(self, painter, option, index) -> None:
        # Without this, the space left of a nested row gets the colour of the row.
        painter.save()
        painter.setClipRect(self.visualRect(index))
        super().drawRow(painter, option, index)
        painter.restore()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if self._running is None and self._gap is None:
            return
        painter = QPainter(self.viewport())
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self._running is not None:
            painter.setPen(QPen(RUNNING, 3))
            box = self.visualItemRect(self._running).adjusted(2, 3, -2, -3)
            painter.drawRoundedRect(box, 6, 6)
        if self._gap is not None:
            painter.setPen(QPen(self.palette().highlight().color(), 3))
            y = self._gap_position(self._gap)
            painter.drawLine(4, y, self.viewport().width() - 4, y)

    # ----- drag -----------------------------------------------------------------

    def _block(self, index: int) -> QRect:
        """The area of a main step and every row inside it."""
        last = self.item(index)
        area = self.visualItemRect(last)
        while last.childCount():
            last = last.child(last.childCount() - 1)
        return area.united(self.visualItemRect(last))

    def _gap_at(self, y: int) -> int:
        """The place between main steps that is closest to a height."""
        for index in range(self.count()):
            if y < self._block(index).center().y():
                return index
        return self.count()

    def _gap_position(self, gap: int) -> int:
        if gap < self.count():
            return max(2, self._block(gap).top())
        return self._block(gap - 1).bottom()

    def startDrag(self, _actions) -> None:
        # The view would delete the dragged row afterwards, but the page moves the
        # step itself and lists the steps again.
        row = self.currentItem()
        if row is None or len(row.path) != 1:
            return
        drag = QDrag(self)
        drag.setMimeData(self.mimeData([row]))
        drag.setPixmap(self.viewport().grab(self.visualItemRect(row)))
        drag.exec(Qt.DropAction.MoveAction)

    def _show_gap(self, gap: int | None) -> None:
        self._gap = gap
        self.viewport().update()

    def dragMoveEvent(self, event) -> None:
        super().dragMoveEvent(event)  # scrolls near the edges
        if event.source() is self:
            self._show_gap(self._gap_at(event.position().toPoint().y()))
            event.accept()

    def dragLeaveEvent(self, event) -> None:
        super().dragLeaveEvent(event)
        self._show_gap(None)

    def dropEvent(self, event) -> None:
        if event.source() is not self or self.currentRow() < 0:
            event.ignore()
            return
        source = self.currentRow()
        gap = self._gap_at(event.position().toPoint().y())
        event.accept()
        super().dragLeaveEvent(QDragLeaveEvent())  # ends the scrolling
        self._show_gap(None)
        target = gap - 1 if gap > source else gap
        if target != source:
            self.step_moved.emit(source, target)

    def quiet(self) -> QSignalBlocker:
        """Change rows without reporting a new selection."""
        return QSignalBlocker(self)

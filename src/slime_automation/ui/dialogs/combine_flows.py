"""Choose saved flows, in order, to copy into a new flow."""

from dataclasses import dataclass

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
)

from slime_automation.engine.flow_builder import MAX_NUMBER
from slime_automation.engine.models import Workflow
from slime_automation.storage.workflows import WorkflowEntry
from slime_automation.ui.dialogs.new_flow import NewFlowDialog
from slime_automation.ui.widgets.flow_list import DETAIL, ENTRY, FlowList

MAX_LINES = 100  # in a workflow file, where a main tap is two steps
_PART = Qt.ItemDataRole.UserRole


@dataclass(frozen=True, eq=False)
class FlowPart:
    entry: WorkflowEntry
    steps: int = 0  # as Build Flow shows them
    lines: int = 0  # as the file counts them
    uses_screen: bool = False
    problem: str = ""  # why it cannot be copied

    @property
    def workflow(self) -> Workflow | None:
        return self.entry.workflow


class CombineFlowsDialog(NewFlowDialog):
    def __init__(self, parts: list[FlowPart], taken_ids: set[str], parent=None) -> None:
        super().__init__(taken_ids, parent, title="Combine flows")
        self.resize(640, 560)
        self.parts = {part.entry.path: part for part in parts}
        columns = QHBoxLayout()
        columns.setSpacing(14)
        left, right = QVBoxLayout(), QVBoxLayout()
        for column, title in ((left, "Click a flow to add it"), (right, "Order")):
            column.setSpacing(6)
            column.addWidget(QLabel(title))
            columns.addLayout(column, 1)
        self.flows = FlowList("No saved flows yet.")
        self.flows.show_entries([part.entry for part in parts])
        self._details = {
            item.data(ENTRY).path: item.data(DETAIL) for item in self.flows.rows()
        }
        self.flows.chosen.connect(self._add)
        left.addWidget(self.flows, 1)
        self.order = QListWidget()
        self.order.setObjectName("stepPicker")
        self.order.setAccessibleName("Flows in the new flow, in order")
        self.order.currentRowChanged.connect(self._show_buttons)
        right.addWidget(self.order, 1)
        self.up_button = QPushButton("↑")
        self.down_button = QPushButton("↓")
        self.remove_button = QPushButton("Remove")
        row = QHBoxLayout()
        for button, name, slot in (
            (self.up_button, "Move up", self._move_up),
            (self.down_button, "Move down", self._move_down),
            (self.remove_button, "Remove from the new flow", self._remove),
        ):
            button.setToolTip(name)
            button.setAccessibleName(name)
            button.setAutoDefault(False)
            button.clicked.connect(slot)
            row.addWidget(button)
        row.addStretch()
        right.addLayout(row)
        self.hint = QLabel()
        self.hint.setObjectName("hint")
        self.hint.setWordWrap(True)
        layout = self.layout()
        layout.insertLayout(2, columns, 1)
        layout.insertWidget(3, self.hint)
        self.create_button = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.create_button.setText("Create flow")
        self.create_button.setObjectName("primaryButton")
        self.create_button.style().polish(self.create_button)  # for the new name
        self._order_changed()

    def keyPressEvent(self, event) -> None:
        """Enter in the search field adds a flow; it must not also press a button."""
        enter = event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
        if not (enter and self.flows.search.hasFocus()):
            super().keyPressEvent(event)

    def chosen(self) -> list[FlowPart]:
        return [self.order.item(at).data(_PART) for at in range(self.order.count())]

    def _add(self, entry: WorkflowEntry) -> None:
        item = QListWidgetItem()
        item.setData(_PART, self.parts[entry.path])
        self.order.addItem(item)
        self.order.setCurrentItem(item)
        self._order_changed()

    def _move_up(self) -> None:
        self._move(-1)

    def _move_down(self) -> None:
        self._move(1)

    def _move(self, delta: int) -> None:
        at = self.order.currentRow()
        if at >= 0 and 0 <= at + delta < self.order.count():
            self.order.insertItem(at + delta, self.order.takeItem(at))
            self.order.setCurrentRow(at + delta)
            self._order_changed()

    def _remove(self) -> None:
        if self.order.currentRow() >= 0:
            self.order.takeItem(self.order.currentRow())
            self._order_changed()

    def _show_buttons(self, *_args) -> None:
        at = self.order.currentRow()
        self.up_button.setEnabled(at > 0)
        self.down_button.setEnabled(0 <= at < self.order.count() - 1)
        self.remove_button.setEnabled(at >= 0)

    def _problem(self, part: FlowPart, sizes: list[list[int] | None]) -> str:
        if part.problem or not part.uses_screen or not sizes:
            return part.problem
        size = part.workflow.resolution
        if size == sizes[0]:
            return ""
        if size is None:
            return "Has no recorded resolution."
        return f"Made for {size[0]} × {size[1]}."

    def _order_changed(self) -> None:
        chosen = self.chosen()
        for at, part in enumerate(chosen):
            self.order.item(at).setText(f"{at + 1}. {part.workflow.name}")
        self._show_buttons()
        sizes = [part.workflow.resolution for part in chosen if part.uses_screen]
        for item in self.flows.rows():
            part = self.parts[item.data(ENTRY).path]
            if part.workflow is None:
                continue  # the list says that it cannot be read
            problem = self._problem(part, sizes)
            item.setData(DETAIL, problem or self._details[part.entry.path])
            item.setToolTip(problem or part.workflow.id)
            item.setFlags(
                Qt.ItemFlag.NoItemFlags
                if problem
                else Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
            )
        steps = sum(part.steps for part in chosen)
        lines = sum(part.lines for part in chosen)
        fits = steps <= MAX_NUMBER and lines <= MAX_LINES
        if not chosen:
            text = "The steps are copied as last saved. The chosen flows do not change."
        elif fits:
            text = f"{lines} of {MAX_LINES} steps. A tap counts as 2."
            if sizes and sizes[0]:
                text += f" Made for {sizes[0][0]} × {sizes[0][1]}."
        else:
            text = (
                f"Too many steps: {lines} of {MAX_LINES}, where a tap counts as 2, and "
                f"at most {MAX_NUMBER} rows. Remove a flow, or make a flow with "
                "Run Flow steps instead."
            )
        self.hint.setText(text)
        self.create_button.setEnabled(fits and len(chosen) > 1)

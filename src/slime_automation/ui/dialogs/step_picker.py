"""Choose steps of other flows to copy into the open flow."""

from dataclasses import dataclass

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
)

from slime_automation.engine.flow_builder import LockedStep, VisualStep

_CHOICE = Qt.ItemDataRole.UserRole
_FLOW = Qt.ItemDataRole.UserRole + 1


@dataclass(frozen=True, eq=False)
class StepChoice:
    flow_id: str
    step: VisualStep | LockedStep
    title: str
    image: QIcon
    problem: str = ""  # why it cannot be added
    uses_screen: bool = False
    resolution: tuple[int, int] | None = None


# Flow ID, flow name, and the steps of the flow.
FlowChoices = tuple[str, str, list[StepChoice]]


class _StepList(QListWidget):
    """Space does what a click does."""

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Space and self.currentItem() is not None:
            self.itemClicked.emit(self.currentItem())
        else:
            super().keyPressEvent(event)


class StepPickerDialog(QDialog):
    def __init__(self, flows: list[FlowChoices], parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Add steps from another flow")
        self.resize(560, 560)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(10)
        heading = QLabel("Add steps from another flow")
        heading.setObjectName("sectionTitle")
        layout.addWidget(heading)
        filters = QHBoxLayout()
        self.flow = QComboBox()
        self.flow.setAccessibleName("Flow to choose from")
        self.flow.setMinimumContentsLength(16)
        self.flow.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.flow.addItem("All flows", None)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search steps, e.g. Next")
        self.search.setAccessibleName("Search steps")
        self.search.setClearButtonEnabled(True)
        filters.addWidget(self.flow, 1)
        filters.addWidget(self.search, 1)
        layout.addLayout(filters)
        self.list = _StepList()
        self.list.setObjectName("stepPicker")
        self.list.setAccessibleName("Steps to add")
        self.list.setIconSize(QSize(52, 34))
        self.list.setWordWrap(True)
        layout.addWidget(self.list, 1)
        self.hint = QLabel()
        self.hint.setObjectName("hint")
        self.hint.setWordWrap(True)
        layout.addWidget(self.hint)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.add_button = self.buttons.addButton(
            "Add steps", QDialogButtonBox.ButtonRole.AcceptRole
        )
        self.add_button.setObjectName("primaryButton")
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)

        for flow_id, name, choices in flows:
            self.flow.addItem(name, flow_id)
            header = QListWidgetItem(name)
            header.setFlags(Qt.ItemFlag.NoItemFlags)
            font = header.font()
            font.setBold(True)
            header.setFont(font)
            header.setData(_FLOW, flow_id)
            self.list.addItem(header)
            for choice in choices:
                text = choice.title
                if choice.problem:
                    text += f"\n{choice.problem}"
                item = QListWidgetItem(choice.image, text)
                item.setToolTip(text)
                item.setData(_FLOW, flow_id)
                item.setData(_CHOICE, choice)
                if choice.problem:
                    item.setFlags(Qt.ItemFlag.NoItemFlags)
                else:
                    # Not user-checkable: the whole row toggles the box instead.
                    item.setFlags(
                        Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
                    )
                    item.setCheckState(Qt.CheckState.Unchecked)
                self.list.addItem(item)
        self.list.itemClicked.connect(self.toggle)
        self.flow.currentIndexChanged.connect(self._filter)
        self.search.textChanged.connect(self._filter)
        self._selection_changed()
        self.search.setFocus()

    def _items(self) -> list[QListWidgetItem]:
        return [self.list.item(row) for row in range(self.list.count())]

    def toggle(self, item: QListWidgetItem | None) -> None:
        if item is None or item.isHidden() or not item.flags():
            return
        checked = item.checkState() == Qt.CheckState.Checked
        item.setCheckState(
            Qt.CheckState.Unchecked if checked else Qt.CheckState.Checked
        )
        self._selection_changed()

    def chosen(self) -> list[StepChoice]:
        return [
            item.data(_CHOICE)
            for item in self._items()
            if item.data(_CHOICE) is not None
            and not item.data(_CHOICE).problem
            and item.checkState() == Qt.CheckState.Checked
        ]

    def _selection_changed(self) -> None:
        chosen = self.chosen()
        count = len(chosen)
        mixed = len({c.resolution for c in chosen if c.uses_screen}) > 1
        self.add_button.setText(
            f"Add {count} {'step' if count == 1 else 'steps'}" if count else "Add steps"
        )
        self.add_button.setEnabled(bool(count) and not mixed)
        self.hint.setText(
            "The chosen steps were made for different resolutions. "
            "Choose steps of one resolution."
            if mixed
            else "Buttons stay shared between flows. Images drawn for one step are "
            "copied."
        )

    def _filter(self) -> None:
        wanted_flow = self.flow.currentData()
        text = self.search.text().strip().casefold()
        shown = set()
        items = self._items()
        names = {i.data(_FLOW): i.text() for i in items if i.data(_CHOICE) is None}
        for item in items:
            choice = item.data(_CHOICE)
            if choice is None:
                continue
            flow_id = item.data(_FLOW)
            visible = wanted_flow in (None, flow_id) and (
                text in choice.title.casefold() or text in names[flow_id].casefold()
            )
            item.setHidden(not visible)
            if visible:
                shown.add(flow_id)
        for item in items:
            if item.data(_CHOICE) is None:
                item.setHidden(item.data(_FLOW) not in shown)

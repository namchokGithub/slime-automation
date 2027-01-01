"""Build flows from screenshots: drag boxes, order steps, save, and run live."""

import html
import logging
import re
import time
from collections.abc import Callable, Collection, Iterator, Mapping
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass, replace
from pathlib import Path
from uuid import uuid4

import numpy as np
from numpy.typing import NDArray
from PySide6.QtCore import (
    QEvent,
    QLocale,
    QPoint,
    QRect,
    QRectF,
    Qt,
    QThread,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QAction,
    QColor,
    QIcon,
    QImage,
    QKeySequence,
    QPen,
    QPixmap,
    QTransform,
)
from PySide6.QtWidgets import (
    QApplication,
    QBoxLayout,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGraphicsTextItem,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QSplitter,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from slime_automation.adb.client import AdbClient
from slime_automation.engine.adapter import AdbVisionDevice
from slime_automation.engine.dryrun import DryRunError, prepare_dry_run
from slime_automation.engine.flow_builder import (
    FLOW_ID_PATTERN,
    IMAGE_KINDS,
    MAX_NUMBER,
    SCREEN_THRESHOLD,
    UNCHECKED_KINDS,
    BranchPath,
    FlowDraft,
    LockedStep,
    VisualStep,
    box_center,
    branches,
    copy_step,
    describe_step,
    draft_uses,
    from_workflow,
    is_builder_template,
    items_without,
    move_in_draft,
    nested_at,
    nested_data,
    nested_visual,
    new_step_ids,
    next_number,
    normalization_mode,
    search_area,
    step_data,
    step_owners,
    step_templates,
    steps_inside,
    template_name,
    template_refs,
    uses_screen,
    validate_box,
    walk_steps,
    workflow_refs,
)
from slime_automation.engine.models import (
    CONDITION_WAIT,
    KEYS,
    MAX_RUN_SECONDS,
    RunWorkflow,
    Workflow,
)
from slime_automation.engine.runner import (
    StepProgress,
    WorkflowError,
    WorkflowRunner,
    WorkflowStopped,
)
from slime_automation.storage.bundles import (
    BundleError,
    export_bundle,
    import_bundle,
)
from slime_automation.storage.buttons import ButtonLibrary, ButtonUpdateError
from slime_automation.storage.flows import (
    FlowPartialSave,
    FlowSaveError,
    delete_flow,
    duplicate_flow,
    remove_temp_templates,
    save_flow,
    write_temp_templates,
)
from slime_automation.storage.screens import Screen, ScreenError, ScreenStore
from slime_automation.storage.templates import (
    Template,
    TemplateError,
    TemplateStore,
    describe_refs,
)
from slime_automation.storage.workflows import (
    WorkflowEntry,
    WorkflowStore,
    WorkflowStoreError,
)
from slime_automation.ui.dialogs.combine_flows import CombineFlowsDialog, FlowPart
from slime_automation.ui.dialogs.diagnostic import DiagnosticRecord, DiagnosticViewer
from slime_automation.ui.dialogs.flow_json import FlowJsonDialog
from slime_automation.ui.dialogs.new_flow import NewFlowDialog
from slime_automation.ui.dialogs.normalize_image import NormalizeImageDialog
from slime_automation.ui.dialogs.step_editor import StepEditor
from slime_automation.ui.dialogs.step_order import StepOrderDialog
from slime_automation.ui.dialogs.step_picker import (
    FlowChoices,
    StepChoice,
    StepPickerDialog,
)
from slime_automation.ui.dialogs.template_editor import CropView
from slime_automation.ui.pages.devices import AdbWorker
from slime_automation.ui.pages.settings import (
    read_target_resolution,
    write_target_resolution,
)
from slime_automation.ui.widgets.flow_list import FlowPicker
from slime_automation.ui.widgets.notifications import Level, notify, strip_paths
from slime_automation.ui.widgets.step_list import StepList, StepPath, StepRow
from slime_automation.vision.matching import MatchError, find_templates
from slime_automation.vision.resize import (
    crop,
    decode_image,
    encode_png,
    is_lossy,
    resize_to,
)

logger = logging.getLogger("slime_automation.flow_builder")

Rect = tuple[int, int, int, int]
BOX_COLOURS: dict[str, str] = {
    "target": "#62efb5",
    "check": "#f5c542",
    "next": "#6fb4ff",
}
ROLE_LABELS: dict[str, str] = {
    "target": "Tap area",
    "check": "Screen check",
    "next": "Next screen",
}
NEW_BUTTON = "new"
ROLE_TARGET = "target"
DEFAULT_WAIT = 30.0
# The engine action that the step form starts with when a step is added to a branch.
ACTIONS = {
    "tap_image": "Find & Tap",
    "tap_point": "Tap Position",
    "tap_center": "Tap Center",
    "press_key": "Press Key",
    "wait_image": "Wait for Image",
    "wait": "Wait",
    "condition": "Condition",
    "repeat": "Repeat",
    "retry": "Retry",
    "run_flow": "Run Flow",
}
TAP_KINDS = ("tap_image", "tap_point")
REPEAT_KINDS = ("repeat", "retry")  # their steps are in `repeat_steps`
MAX_UNDO = 100
MAX_RUN_STEPS = 10000  # the most that a workflow file allows
INPUT_ACTIONS = ("tap", "tap_template", "swipe", "tap_center", "press_key")


@dataclass(frozen=True)
class Snapshot:
    """The editable state of a flow, for Undo and Redo.

    Steps are replaced rather than changed, so copies of the list are enough.
    """

    items: list[VisualStep | LockedStep]
    resolution: tuple[int, int] | None
    timeout: float
    images: dict[str, bytes]
    selected: StepPath
    deleted: frozenset[str]  # see FlowBuilderPage.deleted


@dataclass(frozen=True)
class DeletedButton:
    """What Undo needs to save a Button again."""

    button: Template
    image: bytes
    marker: bool


def to_qimage(image: NDArray[np.uint8]) -> QImage:
    return QImage.fromData(encode_png(image), "PNG")


class FitCropView(CropView):
    """Crop view that fits by default and supports zoom in/out, 100%, and pan.

    It can also show one selected box. Dragging its edges or corners resizes it, and
    dragging inside it moves it while the left button does not draw.
    """

    HANDLE = 6  # how far from an edge, in screen pixels, a drag still resizes
    MIN_BOX = 4  # the smallest side, in image pixels

    clicked = Signal(int, int)
    box_edited = Signal(QRect)
    delete_requested = Signal()
    menu_requested = Signal(int, int, QPoint)  # image position, screen position

    def __init__(self, image: QImage) -> None:
        super().__init__(image)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.setMinimumSize(360, 160)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.fit_mode = True
        self.hand = False
        self.box: QRect | None = None
        self.box_before = QRect()
        self.grip: tuple[int, int, int, int] | None = None
        self.viewport().setMouseTracking(True)

    def show_box(self, box: QRect | None) -> None:
        """Show the handles of the selected box, or none."""
        self.box, self.grip = box, None
        self.viewport().update()

    def _grip_at(self, point: QPoint) -> tuple[int, int, int, int] | None:
        """Which sides (left, top, right, bottom) a drag from a point moves."""
        if self.box is None:
            return None
        area = QRect(
            self.mapFromScene(self.box.x(), self.box.y()),
            self.mapFromScene(
                self.box.x() + self.box.width(), self.box.y() + self.box.height()
            ),
        )
        reach = self.HANDLE
        if not area.adjusted(-reach, -reach, reach, reach).contains(point):
            return None
        # Keep the middle of a small box free, so that it can still be moved.
        across, down = min(reach, area.width() // 4), min(reach, area.height() // 4)
        sides = (
            int(point.x() <= area.left() + across),
            int(point.y() <= area.top() + down),
            int(point.x() >= area.right() - across),
            int(point.y() >= area.bottom() - down),
        )
        if any(sides):
            return sides
        return (1, 1, 1, 1) if self.hand else None

    def _drag_box(self, point: QPoint) -> None:
        start, end = self.mapToScene(self.origin), self.mapToScene(point)
        dx, dy = round(end.x() - start.x()), round(end.y() - start.y())
        before, bounds = self.box_before, self.sceneRect().toRect()
        left, top = before.x(), before.y()
        right, bottom = left + before.width(), top + before.height()
        if all(self.grip):
            dx = min(max(dx, -left), bounds.width() - right)
            dy = min(max(dy, -top), bounds.height() - bottom)
        if self.grip[0]:
            left = max(0, left + dx)
        if self.grip[2]:
            right = min(bounds.width(), right + dx)
        if self.grip[1]:
            top = max(0, top + dy)
        if self.grip[3]:
            bottom = min(bounds.height(), bottom + dy)
        if not all(self.grip):
            if self.grip[0]:
                left = min(left, right - self.MIN_BOX)
            else:
                right = max(right, left + self.MIN_BOX)
            if self.grip[1]:
                top = min(top, bottom - self.MIN_BOX)
            else:
                bottom = max(bottom, top + self.MIN_BOX)
        box = QRect(left, top, right - left, bottom - top)
        if bounds.contains(box):
            self.box = box
            self.viewport().update()

    def drawForeground(self, painter, rect) -> None:
        super().drawForeground(painter, rect)
        if self.box is None:
            return
        corner = self.mapFromScene(
            self.box.x() + self.box.width(), self.box.y() + self.box.height()
        )
        area = QRect(self.mapFromScene(self.box.x(), self.box.y()), corner)
        painter.save()
        painter.resetTransform()
        painter.setPen(QPen(QColor("#ffffff"), 2))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(area)
        painter.setPen(QPen(QColor("#1a1f29"), 1))
        painter.setBrush(QColor("#ffffff"))
        for x in (area.left(), area.center().x(), area.right()):
            for y in (area.top(), area.center().y(), area.bottom()):
                if (x, y) != (area.center().x(), area.center().y()):
                    painter.drawRect(x - 4, y - 4, 8, 8)
        painter.restore()

    def set_hand(self, on: bool) -> None:
        """Let the left button move the image instead of drawing on it."""
        self.hand = on
        self._show_cursor()

    def _show_cursor(self, over: QPoint | None = None) -> None:
        grip = self.grip or (self._grip_at(over) if over is not None else None)
        if grip is not None:
            left, top, right, bottom = grip
            if all(grip):
                shape = Qt.CursorShape.SizeAllCursor
            elif (left and top) or (right and bottom):
                shape = Qt.CursorShape.SizeFDiagCursor
            elif (right and top) or (left and bottom):
                shape = Qt.CursorShape.SizeBDiagCursor
            elif left or right:
                shape = Qt.CursorShape.SizeHorCursor
            else:
                shape = Qt.CursorShape.SizeVerCursor
        elif self.panning:
            shape = Qt.CursorShape.ClosedHandCursor
        elif self.hand:
            shape = Qt.CursorShape.OpenHandCursor
        else:
            shape = Qt.CursorShape.CrossCursor
        self.viewport().setCursor(shape)

    def _fit(self) -> None:
        self.fitInView(self.sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)

    def fit(self) -> None:
        self.fit_mode = True
        self._fit()

    def reset_zoom(self) -> None:
        self.fit_mode = False
        self.resetTransform()

    def zoom_by(self, factor: float) -> None:
        self.fit_mode = False
        current = self.transform().m11()
        target = min(8.0, max(0.2, current * factor))
        if current > 0:
            step = target / current
            self.scale(step, step)

    def mousePressEvent(self, event) -> None:
        point = event.position().toPoint()
        grip = self._grip_at(point)
        if grip is not None and event.button() == Qt.MouseButton.LeftButton:
            self.origin, self.grip, self.box_before = point, grip, self.box
        elif self.hand and event.button() == Qt.MouseButton.LeftButton:
            self.origin = self.last = event.position().toPoint()
            self.panning = True
        else:
            super().mousePressEvent(event)
        self._show_cursor()

    def mouseMoveEvent(self, event) -> None:
        point = event.position().toPoint()
        if self.grip is not None:
            self._drag_box(point)
            return
        super().mouseMoveEvent(event)
        if not self.dragging:
            self._show_cursor(point)

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self.delete_requested.emit()
            return
        super().keyPressEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if self.grip is not None and event.button() == Qt.MouseButton.LeftButton:
            self.grip = None
            if self.box != self.box_before:
                self.box_edited.emit(self.box)
            else:
                position = self.mapToScene(self.origin)
                self.clicked.emit(int(position.x()), int(position.y()))
            self._show_cursor(event.position().toPoint())
            return
        self._release(event)
        self._show_cursor()

    def _release(self, event) -> None:
        point = event.position().toPoint()
        moved = (point - self.origin).manhattanLength()
        if (
            self.panning
            and not self.dragging
            and event.button() == Qt.MouseButton.LeftButton
        ):
            self.panning = False
            if moved < QApplication.startDragDistance():
                position = self.mapToScene(point)
                self.clicked.emit(int(position.x()), int(position.y()))
            return
        if self.dragging and moved < QApplication.startDragDistance():
            self.dragging = False
            self.band.hide()
            position = self.mapToScene(point)
            self.clicked.emit(int(position.x()), int(position.y()))
            return
        super().mouseReleaseEvent(event)

    def contextMenuEvent(self, event) -> None:
        position = self.mapToScene(event.pos())
        self.menu_requested.emit(
            int(position.x()), int(position.y()), event.globalPos()
        )
        event.accept()

    def wheelEvent(self, event) -> None:
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            delta = event.angleDelta().y()
            if delta > 0:
                self.zoom_by(1.25)
            elif delta < 0:
                self.zoom_by(0.8)
            event.accept()
            return
        super().wheelEvent(event)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self.fit_mode:
            self._fit()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self.fit_mode:
            self._fit()


class FlowBuilderPage(QWidget):
    running_changed = Signal(bool)
    activity_changed = Signal(str, str)
    step_progress = Signal(object)  # StepProgress
    elapsed_changed = Signal(str)
    idle = Signal()

    def __init__(
        self,
        devices,
        workflows: WorkflowStore | None = None,
        templates: TemplateStore | None = None,
        *,
        settings_path: Path | None = None,
        adapter_factory=None,
        preferences=None,
        diagnostics_directory: Path | None = None,
        confirm_live: Callable[[str], bool] | None = None,
        is_other_busy: Callable[[], bool] | None = None,
    ) -> None:
        super().__init__()
        self.setWindowTitle("Build Flow")
        data = Path.cwd() / ".slime-automation"
        self.devices = devices
        self.workflows = workflows or WorkflowStore(
            data / "workflows", Path.cwd() / "workflows"
        )
        self.templates = templates or TemplateStore(data / "templates")
        self.library = ButtonLibrary(
            ScreenStore(self.templates.directory.parent / "screens"),
            self.templates,
            self.workflows,
        )
        self.settings_path = settings_path or data / "preferences.json"
        self.temp_directory = self.templates.directory.parent / "tmp"
        self.adapter_factory = adapter_factory
        self.preferences = preferences or (lambda: (0.25, True))
        self.diagnostics_directory = diagnostics_directory or data / "diagnostics"
        self.confirm_live = confirm_live or self._ask_live
        self.confirm_discard: Callable[[], bool] = self._ask_discard
        self.confirm_delete: Callable[[str], bool] = self._ask_delete
        self.confirm_change: Callable[[str], bool] = self._ask_change
        self.ask_text: Callable[..., str | None] = self._ask_text
        self.choose_screen: Callable[[list[Screen]], Screen | None] = self._ask_screen
        self.ask_size: Callable[[tuple[int, int]], tuple[int, int] | None] = (
            self._ask_size
        )
        self.is_other_busy = is_other_busy or (lambda: False)
        self.draft: FlowDraft | None = None
        self.entry_path: Path | None = None
        self.expected: bytes | None = None
        self.pending_images: dict[str, bytes] = {}
        self.image: NDArray[np.uint8] | None = None
        self.boxes: dict[str, Rect] = {}
        self.box_items: dict[str, object] = {}
        self.screen: Screen | None = None
        self.new_image = False  # True until the image is loaded from a saved Screen
        self.screen_buttons: list[Template] = []
        self.current_button: Template | None = None
        self.unused_button: Template | None = None  # chosen before adding its step
        self.redrawing: Template | None = None
        # Areas of the selected step on this image: drawn now, or found again.
        self.areas: dict[str, Rect] = {}
        self.selected_area = ""  # the role of the area with handles
        self._found_areas: dict[str, tuple[bytes, object, Rect | None]] = {}
        # Images that the unsaved flow no longer has. The files of Buttons that the
        # saved version still needs are deleted when the flow is saved.
        self.deleted: set[str] = set()
        self.trash: dict[str, DeletedButton] = {}
        self._shown_deleted: set[str] = set()
        self._read_images: dict[str, Template] | None = None  # see _reading_once
        self._loading = False  # True while the settings show another step
        self.undo_stack: list[Snapshot] = []
        self.redo_stack: list[Snapshot] = []
        self._undo_key = ""  # the setting that the last change belongs to
        self.dirty = False
        self.adb_worker: AdbWorker | None = None
        self.view: CropView | None = None
        self.run_worker: FlowRunWorker | None = None
        self.run_label = ""
        self.last_outcome = ""
        self.started = time.monotonic()
        self.confirmed_serials: set[str] = set()
        self.diagnostic_record: DiagnosticRecord | None = None
        self._build()
        self._build_run_bar()
        self._show_pane_content()
        self._show_undo()
        self.refresh()
        self._refresh_screens()
        self._show_step()
        saved = read_target_resolution(self.settings_path)
        self.set_target_resolution(saved)

    # ----- layout -------------------------------------------------------------

    def _card(self, layout_type=QVBoxLayout) -> tuple[QFrame, QBoxLayout]:
        card = QFrame()
        card.setObjectName("card")
        inner = layout_type(card)
        inner.setContentsMargins(14, 12, 14, 12)
        inner.setSpacing(8)
        return card, inner

    @staticmethod
    def _wait_field() -> QDoubleSpinBox:
        """A time to look for an image, where 0 looks at the screen once."""
        field = QDoubleSpinBox()
        field.setLocale(QLocale.c())
        field.setRange(0, 3600)
        field.setDecimals(1)
        field.setSuffix(" s")
        field.setSpecialValueText("Check once")
        return field

    @staticmethod
    def _section(text: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName("sectionTitle")
        return label

    def _menu_button(self, text: str, *actions) -> QPushButton:
        button = QPushButton(text)
        menu = QMenu(button)
        for label, slot in actions:
            menu.addAction(label).triggered.connect(lambda _checked=False, s=slot: s())
        button.setMenu(menu)
        return button

    def _more_button(self, tip: str, *actions) -> QPushButton:
        button = self._menu_button("⋯", *actions)
        button.setObjectName("moreButton")
        button.setToolTip(tip)
        button.setAccessibleName(tip)
        return button

    def _settings_dialog(self, title: str) -> tuple[QDialog, QVBoxLayout]:
        """A small dialog for settings that are rarely changed."""
        dialog = QDialog(self)
        dialog.setWindowTitle(title)
        dialog.setMinimumWidth(340)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(12)
        layout.addWidget(self._section(title))
        return dialog, layout

    def _add_step_button(self) -> QPushButton:
        button = QPushButton("+ Step")
        button.setToolTip("Add a step after the selected one")
        menu = self._kinds_menu(button, lambda kind: self.add_step(kind))
        menu.addSeparator()
        menu.addAction("From another flow…").triggered.connect(
            lambda _checked=False: self._ask_copies()
        )
        button.setMenu(menu)
        return button

    @staticmethod
    def _kinds_menu(parent: QWidget, add: Callable[[str], None]) -> QMenu:
        menu = QMenu(parent)
        for kind, title in ACTIONS.items():
            # A single "&" would mark a shortcut letter instead of being shown.
            menu.addAction(title.replace("&", "&&")).triggered.connect(
                lambda _checked=False, k=kind: add(k)
            )
        return menu

    @staticmethod
    def _empty_state(title: str, text: str, *buttons: QPushButton) -> QWidget:
        """What a pane shows while it has nothing to edit, and how to start."""
        box = QWidget()
        box.setObjectName("emptyState")
        layout = QVBoxLayout(box)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)
        layout.addStretch()
        for name, content in (("emptyTitle", title), ("hint", text)):
            label = QLabel(content)
            label.setObjectName(name)
            label.setWordWrap(True)
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            label.setTextFormat(Qt.TextFormat.PlainText)
            layout.addWidget(label)
        row = QHBoxLayout()
        row.addStretch()
        for button in buttons:
            row.addWidget(button)
        row.addStretch()
        layout.addLayout(row)
        layout.addStretch()
        return box

    def _build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        outer.addWidget(scroll)
        content = QWidget()
        content.setObjectName("builderWorkspace")
        content.setMinimumWidth(900)
        scroll.setWidget(content)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        header_card, header = self._card(QHBoxLayout)
        header_card.setObjectName("builderToolbar")
        title = QLabel("Build Flow")
        title.setObjectName("sectionTitle")
        header.addWidget(title)
        header.addSpacing(12)
        self.flow_select = FlowPicker()
        self.flow_select.chosen.connect(self._flow_chosen)
        self.new_button = QPushButton("New flow")
        self.new_button.clicked.connect(self._ask_new_flow)
        self.flow_menu_button = self._more_button(
            "Flow settings and actions",
            ("Flow settings…", self._edit_flow_settings),
            ("Redo", self.redo),
            ("Rename…", self._rename_flow),
            ("Duplicate…", self._ask_duplicate_flow),
            ("Combine flows…", self._ask_combine_flows),
            ("Delete", self._delete_flow),
            ("Import…", self._ask_import),
            ("Export…", self._ask_export),
            ("Edit JSON…", self._edit_json),
        )
        self.save_button = QPushButton("Save flow")
        self.save_button.setObjectName("primaryButton")
        self.save_button.clicked.connect(self.save)
        self.flow_timeout = QDoubleSpinBox()
        self.flow_timeout.setLocale(QLocale.c())
        self.flow_timeout.setRange(1, MAX_RUN_SECONDS)
        self.flow_timeout.setDecimals(0)
        self.flow_timeout.setValue(600)
        self.flow_timeout.setSuffix(" s")
        self.flow_timeout.setMinimumWidth(96)
        self.flow_timeout.valueChanged.connect(self._timeout_changed)
        self.flow_settings, flow_settings = self._settings_dialog("Flow settings")
        limit = QFormLayout()
        limit.addRow("Time limit", self.flow_timeout)
        flow_settings.addLayout(limit)
        limit_hint = QLabel(
            "A run stops with an error when it takes longer than this. "
            "3600 s is 1 hour, and the most is 86400 s (24 hours)."
        )
        limit_hint.setObjectName("hint")
        limit_hint.setWordWrap(True)
        flow_settings.addWidget(limit_hint)
        done = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        done.rejected.connect(self.flow_settings.reject)
        flow_settings.addWidget(done)
        self.flow_select.setAccessibleName("Saved flow to edit")
        header.addWidget(self.flow_select, 1)
        header.addWidget(self.new_button)
        header.addWidget(self.flow_menu_button)
        self.undo_button = QPushButton("Undo")
        self.undo_button.setToolTip("Undo the last change to the steps (Ctrl+Z)")
        self.undo_button.clicked.connect(self.undo)
        header.addWidget(self.undo_button)
        for keys, slot in (
            (QKeySequence.StandardKey.Undo, self.undo),
            (QKeySequence.StandardKey.Redo, self.redo),
        ):
            action = QAction(self)
            action.setShortcuts(keys)
            action.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            action.triggered.connect(slot)
            self.addAction(action)
        header.addWidget(self.save_button)
        layout.addWidget(header_card)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)
        layout.addWidget(splitter, 1)

        left_card, left = self._card()
        left_card.setObjectName("builderPane")
        left_card.setMinimumWidth(230)
        steps_header = QHBoxLayout()
        steps_header.addWidget(self._section("Steps"))
        steps_header.addStretch()
        self.add_button = self._add_step_button()
        steps_header.addWidget(self.add_button)
        left.addLayout(steps_header)
        self.step_list = StepList()
        self.step_list.currentItemChanged.connect(self._step_selected)
        self.step_list.itemDoubleClicked.connect(self._row_double_clicked)
        self.step_list.step_moved.connect(self._step_dragged)
        left.addWidget(self.step_list, 1)
        self._build_step_actions()
        self.steps_hint = QLabel("Drag to reorder. Right-click a step for more.")
        self.steps_hint.setObjectName("hint")
        self.steps_hint.setWordWrap(True)
        left.addWidget(self.steps_hint)
        self.empty_new_button = QPushButton("New flow")
        self.empty_new_button.clicked.connect(self._ask_new_flow)
        self.no_flow_box = self._empty_state(
            "No flow is open",
            "Create a flow, or choose a saved one at the top.",
            self.empty_new_button,
        )
        self.no_steps_box = self._empty_state(
            "No steps yet",
            "Add a step, then click a Button on the image or draw one.",
            self._add_step_button(),
        )
        left.addWidget(self.no_flow_box, 1)
        left.addWidget(self.no_steps_box, 1)
        splitter.addWidget(left_card)

        image_card, image_box = self._card()
        image_card.setObjectName("builderCanvas")
        image_card.setMinimumWidth(385)
        screens = QHBoxLayout()
        self.screen_select = QComboBox()
        self.screen_select.setAccessibleName("Screen")
        self.screen_select.setMinimumContentsLength(10)
        self.screen_select.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.screen_select.activated.connect(
            lambda index: self.select_screen(self.screen_select.itemData(index))
        )
        self.screen_menu_button = self._more_button(
            "Screen actions",
            ("Show at 100%", self._zoom_100),
            ("Rename…", self._rename_screen),
            ("Replace saved image with this one…", self._replace_screen_image),
            ("Delete", self._delete_screen),
        )
        screens.addWidget(self.screen_select, 1)
        self.open_button = QPushButton("Open…")
        self.open_button.clicked.connect(self._open_image)
        self.capture_button = QPushButton("Capture")
        self.capture_button.setToolTip("Capture the screen of the selected device")
        self.capture_button.clicked.connect(self._capture)
        for button in (self.open_button, self.capture_button, self.screen_menu_button):
            screens.addWidget(button)
        image_box.addLayout(screens)
        self.target_width = QSpinBox()
        self.target_height = QSpinBox()
        for spin in (self.target_width, self.target_height):
            spin.setLocale(QLocale.c())
            spin.setRange(0, 10000)
            spin.setSpecialValueText("—")
            spin.setMinimumWidth(80)
            spin.valueChanged.connect(self._show_size)
        self.device_size_button = QPushButton("Use device size")
        self.device_size_button.clicked.connect(self._fetch_device_size)
        self.size_dialog, size_box = self._settings_dialog("Device size")
        size_hint = QLabel("Images that you open are scaled to this size.")
        size_hint.setObjectName("hint")
        size_hint.setWordWrap(True)
        size_box.addWidget(size_hint)
        size_row = QHBoxLayout()
        size_row.addWidget(self.target_width)
        size_row.addWidget(QLabel("×"))
        size_row.addWidget(self.target_height)
        size_row.addWidget(self.device_size_button)
        size_row.addStretch()
        size_box.addLayout(size_row)
        size_buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        size_buttons.accepted.connect(self.size_dialog.accept)
        size_buttons.rejected.connect(self.size_dialog.reject)
        size_box.addWidget(size_buttons)
        self.canvas_tools = QWidget()
        self.canvas_tools.setObjectName("cardSection")
        draw_row = QHBoxLayout(self.canvas_tools)
        draw_row.setContentsMargins(0, 0, 0, 0)
        draw_row.setSpacing(4)
        self.draw_role = NEW_BUTTON
        self.select_tool = QPushButton("Select")
        self.select_tool.setToolTip(
            "Click a Button to select it, then drag it or its edges to change it. "
            "Drag anywhere else to move the image. The middle mouse button always moves it."
        )
        self.draw_tool = QPushButton("Draw target")
        self.draw_tool.setToolTip("Drag over a button in the image to save it.")
        self.tools = QButtonGroup(self)
        for button in (self.select_tool, self.draw_tool):
            button.setObjectName("toolButton")
            button.setCheckable(True)
            self.tools.addButton(button)
            draw_row.addWidget(button)
        self.draw_tool.setChecked(True)
        self.select_tool.toggled.connect(self._select_tool_toggled)
        draw_row.addStretch()
        self.zoom_out_button = QPushButton("−")
        self.zoom_out_button.setToolTip("Zoom out")
        self.zoom_out_button.setFixedWidth(34)
        self.zoom_out_button.clicked.connect(lambda: self._zoom(0.8))
        self.zoom_in_button = QPushButton("+")
        self.zoom_in_button.setToolTip("Zoom in")
        self.zoom_in_button.setFixedWidth(34)
        self.zoom_in_button.clicked.connect(lambda: self._zoom(1.25))
        self.zoom_fit_button = QPushButton("Fit")
        self.zoom_fit_button.setFixedWidth(44)
        self.zoom_fit_button.clicked.connect(self._zoom_fit)
        for button in (
            self.zoom_out_button,
            self.zoom_in_button,
            self.zoom_fit_button,
        ):
            button.setObjectName("zoomButton")
            button.setAccessibleName(button.toolTip() or button.text())
            draw_row.addWidget(button)
        image_box.addWidget(self.canvas_tools)
        self.image_area = QVBoxLayout()
        self.empty_open_button = QPushButton("Open image…")
        self.empty_open_button.clicked.connect(self._open_image)
        self.empty_capture_button = QPushButton("Capture device")
        self.empty_capture_button.clicked.connect(self._capture)
        self.image_placeholder = self._empty_state(
            "No image yet",
            "Open a screenshot, capture the device screen, or select a saved Screen.",
            self.empty_open_button,
            self.empty_capture_button,
        )
        self.image_placeholder.setObjectName("builderEmptyScreen")
        self.image_placeholder.setMinimumHeight(175)
        self.image_area.addWidget(self.image_placeholder)
        image_box.addLayout(self.image_area, 1)
        button_row = QHBoxLayout()
        self.size_button = QPushButton()
        self.size_button.setObjectName("sizeButton")
        self.size_button.setToolTip("Change the device size")
        self.size_button.clicked.connect(self._change_size)
        self._show_size()
        self.pick_label = QLabel("")
        self.pick_label.setObjectName("hint")
        self.pick_label.setWordWrap(True)
        self.button_menu_button = self._menu_button(
            "Edit",
            ("Use in this step", self._use_selected),
            ("Rename…", self._rename_button),
            ("Redraw area", self._start_redraw),
            ("Use as this Screen's marker", self._use_as_marker),
            ("Delete", self._delete_selected),
        )
        self.use_button = QPushButton("Use in this step")
        self.use_button.setToolTip("Make the selected Button the target of this step")
        self.use_button.clicked.connect(self._use_selected)
        button_row.addWidget(self.size_button)
        button_row.addWidget(self.pick_label, 1)
        button_row.addStretch()
        button_row.addWidget(self.use_button)
        button_row.addWidget(self.button_menu_button)
        image_box.addLayout(button_row)
        self._show_image_controls()
        splitter.addWidget(image_card)

        settings_card, settings = self._card()
        settings_card.setObjectName("builderPane")
        settings.addWidget(self._section("Step settings"))
        self.step_name = QLineEdit()
        self.step_name.setPlaceholderText("Optional step name (e.g. Open Daily)")
        self.step_name.setMaxLength(120)
        self.action = QComboBox()
        self.action.setAccessibleName("Action")
        for kind, title in ACTIONS.items():
            self.action.addItem(title, kind)
        self.target_select = QComboBox()
        self.target_select.setAccessibleName("Target Button")
        self.target_select.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.target_select.activated.connect(self._target_chosen)
        self.wait_seconds = QDoubleSpinBox()
        self.wait_seconds.setLocale(QLocale.c())
        self.wait_seconds.setRange(0.1, 3600)
        self.wait_seconds.setValue(1.0)
        self.wait_seconds.setSuffix(" s")
        self.key_choice = QComboBox()
        self.key_choice.setAccessibleName("Key to press")
        for key, title in KEYS.items():
            self.key_choice.addItem(title, key)
        self.no_check_hint = QLabel(
            "This does not check the screen first. On another screen it can press "
            "something else, so put Wait for Image before it."
        )
        self.no_check_hint.setObjectName("hint")
        self.no_check_hint.setWordWrap(True)
        self.check_other = QCheckBox("Extra screen check")
        self.check_other.setToolTip("Check a different area before tapping")
        self.has_next = QCheckBox("Wait for next screen")
        self.condition_box = QWidget()
        self.condition_box.setObjectName("cardSection")
        cond_layout = QVBoxLayout(self.condition_box)
        cond_layout.setContentsMargins(0, 0, 0, 0)
        cond_layout.setSpacing(8)
        self.edit_then_button = QPushButton("Then: 0 step(s) · Edit")
        self.edit_then_button.clicked.connect(lambda: self._edit_branch("then_steps"))
        self.edit_else_button = QPushButton("Else: 0 step(s) · Edit")
        self.edit_else_button.clicked.connect(lambda: self._edit_branch("else_steps"))
        self.condition_wait = self._wait_field()
        condition_wait_label = QLabel("Wait up to")
        condition_wait_label.setBuddy(self.condition_wait)
        condition_wait_hint = QLabel(
            "Then starts as soon as the image appears. Else starts after this time."
        )
        condition_wait_hint.setObjectName("hint")
        condition_wait_hint.setWordWrap(True)
        for widget in (condition_wait_label, self.condition_wait, condition_wait_hint):
            cond_layout.addWidget(widget)
        cond_layout.addWidget(self.edit_then_button)
        cond_layout.addWidget(self.edit_else_button)
        self.condition_box.hide()
        self.flow_choice = QComboBox()
        self.flow_choice.setAccessibleName("Flow to run")
        self.flow_choice.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.repeat_box = QWidget()
        self.repeat_box.setObjectName("cardSection")
        repeat_layout = QVBoxLayout(self.repeat_box)
        repeat_layout.setContentsMargins(0, 0, 0, 0)
        repeat_layout.setSpacing(8)
        self.count_label = QLabel("Number of times")
        self.repeat_count = QSpinBox()
        self.repeat_count.setLocale(QLocale.c())
        self.repeat_count.setRange(1, 100)
        self.repeat_count.setValue(2)
        self.count_label.setBuddy(self.repeat_count)
        self.retry_wait = self._wait_field()
        self.retry_failure = QComboBox()
        self.retry_failure.addItem("Stop the run", False)
        self.retry_failure.addItem("Continue", True)
        self.retry_failure.setItemData(
            1, "Go on with the step after this one", Qt.ItemDataRole.ToolTipRole
        )
        wait_label = QLabel("Wait up to")
        wait_label.setBuddy(self.retry_wait)
        failure_label = QLabel("If it never appears")
        failure_label.setBuddy(self.retry_failure)
        retry_hint = QLabel(
            "The steps run again until the image appears. A step inside that does not "
            "find its image only ends that try."
        )
        retry_hint.setObjectName("hint")
        retry_hint.setWordWrap(True)
        self.retry_fields = (
            wait_label,
            self.retry_wait,
            failure_label,
            self.retry_failure,
            retry_hint,
        )
        self.repeat_button = QPushButton("Steps: 0 step(s) · Edit")
        self.repeat_button.clicked.connect(lambda: self._edit_branch("repeat_steps"))
        for widget in (
            self.count_label,
            self.repeat_count,
            *self.retry_fields,
            self.repeat_button,
        ):
            repeat_layout.addWidget(widget)
        self.step_timeout = QDoubleSpinBox()
        self.step_timeout.setLocale(QLocale.c())
        self.step_timeout.setRange(0.5, 3600)
        self.step_timeout.setValue(DEFAULT_WAIT)
        self.step_timeout.setSuffix(" s")
        self.threshold = QDoubleSpinBox()
        self.threshold.setLocale(QLocale.c())
        self.threshold.setRange(0.8, 1.0)
        self.threshold.setSingleStep(0.01)
        self.threshold.setValue(0.8)
        self.tap_wait = self._wait_field()
        for spin in (self.tap_wait, self.step_timeout, self.threshold):
            spin.setMinimumWidth(110)
        self.problem_label = QLabel()
        self.problem_label.setObjectName("stepProblem")
        self.problem_label.setWordWrap(True)
        settings.addWidget(self.problem_label)
        self.inside_label = QLabel()
        self.inside_label.setObjectName("hint")
        self.inside_label.setWordWrap(True)
        settings.addWidget(self.inside_label)
        name_label = QLabel("Step name")
        name_label.setBuddy(self.step_name)
        settings.addWidget(name_label)
        settings.addWidget(self.step_name)
        self.target_label = QLabel("Target")
        self.wait_label = QLabel("Wait time")
        self.flow_label = QLabel("Flow")
        self.key_label = QLabel("Key")
        for label, field in (
            (QLabel("Action"), self.action),
            (self.target_label, self.target_select),
            (self.wait_label, self.wait_seconds),
            (self.flow_label, self.flow_choice),
            (self.key_label, self.key_choice),
        ):
            label.setBuddy(field)
            settings.addWidget(label)
            settings.addWidget(field)
        settings.addWidget(self.no_check_hint)
        self.nested_tap_hint = QLabel(
            "This tap looks at the screen once. If the screen needs time to load, "
            "set Wait up to in Advanced settings."
        )
        self.nested_tap_hint.setObjectName("hint")
        self.nested_tap_hint.setWordWrap(True)
        settings.addWidget(self.nested_tap_hint)
        settings.addWidget(self.condition_box)
        settings.addWidget(self.repeat_box)
        self.advanced_button = QToolButton()
        self.advanced_button.setObjectName("disclosure")
        self.advanced_button.setText("Advanced settings")
        self.advanced_button.setCheckable(True)
        self.advanced_button.setToolButtonStyle(
            Qt.ToolButtonStyle.ToolButtonTextBesideIcon
        )
        self.advanced_button.setArrowType(Qt.ArrowType.RightArrow)
        self.advanced_button.toggled.connect(self._show_advanced)
        settings.addWidget(self.advanced_button)
        self.advanced_summary = QLabel()
        self.advanced_summary.setObjectName("hint")
        self.advanced_summary.setWordWrap(True)
        settings.addWidget(self.advanced_summary)
        self.advanced_box = QWidget()
        self.advanced_box.setObjectName("cardSection")
        advanced = QVBoxLayout(self.advanced_box)
        advanced.setContentsMargins(0, 0, 0, 0)
        advanced.setSpacing(8)
        self.role_buttons: dict[str, QPushButton] = {}
        self.own_area_label = QLabel("Area for this step only")
        for role, field, tip in (
            ("check", self.check_other, "the screen check"),
            ("next", self.has_next, "the next screen"),
            (ROLE_TARGET, self.own_area_label, "this step only"),
        ):
            button = QPushButton("Draw")
            button.setObjectName("toolButton")
            button.setCheckable(True)
            button.setToolTip(f"Drag an area for {tip}, or click a saved Button.")
            button.setAccessibleName(f"Draw the area for {tip}")
            button.clicked.connect(
                lambda on, r=role: self.set_draw_role(r if on else NEW_BUTTON)
            )
            self.role_buttons[role] = button
            row = QHBoxLayout()
            row.setSpacing(6)
            row.addWidget(field, 1)
            row.addWidget(button)
            advanced.addLayout(row)
        limits = QGridLayout()
        limits.setHorizontalSpacing(12)
        limits.setVerticalSpacing(8)
        self.tap_wait_label = QLabel("Wait up to")
        self.step_timeout_label = QLabel("Wait up to")
        self.threshold_label = QLabel("Threshold")
        for line, (label, field) in enumerate(
            (
                (self.tap_wait_label, self.tap_wait),
                (self.step_timeout_label, self.step_timeout),
                (self.threshold_label, self.threshold),
            )
        ):
            label.setBuddy(field)
            limits.addWidget(label, line, 0)
            limits.addWidget(field, line, 1)
        advanced.addLayout(limits)
        self.advanced_box.hide()
        settings.addWidget(self.advanced_box)
        self._connect_settings()

        self.step_preview_box = QWidget()
        self.step_preview_box.setObjectName("cardSection")
        preview_outer = QVBoxLayout(self.step_preview_box)
        preview_outer.setContentsMargins(0, 4, 0, 0)
        preview_outer.setSpacing(6)
        preview_hint = QLabel(
            "Images of this step"
        )
        preview_hint.setObjectName("hint")
        preview_hint.setWordWrap(True)
        preview_outer.addWidget(preview_hint)
        preview_row = QHBoxLayout()
        preview_row.setSpacing(6)
        self.step_preview_labels: dict[str, QLabel] = {}
        self.step_preview_cards: dict[str, QWidget] = {}
        for role, label_text in ROLE_LABELS.items():
            tile = QWidget()
            tile.setObjectName("cardSection")
            tile_layout = QVBoxLayout(tile)
            tile_layout.setContentsMargins(0, 0, 0, 0)
            tile_layout.setSpacing(2)
            caption = QLabel(label_text)
            caption.setObjectName("hint")
            caption.setWordWrap(True)
            caption.setFixedWidth(66)
            thumb = QLabel()
            thumb.setObjectName("stepPreviewThumb")
            thumb.setFixedSize(66, 42)
            thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
            tile_layout.addWidget(caption)
            tile_layout.addWidget(thumb)
            tile.hide()
            self.step_preview_labels[role] = thumb
            self.step_preview_cards[role] = tile
            preview_row.addWidget(tile, alignment=Qt.AlignmentFlag.AlignBottom)
        preview_row.addStretch()
        preview_outer.addLayout(preview_row)
        self.step_preview_box.hide()
        settings.addWidget(self.step_preview_box)
        self.form_button = QPushButton("Edit in a form…")
        self.form_button.setToolTip("Every field of this step, such as retries.")
        self.form_button.clicked.connect(self._edit_nested)
        settings.addWidget(self.form_button)

        settings.addStretch(1)
        self.inspector = QScrollArea()
        self.inspector.setWidgetResizable(True)
        self.inspector.setWidget(settings_card)
        settings_pane, pane = self._card()
        settings_pane.setObjectName("builderPane")
        settings_pane.setMinimumWidth(245)
        pane.setContentsMargins(0, 0, 0, 0)
        pane.addWidget(self.inspector, 1)
        self.nested_edit_button = QPushButton("Edit…")
        self.nested_edit_button.clicked.connect(self._edit_nested)
        self.nested_add_button = QPushButton("+ Step")
        self.nested_add_button.setMenu(
            self._kinds_menu(self.nested_add_button, lambda kind: self.add_step(kind))
        )
        self.no_settings_box = self._empty_state(
            "No step is selected",
            "Select a step to change it.",
            self.nested_edit_button,
            self.nested_add_button,
        )
        pane.addWidget(self.no_settings_box, 1)
        splitter.addWidget(settings_pane)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setStretchFactor(2, 0)
        splitter.setSizes([250, 630, 265])

        run_card, self.run_bar = self._card(QHBoxLayout)
        run_card.setObjectName("builderToolbar")
        layout.addWidget(run_card)
        self.status = QLabel("Create a new flow or select one to edit.")
        self.status.setObjectName("status")
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        self.edit_controls = [
            self.flow_select,
            self.new_button,
            self.flow_menu_button,
            self.save_button,
            self.flow_timeout,
            self.step_list,
            self.add_button,
            self.key_choice,
            self.wait_seconds,
            self.screen_select,
            self.screen_menu_button,
            self.button_menu_button,
            self.open_button,
            self.capture_button,
            self.target_width,
            self.target_height,
            self.device_size_button,
            self.size_button,
            self.empty_new_button,
            self.empty_open_button,
            self.empty_capture_button,
            *self.role_buttons.values(),
            self.step_name,
            self.action,
            self.target_select,
            self.edit_then_button,
            self.edit_else_button,
            self.flow_choice,
            self.repeat_count,
            self.retry_wait,
            self.retry_failure,
            self.condition_wait,
            self.tap_wait,
            self.repeat_button,
            self.nested_edit_button,
            self.nested_add_button,
            self.form_button,
            self.check_other,
            self.has_next,
            self.step_timeout,
            self.threshold,
        ]

    def _build_step_actions(self) -> None:
        """Step commands: the right-click menu of the list and its shortcuts."""
        self.duplicate_action = QAction("Duplicate", self)
        self.duplicate_action.setShortcut("Ctrl+D")
        self.duplicate_action.triggered.connect(self.duplicate_step)
        self.up_action = QAction("Move up", self)
        self.up_action.setShortcut("Alt+Up")
        self.up_action.triggered.connect(lambda: self._move_selected(-1))
        self.down_action = QAction("Move down", self)
        self.down_action.setShortcut("Alt+Down")
        self.down_action.triggered.connect(lambda: self._move_selected(1))
        self.delete_action = QAction("Delete", self)
        self.delete_action.setShortcuts(
            [QKeySequence(Qt.Key.Key_Delete), QKeySequence(Qt.Key.Key_Backspace)]
        )
        self.delete_action.triggered.connect(self._confirm_delete_step)
        self.enable_action = QAction("Disable", self)
        self.enable_action.setShortcut("Ctrl+E")
        self.enable_action.triggered.connect(self.toggle_step)
        self.insert_actions = []
        for title, offset in (("Insert before", 0), ("Insert after", 1)):
            action = QAction(title, self)
            action.setMenu(
                self._kinds_menu(
                    self,
                    lambda kind, o=offset: self._insert_step(kind, o),
                )
            )
            self.insert_actions.append(action)
        self.step_actions = (
            *self.insert_actions,
            self.duplicate_action,
            self.enable_action,
            self.up_action,
            self.down_action,
            self.delete_action,
        )
        for action in self.step_actions:
            action.setShortcutContext(Qt.ShortcutContext.WidgetShortcut)
            action.setShortcutVisibleInContextMenu(True)
            self.step_list.addAction(action)
        self.step_list.setContextMenuPolicy(Qt.ContextMenuPolicy.ActionsContextMenu)
        self.step_list.currentItemChanged.connect(self._update_step_actions)

    def _update_step_actions(self, *_args) -> None:
        path = self.step_list.path()
        # A heading such as Then is not a step.
        is_step = bool(path) and isinstance(path[-1], int)
        for action in (
            *self.insert_actions,
            self.duplicate_action,
            self.enable_action,
            self.delete_action,
        ):
            action.setEnabled(is_step)
        count = 0
        if is_step:
            count = (
                self.step_list.count() if len(path) == 1 else len(self._branch(path))
            )
            enabled = self._is_enabled(path)
            self.enable_action.setText("Disable" if enabled else "Enable")
        self.up_action.setEnabled(is_step and path[-1] > 0)
        self.down_action.setEnabled(is_step and path[-1] < count - 1)

    def _show_pane_content(self) -> None:
        """Show the steps and their settings, or how to start without them."""
        has_flow = self.draft is not None
        has_steps = has_flow and bool(self.draft.items)
        self.no_flow_box.setVisible(not has_flow)
        self.no_steps_box.setVisible(has_flow and not has_steps)
        self.step_list.setVisible(has_steps)
        self.steps_hint.setVisible(has_steps)
        self.add_button.setVisible(has_steps)
        self._update_step_actions()

    def _show_image_controls(self) -> None:
        """Hide the image tools until there is an image to use them on."""
        has_image = self.view is not None
        self.image_placeholder.setVisible(not has_image)
        self.canvas_tools.setVisible(has_image)
        self.pick_label.setVisible(has_image)
        for button in (self.open_button, self.capture_button, self.screen_menu_button):
            button.setVisible(has_image)
        self._show_button_menu()

    def _show_button_menu(self) -> None:
        button = self._selected_button()
        self.button_menu_button.setVisible(
            button is not None or bool(self.selected_area)
        )
        step = self._selected_step()
        can_use = (
            button is not None
            and step is not None
            and step.kind in IMAGE_KINDS
            and self.run_worker is None
        )
        if can_use:
            target = self._step_buttons(step, self._step_images()).get(ROLE_TARGET)
            can_use = target is None or target.ref != button.ref
        self.use_button.setVisible(can_use)
        use, rename, _, marker, _ = self.button_menu_button.menu().actions()
        use.setEnabled(can_use)
        rename.setEnabled(button is not None)
        marker.setEnabled(button is not None)

    def _selected_button(self) -> Template | None:
        """The Button that the Edit menu, the handles, and Delete work on."""
        return None if self.selected_area else self.current_button

    def _show_selection(self) -> None:
        """Put the handles on the selected area or Button, unless one is being drawn."""
        self._show_button_menu()
        if self.view is None:
            return
        rect = self.areas.get(self.selected_area)
        button = self._selected_button()
        if button is not None and any(
            other.id == button.id for other in self.screen_buttons
        ):
            rect = button.rect
        busy = (
            self.run_worker is not None
            or self.redrawing is not None
            or self.draw_role != NEW_BUTTON
        )
        self.view.show_box(None if rect is None or busy else QRect(*rect))

    # ----- flows ----------------------------------------------------------------

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self.busy:
            self.refresh()

    def refresh(self) -> None:
        try:
            local = [e for e in self.workflows.list() if not e.builtin]
        except OSError as exc:
            self.flow_select.flows.show_entries([])
            notify(self, f"Cannot read workflows: {exc}", "error", status=self.status)
            return
        if self.entry_path is not None and not self.entry_path.exists():
            # Deleted on another page. Keep the draft so it can be saved again.
            self.entry_path = None
            self.expected = None
            self.dirty = True
        self.flow_select.flows.show_entries(local, self.entry_path)
        self._refresh_flow_choice(self.flow_choice.currentData())
        self._show_open_flow()

    def _show_open_flow(self) -> None:
        """Name the open flow in the toolbar."""
        if self.draft is None:
            self.flow_select.show_text()
            return
        unsaved = " (unsaved)" if self.entry_path is None else ""
        self.flow_select.show_text(f"{self.draft.name}{unsaved}", self.draft.flow_id)

    def _flow_chosen(self, entry: WorkflowEntry) -> None:
        if entry.path != self.entry_path:
            self.open_flow(entry.path)

    def _ask_discard(self) -> bool:
        answer = QMessageBox.question(
            self,
            "Discard changes?",
            "This flow has unsaved changes. Discard them?",
            QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        return answer == QMessageBox.StandardButton.Discard

    def _ask_delete(self, label: str) -> bool:
        answer = QMessageBox.question(
            self,
            "Delete step?",
            f"Delete '{label}' from this flow?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        return answer == QMessageBox.StandardButton.Yes

    def _may_discard(self) -> bool:
        return self.draft is None or not self.dirty or self.confirm_discard()

    def _ask_new_flow(self) -> None:
        try:
            taken = {e.workflow.id for e in self.workflows.list() if e.workflow}
        except OSError as exc:
            notify(self, f"Cannot read workflows: {exc}", "error", status=self.status)
            return
        dialog = NewFlowDialog(taken, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.new_flow(dialog.flow_id, dialog.flow_name)

    def new_flow(self, flow_id: str, name: str) -> None:
        if not re.fullmatch(FLOW_ID_PATTERN, flow_id):
            notify(
                self,
                "Flow ID must be 1–64 letters, digits, '_' or '-'.",
                "warning",
                status=self.status,
            )
            return
        try:
            taken = any(
                e.workflow and e.workflow.id.casefold() == flow_id.casefold()
                for e in self.workflows.list()
            )
        except OSError as exc:
            notify(self, f"Cannot read workflows: {exc}", "error", status=self.status)
            return
        if taken:
            notify(
                self,
                f"A workflow with ID '{flow_id}' already exists.",
                "warning",
                status=self.status,
            )
            return
        if not self._may_discard():
            return
        self._show_new_flow(FlowDraft(flow_id=flow_id, name=name or flow_id))
        notify(
            self,
            f"New flow '{flow_id}'. Add steps, then Save.",
            "success",
            status=self.status,
        )

    def open_flow(self, path: Path) -> None:
        try:
            expected = path.read_bytes()
            workflow = self.workflows.read(path)
        except (OSError, WorkflowStoreError) as exc:
            notify(self, f"Cannot open flow: {exc}", "error", status=self.status)
            return
        if not self._may_discard():
            return
        self.draft = from_workflow(workflow)
        self.entry_path = path
        self.expected = expected
        self.pending_images = {}
        self.dirty = False
        self._clear_undo()
        self.unused_button = None
        self.flow_timeout.setValue(self.draft.timeout)
        self.refresh()
        self._render_steps()
        if self.draft.resolution is not None:
            self.set_target_resolution(self.draft.resolution)
        unchecked = self.draft.resolution is None and self._has_screen_steps()
        locked = sum(isinstance(i, LockedStep) for i in self.draft.items)
        notify(
            self,
            f"Opened '{workflow.id}'."
            + (
                f" {locked} step(s) not made here are kept as they are."
                if locked
                else ""
            )
            + (
                " This flow has no recorded resolution, so runs cannot detect a "
                "changed device screen. Redraw a step and save to record it."
                if unchecked
                else ""
            ),
            "warning" if unchecked else "success",
            status=self.status,
        )

    # ----- Edit Flow menu -------------------------------------------------------

    def _flow_is_open(self) -> bool:
        if self.draft is None:
            self._warn("Create or open a flow first.")
        return self.draft is not None

    def _flow_is_saved(self) -> bool:
        """Save the open flow if needed, so that its file is up to date."""
        return self._flow_is_open() and (
            (not self.dirty and self.entry_path is not None) or self.save()
        )

    def _error(self, message: str) -> None:
        notify(self, message, "error", status=self.status)

    def _rename_flow(self) -> None:
        if not self._flow_is_open():
            return
        name = self.ask_text("Rename flow", "Flow name", self.draft.name)
        if name is None:
            return
        if len(name) > 120:
            self._warn("Enter a flow name of up to 120 characters.")
            return
        if self.entry_path is not None:
            # Only the name is saved; other changes wait for Save flow.
            try:
                data = self.workflows.read(self.entry_path).model_dump(mode="json")
                self.workflows.update(
                    self.entry_path, data | {"name": name}, self.expected or b""
                )
                self.expected = self.entry_path.read_bytes()
            except (WorkflowStoreError, OSError) as exc:
                self._error(f"Not renamed: {exc}")
                return
        self.draft.name = name
        self.refresh()
        self._done(f"Renamed to '{name}'.")

    def _show_new_flow(
        self, draft: FlowDraft, images: dict[str, bytes] | None = None
    ) -> None:
        """Open a flow that is not saved yet, with the images it adds."""
        self.draft = draft
        self.entry_path = None
        self.expected = None
        self.pending_images = images or {}
        self.dirty = True
        self._clear_undo()
        self.flow_timeout.setValue(draft.timeout)
        self.refresh()
        self._render_steps(0 if draft.items else ())

    def flow_parts(self) -> list[FlowPart]:
        """The saved flows, and why some cannot be part of a combined flow."""
        with self._reading_once():
            usable = self._usable_images()
            flows = self.step_names()[1]
            parts = []
            for entry in self.workflows.list():
                if entry.builtin:
                    continue
                if entry.workflow is None:
                    parts.append(FlowPart(entry))
                    continue
                draft = from_workflow(entry.workflow)
                data = entry.workflow.model_dump(mode="json")["steps"]
                if any(isinstance(item, LockedStep) for item in draft.items):
                    problem = "Has a step that was not made in Build Flow."
                else:
                    problem = self._missing_part(data, usable, flows)
                parts.append(
                    FlowPart(
                        entry,
                        steps=len(draft.items),
                        lines=len(data),
                        uses_screen=uses_screen(data),
                        problem=problem,
                    )
                )
        return parts

    def _ask_combine_flows(self) -> None:
        try:
            parts = self.flow_parts()
            taken = {e.workflow.id for e in self.workflows.list() if e.workflow}
        except OSError as exc:
            self._error(f"Cannot read workflows: {exc}")
            return
        dialog = CombineFlowsDialog(parts, taken, self)
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
        chosen = dialog.chosen()
        # Left open until the app exits, its widgets can crash PySide at exit.
        dialog.deleteLater()
        if accepted:
            self.combine_flows(dialog.flow_id, dialog.flow_name, chosen)

    def combine_flows(self, flow_id: str, name: str, parts: list[FlowPart]) -> None:
        """Open a new flow with copies of the steps of saved flows, in this order."""
        if not self._may_discard():
            return
        workflows = [part.workflow for part in parts]
        sources = [
            (workflow.id, item)
            for workflow in workflows
            for item in from_workflow(workflow).items
        ]
        try:
            with self._reading_once():
                first = next_number(FlowDraft(flow_id, name), images=self._step_images())
                copies, images = self._copy_steps(sources, flow_id, {}, first=first)
        except (OSError, ValueError) as exc:
            self._error(f"Not combined: {exc}")
            return
        resolution = next(
            (p.workflow.resolution for p in parts if p.uses_screen), None
        )
        draft = FlowDraft(
            flow_id=flow_id,
            name=name,
            items=copies,
            timeout=min(float(MAX_RUN_SECONDS), sum(w.timeout for w in workflows)),
            max_steps=min(MAX_RUN_STEPS, sum(w.max_steps for w in workflows)),
            resolution=tuple(resolution) if resolution else None,
        )
        self._show_new_flow(draft, images)
        if draft.resolution is not None:
            self.set_target_resolution(draft.resolution)
        self._done(
            f"{len(parts)} flows combined into '{flow_id}'. Check the steps, then Save."
        )

    def _ask_duplicate_flow(self) -> None:
        if not self._flow_is_saved():
            return
        try:
            taken = {e.workflow.id for e in self.workflows.list() if e.workflow}
        except OSError as exc:
            self._error(f"Cannot read workflows: {exc}")
            return
        dialog = NewFlowDialog(
            taken,
            self,
            title="Duplicate flow",
            flow_id=f"{self.draft.flow_id[:59]}_copy",
            name=f"{self.draft.name[:115]} copy",
        )
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.duplicate_flow(dialog.flow_id, dialog.flow_name)

    def duplicate_flow(self, flow_id: str, name: str) -> None:
        try:
            entry = duplicate_flow(
                self.workflows.read(self.entry_path),
                flow_id,
                name,
                self.workflows,
                self.templates,
            )
        except (FlowSaveError, WorkflowStoreError) as exc:
            self._error(f"Not duplicated: {exc}")
            return
        self.refresh()
        self.open_flow(entry.path)
        self._done(f"Duplicated as '{flow_id}'. The copy is open.")

    def _delete_flow(self) -> None:
        if not self._flow_is_open():
            return
        name = self.draft.name
        if not self.confirm_change(
            f"Delete the flow '{name}'? This cannot be undone. Saved Screens and "
            "Buttons are kept."
        ):
            return
        if self.entry_path is not None:
            try:
                entry = WorkflowEntry(
                    self.entry_path, self.workflows.read(self.entry_path)
                )
                delete_flow(
                    entry, self.expected or b"", self.workflows, self.templates
                )
            except (FlowSaveError, WorkflowStoreError) as exc:
                self._error(f"Not deleted: {exc}")
                return
        self.draft = None
        self.entry_path = None
        self.expected = None
        self.pending_images = {}
        self.dirty = False
        self._clear_undo()
        self.refresh()
        self._render_steps()
        self._done(f"Deleted '{name}'.")

    def _ask_import(self) -> None:
        source = self.ask_import_path(self)
        if source is not None:
            self.import_flow(source)

    @staticmethod
    def ask_import_path(parent: QWidget) -> Path | None:
        name, _ = QFileDialog.getOpenFileName(
            parent, "Import flow", "", "Flows (*.zip *.json)"
        )
        return Path(name) if name else None

    def import_flow(self, source: Path) -> None:
        """Import a flow and open it."""
        try:
            entry, message, level = self.add_flow_file(source)
        except (BundleError, WorkflowStoreError, OSError) as exc:
            self._error(f"Not imported: {exc}")
            return
        self.open_flow(entry.path)
        notify(self, message, level, status=self.status)

    def add_flow_file(self, source: Path) -> tuple[WorkflowEntry, str, Level]:
        """Import a ZIP with its images, or a workflow JSON file without them.

        The open flow stays as it is. Returns the entry with a message and its level.
        """
        level: Level = "success"
        if source.suffix.casefold() == ".json":
            entry = self.workflows.import_file(source)
            message = f"Imported '{entry.workflow.id}'."
            try:
                prepare_dry_run(
                    entry.workflow, self._flows_by_id(), self.templates.list()
                )
            except (DryRunError, OSError) as exc:
                level = "warning"
                message += f" It cannot run yet: {exc}"
        else:
            result = import_bundle(
                source, self.workflows, self.templates, self.library.screens
            )
            entry = result.entry
            message = (
                f"'{entry.workflow.id}' is already here. Nothing was changed."
                if result.already_here
                else f"Imported '{entry.workflow.id}' with its images."
            )
        self._refresh_screens()
        self._refresh_buttons()
        self.refresh()
        return entry, message, level

    def _ask_export(self) -> None:
        if not self._flow_is_saved():
            return
        path = self.ask_export_path(self, self.draft.flow_id)
        if path is not None:
            self.export_flow(path)

    @staticmethod
    def ask_export_path(parent: QWidget, flow_id: str) -> Path | None:
        name, _ = QFileDialog.getSaveFileName(
            parent, "Export flow", f"{flow_id}.zip", "Flows (*.zip)"
        )
        if not name:
            return None
        path = Path(name)
        if path.suffix.casefold() != ".zip":
            path = path.with_name(f"{path.name}.zip")
            if path.exists():  # the file dialog did not ask about this name
                notify(
                    parent,
                    f"{path.name} already exists. Choose another name.",
                    "warning",
                )
                return None
        return path

    def export_flow(self, destination: Path) -> None:
        if not self._flow_is_saved():
            return
        try:
            self.export_saved_flow(self.entry_path, destination)
        except (BundleError, WorkflowStoreError) as exc:
            self._error(f"Not exported: {exc}")
            return
        self._done(f"Exported '{self.draft.flow_id}' with its images.")

    def export_saved_flow(self, path: Path, destination: Path) -> None:
        """Export a flow file as it was last saved."""
        export_bundle(
            self.workflows.read(path),
            destination,
            self.workflows,
            self.templates,
            self.library.screens,
        )

    def _edit_json(self) -> None:
        if not self._flow_is_saved():
            return
        path, expected = self.entry_path, self.expected or b""
        try:
            data = self.workflows.read(path).model_dump(mode="json")
        except WorkflowStoreError as exc:
            self._error(str(exc))
            return

        def save(changed: dict) -> None:
            if changed.get("id") != data["id"]:
                raise ValueError("The flow ID cannot change. Duplicate the flow.")
            self.workflows.update(path, changed, expected)

        dialog = FlowJsonDialog(data, save, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.refresh()
            self.open_flow(path)

    def _edit_flow_settings(self) -> None:
        if self._flow_is_open():
            self.flow_settings.exec()

    def _timeout_changed(self, value: float) -> None:
        if self.draft is not None and self.draft.timeout != value:
            self._remember("timeout")
            self.draft.timeout = value
            self.dirty = True

    def save(self) -> bool:
        if self.draft is None:
            notify(self, "Create or open a flow first.", "warning", status=self.status)
            return False
        if not self.draft.items:
            notify(
                self,
                "Add at least one step before saving.",
                "warning",
                status=self.status,
            )
            return False
        if self._show_unfinished_step():
            return False
        self._keep_images_for_undo()
        try:
            entry = save_flow(
                self.draft,
                self.pending_images,
                self.workflows,
                self.templates,
                self.entry_path,
                self.expected,
            )
        except FlowPartialSave as exc:
            self._saved(exc.entry)
            notify(self, str(exc), "error", status=self.status)
            return False
        except FlowSaveError as exc:
            notify(self, f"Not saved: {exc}", "error", status=self.status)
            return False
        self._saved(entry)
        notify(self, f"Saved '{self.draft.flow_id}'.", "success", status=self.status)
        logger.info("Flow %s saved from Flow Builder.", self.draft.flow_id)
        return True

    def _saved(self, entry) -> None:
        self.entry_path = entry.path
        try:
            self.expected = entry.path.read_bytes()
        except OSError:
            self.expected = None
        self.pending_images = {}
        self.dirty = False
        self._delete_unused_files()
        self.refresh()
        self._refresh_step_rows()

    # ----- images ---------------------------------------------------------------

    def set_target_resolution(self, size: tuple[int, int] | None) -> None:
        width, height = size or (0, 0)
        self.target_width.setValue(width)
        self.target_height.setValue(height)

    def target_resolution(self) -> tuple[int, int] | None:
        size = (self.target_width.value(), self.target_height.value())
        return size if all(size) else None

    def _show_size(self, *_args) -> None:
        size = self.target_resolution()
        self.size_button.setText(
            f"{size[0]} × {size[1]}" if size else "Set device size"
        )
        self.size_button.setAccessibleName(
            f"Device size {size[0]} by {size[1]}" if size else "Set device size"
        )

    def _change_size(self) -> None:
        self.ask_size(self.target_resolution() or (0, 0))

    def _ask_size(self, suggested: tuple[int, int]) -> tuple[int, int] | None:
        """Ask for the device size; keep the current one if cancelled."""
        before = self.target_resolution()
        self.set_target_resolution(suggested)
        if self.size_dialog.exec() == QDialog.DialogCode.Accepted:
            return self.target_resolution()
        self.set_target_resolution(before)
        return None

    def _open_image(self) -> None:
        name, _ = QFileDialog.getOpenFileName(
            self, "Open screenshot", "", "Images (*.png *.jpg *.jpeg *.bmp)"
        )
        if not name:
            return
        try:
            data = Path(name).read_bytes()
        except OSError as exc:
            notify(self, f"Cannot read image: {exc}", "error", status=self.status)
            return
        self.load_image_bytes(data)

    def ask_game_area(
        self, image: NDArray[np.uint8], target: tuple[int, int]
    ) -> Rect | None:
        dialog = NormalizeImageDialog(to_qimage(image), target, self)
        if dialog.exec() and dialog.selected:
            return dialog.selected
        return None

    def load_image_bytes(self, data: bytes, *, detect: bool = True) -> None:
        """Show an image at the device size, which is read from the device or asked."""
        try:
            image = decode_image(data)
        except MatchError as exc:
            notify(self, str(exc), "error", status=self.status)
            return
        target = self.target_resolution()
        if target is None and detect and self._device_serial() and not self.busy:

            def found(device_size: tuple[int, int]) -> None:
                self.set_target_resolution(device_size)
                self.load_image_bytes(data)

            self._adb_call(
                lambda adb, serial: adb.resolution(serial),
                found,
                lambda _message: self.load_image_bytes(data, detect=False),
            )
            return
        if target is None:
            target = self.ask_size((image.shape[1], image.shape[0]))
            if target is None:
                self._warn("Image not loaded: the device size is not set.")
                return
            self.set_target_resolution(target)
        size = (image.shape[1], image.shape[0])
        mode = normalization_mode(size, target)
        notes = []
        if mode == "scale":
            image = resize_to(image, target)
            notes.append(
                f"Image scaled from {size[0]} × {size[1]} to {target[0]} × {target[1]}."
            )
        elif mode == "crop":
            area = self.ask_game_area(image, target)
            if area is None:
                notify(
                    self,
                    "Image not loaded: no game area selected.",
                    "warning",
                    status=self.status,
                )
                return
            image = resize_to(crop(image, area), target)
            notes.append(f"Game area cropped and scaled to {target[0]} × {target[1]}.")
        if is_lossy(data):
            notes.append("JPG images may match less reliably than PNG.")
        try:
            write_target_resolution(self.settings_path, target)
        except OSError:
            logger.warning("Could not remember the target resolution.")
        notes.append(self._show_new_image(image))
        notify(
            self,
            " ".join(notes),
            "success",
            status=self.status,
        )

    def load_capture(self, data: bytes) -> None:
        try:
            image = decode_image(data)
        except MatchError as exc:
            notify(self, str(exc), "error", status=self.status)
            return
        self.set_target_resolution((image.shape[1], image.shape[0]))
        found = self._show_new_image(image)
        notify(
            self,
            f"Captured the device screen. {found}",
            "success",
            status=self.status,
        )

    def _show_new_image(self, image: NDArray[np.uint8]) -> str:
        """Show a new image on the saved Screen it matches; return what was found."""
        try:
            matches = self.library.matching_screens(image)
        except OSError:
            logger.warning("Could not compare the image with saved Screens.")
            matches = []
        self._show_image(image, matches[0] if len(matches) == 1 else None, new=True)
        if len(matches) == 1:
            return (
                f"Recognized Screen '{matches[0].name}'. If that is wrong, "
                "choose New Screen in the list."
            )
        if matches:
            names = ", ".join(screen.name for screen in matches)
            return f"It matches several Screens: {names}. Select one in the list."
        return "Drag over a button to save it."

    def _show_image(
        self, image: NDArray[np.uint8], screen: Screen | None = None, *, new: bool = False
    ) -> None:
        self.image = image
        self.new_image = new
        self.screen = screen
        self.current_button = None
        self.unused_button = None
        self.redrawing = None
        self.boxes, self.areas, self.selected_area = {}, {}, ""
        self.box_items = {}
        if self.view is not None:
            self.image_area.removeWidget(self.view)
            self.view.hide()
            self.view.deleteLater()
        self.view = FitCropView(to_qimage(image))
        self.view.set_hand(self.select_tool.isChecked())
        self.view.selection_item.setVisible(False)
        self.view.selection.connect(
            lambda rect: self._dragged(
                (rect.x(), rect.y(), rect.width(), rect.height())
            )
        )
        self.view.clicked.connect(self._clicked)
        self.view.box_edited.connect(self._box_edited)
        self.view.delete_requested.connect(self._delete_selected)
        self.view.menu_requested.connect(self._show_menu_for_button)
        self.image_area.addWidget(self.view, 1)
        self._show_image_controls()
        self.button_items: list = []
        self._refresh_screens()
        self._refresh_buttons()

    def _select_tool_toggled(self, on: bool) -> None:
        """Select moves the image on a drag, and Draw target draws an area."""
        if on:
            self.set_draw_role(NEW_BUTTON)
            self.redrawing = None
            self._show_selection()
        if self.view is not None:
            self.view.set_hand(on)

    def set_draw_role(self, role: str) -> None:
        """Choose what the next area or clicked Button is for."""
        self.draw_role = role
        for name, button in self.role_buttons.items():
            button.setChecked(name == role)
        if role != NEW_BUTTON:
            self.redrawing = None
            self.draw_tool.setChecked(True)
            self.status.setText(
                f"{ROLE_LABELS[role]}: drag an area on the image, or click a Button."
            )
        self._show_selection()

    def _zoom(self, factor: float) -> None:
        if self.view is not None:
            self.view.zoom_by(factor)

    def _zoom_fit(self) -> None:
        if self.view is not None:
            self.view.fit()

    def _zoom_100(self) -> None:
        if self.view is not None:
            self.view.reset_zoom()

    def _device_serial(self) -> str | None:
        return self.devices.device_list.currentData()

    def _adb_call(self, operation, on_success, on_failure=None) -> None:
        serial = self._device_serial()
        if not serial:
            notify(
                self,
                "Select an online device on Connect first.",
                "warning",
                status=self.status,
            )
            return
        if self.busy or getattr(self.devices, "busy", False) or self.is_other_busy():
            notify(
                self,
                "Wait for the current device operation to finish.",
                "warning",
                status=self.status,
            )
            return
        executable = self.devices.adb_path.text()
        worker = AdbWorker(
            lambda _worker: operation(AdbClient(executable), serial), self
        )
        worker.succeeded.connect(on_success)
        worker.failed.connect(
            on_failure
            or (lambda message: notify(self, message, "error", status=self.status))
        )
        worker.finished.connect(self._adb_finished)
        self.adb_worker = worker
        self.status.setText("Talking to the device…")
        worker.start()

    def _adb_finished(self) -> None:
        self.adb_worker = None
        if not self.busy:
            self.idle.emit()

    def _capture(self) -> None:
        self._adb_call(lambda adb, serial: adb.screenshot(serial), self.load_capture)

    def _fetch_device_size(self) -> None:
        def done(size):
            self.set_target_resolution(size)
            notify(
                self,
                f"Device size: {size[0]} × {size[1]}.",
                "success",
                status=self.status,
            )

        self._adb_call(lambda adb, serial: adb.resolution(serial), done)

    # ----- boxes and steps ------------------------------------------------------

    def _clear_boxes(self) -> None:
        """Forget the areas drawn for the step that was selected."""
        self.boxes, self.selected_area = {}, ""
        self.unused_button = None
        self._draw_roles()

    def set_box(self, role: str, rect: Rect) -> None:
        """Use a drawn area as the image of the selected step only."""
        step = self._selected_step()
        if step is None or step.kind not in IMAGE_KINDS or self._is_nested():
            self._warn("Select a step that uses an image first.")
            return
        if step.kind not in TAP_KINDS:
            role = ROLE_TARGET
        rect = tuple(int(v) for v in rect)
        size = (self.image.shape[1], self.image.shape[0])

        def change(edited: VisualStep, images: dict[str, bytes]) -> None:
            validate_box(rect, size)
            png = encode_png(crop(self.image, rect))
            self._use_area(edited, images, role, png, rect)

        if self._edit_step(change, size=size):
            self.boxes[role] = rect
            self.selected_area = role
            self._draw_roles()

    def _own_image(self, step: VisualStep, role: str) -> str | None:
        """The image that belongs to this step only and shows an area of it."""
        own = role
        if role == ROLE_TARGET and step.kind != "tap_image":
            own = "check"
            if step.kind == "tap_point" and step.has_check:
                return None  # the target is a position without an image
        if own in step.refs:
            return None
        return step_templates(self.draft.flow_id, step).get(own)

    def _find_area(self, name: str) -> Rect | None:
        """Where the image of a step was cut from, if this image shows it."""
        data = self._load_template_bytes(name)
        if data is None:
            return None
        known = self._found_areas.get(name)
        if known is not None and known[0] == data and known[1] is self.image:
            return known[2]
        try:
            matches = find_templates(self.image, {name: decode_image(data)}, 0.95)
        except MatchError:
            matches = []
        found = None
        if matches:
            x, y, width, height = matches[0].bounds
            found = (int(x), int(y), int(width), int(height))
        self._found_areas[name] = data, self.image, found
        return found

    def _step_areas(self) -> dict[str, Rect]:
        """The areas that belong to the selected step only."""
        step = self._selected_step()
        if self.image is None or step is None or self._is_nested():
            return {}
        areas = dict(self.boxes)
        if step.kind in IMAGE_KINDS:
            for role in (ROLE_TARGET, "check", "next"):
                name = self._own_image(step, role)
                if name and role not in areas and (found := self._find_area(name)):
                    areas[role] = found
        if step.kind not in TAP_KINDS or not step.has_check:
            areas.pop("check", None)
        return areas

    def _draw_roles(self) -> None:
        """Outline the areas that the selected step uses on this image."""
        records = self._step_images()
        used = self._step_buttons(self._selected_step(), records)
        self.areas = self._step_areas()
        if self.selected_area not in self.areas:
            self.selected_area = ""
        if self.view is not None:
            scene = self.view.scene()
            for item in self.box_items.values():
                scene.removeItem(item)
            self.box_items = {}
            shown = {
                role: button.rect
                for role, button in used.items()
                if self.screen is not None and button.screen == self.screen.id
            } | self.areas
            for role, rect in shown.items():
                pen = QPen(QColor(BOX_COLOURS[role]), 3)
                pen.setCosmetic(True)
                item = scene.addRect(QRectF(QRect(*rect)), pen)
                item.setZValue(3)
                self.box_items[role] = item
        self.pick_label.setText(
            " · ".join(
                f"{ROLE_LABELS[role]}: {button.label}" for role, button in used.items()
            )
            or "Click a Button to select it."
        )
        self._show_selection()
        self._refresh_targets(records)

    # ----- Screens and Buttons --------------------------------------------------

    def _ask_text(self, title: str, label: str, default: str = "") -> str | None:
        text, accepted = QInputDialog.getText(self, title, label, text=default)
        return text.strip() if accepted and text.strip() else None

    def _ask_change(self, text: str) -> bool:
        answer = QMessageBox.question(
            self,
            "Confirm change",
            text,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        return answer == QMessageBox.StandardButton.Yes

    def _ask_screen(self, screens: list[Screen]) -> Screen | None:
        name, accepted = QInputDialog.getItem(
            self,
            "Replace Screen image",
            "Use this image for",
            [screen.name for screen in screens],
            editable=False,
        )
        return next((s for s in screens if accepted and s.name == name), None)

    def _warn(self, message: str) -> None:
        notify(self, message, "warning", status=self.status)

    def _done(self, message: str) -> None:
        notify(self, message, "success", status=self.status)

    def _refresh_screens(self) -> None:
        self.screen_select.clear()
        self.screen_select.addItem(
            "New Screen from this image"
            if self.new_image
            else "Select a saved Screen…",
            None,
        )
        for screen in self.library.screens.list():
            width, height = screen.resolution
            self.screen_select.addItem(f"{screen.name} · {width} × {height}", screen.id)
        if self.screen is not None:
            self.screen_select.setCurrentIndex(
                self.screen_select.findData(self.screen.id)
            )

    def select_screen(self, screen_id: str | None) -> None:
        if screen_id is None:
            if self.new_image and self.screen is not None:
                self.screen = None
                self.current_button = None
                self.redrawing = None
                self._refresh_buttons()
            self._refresh_screens()
            return
        try:
            screen = self.library.screens.get(screen_id)
            image = decode_image(screen.path.read_bytes())
        except (ScreenError, MatchError, OSError) as exc:
            notify(self, f"Cannot open Screen: {exc}", "error", status=self.status)
            self._refresh_screens()
            return
        self.set_target_resolution(screen.resolution)
        self._show_image(image, screen)

    def _refresh_buttons(self) -> None:
        """Reload the current Screen's Buttons and draw their outlines."""
        self._shown_deleted = set(self.deleted)
        records = {t.id: t for t in self.templates.list() if t.ref not in self.deleted}
        self.screen_buttons = [
            t
            for t in records.values()
            if self.screen is not None and t.key and t.screen == self.screen.id
        ]
        if self.current_button is not None:
            self.current_button = records.get(self.current_button.id)
        if self.unused_button is not None:
            self.unused_button = records.get(self.unused_button.id)
        if self.view is None:
            self._draw_roles()
            return
        scene = self.view.scene()
        for item in self.button_items:
            scene.removeItem(item)
        self.button_items = []
        for button in self.screen_buttons:
            marker = button.key == self.screen.marker
            pen = QPen(QColor("#f5c542" if marker else "#ffffff"), 1)
            pen.setCosmetic(True)
            pen.setStyle(Qt.PenStyle.DashLine)
            outline = scene.addRect(
                QRectF(QRect(*button.rect)), pen, QColor(0, 0, 0, 40)
            )
            outline.setZValue(1)
            text = QGraphicsTextItem()
            name = html.escape(f"{button.name} (marker)" if marker else button.name)
            text.setHtml(
                f'<span style="background-color:#202020;color:#ffffff">&nbsp;{name}'
                "&nbsp;</span>"
            )
            text.setFlag(QGraphicsTextItem.GraphicsItemFlag.ItemIgnoresTransformations)
            text.setZValue(2)
            x, y, _, height = button.rect
            if y > self.image.shape[0] // 8:
                # Keep the label off the Button: its own transform is in view pixels.
                text.setPos(x, y)
                text.setTransform(
                    QTransform.fromTranslate(0, -text.boundingRect().height())
                )
            else:
                text.setPos(x, y + height)
            scene.addItem(text)
            self.button_items += [outline, text]
        self._draw_roles()

    def _button_at(self, x: int, y: int) -> Template | None:
        """The smallest saved Button at a position on the image."""
        hits = [b for b in self.screen_buttons if QRect(*b.rect).contains(x, y)]
        return min(hits, key=lambda b: b.rect[2] * b.rect[3], default=None)

    def _area_at(self, x: int, y: int) -> str:
        """The role of the smallest area of the step at a position on the image."""
        hits = [r for r, rect in self.areas.items() if QRect(*rect).contains(x, y)]
        return min(hits, key=lambda r: self.areas[r][2] * self.areas[r][3], default="")

    def _select_at(self, x: int, y: int) -> bool:
        """Select the area or the Button at a position; the smaller one wins."""
        role, button = self._area_at(x, y), self._button_at(x, y)
        if role and button is not None:
            area, other = self.areas[role], button.rect
            if area[2] * area[3] > other[2] * other[3]:
                role = ""
        self.selected_area = role
        self.current_button = None if role else button
        self._show_selection()
        return bool(role) or button is not None

    def _clicked(self, x: int, y: int) -> None:
        if self.run_worker is not None:
            return
        role = self.draw_role
        if role != NEW_BUTTON:
            button = self._button_at(x, y)
            if button is None:
                self.status.setText("No Button here. Drag to draw an area.")
                return
            self.set_draw_role(NEW_BUTTON)
            self._choose_button(role, button)
            return
        if not self._select_at(x, y):
            self.status.setText("No Button here. Use Draw target to create one.")
            return
        if self.selected_area:
            self.status.setText(
                f"{ROLE_LABELS[self.selected_area]} of this step selected. Drag it or "
                "its edges to change it, or press Delete."
            )
            return
        button = self.current_button
        step = self._selected_step()
        if step is None or step.kind not in IMAGE_KINDS or self._needs_target(step):
            self._choose_button(ROLE_TARGET, button)
            return
        # The step keeps its target: a click can also be the start of a change.
        self.unused_button = button
        self.status.setText(
            f"{button.label} selected. Drag it or its edges to change it, or press "
            "Delete."
        )

    def _use_selected(self) -> None:
        button = self._chosen_button()
        if button is not None and self.run_worker is None:
            self._choose_button(ROLE_TARGET, button)

    def _show_menu_for_button(self, x: int, y: int, position: QPoint) -> None:
        """Select what is at a position and open its commands."""
        if self.run_worker is None and self._select_at(x, y):
            self.button_menu_button.menu().popup(position)

    def _box_edited(self, box: QRect) -> None:
        """Move or resize the selected area or Button."""
        rect = (box.x(), box.y(), box.width(), box.height())
        button = self._selected_button()
        try:
            if self.run_worker is not None:
                return
            if self.selected_area:
                self.set_box(self.selected_area, rect)
            elif button is not None:
                self._move_button(button, rect)
        except (ValueError, OSError) as exc:
            self._warn(str(exc))
        finally:
            self._show_selection()

    def _choose_button(self, role: str, button: Template) -> None:
        """Use a Button in the selected step, or keep it for the next new step."""
        self.current_button, self.selected_area = button, ""
        step = self._selected_step()
        if step is None or step.kind not in IMAGE_KINDS:
            self.unused_button = button
            self._draw_roles()
            users = self._users(button)
            self.status.setText(
                f"{button.label} · "
                + (f"used by {', '.join(users)}" if users else "not used by any flow")
                + (". Add a step to use it." if self.draft is not None else "")
            )
            return
        if step.kind not in TAP_KINDS:
            role = ROLE_TARGET
        records = self._step_images()
        if self._edit_step(
            lambda edited, _images: self._use_button(edited, role, button, records),
            size=self.screen.resolution,
        ):
            self.boxes.pop(role, None)
            self.status.setText(
                (f"Step {step.number:02d}: " if step.number else "This step: ")
                + f"{ROLE_LABELS[role].lower()} is now {button.label}."
            )
        self._draw_roles()

    def _dragged(self, rect: Rect) -> None:
        if self.run_worker is not None:
            return
        rect = tuple(int(value) for value in rect)
        try:
            if self.redrawing is not None:
                button, self.redrawing = self.redrawing, None
                self._move_button(button, rect)
            elif self.draw_role == NEW_BUTTON:
                self._create_button(rect)
            elif self._is_nested():
                # It has no images of its own, so the area becomes a Button.
                role = self.draw_role
                self.set_draw_role(NEW_BUTTON)
                self._create_button(rect, role)
            else:
                self.set_box(self.draw_role, rect)
                self.set_draw_role(NEW_BUTTON)
        except (ValueError, OSError) as exc:
            self._warn(str(exc))

    def _create_button(self, rect: Rect, role: str = "") -> None:
        """Save a Button, and use it for `role` or for a target that is missing."""
        validate_box(rect, (self.image.shape[1], self.image.shape[0]))
        screen_name = None
        if self.screen is None:
            taken = {s.name.casefold() for s in self.library.screens.list()}
            number = 1
            while f"screen {number}" in taken:
                number += 1
            screen_name = self.ask_text(
                "Save Screen", "Name of this Screen", f"Screen {number}"
            )
            if screen_name is None:
                return
        name = self.ask_text("New Button", "Button name")
        if name is None:
            return
        if screen_name is not None:
            self.screen = self.library.screens.create(
                encode_png(self.image), screen_name
            )
            self._refresh_screens()
        button = self.library.create(
            self.screen,
            name,
            rect,
            encode_png(crop(self.image, rect)),
            self.deleted,
        )
        self.current_button, self.selected_area = button, ""
        self._refresh_buttons()
        step = self._selected_step()
        if step is not None and (role or self._needs_target(step)):
            self._choose_button(role or ROLE_TARGET, button)
            self._done(f"Button '{button.label}' saved and used in this step.")
            return
        # A complete step keeps its target: the Button is for the next step.
        self.unused_button = button
        self._done(f"Button '{button.label}' saved. The next step you add can use it.")

    def _chosen_button(self) -> Template | None:
        button = self._selected_button()
        if button is None:
            self._warn("Click a Button on the Screen first.")
        return button

    def _other_users(self, button: Template) -> list[str]:
        """Names of the saved flows that use the Button, without the open flow."""
        return [
            entry.workflow.name
            for entry in self.library.uses(button)
            if self.draft is None or entry.workflow.id != self.draft.flow_id
        ]

    def _users(self, button: Template) -> list[str]:
        """Names of saved flows, and the open flow, that use the Button."""
        names = {e.workflow.id: e.workflow.name for e in self.library.uses(button)}
        if self.draft is not None and draft_uses(self.draft, self.library.area(button)):
            names[self.draft.flow_id] = self.draft.name
        return list(names.values())

    def _start_redraw(self) -> None:
        if self.selected_area:
            self.set_draw_role(self.selected_area)
            return
        button = self._chosen_button()
        if button is None:
            return
        if self.screen is None or button.screen != self.screen.id:
            self._warn("Open the Screen of this Button first.")
            return
        self.set_draw_role(NEW_BUTTON)
        self.draw_tool.setChecked(True)
        self.redrawing = button
        self._show_selection()
        self.status.setText(f"Drag the new area for '{button.label}'.")

    def _move_button(self, button: Template, rect: Rect) -> None:
        validate_box(rect, (self.image.shape[1], self.image.shape[0]))
        others = self._other_users(button)
        if others and not self.confirm_change(
            f"Change the area and image of '{button.label}'?\n\n"
            f"Other flows that use it: {', '.join(others)}"
        ):
            self.status.setText("Button not changed.")
            return
        area = self.library.area(button)
        in_sync = (
            self.entry_path is not None
            and self.entry_path.exists()
            and self.entry_path.read_bytes() == self.expected
        )
        error = None
        try:
            updated = self.library.move(
                button, rect, encode_png(crop(self.image, rect)), self.deleted
            )
        except ButtonUpdateError as exc:
            updated, error = exc.updated, exc
        saved_open_flow = self.entry_path in [entry.path for entry in updated]
        if self.draft is not None and (error is None or saved_open_flow):
            # Undo must not bring back the old position, so move it there too.
            items = [
                item
                for state in (self.draft, *self.undo_stack, *self.redo_stack)
                for item in state.items
            ]
            move_in_draft(
                replace(self.draft, items=list({id(i): i for i in items}.values())),
                area,
                rect,
                self.screen.resolution,
            )
            if saved_open_flow and in_sync:
                self.expected = self.entry_path.read_bytes()
            self._refresh_step_rows()
        self._refresh_buttons()
        if error is not None:
            notify(self, str(error), "error", status=self.status)
        else:
            self._done(f"'{button.label}' updated in {len(updated)} saved flow(s).")

    def _library_action(self, action: Callable[[], str | None]) -> None:
        """Run a Screen or Button change, then refresh; `action` returns a message."""
        try:
            message = action()
        except (ScreenError, TemplateError, OSError) as exc:
            self._warn(str(exc))
            return
        if message is None:
            return
        self._refresh_screens()
        self._refresh_buttons()
        self._refresh_step_rows()
        self._done(message)

    def _rename_button(self) -> None:
        button = self._chosen_button()
        if button is None:
            return
        name = self.ask_text("Rename Button", "Button name", button.name)
        if name is not None:
            self._library_action(
                lambda: f"Renamed to '{self.library.rename(button, name, self.deleted).label}'."
            )

    def _use_as_marker(self) -> None:
        button = self._chosen_button()
        if button is None:
            return

        def apply() -> str:
            screen = self.library.screens.update(button.screen, marker=button.key)
            if self.screen is not None and self.screen.id == screen.id:
                self.screen = screen
            return f"New steps on '{screen.name}' now check for '{button.name}'."

        self._library_action(apply)

    def _refuse_if_open_flow_uses(self, button: Template) -> None:
        if self.draft is not None and draft_uses(self.draft, self.library.area(button)):
            raise TemplateError(
                f"Button '{button.name}' is used by the open flow '{self.draft.flow_id}'."
            )

    def _delete_selected(self) -> None:
        if self.run_worker is not None:
            return
        if self.selected_area:
            self._delete_area(self.selected_area)
        else:
            self._delete_button()

    def _delete_area(self, role: str) -> None:
        """Remove an area that belongs to the selected step only."""
        step, index = deepcopy(self._selected_step()), self._selected()
        name = self._own_image(step, role)
        self._remember()
        if name is not None:
            self.deleted.add(name)
            self.pending_images.pop(name, None)
        if role == ROLE_TARGET:
            step.roi = step.point = None
        elif role == "check":
            step.has_check = False
        else:
            step.has_next = False
        self.draft.items[index] = step
        self.boxes.pop(role, None)
        self.selected_area = ""
        self.dirty = True
        self._refresh_step_rows()
        self._done(f"{ROLE_LABELS[role]} deleted. Undo brings it back.")

    def _delete_button(self) -> None:
        button = self._chosen_button()
        if button is None:
            return
        try:
            if others := self._other_users(button):
                raise TemplateError(
                    f"Button '{button.name}' is used by: {', '.join(others)}. "
                    "Change those flows first."
                )
            if self.draft is None:
                if not self.confirm_delete(button.label):
                    return
                self.library.delete(button)
                message = f"Deleted '{button.label}'."
            else:
                message = self._delete_from_draft(button)
            if self.screen is not None:
                self.screen = self.library.screens.get(self.screen.id)
        except (ValueError, OSError) as exc:
            self._warn(str(exc))
            return
        self.current_button = None
        self._refresh_buttons()
        if self.draft is not None:
            self._refresh_step_rows()
        self._done(message)

    def _delete_from_draft(self, button: Template) -> str:
        """Take a Button out of the open flow, in a way that Undo can reverse."""
        area = self.library.area(button)
        used = draft_uses(self.draft, area)
        items = items_without(self.draft, area) if used else self.draft.items
        kept = DeletedButton(
            button,
            button.path.read_bytes(),
            self.library.screens.get(button.screen).marker == button.key,
        )
        before = self._snapshot()
        if not self.library.uses(button):
            self.library.delete(button)
        self._remember(before=before)
        self.trash[button.ref] = kept
        self.deleted.add(button.ref)
        self.draft.items = list(items)
        if used:
            self.dirty = True
        return f"Deleted '{button.label}'. " + (
            "Steps that used it need a new target. Undo brings it back."
            if used
            else "Undo brings it back."
        )

    def _set_deleted(self, wanted: Collection[str]) -> None:
        """Bring back or delete Buttons, so that Undo and Redo include them."""
        files = self._saved_images()
        for ref in self.deleted ^ set(wanted):
            kept = self.trash.get(ref)
            if kept is None:
                continue
            button = kept.button
            try:
                if ref in wanted:
                    if ref in files and not self.library.uses(files[ref]):
                        self.library.delete(files[ref])
                elif ref not in files:
                    self.templates.create(
                        kept.image,
                        button.name,
                        button.category,
                        button.threshold,
                        screen=button.screen,
                        rect=button.rect,
                        identifier=button.id,
                    )
                    if kept.marker:
                        self.library.screens.update(button.screen, marker=button.key)
            except (ValueError, OSError) as exc:
                self._warn(str(exc))
        self.deleted = set(wanted)

    def _delete_unused_files(self) -> None:
        """Delete the Buttons that only the last saved version of the flow used."""
        files = self._saved_images()
        for ref in sorted(self.deleted):
            if ref not in self.trash:
                self.deleted.discard(ref)  # an area; the save took care of its file
            elif ref in files:
                try:
                    self.library.delete(files[ref])
                except (ValueError, OSError) as exc:
                    self.deleted.discard(ref)
                    self._warn(str(exc))

    def _saved_screen(self) -> Screen | None:
        if self.screen is None:
            self._warn("Select a saved Screen first.")
        return self.screen

    def _rename_screen(self) -> None:
        screen = self._saved_screen()
        if screen is None:
            return
        name = self.ask_text("Rename Screen", "Screen name", screen.name)
        if name is None:
            return

        def apply() -> str:
            self.screen = self.library.rename_screen(screen, name)
            return f"Screen renamed to '{self.screen.name}'."

        self._library_action(apply)

    def _delete_screen(self) -> None:
        screen = self._saved_screen()
        if screen is None or not self.confirm_delete(
            f"{screen.name} and its {len(self.screen_buttons)} Button(s)"
        ):
            return

        def apply() -> str:
            for button in self.screen_buttons:
                self._refuse_if_open_flow_uses(button)
            self.library.delete_screen(screen)
            self.screen = None
            self.new_image = True
            return f"Deleted Screen '{screen.name}'."

        self._library_action(apply)

    def _replace_screen_image(self) -> None:
        if self.image is None or not self.new_image:
            self._warn("Capture or open a new image first.")
            return
        screen = self.screen
        if screen is not None:
            if not self.confirm_change(
                f"Replace the saved image of '{screen.name}' with this one?"
            ):
                return
        else:
            size = (self.image.shape[1], self.image.shape[0])
            screens = [s for s in self.library.screens.list() if s.resolution == size]
            if not screens:
                self._warn("No saved Screen has the same resolution as this image.")
                return
            screen = self.choose_screen(screens)
            if screen is None:
                return
        try:
            self.library.screens.replace_image(screen.id, encode_png(self.image))
        except (ScreenError, OSError) as exc:
            notify(self, str(exc), "error", status=self.status)
            return
        self.select_screen(screen.id)
        self._done(
            f"Image of '{screen.name}' replaced. Redraw any Button that has changed."
        )

    # ----- step images ----------------------------------------------------------

    def _load_template_bytes(self, name: str) -> bytes | None:
        if name in self.pending_images:
            return self.pending_images[name]
        record = self._step_images().get(name)
        try:
            return record.path.read_bytes() if record is not None else None
        except OSError:
            return None

    def _refresh_step_previews(self, step: VisualStep | None) -> None:
        if self.draft is None or step is None or step.kind not in IMAGE_KINDS:
            self.step_preview_box.hide()
            return
        names = step_templates(self.draft.flow_id, step)
        any_shown = False
        for role, tile in self.step_preview_cards.items():
            name = names.get(role)
            data = self._load_template_bytes(name) if name else None
            if data:
                pixmap = QPixmap.fromImage(QImage.fromData(data))
                self.step_preview_labels[role].setPixmap(
                    pixmap.scaled(
                        64,
                        40,
                        Qt.AspectRatioMode.KeepAspectRatio,
                        Qt.TransformationMode.SmoothTransformation,
                    )
                )
                tile.show()
                any_shown = True
            else:
                self.step_preview_labels[role].clear()
                tile.hide()
        self.step_preview_box.setVisible(any_shown)

    # ----- step settings --------------------------------------------------------

    def _connect_settings(self) -> None:
        """Every change of a setting changes the selected step at once."""

        def setting(name: str, convert=lambda value: value):
            def apply(value) -> None:
                self._edit_step(
                    lambda step, _images: setattr(step, name, convert(value)), name
                )

            return apply

        self.step_name.textEdited.connect(setting("label"))
        self.wait_seconds.valueChanged.connect(setting("seconds"))
        self.step_timeout.valueChanged.connect(setting("timeout"))
        self.threshold.valueChanged.connect(
            setting("threshold", lambda value: round(value, 2))
        )
        self.repeat_count.valueChanged.connect(setting("count"))
        for field in (self.condition_wait, self.retry_wait, self.tap_wait):
            field.valueChanged.connect(setting("wait_limit"))
        self.retry_failure.currentIndexChanged.connect(
            setting("go_on", self.retry_failure.itemData)
        )
        self.key_choice.currentIndexChanged.connect(
            setting("key", self.key_choice.itemData)
        )
        self.flow_choice.currentIndexChanged.connect(
            setting("workflow", lambda index: self.flow_choice.itemData(index) or "")
        )
        self.action.currentIndexChanged.connect(self._action_chosen)
        self.check_other.toggled.connect(lambda on: self._area_toggled("check", on))
        self.has_next.toggled.connect(lambda on: self._area_toggled("next", on))
        for field in (
            self.step_name,
            self.action,
            self.target_select,
            self.wait_seconds,
            self.key_choice,
            self.flow_choice,
            self.repeat_count,
            self.retry_wait,
            self.retry_failure,
            self.condition_wait,
            self.tap_wait,
            self.step_timeout,
            self.threshold,
        ):
            field.installEventFilter(self)

    def eventFilter(self, watched, event) -> bool:
        """Keep the wheel for scrolling and Ctrl+Z for the steps, not the field."""
        ignored = event.type() == QEvent.Type.Wheel or (
            event.type() == QEvent.Type.ShortcutOverride
            and (
                event.matches(QKeySequence.StandardKey.Undo)
                or event.matches(QKeySequence.StandardKey.Redo)
            )
        )
        if ignored:
            event.ignore()
            return True
        return super().eventFilter(watched, event)

    def set_action(self, kind: str) -> None:
        self.action.setCurrentIndex(self.action.findData(kind))

    def _action_chosen(self, index: int) -> None:
        kind = self.action.itemData(index)
        records = self._step_images()
        if self._edit_step(
            lambda step, images: self._change_kind(step, images, kind, records)
        ):
            self.boxes = {}
            self._draw_roles()

    def _area_toggled(self, role: str, on: bool) -> None:
        def change(step: VisualStep, _images: dict[str, bytes]) -> None:
            if role == "next":
                step.has_next = on
                return
            target = self._step_buttons(step, self._step_images()).get(ROLE_TARGET)
            step.has_check = on
            if step.kind == "tap_point" and target is not None:
                # Without a separate check, the step looks for its target.
                if on:
                    step.refs.pop("check", None)
                else:
                    step.refs["check"] = target.ref

        if not self._edit_step(change):
            return
        step = self._selected_step()
        if on and self._missing_role(step, self._images()) == role:
            self.set_draw_role(role)
        elif not on and self.draw_role == role:
            self.set_draw_role(NEW_BUTTON)

    def _show_step(self) -> None:
        """Show the selected step in the settings."""
        with self._reading_once():
            self._show_settings(self._selected_step())

    def _show_settings(self, step: VisualStep | None) -> None:
        self.no_settings_box.setVisible(step is None)
        self.inspector.setVisible(step is not None)
        if step is None:
            title, text = "No step is selected", "Select a step to change it."
            if self.draft is None:
                text = "Open or create a flow to add and edit steps."
            elif not self.draft.items:
                text = "Add a step to see its settings here."
            elif len(self.step_list.path()) > 1:
                title, text = self._describe_nested(self.step_list.path())
            elif self._selected() >= 0:
                title = "This step was not made here"
                text = "It is kept as it is. You can move, disable, or delete it."
            self._set_settings_hint(title, text)
            path = self.step_list.path()
            self.nested_edit_button.setVisible(
                len(path) > 1 and isinstance(path[-1], int)
            )
            self.nested_add_button.setVisible(
                len(path) > 1 and isinstance(path[-1], str)
            )
            self._refresh_step_previews(None)
            self._draw_roles()
            return
        kind = step.kind
        self._loading = True
        try:
            if self.step_name.text() != step.label:
                self.step_name.setText(step.label)
            self.set_action(kind)
            self.wait_seconds.setValue(step.seconds)
            self.key_choice.setCurrentIndex(self.key_choice.findData(step.key))
            if kind == "run_flow":
                self._refresh_flow_choice(step.workflow)
            self.repeat_count.setValue(step.count)
            self.step_timeout.setValue(step.timeout)
            self.condition_wait.setValue(step.wait_limit)
            self.retry_wait.setValue(step.wait_limit)
            self.retry_failure.setCurrentIndex(int(step.go_on))
            self.tap_wait.setValue(step.wait_limit)
            self.threshold.setValue(step.threshold)
            self.check_other.setChecked(self._checks_other(step, self._step_images()))
            self.has_next.setChecked(step.has_next)
        finally:
            self._loading = False
        for branch, button, title in (
            (step.then_steps, self.edit_then_button, "Then"),
            (step.else_steps, self.edit_else_button, "Else"),
            (step.repeat_steps, self.repeat_button, "Steps"),
        ):
            button.setText(f"{title}: {len(branch)} step(s) · Edit")
        path = self.step_list.path()
        nested = self._is_nested()
        self.inside_label.setVisible(nested)
        self.form_button.setVisible(nested)
        if nested:
            self.inside_label.setText(self._describe_nested(path)[1])
        self._show_fields(step)
        images = self._images()
        problem = self._step_problem(step, images)
        self.problem_label.setText(problem)
        self.problem_label.setVisible(bool(problem))
        if self._missing_role(step, images) in ("check", "next"):
            self.advanced_button.setChecked(True)
        self._refresh_step_previews(step)
        self._draw_roles()

    def _set_settings_hint(self, title: str, text: str) -> None:
        self.no_settings_box.findChild(QLabel, "emptyTitle").setText(title)
        self.no_settings_box.findChild(QLabel, "hint").setText(text)

    def _show_fields(self, step: VisualStep) -> None:
        """Show only the settings that the action needs."""
        kind = step.kind
        taps, has_image = kind in TAP_KINDS, kind in IMAGE_KINDS
        # A nested tap has one time for its target and one for the next screen.
        nested_tap = taps and self._is_nested()
        shows_timeout = kind not in ("condition", "retry") and (not nested_tap or step.has_next)
        self.step_timeout_label.setText(
            "Next screen" if nested_tap else "Wait up to"
        )
        self.target_label.setText("Until" if kind == "retry" else "Target")
        self.count_label.setText("Tries" if kind == "retry" else "Number of times")
        for widgets, shown in (
            ((self.key_label, self.key_choice), kind == "press_key"),
            ((self.no_check_hint,), kind in UNCHECKED_KINDS),
            ((self.condition_box,), kind == "condition"),
            ((self.nested_tap_hint,), nested_tap and not step.wait_limit),
            ((self.tap_wait_label, self.tap_wait), nested_tap),
            ((self.step_timeout_label, self.step_timeout), shows_timeout),
            (
                (self.threshold_label, self.threshold),
                not (nested_tap and kind == "tap_point"),
            ),
            (
                (self.own_area_label, self.role_buttons[ROLE_TARGET]),
                not self._is_nested(),
            ),
            ((self.repeat_box,), kind in REPEAT_KINDS),
            (self.retry_fields, kind == "retry"),
            ((self.wait_label, self.wait_seconds), kind == "wait"),
            ((self.flow_label, self.flow_choice), kind == "run_flow"),
            (
                (self.target_label, self.target_select, self.advanced_button),
                has_image,
            ),
            ((self.advanced_box,), has_image and self.advanced_button.isChecked()),
            ((self.check_other, self.role_buttons["check"]), taps),
            ((self.has_next, self.role_buttons["next"]), taps),
        ):
            for widget in widgets:
                widget.setVisible(shown)
        if self.draw_role != NEW_BUTTON and not (
            taps or (has_image and self.draw_role == ROLE_TARGET)
        ):
            self.set_draw_role(NEW_BUTTON)
        self._name_advanced_changes()

    def _target_chosen(self, index: int) -> None:
        ref = self.target_select.itemData(index)
        button = next((b for b in self.screen_buttons if b.ref == ref), None)
        if button is not None and self.run_worker is None:
            self._choose_button(ROLE_TARGET, button)

    def _refresh_targets(self, records: dict[str, Template]) -> None:
        """List the Screen's Buttons and show the target of the selected step."""
        step = self._selected_step()
        target = self._step_buttons(step, records).get(ROLE_TARGET)
        self.target_select.clear()
        for button in self.screen_buttons:
            self.target_select.addItem(button.name, button.ref)
        self.target_select.setCurrentIndex(
            self.target_select.findData(target.ref) if target is not None else -1
        )
        if target is not None:
            text = target.label
        elif step is not None and not self._needs_target(step):
            image = records.get(step.refs.get("target", step.refs.get("check")))
            if step.kind == "tap_point":
                text = f"{step.point[0]}, {step.point[1]}"
            elif image is not None:
                text = image.label
            else:
                text = "Area drawn for this step"
        elif self.screen_buttons:
            text = "Choose a Button…"
        else:
            text = "Draw or select a Button"
        self.target_select.setPlaceholderText(text)

    def _show_advanced(self, shown: bool) -> None:
        self.advanced_box.setVisible(shown)
        self.advanced_button.setArrowType(
            Qt.ArrowType.DownArrow if shown else Qt.ArrowType.RightArrow
        )

    def _name_advanced_changes(self, *_args) -> None:
        """Name the settings that differ from the defaults, since they can be hidden."""
        changes = []
        kind = self.action.currentData()
        taps = kind in TAP_KINDS
        if kind not in IMAGE_KINDS:
            self.advanced_summary.hide()
            return
        if taps and self.check_other.isChecked():
            changes.append("screen check")
        if taps and self.has_next.isChecked():
            changes.append("next screen")
        nested_tap = not self.tap_wait.isHidden()
        if nested_tap and self.tap_wait.value() != DEFAULT_WAIT:
            time = self.tap_wait.value()
            changes.append(f"wait {time:g} s" if time else "checks once")
        if (
            not self.step_timeout.isHidden()
            and self.step_timeout.value() != DEFAULT_WAIT
        ):
            waits_for = "wait for next screen" if nested_tap else "wait"
            changes.append(f"{waits_for} {self.step_timeout.value():g} s")
        if (
            not self.threshold.isHidden()
            and round(self.threshold.value(), 2) != SCREEN_THRESHOLD
        ):
            changes.append(f"threshold {self.threshold.value():.2f}")
        self.advanced_summary.setText(" · ".join(changes))
        self.advanced_summary.setVisible(bool(changes))

    def _callable_flows(self, *, builtin: bool) -> dict[str, str]:
        """Names of the flows the open flow can run without calling itself."""
        entries = [e for e in self.workflows.list() if e.workflow]
        blocked = {self.draft.flow_id} if self.draft is not None else set()
        calls = {
            e.workflow.id: workflow_refs(e.workflow.model_dump(mode="json")["steps"])
            for e in entries
        }
        while found := {i for i, refs in calls.items() if refs & blocked} - blocked:
            blocked |= found
        return {
            e.workflow.id: e.workflow.name
            for e in entries
            if e.workflow.id not in blocked and (builtin or not e.builtin)
        }

    def _refresh_flow_choice(self, selected: str | None) -> None:
        try:
            flows = self._callable_flows(builtin=False)
        except OSError:
            flows = {}
        self.flow_choice.clear()
        for flow_id, name in flows.items():
            self.flow_choice.addItem(f"{name} · {flow_id}", flow_id)
        if selected and selected not in flows:
            self.flow_choice.addItem(selected, selected)
        self.flow_choice.setCurrentIndex(
            self.flow_choice.findData(selected) if selected else -1
        )
        self.flow_choice.setPlaceholderText(
            "Choose a flow…" if flows else "No other saved flows"
        )

    def _form_choices(self) -> dict:
        """The images and flows that the forms for nested steps offer."""
        template_names = {name: name for name in self.pending_images}
        workflow_ids: list[str] = []
        try:
            template_names.update({t.ref: t.label for t in self.templates.list()})
            workflow_ids = sorted(self._callable_flows(builtin=True))
        except OSError:
            pass
        return {
            "template_names": dict(
                sorted(template_names.items(), key=lambda item: item[1].casefold())
            ),
            "workflow_ids": workflow_ids,
        }

    def _edit_steps(self, title: str, current: list[dict]) -> list[dict]:
        """Edit the steps inside another step; return `current` if cancelled."""
        dialog = StepOrderDialog(
            current, self, allow_empty=True, **self._form_choices()
        )
        dialog.setWindowTitle(title)
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
        return dialog.steps() if accepted else current

    def _edit_branch(self, name: str) -> None:
        """Edit the steps inside the selected step, held in the field `name`."""
        step = self._selected_step()
        if step is None:
            return
        title = {
            "then_steps": "Then steps",
            "else_steps": "Else steps",
            "repeat_steps": "Steps to repeat",
        }[name]
        steps = self._edit_steps(title, getattr(step, name))
        self._edit_step(lambda edited, _images: setattr(edited, name, list(steps)))

    # ----- steps inside a step --------------------------------------------------

    def _branch(self, path: StepPath) -> list[dict]:
        """The branch that holds the nested step at a path."""
        return nested_at(self.draft.items[path[0]], path[1:-1])

    def _is_enabled(self, path: StepPath) -> bool:
        item = self.draft.items[path[0]]
        if len(path) > 1:
            return nested_at(item, path[1:]).get("enabled", True)
        if isinstance(item, LockedStep):
            return item.data.get("enabled", True)
        return item.enabled

    def _describe_nested(self, path: StepPath) -> tuple[str, str]:
        """A title and a text for the settings of a nested row."""
        around = self.step_list.item(path[0]).text(0).splitlines()[0]
        if isinstance(path[-1], str):
            title = branches(nested_at(self.draft.items[path[0]], path[1:-1]))[path[-1]]
            return title, f"Steps inside {around}"
        step = nested_at(self.draft.items[path[0]], path[1:])
        return describe_step(step, *self.step_names()), f"Inside {around}"

    def _change_nested(
        self, change: Callable[[list[dict]], None], branch: StepPath, select: StepPath
    ) -> bool:
        """Change the list of steps in a branch, then select a row."""
        step = self.draft.items[branch[0]]
        if self.run_worker is not None or not isinstance(step, VisualStep):
            return False
        with self._reading_once():
            if self._apply_change(
                step, lambda edited, _: change(nested_at(edited, branch[1:])), "", None
            ):
                self.step_list.select(select)
                self._update_step_actions()
                return True
        return False

    def _row_double_clicked(self, *_args) -> None:
        if self._selected_step() is None:
            self._edit_nested()

    def _ask_nested_step(self, step: dict, title: str) -> dict | None:
        dialog = StepEditor(step, self, **self._form_choices())
        dialog.setWindowTitle(title)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return None
        return dialog.result_step

    def _edit_nested(self, *_args) -> None:
        """Edit the selected nested step in a form."""
        path = self.step_list.path()
        if len(path) < 2 or isinstance(path[-1], str) or self.run_worker is not None:
            return
        step = self._ask_nested_step(self._branch(path)[path[-1]], "Edit step")
        if step is not None:
            self._change_nested(
                lambda steps: steps.__setitem__(path[-1], step), path[:-1], path
            )

    def _insert_step(self, kind: str, offset: int) -> None:
        """Insert a step before (0) or after (1) the selected one."""
        path = self.step_list.path()
        if len(path) > 1:
            self._add_nested(kind, offset)
        else:
            self.add_step(kind, self._selected() + offset)

    def _add_nested(self, kind: str, offset: int = 1) -> None:
        """Add a step to the selected branch, next to the selected step if any."""
        path = self.step_list.path()
        if isinstance(path[-1], str):
            branch = path
            at = len(nested_at(self.draft.items[path[0]], path[1:]))
        else:
            branch, at = path[:-1], path[-1] + offset
        number = self.draft.items[path[0]].number
        blank = {"id": next(new_step_ids(self.draft, number))}
        step = VisualStep(
            number=0,
            kind=kind,
            count=self._new_count(kind),
            wait_limit=self._new_wait(kind, nested=True),
        )

        def add(new: VisualStep) -> bool:
            data = nested_data(new, blank)
            return self._change_nested(
                lambda steps: steps.insert(at, data), branch, (*branch, at)
            )

        if self.unused_button is not None and kind in IMAGE_KINDS:
            ready = deepcopy(step)
            self._use_button(
                ready, ROLE_TARGET, self.unused_button, self._step_images()
            )
            if not add(ready):  # it says why the Button cannot be used
                add(step)
                return
            step = ready
        elif not add(step):
            return
        self.status.setText(
            self._step_problem(step, self._images()) or "Step added. Save to keep it."
        )

    def _duplicate_nested(self, path: StepPath) -> None:
        copy = deepcopy(self._branch(path)[path[-1]])
        ids = new_step_ids(self.draft, self.draft.items[path[0]].number)
        for step in walk_steps([copy]):
            step["id"] = next(ids)
        at = path[-1] + 1
        self._change_nested(
            lambda steps: steps.insert(at, copy), path[:-1], (*path[:-1], at)
        )

    def _move_selected(self, delta: int) -> None:
        path = self.step_list.path()
        if len(path) < 2:
            self.move_step(self._selected(), delta)
            return
        if isinstance(path[-1], str):
            return
        at = path[-1] + delta
        if 0 <= at < len(self._branch(path)):
            self._change_nested(
                lambda steps: steps.insert(at, steps.pop(path[-1])),
                path[:-1],
                (*path[:-1], at),
            )

    def toggle_step(self) -> None:
        """Disable the selected step, so that runs skip it, or enable it again."""
        path = self.step_list.path()
        if not path or isinstance(path[-1], str) or self.run_worker is not None:
            return
        enabled = not self._is_enabled(path)

        def change(step: dict) -> None:
            step.pop("enabled", None)
            if not enabled:
                step["enabled"] = False

        item = self.draft.items[path[0]]
        if len(path) > 1:
            self._change_nested(lambda steps: change(steps[path[-1]]), path[:-1], path)
        elif isinstance(item, VisualStep):
            self._edit_step(lambda step, _images: setattr(step, "enabled", enabled))
        else:
            self._remember()
            locked = deepcopy(item)
            change(locked.data)
            self.draft.items[path[0]] = locked
            self.dirty = True
            self._update_row(path[0])
        self._update_step_actions()
        self._done(f"Step {'enabled' if enabled else 'disabled'}. Save to keep it.")

    # ----- changing a step ------------------------------------------------------

    def _is_nested(self) -> bool:
        """Whether a step inside another step is selected."""
        path = self.step_list.path()
        return len(path) > 1 and isinstance(path[-1], int)

    @staticmethod
    def _new_count(kind: str) -> int:
        return 3 if kind == "retry" else 2

    @staticmethod
    def _new_wait(kind: str, *, nested: bool) -> float:
        """The `wait_limit` of a step that gets this action."""
        if kind in ("condition", "retry"):
            return CONDITION_WAIT
        return DEFAULT_WAIT if nested and kind in TAP_KINDS else 0.0

    def _nested_settings(self, data: dict) -> VisualStep | None:
        """A nested step for the settings, unless they cannot show its values."""
        step = nested_visual(data)
        if step is None:
            return None
        shown = {
            "wait": [(self.wait_seconds, step.seconds)],
            "condition": [
                (self.condition_wait, step.wait_limit),
                (self.threshold, step.threshold),
            ],
            "retry": [
                (self.retry_wait, step.wait_limit),
                (self.threshold, step.threshold),
            ],
            "wait_image": [
                (self.step_timeout, step.timeout),
                (self.threshold, step.threshold),
            ],
            "tap_image": [
                (self.tap_wait, step.wait_limit),
                (self.step_timeout, step.timeout),
                (self.threshold, step.threshold),
            ],
            "tap_point": [
                (self.tap_wait, step.wait_limit),
                (self.step_timeout, step.timeout),
            ],
        }.get(step.kind, [])
        fits = all(
            field.minimum() <= value <= field.maximum()
            and round(value, field.decimals()) == value
            for field, value in shown
        )
        return step if fits else None

    def _selected_step(self) -> VisualStep | None:
        """The selected step; None for a heading or a step that needs the form."""
        index = self._selected()
        if self._is_nested():
            path = self.step_list.path()
            return self._nested_settings(self._branch(path)[path[-1]])
        if len(self.step_list.path()) > 1:
            return None
        if self.draft is None or not 0 <= index < len(self.draft.items):
            return None
        item = self.draft.items[index]
        return item if isinstance(item, VisualStep) else None

    def _edit_step(
        self,
        change: Callable[[VisualStep, dict[str, bytes]], None],
        key: str = "",
        *,
        size: tuple[int, int] | None = None,
    ) -> bool:
        """Change the selected step; `change` also fills in the images it adds.

        Changes in a row with the same `key` are undone together. `size` is the
        size of the screenshot that a new area or Button is on.
        """
        step = self._selected_step()
        if self._loading or step is None or self.run_worker is not None:
            return False
        path = self.step_list.path()
        if self._is_nested():

            def change_inside(edited: VisualStep, images: dict[str, bytes]) -> None:
                branch, at = nested_at(edited, path[1:-1]), path[-1]
                nested = nested_visual(branch[at])
                change(nested, images)
                branch[at] = nested_data(nested, branch[at])

            with self._reading_once():
                return self._apply_change(
                    self.draft.items[path[0]], change_inside, key, size
                )
        with self._reading_once():
            return self._apply_change(step, change, key, size)

    def _apply_change(self, step: VisualStep, change, key: str, size) -> bool:
        edited, images = deepcopy(step), {}
        try:
            change(edited, images)
            resolution = self.draft.resolution
            if size or (edited.refs, edited.nested) != (step.refs, step.nested):
                resolution = self._resolution_with(edited, images, size)
        except (ValueError, OSError) as exc:
            self._warn(str(exc))
            self._show_step()
            return False
        if edited == step and not images:
            return False
        self._remember(f"{step.number}:{key}" if key else "")
        index = self._selected()
        self.draft.items[index] = edited
        self.draft.resolution = resolution
        self.pending_images.update(images)
        self.dirty = True
        self._update_row(index)
        self._show_step()
        return True

    def _step_buttons(
        self, step: VisualStep | None, records: dict[str, Template]
    ) -> dict[str, Template]:
        """The saved Buttons that a step uses, by role."""
        if step is None or step.kind not in IMAGE_KINDS:
            return {}
        names = step_templates(self.draft.flow_id, step)
        found = {
            role: records[name]
            for role, name in names.items()
            if name in records and records[name].rect is not None
        }
        if step.kind in ("wait_image", "condition", "retry"):
            return {ROLE_TARGET: found["check"]} if "check" in found else {}
        if step.kind == "tap_point" and "check" in found:
            check = found["check"]
            target = next(
                (
                    button
                    for button in (check, *records.values())
                    if button.rect is not None
                    and button.screen == check.screen
                    and box_center(*button.rect) == step.point
                ),
                None,
            )
            if target is not None:
                found[ROLE_TARGET] = target
                if target.ref == check.ref:
                    del found["check"]
        return found

    def _checks_other(self, step: VisualStep, records: dict[str, Template]) -> bool:
        """Whether a tap looks for something other than its target first."""
        if step.kind == "tap_point" and not step.has_check:
            return {"target", "check"} <= self._step_buttons(step, records).keys()
        return step.kind in TAP_KINDS and step.has_check

    def _use_button(
        self,
        step: VisualStep,
        role: str,
        button: Template,
        records: dict[str, Template],
    ) -> None:
        if role == "next":
            step.has_next = True
            step.refs["next"] = button.ref
            return
        if role == "check":
            target = self._step_buttons(step, records).get(ROLE_TARGET)
            step.has_check = target is None or target.ref != button.ref
            step.refs["check"] = button.ref
            return
        if step.kind not in TAP_KINDS:
            step.refs["check"] = button.ref
            step.roi = self._search_area(button)
            return
        screen = self.library.screens.get(button.screen)
        separate = self._checks_other(step, records)
        check = records.get(step.refs.get("check"))
        if step.kind == "tap_image":
            step.refs["target"] = button.ref
            step.roi = self._search_area(button)
        else:
            step.point = box_center(*button.rect)
        if separate and (
            "check" not in step.refs
            or (
                check is not None
                and check.screen == button.screen
                and check.ref != button.ref
            )
        ):
            step.has_check = True  # keep the check that the step already has
            return
        marker = next((b for b in records.values() if b.key == screen.marker), None)
        if marker is None or not screen.marker or marker.ref == button.ref:
            marker = None
        step.has_check = marker is not None
        if marker is not None:
            step.refs["check"] = marker.ref
        elif step.kind == "tap_point":
            step.refs["check"] = button.ref
        else:
            step.refs.pop("check", None)

    def _use_area(
        self,
        step: VisualStep,
        images: dict[str, bytes],
        role: str,
        png: bytes,
        rect: Rect,
    ) -> None:
        """Give a step its own image, cut from the screenshot."""
        separate = self._checks_other(step, self._step_images())
        own = role
        if role == ROLE_TARGET:
            step.roi = None
            if step.kind == "tap_point":
                step.point = box_center(*rect)
                step.has_check = separate
                if separate:
                    return
            if step.kind != "tap_image":
                own = "check"
        elif role == "check":
            step.has_check = True
        else:
            step.has_next = True
        step.refs.pop(own, None)
        images[template_name(self.draft.flow_id, step.number, own)] = png

    def _change_kind(
        self,
        step: VisualStep,
        images: dict[str, bytes],
        kind: str,
        records: dict[str, Template],
    ) -> None:
        """Change the action, and keep the target when the new action has one."""
        separate = self._checks_other(step, records)
        target = self._step_buttons(step, records).get(ROLE_TARGET)
        own = None
        if target is None and step.kind in IMAGE_KINDS:
            role = ROLE_TARGET if step.kind == "tap_image" else "check"
            if role not in step.refs and not (step.kind == "tap_point" and separate):
                own = self._load_template_bytes(
                    template_name(self.draft.flow_id, step.number, role)
                )
        both_tap = kind in TAP_KINDS and step.kind in TAP_KINDS
        both_repeat = kind in REPEAT_KINDS and step.kind in REPEAT_KINDS
        kept = {"next"} | ({"check"} if separate else set())
        step.refs = {r: n for r, n in step.refs.items() if both_tap and r in kept}
        step.kind = kind
        step.label = ""
        step.roi = step.point = None
        step.has_check = both_tap and separate
        step.has_next = both_tap and step.has_next
        if not both_tap:
            step.wait_limit = self._new_wait(kind, nested=self._is_nested())
        step.count, step.go_on = self._new_count(kind), False
        step.then_steps, step.else_steps = [], []
        if not both_repeat:
            step.repeat_steps = []
        if kind not in IMAGE_KINDS:
            return
        if target is not None:
            self._use_button(step, ROLE_TARGET, target, records)
        elif own is not None:
            if kind == "tap_point" and ROLE_TARGET not in self.boxes:
                return  # where the image was cut from is not known
            rect = self.boxes.get(ROLE_TARGET, (0, 0, 0, 0))
            self._use_area(step, images, ROLE_TARGET, own, rect)

    def _search_area(self, button: Template) -> Rect | None:
        if button.rect is None:
            return None
        return search_area(
            button.rect, self.library.screens.get(button.screen).resolution
        )

    # ----- unfinished steps -----------------------------------------------------

    def _images(self) -> set[str]:
        """Names of the images that steps can use, saved or not."""
        return self._step_images().keys() | self.pending_images.keys()

    def _missing_role(
        self, step: VisualStep, images: Collection[str], *, own_only: bool = False
    ) -> str:
        """The first area that a step still needs."""
        if step.kind == "tap_point" and step.point is None:
            return ROLE_TARGET
        for role, name in step_templates(self.draft.flow_id, step).items():
            if name in images or (own_only and role in step.refs):
                continue
            is_target = step.kind not in TAP_KINDS or (
                step.kind == "tap_point" and role == "check" and not step.has_check
            )
            return ROLE_TARGET if is_target else role
        return ""

    def _needs_target(self, step: VisualStep) -> bool:
        return (
            step.kind in IMAGE_KINDS
            and self._missing_role(step, self._images()) == ROLE_TARGET
        )

    def _step_problem(
        self, step: VisualStep, images: Collection[str], *, own_only: bool = False
    ) -> str:
        """What a step still needs before it can run.

        With `own_only`, images that belong to a deleted Button are not reported.
        """
        if step.kind == "run_flow" and not step.workflow:
            return "Choose a flow to run."
        if step.kind == "repeat" and not step.repeat_steps:
            return "Add at least one step to repeat."
        missing = self._missing_role(step, images, own_only=own_only)
        if step.kind == "retry":
            if missing:
                return "Choose Until: click a Button on the image or draw one."
            return "" if step.repeat_steps else "Add at least one step to try."
        return {
            "": "",
            ROLE_TARGET: "Choose a Target: click a Button on the image or draw one.",
            "check": "Draw the screen check, or click a Button for it.",
            "next": "Draw the next screen, or click a Button for it.",
        }[missing]

    def _nested_problem(
        self, data: dict, images: Collection[str], *, own_only: bool = False
    ) -> str:
        step = nested_visual(data)
        return self._step_problem(step, images, own_only=own_only) if step else ""

    def _first_problem(
        self, step: VisualStep, images: Collection[str], *, own_only: bool = False
    ) -> tuple[BranchPath, str]:
        """What a step, or a step inside it, still needs, and where."""
        if problem := self._step_problem(step, images, own_only=own_only):
            return (), problem
        for path, data in steps_inside(step):
            if problem := self._nested_problem(data, images, own_only=own_only):
                return path, problem
        return (), ""

    def _show_unfinished_step(self) -> bool:
        """Select the first step that cannot be saved yet, and say what it needs."""
        images = self._images()
        for index, item in enumerate(self.draft.items):
            if not isinstance(item, VisualStep):
                continue
            inside, problem = self._first_problem(item, images, own_only=True)
            if problem:
                self.step_list.select((index, *inside))
                where = "A step inside step" if inside else "Step"
                self._warn(f"{where} {item.number:02d} is not finished. {problem}")
                return True
        return False

    def _has_screen_steps(self, *, but: int = 0) -> bool:
        """Whether finished steps, other than number `but`, depend on the screen."""
        images = self._images()
        return any(
            isinstance(item, LockedStep)
            or (
                item.number != but
                and item.kind not in ("wait", "run_flow", *UNCHECKED_KINDS)
                and not self._step_problem(item, images)
            )
            for item in self.draft.items
        )

    def _resolution_with(
        self,
        step: VisualStep,
        images: Collection[str] = (),
        image_size: tuple[int, int] | None = None,
    ) -> tuple[int, int] | None:
        """The flow's resolution once a step has these Buttons and new images."""
        current = self.draft.resolution
        names = step_templates(self.draft.flow_id, step)
        used = set(names.values()) | template_refs(step.nested)
        records = self._step_images()
        sizes = {
            self.library.screens.get(records[name].screen).resolution
            for name in used & records.keys()
            if records[name].key
        }
        if image_size is not None:
            sizes.add(image_size)
        if not sizes:
            return current
        if len(sizes) > 1:
            raise ValueError("All areas of a step must have the same resolution.")
        (size,) = sizes
        # Images that the step already had were made for the current resolution.
        own = {n for r, n in names.items() if r not in step.refs} - set(images)
        if current not in (None, size) and (
            own & self._images() or self._has_screen_steps(but=step.number)
        ):
            raise ValueError(
                f"This flow uses {current[0]} × {current[1]}, but the screenshot is "
                f"{size[0]} × {size[1]}. Create a new flow for the other resolution."
            )
        return size

    # ----- undo -----------------------------------------------------------------

    def _snapshot(self) -> Snapshot:
        return Snapshot(
            list(self.draft.items),
            self.draft.resolution,
            self.draft.timeout,
            dict(self.pending_images),
            self.step_list.path(),
            frozenset(self.deleted),
        )

    def _remember(self, key: str = "", before: Snapshot | None = None) -> None:
        """Keep the state before a change; changes with the same key are one."""
        if key and key == self._undo_key:
            return
        self._undo_key = key
        self.undo_stack.append(before or self._snapshot())
        del self.undo_stack[:-MAX_UNDO]
        self.redo_stack.clear()
        self._show_undo()

    def _clear_undo(self) -> None:
        self.undo_stack.clear()
        self.redo_stack.clear()
        self.deleted.clear()
        self.trash.clear()
        self._undo_key = ""
        self._show_undo()

    def _show_undo(self) -> None:
        self.undo_button.setEnabled(bool(self.undo_stack) and self.run_worker is None)

    def undo(self) -> None:
        self._restore(self.undo_stack, self.redo_stack)

    def redo(self) -> None:
        self._restore(self.redo_stack, self.undo_stack)

    def _restore(self, source: list[Snapshot], other: list[Snapshot]) -> None:
        if not source or self.draft is None or self.run_worker is not None:
            return
        other.append(self._snapshot())
        state = source.pop()
        self.draft.items = list(state.items)
        self.draft.resolution = state.resolution
        self.draft.timeout = state.timeout
        self.pending_images = dict(state.images)
        self._set_deleted(state.deleted)
        self.flow_timeout.setValue(state.timeout)
        self.dirty = True
        self._undo_key = ""
        self._render_steps(state.selected)
        self._show_undo()

    def _keep_images_for_undo(self) -> None:
        """Saving replaces and deletes images, so keep the ones Undo can need."""
        if not self.undo_stack and not self.redo_stack:
            return
        saved = {
            record.ref: record.path.read_bytes()
            for record in self._saved_images().values()
            if is_builder_template(self.draft.flow_id, record.ref)
            and record.path.is_file()
        }
        for state in (*self.undo_stack, *self.redo_stack):
            for name, data in saved.items():
                state.images.setdefault(name, data)

    # ----- adding steps ---------------------------------------------------------

    def _new_number(self, extra: int = 0) -> int:
        """A number whose image names are not in use, not even by a deleted step."""
        return next_number(self.draft, extra, self._images())

    def add_step(self, kind: str, at: int | None = None) -> None:
        """Add a main step at a position, or a step after the selected one."""
        if not self._flow_is_open():
            return
        if at is None and len(self.step_list.path()) > 1:
            self._add_nested(kind)
            return
        try:
            step = VisualStep(
                number=self._new_number(),
                kind=kind,
                count=self._new_count(kind),
                wait_limit=self._new_wait(kind, nested=False),
            )
        except ValueError as exc:
            self._warn(str(exc))
            return
        resolution, refused = self.draft.resolution, ""
        if self.unused_button is not None and kind in IMAGE_KINDS:
            empty = deepcopy(step)
            try:
                self._use_button(
                    step, ROLE_TARGET, self.unused_button, self._step_images()
                )
                resolution = self._resolution_with(step)
            except (ValueError, OSError) as exc:
                step, refused = empty, str(exc)
        selected = self._selected()
        if at is None:
            at = selected + 1 if selected >= 0 else len(self.draft.items)
        self._remember()
        self.draft.items.insert(at, step)
        self.draft.resolution = resolution
        self.dirty = True
        self._render_steps(at)
        if refused:
            self._warn(refused)
        else:
            self.status.setText(
                self._step_problem(step, self._images())
                or f"Step {step.number:02d} added. Save to keep it."
            )

    # ----- steps of other flows ---------------------------------------------------

    def _usable_images(self) -> set[str]:
        return {
            ref for ref, record in self._step_images().items() if record.path.is_file()
        }

    @staticmethod
    def _missing_part(
        data: list[dict], images: Collection[str], flows: Collection[str]
    ) -> str:
        """What saved steps refer to that no longer exists."""
        if any(ref not in images for ref in template_refs(data)):
            return "An image is missing."
        if any(name not in flows for name in workflow_refs(data)):
            return "The flow it runs is missing."
        return ""

    def step_choices(self) -> list[FlowChoices]:
        """The steps of the other saved flows, and why some cannot be added."""
        records = self._step_images()
        usable = self._usable_images()
        labels, flows = self.step_names()
        callable_flows = self._callable_flows(builtin=True)
        needed = self.draft.resolution if self._has_screen_steps() else None

        def problem(data: list[dict], resolution: tuple[int, int] | None) -> str:
            if missing := self._missing_part(data, usable, flows):
                return missing
            if workflow_refs(data) - callable_flows.keys():
                return "This flow would run itself."
            if uses_screen(data) and self._has_screen_steps() and resolution != needed:
                if resolution is None:
                    return "Its flow has no recorded resolution."
                return f"Made for {resolution[0]} × {resolution[1]}."
            return ""

        result = []
        for entry in self.workflows.list():
            workflow = entry.workflow
            if workflow is None or entry.builtin or workflow.id == self.draft.flow_id:
                continue
            draft = from_workflow(workflow)
            choices = []
            for item in draft.items:
                title = self._step_title(item, labels, flows)
                if isinstance(item, LockedStep):
                    choices.append(
                        StepChoice(
                            workflow.id,
                            item,
                            title,
                            QIcon(),
                            "This step was not made in Build Flow.",
                        )
                    )
                    continue
                data = step_data(workflow.id, item)
                choices.append(
                    StepChoice(
                        workflow.id,
                        item,
                        title,
                        self._thumbnail(workflow.id, item, records, {}),
                        problem(data, draft.resolution),
                        uses_screen(data),
                        draft.resolution,
                    )
                )
            result.append((workflow.id, workflow.name, choices))
        return sorted(result, key=lambda flow: flow[1].casefold())

    def _ask_copies(self) -> None:
        if not self._flow_is_open():
            return
        try:
            flows = self.step_choices()
        except OSError as exc:
            self._error(f"Cannot read workflows: {exc}")
            return
        if not flows:
            self._warn("No other saved flow has steps to add.")
            return
        dialog = StepPickerDialog(flows, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.add_copies(dialog.chosen())

    def add_copies(self, choices: list[StepChoice]) -> None:
        """Copy steps of other flows after the selected step."""
        if self.draft is None or not choices:
            return
        resolution = next((c.resolution for c in choices if c.uses_screen), None)
        if not self._insert_copies([(c.flow_id, c.step) for c in choices], resolution):
            return
        count = len(choices)
        self._done(
            f"{count} {'step' if count == 1 else 'steps'} added. Save to keep "
            f"{'it' if count == 1 else 'them'}."
        )

    def duplicate_step(self) -> None:
        index = self._selected()
        path = self.step_list.path()
        if len(path) > 1:
            if isinstance(path[-1], int):
                self._duplicate_nested(path)
            return
        if self.draft is None or not 0 <= index < len(self.draft.items):
            self._warn("Select a step to duplicate.")
            return
        item = self.draft.items[index]
        if not isinstance(item, VisualStep):
            self._warn("Steps not made here cannot be duplicated.")
            return
        if problem := self._first_problem(item, self._images())[1]:
            self._warn(f"Finish this step before you duplicate it. {problem}")
            return
        if self._insert_copies([(self.draft.flow_id, item)], None):
            self._done(f"Step {item.number:02d} duplicated. Save to keep the copy.")

    def _insert_copies(
        self,
        steps: list[tuple[str, VisualStep]],
        resolution: tuple[int, int] | None,
    ) -> bool:
        """Copy steps, each with the ID of its flow, below the selected step."""
        try:
            copies, images = self._copy_steps(
                steps, self.draft.flow_id, self.pending_images, first=self._new_number()
            )
        except (OSError, ValueError) as exc:
            self._error(f"Not added: {exc}")
            return False
        self._remember()
        if resolution is not None and not self._has_screen_steps():
            self.draft.resolution = resolution
            if self.image is None:
                self.set_target_resolution(resolution)
        selected = self._selected()
        at = selected + 1 if selected >= 0 else len(self.draft.items)
        self.draft.items[at:at] = copies
        self.pending_images.update(images)
        self.dirty = True
        self._render_steps(at + len(copies) - 1)
        return True

    def _copy_steps(
        self,
        steps: list[tuple[str, VisualStep]],
        flow_id: str,
        pending: Mapping[str, bytes],
        *,
        first: int,
    ) -> tuple[list[VisualStep], dict[str, bytes]]:
        """Copies for flow `flow_id`, numbered from `first`, and their new images."""
        if first + len(steps) - 1 > MAX_NUMBER:
            raise ValueError(f"A flow can have at most {MAX_NUMBER} builder steps.")
        records = self._step_images()
        private = pending.keys() | {
            ref
            for ref, record in records.items()
            if not record.key and is_builder_template(record.category, record.name)
        }
        copies: list[VisualStep] = []
        images: dict[str, bytes] = {}
        for number, (source_id, source) in enumerate(steps, first):
            step, names = copy_step(source, source_id, flow_id, number, private)
            copies.append(step)
            for new, old in names.items():
                images[new] = (
                    pending[old] if old in pending else records[old].path.read_bytes()
                )
            used = template_refs(step_data(flow_id, step))
            if used - records.keys() - images.keys():
                raise ValueError("An image of these steps is missing.")
        return copies, images

    def _step_selected(self, *_rows) -> None:
        self._undo_key = ""
        self.set_draw_role(NEW_BUTTON)
        self._clear_boxes()
        self._show_step()

    def move_step(self, index: int, delta: int) -> None:
        if self.draft is None:
            return
        target = index + delta
        items = self.draft.items
        if 0 <= index < len(items) and 0 <= target < len(items):
            self._remember()
            items[index], items[target] = items[target], items[index]
            self.dirty = True
            self._render_steps(target)

    def _confirm_delete_step(self) -> None:
        index = self._selected()
        if self.draft is None or not 0 <= index < len(self.draft.items):
            return
        path = self.step_list.path()
        if isinstance(path[-1], str):
            return
        if not self.confirm_delete(self.step_list.currentItem().text(0).splitlines()[0]):
            return
        if len(path) > 1:
            self._change_nested(lambda steps: steps.pop(path[-1]), path[:-1], path)
        else:
            self.delete_step(index)

    def _step_dragged(self, source: int, target: int) -> None:
        if self.draft is None or self.run_worker is not None:
            return
        self._remember()
        self.draft.items.insert(target, self.draft.items.pop(source))
        self.dirty = True
        self._render_steps(target)

    def delete_step(self, index: int) -> None:
        if self.draft is None or not 0 <= index < len(self.draft.items):
            return
        self._remember()
        item = self.draft.items.pop(index)
        if isinstance(item, VisualStep):
            for name in step_templates(self.draft.flow_id, item).values():
                self.pending_images.pop(name, None)
        self.dirty = True
        self._render_steps(min(index, len(self.draft.items) - 1))

    def _selected(self) -> int:
        return self.step_list.currentRow()

    @staticmethod
    def _thumbnail(
        flow_id: str,
        step: VisualStep,
        records: dict[str, Template],
        pending: dict[str, bytes],
    ) -> QIcon:
        if step.kind not in ("tap_image", "tap_point", "wait_image"):
            return QIcon()
        names = step_templates(flow_id, step)
        name = names.get("target") or names.get("check")
        if name is None:
            return QIcon()
        if name in pending:
            return QIcon(QPixmap.fromImage(QImage.fromData(pending[name])))
        return QIcon(str(records[name].path)) if name in records else QIcon()

    @staticmethod
    def _step_detail(
        item: VisualStep, labels: dict[str, str], flows: dict[str, str]
    ) -> str:
        if item.kind == "run_flow":
            return f"Run {flows.get(item.workflow, item.workflow) or 'a flow'}"
        if item.kind == "repeat":
            return f"Repeat {item.count} times"
        if item.kind == "retry":
            image = labels.get(item.refs.get("check"), "image")
            return f"Retry until {image} (max {item.count})"
        if item.kind == "tap_center":
            return "Tap the center of the screen"
        if item.kind == "press_key":
            return f"Press {KEYS.get(item.key, item.key)}"
        if item.kind == "wait":
            return f"Wait {item.seconds:g} s"
        if item.kind == "wait_image":
            return f"Wait for {labels.get(item.refs.get('check'), 'image')}"
        if item.kind == "condition":
            return f"If {labels.get(item.refs.get('check'), 'image')}"
        if item.kind == "tap_point" and item.point is None:
            return ACTIONS[item.kind]
        if item.kind == "tap_image":
            detail = f"Tap {labels.get(item.refs.get('target'), 'image')}"
        else:
            detail = f"Tap at {item.point[0]}, {item.point[1]}"
        return detail + (" → next screen" if item.has_next else "")

    @classmethod
    def _step_title(
        cls,
        item: VisualStep | LockedStep,
        labels: dict[str, str],
        flows: dict[str, str],
    ) -> str:
        if isinstance(item, LockedStep):
            return f"{item.data.get('id')} · {item.data.get('action')}"
        detail = cls._step_detail(item, labels, flows)
        if item.label:
            detail = f"{item.label} ({detail})"
        return f"{item.number:02d} · {detail}"

    @contextmanager
    def _reading_once(self) -> Iterator[None]:
        """Read the saved images once for a change that needs them several times."""
        if self._read_images is not None:
            yield
            return
        self._read_images = self._step_images()
        try:
            yield
        finally:
            self._read_images = None

    def _step_images(self) -> dict[str, Template]:
        if self._read_images is not None:
            return self._read_images
        return {
            ref: t for ref, t in self._saved_images().items() if ref not in self.deleted
        }

    def _saved_images(self) -> dict[str, Template]:
        """Every saved image, also the ones that the unsaved flow has deleted."""
        try:
            return {t.ref: t for t in self.templates.list()}
        except OSError:
            return {}

    def step_names(self) -> tuple[dict[str, str], dict[str, str]]:
        """Names of the images and flows that steps refer to."""
        labels = {ref: record.label for ref, record in self._step_images().items()}
        try:
            entries = self.workflows.list()
        except OSError:
            entries = []
        return labels, {e.workflow.id: e.workflow.name for e in entries if e.workflow}

    def step_overview(self, draft: FlowDraft) -> list[tuple[str, QIcon, bool]]:
        """The title and image of each step of a saved flow, and if it is enabled."""
        records = self._step_images()
        labels, flows = self.step_names()
        return [
            (
                self._step_title(item, labels, flows),
                self._thumbnail(draft.flow_id, item, records, {})
                if isinstance(item, VisualStep)
                else QIcon(),
                item.enabled
                if isinstance(item, VisualStep)
                else item.data.get("enabled", True),
            )
            for item in draft.items
        ]

    def _render_steps(self, select: int | StepPath = ()) -> None:
        """List the steps again and select one of them."""
        with self._reading_once():
            self._fill_steps(select)
            self._step_selected()
        if self._shown_deleted != self.deleted:
            self._refresh_buttons()

    def _refresh_step_rows(self) -> None:
        """List the steps again and keep the selection and the drawn areas."""
        self._fill_steps(self.step_list.path())
        self._show_step()

    def _fill_steps(self, select: int | StepPath) -> None:
        if isinstance(select, int):
            select = (select,) if select >= 0 else ()
        count = len(self.draft.items) if self.draft is not None else 0
        with self.step_list.quiet():
            self.step_list.show_count(count)
            self._update_rows(range(count))
            self.step_list.select(select)
        self._show_pane_content()

    def _update_row(self, index: int) -> None:
        self._update_rows([index])

    def _update_rows(self, indexes: Collection[int]) -> None:
        if not indexes:
            return
        records = self._step_images()
        images = records.keys() | self.pending_images.keys()
        labels = {ref: record.label for ref, record in records.items()}
        items = [self.draft.items[index] for index in indexes]
        needs_flows = any(
            isinstance(item, LockedStep) or item.kind == "run_flow" or item.nested
            for item in items
        )
        flows = self.step_names()[1] if needs_flows else {}
        selected = self.step_list.path()
        with self.step_list.quiet():
            for index in indexes:
                item, row = self.draft.items[index], self.step_list.item(index)
                title = self._step_title(item, labels, flows)
                if isinstance(item, LockedStep):
                    row.show(
                        f"{title} (kept as is)",
                        enabled=item.data.get("enabled", True),
                        muted=True,
                    )
                    continue
                if problem := self._step_problem(item, images):
                    title += f"\n⚠ {problem.partition(':')[0].rstrip('.')}"
                row.show(title, enabled=item.enabled)
                row.setIcon(
                    0,
                    self._thumbnail(
                        self.draft.flow_id, item, records, self.pending_images
                    ),
                )
                row.takeChildren()
                self._add_nested_rows(row, item, labels, flows, images)
            if self.step_list.path() != selected:
                self.step_list.select(selected)

    def _add_nested_rows(
        self,
        row: StepRow,
        step: VisualStep | dict,
        labels: dict[str, str],
        flows: dict[str, str],
        images: Collection[str],
    ) -> None:
        """List the steps inside a step below its row."""
        names = branches(step)
        for name, title in names.items():
            path = (*row.path, name)
            steps = nested_at(step, (name,))
            parent = row
            # One branch with steps needs no heading.
            if len(names) > 1 or not steps:
                parent = StepRow(path)
                parent.show(title if steps else f"{title} · no steps", muted=True)
                row.addChild(parent)
            for position, nested in enumerate(steps):
                child = StepRow((*path, position), nested.get("id", ""))
                title = describe_step(nested, labels, flows)
                if problem := self._nested_problem(nested, images):
                    title += f"\n⚠ {problem.partition(':')[0].rstrip('.')}"
                child.show(title, enabled=nested.get("enabled", True))
                parent.addChild(child)
                self._add_nested_rows(child, nested, labels, flows, images)
            parent.setExpanded(True)
        row.setExpanded(True)

    # ----- running (live) -------------------------------------------------------

    def _build_run_bar(self) -> None:
        self.test_button = QPushButton("Test step")
        self.test_button.clicked.connect(
            lambda: self.test_step(self._selected(), self.step_list.path()[1:])
        )
        self.test_button.setToolTip("Run only the selected step. This sends real taps.")
        self.dry_run_button = QPushButton("Dry run")
        self.dry_run_button.setToolTip(
            "Check the images of the flow on the device without sending taps."
        )
        self.dry_run_button.clicked.connect(lambda: self.run_flow(dry_run=True))
        self.run_button = QPushButton("Run flow")
        self.run_button.setObjectName("primaryButton")
        self.run_button.clicked.connect(lambda: self.run_flow())
        self.stop_button = QPushButton("Stop")
        self.stop_button.setObjectName("dangerButton")
        self.stop_button.setEnabled(False)
        self.stop_button.hide()
        self.stop_button.clicked.connect(self.stop)
        self.elapsed = QLabel("")
        self.diagnostic_button = QPushButton("View failure image")
        self.diagnostic_button.hide()
        self.diagnostic_button.clicked.connect(self.view_diagnostic)
        self.run_bar.addWidget(self.status, 1)
        for widget in (
            self.elapsed,
            self.diagnostic_button,
            self.test_button,
            self.dry_run_button,
            self.run_button,
            self.stop_button,
        ):
            self.run_bar.addWidget(widget)
        self.edit_controls += [self.test_button, self.dry_run_button, self.run_button]
        self.timer = QTimer(self)
        self.timer.setInterval(200)
        self.timer.timeout.connect(self._tick)

    @property
    def busy(self) -> bool:
        return self.run_worker is not None or (
            self.adb_worker is not None and self.adb_worker.isRunning()
        )

    def cancel(self) -> None:
        self.stop()
        if self.adb_worker is not None:
            self.adb_worker.requestInterruption()

    def _ask_live(self, serial: str) -> bool:
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("Send real taps?")
        box.setText(
            f"This sends real taps to {serial}. Make sure the game is on the "
            "expected screen. The flow stops if a screen check fails."
        )
        box.setStandardButtons(
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel
        )
        box.setDefaultButton(QMessageBox.StandardButton.Cancel)
        return box.exec() == QMessageBox.StandardButton.Yes

    def _can_start(self, status: QLabel) -> str | None:
        if self.busy:
            notify(
                self,
                "Wait for the current device operation or run to finish.",
                "warning",
                status=status,
            )
            return None
        serial = self._device_serial()
        if not serial:
            notify(
                self,
                "Select an online device on Connect first.",
                "warning",
                status=status,
            )
            return None
        if getattr(self.devices, "busy", False) or self.is_other_busy():
            notify(
                self,
                "Another device operation or run is in progress.",
                "warning",
                status=status,
            )
            return None
        return serial

    def _confirmed(self, serial: str, status: QLabel) -> bool:
        if serial in self.confirmed_serials:
            return True
        if not self.confirm_live(serial):
            notify(
                self, "Run cancelled. No input was sent.", "warning", status=status
            )
            return False
        self.confirmed_serials.add(serial)
        return True

    def _adapter(self, paths: dict[str, Path]):
        _, multi_scale = self.preferences()
        executable = self.devices.adb_path.text()
        if self.adapter_factory:
            return self.adapter_factory(executable, paths)
        return AdbVisionDevice(AdbClient(executable), paths, multi_scale=multi_scale)

    def run_flow(self, *, dry_run: bool = False) -> None:
        if self.draft is None:
            notify(self, "Create or open a flow first.", "warning", status=self.status)
            return
        serial = self._can_start(self.status)
        if serial is None:
            return
        if self._flow_is_saved():
            self._run_saved(self.entry_path, serial, self.status, dry_run=dry_run)

    def run_saved_flow(self, path: Path, status: QLabel) -> None:
        """Run the saved version without opening it or changing the editor draft."""
        serial = self._can_start(status)
        if serial is not None:
            self._run_saved(path, serial, status)

    def _flows_by_id(self) -> dict[str, Workflow]:
        flows: dict[str, Workflow] = {}
        for entry in self.workflows.list():
            if entry.workflow:
                if entry.workflow.id in flows:
                    raise DryRunError(f"Duplicate workflow ID: {entry.workflow.id}")
                flows[entry.workflow.id] = entry.workflow
        return flows

    def _called_flows(
        self, steps: list[dict]
    ) -> tuple[dict[str, Path], dict[str, Workflow]]:
        """Images and flows needed by the saved flows that these steps run."""
        paths: dict[str, Path] = {}
        children: dict[str, Workflow] = {}
        names = workflow_refs(steps)
        flows = self._flows_by_id() if names else {}
        for name in sorted(names):
            if name not in flows:
                raise DryRunError(f"Missing workflow: {name}")
            found, below = prepare_dry_run(flows[name], flows, self.templates.list())
            paths |= found
            children |= {name: flows[name], **below}
        if self.draft.flow_id in children:
            raise DryRunError("Recursive workflow reference.")
        return paths, children

    def _run_saved(
        self, path: Path, serial: str, status: QLabel, *, dry_run: bool = False
    ) -> None:
        try:
            root = self.workflows.read(path)
            paths, children = prepare_dry_run(
                root, self._flows_by_id(), self.templates.list()
            )
        except (DryRunError, WorkflowStoreError, OSError, ValueError) as exc:
            notify(self, f"Cannot run: {exc}", "error", status=status)
            return
        if not dry_run and not self._confirmed(serial, status):
            return
        if self._can_start(status) != serial:
            return
        self._start(
            root,
            serial,
            paths,
            children,
            cleanup=None,
            label=f"Dry run of {root.name}" if dry_run else root.name,
            owners=(
                step_owners(self.draft)
                if self.draft is not None and path == self.entry_path and not self.dirty
                else []
            ),
            status=status,
            dry_run=dry_run,
        )

    def test_step(self, index: int, inside: BranchPath = ()) -> None:
        """Run one step, or the nested step at `inside`, even if it is disabled."""
        if self.draft is None or not 0 <= index < len(self.draft.items):
            notify(self, "Select a step to test.", "warning", status=self.status)
            return
        item = self.draft.items[index]
        if not isinstance(item, VisualStep):
            notify(
                self,
                "Steps not made here cannot be tested on their own.",
                "warning",
                status=self.status,
            )
            return
        if inside and isinstance(inside[-1], str):
            self._warn("Select a step to test.")
            return
        images = self._images()
        if not inside:
            problem = self._first_problem(item, images)[1]
        else:
            tested = nested_at(item, inside)
            problem = self._nested_problem(tested, images) or next(
                filter(
                    None,
                    (self._nested_problem(s, images) for _, s in steps_inside(tested)),
                ),
                "",
            )
        if problem:
            self._warn(f"Cannot test: {problem}")
            return
        serial = self._can_start(self.status)
        if serial is None:
            return
        try:
            data = (
                [nested_at(item, inside)]
                if inside
                else step_data(self.draft.flow_id, item)
            )
            data = [{**step, "enabled": True} for step in data]
            workflow = Workflow.model_validate(
                {
                    "id": f"{self.draft.flow_id}__test",
                    "name": "Test step",
                    "timeout": float(self.draft.timeout),
                    "steps": data,
                    "resolution": (
                        list(self.draft.resolution) if self.draft.resolution else None
                    ),
                }
            )
            called, children = self._called_flows(data)
        except (ValueError, OSError) as exc:
            notify(self, f"Cannot test: {exc}", "error", status=self.status)
            return
        names = template_refs(data)
        pending = {n: d for n, d in self.pending_images.items() if n in names}
        try:
            saved = {
                t.ref: t.path
                for t in self.templates.list()
                if t.ref in names - pending.keys()
            }
        except OSError as exc:
            notify(self, f"Cannot read templates: {exc}", "error", status=self.status)
            return
        missing = names - pending.keys() - saved.keys()
        if missing:
            notify(
                self,
                f"Missing image for {', '.join(sorted(missing))}.",
                "warning",
                status=self.status,
            )
            return
        if not self._confirmed(serial, self.status):
            return
        try:
            temporary = write_temp_templates(pending, self.temp_directory)
        except OSError as exc:
            notify(
                self, f"Cannot prepare test images: {exc}", "error", status=self.status
            )
            return
        self._start(
            workflow,
            serial,
            {**called, **saved, **temporary},
            children,
            cleanup=lambda: remove_temp_templates(temporary),
            label=f"Step {item.number:02d}",
            owners=[index] * len(data),
        )

    def _start(
        self,
        workflow,
        serial,
        paths,
        children,
        *,
        cleanup,
        label,
        owners: list[int],
        status: QLabel | None = None,
        dry_run: bool = False,
    ) -> None:
        try:
            adapter = self._adapter(paths)
            poll_interval, _ = self.preferences()
        except (OSError, ValueError) as exc:
            if cleanup:
                cleanup()
            notify(self, f"Cannot run: {exc}", "error", status=status if status is not None else self.status)
            return
        self.diagnostic_record = None
        self.diagnostic_button.hide()
        self.last_outcome = ""
        worker = FlowRunWorker(
            adapter,
            workflow,
            serial,
            children,
            self,
            poll_interval=poll_interval,
            cleanup=cleanup,
            dry_run=dry_run,
        )
        worker.progress.connect(self._progress)
        worker.step_progress.connect(self.step_progress)
        worker.step_progress.connect(self._mark_running)
        worker.outcome.connect(self._outcome)
        worker.diagnostic.connect(self._save_diagnostic)
        worker.finished.connect(self._finished)
        self.run_worker = worker
        self.run_label = label
        self.run_owners = owners
        for widget in self.edit_controls:
            widget.setEnabled(False)
        self._show_undo()
        self._show_selection()
        self.stop_button.setEnabled(True)
        self.stop_button.show()
        self.run_button.hide()
        self.devices.setEnabled(False)
        self.running_changed.emit(True)
        self.started = time.monotonic()
        self._tick()
        self._report_activity("running", f"{label} running on {serial}.")
        logger.info(
            "%s started: %s on %s",
            "Dry run" if dry_run else "Live run",
            workflow.id,
            serial,
        )
        self.timer.start()
        worker.start()

    def stop(self) -> None:
        if self.run_worker is not None and self.stop_button.isEnabled():
            self.run_worker.runner.stop()
            self.stop_button.setEnabled(False)
            message = "Stopping after the current operation…"
            self._report_activity("stopping", message)
            notify(self, message, "info")

    def _tick(self) -> None:
        limit = (
            self.run_worker.workflow.timeout
            if self.run_worker is not None
            else (self.draft.timeout if self.draft is not None else self.flow_timeout.value())
        )
        elapsed = f"{time.monotonic() - self.started:.1f} / {limit:g} s"
        self.elapsed.setText(elapsed)
        self.elapsed_changed.emit(elapsed)

    def _mark_running(self, progress: StepProgress) -> None:
        """Mark the step that runs now in the step list of the open flow."""
        if progress.index >= len(self.run_owners):
            return
        # The list shows a step that runs another flow, but not that flow's steps.
        step = next(
            (s for s, _ in progress.within if isinstance(s, RunWorkflow)), progress.step
        )
        self.step_list.set_running(self.run_owners[progress.index], step.id)

    def _progress(self, step_id: str, action: str, count: int) -> None:
        if self.stop_button.isEnabled():
            self._report_activity("running", f"{self.run_label}: step {step_id} ({action}) · #{count}")

    def _report_activity(self, state: str, message: str) -> None:
        self.status.setText(message)
        self.activity_changed.emit(state, message)

    def _outcome(self, state: str, message: str) -> None:
        self.last_outcome = state
        level = {"completed": "success", "stopped": "info"}.get(state, "error")
        try:
            message = describe_refs(message, self.templates.list())
        except OSError:
            logger.warning("Could not read templates for the run result.")
        self._report_activity(state, strip_paths(message))
        notify(self, message, level)

    def _save_diagnostic(self, data: bytes, step_id: str, reason: str) -> None:
        try:
            record = DiagnosticRecord.from_png(
                data,
                None,
                step_id=step_id,
                reason=describe_refs(reason, self.templates.list()),
            )
        except ValueError:
            logger.warning("Diagnostic screenshot was invalid.")
            return
        try:
            self.diagnostics_directory.mkdir(parents=True, exist_ok=True)
            path = self.diagnostics_directory / f"{uuid4().hex}.png"
            with path.open("xb") as handle:
                handle.write(data)
            record = replace(record, path=path)
        except OSError:
            logger.warning("Could not save diagnostic screenshot.")
        self.diagnostic_record = record
        self.diagnostic_button.show()

    def view_diagnostic(self) -> None:
        if self.diagnostic_record:
            DiagnosticViewer(self.diagnostic_record, self).exec()

    def _finished(self) -> None:
        self.timer.stop()
        self._tick()
        worker, self.run_worker = self.run_worker, None
        self.step_list.set_running(None)
        if worker is not None:
            worker.deleteLater()
        for widget in self.edit_controls:
            widget.setEnabled(True)
        self._show_undo()
        self._show_step()
        self.stop_button.setEnabled(False)
        self.stop_button.hide()
        self.run_button.show()
        self.devices.setEnabled(True)
        self.running_changed.emit(False)
        if not self.busy:
            self.idle.emit()


class FlowRunWorker(QThread):
    progress = Signal(str, str, int)
    step_progress = Signal(object)  # StepProgress
    outcome = Signal(str, str)
    diagnostic = Signal(bytes, str, str)

    def __init__(
        self,
        adapter,
        workflow: Workflow,
        serial: str,
        children: dict[str, Workflow],
        parent=None,
        *,
        poll_interval: float = 0.25,
        cleanup: Callable[[], None] | None = None,
        dry_run: bool = False,
    ) -> None:
        super().__init__(parent)
        self.workflow, self.serial = workflow, serial
        self.cleanup = cleanup
        self.dry_run = dry_run
        self.current_step_id = ""
        self.current_action = ""
        self.input_skipped = False  # a dry run left out input before this step
        self.runner = WorkflowRunner(
            adapter,
            children,
            on_step=self._step_started,
            on_progress=self.step_progress.emit,
            poll_interval=poll_interval,
        )
        if hasattr(adapter, "cancelled") and adapter.cancelled is None:
            adapter.cancelled = lambda: self.runner.stopped

    def _step_started(self, step_id: str, action: str, count: int) -> None:
        if self.dry_run and self.current_action in INPUT_ACTIONS:
            self.input_skipped = True
        self.current_step_id = step_id
        self.current_action = action
        self.progress.emit(step_id, action, count)

    def run(self) -> None:
        try:
            self.runner.run(self.workflow, self.serial, dry_run=self.dry_run)
        except WorkflowStopped:
            self.outcome.emit("stopped", "Stopped. No further input was sent.")
        except Exception as exc:  # noqa: BLE001 - report worker errors without crashing Qt
            if self.runner.last_diagnostic:
                self.diagnostic.emit(
                    self.runner.last_diagnostic, self.current_step_id, str(exc)
                )
            message = f"Stopped on failure: {exc}"
            if self.input_skipped and isinstance(exc, WorkflowError):
                message += (
                    " A dry run sends no taps, so the game stays on the same screen "
                    "and steps for the next screen cannot be found."
                )
            self.outcome.emit("failed", message)
        else:
            self.outcome.emit(
                "completed",
                "Dry run completed. No taps were sent."
                if self.dry_run
                else "Completed.",
            )
        finally:
            if self.cleanup is not None:
                self.cleanup()

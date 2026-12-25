"""Build flows from screenshots: drag boxes, order steps, save, and run live."""

import html
import logging
import re
import time
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

import numpy as np
from numpy.typing import NDArray
from PySide6.QtCore import QLocale, QRect, QRectF, QSize, Qt, QThread, QTimer, Signal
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
    QAbstractItemView,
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
    QListWidget,
    QListWidgetItem,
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
    SCREEN_THRESHOLD,
    UNCHECKED_KINDS,
    FlowDraft,
    LockedStep,
    Role,
    VisualStep,
    box_center,
    copy_step,
    describe_step,
    draft_uses,
    from_workflow,
    is_builder_template,
    move_in_draft,
    next_number,
    normalization_mode,
    search_area,
    step_data,
    step_templates,
    template_name,
    template_refs,
    uses_screen,
    validate_box,
    workflow_refs,
)
from slime_automation.engine.models import KEYS, Workflow
from slime_automation.engine.runner import (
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
from slime_automation.ui.dialogs.diagnostic import DiagnosticRecord, DiagnosticViewer
from slime_automation.ui.dialogs.flow_json import FlowJsonDialog
from slime_automation.ui.dialogs.normalize_image import NormalizeImageDialog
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
from slime_automation.ui.widgets.notifications import Level, notify, strip_paths
from slime_automation.vision.matching import MatchError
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
MAX_BRANCH_LINES = 5
ACTIONS = {
    "tap_image": "Find & Tap",
    "tap_point": "Tap Position",
    "tap_center": "Tap Center",
    "press_key": "Press Key",
    "wait_image": "Wait for Image",
    "wait": "Wait",
    "condition": "Condition",
    "repeat": "Repeat",
    "run_flow": "Run Flow",
}
UNSAVED_FLOW_DATA = "__unsaved__"
INPUT_ACTIONS = ("tap", "tap_template", "swipe", "tap_center", "press_key")


def to_qimage(image: NDArray[np.uint8]) -> QImage:
    return QImage.fromData(encode_png(image), "PNG")


class NewFlowDialog(QDialog):
    """Single-step dialog for creating a flow with inline validation."""

    def __init__(
        self,
        taken_ids: set[str],
        parent=None,
        *,
        title: str = "New flow",
        flow_id: str = "",
        name: str = "",
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(380)
        self._taken = {item.casefold() for item in taken_ids}
        self.flow_id = ""
        self.flow_name = ""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(10)
        heading = QLabel(title)
        heading.setObjectName("sectionTitle")
        layout.addWidget(heading)
        form = QFormLayout()
        form.setSpacing(8)
        self.id_input = QLineEdit(flow_id)
        self.id_input.setPlaceholderText("e.g. daily_predator")
        self.name_input = QLineEdit(name)
        self.name_input.setMaxLength(120)
        self.name_input.setPlaceholderText("Optional display name")
        form.addRow("Flow ID", self.id_input)
        form.addRow("Flow name", self.name_input)
        layout.addLayout(form)
        self.warning = QLabel("")
        self.warning.setWordWrap(True)
        self.warning.setStyleSheet("color: #E06C75; font-size: 12px;")
        self.warning.hide()
        layout.addWidget(self.warning)
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        self.buttons.accepted.connect(self._submit)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        self.id_input.textChanged.connect(self._validate_live)
        self.id_input.setFocus()

    def _error_for(self, raw_id: str) -> str:
        flow_id = raw_id.strip()
        if not flow_id:
            return "Enter a Flow ID (letters, digits, '_' or '-', up to 64)."
        if not re.fullmatch(FLOW_ID_PATTERN, flow_id):
            return "Flow ID must be 1–64 letters, digits, '_' or '-'."
        if flow_id.casefold() in self._taken:
            return f"A workflow with ID '{flow_id}' already exists."
        return ""

    def _validate_live(self, text: str) -> None:
        if not text.strip():
            self.warning.hide()
            return
        error = self._error_for(text)
        if error:
            self.warning.setText(error)
            self.warning.show()
        else:
            self.warning.hide()

    def _submit(self) -> None:
        error = self._error_for(self.id_input.text())
        if error:
            self.warning.setText(error)
            self.warning.show()
            self.id_input.setFocus()
            return
        self.flow_id = self.id_input.text().strip()
        self.flow_name = self.name_input.text().strip() or self.flow_id
        self.accept()


class FitCropView(CropView):
    """Crop view that fits by default and supports zoom in/out, 100%, and pan."""

    clicked = Signal(int, int)

    def __init__(self, image: QImage) -> None:
        super().__init__(image)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.setMinimumSize(360, 160)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.fit_mode = True
        self.hand = False

    def set_hand(self, on: bool) -> None:
        """Let the left button move the image instead of drawing on it."""
        self.hand = on
        self._show_cursor()

    def _show_cursor(self) -> None:
        if self.panning:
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
        if self.hand and event.button() == Qt.MouseButton.LeftButton:
            self.origin = self.last = event.position().toPoint()
            self.panning = True
        else:
            super().mousePressEvent(event)
        self._show_cursor()

    def mouseReleaseEvent(self, event) -> None:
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
        self.picks: dict[str, Template] = {}
        self.current_button: Template | None = None
        self.redrawing: Template | None = None
        self._marker_picked = False
        self._loaded_roles: set[str] = set()  # settings copied from the selected step
        self.cond_then: list[dict] = []
        self.cond_else: list[dict] = []
        self.repeat_steps: list[dict] = []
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
        self.refresh()
        self._refresh_screens()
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
        self.flow_select = QComboBox()
        self.flow_select.setMinimumContentsLength(10)
        self.flow_select.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.flow_select.activated.connect(self._flow_selected)
        self.new_button = QPushButton("New flow")
        self.new_button.clicked.connect(self._ask_new_flow)
        self.flow_menu_button = self._more_button(
            "Flow settings and actions",
            ("Flow settings…", self._edit_flow_settings),
            ("Rename…", self._rename_flow),
            ("Duplicate…", self._ask_duplicate_flow),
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
        self.flow_timeout.setRange(1, 3600)
        self.flow_timeout.setDecimals(0)
        self.flow_timeout.setValue(600)
        self.flow_timeout.setSuffix(" s")
        self.flow_timeout.setMinimumWidth(96)
        self.flow_timeout.valueChanged.connect(self._timeout_changed)
        self.flow_settings, flow_settings = self._settings_dialog("Flow settings")
        limit = QFormLayout()
        limit.addRow("Time limit", self.flow_timeout)
        flow_settings.addLayout(limit)
        limit_hint = QLabel("A run stops with an error when it takes longer than this.")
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
        self.add_from_flow_button = QPushButton("Add from flow…")
        self.add_from_flow_button.setToolTip(
            "Copy steps of other saved flows after the selected step."
        )
        self.add_from_flow_button.clicked.connect(self._ask_copies)
        steps_header.addWidget(self.add_from_flow_button)
        left.addLayout(steps_header)
        self.step_list = QListWidget()
        self.step_list.setObjectName("stepList")
        self.step_list.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.step_list.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.step_list.currentRowChanged.connect(self._step_selected)
        self.step_list.model().rowsMoved.connect(self._steps_reordered)
        self.step_list.setIconSize(QSize(52, 34))
        # Keep the end of a long row: it names the Button.
        self.step_list.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.step_list.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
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
            "Choose an action on the right, click a Button on the image if the "
            "action needs one, then click Add step.",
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
            "Click a Button to use it. Drag to move the image. "
            "The middle mouse button always moves it."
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
            "Edit Button",
            ("Rename…", self._rename_button),
            ("Redraw area", self._start_redraw),
            ("Use as this Screen's marker", self._use_as_marker),
            ("Delete", self._delete_button),
        )
        button_row.addWidget(self.size_button)
        button_row.addWidget(self.pick_label, 1)
        button_row.addStretch()
        button_row.addWidget(self.button_menu_button)
        image_box.addLayout(button_row)
        self._show_image_controls()
        splitter.addWidget(image_card)

        settings_card, settings = self._card()
        settings_card.setObjectName("builderPane")
        settings.addWidget(self._section("Step settings"))
        self.step_name = QLineEdit()
        self.step_name.setPlaceholderText("Optional step name (e.g. Open Daily)")
        self._loaded_name = ""  # the name of the selected step, not of a new one
        self.step_name.textEdited.connect(self._name_typed)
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
        self.edit_then_button.clicked.connect(lambda: self._edit_branch("then"))
        self.edit_else_button = QPushButton("Else: 0 step(s) · Edit")
        self.edit_else_button.clicked.connect(lambda: self._edit_branch("else"))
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
        repeat_label = QLabel("Number of times")
        self.repeat_count = QSpinBox()
        self.repeat_count.setLocale(QLocale.c())
        self.repeat_count.setRange(1, 100)
        self.repeat_count.setValue(2)
        repeat_label.setBuddy(self.repeat_count)
        self.repeat_button = QPushButton("Steps: 0 step(s) · Edit")
        self.repeat_button.clicked.connect(self._edit_repeat)
        for widget in (repeat_label, self.repeat_count, self.repeat_button):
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
        for spin in (self.step_timeout, self.threshold):
            spin.setMinimumWidth(110)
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
        for role, field, tip in (
            ("check", self.check_other, "the screen check"),
            ("next", self.has_next, "the next screen"),
            (ROLE_TARGET, QLabel("Area for this step only"), "this step only"),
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
        limits.addWidget(QLabel("Wait up to"), 0, 0)
        limits.addWidget(self.step_timeout, 0, 1)
        limits.addWidget(QLabel("Threshold"), 1, 0)
        limits.addWidget(self.threshold, 1, 1)
        advanced.addLayout(limits)
        self.advanced_box.hide()
        settings.addWidget(self.advanced_box)
        for changed in (
            self.check_other.toggled,
            self.has_next.toggled,
            self.step_timeout.valueChanged,
            self.threshold.valueChanged,
        ):
            changed.connect(self._name_advanced_changes)
        self.action.currentIndexChanged.connect(self._action_changed)
        self._action_changed()
        self.check_other.clicked.connect(lambda: self._loaded_roles.discard("check"))
        self.has_next.clicked.connect(lambda: self._loaded_roles.discard("next"))

        self.step_preview_box = QWidget()
        self.step_preview_box.setObjectName("cardSection")
        preview_outer = QVBoxLayout(self.step_preview_box)
        preview_outer.setContentsMargins(0, 4, 0, 0)
        preview_outer.setSpacing(6)
        preview_hint = QLabel(
            "Images of the selected step. To replace one, draw its area in "
            "Advanced settings, then click Update selected step."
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

        self.step_buttons = QWidget()
        self.step_buttons.setObjectName("cardSection")
        step_buttons = QVBoxLayout(self.step_buttons)
        self.add_button = QPushButton("Add step")
        self.add_button.setObjectName("primaryButton")
        self.add_button.clicked.connect(self.add_step)
        self.update_button = QPushButton("Update selected step")
        self.update_button.clicked.connect(self.update_step)
        step_buttons.addWidget(self.add_button)
        step_buttons.addWidget(self.update_button)
        settings.addStretch(1)
        self.inspector = QScrollArea()
        self.inspector.setWidgetResizable(True)
        self.inspector.setWidget(settings_card)
        # The step buttons stay visible while the settings scroll.
        settings_pane, pane = self._card()
        settings_pane.setObjectName("builderPane")
        settings_pane.setMinimumWidth(245)
        pane.setContentsMargins(0, 0, 0, 0)
        pane.addWidget(self.inspector, 1)
        self.no_settings_box = self._empty_state(
            "Step settings", "Open or create a flow to add and edit steps."
        )
        pane.addWidget(self.no_settings_box, 1)
        step_buttons.setContentsMargins(14, 0, 14, 12)
        pane.addWidget(self.step_buttons)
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
            self.add_from_flow_button,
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
            self.repeat_button,
            self.add_button,
            self.update_button,
        ]

    def _build_step_actions(self) -> None:
        """Step commands: the right-click menu of the list and its shortcuts."""
        self.duplicate_action = QAction("Duplicate", self)
        self.duplicate_action.setShortcut("Ctrl+D")
        self.duplicate_action.triggered.connect(self.duplicate_step)
        self.up_action = QAction("Move up", self)
        self.up_action.setShortcut("Alt+Up")
        self.up_action.triggered.connect(lambda: self.move_step(self._selected(), -1))
        self.down_action = QAction("Move down", self)
        self.down_action.setShortcut("Alt+Down")
        self.down_action.triggered.connect(lambda: self.move_step(self._selected(), 1))
        self.delete_action = QAction("Delete", self)
        self.delete_action.setShortcuts(
            [QKeySequence(Qt.Key.Key_Delete), QKeySequence(Qt.Key.Key_Backspace)]
        )
        self.delete_action.triggered.connect(self._confirm_delete_step)
        self.step_actions = (
            self.duplicate_action,
            self.up_action,
            self.down_action,
            self.delete_action,
        )
        for action in self.step_actions:
            action.setShortcutContext(Qt.ShortcutContext.WidgetShortcut)
            action.setShortcutVisibleInContextMenu(True)
            self.step_list.addAction(action)
        self.step_list.setContextMenuPolicy(Qt.ContextMenuPolicy.ActionsContextMenu)
        self.step_list.currentRowChanged.connect(self._update_step_actions)

    def _update_step_actions(self, *_args) -> None:
        row, count = self._selected(), self.step_list.count()
        self.duplicate_action.setEnabled(row >= 0)
        self.delete_action.setEnabled(row >= 0)
        self.up_action.setEnabled(row > 0)
        self.down_action.setEnabled(0 <= row < count - 1)

    def _show_pane_content(self) -> None:
        """Show the steps and their settings, or how to start without them."""
        has_flow = self.draft is not None
        has_steps = has_flow and bool(self.draft.items)
        self.no_flow_box.setVisible(not has_flow)
        self.no_steps_box.setVisible(has_flow and not has_steps)
        self.step_list.setVisible(has_steps)
        self.steps_hint.setVisible(has_steps)
        self.add_from_flow_button.setVisible(has_flow)
        self.no_settings_box.setVisible(not has_flow)
        self.inspector.setVisible(has_flow)
        self.step_buttons.setVisible(has_flow)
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
        self.button_menu_button.setVisible(self.current_button is not None)

    # ----- flows ----------------------------------------------------------------

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self.busy:
            self.refresh()

    def refresh(self) -> None:
        current = self.entry_path
        self.flow_select.clear()
        self.flow_select.addItem("Select a flow…", None)
        try:
            local = [e for e in self.workflows.list() if not e.builtin]
        except OSError as exc:
            notify(self, f"Cannot read workflows: {exc}", "error", status=self.status)
            return
        for entry in local:
            if entry.workflow:
                self.flow_select.addItem(
                    f"{entry.workflow.name} · {entry.workflow.id}", str(entry.path)
                )
        for entry in local:
            if not entry.workflow:
                self.flow_select.addItem(f"{entry.path.name} (cannot be read)")
                row = self.flow_select.count() - 1
                self.flow_select.setItemData(
                    row, entry.error, Qt.ItemDataRole.ToolTipRole
                )
                self.flow_select.model().item(row).setEnabled(False)
        self._refresh_flow_choice(self.flow_choice.currentData())
        if self.draft is not None and current is None:
            self._show_unsaved_in_select()
        elif current is not None:
            index = self.flow_select.findData(str(current))
            if index >= 0:
                self.flow_select.setCurrentIndex(index)
            elif not current.exists():
                # Deleted on another page. Keep the draft so it can be saved again.
                self.entry_path = None
                self.expected = None
                self.dirty = True
                self._show_unsaved_in_select()

    def _show_unsaved_in_select(self) -> None:
        if self.draft is None:
            return
        label = f"{self.draft.name} · {self.draft.flow_id} (unsaved)"
        index = self.flow_select.findData(UNSAVED_FLOW_DATA)
        if index >= 0:
            self.flow_select.setItemText(index, label)
        else:
            self.flow_select.insertItem(1, label, UNSAVED_FLOW_DATA)
            index = 1
        self.flow_select.setCurrentIndex(index)

    def _remove_unsaved_from_select(self) -> None:
        index = self.flow_select.findData(UNSAVED_FLOW_DATA)
        if index >= 0:
            self.flow_select.removeItem(index)

    def _flow_selected(self, index: int) -> None:
        path = self.flow_select.itemData(index)
        if not path or path == UNSAVED_FLOW_DATA:
            return
        if Path(path) != self.entry_path:
            self.open_flow(Path(path))
            if self.entry_path != Path(path):
                self._restore_flow_selection()

    def _restore_flow_selection(self) -> None:
        if self.entry_path is not None:
            index = self.flow_select.findData(str(self.entry_path))
        elif self.draft is not None:
            index = self.flow_select.findData(UNSAVED_FLOW_DATA)
        else:
            index = 0
        self.flow_select.setCurrentIndex(max(index, 0))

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
        self.draft = FlowDraft(flow_id=flow_id, name=name or flow_id, items=[])
        self.entry_path = None
        self.expected = None
        self.pending_images = {}
        self.dirty = True
        self._reset_step_editor()
        self.flow_timeout.setValue(self.draft.timeout)
        self._show_unsaved_in_select()
        self._render_steps()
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
        self._reset_step_editor()
        self.flow_timeout.setValue(self.draft.timeout)
        self._remove_unsaved_from_select()
        index = self.flow_select.findData(str(path))
        if index >= 0:
            self.flow_select.setCurrentIndex(index)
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
        self._reset_step_editor()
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
        self.refresh()
        self._render_steps()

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
        self.redrawing = None
        self.boxes = {}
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
        self.boxes = {}
        self.picks = {}
        if self._marker_picked:
            self.check_other.setChecked(False)
            self._marker_picked = False
        self._draw_roles()

    def _reset_step_editor(self) -> None:
        self._clear_boxes()
        self._load_name("")
        self.cond_then = []
        self.cond_else = []
        self.repeat_steps = []
        self._update_branch_labels()
        self._refresh_flow_choice(None)
        self._refresh_step_previews(None)

    def set_box(self, role: str, rect: Rect) -> None:
        self.boxes[role] = tuple(int(v) for v in rect)
        self.picks.pop(role, None)
        self._area_chosen()
        self._draw_roles()

    def _draw_roles(self) -> None:
        """Outline the areas chosen for the step that is being edited."""
        if self.view is not None:
            scene = self.view.scene()
            for item in self.box_items.values():
                scene.removeItem(item)
            self.box_items = {}
            shown = dict(self.boxes)
            if self.screen is not None:
                for role, button in self.picks.items():
                    if button.screen == self.screen.id:
                        shown[role] = button.rect
            for role, rect in shown.items():
                pen = QPen(QColor(BOX_COLOURS[role]), 3)
                pen.setCosmetic(True)
                item = scene.addRect(QRectF(QRect(*rect)), pen)
                item.setZValue(3)
                self.box_items[role] = item
        chosen = [
            f"{ROLE_LABELS[role]}: {button.label}"
            for role, button in self.picks.items()
        ]
        self.pick_label.setText(
            " · ".join(chosen) or "Click a Button to use it in the step."
        )
        self._show_button_menu()
        self._refresh_targets()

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
        self.screen_buttons = (
            self.library.buttons(self.screen.id) if self.screen is not None else []
        )
        records = {t.id: t for t in self.templates.list()}
        self.picks = {
            role: records[button.id]
            for role, button in self.picks.items()
            if button.id in records
        }
        if self.current_button is not None:
            self.current_button = records.get(self.current_button.id)
        if self.view is None:
            self._refresh_targets()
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

    def _clicked(self, x: int, y: int) -> None:
        if self.run_worker is not None:
            return
        hits = [
            button
            for button in self.screen_buttons
            if QRect(*button.rect).contains(x, y)
        ]
        if not hits:
            self.status.setText("No Button here. Drag to create one.")
            return
        button = min(hits, key=lambda b: b.rect[2] * b.rect[3])
        role = self.draw_role
        self.set_draw_role(NEW_BUTTON)
        self._choose_button(ROLE_TARGET if role == NEW_BUTTON else role, button)

    def _choose_button(self, role: str, button: Template) -> None:
        self._pick(role, button)
        self._use_role(role)
        users = self._users(button)
        self.status.setText(
            f"{button.label} · "
            + (f"used by {', '.join(users)}" if users else "not used by any flow")
        )

    def _pick(self, role: str, button: Template) -> None:
        self.current_button = button
        self.boxes.pop(role, None)
        self.picks[role] = button
        self._area_chosen()
        if role == ROLE_TARGET:
            if self._marker_picked:
                self.picks.pop("check", None)
                self.check_other.setChecked(False)
                self._marker_picked = False
            marker = next(
                (b for b in self.screen_buttons if b.key == self.screen.marker), None
            )
            if (
                marker is not None
                and marker.key != button.key
                and "check" not in self.picks
                and "check" not in self.boxes
            ):
                self.picks["check"] = marker
                self.check_other.setChecked(True)
                self._marker_picked = True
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
            else:
                role = self.draw_role
                self.set_box(role, rect)
                self._use_role(role)
                self.set_draw_role(NEW_BUTTON)
        except (ValueError, OSError) as exc:
            self._warn(str(exc))

    def _create_button(self, rect: Rect) -> None:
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
            self.screen, name, rect, encode_png(crop(self.image, rect))
        )
        self._refresh_buttons()
        self._pick(ROLE_TARGET, button)
        self._done(f"Button '{button.label}' saved. Add it as a step or keep drawing.")

    def _chosen_button(self) -> Template | None:
        if self.current_button is None:
            self._warn("Click a Button on the Screen first.")
        return self.current_button

    def _users(self, button: Template) -> list[str]:
        """Names of saved flows, and the open flow, that use the Button."""
        names = {e.workflow.id: e.workflow.name for e in self.library.uses(button)}
        if self.draft is not None and draft_uses(self.draft, self.library.area(button)):
            names[self.draft.flow_id] = self.draft.name
        return list(names.values())

    def _start_redraw(self) -> None:
        button = self._chosen_button()
        if button is None:
            return
        if self.screen is None or button.screen != self.screen.id:
            self._warn("Open the Screen of this Button first.")
            return
        self.set_draw_role(NEW_BUTTON)
        self.draw_tool.setChecked(True)
        self.redrawing = button
        self.status.setText(f"Drag the new area for '{button.label}'.")

    def _move_button(self, button: Template, rect: Rect) -> None:
        validate_box(rect, (self.image.shape[1], self.image.shape[0]))
        users = self._users(button)
        if not self.confirm_change(
            f"Change the area and image of '{button.label}'?\n\n"
            + (f"Flows that use it: {', '.join(users)}" if users else "No flow uses it.")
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
                button, rect, encode_png(crop(self.image, rect))
            )
        except ButtonUpdateError as exc:
            updated, error = exc.updated, exc
        saved_open_flow = self.entry_path in [entry.path for entry in updated]
        if self.draft is not None and (error is None or saved_open_flow):
            move_in_draft(self.draft, area, rect, self.screen.resolution)
            if saved_open_flow and in_sync:
                self.expected = self.entry_path.read_bytes()
            self._refresh_step_rows()
        self._refresh_buttons()
        if error is not None:
            notify(self, str(error), "error", status=self.status)
        else:
            self._done(f"'{button.label}' updated in {len(updated)} saved flow(s).")

    def _refresh_step_rows(self) -> None:
        """Redraw the step list without resetting the step being edited."""
        self.step_list.blockSignals(True)
        self._render_steps(self._selected())
        self.step_list.blockSignals(False)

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
                lambda: f"Renamed to '{self.library.rename(button, name).label}'."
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

    def _delete_button(self) -> None:
        button = self._chosen_button()
        if button is None or not self.confirm_delete(button.label):
            return

        def apply() -> str:
            self._refuse_if_open_flow_uses(button)
            self.library.delete(button)
            if self.screen is not None:
                self.screen = self.library.screens.get(self.screen.id)
            return f"Deleted '{button.label}'."

        self._library_action(apply)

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

    def _crop_png(self, role: str) -> bytes:
        rect = self.boxes.get(role)
        if rect is None:
            if role == ROLE_TARGET:
                raise ValueError("Choose a Target or draw the tap area first.")
            self.advanced_button.setChecked(True)
            raise ValueError(f"Draw the {ROLE_LABELS[role].lower()} box first.")
        validate_box(rect, (self.image.shape[1], self.image.shape[0]))
        return encode_png(crop(self.image, rect))

    def _load_template_bytes(self, name: str) -> bytes | None:
        if name in self.pending_images:
            return self.pending_images[name]
        try:
            for record in self.templates.list():
                if record.ref == name:
                    return record.path.read_bytes()
        except OSError:
            pass
        return None

    def _refresh_step_previews(self, step: VisualStep | None) -> None:
        if self.draft is None or step is None or step.kind == "wait":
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

    def set_action(self, kind: str) -> None:
        self.action.setCurrentIndex(self.action.findData(kind))

    def _taps(self) -> bool:
        return self.action.currentData() in ("tap_image", "tap_point")

    def _load_name(self, name: str) -> None:
        self.step_name.setText(name)
        self._loaded_name = name

    def _name_typed(self, _text: str) -> None:
        self._loaded_name = ""

    def _drop_loaded_name(self) -> None:
        """Do not give the selected step's name to another step."""
        if self.step_name.text() == self._loaded_name:
            self._load_name("")

    def _action_changed(self, *_args) -> None:
        kind = self.action.currentData()
        self._drop_loaded_name()
        for widget in (self.key_label, self.key_choice):
            widget.setVisible(kind == "press_key")
        self.no_check_hint.setVisible(kind in UNCHECKED_KINDS)
        has_image = kind in IMAGE_KINDS
        self.condition_box.setVisible(kind == "condition")
        self.repeat_box.setVisible(kind == "repeat")
        for widget in (self.wait_label, self.wait_seconds):
            widget.setVisible(kind == "wait")
        for widget in (self.flow_label, self.flow_choice):
            widget.setVisible(kind == "run_flow")
        for widget in (self.target_label, self.target_select, self.advanced_button):
            widget.setVisible(has_image)
        self.advanced_box.setVisible(has_image and self.advanced_button.isChecked())
        for role, field in (("check", self.check_other), ("next", self.has_next)):
            field.setVisible(self._taps())
            self.role_buttons[role].setVisible(self._taps())
        if self.draw_role != NEW_BUTTON and not (
            self._taps() or (has_image and self.draw_role == ROLE_TARGET)
        ):
            self.set_draw_role(NEW_BUTTON)
        self.step_timeout.setEnabled(kind != "condition")
        self._name_advanced_changes()

    def _area_chosen(self) -> None:
        """An area belongs to a step that looks at the screen."""
        if self.action.currentData() not in IMAGE_KINDS:
            self.set_action("tap_image")

    def _target_chosen(self, index: int) -> None:
        ref = self.target_select.itemData(index)
        button = next((b for b in self.screen_buttons if b.ref == ref), None)
        if button is not None and self.run_worker is None:
            self._choose_button(ROLE_TARGET, button)

    def _refresh_targets(self) -> None:
        """List the Screen's Buttons and show the one chosen for the step."""
        picked = self.picks.get(ROLE_TARGET)
        self.target_select.clear()
        for button in self.screen_buttons:
            self.target_select.addItem(button.name, button.ref)
        self.target_select.setCurrentIndex(
            self.target_select.findData(picked.ref) if picked is not None else -1
        )
        if picked is not None:
            text = picked.label
        elif ROLE_TARGET in self.boxes:
            text = "Area drawn for this step"
        elif current := self._current_target():
            text = f"Current: {current}"
        elif self.screen_buttons:
            text = "Choose a Button…"
        else:
            text = "No Buttons on this Screen"
        self.target_select.setPlaceholderText(text)

    def _current_target(self) -> str | None:
        """What the selected step looks for or taps, before any change."""
        index = self._selected()
        if self.draft is None or not 0 <= index < len(self.draft.items):
            return None
        step = self.draft.items[index]
        if not isinstance(step, VisualStep) or step.kind not in IMAGE_KINDS:
            return None
        try:
            records = {t.ref: t for t in self.templates.list()}
        except OSError:
            return None
        if step.kind == "tap_point":
            check = records.get(step.refs.get("check"))
            for button in records.values():
                if (
                    check is not None
                    and button.rect is not None
                    and button.screen == check.screen
                    and box_center(*button.rect) == step.point
                ):
                    return button.label
            return f"{step.point[0]}, {step.point[1]}"
        ref = step.refs.get("target" if step.kind == "tap_image" else "check")
        return records[ref].label if ref in records else "image of this step"

    def _show_advanced(self, shown: bool) -> None:
        self.advanced_box.setVisible(shown)
        self.advanced_button.setArrowType(
            Qt.ArrowType.DownArrow if shown else Qt.ArrowType.RightArrow
        )

    def _name_advanced_changes(self, *_args) -> None:
        """Name the settings that differ from the defaults, since they can be hidden."""
        changes = []
        if self.action.currentData() not in IMAGE_KINDS:
            self.advanced_summary.hide()
            return
        if self._taps() and self.check_other.isChecked():
            changes.append("screen check")
        if self._taps() and self.has_next.isChecked():
            changes.append("next screen")
        if self.step_timeout.isEnabled() and self.step_timeout.value() != DEFAULT_WAIT:
            changes.append(f"wait {self.step_timeout.value():g} s")
        if round(self.threshold.value(), 2) != SCREEN_THRESHOLD:
            changes.append(f"threshold {self.threshold.value():.2f}")
        self.advanced_summary.setText(" · ".join(changes))
        self.advanced_summary.setVisible(bool(changes))

    def _use_role(self, role: str) -> None:
        """Turn on the setting that an area chosen on the image needs."""
        if role == "check":
            self.check_other.setChecked(True)
        elif role == "next":
            self.has_next.setChecked(True)

    def _update_branch_labels(self) -> None:
        self.edit_then_button.setText(f"Then: {len(self.cond_then)} step(s) · Edit")
        self.edit_else_button.setText(f"Else: {len(self.cond_else)} step(s) · Edit")
        self.repeat_button.setText(f"Steps: {len(self.repeat_steps)} step(s) · Edit")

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

    def _edit_steps(self, title: str, current: list[dict]) -> list[dict]:
        """Edit the steps inside another step; return `current` if cancelled."""
        template_names = {name: name for name in self.pending_images}
        workflow_ids: list[str] = []
        try:
            template_names.update({t.ref: t.label for t in self.templates.list()})
            workflow_ids = sorted(self._callable_flows(builtin=True))
        except OSError:
            pass
        dialog = StepOrderDialog(
            current,
            self,
            allow_empty=True,
            template_names=dict(
                sorted(template_names.items(), key=lambda item: item[1].casefold())
            ),
            workflow_ids=workflow_ids,
        )
        dialog.setWindowTitle(title)
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
        return dialog.steps() if accepted else current

    def _edit_branch(self, branch: str) -> None:
        if branch == "then":
            self.cond_then = self._edit_steps("Then steps", self.cond_then)
        else:
            self.cond_else = self._edit_steps("Else steps", self.cond_else)
        self._update_branch_labels()

    def _edit_repeat(self) -> None:
        self.repeat_steps = self._edit_steps("Steps to repeat", self.repeat_steps)
        self._update_branch_labels()

    def _build_step(
        self, number: int, existing: VisualStep | None = None
    ) -> tuple[VisualStep, dict[str, bytes]]:
        if self.draft is None:
            raise ValueError("Create or open a flow first.")
        kind = self.action.currentData()
        if kind not in IMAGE_KINDS:
            step = VisualStep(
                number=number, kind=kind, label=self.step_name.text().strip()
            )
            if kind == "wait":
                step.seconds = self.wait_seconds.value()
            elif kind == "run_flow":
                step.workflow = self.flow_choice.currentData() or ""
            elif kind == "press_key":
                step.key = self.key_choice.currentData()
            elif kind == "repeat":
                step.count = self.repeat_count.value()
                step.repeat_steps = list(self.repeat_steps)
            step_data(self.draft.flow_id, step)  # report anything that is missing
            return step, {}
        if not self._taps():
            step = VisualStep(
                number=number,
                kind="wait_image",
                timeout=self.step_timeout.value(),
                threshold=round(self.threshold.value(), 2),
                label=self.step_name.text().strip(),
            )
            if self.action.currentData() == "condition":
                step = replace(
                    step,
                    kind="condition",
                    timeout=DEFAULT_WAIT,
                    then_steps=list(self.cond_then),
                    else_steps=list(self.cond_else),
                )
            button = self.picks.get("target") or self.picks.get("check")
            if button is not None:
                step.refs["check"] = button.ref
                step.roi = self._search_area(button)
                return step, {}
            name = step_templates(self.draft.flow_id, step)["check"]
            for role in ("target", "check"):
                if role in self.boxes:
                    if self.image is None:
                        raise ValueError("Open a screenshot first.")
                    return step, {name: self._crop_png(role)}
            if existing is not None and existing.kind in IMAGE_KINDS:
                # The step may have been a tap: keep the image it looked for.
                old = step_templates(self.draft.flow_id, existing)
                role = "target" if "target" in old else "check"
                if role in existing.refs:
                    step.refs["check"] = existing.refs[role]
                    step.roi = existing.roi
                    return step, {}
                kept = self._load_template_bytes(old[role])
                if kept is not None:
                    return step, {name: kept}
            if self.image is None:
                raise ValueError("Open a screenshot first.")
            raise ValueError("Choose a Target or draw the image to look for first.")
        point_mode = self.action.currentData() == "tap_point"
        step = VisualStep(
            number=number,
            kind="tap_point" if point_mode else "tap_image",
            timeout=self.step_timeout.value(),
            threshold=round(self.threshold.value(), 2),
            has_check=self.check_other.isChecked() and not point_mode,
            has_next=self.has_next.isChecked(),
            label=self.step_name.text().strip(),
        )
        names = step_templates(self.draft.flow_id, step)

        def crop_or_keep(role: Role, fallback_role: Role | None = None) -> bytes:
            if role in self.boxes:
                if self.image is None:
                    raise ValueError("Open a screenshot first.")
                return self._crop_png(role)
            if existing is not None:
                existing_name = names.get(role)
                if existing_name:
                    kept = self._load_template_bytes(existing_name)
                    if kept is not None:
                        return kept
                if fallback_role is not None:
                    old_names = step_templates(self.draft.flow_id, existing)
                    fallback_name = old_names.get(fallback_role)
                    if fallback_name:
                        kept = self._load_template_bytes(fallback_name)
                        if kept is not None:
                            return kept
            if self.image is None:
                raise ValueError("Open a screenshot first.")
            return self._crop_png(role)

        def shared(role: Role) -> bool:
            """Use a picked Button, or keep the one the step already has."""
            if role in self.picks:
                step.refs[role] = self.picks[role].ref
            elif role not in self.boxes and existing and role in existing.refs:
                step.refs[role] = existing.refs[role]
            return role in step.refs

        crops: dict[Role, bytes] = {}
        if point_mode and "target" not in self.boxes and self._point_button(existing):
            button = self._point_button(existing)
            step.point = box_center(*button.rect)
            wants_check = self.check_other.isChecked()
            if wants_check and "check" in self.boxes:
                crops["check"] = self._crop_png("check")
            elif not (wants_check and shared("check")):
                step.refs["check"] = button.ref
        elif point_mode:
            if "target" in self.boxes:
                if self.image is None:
                    raise ValueError("Open a screenshot first.")
                target = self._crop_png("target")
                step.point = box_center(*self.boxes["target"])
            elif existing is not None and existing.point is not None:
                step.point = existing.point
                target = None
            else:
                if self.image is None:
                    raise ValueError("Open a screenshot first.")
                target = self._crop_png("target")
                step.point = box_center(*self.boxes["target"])
            if (self.check_other.isChecked() or target is None) and shared("check"):
                pass
            elif self.check_other.isChecked() and "check" in self.boxes:
                crops["check"] = self._crop_png("check")
            elif target is not None and not self.check_other.isChecked():
                crops["check"] = target
            else:
                crops["check"] = crop_or_keep("check", fallback_role="target")
        else:
            if shared("target"):
                step.roi = (
                    self._search_area(self.picks["target"])
                    if "target" in self.picks
                    else existing.roi
                )
            else:
                crops["target"] = crop_or_keep("target")
            if step.has_check and not shared("check"):
                crops["check"] = crop_or_keep("check")
            if step.has_check and step.refs.get("check") == names["target"]:
                step.has_check = False
            if "check" in step.refs and step.refs["check"] == step.refs.get("target"):
                step.has_check = False
                del step.refs["check"]
        if step.has_next and not shared("next"):
            crops["next"] = crop_or_keep("next")
        return step, {names[role]: data for role, data in crops.items()}

    def _search_area(self, button: Template) -> Rect | None:
        if button.rect is None:
            return None
        return search_area(
            button.rect, self.library.screens.get(button.screen).resolution
        )

    def _point_button(self, existing: VisualStep | None) -> Template | None:
        """The Button whose centre a coordinate step should tap, if any."""
        if "target" in self.picks:
            return self.picks["target"]
        if existing is None or existing.point is not None:
            return None
        ref = existing.refs.get("target")
        return next(
            (t for t in self.templates.list() if t.key and t.key == ref), None
        )

    def _has_screen_steps(self) -> bool:
        return any(
            isinstance(item, LockedStep)
            or item.kind not in ("wait", "run_flow", *UNCHECKED_KINDS)
            for item in self.draft.items
        )

    def _drawn_resolution(self) -> tuple[int, int] | None:
        """The flow's resolution once the drawn boxes are added to it."""
        current = self.draft.resolution
        kind = self.action.currentData()
        buttons = list(self.picks.values()) if kind in IMAGE_KINDS else []
        if kind == "repeat":
            refs = template_refs(self.repeat_steps)
            buttons = [t for t in self.templates.list() if t.key in refs]
        sizes = {self.library.screens.get(b.screen).resolution for b in buttons}
        if kind in IMAGE_KINDS and self.image is not None and self.boxes:
            sizes.add((self.image.shape[1], self.image.shape[0]))
        if not sizes:
            return current
        if len(sizes) > 1:
            raise ValueError("All areas of a step must have the same resolution.")
        (size,) = sizes
        if current not in (None, size) and self._has_screen_steps():
            raise ValueError(
                f"This flow uses {current[0]} × {current[1]}, but the screenshot is "
                f"{size[0]} × {size[1]}. Create a new flow for the other resolution."
            )
        return size

    def _drop_loaded_roles(self) -> None:
        """Do not require the selected step's extra areas for a new step."""
        for role, setting in (("check", self.check_other), ("next", self.has_next)):
            if role in self._loaded_roles - self.boxes.keys() - self.picks.keys():
                setting.setChecked(False)
        self._loaded_roles = set()

    def add_step(self) -> None:
        self._drop_loaded_name()
        if self.action.currentData() == "wait":
            self.add_wait(self.wait_seconds.value())
            return
        self._drop_loaded_roles()
        try:
            number = next_number(self.draft) if self.draft else 0
            step, images = self._build_step(number)
            resolution = self._drawn_resolution()
        except ValueError as exc:
            notify(self, str(exc), "warning", status=self.status)
            return
        self.draft.items.append(step)
        self.draft.resolution = resolution
        self.pending_images.update(images)
        self.dirty = True
        self._clear_boxes()
        self._render_steps(len(self.draft.items) - 1)
        notify(
            self,
            f"Step {number:02d} added. Save to keep it.",
            "success",
            status=self.status,
        )

    # ----- steps of other flows ---------------------------------------------------

    def step_choices(self) -> list[FlowChoices]:
        """The steps of the other saved flows, and why some cannot be added."""
        records = self._step_images()
        usable = {ref for ref, record in records.items() if record.path.is_file()}
        labels, flows = self.step_names()
        callable_flows = self._callable_flows(builtin=True)
        needed = self.draft.resolution if self._has_screen_steps() else None

        def problem(data: list[dict], resolution: tuple[int, int] | None) -> str:
            if template_refs(data) - usable:
                return "An image of this step is missing."
            for name in workflow_refs(data):
                if name not in flows:
                    return "The flow it runs is missing."
                if name not in callable_flows:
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
        if self.draft is None or not 0 <= index < len(self.draft.items):
            self._warn("Select a step to duplicate.")
            return
        item = self.draft.items[index]
        if not isinstance(item, VisualStep):
            self._warn("Steps not made here cannot be duplicated.")
            return
        if self._insert_copies([(self.draft.flow_id, item)], None):
            self._done(f"Step {item.number:02d} duplicated. Save to keep the copy.")

    def _insert_copies(
        self,
        steps: list[tuple[str, VisualStep]],
        resolution: tuple[int, int] | None,
    ) -> bool:
        """Copy steps, each with the ID of its flow, below the selected step."""
        records = self._step_images()
        pending = self.pending_images
        private = pending.keys() | {
            ref
            for ref, record in records.items()
            if not record.key and is_builder_template(record.category, record.name)
        }
        copies: list[VisualStep] = []
        images: dict[str, bytes] = {}
        try:
            for flow_id, source in steps:
                step, names = copy_step(
                    source,
                    flow_id,
                    self.draft.flow_id,
                    next_number(self.draft, len(copies)),
                    private,
                )
                copies.append(step)
                for new, old in names.items():
                    images[new] = (
                        pending[old]
                        if old in pending
                        else records[old].path.read_bytes()
                    )
                used = template_refs(step_data(self.draft.flow_id, step))
                if used - records.keys() - images.keys():
                    raise ValueError("An image of these steps is missing.")
        except (OSError, ValueError) as exc:
            self._error(f"Not added: {exc}")
            return False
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

    def update_step(self) -> None:
        index = self._selected()
        if self.draft is None or not 0 <= index < len(self.draft.items):
            notify(self, "Select a step to update.", "warning", status=self.status)
            return
        current = self.draft.items[index]
        if not isinstance(current, VisualStep):
            notify(
                self,
                "Steps not made here cannot be updated.",
                "warning",
                status=self.status,
            )
            return
        try:
            step, images = self._build_step(current.number, existing=current)
            resolution = self._drawn_resolution()
        except ValueError as exc:
            notify(self, str(exc), "warning", status=self.status)
            return
        for role in ("target", "check", "next"):
            name = template_name(self.draft.flow_id, current.number, role)
            self.pending_images.pop(name, None)
        self.pending_images.update(images)
        self.draft.items[index] = step
        self.draft.resolution = resolution
        self.dirty = True
        self._clear_boxes()
        self._render_steps(index)
        self._refresh_step_previews(step)
        notify(
            self,
            f"Step {current.number:02d} updated. Save to keep it.",
            "success",
            status=self.status,
        )

    def _step_selected(self, index: int) -> None:
        self.set_draw_role(NEW_BUTTON)
        self._clear_boxes()
        if self.draft is None or not 0 <= index < len(self.draft.items):
            self._refresh_step_previews(None)
            return
        item = self.draft.items[index]
        if not isinstance(item, VisualStep):
            self._load_name("")
            self._refresh_step_previews(None)
            return
        self.set_action(item.kind)
        self._load_name(item.label)
        self.check_other.setChecked(item.has_check)
        self.has_next.setChecked(item.has_next)
        self._loaded_roles = {
            role
            for role, used in (("check", item.has_check), ("next", item.has_next))
            if used
        }
        if item.kind in UNCHECKED_KINDS:
            self.key_choice.setCurrentIndex(self.key_choice.findData(item.key))
            self._refresh_step_previews(None)
            return
        if item.kind == "wait":
            self.wait_seconds.setValue(item.seconds)
            self._refresh_step_previews(None)
            return
        if item.kind == "run_flow":
            self._refresh_flow_choice(item.workflow)
            self._refresh_step_previews(None)
            return
        if item.kind == "repeat":
            self.repeat_count.setValue(item.count)
            self.repeat_steps = list(item.repeat_steps)
            self._update_branch_labels()
            self._refresh_step_previews(None)
            return
        if item.kind == "wait_image":
            self.step_timeout.setValue(item.timeout)
            self.threshold.setValue(item.threshold)
            self._refresh_step_previews(item)
            return
        if item.kind == "condition":
            self.cond_then = list(item.then_steps)
            self.cond_else = list(item.else_steps)
            self._update_branch_labels()
            self.threshold.setValue(item.threshold)
            self._refresh_step_previews(item)
            return
        self.step_timeout.setValue(item.timeout)
        self.threshold.setValue(item.threshold)
        self._refresh_step_previews(item)

    def add_wait(self, seconds: float) -> None:
        if self.draft is None:
            notify(self, "Create or open a flow first.", "warning", status=self.status)
            return
        try:
            number = next_number(self.draft)
        except ValueError as exc:
            notify(self, str(exc), "warning", status=self.status)
            return
        self.draft.items.append(
            VisualStep(
                number=number,
                kind="wait",
                seconds=seconds,
                label=self.step_name.text().strip(),
            )
        )
        self.dirty = True
        self._render_steps(len(self.draft.items) - 1)

    def move_step(self, index: int, delta: int) -> None:
        if self.draft is None:
            return
        target = index + delta
        items = self.draft.items
        if 0 <= index < len(items) and 0 <= target < len(items):
            items[index], items[target] = items[target], items[index]
            self.dirty = True
            self._render_steps(target)

    def _confirm_delete_step(self) -> None:
        index = self._selected()
        if self.draft is None or not 0 <= index < len(self.draft.items):
            return
        row = self.step_list.item(index)
        label = row.text().splitlines()[0] if row is not None else f"Step {index + 1}"
        if self.confirm_delete(label):
            self.delete_step(index)

    def _steps_reordered(self, *_args) -> None:
        if self.draft is None:
            return
        reordered = [
            self.step_list.item(i).data(Qt.ItemDataRole.UserRole)
            for i in range(self.step_list.count())
        ]
        if len(reordered) == len(self.draft.items) and all(
            item is not None for item in reordered
        ):
            self.draft.items = reordered
            self.dirty = True

    def delete_step(self, index: int) -> None:
        if self.draft is None or not 0 <= index < len(self.draft.items):
            return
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
            return f"Run {flows.get(item.workflow, item.workflow)}"
        if item.kind == "repeat":
            return f"Repeat {item.count} times"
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
        if item.kind == "tap_image":
            detail = f"Tap {labels.get(item.refs.get('target'), 'image')}"
        else:
            detail = f"Tap at {item.point[0]}, {item.point[1]}"
        return detail + (" → next screen" if item.has_next else "")

    @staticmethod
    def _nested_lines(
        steps: list[dict], labels: dict[str, str], flows: dict[str, str]
    ) -> list[str]:
        lines = [describe_step(s, labels, flows) for s in steps[:MAX_BRANCH_LINES]]
        if len(steps) > MAX_BRANCH_LINES:
            lines.append(f"… {len(steps) - MAX_BRANCH_LINES} more")
        return [f"      {line}" for line in lines or ["No steps"]]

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

    def _step_images(self) -> dict[str, Template]:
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

    def step_overview(self, draft: FlowDraft) -> list[tuple[str, QIcon]]:
        """The title and image of each step of a saved flow."""
        records = self._step_images()
        labels, flows = self.step_names()
        return [
            (
                self._step_title(item, labels, flows),
                self._thumbnail(draft.flow_id, item, records, {})
                if isinstance(item, VisualStep)
                else QIcon(),
            )
            for item in draft.items
        ]

    def _render_steps(self, select: int = -1) -> None:
        self._fill_steps(select)
        self._show_pane_content()

    def _fill_steps(self, select: int) -> None:
        self.step_list.clear()
        if self.draft is None:
            return
        records = self._step_images()
        labels, flows = self.step_names()
        for item in self.draft.items:
            if isinstance(item, LockedStep):
                title = self._step_title(item, labels, flows)
                row = QListWidgetItem(f"{title} (kept as is)")
                row.setForeground(QColor("#8193a2"))
            else:
                lines = [self._step_title(item, labels, flows)]
                if item.kind == "condition":
                    lines += [
                        "   Then",
                        *self._nested_lines(item.then_steps, labels, flows),
                        "   Else",
                        *self._nested_lines(item.else_steps, labels, flows),
                    ]
                elif item.kind == "repeat":
                    lines += self._nested_lines(item.repeat_steps, labels, flows)
                row = QListWidgetItem("\n".join(lines))
                row.setIcon(
                    self._thumbnail(
                        self.draft.flow_id, item, records, self.pending_images
                    )
                )
            row.setData(Qt.ItemDataRole.UserRole, item)
            row.setToolTip(row.text())
            self.step_list.addItem(row)
        if select >= 0:
            self.step_list.setCurrentRow(select)
        else:
            self._refresh_step_previews(None)

    # ----- running (live) -------------------------------------------------------

    def _build_run_bar(self) -> None:
        self.test_button = QPushButton("Test step")
        self.test_button.clicked.connect(lambda: self.test_step(self._selected()))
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
            status=status,
            dry_run=dry_run,
        )

    def test_step(self, index: int) -> None:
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
        serial = self._can_start(self.status)
        if serial is None:
            return
        try:
            data = step_data(self.draft.flow_id, item)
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
        worker.outcome.connect(self._outcome)
        worker.diagnostic.connect(self._save_diagnostic)
        worker.finished.connect(self._finished)
        self.run_worker = worker
        self.run_label = label
        for widget in self.edit_controls:
            widget.setEnabled(False)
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
        if worker is not None:
            worker.deleteLater()
        for widget in self.edit_controls:
            widget.setEnabled(True)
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

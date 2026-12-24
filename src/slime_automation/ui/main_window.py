"""Main window and workspace navigation."""

import logging
import sys
from pathlib import Path

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from slime_automation.ui.pages.dashboard import DashboardPage
from slime_automation.ui.pages.devices import DevicesPage
from slime_automation.ui.pages.flow_builder import FlowBuilderPage
from slime_automation.ui.pages.logs import LogsPage
from slime_automation.ui.pages.run import RunPage
from slime_automation.ui.pages.settings import (
    SettingsPage,
    read_preferences,
    read_theme,
)
from slime_automation.ui.pages.vision import VisionPage
from slime_automation.ui.style import stylesheet
from slime_automation.ui.widgets.notifications import NotificationHost
from slime_automation.ui.widgets.title_bar import (
    RESIZE_MARGIN,
    FramelessDialogFilter,
    TitleBar,
    mask_corners,
    resize_edges,
    round_corners,
)

logger = logging.getLogger("slime_automation.ui")

WORKSPACE_BAR_HEIGHT = 60
# Clears the run buttons and status line at the bottom of Build Flow.
NOTIFICATION_BOTTOM_MARGIN = 96

_E = Qt.Edge
RESIZE_CURSORS = {
    _E.LeftEdge: Qt.CursorShape.SizeHorCursor,
    _E.RightEdge: Qt.CursorShape.SizeHorCursor,
    _E.TopEdge: Qt.CursorShape.SizeVerCursor,
    _E.BottomEdge: Qt.CursorShape.SizeVerCursor,
    _E.LeftEdge | _E.TopEdge: Qt.CursorShape.SizeFDiagCursor,
    _E.RightEdge | _E.BottomEdge: Qt.CursorShape.SizeFDiagCursor,
    _E.RightEdge | _E.TopEdge: Qt.CursorShape.SizeBDiagCursor,
    _E.LeftEdge | _E.BottomEdge: Qt.CursorShape.SizeBDiagCursor,
}


def branding_images() -> Path:
    package_images = Path(__file__).resolve().parents[1] / "assets" / "images"
    if package_images.is_dir():
        return package_images
    return Path(__file__).resolve().parents[2] / "assets" / "images"


def application_icon() -> QIcon:
    icon = QIcon()
    if sys.platform == "win32":
        icon.addFile(str(branding_images() / "rimuru.ico"))
        if icon.availableSizes():
            return icon
        logger.warning("Could not load the Windows icon file. Using the PNG icons.")
    for size in (16, 64, 128, 512):
        icon.addFile(str(branding_images() / f"rimuru-{size}x{size}.png"))
    if not icon.availableSizes():
        logger.warning("Could not load the application icon.")
    return icon


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Slime Automation")
        self.setWindowIcon(application_icon())
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.FramelessWindowHint)
        self.resize(1180, 820)
        self.setMinimumSize(680, 440)
        root = QWidget()
        root.setObjectName("windowFrame")
        layout = QVBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        # One pixel shorter, so the line under the bar stays visible.
        self.title_bar = TitleBar(self, WORKSPACE_BAR_HEIGHT - 1)
        self._masks_corners = False
        self._resize_cursor = False
        self.workspace_bar = QWidget()
        self.workspace_bar.setObjectName("workspaceBar")
        self.workspace_bar.setFixedHeight(WORKSPACE_BAR_HEIGHT)
        bar = QHBoxLayout(self.workspace_bar)
        bar.setContentsMargins(14, 0, 0, 0)
        bar.setSpacing(5)
        logo = QLabel()
        logo.setObjectName("logo")
        logo.setPixmap(
            QPixmap(str(branding_images() / "rimuru-128x128.png")).scaled(
                38,
                38,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        )
        bar.addWidget(logo)
        self.brand = QLabel("Slime Automation")
        self.brand.setObjectName("brand")
        bar.addWidget(self.brand)
        bar.addSpacing(10)
        self.navigation = QButtonGroup(self)
        self.tools_menu = QMenu(self)
        for name in ("Run", "Build Flow", "Connect", "Tools"):
            button = QPushButton(name)
            button.setObjectName("workspaceTab")
            button.setCheckable(True)
            button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            bar.addWidget(button)
            self.navigation.addButton(button)
            if name == "Tools":
                button.setMenu(self.tools_menu)
                button.clicked.connect(self._check_current_tab)
            else:
                button.clicked.connect(
                    lambda _checked=False, page=name: self._navigate(page)
                )
        bar.addStretch(1)
        self.connection_button = QPushButton()
        self.connection_button.setObjectName("connectionButton")
        self.connection_button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.connection_button.clicked.connect(lambda: self._navigate("Connect"))
        bar.addWidget(self.connection_button)
        bar.addWidget(self.title_bar, 0, Qt.AlignmentFlag.AlignTop)
        layout.addWidget(self.workspace_bar)
        self.pages = QStackedWidget()
        self._close_pending = False
        self.devices_page = DevicesPage()
        self.devices_page.idle.connect(self._finish_close)
        self.settings_page = SettingsPage()
        self.settings_page.changed.connect(
            lambda _poll, _scale: self.apply_theme(read_theme(self.settings_page.path))
        )
        self.dashboard_page = DashboardPage(
            self.devices_page,
            preferences=lambda: read_preferences(self.settings_page.path),
        )
        self.dashboard_page.idle.connect(self._finish_close)
        self.vision_page = VisionPage()
        self.vision_page.library.screen_requested.connect(self._open_screen)
        self.flow_builder_page = FlowBuilderPage(
            self.devices_page,
            settings_path=self.settings_page.path,
            preferences=lambda: read_preferences(self.settings_page.path),
            is_other_busy=lambda: self.dashboard_page.busy,
        )
        self.dashboard_page.is_live_busy = lambda: (
            self.flow_builder_page.run_worker is not None
        )
        self.flow_builder_page.idle.connect(self._finish_close)
        self.logs_page = LogsPage()
        self.dashboard_page.diagnostic_changed.connect(self.logs_page.set_diagnostic)
        self.vision_page.idle.connect(self._finish_close)
        self.devices_page.screenshot_changed.connect(self.vision_page.set_screenshot)
        self.run_page = RunPage(self.flow_builder_page)
        self.run_page.navigate.connect(self._navigate)
        self.run_page.edit_requested.connect(self._edit_saved_flow)
        self.devices_page.device_list.currentIndexChanged.connect(
            self._update_connection
        )
        self.devices_page.busy_changed.connect(self._update_connection)
        self.devices_page.go_to_run.clicked.connect(lambda: self._navigate("Run"))
        self.flow_builder_page.running_changed.connect(self._live_run_changed)
        self.dashboard_page.idle.connect(self.run_page.update_controls)
        self.flow_builder_page.idle.connect(self.run_page.update_controls)
        self.page_by_name = {
            "Run": self.run_page,
            "Build Flow": self.flow_builder_page,
            "Connect": self.devices_page,
            "Dry run & retry check": self.dashboard_page,
            "Library": self.vision_page,
            "Logs": self.logs_page,
            "Settings": self.settings_page,
        }
        tool_names = tuple(self.page_by_name)[3:]
        for name, page in self.page_by_name.items():
            self.pages.addWidget(page)
            if name in tool_names:
                action = self.tools_menu.addAction(name)
                action.triggered.connect(
                    lambda _checked=False, page=name: self._navigate(page)
                )
        # Clicking Tools checks it even when the menu closes without a choice. The
        # menu can close before or after the click ends, so both are handled.
        self.tools_menu.aboutToHide.connect(self._check_current_tab)
        layout.addWidget(self.pages, 1)
        self.setCentralWidget(root)
        root.setFocus()  # otherwise the first tab starts with a focus outline
        self.notifications = NotificationHost(
            root, bottom_margin=NOTIFICATION_BOTTOM_MARGIN
        )
        self._update_connection()
        self._navigate("Run")
        self._dialog_filter = FramelessDialogFilter(self)
        QApplication.instance().installEventFilter(self._dialog_filter)
        QApplication.instance().installEventFilter(self)
        self.apply_theme(read_theme(self.settings_page.path))

    def apply_theme(self, theme: str) -> None:
        if theme not in ("dark", "light"):
            theme = "dark"
        self.setStyleSheet(stylesheet(theme))
        self.title_bar.set_theme(theme)

    def changeEvent(self, event) -> None:
        if event.type() == QEvent.Type.WindowStateChange:
            self.title_bar.update_state()
        super().changeEvent(event)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.brand.setVisible(self.width() >= 800)
        if self._masks_corners:
            mask_corners(self)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._masks_corners = round_corners(self)

    def _set_resize_cursor(self, edges) -> None:
        shape = RESIZE_CURSORS.get(edges)
        if shape is None:
            if self._resize_cursor:
                QApplication.restoreOverrideCursor()
                self._resize_cursor = False
        elif self._resize_cursor:
            QApplication.changeOverrideCursor(shape)
        else:
            QApplication.setOverrideCursor(shape)
            self._resize_cursor = True

    def eventFilter(self, watched, event) -> bool:
        """Resize from the window edges and move by dragging the empty workspace bar.

        Runs for every widget in this window, so the edges need no visible margin.
        """
        kind = event.type()
        if kind not in (
            QEvent.Type.MouseMove,
            QEvent.Type.MouseButtonPress,
            QEvent.Type.MouseButtonDblClick,
        ):
            return super().eventFilter(watched, event)
        if not isinstance(watched, QWidget) or watched.window() is not self:
            return super().eventFilter(watched, event)
        handle = self.windowHandle()
        edges = Qt.Edge(0)
        if not (
            self.isMaximized()
            or self.isFullScreen()
            or self.title_bar.is_button(watched)
        ):
            edges = resize_edges(
                self.mapFromGlobal(event.globalPosition().toPoint()),
                self.size(),
                RESIZE_MARGIN,
            )
        if kind == QEvent.Type.MouseMove and event.buttons() == Qt.MouseButton.NoButton:
            self._set_resize_cursor(edges)
            return super().eventFilter(watched, event)
        if event.button() != Qt.MouseButton.LeftButton or handle is None:
            return super().eventFilter(watched, event)
        if kind == QEvent.Type.MouseButtonPress and edges != Qt.Edge(0):
            self._set_resize_cursor(Qt.Edge(0))
            handle.startSystemResize(edges)
            return True
        if watched is self.workspace_bar:
            if kind == QEvent.Type.MouseButtonDblClick:
                self.title_bar.toggle_maximized()
            elif handle.startSystemMove():
                return True
        return super().eventFilter(watched, event)

    def _update_connection(self) -> None:
        serial = self.devices_page.device_list.currentData()
        if self.devices_page.busy:
            text = "Device operation…"
        elif serial:
            text = "● Device connected"
        else:
            text = "Connect device"
        self.connection_button.setText(text)
        self.connection_button.setToolTip(str(serial) if serial else text)
        connected = bool(serial) and not self.devices_page.busy
        if self.connection_button.property("connected") != connected:
            self.connection_button.setProperty("connected", connected)
            style = self.connection_button.style()
            style.unpolish(self.connection_button)
            style.polish(self.connection_button)
        self.run_page.update_controls()

    def _live_run_changed(self, running: bool) -> None:
        self.dashboard_page.start_button.setEnabled(
            not running and not self.dashboard_page.busy
        )
        self.dashboard_page.retry_button.setEnabled(
            not running and not self.dashboard_page.busy
        )

    def _edit_saved_flow(self, path: Path) -> None:
        if self.flow_builder_page.entry_path != path:
            self.flow_builder_page.open_flow(path)
        if self.flow_builder_page.entry_path == path:
            self._navigate("Build Flow")

    def _open_screen(self, screen_id: str) -> None:
        if self.flow_builder_page.run_worker is None:
            self.flow_builder_page.select_screen(screen_id)
        self._navigate("Build Flow")

    def _navigate(self, name: str) -> None:
        name = {"Devices": "Connect", "Flow Builder": "Build Flow"}.get(name, name)
        page = self.page_by_name.get(name)
        if page is None:
            return
        self.pages.setCurrentWidget(page)
        self._check_current_tab()

    def _check_current_tab(self) -> None:
        current = self.pages.currentWidget()
        name = next(key for key, page in self.page_by_name.items() if page is current)
        tab = name if name in ("Run", "Build Flow", "Connect") else "Tools"
        for button in self.navigation.buttons():
            if button.text() == tab:
                button.setChecked(True)

    def closeEvent(self, event) -> None:
        if (
            self.devices_page.busy
            or self.vision_page.busy
            or self.dashboard_page.busy
            or self.flow_builder_page.busy
        ):
            self._close_pending = True
            self.devices_page.cancel()
            self.vision_page.cancel()
            self.dashboard_page.cancel()
            self.flow_builder_page.cancel()
            event.ignore()
            return
        self.logs_page.dispose()
        super().closeEvent(event)

    def _finish_close(self) -> None:
        if (
            self._close_pending
            and not self.devices_page.busy
            and not self.vision_page.busy
            and not self.dashboard_page.busy
            and not self.flow_builder_page.busy
        ):
            self.close()

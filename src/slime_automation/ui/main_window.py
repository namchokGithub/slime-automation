"""Main window and sidebar navigation."""

from pathlib import Path

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QMainWindow,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from slime_automation.ui.pages.dashboard import DashboardPage
from slime_automation.ui.pages.devices import DevicesPage
from slime_automation.ui.pages.flow_builder import FlowBuilderPage
from slime_automation.ui.pages.logs import LogsPage
from slime_automation.ui.pages.placeholder import make_page
from slime_automation.ui.pages.settings import (
    SettingsPage,
    read_creation_defaults,
    read_preferences,
    read_retry_default,
    read_theme,
)
from slime_automation.ui.pages.teach import TeachPage
from slime_automation.ui.pages.vision import VisionPage
from slime_automation.ui.pages.workflows import WorkflowsPage
from slime_automation.ui.style import stylesheet
from slime_automation.ui.widgets.notifications import NotificationHost
from slime_automation.ui.widgets.title_bar import (
    RESIZE_MARGIN,
    TITLE_BAR_HEIGHT,
    FramelessDialogFilter,
    TitleBar,
    resize_edges,
    round_windows_corners,
)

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

PAGES = (
    (
        "Dashboard",
        "Overview",
        "Device connection and automation are not available yet.",
    ),
    (
        "Devices",
        "Device management",
        "Device discovery and screenshots will be available in a later phase.",
    ),
    (
        "Workflows",
        "Workflow library",
        "Create and manage automation workflows in a later phase.",
    ),
    (
        "Flow Builder",
        "Flow builder",
        "Build and run flows from screenshots.",
    ),
    (
        "Templates",
        "Template library",
        "Capture and manage visual templates in a later phase.",
    ),
    (
        "Teach Mode",
        "Teach a workflow",
        "Build workflows from game screens in a later phase.",
    ),
    (
        "Logs",
        "Activity log",
        "Execution logs will appear here when automation is available.",
    ),
    (
        "Settings",
        "Preferences",
        "Application and device settings will be available in a later phase.",
    ),
)


def branding_images() -> Path:
    package_images = Path(__file__).resolve().parents[1] / "assets" / "images"
    if package_images.is_dir():
        return package_images
    return Path(__file__).resolve().parents[2] / "assets" / "images"


def application_icon() -> QIcon:
    icon = QIcon()
    for size in (16, 64, 128, 512):
        icon.addFile(str(branding_images() / f"rimuru-{size}x{size}.png"))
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
        layout = QHBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.title_bar = TitleBar(self)
        self._resize_cursor = False
        sidebar = QWidget()
        self.sidebar = sidebar
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(210)
        side_layout = QVBoxLayout(sidebar)
        side_layout.setContentsMargins(16, 28, 16, 20)
        logo = QLabel()
        logo.setObjectName("logo")
        logo.setAccessibleName("Rimuru logo")
        logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        logo.setPixmap(
            QPixmap(str(branding_images() / "rimuru-128x128.png")).scaled(
                64,
                64,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        )
        side_layout.addWidget(logo)
        brand = QLabel("SLIME  /  AUTOMATION")
        brand.setObjectName("brand")
        side_layout.addWidget(brand)
        subtitle = QLabel("LOCAL CONTROL")
        subtitle.setObjectName("subtitle")
        side_layout.addWidget(subtitle)
        self.navigation = QListWidget()
        self.navigation.setAccessibleName("Main navigation")
        side_layout.addWidget(self.navigation, 1)
        note = QLabel("Desktop companion\nLocal · Live runs enabled")
        note.setObjectName("sidebarNote")
        side_layout.addWidget(note)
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
        self.workflows_page = WorkflowsPage()
        self.flow_builder_page = FlowBuilderPage(
            self.devices_page,
            settings_path=self.settings_page.path,
            preferences=lambda: read_preferences(self.settings_page.path),
            is_other_busy=lambda: self.dashboard_page.busy,
        )
        self.flow_builder_page.running_changed.connect(
            lambda running: self.dashboard_page.start_button.setEnabled(not running)
        )
        self.flow_builder_page.idle.connect(self._finish_close)
        self.teach_page = TeachPage()
        self.settings_page.changed.connect(
            lambda _poll, _scale: self.teach_page.timeout.setValue(
                read_creation_defaults(self.settings_page.path)[1]
            )
        )
        self.settings_page.changed.connect(
            lambda _poll, _scale: self.teach_page.retry.setValue(
                read_retry_default(self.settings_page.path)
            )
        )
        self.teach_page.navigate.connect(self._navigate)
        self.logs_page = LogsPage()
        self.dashboard_page.diagnostic_changed.connect(self.logs_page.set_diagnostic)
        self.vision_page.idle.connect(self._finish_close)
        self.devices_page.screenshot_changed.connect(self.vision_page.set_screenshot)
        for name, heading, description in PAGES:
            self.navigation.addItem(name)
            if name == "Dashboard":
                page = self.dashboard_page
            elif name == "Devices":
                page = self.devices_page
            elif name == "Workflows":
                page = self.workflows_page
            elif name == "Flow Builder":
                page = self.flow_builder_page
            elif name == "Logs":
                page = self.logs_page
            elif name == "Settings":
                page = self.settings_page
            elif name == "Teach Mode":
                page = self.teach_page
            elif name == "Templates":
                page = self.vision_page
            else:
                page = make_page(name, heading, description)
            self.pages.addWidget(page)
        self.navigation.currentRowChanged.connect(self.pages.setCurrentIndex)
        self.navigation.setCurrentRow(0)
        content = QWidget()
        content.setObjectName("contentArea")
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(0)
        content_layout.addWidget(self.title_bar)
        content_layout.addWidget(self.pages, 1)
        layout.addWidget(sidebar)
        layout.addWidget(content, 1)
        self.setCentralWidget(root)
        self.notifications = NotificationHost(root, top_margin=TITLE_BAR_HEIGHT + 8)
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

    def showEvent(self, event) -> None:
        super().showEvent(event)
        round_windows_corners(int(self.winId()))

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
        """Resize from the window edges and move by dragging the empty sidebar.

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
        if not (self.isMaximized() or self.isFullScreen()):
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
        if watched is self.sidebar:
            if kind == QEvent.Type.MouseButtonDblClick:
                self.title_bar.toggle_maximized()
            elif handle.startSystemMove():
                return True
        return super().eventFilter(watched, event)

    def _navigate(self, name: str) -> None:
        for index in range(self.navigation.count()):
            if self.navigation.item(index).text() == name:
                self.navigation.setCurrentRow(index)
                return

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

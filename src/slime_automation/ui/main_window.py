"""Main window and sidebar navigation."""

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (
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
        self.resize(1000, 680)
        self.setMinimumSize(680, 440)
        root = QWidget()
        layout = QHBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        sidebar = QWidget()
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
        note = QLabel("Desktop companion\nLocal · Live runs from Flow Builder")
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
        layout.addWidget(sidebar)
        layout.addWidget(self.pages, 1)
        self.setCentralWidget(root)
        self.apply_theme(read_theme(self.settings_page.path))

    def apply_theme(self, theme: str) -> None:
        if theme not in ("dark", "light"):
            theme = "dark"
        stylesheet = Path(__file__).parent / "themes" / f"{theme}.qss"
        self.setStyleSheet(stylesheet.read_text(encoding="utf-8"))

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

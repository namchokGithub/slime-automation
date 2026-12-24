"""Device selection and asynchronous ADB operations."""

import json
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QLocale, Qt, QThread, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from slime_automation.adb.client import AdbClient
from slime_automation.ui.widgets.notifications import notify


class AdbWorker(QThread):
    succeeded = Signal(object)
    failed = Signal(str)

    def __init__(self, operation: Callable, parent: QWidget) -> None:
        super().__init__(parent)
        self.operation = operation

    def run(self) -> None:
        try:
            result = self.operation(self)
            if not self.isInterruptionRequested():
                self.succeeded.emit(result)
        except Exception as exc:  # noqa: BLE001 - contain failures at the worker boundary
            if not self.isInterruptionRequested():
                self.failed.emit(str(exc) or "ADB operation failed.")


class DevicesPage(QWidget):
    idle = Signal()
    busy_changed = Signal(bool)
    screenshot_changed = Signal(bytes)

    def __init__(
        self, client_factory=AdbClient, settings_path: Path | None = None
    ) -> None:
        super().__init__()
        self.setWindowTitle("Connect")
        self.client_factory = client_factory
        self.settings_path = (
            settings_path or Path.cwd() / ".slime-automation" / "settings.json"
        )
        self.worker = None
        self.image = QPixmap()
        self.screenshot_data = b""
        self.setObjectName("connectPage")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        outer.addWidget(scroll)
        content = QWidget()
        scroll.setWidget(content)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(30, 24, 30, 24)
        title = QLabel("Connect")
        title.setObjectName("pageTitle")
        layout.addWidget(title)
        intro = QLabel("Open BlueStacks, find your device, then select it for runs.")
        intro.setObjectName("hint")
        intro.setWordWrap(True)
        layout.addWidget(intro)
        layout.addSpacing(12)

        panels = QHBoxLayout()
        discovery = QVBoxLayout()
        selection = QVBoxLayout()
        for panel, heading in (
            (discovery, "Available devices"),
            (selection, "Run device"),
        ):
            label = QLabel(heading)
            label.setObjectName("sectionTitle")
            panel.addWidget(label)
        panels.addLayout(discovery, 3)
        panels.addSpacing(24)
        panels.addLayout(selection, 2)
        layout.addLayout(panels)

        self.device_list = QComboBox()
        self.device_list.setAccessibleName("Select an online device")
        self.device_list.setPlaceholderText("Select an online device…")
        self.device_list.currentIndexChanged.connect(self.clear_preview)
        self.device_list.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.device_list.setMinimumContentsLength(12)
        self.buttons = []
        for label, action in (
            ("Find devices", self.refresh_devices),
            ("Connect manually", self.connect_device),
            ("Disconnect", self.disconnect_device),
            ("Refresh info", self.refresh_info),
            ("Capture", self.capture),
        ):
            button = QPushButton(label)
            button.clicked.connect(action)
            self.buttons.append(button)
        self.buttons[0].setObjectName("primaryButton")
        results = QHBoxLayout()
        results.addWidget(self.device_list, 1)
        results.addWidget(self.buttons[0])
        discovery.addLayout(results)
        self.status = QLabel("Find devices to see available emulators.")
        self.status.setObjectName("hint")
        self.status.setWordWrap(True)
        discovery.addWidget(self.status)

        advanced = QWidget()
        form = QFormLayout(advanced)
        form.setContentsMargins(0, 0, 0, 0)
        self.adb_path = QLineEdit("adb")
        self.adb_path.setPlaceholderText("ADB executable path or adb on PATH")
        self.host = QLineEdit()
        self.host.setPlaceholderText("Host or IP address")
        self.port = QSpinBox()
        self.port.setLocale(QLocale.c())
        self.port.setRange(1, 65535)
        self.port.setValue(5555)
        self._load_settings()
        form.addRow("&ADB executable", self.adb_path)
        form.addRow("&Host", self.host)
        form.addRow("&Port", self.port)
        form.addRow(self.buttons[1])
        self._add_disclosure(discovery, "Advanced connection", advanced)
        panels.setAlignment(discovery, Qt.AlignmentFlag.AlignTop)

        self.selected_label = QLabel()
        self.selected_label.setTextFormat(Qt.TextFormat.PlainText)
        self.selected_label.setWordWrap(True)
        selection.addWidget(self.selected_label)
        actions = QHBoxLayout()
        self.go_to_run = QPushButton("Go to Run")
        actions.addWidget(self.go_to_run)
        actions.addWidget(self.buttons[2])
        actions.addStretch()
        selection.addLayout(actions)
        panels.setAlignment(selection, Qt.AlignmentFlag.AlignTop)

        tools = QWidget()
        details = QVBoxLayout(tools)
        details.setContentsMargins(0, 0, 0, 0)
        self.info_label = QLabel("No device selected.")
        self.info_label.setTextFormat(Qt.TextFormat.PlainText)
        self.info_label.setWordWrap(True)
        details.addWidget(self.info_label)
        tool_actions = QHBoxLayout()
        for button in self.buttons[3:]:
            tool_actions.addWidget(button)
        self.save_button = QPushButton("Save screenshot PNG")
        self.save_button.clicked.connect(self.save_screenshot)
        tool_actions.addWidget(self.save_button)
        tool_actions.addStretch()
        details.addLayout(tool_actions)
        self.preview = QLabel("Screenshot preview")
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setMinimumHeight(200)
        self.preview.setObjectName("panel")
        details.addWidget(self.preview, 1)
        self._add_disclosure(layout, "Device tools and screenshot", tools)
        layout.addStretch()

        self.adb_path.editingFinished.connect(self.save_settings)
        self.host.editingFinished.connect(self.save_settings)
        self.port.editingFinished.connect(self.save_settings)
        self._set_enabled(True)

    @staticmethod
    def _add_disclosure(layout: QVBoxLayout, label: str, content: QWidget) -> None:
        toggle = QToolButton()
        toggle.setText(label)
        toggle.setObjectName("disclosure")
        toggle.setCheckable(True)
        toggle.setArrowType(Qt.ArrowType.RightArrow)
        toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        toggle.toggled.connect(content.setVisible)
        toggle.toggled.connect(
            lambda expanded: toggle.setArrowType(
                Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow
            )
        )
        content.hide()
        layout.addWidget(toggle, alignment=Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(content)

    def _load_settings(self) -> None:
        try:
            values = json.loads(self.settings_path.read_text(encoding="utf-8"))
        except OSError, ValueError:
            return
        if not isinstance(values, dict):
            return
        if isinstance(values.get("adb_path"), str):
            self.adb_path.setText(values["adb_path"])
        if isinstance(values.get("host"), str):
            self.host.setText(values["host"])
        port = values.get("port")
        if isinstance(port, int) and not isinstance(port, bool) and 1 <= port <= 65535:
            self.port.setValue(port)

    def save_settings(self) -> None:
        values = {
            "adb_path": self.adb_path.text(),
            "host": self.host.text(),
            "port": self.port.value(),
        }
        try:
            self.settings_path.parent.mkdir(parents=True, exist_ok=True)
            self.settings_path.write_text(
                json.dumps(values, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        except OSError:
            notify(
                self,
                "Could not save device settings. Check folder permissions.",
                "error",
                status=self.status,
            )

    @property
    def busy(self) -> bool:
        return self.worker is not None

    def _set_enabled(self, enabled: bool) -> None:
        for control in [
            self.adb_path,
            self.host,
            self.port,
            self.device_list,
            *self.buttons,
        ]:
            control.setEnabled(enabled)
        serial = self.device_list.currentData()
        self.selected_label.setText(str(serial) if serial else "No device selected")
        self.go_to_run.setEnabled(enabled and bool(serial))
        if enabled:
            selected = serial is not None
            for button in self.buttons[2:]:
                button.setEnabled(selected)
        self.save_button.setEnabled(enabled and bool(self.screenshot_data))

    def _start(self, operation: Callable, callback: Callable) -> None:
        if self.busy:
            return
        self.worker = AdbWorker(operation, self)
        self.worker.succeeded.connect(callback)
        self.worker.failed.connect(self._failed)
        self.worker.finished.connect(self._finished)
        self._set_enabled(False)
        self.status.setText("Working…")
        self.busy_changed.emit(True)
        self.worker.start()

    def _failed(self, message: str) -> None:
        notify(self, message, "error", status=self.status)

    def _finished(self) -> None:
        worker = self.worker
        self.worker = None
        self._set_enabled(True)
        if worker:
            worker.deleteLater()
        self.busy_changed.emit(False)
        self.idle.emit()

    def cancel(self) -> None:
        if self.worker:
            self.worker.requestInterruption()
            self.status.setText("Waiting for the current ADB command to finish…")

    def clear_preview(self) -> None:
        self.screenshot_changed.emit(b"")
        self.screenshot_data = b""
        self.image = QPixmap()
        self.preview.clear()
        self.preview.setText("Screenshot preview")
        self.info_label.setText(
            "No device selected."
            if self.device_list.currentData() is None
            else "Select Refresh info to view device details."
        )
        if not self.busy:
            self._set_enabled(True)

    def _list_devices(self, devices) -> None:
        self.device_list.clear()
        for device in devices:
            online = device.state == "device"
            self.device_list.addItem(
                f"{device.serial}  ·  {device.state}  {device.details}".rstrip(),
                device.serial if online else None,
            )
            if not online:
                row = self.device_list.count() - 1
                self.device_list.model().item(row).setEnabled(False)

    def refresh_devices(self) -> None:
        client = self.client_factory(self.adb_path.text())

        def show(devices):
            selected = self.device_list.currentData()
            self._list_devices(devices)
            index = self.device_list.findData(selected) if selected else -1
            self.device_list.setCurrentIndex(index if index >= 0 else -1)
            notify(
                self,
                f"Found {len(devices)} device(s). Select an online device.",
                "success",
                status=self.status,
            )

        self._start(lambda worker: client.devices(), show)

    def connect_device(self) -> None:
        client = self.client_factory(self.adb_path.text())
        host, port = self.host.text(), self.port.value()

        def connect(worker):
            message = client.connect(host, port)
            if worker.isInterruptionRequested():
                return message, []
            return message, client.devices()

        def show(result):
            message, devices = result
            self._list_devices(devices)
            # The user named this device, so it does not need a second selection.
            index = self.device_list.findData(f"{host.strip()}:{port}")
            self.device_list.setCurrentIndex(index)
            notify(
                self,
                message + (" Select an online device." if index < 0 else ""),
                "success",
                status=self.status,
            )

        self._start(connect, show)

    def disconnect_device(self) -> None:
        serial = self.device_list.currentData()
        if serial is None:
            return
        client = self.client_factory(self.adb_path.text())

        def show(message):
            self.device_list.removeItem(self.device_list.currentIndex())
            self.device_list.setCurrentIndex(-1)
            self.clear_preview()
            notify(self, message, "success", status=self.status)

        self._start(lambda worker: client.disconnect(serial), show)

    def refresh_info(self) -> None:
        serial = self.device_list.currentData()
        if serial is None:
            return
        client = self.client_factory(self.adb_path.text())

        def fetch(worker):
            model = client.info(serial)
            if worker.isInterruptionRequested():
                return model, None
            return model, client.resolution(serial)

        def show(result):
            model, size = result
            self.info_label.setText(
                f"{serial} · {model or 'Unknown model'} · {size[0]} × {size[1]}"
            )
            notify(self, "Device information updated.", "success", status=self.status)

        self._start(fetch, show)

    def capture(self) -> None:
        serial = self.device_list.currentData()
        if serial is None:
            return
        client = self.client_factory(self.adb_path.text())

        def show(data):
            image = QPixmap()
            if not image.loadFromData(data, "PNG"):
                notify(
                    self,
                    "ADB returned an invalid screenshot.",
                    "error",
                    status=self.status,
                )
                return
            self.image = image
            self.screenshot_data = data
            self.screenshot_changed.emit(data)
            self._scale_preview()
            notify(self, "Screenshot captured.", "success", status=self.status)

        self._start(lambda worker: client.screenshot(serial), show)

    def save_screenshot(self) -> None:
        if not self.screenshot_data:
            return
        filename, _ = QFileDialog.getSaveFileName(
            self,
            "Save screenshot",
            "screenshot.png",
            "PNG images (*.png)",
            options=QFileDialog.Option.DontConfirmOverwrite,
        )
        if not filename:
            return
        path = Path(filename)
        if not path.suffix:
            path = path.with_suffix(".png")
        try:
            with path.open("xb") as handle:
                handle.write(self.screenshot_data)
        except FileExistsError:
            notify(
                self,
                "File already exists. Choose a new filename.",
                "warning",
                status=self.status,
            )
        except OSError as exc:
            notify(
                self, f"Could not save screenshot: {exc}", "error", status=self.status
            )
        else:
            notify(self, "Screenshot saved.", "success", status=self.status)

    def _scale_preview(self) -> None:
        if not self.image.isNull():
            self.preview.setPixmap(
                self.image.scaled(
                    self.preview.size(),
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            )

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._scale_preview()

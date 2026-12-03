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
    screenshot_changed = Signal(bytes)

    def __init__(
        self, client_factory=AdbClient, settings_path: Path | None = None
    ) -> None:
        super().__init__()
        self.setWindowTitle("Devices")
        self.client_factory = client_factory
        self.settings_path = (
            settings_path or Path.cwd() / ".slime-automation" / "settings.json"
        )
        self.worker = None
        self.image = QPixmap()
        self.screenshot_data = b""
        outer = QVBoxLayout(self)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        outer.addWidget(scroll)
        content = QWidget()
        scroll.setWidget(content)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(24, 24, 24, 24)
        title = QLabel("Device management")
        title.setObjectName("pageTitle")
        layout.addWidget(title)
        layout.addWidget(QLabel("Connect to an ADB device and preview its screen."))
        form = QFormLayout()
        self.adb_path = QLineEdit("adb")
        self.adb_path.setPlaceholderText("ADB executable path or adb on PATH")
        self.host = QLineEdit()
        self.host.setPlaceholderText("Host or IP address")
        self.port = QSpinBox()
        self.port.setLocale(QLocale.c())
        self.port.setRange(1, 65535)
        self.port.setValue(5555)
        self._load_settings()
        self.device_list = QComboBox()
        self.device_list.currentIndexChanged.connect(self.clear_preview)
        form.addRow("ADB executable", self.adb_path)
        form.addRow("Host", self.host)
        form.addRow("Port", self.port)
        form.addRow("Selected device", self.device_list)
        layout.addLayout(form)
        buttons = QHBoxLayout()
        self.buttons = []
        for text, action in (
            ("Discover", self.refresh_devices),
            ("Connect", self.connect_device),
            ("Disconnect", self.disconnect_device),
            ("Refresh info", self.refresh_info),
            ("Capture", self.capture),
        ):
            button = QPushButton(text)
            button.clicked.connect(action)
            buttons.addWidget(button)
            self.buttons.append(button)
        layout.addLayout(buttons)
        self.save_button = QPushButton("Save screenshot PNG")
        self.save_button.clicked.connect(self.save_screenshot)
        layout.addWidget(self.save_button)
        self.status = QLabel(
            "Enter an ADB path or use adb from PATH, then discover devices."
        )
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.info_label = QLabel("No device selected.")
        self.info_label.setWordWrap(True)
        layout.addWidget(self.info_label)
        self.preview = QLabel("Screenshot preview")
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setMinimumHeight(200)
        self.preview.setObjectName("panel")
        layout.addWidget(self.preview, 1)
        self.adb_path.editingFinished.connect(self.save_settings)
        self.host.editingFinished.connect(self.save_settings)
        self.port.editingFinished.connect(self.save_settings)
        self._set_enabled(True)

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
        if enabled:
            selected = self.device_list.currentData() is not None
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
        self.worker.start()

    def _failed(self, message: str) -> None:
        notify(self, message, "error", status=self.status)

    def _finished(self) -> None:
        worker = self.worker
        self.worker = None
        self._set_enabled(True)
        if worker:
            worker.deleteLater()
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

    def refresh_devices(self) -> None:
        client = self.client_factory(self.adb_path.text())

        def show(devices):
            selected = self.device_list.currentData()
            self.device_list.clear()
            for device in devices:
                self.device_list.addItem(
                    f"{device.serial}  ·  {device.state}  {device.details}",
                    device.serial if device.state == "device" else None,
                )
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
            self.device_list.clear()
            for device in devices:
                self.device_list.addItem(
                    f"{device.serial}  ·  {device.state}  {device.details}",
                    device.serial if device.state == "device" else None,
                )
            self.device_list.setCurrentIndex(-1)
            notify(
                self,
                message + " Select an online device.",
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

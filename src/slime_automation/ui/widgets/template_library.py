"""Saved Screens, Buttons, and other images, with the flows that use them."""

from pathlib import Path

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QLocale, Qt, Signal
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from slime_automation.storage.buttons import ButtonLibrary
from slime_automation.storage.screens import Screen, ScreenStore
from slime_automation.storage.templates import Template, TemplateError, TemplateStore
from slime_automation.storage.workflows import WorkflowStore
from slime_automation.ui.dialogs.template_editor import TemplateEditor
from slime_automation.ui.pages.settings import read_creation_defaults
from slime_automation.ui.widgets.notifications import notify


class TemplateLibrary(QWidget):
    use_template = Signal(object, float)
    compare_templates = Signal(object)
    template_deleted = Signal(object)
    records_changed = Signal()
    screen_requested = Signal(str)

    def __init__(self, store=None, parent=None) -> None:
        super().__init__(parent)
        self.store = store or TemplateStore(
            Path.cwd() / ".slime-automation" / "templates"
        )
        self.screenshot = b""
        self.records: list[Template] = []
        self.rows: list[Screen | Template] = []
        layout = QVBoxLayout(self)
        title = QLabel("Library")
        title.setObjectName("pageTitle")
        layout.addWidget(title)
        info = QLabel(
            "Screens and their Buttons are made in Build Flow. Other images can be "
            "cropped or imported here."
        )
        info.setObjectName("intro")
        info.setWordWrap(True)
        layout.addWidget(info)
        row = QHBoxLayout()
        self.create_button = QPushButton("Crop screenshot")
        self.create_button.clicked.connect(self.create_from_screenshot)
        self.import_button = QPushButton("Import PNG")
        self.import_button.clicked.connect(self.import_png)
        row.addWidget(self.create_button)
        row.addWidget(self.import_button)
        layout.addLayout(row)
        self.items = QListWidget()
        self.items.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.items.setToolTip("Hold Ctrl to select several images to compare.")
        self.items.setAccessibleName("Saved Screens and images")
        self.items.setFixedHeight(220)
        self.items.currentRowChanged.connect(self.show_selected)
        layout.addWidget(self.items)
        self.details = QLabel("Nothing selected.")
        self.details.setWordWrap(True)
        layout.addWidget(self.details)
        self.preview = QLabel("Preview")
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setMinimumHeight(180)
        layout.addWidget(self.preview)
        actions = QHBoxLayout()
        self.open_button = QPushButton("Open in Build Flow")
        self.open_button.clicked.connect(self.open_screen)
        actions.addWidget(self.open_button)
        self.use_button = QPushButton("Use for matching")
        self.compare_button = QPushButton("Use selected to compare")
        self.edit_button = QPushButton("Edit details")
        self.crop_button = QPushButton("Recrop image")
        self.delete_button = QPushButton("Delete")
        self.use_button.clicked.connect(self.use_selected)
        self.compare_button.clicked.connect(self.use_for_comparison)
        self.edit_button.clicked.connect(self.edit_selected)
        self.crop_button.clicked.connect(self.recrop_selected)
        self.delete_button.clicked.connect(self.delete_selected)
        for button in (
            self.use_button,
            self.compare_button,
            self.edit_button,
            self.crop_button,
            self.delete_button,
        ):
            actions.addWidget(button)
        layout.addLayout(actions)
        self.message = QLabel("")
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        self.refresh()
        self.set_screenshot(b"")

    def set_screenshot(self, data: bytes) -> None:
        self.screenshot = data
        self.create_button.setEnabled(bool(data))

    @property
    def workflows(self) -> WorkflowStore:
        return WorkflowStore(
            self.store.directory.parent / "workflows", Path.cwd() / "workflows"
        )

    @property
    def buttons(self) -> ButtonLibrary:
        screens = ScreenStore(self.store.directory.parent / "screens")
        return ButtonLibrary(screens, self.store, self.workflows)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.refresh()  # Build Flow may have changed the files

    def refresh(self, selected_id=None) -> None:
        current = self.current()
        selected_id = selected_id or (current.id if current else None)
        self.records = self.store.list()
        self.rows = []
        self.items.clear()
        listed = set()
        for screen in self.buttons.screens.list():
            width, height = screen.resolution
            self._add_row(screen, f"{screen.name} · {width} × {height}")
            for item in self.records:
                if item.screen == screen.id:
                    self._add_row(item, f"    {item.label}")
                    listed.add(item.id)
        for item in self.records:
            if item.id not in listed:
                prefix = f"{item.category} / " if item.category else ""
                self._add_row(item, item.label if item.key else prefix + item.name)
        for index, item in enumerate(self.rows):
            if item.id == selected_id:
                self.items.setCurrentRow(index)
        self.show_selected()
        self.records_changed.emit()

    def _add_row(self, item: Screen | Template, text: str) -> None:
        self.rows.append(item)
        self.items.addItem(text)

    def current(self) -> Screen | Template | None:
        row = self.items.currentRow()
        return self.rows[row] if 0 <= row < len(self.rows) else None

    def selected(self) -> Template | None:
        item = self.current()
        return item if isinstance(item, Template) else None

    def users(self, item: Screen | Template) -> list[str]:
        """Names of the saved flows that use an image, or any Button of a Screen."""
        library = self.buttons
        images = library.buttons(item.id) if isinstance(item, Screen) else [item]
        entries = {e.path: e.workflow.name for i in images for e in library.uses(i)}
        return sorted(entries.values(), key=str.casefold)

    def show_selected(self, *_):
        item, image = self.current(), self.selected()
        for button in (
            self.use_button,
            self.compare_button,
            self.edit_button,
            self.crop_button,
            self.delete_button,
        ):
            button.setEnabled(image is not None)
        if image and image.key:
            self.crop_button.setEnabled(False)
            self.delete_button.setEnabled(False)
        self.open_button.setEnabled(
            isinstance(item, Screen) or bool(image and image.key)
        )
        self.preview.clear()
        if not item:
            self.details.setText("Nothing selected.")
            self.preview.setText("Preview")
            return
        lines = [item.name]
        if image:
            lines[0] = f"{image.label} · threshold {image.threshold:.2f}"
        try:
            users = self.users(item)
            lines.append(
                f"Used by: {', '.join(users)}"
                if users
                else "Not used by any saved flow."
            )
        except OSError as exc:
            lines.append(f"Cannot read flows: {exc}")
        if not image or image.key:
            lines.append("Change or delete it in Build Flow.")
        self.details.setText("\n".join(lines))
        pixmap = QPixmap(str(item.path))
        self.preview.setPixmap(
            pixmap.scaled(
                320,
                180,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        )

    def open_screen(self) -> None:
        item = self.current()
        if isinstance(item, Screen):
            self.screen_requested.emit(item.id)
        elif item is not None and item.screen:
            self.screen_requested.emit(item.screen)

    def use_selected(self):
        item = self.selected()
        if item:
            self.use_template.emit(item.path, item.threshold)
            self.message.setText("Template selected for matching below.")

    def use_for_comparison(self):
        rows = sorted(index.row() for index in self.items.selectedIndexes())
        paths = [
            item.path
            for item in (self.rows[row] for row in rows)
            if isinstance(item, Template)
        ]
        if paths:
            self.compare_templates.emit(paths)
            self.message.setText(
                f"{len(paths)} template(s) selected for comparison below."
            )

    def create_from_screenshot(self):
        image = QImage.fromData(self.screenshot, "PNG")
        if image.isNull():
            notify(
                self,
                "Capture a valid device screenshot first.",
                "warning",
                status=self.message,
            )
            return
        self._create(image)

    def import_png(self):
        filename, _ = QFileDialog.getOpenFileName(
            self, "Import PNG", "", "PNG images (*.png)"
        )
        if filename:
            image = QImage(filename, "PNG")
            if image.isNull():
                notify(self, "Could not load PNG image.", "error", status=self.message)
            else:
                self._create(image)

    def _create(self, image: QImage):
        dialog = TemplateEditor(image, self)
        dialog.threshold.setValue(
            read_creation_defaults(
                Path.cwd() / ".slime-automation" / "preferences.json"
            )[0]
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        data = QByteArray()
        buffer = QBuffer(data)
        if not buffer.open(
            QIODevice.OpenModeFlag.WriteOnly
        ) or not dialog.crop_image().save(buffer, "PNG"):
            notify(
                self, "Could not encode template image.", "error", status=self.message
            )
            return
        try:
            item = self.store.create(
                bytes(data),
                dialog.name.text(),
                dialog.category.text(),
                dialog.threshold.value(),
            )
            self.refresh(item.id)
            notify(self, "Template saved.", "success", status=self.message)
        except (TemplateError, OSError) as exc:
            notify(self, str(exc), "error", status=self.message)

    def save_details(
        self, item: Template, name: str, category: str, threshold: float
    ) -> None:
        name = name.strip()
        if name != item.name:
            if item.key:
                self.buttons.rename(item, name)
            elif users := self.users(item):
                raise TemplateError(
                    f"The name cannot change, because it is used by: {', '.join(users)}."
                )
        self.store.update(item.id, name, category, threshold)

    def edit_selected(self):
        item = self.selected()
        if not item:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Edit template details")
        layout = QVBoxLayout(dialog)
        form = QFormLayout()
        name, category = QLineEdit(item.name), QLineEdit(item.category)
        category.setEnabled(not item.key)  # a Button's category is its Screen
        threshold = QDoubleSpinBox()
        threshold.setLocale(QLocale.c())
        threshold.setRange(0, 1)
        threshold.setSingleStep(0.05)
        threshold.setValue(item.threshold)
        form.addRow("Name", name)
        form.addRow("Category", category)
        form.addRow("Threshold", threshold)
        layout.addLayout(form)
        error = QLabel("")
        error.setWordWrap(True)
        layout.addWidget(error)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save
            | QDialogButtonBox.StandardButton.Cancel
        )

        def save():
            try:
                self.save_details(
                    item, name.text(), category.text(), threshold.value()
                )
            except (TemplateError, OSError) as exc:
                error.setText(str(exc))
                return
            dialog.accept()

        buttons.accepted.connect(save)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.refresh(item.id)
            notify(self, "Template details updated.", "success", status=self.message)

    def recrop_selected(self):
        item = self.selected()
        if not item:
            return
        image = QImage(str(item.path), "PNG")
        if image.isNull():
            notify(self, "Could not load template image.", "error", status=self.message)
            return
        dialog = TemplateEditor(image, self)
        dialog.name.setText(item.name)
        dialog.category.setText(item.category)
        dialog.threshold.setValue(item.threshold)
        dialog.name.setEnabled(False)
        dialog.category.setEnabled(False)
        dialog.threshold.setEnabled(False)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        choice = QMessageBox.question(
            self,
            "Replace template image",
            "Replace the existing template image with this crop?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if choice != QMessageBox.StandardButton.Yes:
            return
        data = QByteArray()
        buffer = QBuffer(data)
        if not buffer.open(
            QIODevice.OpenModeFlag.WriteOnly
        ) or not dialog.crop_image().save(buffer, "PNG"):
            notify(
                self, "Could not encode template image.", "error", status=self.message
            )
            return
        try:
            self.store.replace_image(item.id, bytes(data))
            self.refresh(item.id)
            notify(self, "Template image updated.", "success", status=self.message)
        except (TemplateError, OSError) as exc:
            notify(self, str(exc), "error", status=self.message)

    def delete_selected(self):
        item = self.selected()
        if not item:
            return
        try:
            users = self.users(item)
        except OSError as exc:
            notify(self, str(exc), "error", status=self.message)
            return
        if users:
            notify(
                self,
                f"'{item.name}' is used by: {', '.join(users)}.",
                "warning",
                status=self.message,
            )
            return
        choice = QMessageBox.question(
            self,
            "Delete template",
            f'Delete "{item.name}" and its saved image?',
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if choice != QMessageBox.StandardButton.Yes:
            return
        try:
            self.store.delete(item.id)
            self.template_deleted.emit(item.path)
            self.refresh()
            notify(self, "Template deleted.", "success", status=self.message)
        except (TemplateError, OSError) as exc:
            notify(self, str(exc), "error", status=self.message)

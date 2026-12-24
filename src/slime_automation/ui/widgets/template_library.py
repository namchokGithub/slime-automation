"""Local template library and creation controls."""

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

from slime_automation.storage.templates import TemplateError, TemplateStore
from slime_automation.ui.dialogs.template_editor import TemplateEditor
from slime_automation.ui.pages.settings import read_creation_defaults
from slime_automation.ui.widgets.notifications import notify


class TemplateLibrary(QWidget):
    use_template = Signal(object, float)
    compare_templates = Signal(object)
    template_deleted = Signal(object)
    records_changed = Signal()

    def __init__(self, store=None, parent=None) -> None:
        super().__init__(parent)
        self.store = store or TemplateStore(
            Path.cwd() / ".slime-automation" / "templates"
        )
        self.screenshot = b""
        self.records = []
        layout = QVBoxLayout(self)
        title = QLabel("Saved templates")
        title.setObjectName("pageTitle")
        layout.addWidget(title)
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
        self.items.setToolTip("Hold Ctrl to select multiple templates for comparison.")
        self.items.setAccessibleName("Saved templates")
        self.items.setMaximumHeight(140)
        self.items.currentRowChanged.connect(self.show_selected)
        layout.addWidget(self.items)
        self.details = QLabel("No saved template selected.")
        self.details.setWordWrap(True)
        layout.addWidget(self.details)
        self.preview = QLabel("Template preview")
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setMinimumHeight(100)
        layout.addWidget(self.preview)
        actions = QHBoxLayout()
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

    def refresh(self, selected_id=None) -> None:
        self.records = self.store.list()
        self.items.clear()
        for item in self.records:
            self.items.addItem(f"{item.category or 'Uncategorized'} / {item.name}")
        if selected_id:
            for index, item in enumerate(self.records):
                if item.id == selected_id:
                    self.items.setCurrentRow(index)
                    break
        self.show_selected()
        self.records_changed.emit()

    def selected(self):
        row = self.items.currentRow()
        return self.records[row] if 0 <= row < len(self.records) else None

    def show_selected(self, *_):
        item = self.selected()
        for button in (
            self.use_button,
            self.compare_button,
            self.edit_button,
            self.crop_button,
            self.delete_button,
        ):
            button.setEnabled(item is not None)
        if item and item.key:
            self.crop_button.setEnabled(False)
            self.delete_button.setEnabled(False)
        self.preview.clear()
        if not item:
            self.details.setText("No saved template selected.")
            self.preview.setText("Template preview")
            return
        self.details.setText(
            f"{item.name} · {item.category or 'Uncategorized'} · threshold {item.threshold:.2f}"
            + (" · Redraw or delete this Button in Flow Builder." if item.key else "")
        )
        pixmap = QPixmap(str(item.path))
        self.preview.setPixmap(
            pixmap.scaled(
                220,
                140,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        )

    def use_selected(self):
        item = self.selected()
        if item:
            self.use_template.emit(item.path, item.threshold)
            self.message.setText("Template selected for matching below.")

    def use_for_comparison(self):
        rows = sorted(index.row() for index in self.items.selectedIndexes())
        paths = [self.records[row].path for row in rows if 0 <= row < len(self.records)]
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

    def edit_selected(self):
        item = self.selected()
        if not item:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Edit template details")
        layout = QVBoxLayout(dialog)
        form = QFormLayout()
        name, category = QLineEdit(item.name), QLineEdit(item.category)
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
        layout.addWidget(error)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save
            | QDialogButtonBox.StandardButton.Cancel
        )

        def save():
            try:
                self.store.update(
                    item.id, name.text(), category.text(), threshold.value()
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

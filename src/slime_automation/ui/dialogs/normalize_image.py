"""Select the game area of a screenshot whose aspect ratio differs from the device."""

from PySide6.QtCore import QRect, QRectF
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QVBoxLayout

from slime_automation.engine.flow_builder import lock_aspect
from slime_automation.ui.dialogs.template_editor import CropView


class NormalizeImageDialog(QDialog):
    def __init__(self, image: QImage, target: tuple[int, int], parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Select the game area")
        self.resize(900, 700)
        self.target = target
        self.bounds = (image.width(), image.height())
        self.selected: tuple[int, int, int, int] | None = None
        layout = QVBoxLayout(self)
        note = QLabel(
            f"This image is {image.width()} × {image.height()} but the device is "
            f"{target[0]} × {target[1]}. Drag around the game screen only "
            "(no window frame). The selection keeps the device's shape."
        )
        note.setWordWrap(True)
        layout.addWidget(note)
        self.view = CropView(image)
        self.view.selection.connect(self._select)
        layout.addWidget(self.view, 1)
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(False)
        layout.addWidget(self.buttons)

    def _select(self, rect: QRect) -> None:
        if rect.width() < 2 or rect.height() < 2:
            return
        self.selected = lock_aspect(
            (rect.x(), rect.y(), rect.width(), rect.height()), self.target, self.bounds
        )
        self.view.selection_item.setRect(QRectF(QRect(*self.selected)))
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(True)

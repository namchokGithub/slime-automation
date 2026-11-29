"""Crop a screenshot with a mouse or exact pixel coordinates."""

from PySide6.QtCore import QLocale, QPoint, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPen, QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QGraphicsScene,
    QGraphicsView,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QRubberBand,
    QSpinBox,
    QVBoxLayout,
)


class CropView(QGraphicsView):
    selection = Signal(QRect)

    def __init__(self, image: QImage) -> None:
        super().__init__()
        scene = QGraphicsScene(self)
        scene.addPixmap(QPixmap.fromImage(image))
        scene.setSceneRect(0, 0, image.width(), image.height())
        self.selection_item = scene.addRect(QRectF(), QPen(QColor("#62efb5"), 2))
        self.selection_item.setZValue(1)
        self.setScene(scene)
        self.setMinimumSize(440, 260)
        self.band = QRubberBand(QRubberBand.Shape.Rectangle, self.viewport())
        self.origin = QPoint()
        self.dragging = False
        self.panning = False
        self.last = QPoint()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.origin = event.position().toPoint()
            self.band.setGeometry(QRect(self.origin, self.origin))
            self.band.show()
            self.dragging = True
        elif event.button() == Qt.MouseButton.MiddleButton:
            self.panning = True
            self.last = event.position().toPoint()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        point = event.position().toPoint()
        if self.dragging:
            self.band.setGeometry(QRect(self.origin, point).normalized())
        elif self.panning:
            delta = point - self.last
            self.horizontalScrollBar().setValue(
                self.horizontalScrollBar().value() - delta.x()
            )
            self.verticalScrollBar().setValue(
                self.verticalScrollBar().value() - delta.y()
            )
            self.last = point
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.dragging:
            self.dragging = False
            self.band.hide()
            rect = (
                QRectF(
                    self.mapToScene(self.origin),
                    self.mapToScene(event.position().toPoint()),
                )
                .normalized()
                .toAlignedRect()
            )
            rect = rect.intersected(self.sceneRect().toRect())
            self.selection.emit(rect)
        elif event.button() == Qt.MouseButton.MiddleButton:
            self.panning = False
        else:
            super().mouseReleaseEvent(event)


class TemplateEditor(QDialog):
    def __init__(self, image: QImage, parent=None) -> None:
        super().__init__(parent)
        self.image = image
        self.setWindowTitle("Create template")
        self.resize(900, 700)
        layout = QVBoxLayout(self)
        layout.addWidget(
            QLabel(
                "Drag to select. Use the scrollbars or middle mouse to pan; zoom with the buttons."
            )
        )
        self.view = CropView(image)
        layout.addWidget(self.view, 1)
        zoom = QHBoxLayout()
        for title, factor in (("Zoom in", 1.25), ("Zoom out", 0.8)):
            button = QPushButton(title)
            button.clicked.connect(
                lambda checked=False, f=factor: self.view.scale(f, f)
            )
            zoom.addWidget(button)
        layout.addLayout(zoom)
        form = QFormLayout()
        self.name = QLineEdit()
        self.category = QLineEdit()
        self.threshold = QDoubleSpinBox()
        self.threshold.setLocale(QLocale.c())
        self.threshold.setRange(0, 1)
        self.threshold.setSingleStep(0.05)
        self.threshold.setValue(0.8)
        form.addRow("Name", self.name)
        form.addRow("Category", self.category)
        form.addRow("Threshold", self.threshold)
        row = QHBoxLayout()
        self.x, self.y, self.width, self.height = [QSpinBox() for _ in range(4)]
        for label, spin, maximum in (
            ("X", self.x, image.width() - 1),
            ("Y", self.y, image.height() - 1),
            ("Width", self.width, image.width()),
            ("Height", self.height, image.height()),
        ):
            spin.setLocale(QLocale.c())
            spin.setRange(0, max(0, maximum))
            spin.setAccessibleName(label)
            row.addWidget(QLabel(label))
            row.addWidget(spin)
        form.addRow("Selection (pixels)", row)
        layout.addLayout(form)
        self.error = QLabel("")
        self.error.setWordWrap(True)
        layout.addWidget(self.error)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save
            | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.validate_and_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.view.selection.connect(self.set_selection)
        for spin in (self.x, self.y, self.width, self.height):
            spin.valueChanged.connect(self.update_selection_outline)

    def set_selection(self, rect: QRect) -> None:
        self.x.setValue(rect.x())
        self.y.setValue(rect.y())
        self.width.setValue(rect.width())
        self.height.setValue(rect.height())

    def update_selection_outline(self) -> None:
        self.view.selection_item.setRect(QRectF(self.selection_rect()))

    def selection_rect(self) -> QRect:
        return QRect(
            self.x.value(), self.y.value(), self.width.value(), self.height.value()
        )

    def crop_image(self) -> QImage:
        return self.image.copy(self.selection_rect())

    def validate_and_accept(self) -> None:
        rect = self.selection_rect()
        if (
            not self.name.text().strip()
            or rect.width() < 2
            or rect.height() < 2
            or rect.x() + rect.width() > self.image.width()
            or rect.y() + rect.height() > self.image.height()
        ):
            self.error.setText(
                "Enter a name and select an area of at least 2 × 2 pixels inside the image."
            )
            return
        self.accept()

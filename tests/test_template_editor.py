import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from slime_automation.ui.dialogs.template_editor import TemplateEditor


def test_crop_coordinates_and_metadata():
    app = QApplication.instance() or QApplication([])
    image = QImage(200, 100, QImage.Format.Format_RGB32)
    image.fill(Qt.GlobalColor.red)
    dialog = TemplateEditor(image)
    dialog.show()
    app.processEvents()
    dialog.x.setValue(12)
    dialog.y.setValue(15)
    dialog.width.setValue(40)
    dialog.height.setValue(20)
    assert dialog.crop_image().size().width() == 40
    assert dialog.crop_image().size().height() == 20
    assert dialog.selection_rect().x() == 12
    dialog.close()


def test_mouse_selection_maps_to_image_pixels():
    app = QApplication.instance() or QApplication([])
    image = QImage(200, 100, QImage.Format.Format_RGB32)
    image.fill(Qt.GlobalColor.blue)
    dialog = TemplateEditor(image)
    dialog.show()
    app.processEvents()
    start = dialog.view.mapFromScene(20, 10)
    end = dialog.view.mapFromScene(70, 50)
    QTest.mousePress(dialog.view.viewport(), Qt.MouseButton.LeftButton, pos=start)
    QTest.mouseMove(dialog.view.viewport(), end)
    QTest.mouseRelease(dialog.view.viewport(), Qt.MouseButton.LeftButton, pos=end)
    assert dialog.selection_rect().width() == 50
    assert dialog.selection_rect().height() == 40
    dialog.close()

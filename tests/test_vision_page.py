import os
import time

import cv2
import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication

from slime_automation.ui.pages.vision import VisionPage


def test_matching_page_with_latest_screenshot(tmp_path):
    app = QApplication.instance() or QApplication([])
    rng = np.random.default_rng(10)
    img = rng.integers(0, 256, (80, 100, 3), dtype=np.uint8)
    template = img[20:35, 25:40]
    ok, screen = cv2.imencode(".png", img)
    assert ok
    path = tmp_path / "template.png"
    ok, buf = cv2.imencode(".png", template)
    assert ok
    path.write_bytes(buf.tobytes())
    page = VisionPage()
    page.set_screenshot(screen.tobytes())
    page.set_templates([path])
    page.run_match()
    deadline = time.monotonic() + 5
    while page.busy and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.005)
    app.processEvents()
    assert not page.busy
    assert "25, 20" in page.status.text()
    assert not page.image.isNull()
    page.set_screenshot(b"")
    assert not page.run_button.isEnabled()
    page.close()


def test_main_window_uses_vision_page_and_receives_screenshot():
    from slime_automation.ui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    rows = [window.navigation.item(i).text() for i in range(window.navigation.count())]
    window.navigation.setCurrentRow(rows.index("Templates"))
    assert window.pages.currentWidget() is window.vision_page
    window.devices_page.screenshot_changed.emit(b"test")
    assert window.vision_page.screenshot == b"test"
    window.close()
    app.processEvents()


def test_rejects_bad_partial_roi(tmp_path):
    app = QApplication.instance() or QApplication([])
    page = VisionPage()
    page.set_screenshot(b"png")
    page.set_templates([tmp_path / "template.png"])
    page.roi_fields[0].setText("1")
    page.run_match()
    assert "all four ROI" in page.status.text()
    assert not page.busy
    page.close()
    app.processEvents()


def test_numeric_inputs_use_arabic_digits_with_localized_numerals():
    from PySide6.QtCore import QLocale

    from slime_automation.ui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    original = QLocale()
    try:
        QLocale.setDefault(QLocale(QLocale.Language.Arabic, QLocale.Country.Egypt))
        window = MainWindow()
        window.devices_page.port.setValue(6610)
        window.vision_page.threshold.setValue(0.8)
        assert window.devices_page.port.text() == "6610"
        assert window.vision_page.threshold.text() == "0.80"
        assert window.vision_page.roi_fields[0].validator().locale().zeroDigit() == "0"
        window.close()
        app.processEvents()
    finally:
        QLocale.setDefault(original)


def test_multiscale_enabled_by_default_and_shows_size(tmp_path):
    app = QApplication.instance() or QApplication([])
    rng = np.random.default_rng(123)
    template = rng.integers(0, 256, (40, 50, 3), dtype=np.uint8)
    image = rng.integers(0, 100, (100, 130, 3), dtype=np.uint8)
    image[45:77, 60:100] = cv2.resize(template, (40, 32), interpolation=cv2.INTER_AREA)
    _, screen = cv2.imencode(".png", image)
    _, data = cv2.imencode(".png", template)
    path = tmp_path / "item.png"
    path.write_bytes(data.tobytes())
    page = VisionPage()
    assert page.multi_scale.isChecked()
    page.set_screenshot(screen.tobytes())
    page.set_templates([path])
    page.threshold.setValue(0.95)
    page.run_match()
    deadline = time.monotonic() + 5
    while page.busy and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.005)
    app.processEvents()
    assert "80%" in page.status.text()
    page.close()


def test_library_screenshot_and_matching_integration(tmp_path):
    from slime_automation.storage.templates import TemplateStore

    app = QApplication.instance() or QApplication([])
    page = VisionPage()
    page.library.store = TemplateStore(tmp_path)
    image = np.random.default_rng(11).integers(0, 256, (40, 40, 3), dtype=np.uint8)
    _, encoded = cv2.imencode(".png", image)
    item = page.library.store.create(encoded.tobytes(), "Icon", "Test", 0.91)
    page.library.refresh(item.id)
    page.set_screenshot(encoded.tobytes())
    assert page.library.create_button.isEnabled()
    page.library.use_selected()
    assert page.paths == [item.path]
    assert page.threshold.value() == 0.91
    page.set_screenshot(b"")
    assert not page.library.create_button.isEnabled()
    page.close()
    app.processEvents()


def test_compare_screens_warns_when_multiple_templates_match(tmp_path):
    app = QApplication.instance() or QApplication([])
    rng = np.random.default_rng(55)
    img = rng.integers(0, 256, (50, 60, 3), dtype=np.uint8)
    _, image = cv2.imencode(".png", img)
    _, part = cv2.imencode(".png", img[10:25, 15:30])
    screen = tmp_path / "screen.png"
    screen.write_bytes(image.tobytes())
    first = tmp_path / "first.png"
    first.write_bytes(part.tobytes())
    second = tmp_path / "second.png"
    second.write_bytes(part.tobytes())
    page = VisionPage()
    page.set_templates([first, second])
    page.set_comparison_screens([screen])
    page.multi_scale.setChecked(False)
    page.compare_screens()
    deadline = time.monotonic() + 5
    while page.busy and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.005)
    app.processEvents()
    assert "ambiguous" in page.comparison.text().lower()
    assert (
        "first.png" in page.comparison.text() and "second.png" in page.comparison.text()
    )
    page.close()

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
    window.navigation.setCurrentRow(3)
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

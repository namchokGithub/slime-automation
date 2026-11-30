import os
import time

import cv2
import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication

from slime_automation.storage.templates import TemplateStore
from slime_automation.ui.pages.vision import VisionPage


def test_compare_retry_screens_and_change_threshold(tmp_path):
    app = QApplication.instance() or QApplication([])
    rng = np.random.default_rng(43)
    screen = rng.integers(0, 256, (60, 80, 3), dtype=np.uint8)
    _, screenshot = cv2.imencode(".png", screen)
    _, first = cv2.imencode(".png", screen[5:20, 10:25])
    _, second = cv2.imencode(".png", screen[30:45, 40:55])
    page = VisionPage()
    page.library.store = TemplateStore(tmp_path / "templates")
    page.library.store.create(first.tobytes(), "retry_available", "", 0.8)
    page.library.store.create(second.tobytes(), "retry_exhausted", "", 0.8)
    page.library.refresh()
    page.set_screenshot(screenshot.tobytes())
    panel = page.retry_comparison
    panel.multiscale.setChecked(False)
    panel.compare()
    deadline = time.monotonic() + 5
    while page.busy and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.005)
    app.processEvents()
    assert not page.busy
    assert panel.table.rowCount() == 1
    assert "1.0000" in panel.table.item(0, 2).text()
    assert "1.0000" in panel.table.item(0, 3).text()
    assert "ambiguous" in panel.table.item(0, 4).text()
    panel.table.cellWidget(0, 1).setCurrentIndex(1)
    assert "ambiguous" in panel.table.item(0, 4).text()
    panel.threshold.setValue(1.0)
    assert panel.table.item(0, 2).text()
    page.set_screenshot(b"")
    assert panel.table.rowCount() == 0
    page.close()

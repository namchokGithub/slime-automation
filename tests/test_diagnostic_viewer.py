import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import pytest
from PySide6.QtWidgets import QApplication

from slime_automation.ui.dialogs.diagnostic import DiagnosticRecord, DiagnosticViewer


def test_diagnostic_viewer_shows_dimensions_and_capture_limitation(tmp_path):
    import cv2
    import numpy as np

    app = QApplication.instance() or QApplication([])
    data = cv2.imencode(".png", np.zeros((12, 20, 3), dtype=np.uint8))[1].tobytes()
    record = DiagnosticRecord.from_png(data, tmp_path / "image.png")
    dialog = DiagnosticViewer(record)
    assert "20 × 12" in dialog.details.text()
    assert "after failure" in dialog.details.text()
    assert "Saved locally: image.png" in dialog.details.text()
    assert str(tmp_path) not in dialog.details.text()
    dialog.show_original()
    assert dialog.image.pixmap().width() == 20
    dialog.close()
    app.processEvents()


def test_invalid_diagnostic_is_rejected():
    app = QApplication.instance() or QApplication([])
    with pytest.raises(ValueError):
        DiagnosticRecord.from_png(b"bad", None)
    app.processEvents()


def test_fit_mode_never_exceeds_preview_viewport():
    import cv2
    import numpy as np

    app = QApplication.instance() or QApplication([])
    data = cv2.imencode(".png", np.zeros((900, 1600, 3), dtype=np.uint8))[1].tobytes()
    dialog = DiagnosticViewer(DiagnosticRecord.from_png(data, None))
    dialog.resize(500, 350)
    dialog.show()
    for _ in range(5):
        app.processEvents()
    viewport = dialog.scroll.viewport().size()
    pixmap = dialog.image.pixmap().size()
    assert pixmap.width() <= viewport.width()
    assert pixmap.height() <= viewport.height()
    dialog.close()
    app.processEvents()

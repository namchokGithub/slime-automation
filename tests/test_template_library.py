import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import cv2
import numpy as np
from PySide6.QtWidgets import QApplication

from slime_automation.storage.templates import TemplateStore
from slime_automation.ui.widgets.template_library import TemplateLibrary


def png():
    return cv2.imencode(".png", np.arange(1200, dtype=np.uint8).reshape(20, 20, 3))[
        1
    ].tobytes()


def test_library_selects_saved_template(tmp_path):
    app = QApplication.instance() or QApplication([])
    store = TemplateStore(tmp_path)
    item = store.create(png(), "Daily", "Quests", 0.9)
    library = TemplateLibrary(store=store)
    selected = []
    library.use_template.connect(
        lambda path, threshold: selected.append((path, threshold))
    )
    library.items.setCurrentRow(0)
    library.use_selected()
    assert selected == [(item.path, 0.9)]
    assert "Daily" in library.details.text()
    library.close()
    app.processEvents()


def test_library_can_send_multiple_saved_templates_for_comparison(tmp_path):
    from PySide6.QtCore import QItemSelectionModel

    app = QApplication.instance() or QApplication([])
    store = TemplateStore(tmp_path)
    first = store.create(png(), "first", "", 0.8)
    second = store.create(png(), "second", "", 0.8)
    library = TemplateLibrary(store=store)
    for i in range(2):
        index = library.items.model().index(i, 0)
        library.items.selectionModel().select(
            index, QItemSelectionModel.SelectionFlag.Select
        )
    results = []
    library.compare_templates.connect(results.append)
    library.use_for_comparison()
    assert set(results[0]) == {first.path, second.path}
    library.close()
    app.processEvents()

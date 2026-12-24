"""Compare retry templates on manually selected screenshots."""

from pathlib import Path

from PySide6.QtCore import QLocale, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from slime_automation.ui.pages.devices import AdbWorker
from slime_automation.ui.widgets.notifications import notify, strip_paths
from slime_automation.vision.matching import MatchError, decode_png, load_png
from slime_automation.vision.retry_comparison import (
    compare_retry_image,
    evaluate_result,
    suggest_thresholds,
)
from slime_automation.vision.retry_count import read_retry_count


class RetryComparison(QGroupBox):
    busy_changed = Signal()

    def __init__(self, library, parent=None):
        super().__init__("Compare retry states", parent)
        self.library = library
        self.worker = None
        self.screenshot = b""
        self.paths = []
        self.rows = []
        self.generation = 0
        layout = QVBoxLayout(self)
        note = QLabel(
            "Compare templates and experimentally read the count with Windows OCR. Verify the number in the screenshot. This does not check the result-screen marker or change the retry check's 0.80 threshold."
        )
        note.setObjectName("intro")
        note.setWordWrap(True)
        layout.addWidget(note)
        form = QFormLayout()
        self.available = QComboBox()
        self.exhausted = QComboBox()
        form.addRow("Retry available template", self.available)
        form.addRow("Retry exhausted template", self.exhausted)
        self.threshold = QDoubleSpinBox()
        self.threshold.setLocale(QLocale.c())
        self.threshold.setRange(0, 1)
        self.threshold.setDecimals(3)
        self.threshold.setSingleStep(0.01)
        self.threshold.setValue(0.8)
        form.addRow("Trial threshold", self.threshold)
        self.multiscale = QCheckBox("Search multiple sizes (20–200%)")
        self.multiscale.setChecked(True)
        form.addRow("", self.multiscale)
        self.latest = QCheckBox("Include latest device screenshot")
        self.latest.setChecked(True)
        form.addRow("", self.latest)
        layout.addLayout(form)
        self.choose = QPushButton("Select PNG screenshots")
        self.choose.clicked.connect(self.choose_screens)
        layout.addWidget(self.choose)
        self.selected = QLabel("No screenshot files selected.")
        self.selected.setWordWrap(True)
        layout.addWidget(self.selected)
        self.run = QPushButton("Compare retry templates")
        self.run.clicked.connect(self.compare)
        layout.addWidget(self.run)
        self.cancel_button = QPushButton("Cancel comparison")
        self.cancel_button.clicked.connect(self.cancel)
        layout.addWidget(self.cancel_button)
        self.status = QLabel("Select both templates and at least one screenshot.")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(
            [
                "Screenshot",
                "Expected",
                "Available score",
                "Exhausted score",
                "Result",
                "Count (OCR)",
            ]
        )
        self.table.setMinimumHeight(180)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        layout.addWidget(self.table)
        self.guidance = QLabel(
            "Label at least one available and one exhausted screenshot to explore threshold ranges. Scores shown are rounded; full precision is used for decisions."
        )
        self.guidance.setWordWrap(True)
        layout.addWidget(self.guidance)
        for widget in (self.available, self.exhausted):
            widget.currentIndexChanged.connect(self.invalidate)
        self.multiscale.toggled.connect(self.invalidate)
        self.latest.toggled.connect(self.invalidate)
        self.threshold.valueChanged.connect(self.update_results)
        library.records_changed.connect(self.refresh_templates)
        self.refresh_templates()
        self.enabled_state()

    @property
    def busy(self):
        return self.worker is not None

    def enabled_state(self):
        for widget in (
            self.available,
            self.exhausted,
            self.multiscale,
            self.latest,
            self.choose,
            self.run,
        ):
            widget.setEnabled(not self.busy)
        self.cancel_button.setEnabled(self.busy)

    def refresh_templates(self):
        for combo, default in (
            (self.available, "retry_available"),
            (self.exhausted, "retry_exhausted"),
        ):
            old = combo.currentData()
            combo.blockSignals(True)
            combo.clear()
            combo.addItem("Select a saved template", None)
            for item in self.library.records:
                combo.addItem(f"{item.name} ({item.id[:8]})", str(item.path))
            index = combo.findData(old) if old else -1
            if index < 1:
                matches = [
                    i + 1
                    for i, item in enumerate(self.library.records)
                    if item.name == default
                ]
                index = matches[0] if len(matches) == 1 else 0
            combo.setCurrentIndex(index)
            combo.blockSignals(False)
        self.invalidate()

    def invalidate(self, *_):
        self.generation += 1
        self.rows = []
        self.table.setRowCount(0)
        self.status.setText("Inputs changed. Run comparison to see scores.")
        self.update_results()

    def set_screenshot(self, data):
        self.screenshot = data
        if self.latest.isChecked():
            self.invalidate()

    def choose_screens(self):
        names, _ = QFileDialog.getOpenFileNames(
            self, "Select screenshots", "", "PNG images (*.png)"
        )
        if names:
            self.set_screens([Path(name) for name in names])

    def set_screens(self, paths):
        self.paths = list(paths)
        self.selected.setText(f"{len(paths)} screenshot file(s) selected.")
        self.invalidate()

    def compare(self):
        if self.busy:
            return
        available, exhausted = (
            self.available.currentData(),
            self.exhausted.currentData(),
        )
        if not available or not exhausted or available == exhausted:
            notify(
                self,
                "Select two different saved templates.",
                "warning",
                status=self.status,
            )
            return
        sources = [(p.name, p) for p in self.paths]
        if self.latest.isChecked() and self.screenshot:
            sources.insert(0, ("Latest device screenshot", bytes(self.screenshot)))
        if not sources:
            notify(
                self,
                "Capture a device screenshot or select PNG screenshot files.",
                "warning",
                status=self.status,
            )
            return
        self.invalidate()
        generation = self.generation
        multi_scale = self.multiscale.isChecked()

        def operation(worker):
            a, b = load_png(Path(available)), load_png(Path(exhausted))
            result = []
            for name, source in sources:
                if worker.isInterruptionRequested():
                    return []
                try:
                    screen = (
                        decode_png(source)
                        if isinstance(source, bytes)
                        else load_png(source)
                    )
                    scores = compare_retry_image(
                        screen,
                        a,
                        b,
                        multi_scale=multi_scale,
                        cancelled=worker.isInterruptionRequested,
                    )
                    count, ocr_detail = read_retry_count(
                        screen, a, b, cancelled=worker.isInterruptionRequested
                    )
                    result.append(
                        (
                            name,
                            name,
                            scores,
                            "",
                            count,
                            ocr_detail,
                        )
                    )
                except MatchError as exc:
                    clean_error = strip_paths(str(exc))
                    result.append((name, name, None, clean_error, None, clean_error))
            return result

        def show(results):
            if generation != self.generation:
                return
            self.rows = [
                [name, source, scores, error, "unlabeled", count, ocr_detail]
                for name, source, scores, error, count, ocr_detail in results
            ]
            self.table.setRowCount(len(self.rows))
            for index, (name, source, scores, error, _, count, ocr_detail) in enumerate(
                self.rows
            ):
                item = QTableWidgetItem(name)
                item.setToolTip(source)
                self.table.setItem(index, 0, item)
                combo = QComboBox()
                for label, value in (
                    ("Not labeled", "unlabeled"),
                    ("Available", "available"),
                    ("Exhausted", "exhausted"),
                    ("Other", "other"),
                ):
                    combo.addItem(label, value)
                combo.currentIndexChanged.connect(
                    lambda _i, row=index, c=combo: self.set_expected(
                        row, c.currentData()
                    )
                )
                self.table.setCellWidget(index, 1, combo)
                for col, score, scale, problem in (
                    (
                        2,
                        scores.available_score if scores else None,
                        scores.available_scale if scores else 1,
                        scores.available_error if scores else error,
                    ),
                    (
                        3,
                        scores.exhausted_score if scores else None,
                        scores.exhausted_scale if scores else 1,
                        scores.exhausted_error if scores else error,
                    ),
                ):
                    item = QTableWidgetItem(
                        f"{score:.4f} ({scale:.0%})"
                        if score is not None
                        else "Unavailable"
                    )
                    item.setToolTip(problem)
                    self.table.setItem(index, col, item)
                item = QTableWidgetItem(
                    str(count) if count is not None else "Unreadable"
                )
                item.setToolTip(ocr_detail)
                self.table.setItem(index, 5, item)
            self.table.resizeColumnsToContents()
            notify(
                self,
                "Comparison complete. Set expected states to check cross-matches.",
                "success",
                status=self.status,
            )
            self.update_results()

        self.worker = AdbWorker(operation, self)
        self.worker.succeeded.connect(show)
        self.worker.failed.connect(
            lambda error: notify(
                self, f"Comparison failed: {error}", "error", status=self.status
            )
        )
        self.worker.finished.connect(self.finished)
        self.status.setText("Comparing screenshots…")
        self.enabled_state()
        self.busy_changed.emit()
        self.worker.start()

    def set_expected(self, index, expected):
        if index < len(self.rows):
            self.rows[index][4] = expected
            self.update_results()

    def update_results(self, *_):
        labeled = []
        for index, (_, _, scores, error, expected, _, _) in enumerate(self.rows):
            decision = (
                scores.decision(self.threshold.value()) if scores else "unavailable"
            )
            evaluation = (
                evaluate_result(scores, expected, self.threshold.value())
                if scores
                else "unavailable"
            )
            label = decision.replace("_", " ")
            if expected != "unlabeled":
                label += " / " + evaluation.replace("_", " ")
            item = QTableWidgetItem(label)
            item.setToolTip(error)
            self.table.setItem(index, 4, item)
            if scores:
                labeled.append((scores, expected))
            elif expected != "unlabeled":
                labeled.append((None, expected))
        if any(scores is None for scores, _ in labeled):
            guidance = "A labeled screenshot could not be scored; no threshold range can be suggested."
        else:
            suggestion = suggest_thresholds(labeled)
            if suggestion is None:
                guidance = "Label valid available and exhausted screenshots to explore threshold ranges."
            elif not suggestion:
                guidance = "No threshold separates these labeled examples. Review the templates and screenshots."
            else:
                guidance = f"Trial range for labeled examples: {suggestion[0]:.3f}–{suggestion[1]:.3f} (0.001 steps). Validate with more screenshots; this does not set the retry check threshold."
        self.guidance.setText(
            guidance + " Scores are displayed rounded; decisions use full precision."
        )

    def cancel(self):
        if self.worker:
            self.worker.requestInterruption()
            self.status.setText("Canceling comparison…")

    def finished(self):
        worker, self.worker = self.worker, None
        if worker.isInterruptionRequested():
            notify(self, "Comparison canceled.", "info", status=self.status)
        worker.deleteLater()
        self.enabled_state()
        self.busy_changed.emit()

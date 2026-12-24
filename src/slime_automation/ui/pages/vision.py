"""Library of saved images, and tests against the latest device screenshot."""

from pathlib import Path

from PySide6.QtCore import QLocale, Qt, Signal
from PySide6.QtGui import QColor, QIntValidator, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from slime_automation.ui.pages.devices import AdbWorker
from slime_automation.ui.widgets.notifications import notify
from slime_automation.ui.widgets.retry_comparison import RetryComparison
from slime_automation.ui.widgets.template_library import TemplateLibrary
from slime_automation.vision.matching import (
    MatchError,
    decode_png,
    find_templates,
    load_png,
)


class VisionPage(QWidget):
    idle = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Library")
        self.worker = None
        self.screenshot = b""
        self.generation = 0
        self.paths = []
        self.comparison_paths = []
        self.image = QPixmap()
        outer = QVBoxLayout(self)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        outer.addWidget(scroll)
        content = QWidget()
        scroll.setWidget(content)
        layout = QVBoxLayout(content)
        self.library = TemplateLibrary()
        self.library.use_template.connect(self.use_saved_template)
        self.library.compare_templates.connect(self.set_templates)
        self.library.template_deleted.connect(self.remove_deleted_template)
        layout.addWidget(self.library)
        title = QLabel("Template matching")
        title.setObjectName("pageTitle")
        layout.addWidget(title)
        info = QLabel(
            "Capture a screenshot on Connect, then select PNG templates to test."
        )
        info.setObjectName("intro")
        info.setWordWrap(True)
        layout.addWidget(info)
        self.source_label = QLabel("No screenshot captured.")
        layout.addWidget(self.source_label)
        row = QHBoxLayout()
        self.choose_button = QPushButton("Select PNG templates")
        self.choose_button.clicked.connect(self.choose_templates)
        self.template_label = QLabel("No templates selected.")
        self.template_label.setWordWrap(True)
        row.addWidget(self.choose_button)
        row.addWidget(self.template_label, 1)
        layout.addLayout(row)
        form = QFormLayout()
        self.threshold = QDoubleSpinBox()
        self.threshold.setLocale(QLocale.c())
        self.threshold.setRange(0, 1)
        self.threshold.setSingleStep(0.05)
        self.threshold.setDecimals(2)
        self.threshold.setValue(0.8)
        form.addRow("Match threshold", self.threshold)
        self.multi_scale = QCheckBox("Search multiple sizes (50–200%)")
        self.multi_scale.setChecked(True)
        form.addRow("", self.multi_scale)
        roi_row = QHBoxLayout()
        self.roi_fields = []
        for label in ("X", "Y", "Width", "Height"):
            field = QLineEdit()
            field.setPlaceholderText(label)
            field.setAccessibleName("ROI " + label)
            validator = QIntValidator(0, 100000, field)
            validator.setLocale(QLocale.c())
            field.setValidator(validator)
            roi_row.addWidget(field)
            self.roi_fields.append(field)
        form.addRow("ROI (optional)", roi_row)
        layout.addLayout(form)
        self.run_button = QPushButton("Test matching")
        self.run_button.clicked.connect(self.run_match)
        layout.addWidget(self.run_button)
        self.status = QLabel("Select a screenshot and one or more templates.")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.preview = QLabel("Match preview")
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setMinimumHeight(200)
        layout.addWidget(self.preview, 1)
        self.compare_choose = QPushButton("Select screenshots to compare")
        self.compare_choose.clicked.connect(self.choose_comparison_screens)
        layout.addWidget(self.compare_choose)
        self.compare_run = QPushButton("Compare selected templates")
        self.compare_run.clicked.connect(self.compare_screens)
        layout.addWidget(self.compare_run)
        self.comparison = QLabel(
            "Select PNG screenshots to compare against the selected templates."
        )
        self.comparison.setTextFormat(Qt.TextFormat.PlainText)
        self.comparison.setWordWrap(True)
        layout.addWidget(self.comparison)
        self.retry_comparison = RetryComparison(self.library)
        self.retry_comparison.busy_changed.connect(self._retry_busy_changed)
        layout.addWidget(self.retry_comparison)
        self._enabled()

    @property
    def busy(self) -> bool:
        return self.worker is not None or self.retry_comparison.busy

    def _enabled(self) -> None:
        self.retry_comparison.setEnabled(self.worker is None)
        self.library.setEnabled(not self.busy)
        self.choose_button.setEnabled(not self.busy)
        self.threshold.setEnabled(not self.busy)
        self.multi_scale.setEnabled(not self.busy)
        self.compare_choose.setEnabled(not self.busy)
        self.compare_run.setEnabled(
            not self.busy and bool(self.paths) and bool(self.comparison_paths)
        )
        for field in self.roi_fields:
            field.setEnabled(not self.busy)
        self.run_button.setEnabled(
            not self.busy and bool(self.screenshot) and bool(self.paths)
        )

    def set_screenshot(self, data: bytes) -> None:
        self.generation += 1
        self.screenshot = data
        self.retry_comparison.set_screenshot(data)
        self.library.set_screenshot(data)
        self.source_label.setText(
            "Using latest device screenshot." if data else "No screenshot captured."
        )
        self.image = QPixmap()
        self.preview.clear()
        self.preview.setText("Match preview")
        self.status.setText("Select a screenshot and one or more templates.")
        self._enabled()

    def choose_templates(self) -> None:
        names, _ = QFileDialog.getOpenFileNames(
            self, "Select templates", "", "PNG images (*.png)"
        )
        if names:
            self.set_templates([Path(name) for name in names])

    def choose_comparison_screens(self) -> None:
        names, _ = QFileDialog.getOpenFileNames(
            self, "Select screenshots", "", "PNG images (*.png)"
        )
        if names:
            self.set_comparison_screens([Path(name) for name in names])

    def set_comparison_screens(self, paths: list[Path]) -> None:
        self.comparison_paths = paths
        self.generation += 1
        self.comparison.setText(
            f"{len(paths)} screenshot(s) selected. Comparison can take several seconds per image and template."
        )
        self._enabled()

    def compare_screens(self) -> None:
        if self.busy or not self.paths or not self.comparison_paths:
            return
        templates, screenshots = tuple(self.paths), tuple(self.comparison_paths)
        threshold, multi_scale, generation = (
            self.threshold.value(),
            self.multi_scale.isChecked(),
            self.generation,
        )

        def operation(worker):
            loaded = [(path, load_png(path)) for path in templates]
            lines = []
            for screen_path in screenshots:
                if worker.isInterruptionRequested():
                    return []
                screen = load_png(screen_path)
                hits = 0
                lines.append(f"{screen_path.name}:")
                for path, template in loaded:
                    if worker.isInterruptionRequested():
                        return []
                    try:
                        matches = find_templates(
                            screen,
                            {str(path): template},
                            0,
                            multi_scale=multi_scale,
                            cancelled=worker.isInterruptionRequested,
                        )
                        score = matches[0].score if matches else None
                        if score is not None and score >= threshold:
                            hits += 1
                        lines.append(
                            f"  {path.name}: {score:.3f}"
                            if score is not None
                            else f"  {path.name}: below zero"
                        )
                    except MatchError as exc:
                        lines.append(f"  {path.name}: {exc}")
                lines.append(
                    "Ambiguous: multiple templates meet threshold."
                    if hits > 1
                    else (
                        "One template meets threshold."
                        if hits == 1
                        else "No template meets threshold."
                    )
                )
            return lines

        def show(lines):
            if generation == self.generation:
                self.comparison.setText("\n".join(lines))

        self.worker = AdbWorker(operation, self)
        self.worker.succeeded.connect(show)
        self.worker.failed.connect(
            lambda error: (
                self.comparison.setText(error)
                if generation == self.generation
                else None
            )
        )
        self.worker.finished.connect(self._finished)
        self.comparison.setText("Comparing screenshots…")
        self._enabled()
        self.worker.start()

    def use_saved_template(self, path: Path, threshold: float) -> None:
        self.set_templates([path])
        self.threshold.setValue(threshold)

    def remove_deleted_template(self, path: Path) -> None:
        if path in self.paths:
            self.set_templates([item for item in self.paths if item != path])

    def set_templates(self, paths: list[Path]) -> None:
        self.paths = paths
        self.generation += 1
        self.image = QPixmap()
        self.preview.clear()
        self.preview.setText("Match preview")
        self.status.setText("Test matching to see results for the selected templates.")
        self.template_label.setText(
            ", ".join(path.name for path in paths) or "No templates selected."
        )
        self._enabled()

    def run_match(self) -> None:
        if self.busy or not self.screenshot or not self.paths:
            return
        values = [field.text().strip() for field in self.roi_fields]
        if any(values) and not all(values):
            notify(
                self,
                "Enter all four ROI values or leave them all blank.",
                "warning",
                status=self.status,
            )
            return
        roi = tuple(map(int, values)) if all(values) else None
        screenshot, paths = self.screenshot, tuple(self.paths)
        threshold, generation = self.threshold.value(), self.generation
        multi_scale = self.multi_scale.isChecked()

        def operation(worker):
            image = decode_png(screenshot)
            templates = {}
            for path in paths:
                if worker.isInterruptionRequested():
                    return []
                templates[str(path)] = load_png(path)
            return find_templates(
                image,
                templates,
                threshold,
                roi,
                multi_scale=multi_scale,
                cancelled=worker.isInterruptionRequested,
            )

        def show(matches):
            if generation != self.generation:
                return
            self.image = QPixmap()
            self.image.loadFromData(screenshot, "PNG")
            painter = QPainter(self.image)
            painter.setPen(QPen(QColor("#62efb5"), 3))
            for match in matches:
                x, y, w, h = match.bounds
                painter.drawRect(x, y, w, h)
            painter.end()
            self._scale_preview()
            if matches:
                self.status.setText(
                    "\n".join(
                        f"{Path(m.name).name}: {m.score:.3f} · size {m.scale:.0%} · ({m.bounds[0]}, {m.bounds[1]}) · center {m.center}"
                        for m in matches
                    )
                )
            else:
                notify(
                    self, "No matches met the threshold.", "info", status=self.status
                )

        self.worker = AdbWorker(operation, self)
        self.worker.succeeded.connect(show)
        self.worker.failed.connect(
            lambda error: (
                notify(self, error, "error", status=self.status)
                if generation == self.generation
                else None
            )
        )
        self.worker.finished.connect(self._finished)
        self.status.setText("Matching templates…")
        self._enabled()
        self.worker.start()

    def _finished(self) -> None:
        worker, self.worker = self.worker, None
        if worker:
            worker.deleteLater()
        self._enabled()
        if not self.busy:
            self.idle.emit()

    def _retry_busy_changed(self) -> None:
        self._enabled()
        if not self.busy:
            self.idle.emit()

    def cancel(self) -> None:
        if self.worker:
            self.worker.requestInterruption()
        self.retry_comparison.cancel()

    def _scale_preview(self) -> None:
        if not self.image.isNull():
            self.preview.setPixmap(
                self.image.scaled(
                    self.preview.size(),
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            )

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._scale_preview()

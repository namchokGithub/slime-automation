"""Shared placeholder page for functionality planned in later phases."""

from PySide6.QtWidgets import QFrame, QLabel, QVBoxLayout, QWidget


def make_page(name: str, heading: str, description: str) -> QWidget:
    page = QWidget()
    page.setWindowTitle(name)
    layout = QVBoxLayout(page)
    layout.setContentsMargins(40, 36, 40, 36)
    eyebrow = QLabel("SLIME AUTOMATION  /  " + name.upper())
    eyebrow.setObjectName("eyebrow")
    title = QLabel(heading)
    title.setObjectName("pageTitle")
    intro = QLabel(description)
    intro.setObjectName("intro")
    intro.setWordWrap(True)
    layout.addWidget(eyebrow)
    layout.addSpacing(16)
    layout.addWidget(title)
    layout.addWidget(intro)
    layout.addSpacing(26)
    panel = QFrame()
    panel.setObjectName("panel")
    panel_layout = QVBoxLayout(panel)
    panel_layout.setContentsMargins(24, 22, 24, 22)
    label = QLabel("NOT AVAILABLE YET")
    label.setObjectName("status")
    detail = QLabel(
        "This area is being prepared. Device connections and automation are not available yet."
    )
    detail.setWordWrap(True)
    detail.setObjectName("panelText")
    panel_layout.addWidget(label)
    panel_layout.addWidget(detail)
    layout.addWidget(panel)
    layout.addStretch()
    return page

"""One row of tabs that splits a long page into short sections."""

from __future__ import annotations

from collections.abc import Iterable

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QPushButton, QWidget

from ui.components.icon_text import IconButton
from ui.core.layouts import FlowLayout


class SectionBar(QFrame):
    """Tabs with a single active section; every page that has them looks alike."""

    changed = Signal(str)

    def __init__(
        self, sections: Iterable[tuple[str, str]], parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.setObjectName("SectionBar")
        row = FlowLayout(self, margin=0, hspacing=4, vspacing=0)
        self.buttons: dict[str, QPushButton] = {}
        self.active = ""
        for key, label in sections:
            button = IconButton(label.replace("&", "&&"))
            button.setObjectName("SectionTab")
            button.setCheckable(True)
            button.setCursor(Qt.PointingHandCursor)
            button.clicked.connect(lambda _checked=False, k=key: self.select(k))
            row.addWidget(button)
            self.buttons[key] = button
        self.set_active(next(iter(self.buttons), ""))

    def set_active(self, key: str) -> str:
        """Show ``key`` as chosen, falling back to the first section."""
        self.active = key if key in self.buttons else next(iter(self.buttons), "")
        for name, button in self.buttons.items():
            chosen = name == self.active
            button.setChecked(chosen)
            button.setProperty("active", "true" if chosen else "false")
            button.style().unpolish(button)
            button.style().polish(button)
        return self.active

    def select(self, key: str) -> None:
        self.changed.emit(self.set_active(key))

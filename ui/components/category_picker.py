"""Category lists that show each icon and let a new one be made on the spot."""

from __future__ import annotations

from collections.abc import Iterable

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QPushButton, QSizePolicy, QWidget

from ui.components.category_badge import category_pixmap


def show_category_icons(combo: QComboBox) -> None:
    ratio = combo.devicePixelRatioF()
    for index in range(combo.count()):
        name = str(combo.itemData(index) or combo.itemText(index)).strip()
        if name:
            combo.setItemIcon(index, QIcon(category_pixmap(name, 18, ratio)))


def fill_categories(combo: QComboBox, names: Iterable[object]) -> None:
    combo.clear()
    combo.addItems([str(name) for name in names])
    show_category_icons(combo)


def with_new_button(combo: QComboBox) -> tuple[QWidget, QPushButton]:
    """The list with a "+" beside it."""
    host = QWidget()
    line = QHBoxLayout(host)
    line.setContentsMargins(0, 0, 0, 0)
    line.setSpacing(6)
    button = QPushButton("+")
    button.setObjectName("Secondary")
    button.setStyleSheet("padding: 0;")
    button.setFixedSize(36, 36)
    button.setCursor(Qt.PointingHandCursor)
    button.setToolTip("Nova categoria")
    button.setAccessibleName("Nova categoria")
    button.setAutoDefault(False)
    line.addWidget(combo, 1)
    line.addWidget(button)
    host.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
    return host, button


__all__ = ["fill_categories", "show_category_icons", "with_new_button"]

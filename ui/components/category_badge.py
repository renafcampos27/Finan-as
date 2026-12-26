"""The category's icon on its own colour, for lists and cards."""

from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPixmap

from utils.category_style import category_color, category_icon


def category_pixmap(name: object, size: int = 22, ratio: float = 1.0) -> QPixmap:
    return _badge(category_color(name), category_icon(name), int(size), float(ratio))


def icon_pixmap(colour: str, icon: str, size: int = 22, ratio: float = 1.0) -> QPixmap:
    """The same badge for things that are not categories."""
    return _badge(colour, icon, int(size), float(ratio))


@lru_cache(maxsize=256)
def _badge(colour: str, icon: str, size: int, ratio: float) -> QPixmap:
    pixmap = QPixmap(round(size * ratio), round(size * ratio))
    pixmap.setDevicePixelRatio(ratio)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    fill = QColor(colour)
    fill.setAlpha(105)
    area = QRectF(0.5, 0.5, size - 1, size - 1)
    painter.setPen(QColor(colour))
    painter.setBrush(fill)
    painter.drawRoundedRect(area, size * 0.3, size * 0.3)
    font = QFont("Segoe UI Emoji")
    font.setPixelSize(max(8, round(size * 0.58)))
    painter.setFont(font)
    painter.drawText(area, Qt.AlignCenter, icon)
    painter.end()
    return pixmap


__all__ = ["category_pixmap", "icon_pixmap"]

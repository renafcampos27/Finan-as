#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Finanças Pessoais – Liquid Glass
Nova interface PySide6 para a app local de finanças pessoais.
Mantém a base de dados e a app clássica intactas; esta é apenas uma camada visual moderna.
"""

from __future__ import annotations

import sys
from typing import Callable

from utils.qt_runtime import configure_qt_runtime

configure_qt_runtime()

try:
    from PySide6.QtCore import QPointF, QRectF, Qt
    from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen
    from PySide6.QtWidgets import QSizePolicy, QWidget
except (
    Exception
) as exc:  # pragma: no cover - only used when PySide6 is missing on the user's PC.
    print("PySide6 não está instalado. Instala com: pip install PySide6")
    print(exc)
    sys.exit(1)

from ui.core import Theme


class ProgressPill(QWidget):
    """A name, its value and one bar; a mark on the bar shows the goal, if any."""

    _TITLE_SIZE = 9
    _HEIGHT = 46

    def __init__(
        self,
        title: str,
        subtitle: str,
        progress: float,
        accent: str,
        theme_provider: Callable[[], Theme],
        target: float | None = None,
    ):
        super().__init__()
        self.title, self.subtitle, self.progress, self.accent = (
            title,
            subtitle,
            max(0, min(1, progress)),
            accent,
        )
        self.target = target
        self.theme_provider = (
            theme_provider
            if callable(theme_provider)
            else (lambda theme=theme_provider: theme)
        )
        self.setMinimumHeight(self._HEIGHT)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setAccessibleName(f"{title}: {subtitle}, {self.progress * 100:.0f}%")

    def paintEvent(self, event):  # type: ignore[override]
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        theme = self.theme_provider()
        left, width = 4.0, max(1.0, self.width() - 8.0)
        line = QRectF(left, 4, width, 20)

        value_font = QFont("Segoe UI", 9)
        value = f"{self.subtitle}  ·  {self.progress * 100:.0f}%"
        value_width = min(width * 0.65, QFontMetrics(value_font).horizontalAdvance(value) + 2.0)
        p.setFont(value_font)
        p.setPen(QColor(theme.muted))
        p.drawText(line, Qt.AlignRight | Qt.AlignVCenter, value)

        title_font = QFont("Segoe UI", self._TITLE_SIZE, QFont.Bold)
        room = max(0, int(width - value_width - 8))
        title = QFontMetrics(title_font).elidedText(self.title, Qt.ElideRight, room)
        p.setFont(title_font)
        p.setPen(QColor(theme.text))
        p.drawText(line, Qt.AlignLeft | Qt.AlignVCenter, title)

        bar = QRectF(left, 30, width, 8)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(148, 163, 184, 60))
        p.drawRoundedRect(bar, 4, 4)
        if self.progress > 0:
            p.setBrush(QColor(self.accent))
            p.drawRoundedRect(
                QRectF(left, 30, max(8.0, width * self.progress), 8), 4, 4
            )
        if self.target is not None:
            x = left + width * max(0.0, min(1.0, self.target))
            p.setPen(QPen(QColor(theme.text), 2))
            p.drawLine(QPointF(x, 27), QPointF(x, 41))


class CompactProgressPill(ProgressPill):
    """The same bar in a narrower column."""

    _TITLE_SIZE = 8

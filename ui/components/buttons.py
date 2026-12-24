#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Finanças Pessoais – Liquid Glass
Nova interface PySide6 para a app local de finanças pessoais.
Mantém a base de dados e a app clássica intactas; esta é apenas uma camada visual moderna.
"""

from __future__ import annotations

import sys

from utils.qt_runtime import configure_qt_runtime

configure_qt_runtime()

try:
    from PySide6.QtCore import QSize, Qt, QTimer
    from PySide6.QtWidgets import QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget
except (
    Exception
) as exc:  # pragma: no cover - only used when PySide6 is missing on the user's PC.
    print("PySide6 não está instalado. Instala com: pip install PySide6")
    print(exc)
    sys.exit(1)


class WrappedTextButton(QPushButton):
    """A button whose text wraps, growing in height instead of being cut off."""

    def __init__(self, text: str, parent: QWidget | None = None):
        super().__init__(parent)
        self._label = QLabel(text, self)
        self._label.setTextFormat(Qt.PlainText)
        self._label.setWordWrap(True)
        self._label.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self._label.setAttribute(Qt.WA_TransparentForMouseEvents)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.addWidget(self._label)
        policy = QSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)
        self.setAccessibleName(" ".join(text.split()))
        self.setCursor(Qt.PointingHandCursor)

    def text(self) -> str:  # type: ignore[override]
        return self._label.text()

    def hasHeightForWidth(self) -> bool:  # type: ignore[override]
        return True

    def heightForWidth(self, width: int) -> int:  # type: ignore[override]
        return max(self.minimumHeight(), self.layout().heightForWidth(width))

    def sizeHint(self) -> QSize:  # type: ignore[override]
        return self.layout().sizeHint()

    def minimumSizeHint(self) -> QSize:  # type: ignore[override]
        return QSize(160, self.minimumHeight())

    def resizeEvent(self, event) -> None:  # type: ignore[override]
        super().resizeEvent(event)
        # Changing the minimum height while Qt is still resizing leaves the
        # label with its old geometry, so wait for the event to finish.
        QTimer.singleShot(0, self, self._grow_to_text)

    def _grow_to_text(self) -> None:
        # A grid row only honours height-for-width as a hint: make it binding.
        needed = self.layout().heightForWidth(self.width())
        if needed > self.height():
            self.setMinimumHeight(needed)


class ChipButton(QPushButton):
    def __init__(self, text: str, checked: bool = False):
        super().__init__(text)
        self.setObjectName("Chip")
        self.setCheckable(True)
        self.setChecked(checked)
        self.setCursor(Qt.PointingHandCursor)

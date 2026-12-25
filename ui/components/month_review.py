"""The month's review as cards: what to look at and where the money went."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QGridLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QWidget,
)

from ui.components.cards import GlassCard
from ui.components.category_badge import category_pixmap
from utils.category_style import category_color
from utils.helpers import eur, percent, safe_float


@dataclass(frozen=True, slots=True)
class ReviewPoint:
    key: str
    count: int
    text: str
    action: str = ""


def review_points(data: dict[str, Any]) -> list[ReviewPoint]:
    """What is worth checking, only when there is something to check."""

    def points() -> list[ReviewPoint]:
        def item(key: str, count: int, one: str, many: str, action: str) -> ReviewPoint:
            return ReviewPoint(key, count, one if count == 1 else many, action)

        return [
            item(
                "uncategorized",
                int(data.get("uncategorized") or 0),
                "movimento sem categoria certa",
                "movimentos sem categoria certa",
                "Ver",
            ),
            item(
                "duplicates",
                len(data.get("duplicates") or ()),
                "possível repetido",
                "possíveis repetidos",
                "Ver",
            ),
            item(
                "no_attachment",
                int(data.get("no_attachment") or 0),
                "despesa de 100 € ou mais sem fatura",
                "despesas de 100 € ou mais sem fatura",
                "Ver",
            ),
            item(
                "invalid",
                int(data.get("invalid_dates") or 0) + int(data.get("invalid_amounts") or 0),
                "movimento com data ou valor inválido",
                "movimentos com data ou valor inválido",
                "Corrigir",
            ),
        ]

    return [point for point in points() if point.count > 0]


def _clear(grid: QGridLayout) -> None:
    while grid.count():
        widget = grid.takeAt(0).widget()
        if widget is not None:
            widget.hide()
            widget.deleteLater()


class ReviewPointsCard(GlassCard):
    def __init__(
        self, open_point: Callable[[str], None], parent: QWidget | None = None
    ) -> None:
        super().__init__("📌 A rever", parent, strong=True)
        self.set_compact_header()
        self.v.setAlignment(Qt.AlignTop)
        self._open_point = open_point
        self.grid = QGridLayout()
        self.grid.setHorizontalSpacing(12)
        self.grid.setVerticalSpacing(10)
        self.grid.setColumnStretch(1, 1)
        self.v.addLayout(self.grid)
        self.buttons: dict[str, QPushButton] = {}

    def set_points(self, points: list[ReviewPoint], *, privacy: bool) -> None:
        _clear(self.grid)
        self.buttons = {}
        if not points:
            done = QLabel("✅ Nada por rever neste mês.")
            done.setObjectName("TodayName")
            self.grid.addWidget(done, 0, 0, 1, 3)
        for row, point in enumerate(points):
            count = QLabel("•••" if privacy else str(point.count))
            count.setObjectName("TodayValue")
            text = QLabel(point.text)
            text.setObjectName("TodayName")
            text.setWordWrap(True)
            button = QPushButton(f"{point.action}  →")
            button.setObjectName("DecisionAction")
            button.setCursor(Qt.PointingHandCursor)
            button.setAccessibleName(f"{point.action}: {point.text}")
            button.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
            button.clicked.connect(
                lambda _checked=False, key=point.key: self._open_point(key)
            )
            self.grid.addWidget(count, row, 0, Qt.AlignRight | Qt.AlignVCenter)
            self.grid.addWidget(text, row, 1)
            self.grid.addWidget(button, row, 2)
            self.buttons[point.key] = button


class TopCategoriesCard(GlassCard):
    def __init__(
        self, open_category: Callable[[str], None], parent: QWidget | None = None
    ) -> None:
        super().__init__("🏷️ Onde gastaste mais", parent, strong=True)
        self.set_compact_header()
        self.v.setAlignment(Qt.AlignTop)
        self._open_category = open_category
        self.grid = QGridLayout()
        self.grid.setHorizontalSpacing(12)
        self.grid.setVerticalSpacing(10)
        self.grid.setColumnStretch(2, 1)
        self.v.addLayout(self.grid)

    def set_categories(
        self, categories: list[tuple[str, float]], spent: float, *, privacy: bool
    ) -> None:
        _clear(self.grid)
        if not categories:
            empty = QLabel("Sem despesas neste mês.")
            empty.setObjectName("TodayDetail")
            self.grid.addWidget(empty, 0, 0, 1, 5)
        largest = max((abs(safe_float(total)) for _name, total in categories), default=0)
        for row, (name, total) in enumerate(categories):
            total = abs(safe_float(total))
            badge = QLabel()
            badge.setPixmap(category_pixmap(name, 24, self.devicePixelRatioF()))
            title = QPushButton("•••" if privacy else name.replace("&", "&&"))
            title.setObjectName("CategoryLink")
            title.setCursor(Qt.PointingHandCursor)
            title.setToolTip("Ver os movimentos")
            title.clicked.connect(
                lambda _checked=False, category=name: self._open_category(category)
            )
            bar = QProgressBar()
            bar.setTextVisible(False)
            bar.setFixedHeight(8)
            bar.setRange(0, 1000)
            bar.setValue(round(total / largest * 1000) if largest else 0)
            bar.setStyleSheet(
                "QProgressBar { background: rgba(148,163,184,0.22); border: none;"
                " border-radius: 4px; }"
                f"QProgressBar::chunk {{ background: {category_color(name)};"
                " border-radius: 4px; }"
            )
            bar.setAccessibleName(f"Peso de {name}")
            value = QLabel(eur(total, privacy))
            value.setObjectName("TodayValue")
            share = QLabel(percent(total / spent * 100 if spent else 0, privacy))
            share.setObjectName("TodayWhen")
            self.grid.addWidget(badge, row, 0)
            self.grid.addWidget(title, row, 1, Qt.AlignLeft)
            self.grid.addWidget(bar, row, 2, Qt.AlignVCenter)
            self.grid.addWidget(value, row, 3, Qt.AlignRight | Qt.AlignVCenter)
            self.grid.addWidget(share, row, 4, Qt.AlignRight | Qt.AlignVCenter)


__all__ = ["ReviewPoint", "ReviewPointsCard", "TopCategoriesCard", "review_points"]

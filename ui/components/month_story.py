"""The month in up to three sentences, each one a link to its movements."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QPushButton, QWidget

from services.month_story import StoryFact, StoryWindow
from ui.components.cards import GlassCard
from utils.helpers import PT_MONTHS, eur

_ICONS = {
    "total_down": "▼",
    "down": "▼",
    "total_up": "▲",
    "up": "▲",
    "new": "＋",
    "total_same": "＝",
    "largest": "●",
}


def fact_sentence(fact: StoryFact, window: StoryWindow, privacy: bool) -> str:
    before = PT_MONTHS[window.previous_start.month - 1].lower()
    if window.partial:
        before = f"{before}, até dia {window.previous_end.day}"
    amount = eur(fact.amount, privacy)
    return {
        "total_down": f"Gastaste menos {amount} do que em {before}",
        "total_up": f"Gastaste mais {amount} do que em {before}",
        "total_same": f"Gastaste praticamente o mesmo que em {before}",
        "up": f"{fact.category} subiu {amount}",
        "down": f"{fact.category} desceu {amount}",
        "new": f"{fact.category} é novidade: {amount}",
        "largest": f"{fact.category} levou {round(fact.share * 100)}% das despesas",
    }[fact.kind]


class MonthStoryCard(GlassCard):
    fact_clicked = Signal(object)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__("📖 O que mudou", parent, strong=True)
        self.set_compact_header(top_margin=10, bottom_margin=10, spacing=2)
        self.setProperty("pageCardKey", "month_story")
        self.v.setAlignment(Qt.AlignTop)
        self.rows: list[QPushButton] = []

    def set_story(
        self, facts: list[StoryFact], window: StoryWindow, *, privacy: bool
    ) -> None:
        for row in self.rows:
            row.hide()
            row.deleteLater()
        self.rows = []
        for fact in facts:
            row = QPushButton(
                f"{_ICONS[fact.kind]}   "
                + fact_sentence(fact, window, privacy).replace("&", "&&")
            )
            row.setObjectName("StoryRow")
            row.setProperty(
                "tone",
                {"total_down": "positive", "down": "positive"}.get(
                    fact.kind,
                    "warning" if fact.kind in ("total_up", "up", "new") else "neutral",
                ),
            )
            row.setCursor(Qt.PointingHandCursor)
            row.setToolTip(
                "Não há despesas no mês anterior para comparar. Ver os movimentos"
                if fact.kind == "largest"
                else "Ver os movimentos"
            )
            row.clicked.connect(lambda _checked=False, f=fact: self.fact_clicked.emit(f))
            self.v.addWidget(row)
            self.rows.append(row)


__all__ = ["MonthStoryCard", "fact_sentence"]

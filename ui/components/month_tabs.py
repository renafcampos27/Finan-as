"""What the pages of a month share: the tabs, the month and its notes."""

from __future__ import annotations

from typing import Any

from ui.components.linked_tabs import LinkedTabs
from utils.helpers import eur


def ahead_note(amount: float, privacy: bool) -> str:
    """What is dated after today, which the total beside it leaves out."""
    return "" if amount < 0.005 else f"mais {eur(amount, privacy)} por acontecer"


class MonthTabs(LinkedTabs):
    def __init__(self, page: Any, tab: str) -> None:
        super().__init__(page, "month", tab)
        self.setAccessibleName("Áreas do mês")


def show_month_in(year_combo: Any, month_combo: Any, month: str) -> bool:
    """Put ``YYYY-MM`` in a page's month and year lists; True when it changed."""
    before = (year_combo.currentText(), month_combo.currentIndex())
    if year_combo.findText(month[:4]) < 0:
        return False
    for combo in (year_combo, month_combo):
        combo.blockSignals(True)
    year_combo.setCurrentText(month[:4])
    month_combo.setCurrentIndex(int(month[5:7]) - 1)
    for combo in (year_combo, month_combo):
        combo.blockSignals(False)
    return before != (year_combo.currentText(), month_combo.currentIndex())


__all__ = ["MonthTabs", "ahead_note", "show_month_in"]

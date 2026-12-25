"""One "Mês" destination made of three pages that share the chosen month."""

from __future__ import annotations

import re
from typing import Any

from ui.components.section_bar import SectionBar

#: Tabs in order, and the page (and section of it) that each one opens.
MONTH_TABS = (
    ("month", "🧭 Resumo", "panorama"),
    ("revisao", "✅ Revisão", "revisao"),
    ("historico", "📝 Notas e fecho", "historico"),
    ("year", "📈 Ao longo do ano", "panorama"),
)


def open_month_tab(page: Any, tab: str) -> None:
    """Go to another of the month's pages, keeping the month being looked at."""
    app = page.app
    route = next(route for key, _label, route in MONTH_TABS if key == tab)
    target = app.pages.get(route)
    if target is None:
        return
    month = page.shown_month()
    if re.fullmatch(r"\d{4}-\d{2}", month or ""):
        target.show_month(month)
    if route == "panorama":
        target.show_section(tab)
    app.goto(route)


class MonthTabs(SectionBar):
    def __init__(self, page: Any, tab: str) -> None:
        super().__init__(((key, label) for key, label, _route in MONTH_TABS), page)
        self.setAccessibleName("Áreas do mês")
        self.set_active(tab)

        def leave(chosen: str) -> None:
            self.set_active(tab)  # this page always shows its own tab as chosen
            if chosen != tab:
                open_month_tab(page, chosen)

        self.changed.connect(leave)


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


__all__ = ["MONTH_TABS", "MonthTabs", "open_month_tab", "show_month_in"]

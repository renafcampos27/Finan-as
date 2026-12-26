"""Pages that belong together, shown as the tabs of a single destination."""

from __future__ import annotations

import re
from typing import Any

from ui.components.section_bar import SectionBar

#: Tabs in order: the key, the label and the page that shows it. A key that is
#: not the page's own is a section of that page.
FAMILIES: dict[str, tuple[tuple[str, str, str], ...]] = {
    "month": (
        ("month", "🧭 Resumo", "panorama"),
        ("revisao", "✅ Revisão", "revisao"),
        ("historico", "📝 Notas e fecho", "historico"),
        ("year", "📈 Ao longo do ano", "panorama"),
    ),
    "budgets": (
        ("chart", "📊 Ritmo do mês", "orcamentos"),
        ("table", "💡 Limites e sugestões", "orcamentos"),
        ("previous", "🕘 Face ao mês anterior", "orcamentos"),
        ("metas_mensais", "🏁 Metas do mês", "metas_mensais"),
    ),
    "goals": (
        ("objetivos", "🏆 Objetivos", "objetivos"),
        ("planeador", "🛒 Compras", "planeador"),
    ),
    "settings": (
        ("general", "🎨 Geral", "definicoes"),
        ("backup", "🛡️ Backups", "definicoes"),
        ("ai", "✨ IA", "definicoes"),
        ("data", "🗂️ Dados", "definicoes"),
        ("gestao_dados", "🧬 Manutenção", "gestao_dados"),
    ),
}


def linked_route(family: str, tab: str) -> str:
    """The page behind a tab, or an empty text when there is no such tab."""
    return next((route for key, _label, route in FAMILIES[family] if key == tab), "")


def open_linked_tab(page: Any, family: str, tab: str) -> None:
    """Go to another page of the family, keeping the month being looked at."""
    route = linked_route(family, tab)
    target = page.app.pages.get(route) if route else None
    if target is None:
        return
    if hasattr(page, "shown_month") and hasattr(target, "show_month"):
        month = page.shown_month() or ""
        if re.fullmatch(r"\d{4}-\d{2}", month):
            target.show_month(month)
    if tab != route:
        target.show_section(tab)
    page.app.goto(route)


class LinkedTabs(SectionBar):
    """The family's tabs on a page that is just one of them."""

    def __init__(self, page: Any, family: str, tab: str) -> None:
        super().__init__(((key, label) for key, label, _route in FAMILIES[family]), page)
        self.set_active(tab)

        def leave(chosen: str) -> None:
            self.set_active(tab)  # this page always shows its own tab as chosen
            if chosen != tab:
                open_linked_tab(page, family, chosen)

        self.changed.connect(leave)


__all__ = ["FAMILIES", "LinkedTabs", "linked_route", "open_linked_tab"]

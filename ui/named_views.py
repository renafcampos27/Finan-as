"""Resolve user-defined and rolling views at activation time."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict
from datetime import date, timedelta
from functools import partial
from typing import Any

from PySide6.QtCore import QDate, QTimer, Qt
from PySide6.QtWidgets import QMessageBox

from database.repo.analysis_scope import AnalysisScope

View = tuple[str, str, Callable[[], None], str]


def _navigate(app: Any, key: str) -> Any:
    app.goto(key)
    # A page with unsaved changes can decline navigation.
    if app._current_page_key != key:
        return None
    return app.pages[key]


def _focus(app: Any, page: Any, target: Any) -> None:
    def reveal() -> None:
        if app.stack.currentWidget() is page:
            app.content_scroll.ensureWidgetVisible(target, 16, 48)
            target.setFocus(Qt.ShortcutFocusReason)

    # Run after the page has restored its own scroll position.
    QTimer.singleShot(0, page, reveal)


def _annual_dividends(app: Any) -> None:
    page = _navigate(app, "carteira")
    if page is not None and page.tax_btn.isEnabled():
        page.open_tax_dialog(initial_tab=3)


def _review_categories(app: Any) -> None:
    page = _navigate(app, "movimentos")
    if page is None:
        return
    scope = AnalysisScope(
        "",
        "",
        "Pagamento",
        "Todos",
        "Categoria",
        ("", "Outros", "Diversos", "Sem categoria", "Não definido", "Nao definido"),
        "Por classificar · sem categoria, Outros ou Diversos",
    )
    page.saved_filter.setCurrentIndex(0)
    page.apply_filter_state(
        {
            "analysis_scope": asdict(scope),
            "period": "Tudo",
            "search": "",
            "kind": "Todos",
            "category": "Todas",
            "attachments": "Todos",
        }
    )
    page.refresh()
    _focus(app, page, page.table)


def comparison_dates(today: date) -> tuple[date, date, date, date]:
    start = today.replace(day=1)
    previous = start - timedelta(days=1)
    return start, today, previous.replace(day=1), previous


def _compare_months(app: Any) -> None:
    page = _navigate(app, "analises")
    if page is None:
        return
    if (
        not page.card_should_show(page.comparison_card)
        or not page.compare_btn.isEnabled()
    ):
        QMessageBox.information(
            page,
            "Comparador de períodos",
            "Ativa o cartão Comparador de períodos nas opções da página.",
        )
        return
    page._set_reports_section("overview", persist=False)
    fields = (
        page.compare_current_start,
        page.compare_current_end,
        page.compare_reference_start,
        page.compare_reference_end,
    )
    for field, day in zip(fields, comparison_dates(date.today())):
        field.setDate(QDate(day.year, day.month, day.day))
    page.compare_btn.click()
    _focus(app, page, page.compare_current_start)


def _open_saved(app: Any, name: str) -> None:
    if app.theme.privacy:
        return
    page = _navigate(app, "movimentos")
    if page is None:
        return
    page.reload_saved_filters()
    index = page.saved_filter.findText(name)
    if index < 1:
        QMessageBox.information(page, "Movimentos", "O filtro já não está disponível.")
        return
    page.saved_filter.setCurrentIndex(index)
    page.load_selected_filter()
    _focus(app, page, page.table)


def palette_views(app: Any) -> list[View]:
    """Capture only names. Read the current definition and rows on selection."""
    entries = [
        (
            "Dividendos do ano atual",
            "vista dividendos anuais centro fiscal carteira",
            partial(_annual_dividends, app),
            "carteira",
        ),
        (
            "Movimentos por classificar",
            "vista sem categoria outros diversos não definido",
            partial(_review_categories, app),
            "movimentos",
        ),
        (
            "Mês atual até hoje vs. mês anterior completo",
            "vista comparar períodos comparação mensal análises",
            partial(_compare_months, app),
            "analises",
        ),
    ]
    if getattr(getattr(app, "theme", None), "privacy", True):
        return entries
    query = getattr(getattr(app, "repo", None), "q", None)
    if callable(query):
        names = query("SELECT name FROM saved_filters ORDER BY name COLLATE NOCASE")
        for row in names:
            name = row["name"]
            if name and name != "—":
                entries.append(
                    (
                        f"Movimentos · {name}",
                        "vista filtro guardado",
                        partial(_open_saved, app, name),
                        "movimentos",
                    )
                )
    return entries

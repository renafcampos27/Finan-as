"""What the assistant says about the month before anybody asks.

Computed on this computer from figures the app already has; nothing is sent.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from utils.helpers import eur, percent, safe_float


def month_brief(repo: Any, analytics: Any, payments: Any, today: date | None = None) -> str:
    """A short message, in Markdown."""
    today = today or date.today()
    start, end = today.replace(day=1).isoformat(), today.isoformat()
    totals = analytics.totals_for_period(start, end)
    income = safe_float(totals["income"])
    expenses = safe_float(totals["expenses"])
    savings = safe_float(totals["savings"])
    if not income and not expenses:
        return "Ainda não há movimentos este mês. Quando houver, digo-te aqui como vai."
    lines: list[str] = []
    if not income:
        lines.append(
            f"**Já gastaste {eur(expenses)} este mês.** "
            "Regista o que recebeste para veres quanto guardas."
        )
    else:
        rate = savings / income * 100
        mood = (
            "Vais bem"
            if rate >= 20
            else "Vais razoavelmente"
            if rate >= 10
            else "Este mês está apertado"
        )
        kept = (
            f"guardaste {percent(rate)} do que recebeste"
            if savings >= 0
            else "gastaste mais do que recebeste"
        )
        lines.append(f"**{mood}: {kept}.**")
        lines.append(
            f"Entraram {eur(income)}, saíram {eur(expenses)} e "
            + (f"sobram {eur(savings)}." if savings >= 0 else f"faltam {eur(-savings)}.")
        )
    points: list[str] = []
    categories = analytics.category_totals(start, end, 3)
    if categories:
        points.append(
            "Onde gastaste mais: "
            + ", ".join(f"{name} ({eur(total)})" for name, total, _colour in categories)
        )
    subscriptions = safe_float(payments.active_subscription_monthly_total())
    if subscriptions:
        points.append(f"As subscrições custam-te {eur(subscriptions)} por mês")
    duplicates = len(repo.simple_duplicate_groups(limit=5))
    if duplicates:
        points.append(
            "Há 1 movimento que pode estar repetido"
            if duplicates == 1
            else f"Há {duplicates} movimentos que podem estar repetidos"
        )
    generic = int(repo.generic_category_count() or 0)
    if generic:
        points.append(
            "Tens 1 movimento sem categoria certa"
            if generic == 1
            else f"Tens {generic} movimentos sem categoria certa"
        )
    text = "\n\n".join(lines)
    return text + ("\n\n" + "\n".join(f"- {point}" for point in points) if points else "")


__all__ = ["month_brief"]

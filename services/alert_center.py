"""The alerts of the list, so that the bell counts exactly what it opens."""

from __future__ import annotations

import json
from datetime import date, timedelta
from typing import Any

from services.product_review import ProductReviewService


def collect_alerts(
    analytics: Any,
    review: Any,
    today: date,
    *,
    unsorted: int = 0,
    overdue: int = 0,
    overdue_amount: float = 0.0,
    warranties: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Everything worth a look, the most urgent first."""
    alerts = list(analytics.financial_alert_center(today))
    alerts.extend(review.administrative_items(as_of=today))
    if overdue:
        alerts.insert(
            0,
            {
                "key": f"cashflow-overdue:{today.isoformat()}",
                "severity": "critical",
                "title": "Pagamentos em atraso",
                "message": "1 por registar" if overdue == 1 else f"{overdue} por registar",
                "date": today.isoformat(),
                "amount": overdue_amount,
                "category": "",
                "action_page": "pagamentos",
            },
        )
    for item in warranties or ():
        alerts.append(
            {
                "key": f"warranty:{item['id']}:{item['until']}",
                "severity": "warning",
                "title": "Garantia a acabar",
                "message": str(item["name"]),
                "date": item["until"],
                "amount": 0.0,
                "category": "",
                "action_page": "documentos",
            }
        )
    if unsorted:
        alerts.append(
            {
                "key": f"unsorted:{unsorted}",
                "severity": "info",
                "title": "Movimentos por categorizar",
                "message": f"{unsorted} em Diversos ou Outros",
                "date": today.isoformat(),
                "amount": 0.0,
                "category": "Diversos",
                "action": "unsorted",
                "action_page": "movimentos",
            }
        )
    return alerts


def dismissed_alerts(repo: Any) -> set[str]:
    try:
        values = json.loads(repo.setting("dismissed_financial_alerts", "[]"))
    except (TypeError, ValueError):
        values = []
    return {str(value) for value in values} if isinstance(values, list) else set()


def shown_alerts(repo: Any, review: Any, alerts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Without those that were hidden or put off."""
    hidden = dismissed_alerts(repo)
    return [
        alert for alert in review.visible_alerts(alerts) if str(alert.get("key")) not in hidden
    ]


def warranties_to_check(repo: Any, today: date) -> list[dict[str, Any]]:
    """Warranties that end within a month, while there is time to use them."""
    ending = getattr(type(repo), "warranties_ending", None)
    if not callable(ending):
        return []
    return ending(repo, today.isoformat(), (today + timedelta(days=30)).isoformat())


def alert_count(repo: Any, analytics: Any, today: date, cashflow: dict[str, Any]) -> int:
    review = ProductReviewService(repo)
    summary = dict((cashflow.get("summaries") or {}).get("60") or {})
    return len(
        shown_alerts(
            repo,
            review,
            collect_alerts(
                analytics,
                review,
                today,
                unsorted=int(repo.generic_category_count()),
                overdue=int(summary.get("overdue_count", 0) or 0),
                warranties=warranties_to_check(repo, today),
            ),
        )
    )


__all__ = ["alert_count", "collect_alerts", "dismissed_alerts", "shown_alerts", "warranties_to_check"]

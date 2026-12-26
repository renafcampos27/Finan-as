"""Separate fixed bills from day-to-day spending before projecting a month.

A rent paid on the first day says nothing about the days that follow. Only the
variable part of a category has a pace that can be extended to the month end.
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from typing import TYPE_CHECKING, Any

from services.cashflow_forecast import CashflowForecastService
from services.payments import PaymentsService
from utils.helpers import add_months, iso, parse_flexible_date, row_get, safe_float

if TYPE_CHECKING:
    from database.repo import Repo

# Bills such as electricity vary from month to month and are still one bill.
_SAME_BILL_VARIATION = 0.35
# One payment of almost the whole budget is a bill, not a daily habit.
_DOMINANT_BUDGET_SHARE = 0.8
# Bills recognised by name in the first month, when there is nothing to compare.
_BILL_WORDS = frozenset(
    "renda rendas prestacao credito habitacao condominio seguro eletricidade luz "
    "agua gas internet telemovel telefone mensalidade propina creche imi iuc".split()
)
# Days after its usual date during which a bill is still expected.
_LATE_BILL_DAYS = 7


@dataclass(slots=True, frozen=True)
class CategoryPace:
    """How the spending of one category in a month should be read."""

    variable: float = 0.0
    pending_fixed: float = 0.0
    # The part of ``pending_fixed`` nobody marked: rent, electricity...
    pending_detected: float = 0.0
    previous_variable: float = 0.0


@dataclass(slots=True, frozen=True)
class _Item:
    movement_id: int
    category: str
    key: str
    description: str
    amount: float
    day: int


def _month_items(repo: "Repo", start: date, end_exclusive: date) -> list[_Item]:
    items: list[_Item] = []
    for row in repo.category_spend_items(iso(start), iso(end_exclusive)):
        day = parse_flexible_date(row_get(row, "date"))
        description = str(row_get(row, "description") or "")
        text = CashflowForecastService._normalised_description(description)
        items.append(
            _Item(
                int(row_get(row, "id", 0) or 0),
                str(row_get(row, "category") or "Outros"),
                # Invoice numbers and months change; the words identify a bill.
                " ".join(re.sub(r"\d+", " ", text).split()) or text,
                description,
                safe_float(row_get(row, "amount")),
                day.day if day else 1,
            )
        )
    return items


def _single_bills(items: list[_Item]) -> dict[tuple[str, str], _Item]:
    """Descriptions that appear exactly once in a month."""
    groups: dict[tuple[str, str], list[_Item]] = defaultdict(list)
    for item in items:
        if item.key:
            groups[(item.category, item.key)].append(item)
    return {key: group[0] for key, group in groups.items() if len(group) == 1}


def _same_bill(first: _Item | None, second: _Item | None) -> bool:
    if first is None or second is None:
        return False
    highest = max(first.amount, second.amount)
    return highest > 0 and abs(first.amount - second.amount) <= highest * _SAME_BILL_VARIATION


def category_paces(
    repo: "Repo",
    month_start: date,
    reference: date,
    budgets: dict[str, Any],
) -> dict[str, CategoryPace] | None:
    """Variable and still expected fixed spending by category.

    ``None`` means that the movements cannot be read one by one.
    """
    loader = getattr(repo, "category_spend_items", None)
    if not callable(loader):
        return None
    next_month = add_months(month_start, 1)
    current_end = min(max(reference + timedelta(days=1), month_start), next_month)
    previous_start = add_months(month_start, -1)
    current = _month_items(repo, month_start, current_end)
    previous = _month_items(repo, previous_start, month_start)
    older = _month_items(repo, add_months(month_start, -2), previous_start)
    bills_now, bills_before, bills_older = map(_single_bills, (current, previous, older))

    explicit = CashflowForecastService(repo, PaymentsService(repo))
    signatures, linked_ids = explicit._explicit_spend_identifiers()

    def marked(item: _Item) -> bool:
        return any(
            explicit._event_matches_signature(
                description=item.description,
                amount=item.amount,
                category=item.category,
                signature=signature,
            )
            for signature in signatures
        )

    def is_fixed(item: _Item, others: tuple[dict[tuple[str, str], _Item], ...]) -> bool:
        if item.movement_id in linked_ids or _BILL_WORDS & set(item.key.split()):
            return True
        if marked(item):
            return True
        key = (item.category, item.key)
        return any(_same_bill(item, bills.get(key)) for bills in others)

    variable: dict[str, float] = defaultdict(float)
    previous_variable: dict[str, float] = defaultdict(float)
    pending: dict[str, float] = defaultdict(float)
    detected: dict[str, float] = defaultdict(float)
    for item in current:
        alone = (item.category, item.key) in bills_now
        budget = safe_float(budgets.get(item.category))
        if budget > 0 and item.amount >= budget * _DOMINANT_BUDGET_SHARE:
            continue
        if not is_fixed(item, (bills_before,) if alone else ()):
            variable[item.category] += item.amount
    for item in previous:
        alone = (item.category, item.key) in bills_before
        if not is_fixed(item, (bills_now, bills_older) if alone else ()):
            previous_variable[item.category] += item.amount

    seen_now = {(item.category, item.key) for item in current}
    for key, bill in bills_before.items():
        if key in seen_now or not _same_bill(bill, bills_older.get(key)):
            continue
        if marked(bill):
            continue
        if reference < next_month and reference.day <= bill.day + _LATE_BILL_DAYS:
            pending[key[0]] += bill.amount
            detected[key[0]] += bill.amount
    for category, amount in explicit.marked_bills(
        reference, month_start, next_month - timedelta(days=1)
    ).items():
        pending[category] += amount

    return {
        category: CategoryPace(
            variable=variable[category],
            pending_fixed=pending[category],
            pending_detected=detected[category],
            previous_variable=previous_variable[category],
        )
        for category in {*variable, *previous_variable, *pending}
    }

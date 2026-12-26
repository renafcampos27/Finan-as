"""How much is left to spend, and whether one more purchase fits.

Pure arithmetic over figures the app already has: nothing is guessed and
nothing leaves the computer.  Two limits apply and the tighter one wins:

* cash   - balance minus the bills of the next 30 days;
* budget - what the month's budget still allows, minus this month's bills.
"""

from __future__ import annotations

import calendar
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from utils.helpers import safe_float

BILLS_HORIZON_DAYS = 30
TIGHT_DAILY_AMOUNT = 15.0
# Share of the usual spending the limits must cover to be a whole-month plan.
_PLAN_SHARE = 0.8


@dataclass(frozen=True, slots=True)
class SpendingAllowance:
    balance: float
    bills: float  # next 30 days
    cash_left: float
    budget_left: float | None  # None when there is no budget this month
    amount: float  # the tighter of the two limits
    daily: float
    days: int
    until: date
    limited_by: str  # "cash" | "budget"

    @property
    def tone(self) -> str:
        if self.amount < 0 or self.cash_left < 0:
            return "negative"
        return "warning" if self.daily < TIGHT_DAILY_AMOUNT else "positive"


@dataclass(frozen=True, slots=True)
class PurchaseAnswer:
    verdict: str  # "yes" | "budget" | "no"
    amount: float
    left: float  # what the deciding limit would keep after the purchase
    daily: float


def _bills_until(
    events: Iterable[Mapping[str, Any]], start: date, end: date
) -> float:
    total = 0.0
    for event in events:
        amount = safe_float(event.get("amount"))
        if amount >= 0:
            continue
        try:
            day = date.fromisoformat(str(event.get("date") or "")[:10])
        except ValueError:
            continue
        if start <= day <= end:
            total -= amount
    return total


def _limits_cover_the_month(rows: list[Mapping[str, Any]]) -> bool:
    """Whether the limits are a plan for the whole month, not for one habit.

    Then money spent outside them also leaves less for the rest.
    """
    usual = sum(max(0.0, safe_float(row.get("previous_spend"))) for row in rows)
    planned = sum(
        max(0.0, safe_float(row.get("previous_spend")))
        for row in rows
        if safe_float(row.get("budget")) > 0
    )
    return usual > 0 and planned >= usual * _PLAN_SHARE


def spending_allowance(
    balance: float,
    events: Iterable[Mapping[str, Any]],
    budget_rows: Iterable[Mapping[str, Any]],
    today: date,
    *,
    monthly_subscriptions: float = 0.0,
    unmarked_bills: float = 0.0,
) -> SpendingAllowance:
    events = [event for event in events if isinstance(event, Mapping)]
    rows = [row for row in budget_rows if isinstance(row, Mapping)]
    bills = _bills_until(events, today, today + timedelta(days=BILLS_HORIZON_DAYS))
    if bills <= 0:
        bills = max(0.0, safe_float(monthly_subscriptions))
    # Rent and other bills nobody marked, recognised from the months before.
    bills += max(0.0, safe_float(unmarked_bills))
    cash_left = round(safe_float(balance) - bills, 2)
    month_end = today.replace(day=calendar.monthrange(today.year, today.month)[1])

    limits = [row for row in rows if safe_float(row.get("budget")) > 0]
    counted = rows if _limits_cover_the_month(rows) else limits
    budget_left: float | None = None
    if limits:
        budget_left = round(
            sum(safe_float(row.get("budget")) for row in limits)
            - sum(max(0.0, safe_float(row.get("spent"))) for row in counted)
            - _bills_until(events, today, month_end)
            - sum(max(0.0, safe_float(row.get("pending_detected"))) for row in counted),
            2,
        )
    if budget_left is not None and budget_left <= cash_left:
        amount, limited_by, until = budget_left, "budget", month_end
    else:
        amount, limited_by = cash_left, "cash"
        # The bills counted run for 30 days, so the money has to last as long.
        until = today + timedelta(days=BILLS_HORIZON_DAYS - 1)
    days = (until - today).days + 1
    return SpendingAllowance(
        balance=round(safe_float(balance), 2),
        bills=round(bills, 2),
        cash_left=cash_left,
        budget_left=budget_left,
        amount=amount,
        daily=round(max(0.0, amount) / days, 2),
        days=days,
        until=until,
        limited_by=limited_by,
    )


def answer_purchase(allowance: SpendingAllowance, amount: float) -> PurchaseAnswer:
    """Say whether ``amount`` fits, and what stays afterwards."""
    price = abs(safe_float(amount))
    cash_after = round(allowance.cash_left - price, 2)
    if cash_after < 0:
        return PurchaseAnswer("no", price, cash_after, 0.0)
    after = round(allowance.amount - price, 2)
    if after < 0:
        return PurchaseAnswer("budget", price, after, 0.0)
    return PurchaseAnswer("yes", price, after, round(after / allowance.days, 2))


def current_allowance(analytics: Any, today: date | None = None) -> SpendingAllowance:
    """Read the figures of this moment and apply the two limits.

    Savings are set aside, as on the start page.
    """
    day = today or date.today()
    forecast = analytics.cashflow_calendar_forecast(BILLS_HORIZON_DAYS, day)
    budget = analytics.monthly_budget_forecast(day.strftime("%Y-%m"), day)
    return spending_allowance(
        safe_float(forecast.get("starting_balance")) - analytics.repo.savings_balance(),
        forecast.get("events") or [],
        budget.get("rows") or [],
        day,
        unmarked_bills=safe_float(budget.get("unmarked_bills")),
    )

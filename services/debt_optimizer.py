"""Debt Payoff Optimizer (Avalanche vs. Snowball) & Portuguese Mortgage (CH) Euribor Shock Engine."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any, Iterable, Sequence

from utils.helpers import add_months, row_get, safe_float


@dataclass(slots=True)
class DebtAccount:
    name: str
    balance: float
    annual_interest_pct: float
    minimum_monthly_payment: float
    liability_type: str = "Crédito"


@dataclass(slots=True)
class PayoffPlanResult:
    strategy: str
    months_to_free: int
    payoff_date: str
    total_interest_paid: float
    total_paid: float
    starting_balance: float
    extra_monthly_payment: float
    monthly_balances: list[float]
    payoff_order: list[dict[str, Any]]
    converged: bool


@dataclass(slots=True)
class MortgageShockRow:
    shock_bps: int
    label: str
    euribor_pct: float
    tan_pct: float
    monthly_payment: float
    delta_monthly: float
    total_interest_remaining: float


def debts_from_liability_rows(rows: Iterable[Any]) -> list[DebtAccount]:
    """Convert repository liability rows into validated ``DebtAccount`` instances."""
    debts: list[DebtAccount] = []
    for row in rows or []:
        bal = max(0.0, safe_float(row_get(row, "balance")))
        if bal <= 0.01:
            continue
        rate = max(0.0, safe_float(row_get(row, "interest_rate")))
        pmt = max(0.0, safe_float(row_get(row, "monthly_payment")))
        # Ensure minimum payment at least covers monthly interest + tiny principal if unconfigured
        monthly_int = bal * (rate / 100.0 / 12.0)
        if pmt <= 0.0:
            pmt = max(25.0, round(monthly_int + bal / 60.0, 2))
        debts.append(
            DebtAccount(
                name=str(row_get(row, "name") or "Dívida"),
                balance=bal,
                annual_interest_pct=rate,
                minimum_monthly_payment=pmt,
                liability_type=str(row_get(row, "liability_type") or "Crédito"),
            )
        )
    return debts


def simulate_debt_payoff(
    debts: Sequence[DebtAccount],
    *,
    extra_monthly_payment: float = 0.0,
    strategy: str = "avalanche",
    max_months: int = 480,
    start_date: date | None = None,
) -> PayoffPlanResult:
    """Simulate month-by-month debt elimination with cascading minimum-payment rollover.

    - ``avalanche``: directs extra payment + freed minimums to the highest APR first.
    - ``snowball``: directs extra payment + freed minimums to the smallest balance first.
    - ``minimum``: pays only contractual minimums (no extra payment, no rollover).
    """
    ref_date = start_date or date.today()
    active = [
        {
            "name": d.name,
            "balance": max(0.0, float(d.balance)),
            "rate_m": max(0.0, float(d.annual_interest_pct)) / 100.0 / 12.0,
            "apr": max(0.0, float(d.annual_interest_pct)),
            "min_pmt": max(0.0, float(d.minimum_monthly_payment)),
            "interest_paid": 0.0,
            "paid_off_month": None,
        }
        for d in debts
        if float(d.balance) > 0.01
    ]
    starting_total = sum(d["balance"] for d in active)
    if not active:
        return PayoffPlanResult(
            strategy=strategy,
            months_to_free=0,
            payoff_date=ref_date.isoformat(),
            total_interest_paid=0.0,
            total_paid=0.0,
            starting_balance=0.0,
            extra_monthly_payment=max(0.0, safe_float(extra_monthly_payment)),
            monthly_balances=[0.0],
            payoff_order=[],
            converged=True,
        )

    extra = 0.0 if strategy == "minimum" else max(0.0, safe_float(extra_monthly_payment))
    baseline_min_budget = sum(d["min_pmt"] for d in active)
    monthly_balances: list[float] = [round(starting_total, 2)]
    total_interest = 0.0
    total_paid = 0.0
    payoff_order: list[dict[str, Any]] = []
    months = 0

    for month in range(1, max(1, int(max_months)) + 1):
        months = month
        # 1. Accrue monthly interest on remaining balances
        for d in active:
            if d["balance"] <= 1e-6:
                continue
            interest = d["balance"] * d["rate_m"]
            d["balance"] += interest
            d["interest_paid"] += interest
            total_interest += interest

        # 2. Pay contractual minimums on open debts
        paid_this_month = 0.0
        for d in active:
            if d["balance"] <= 1e-6:
                continue
            pay = min(d["balance"], d["min_pmt"])
            d["balance"] -= pay
            paid_this_month += pay
            total_paid += pay
            if d["balance"] <= 0.01:
                d["balance"] = 0.0
                if d["paid_off_month"] is None:
                    d["paid_off_month"] = month
                    payoff_order.append(
                        {
                            "name": d["name"],
                            "month": month,
                            "apr": d["apr"],
                            "interest_paid": round(d["interest_paid"], 2),
                        }
                    )

        # 3. Direct freed minimums (snowball/avalanche rollover) + extra payment to target debt
        if strategy != "minimum":
            available_extra = max(0.0, (baseline_min_budget + extra) - paid_this_month)
            if available_extra > 0.01:
                if strategy == "snowball":
                    ordered = sorted(
                        (d for d in active if d["balance"] > 0.01),
                        key=lambda item: (item["balance"], -item["apr"]),
                    )
                else:
                    ordered = sorted(
                        (d for d in active if d["balance"] > 0.01),
                        key=lambda item: (-item["apr"], item["balance"]),
                    )
                for d in ordered:
                    if available_extra <= 0.01:
                        break
                    pay = min(d["balance"], available_extra)
                    d["balance"] -= pay
                    available_extra -= pay
                    total_paid += pay
                    if d["balance"] <= 0.01:
                        d["balance"] = 0.0
                        if d["paid_off_month"] is None:
                            d["paid_off_month"] = month
                            payoff_order.append(
                                {
                                    "name": d["name"],
                                    "month": month,
                                    "apr": d["apr"],
                                    "interest_paid": round(d["interest_paid"], 2),
                                }
                            )

        remaining_total = sum(d["balance"] for d in active)
        monthly_balances.append(round(remaining_total, 2))
        if remaining_total <= 0.01:
            break

    converged = monthly_balances[-1] <= 0.01
    payoff_dt = add_months(ref_date.replace(day=1), months).isoformat()
    return PayoffPlanResult(
        strategy=strategy,
        months_to_free=months,
        payoff_date=payoff_dt,
        total_interest_paid=round(total_interest, 2),
        total_paid=round(total_paid, 2),
        starting_balance=round(starting_total, 2),
        extra_monthly_payment=extra,
        monthly_balances=monthly_balances,
        payoff_order=payoff_order,
        converged=converged,
    )


def compare_avalanche_vs_snowball(
    debts: Sequence[DebtAccount],
    *,
    extra_monthly_payment: float = 0.0,
    start_date: date | None = None,
) -> dict[str, Any]:
    """Run Avalanche, Snowball and Minimum-Only debt simulations side by side."""
    avalanche = simulate_debt_payoff(
        debts,
        extra_monthly_payment=extra_monthly_payment,
        strategy="avalanche",
        start_date=start_date,
    )
    snowball = simulate_debt_payoff(
        debts,
        extra_monthly_payment=extra_monthly_payment,
        strategy="snowball",
        start_date=start_date,
    )
    baseline = simulate_debt_payoff(
        debts,
        extra_monthly_payment=0.0,
        strategy="minimum",
        start_date=start_date,
    )
    interest_saved_vs_snowball = round(
        snowball.total_interest_paid - avalanche.total_interest_paid, 2
    )
    # Minimum payments that do not cover the interest never clear the debt. The
    # simulation then stops at its limit and there is no real total to compare.
    baseline_pays_off = baseline.converged and avalanche.converged
    interest_saved_vs_baseline = (
        round(baseline.total_interest_paid - avalanche.total_interest_paid, 2)
        if baseline_pays_off
        else None
    )
    months_saved_vs_baseline = (
        max(0, baseline.months_to_free - avalanche.months_to_free)
        if baseline_pays_off
        else None
    )
    return {
        "avalanche": avalanche,
        "snowball": snowball,
        "baseline": baseline,
        "interest_saved_vs_snowball": interest_saved_vs_snowball,
        "interest_saved_vs_baseline": interest_saved_vs_baseline,
        "months_saved_vs_baseline": months_saved_vs_baseline,
        "baseline_pays_off": baseline.converged,
        "plan_pays_off": avalanche.converged,
        "recommended_strategy": (
            "Avalanche"
            if interest_saved_vs_snowball >= 1.0
            else "Snowball (juros equivalentes, vitória psicológica mais rápida)"
        ),
    }


def _monthly_annuity_pmt(principal: float, annual_tan_pct: float, months: int) -> float:
    p = max(0.0, float(principal))
    n = max(1, int(months))
    r_m = max(0.0, float(annual_tan_pct)) / 100.0 / 12.0
    if r_m < 1e-10:
        return p / n
    factor = (1.0 + r_m) ** n
    return p * (r_m * factor) / (factor - 1.0)


def simulate_portuguese_mortgage_euribor_shock(
    *,
    principal: float,
    remaining_years: int,
    current_euribor_pct: float,
    spread_pct: float,
    early_amortization_eur: float = 0.0,
    is_variable_rate: bool = True,
    shock_bps_list: Sequence[int] = (-100, -50, 0, 50, 100, 200),
) -> dict[str, Any]:
    """Simulate Portuguese Crédito Habitação (CH) installment shocks and DL 74-A/2017 early repayment."""
    p = max(0.0, safe_float(principal))
    months = max(12, min(600, int(remaining_years or 30) * 12))
    euribor = safe_float(current_euribor_pct, 2.5)
    spread = max(0.0, safe_float(spread_pct, 0.85))
    amort = max(0.0, min(p, safe_float(early_amortization_eur)))

    base_tan = max(0.0, euribor + spread)
    base_pmt = _monthly_annuity_pmt(p, base_tan, months)
    base_total_interest = max(0.0, base_pmt * months - p)

    rows: list[MortgageShockRow] = []
    for bps in shock_bps_list:
        shock_pct = bps / 100.0
        new_euribor = max(-0.5, euribor + shock_pct)
        new_tan = max(0.0, new_euribor + spread)
        new_pmt = _monthly_annuity_pmt(p, new_tan, months)
        new_interest = max(0.0, new_pmt * months - p)
        label = "Atual" if bps == 0 else f"{shock_pct:+.2f}%".replace(".", ",")
        rows.append(
            MortgageShockRow(
                shock_bps=bps,
                label=label,
                euribor_pct=round(new_euribor, 2),
                tan_pct=round(new_tan, 2),
                monthly_payment=round(new_pmt, 2),
                delta_monthly=round(new_pmt - base_pmt, 2),
                total_interest_remaining=round(new_interest, 2),
            )
        )

    # Portuguese statutory early repayment fee cap (DL 74-A/2017 Art. 23.º): 0.5% variable, 2.0% fixed
    fee_pct = 0.5 if is_variable_rate else 2.0
    amort_fee = round(amort * (fee_pct / 100.0), 2)
    new_principal = max(0.0, p - amort)
    pmt_after_amort = _monthly_annuity_pmt(new_principal, base_tan, months) if new_principal > 0 else 0.0
    interest_after_amort = max(0.0, pmt_after_amort * months - new_principal)
    gross_interest_saved = max(0.0, base_total_interest - interest_after_amort)
    net_interest_saved = round(gross_interest_saved - amort_fee, 2)

    return {
        "principal": round(p, 2),
        "remaining_months": months,
        "current_euribor_pct": round(euribor, 2),
        "spread_pct": round(spread, 2),
        "base_tan_pct": round(base_tan, 2),
        "base_monthly_payment": round(base_pmt, 2),
        "base_total_interest": round(base_total_interest, 2),
        "shock_rows": rows,
        "early_amortization_eur": round(amort, 2),
        "early_amortization_fee_pct": fee_pct,
        "early_amortization_fee_eur": amort_fee,
        "monthly_payment_after_amort": round(pmt_after_amort, 2),
        "monthly_relief_eur": round(max(0.0, base_pmt - pmt_after_amort), 2),
        "net_interest_saved_eur": net_interest_saved,
    }


__all__ = [
    "DebtAccount",
    "MortgageShockRow",
    "PayoffPlanResult",
    "compare_avalanche_vs_snowball",
    "debts_from_liability_rows",
    "simulate_debt_payoff",
    "simulate_portuguese_mortgage_euribor_shock",
]

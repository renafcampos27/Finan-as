"""Current portfolio return and attribution calculations.

The cost basis remains the capital invested in the asset.  Recorded fees are
kept separately so gross and net performance can both be explained without
rewriting existing holdings or historical snapshots.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from datetime import date
from typing import Any

from services.historical_benchmark import HistoricalBenchmark, load_historical_benchmark_csv
from utils.helpers import decimal_comma, row_get, safe_float


def portfolio_performance_attribution(
    holdings: Iterable[Any],
) -> dict[str, Any]:
    """Return weighted net performance and each asset's contribution.

    Contribution is expressed in percentage points of the whole portfolio:
    ``asset net gain / total cash committed * 100``.  Consequently, the sum of
    all asset contributions equals the portfolio's weighted net return.
    """

    source_rows = list(holdings or [])
    for source in source_rows:
        for key in ("value", "cost_basis", "fees", "exchange_rate", "historical_exchange_rate", "acquisition_exchange_rate", "buy_exchange_rate", "historical_rate"):
            value = row_get(source, key, None)
            if value is not None:
                try:
                    finite = math.isfinite(float(value))
                except (ValueError, TypeError, OverflowError):
                    finite = False
                if not finite:
                    raise ValueError(f"O campo {key} exige um valor numérico finito.")

    def _rate(row: Any) -> float:
        r = safe_float(row_get(row, "exchange_rate", 1.0) or 1.0)
        return r if r > 0 else 1.0

    def _historical_rate(row: Any) -> float | None:
        if str(row_get(row, "currency", "EUR") or "EUR").upper() == "EUR":
            return 1.0
        # BUG-AUD-C98: Preservar mais/menos-valias cambiais sob CIRS Art. 43.º
        # convertendo custos e encargos históricos ao câmbio da aquisição.
        for key in (
            "historical_exchange_rate",
            "acquisition_exchange_rate",
            "buy_exchange_rate",
            "historical_rate",
        ):
            hr = row_get(row, key, None)
            if hr is not None and safe_float(hr) > 0:
                return safe_float(hr)
        meta = row_get(row, "metadata", None)
        if isinstance(meta, str):
            try:
                import json

                meta = json.loads(meta)
            except Exception:
                meta = None
        if isinstance(meta, dict):
            for key in (
                "historical_exchange_rate",
                "acquisition_exchange_rate",
                "buy_exchange_rate",
                "historical_rate",
            ):
                hr = meta.get(key)
                if hr is not None:
                    try:
                        historical = float(hr)
                    except (TypeError, ValueError, OverflowError) as exc:
                        raise ValueError(f"O campo {key} exige um valor numérico finito.") from exc
                    if not math.isfinite(historical):
                        raise ValueError(f"O campo {key} exige um valor numérico finito.")
                    if historical > 0:
                        return historical
        return None

    total_value = sum(
        max(0.0, safe_float(row_get(row, "value"))) * _rate(row) for row in source_rows
    )
    known_rows = [
        row
        for row in source_rows
        if bool(
            int(
                row_get(
                    row,
                    "cost_basis_known",
                    1 if safe_float(row_get(row, "cost_basis")) > 0 else 0,
                )
                or 0
            )
        )
        and safe_float(row_get(row, "cost_basis")) > 0
        and _historical_rate(row) is not None
    ]
    known_value = sum(
        max(0.0, safe_float(row_get(row, "value"))) * _rate(row) for row in known_rows
    )
    total_cost_basis = sum(
        max(0.0, safe_float(row_get(row, "cost_basis"))) * (_historical_rate(row) or 0)
        for row in known_rows
    )
    total_fees = sum(
        max(0.0, safe_float(row_get(row, "fees"))) * (_historical_rate(row) or 0) for row in source_rows
    )
    known_fees = sum(
        max(0.0, safe_float(row_get(row, "fees"))) * (_historical_rate(row) or 0) for row in known_rows
    )
    total_cash_invested = total_cost_basis + known_fees
    gross_gain = (known_value - total_cost_basis) if known_rows else 0.0
    net_gain = (known_value - total_cash_invested) if known_rows else 0.0
    gross_return_pct = (
        gross_gain / total_cost_basis * 100.0 if total_cost_basis > 0 else None
    )
    net_return_pct = (
        net_gain / total_cash_invested * 100.0 if total_cash_invested > 0 else None
    )
    fee_impact_pp = (
        gross_return_pct - net_return_pct
        if gross_return_pct is not None and net_return_pct is not None
        else 0.0
    )
    fees_pct_of_cash = (
        known_fees / total_cash_invested * 100.0 if total_cash_invested else None
    )
    fees_pct_of_cost = (
        known_fees / total_cost_basis * 100.0 if total_cost_basis else None
    )

    rows: list[dict[str, Any]] = []
    for source in source_rows:
        rate = _rate(source)
        hist_rate = _historical_rate(source)
        native_val = max(0.0, safe_float(row_get(source, "value")))
        native_cost = max(0.0, safe_float(row_get(source, "cost_basis")))
        native_fees = max(0.0, safe_float(row_get(source, "fees")))
        value = native_val * rate
        cost_basis = native_cost * hist_rate if hist_rate is not None else None
        fees = native_fees * hist_rate if hist_rate is not None else None
        cost_basis_known = bool(
            int(
                row_get(
                    source,
                    "cost_basis_known",
                    1 if native_cost > 0 else 0,
                )
                or 0
            )
        )
        performance_available = cost_basis_known and cost_basis is not None and cost_basis > 0
        cash_invested = cost_basis + fees if cost_basis is not None else None
        asset_gross_gain = value - cost_basis if performance_available else None
        asset_net_gain = value - cash_invested if performance_available else None
        cost_weight_pct = (
            cash_invested / total_cash_invested * 100.0
            if performance_available and total_cash_invested > 0
            else None
        )
        market_weight_pct = (value / total_value * 100.0) if total_value > 0 else 0.0
        portfolio_weight_pct = market_weight_pct

        gross_asset_return = (
            safe_float(asset_gross_gain) / cost_basis * 100.0
            if performance_available and cost_basis > 0
            else None
        )
        net_asset_return = (
            safe_float(asset_net_gain) / cash_invested * 100.0
            if performance_available and cash_invested > 0
            else None
        )
        contribution_pp = (
            safe_float(asset_net_gain) / total_cash_invested * 100.0
            if performance_available and total_cash_invested > 0
            else None
        )

        rows.append(
            {
                "id": int(row_get(source, "id") or 0),
                "name": str(
                    row_get(source, "name")
                    or row_get(source, "asset_class")
                    or "Investimento"
                ),
                "asset_class": str(row_get(source, "asset_class") or "Outro"),
                "account": str(row_get(source, "account") or "Manual"),
                "current_value": value,
                "cost_basis": cost_basis,
                "cost_basis_known": cost_basis_known,
                "performance_available": performance_available,
                "fees": fees,
                "cash_invested": cash_invested,
                "gross_gain": asset_gross_gain,
                "net_gain": asset_net_gain,
                "gross_return_pct": gross_asset_return,
                "net_return_pct": net_asset_return,
                "contribution_pp": contribution_pp,
                "portfolio_weight_pct": portfolio_weight_pct,
                "market_weight_pct": market_weight_pct,
                "cost_weight_pct": cost_weight_pct,
                "native_value": native_val,
                "native_cost_basis": native_cost,
                "native_fees": native_fees,
                "currency": str(row_get(source, "currency") or "EUR").strip().upper() or "EUR",
                "exchange_rate": rate,
                "historical_exchange_rate": hist_rate,
                "historical_exchange_rate_known": hist_rate is not None,
                "weight_pct": portfolio_weight_pct,
            }
        )

    rows.sort(
        key=lambda row: (
            0 if row.get("performance_available") else 1,
            -abs(safe_float(row.get("contribution_pp"))),
            str(row.get("name") or "").casefold(),
        )
    )
    return {
        "rows": rows,
        "holding_count": len(rows),
        "holding_count_known": len(known_rows),
        "total_value": total_value,
        "known_value": known_value,
        "data_coverage_pct": (
            known_value / total_value * 100.0 if total_value else 100.0
        ),
        "total_cost_basis": total_cost_basis,
        "total_fees": total_fees,
        "fees_conversion_complete": all(_historical_rate(row) is not None for row in source_rows),
        "known_total_fees": known_fees,
        "total_cash_invested": total_cash_invested,
        "gross_gain": gross_gain,
        "net_gain": net_gain,
        "gross_return_pct": gross_return_pct,
        "net_return_pct": net_return_pct,
        "weighted_return_pct": net_return_pct,
        "fee_impact_pp": fee_impact_pp,
        "return_gap_pp": fee_impact_pp if net_return_pct is not None else None,
        "return_gap_definition": "gross_return_on_cost_minus_net_return_on_cash_invested",
        "fees_pct_of_cash": fees_pct_of_cash,
        "fees_pct_of_cost": fees_pct_of_cost,
        "fee_metrics_available": total_cost_basis > 0,
        "fee_metrics_basis": {
            "fees_pct_of_cost": "known_acquisition_cost",
            "fees_pct_of_cash": "known_acquisition_cost_plus_fees",
            "fee_impact_pp": "compatibility_alias_for_return_gap_pp",
        },
        "contribution_total_pp": math.fsum(
            safe_float(row.get("contribution_pp")) for row in rows
        ),
        "method_label": (
            "Rentabilidade líquida ponderada pelo capital efetivamente "
            "comprometido (capital investido + comissões). Ativos sem custo de "
            "aquisição ou câmbio histórico conhecido ficam fora da percentagem."
        ),
    }


def calculate_holding_xirr(
    acquisition_date: Any,
    cost_basis: float,
    current_date: Any,
    current_value: float,
    *,
    dividends: list[tuple[Any, float]] | None = None,
    fees: float = 0.0,
) -> float | None:
    """Calculate the Money-Weighted Return (XIRR) in percentage points for an individual asset."""
    from services.finance_math import _coerce_date, xirr_pct

    cost = safe_float(cost_basis) + safe_float(fees)
    val = safe_float(current_value)
    if cost <= 0 or val < 0:
        return None

    # Total loss / liquidated holding handling (BUG-AUD-C86 & AUD-MATH-02)
    total_divs = sum(max(0.0, safe_float(div_amt)) for _, div_amt in (dividends or []))
    if val == 0.0:
        if total_divs <= 0:
            return -100.0
        # BUG-AUD-C86: If dividends or positive cash flows were received, calculate net return
        # rather than falsely reporting a total loss (-100%).
        if cost > 0:
            return ((total_divs - cost) / cost) * 100.0

    # BUG-AUD-C85: GIPS standard - gate explosive annualization for short holding periods (< 30 days)
    # by reporting nominal cumulative return instead of compounding over 365/days.
    d_start = _coerce_date(acquisition_date)
    d_end = _coerce_date(current_date)
    if d_start is not None and d_end is not None:
        holding_days = (d_end - d_start).days
        if holding_days < 0:
            return None
        if holding_days < 30:
            return ((val + total_divs - cost) / cost) * 100.0

    flows: list[tuple[Any, float]] = [(acquisition_date, -cost)]
    if dividends:
        for div_d, div_amt in dividends:
            if safe_float(div_amt) > 0:
                flows.append((div_d, safe_float(div_amt)))
    flows.append((current_date, val))

    return xirr_pct(flows)


def calculate_portfolio_xirr(
    cash_flows: Iterable[tuple[Any, float]],
    current_date: Any,
    current_portfolio_value: float,
) -> float | None:
    """Calculate the Money-Weighted Return (XIRR) in percentage points for the entire portfolio."""
    from services.finance_math import _coerce_date, xirr_pct

    flows: list[tuple[Any, float]] = list(cash_flows)
    val = max(0.0, safe_float(current_portfolio_value))
    # MATH-02: a fully liquidated portfolio (value 0) must still register its
    # terminal date as an explicit (zero) cash flow so the XIRR horizon ends at
    # the liquidation date instead of the last dividend.
    flows.append((current_date, val))

    has_outflows = any(safe_float(amt) < 0 for _, amt in flows)
    has_inflows = any(safe_float(amt) > 0 for _, amt in flows)
    if val == 0.0 and has_outflows:
        if not has_inflows:
            return -100.0
        # BUG-AUD-C86: Liquidated portfolio with past inflows calculates net return instead of -100%
        total_outflows = sum(-safe_float(amt) for _, amt in flows if safe_float(amt) < 0)
        total_inflows = sum(safe_float(amt) for _, amt in flows if safe_float(amt) > 0)
        if total_outflows > 0:
            return ((total_inflows - total_outflows) / total_outflows) * 100.0

    # BUG-AUD-C85: GIPS standard - gate explosive annualization for short portfolio horizons (< 30 days)
    # by reporting nominal cumulative return.
    parsed_dates = [_coerce_date(d) for d, _ in flows]
    valid_dates = [d for d in parsed_dates if d is not None]
    if valid_dates:
        p_days = (max(valid_dates) - min(valid_dates)).days
        if 0 <= p_days < 30:
            total_outflows = sum(-safe_float(amt) for _, amt in flows if safe_float(amt) < 0)
            total_inflows = sum(safe_float(amt) for _, amt in flows if safe_float(amt) > 0)
            if total_outflows > 0:
                return ((total_inflows - total_outflows) / total_outflows) * 100.0

    return xirr_pct(flows)


def build_portfolio_quant_metrics(
    holdings: Iterable[Any],
    evolution_rows: Iterable[dict[str, Any]],
    *,
    benchmark_annual_pct: float = 7.0,
    benchmark_label: str = "MSCI World (7,0%/ano)",
    historical_benchmark: HistoricalBenchmark | None = None,
    inflation_annual_pct: float = 2.5,
    risk_free_rate_annual_pct: float = 2.5,
    as_of: Any = None,
) -> dict[str, Any]:
    """Compute institutional quantitative portfolio metrics from genuine holdings and snapshots.

    Uses ``services.finance_math`` primitives (XIRR, TWRR, CAGR, Sharpe, Sortino,
    Calmar, Max Drawdown, Cornish-Fisher VaR 95% and Expected Shortfall CVaR 95%)
    together with a synchronized Base-100 portfolio vs. benchmark & underwater
    drawdown series. Never fabricates returns when historical snapshots are flat
    or sparse.
    """
    from services.finance_math import (
        _coerce_date,
        cagr,
        calmar_ratio,
        cornish_fisher_var,
        expected_shortfall_cvar,
        max_drawdown,
        sharpe_ratio,
        sortino_ratio,
        twrr,
    )

    reference_date = _coerce_date(as_of) or date.today()
    holding_list = list(holdings or [])
    attribution = portfolio_performance_attribution(holding_list)
    total_current_value = safe_float(attribution.get("total_value"))

    # 1. Deduplicate and sort snapshot history chronologically.
    clean_by_day: dict[str, dict[str, Any]] = {}
    for row in evolution_rows or []:
        raw_day = str(row_get(row, "date", row_get(row, "day", "")) or "")[:10]
        parsed_day = _coerce_date(raw_day)
        if parsed_day is None:
            continue
        invested = max(0.0, safe_float(row_get(row, "invested")))
        total = max(0.0, safe_float(row_get(row, "total")))
        clean_by_day[parsed_day.isoformat()] = {
            "date": parsed_day.isoformat(),
            "parsed_date": parsed_day,
            "invested": invested,
            "total": total,
        }
    snapshots = [clean_by_day[key] for key in sorted(clean_by_day)]

    # 2. Compute flow-adjusted sub-period returns, Base-100 TWR index, benchmark & drawdown.
    sub_returns_pct: list[float] = []
    interval_days: list[int] = []
    series: list[dict[str, Any]] = []
    twr_index = 100.0
    running_peak = 100.0
    bench_rate = max(-0.99, safe_float(benchmark_annual_pct, 7.0) / 100.0)
    infl_rate = max(-0.99, safe_float(inflation_annual_pct, 2.5) / 100.0)
    historical_points = (
        historical_benchmark.align([snap["parsed_date"] for snap in snapshots])
        if historical_benchmark is not None
        else []
    )
    initial_quote = historical_points[0] if historical_points else None

    if snapshots:
        first_date = snapshots[0]["parsed_date"]
        for idx, snap in enumerate(snapshots):
            if idx > 0:
                prev = snapshots[idx - 1]
                prev_tot = safe_float(prev["total"])
                prev_inv = safe_float(prev["invested"])
                curr_tot = safe_float(snap["total"])
                curr_inv = safe_float(snap["invested"])
                net_flow = curr_inv - prev_inv
                denom = prev_tot + (0.5 * net_flow if abs(net_flow) > 1e-9 else 0.0)
                if denom <= 1e-6:
                    denom = max(prev_tot, curr_inv)
                if denom > 1e-6:
                    period_ret = max(-100.0, ((curr_tot - prev_tot - net_flow) / denom) * 100.0)
                else:
                    period_ret = 0.0
                sub_returns_pct.append(period_ret)
                days_delta = max(1, (snap["parsed_date"] - prev["parsed_date"]).days)
                interval_days.append(days_delta)
                twr_index = max(0.0, twr_index * (1.0 + period_ret / 100.0))

            running_peak = max(running_peak, twr_index)
            drawdown_pct = (
                (twr_index - running_peak) / running_peak * 100.0
                if running_peak > 1e-9
                else 0.0
            )
            elapsed_years = max(0.0, (snap["parsed_date"] - first_date).days / 365.0)
            quote = None
            if historical_benchmark is None:
                benchmark_index = 100.0 * math.pow(1.0 + bench_rate, elapsed_years)
            else:
                quote = historical_points[idx]
                benchmark_index = quote[1] / initial_quote[1] * 100.0 if quote and initial_quote else None
            inflation_index = 100.0 * math.pow(1.0 + infl_rate, elapsed_years)
            series.append(
                {
                    "date": snap["date"],
                    "portfolio_index": round(twr_index, 4),
                    "benchmark_index": round(benchmark_index, 4) if benchmark_index is not None else None,
                    "benchmark_observation_date": quote[0].isoformat() if quote else None,
                    "inflation_index": round(inflation_index, 4),
                    "drawdown_pct": round(min(0.0, drawdown_pct), 4),
                    "alpha_pp": round(twr_index - benchmark_index, 4) if benchmark_index is not None else None,
                    "total": snap["total"],
                    "invested": snap["invested"],
                }
            )

    # 3. Compute XIRR from real acquisition dates (preferred) or snapshot cash flows.
    xirr_value: float | None = None
    xirr_source = "unavailable"
    acquisition_flows: list[tuple[Any, float]] = []
    for row in holding_list:
        raw_acq = row_get(row, "acquisition_date", None)
        acq_date = _coerce_date(raw_acq)
        if acq_date is None or acq_date > reference_date:
            continue
        cost_native = max(0.0, safe_float(row_get(row, "cost_basis")))
        fees_native = max(0.0, safe_float(row_get(row, "fees")))
        if cost_native <= 0.0:
            continue
        currency = str(row_get(row, "currency", "EUR") or "EUR").upper()
        hist_rate = 1.0 if currency == "EUR" else safe_float(
            row_get(row, "historical_exchange_rate", row_get(row, "exchange_rate", 1.0)),
            1.0,
        )
        if hist_rate <= 0:
            hist_rate = 1.0
        acquisition_flows.append((acq_date, -((cost_native + fees_native) * hist_rate)))

    if acquisition_flows and total_current_value >= 0.0:
        xirr_value = calculate_portfolio_xirr(
            acquisition_flows,
            reference_date,
            total_current_value,
        )
        if xirr_value is not None:
            xirr_source = "datas_aquisicao"
    elif len(snapshots) >= 2:
        snap_flows: list[tuple[Any, float]] = []
        first_inv = safe_float(snapshots[0]["invested"])
        if first_inv > 0.0:
            snap_flows.append((snapshots[0]["parsed_date"], -first_inv))
        for idx in range(1, len(snapshots)):
            delta_inv = safe_float(snapshots[idx]["invested"]) - safe_float(
                snapshots[idx - 1]["invested"]
            )
            if abs(delta_inv) >= 0.01:
                snap_flows.append((snapshots[idx]["parsed_date"], -delta_inv))
        if snap_flows:
            terminal_val = (
                total_current_value
                if total_current_value > 0.0
                else safe_float(snapshots[-1]["total"])
            )
            xirr_value = calculate_portfolio_xirr(
                snap_flows,
                snapshots[-1]["parsed_date"],
                terminal_val,
            )
            if xirr_value is not None:
                xirr_source = "snapshots"

    # 4. Compute TWRR, CAGR, Max Drawdown, Sharpe, Sortino, Calmar, VaR, CVaR honestly.
    has_history = len(snapshots) >= 2
    has_price_variation = any(abs(r) > 1e-6 for r in sub_returns_pct)
    span_days = (
        (snapshots[-1]["parsed_date"] - snapshots[0]["parsed_date"]).days
        if has_history
        else 0
    )
    span_years = span_days / 365.0 if span_days > 0 else 0.0

    twrr_pct: float | None = twrr(sub_returns_pct) if has_history else None
    cagr_pct: float | None = (
        cagr(100.0, series[-1]["portfolio_index"], span_years)
        if has_history and span_days >= 30
        else None
    )
    twr_indices = [float(item["portfolio_index"]) for item in series]
    max_dd_pct, dd_peak_idx, dd_trough_idx = (
        max_drawdown(twr_indices) if has_history else (0.0, 0, 0)
    )
    current_drawdown_pct = abs(float(series[-1]["drawdown_pct"])) if series else 0.0

    avg_step_days = (
        sum(interval_days) / len(interval_days) if interval_days else 30.0
    )
    periods_per_year = max(1, min(365, int(round(365.0 / max(1.0, avg_step_days)))))

    sharpe_val: float | None = None
    sortino_val: float | None = None
    calmar_val: float | None = None
    var_95_val: float | None = None
    cvar_95_val: float | None = None

    if len(sub_returns_pct) >= 2 and has_price_variation:
        sharpe_val = round(
            sharpe_ratio(
                sub_returns_pct,
                risk_free_rate_annual_pct=risk_free_rate_annual_pct,
                periods_per_year=periods_per_year,
            ),
            2,
        )
        sortino_val = round(
            sortino_ratio(
                sub_returns_pct,
                risk_free_rate_annual_pct=risk_free_rate_annual_pct,
                periods_per_year=periods_per_year,
            ),
            2,
        )
        if cagr_pct is not None:
            calmar_val = round(calmar_ratio(cagr_pct, max_dd_pct), 2)
    if len(sub_returns_pct) >= 4 and has_price_variation:
        var_95_val = cornish_fisher_var(sub_returns_pct, confidence=0.95)
        cvar_95_val = expected_shortfall_cvar(sub_returns_pct, confidence=0.95)

    benchmark_status = ""
    complete_benchmark = True
    status_reference_label = benchmark_label
    if historical_benchmark is not None:
        benchmark_label = f"Histórico · {historical_benchmark.name}"
        status_reference_label = "histórico CSV"
        distinct_quotes = {quote[0] for quote in historical_points if quote is not None}
        covered = sum(quote is not None for quote in historical_points)
        prior_matches = sum(
            quote is not None and quote[0] < snap["parsed_date"]
            for snap, quote in zip(snapshots, historical_points)
        )
        complete_benchmark = covered == len(series) and len(distinct_quotes) >= 2
        benchmark_status = f"Histórico em EUR · índice de preços · {covered}/{len(series)} datas cobertas."
        if prior_matches:
            benchmark_status += f" Em {prior_matches} datas foi usada a observação anterior (até 4 dias)."
        if not initial_quote and snapshots:
            benchmark_status += " Falta a observação inicial para a base 100."
        if not complete_benchmark:
            benchmark_status += " Rentabilidade comparada e diferença indisponíveis."
    benchmark_return_pct = (
        series[-1]["benchmark_index"] - 100.0
        if len(series) >= 2 and complete_benchmark
        else None
    )
    alpha_vs_benchmark_pp = (
        round(twrr_pct - benchmark_return_pct, 2)
        if twrr_pct is not None and benchmark_return_pct is not None
        else None
    )

    if not has_history:
        status_note = (
            "São necessários pelo menos 2 registos históricos da carteira para calcular "
            "TWR, Drawdown e rácios ajustados ao risco."
        )
    elif not has_price_variation:
        status_note = (
            f"Existem {len(snapshots)} snapshots, mas o valor de mercado não variou entre datas. "
            "Atualiza periodicamente o valor dos ativos para ativar Sharpe, Sortino, VaR e Drawdown reais."
        )
    elif len(sub_returns_pct) < 4:
        status_note = (
            f"Histórico com {len(snapshots)} pontos ({span_days} dias). "
            "VaR e CVaR (95%) ficam disponíveis a partir de 5 snapshots com variação."
        )
    else:
        status_note = (
            f"Base real: {len(snapshots)} snapshots ({span_days} dias, ~{periods_per_year} períodos/ano) · "
            f"taxa sem risco {decimal_comma(risk_free_rate_annual_pct)}% · benchmark {status_reference_label}."
        )

    return {
        "xirr_pct": round(xirr_value, 2) if xirr_value is not None else None,
        "xirr_source": xirr_source,
        "twrr_pct": round(twrr_pct, 2) if twrr_pct is not None else None,
        "cagr_pct": round(cagr_pct, 2) if cagr_pct is not None else None,
        "net_return_pct": attribution.get("net_return_pct"),
        "sharpe_ratio": sharpe_val,
        "sortino_ratio": sortino_val,
        "calmar_ratio": calmar_val,
        "max_drawdown_pct": round(max_dd_pct, 2),
        "current_drawdown_pct": round(current_drawdown_pct, 2),
        "drawdown_peak_date": series[dd_peak_idx]["date"] if series else "",
        "drawdown_trough_date": series[dd_trough_idx]["date"] if series else "",
        "var_95_pct": var_95_val,
        "cvar_95_pct": cvar_95_val,
        "benchmark_label": benchmark_label,
        "benchmark_kind": "historical" if historical_benchmark is not None else "simulated",
        "benchmark_source": historical_benchmark.source if historical_benchmark is not None else "",
        "benchmark_status": benchmark_status,
        "benchmark_annual_pct": safe_float(benchmark_annual_pct, 7.0) if historical_benchmark is None else None,
        "benchmark_return_pct": (
            round(benchmark_return_pct, 2) if benchmark_return_pct is not None else None
        ),
        "inflation_annual_pct": safe_float(inflation_annual_pct, 2.5),
        "alpha_vs_benchmark_pp": alpha_vs_benchmark_pp,
        "periods_per_year": periods_per_year,
        "snapshot_count": len(snapshots),
        "span_days": span_days,
        "has_history": has_history,
        "has_price_variation": has_price_variation,
        "status_note": status_note,
        "series": series,
    }


__all__ = [
    "HistoricalBenchmark",
    "build_portfolio_quant_metrics",
    "calculate_holding_xirr",
    "calculate_portfolio_xirr",
    "load_historical_benchmark_csv",
    "portfolio_performance_attribution",
]

"""End-to-end verification tests for v5.0 Phase 2 (Quant Portfolio, FIRE Lab & Crisis Backtester)."""

from __future__ import annotations

import os
from datetime import date, timedelta

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QPointF
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QApplication

from motores_matematicos_simulacao import (
    HISTORICAL_CRISES,
    run_timing_backtest_with_series,
)
from services.finance_math import effective_annual_to_periodic_rate
from services.financial_intelligence import monte_carlo_projection
from services.fire import FirePlanningEngine
from services.investment_performance import build_portfolio_quant_metrics
from ui.components.charts import (
    BenchmarkDrawdownChart,
    CompoundInterestChart,
    CrisisBacktestChart,
    FireTrajectoryChart,
    HistoricalNetWorthChart,
    MonteCarloChart,
    SwrSensitivityHeatmapChart,
)
from ui.core.theme import Theme


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def _paint_chart(chart, width: int = 860, height: int = 380) -> None:
    chart.resize(width, height)
    img = QImage(width, height, QImage.Format_ARGB32)
    img.fill(0)
    painter = QPainter(img)
    try:
        chart.render_chart(painter)
    finally:
        painter.end()
    assert not getattr(chart, "_paint_error", "")


def test_monte_carlo_emits_true_p25_and_p75_ordered():
    res = monte_carlo_projection(
        contribution=300.0,
        annual_return_pct=7.0,
        annual_volatility_pct=15.0,
        years=10,
        simulations=500,
        target=80_000.0,
        seed=42,
    )
    rows = res["rows"]
    assert len(rows) == 10
    for row in rows:
        for key in ("p25", "p75", "p25_real", "p75_real", "p25_nominal", "p75_nominal"):
            assert key in row
        assert row["p10"] <= row["p25"] <= row["p50"] <= row["p75"] <= row["p90"]
        assert row["p10_nominal"] <= row["p25_nominal"] <= row["p50_nominal"] <= row["p75_nominal"] <= row["p90_nominal"]


def test_quant_metrics_engine_real_volatility_and_flat_honesty():
    today = date(2026, 11, 28)
    holdings = [
        {
            "id": 1,
            "name": "ETF Mundial",
            "asset_class": "ETF",
            "value": 12_400.0,
            "cost_basis": 10_000.0,
            "cost_basis_known": 1,
            "fees": 25.0,
            "currency": "EUR",
            "exchange_rate": 1.0,
            "acquisition_date": (today - timedelta(days=365)).isoformat(),
        }
    ]
    # Varying monthly snapshots over 8 months including a genuine drawdown
    evol = [
        {"date": "2026-03-01", "invested": 10_000.0, "total": 10_000.0},
        {"date": "2026-04-01", "invested": 10_000.0, "total": 10_650.0},
        {"date": "2026-05-01", "invested": 10_000.0, "total": 9_720.0},
        {"date": "2026-06-01", "invested": 10_000.0, "total": 10_300.0},
        {"date": "2026-07-01", "invested": 10_000.0, "total": 11_100.0},
        {"date": "2026-08-01", "invested": 10_000.0, "total": 10_550.0},
        {"date": "2026-09-01", "invested": 10_000.0, "total": 11_800.0},
        {"date": "2026-11-28", "invested": 10_000.0, "total": 12_400.0},
    ]
    q = build_portfolio_quant_metrics(holdings, evol, as_of=today)
    assert q["has_history"] is True
    assert q["has_price_variation"] is True
    assert q["xirr_pct"] is not None and q["xirr_pct"] > 15.0
    assert q["twrr_pct"] is not None and abs(q["twrr_pct"] - 24.0) < 0.5
    assert q["cagr_pct"] is not None
    assert q["sharpe_ratio"] is not None
    assert q["sortino_ratio"] is not None
    assert q["calmar_ratio"] is not None
    assert q["max_drawdown_pct"] > 8.0
    assert q["var_95_pct"] is not None and q["var_95_pct"] > 0.0
    assert q["cvar_95_pct"] is not None and q["cvar_95_pct"] >= 0.0
    assert len(q["series"]) == len(evol)
    assert q["series"][0]["portfolio_index"] == 100.0
    assert any(pt["drawdown_pct"] < -5.0 for pt in q["series"])

    # Flat snapshots must honestly return None for Sharpe/Sortino/VaR/CVaR (never 99.99)
    flat_evol = [
        {"date": "2026-07-01", "invested": 10_000.0, "total": 11_000.0},
        {"date": "2026-08-01", "invested": 10_000.0, "total": 11_000.0},
        {"date": "2026-09-01", "invested": 10_000.0, "total": 11_000.0},
        {"date": "2026-10-01", "invested": 10_000.0, "total": 11_000.0},
        {"date": "2026-11-01", "invested": 10_000.0, "total": 11_000.0},
    ]
    flat_q = build_portfolio_quant_metrics(holdings, flat_evol, as_of=today)
    assert flat_q["has_price_variation"] is False
    assert flat_q["sharpe_ratio"] is None
    assert flat_q["sortino_ratio"] is None
    assert flat_q["var_95_pct"] is None
    assert flat_q["cvar_95_pct"] is None


def test_all_new_phase2_charts_render_cleanly_dark_light_and_privacy(qapp):
    for dark in (False, True):
        for privacy in (False, True):
            theme = Theme(dark=dark, privacy=privacy)
            tp = lambda t=theme: t  # noqa: E731

            # 1. HistoricalNetWorthChart
            nw_chart = HistoricalNetWorthChart(tp)
            nw_chart.set_data(
                {
                    "rows": [
                        {"date": "2026-01-01", "liquid_assets": 5000, "investment_assets": 20000, "goal_assets": 1000, "total_assets": 25000, "total_liabilities": 2000, "net_worth": 23000},
                        {"date": "2026-06-01", "liquid_assets": 6500, "investment_assets": 26000, "goal_assets": 1500, "total_assets": 32500, "total_liabilities": 1500, "net_worth": 31000},
                        {"date": "2026-11-01", "liquid_assets": 7000, "investment_assets": 31000, "goal_assets": 2000, "total_assets": 38000, "total_liabilities": 1000, "net_worth": 37000},
                    ]
                }
            )
            nw_chart.hover_index = 1
            _paint_chart(nw_chart)

            # 2. BenchmarkDrawdownChart
            bd_chart = BenchmarkDrawdownChart(tp)
            bd_chart.set_data(
                {
                    "benchmark_label": "MSCI World (7,0%/ano)",
                    "twrr_pct": 14.5,
                    "max_drawdown_pct": 9.2,
                    "has_price_variation": True,
                    "series": [
                        {"date": "2026-01-01", "portfolio_index": 100.0, "benchmark_index": 100.0, "inflation_index": 100.0, "drawdown_pct": 0.0, "total": 10000.0},
                        {"date": "2026-04-01", "portfolio_index": 108.0, "benchmark_index": 101.7, "inflation_index": 100.6, "drawdown_pct": 0.0, "total": 10800.0},
                        {"date": "2026-07-01", "portfolio_index": 98.1, "benchmark_index": 103.5, "inflation_index": 101.2, "drawdown_pct": -9.2, "total": 9810.0},
                        {"date": "2026-11-01", "portfolio_index": 114.5, "benchmark_index": 105.8, "inflation_index": 102.0, "drawdown_pct": 0.0, "total": 11450.0},
                    ],
                }
            )
            bd_chart.hover_index = 2
            _paint_chart(bd_chart)

            # 3. FireTrajectoryChart + SwrSensitivityHeatmapChart
            gk_hist = FirePlanningEngine.simulate_guyton_klinger_drawdown(
                initial_capital=450_000.0,
                initial_annual_withdrawal=18_000.0,
                annual_returns=[6.5] * 30,
                annual_inflation_rates=[2.0] * 30,
            )
            srr_batch = FirePlanningEngine.simulate_sequence_of_returns_batch(
                initial_capital=450_000.0,
                initial_annual_withdrawal=18_000.0,
                duration_years=30,
                average_real_return_pct=4.5,
            )
            fire_chart = FireTrajectoryChart(tp)
            fire_chart.set_data(
                srr_batch=srr_batch,
                gk_history=gk_hist,
                initial_capital=450_000.0,
            )
            fire_chart.hover_year = 10
            _paint_chart(fire_chart)

            grid = FirePlanningEngine.simulate_guyton_klinger_sensitivity_grid(
                initial_capital=450_000.0,
                initial_annual_withdrawal=18_000.0,
                annual_returns=[6.5] * 30,
                annual_inflation_rates=[2.0] * 30,
            )
            hm_chart = SwrSensitivityHeatmapChart(tp)
            hm_chart.set_data(grid, initial_capital=450_000.0, selected_swr=4.0)
            hm_chart.hover_cell = (2, 4)
            _paint_chart(hm_chart)

            # 4. CrisisBacktestChart
            bt = run_timing_backtest_with_series(HISTORICAL_CRISES[1], 50_000.0, 500.0)
            crisis_chart = CrisisBacktestChart(tp)
            crisis_chart.set_data(bt)
            crisis_chart.hover_month = 17
            _paint_chart(crisis_chart)

            # 5. CompoundInterestChart
            comp_chart = CompoundInterestChart(tp)
            comp_chart.set_data(
                [
                    {"year": float(y), "invested": 1000 + y * 1200, "nominal": 1000 + y * 1500, "net_after_tax": 1000 + y * 1416, "real_after_tax": 1000 + y * 1300}
                    for y in range(11)
                ],
                apply_irs=True,
            )
            comp_chart.hover_index = 5
            _paint_chart(comp_chart)

            # 6. MonteCarloChart with real p25/p75
            mc_chart = MonteCarloChart(tp)
            mc_chart.set_data(
                monte_carlo_projection(250.0, 6.0, 12.0, 5, simulations=200, seed=7)
            )
            mc_chart.hover_index = 2
            _paint_chart(mc_chart)
            assert QPointF(0, 0) is not None


def test_phase2_ui_pages_integration(qapp, tmp_path, monkeypatch):
    import database.repo.base as repo_base
    import services.documents as doc_mod
    import utils.app_logging as app_log

    monkeypatch.setattr(repo_base, "db_path", lambda: tmp_path / "phase2.sqlite3")
    monkeypatch.setattr(doc_mod, "attachments_dir", lambda: tmp_path / "anexos")
    monkeypatch.setattr(app_log, "configure_logging", lambda *_a, **_k: None)

    from main import LiquidFinanceApp

    win = LiquidFinanceApp()
    win.repo.set_setting("backup_on_close", "0")
    win.backup_service.run_backup_on_close = lambda silent=True: None
    win.auto_backup_timer.stop()
    try:
        # 1. PortfolioPage: Quant cockpit, 1-50y projection horizon, net_ret fix
        win.goto("carteira")
        portfolio = win.pages["carteira"]
        assert hasattr(portfolio, "quant_cockpit_card")
        assert hasattr(portfolio, "benchmark_drawdown_chart")
        assert hasattr(portfolio, "historical_net_worth_chart")
        assert portfolio.quant_metrics_grid.count() == 4
        # Default horizon is 5y, unlockable up to 50y
        assert portfolio.projection_years.currentData() == 5
        idx_30 = portfolio.projection_years.findData(30)
        assert idx_30 >= 0
        portfolio.projection_years.setCurrentIndex(idx_30)
        assert len(portfolio.projection_chart.rows) == 30
        idx_50 = portfolio.projection_years.findData(50)
        assert idx_50 >= 0
        portfolio.projection_years.setCurrentIndex(idx_50)
        assert len(portfolio.projection_chart.rows) == 50

        # Net return passed to InvestmentEvolutionChart (not gross return)
        win.repo.add_holding(
            name="ETF Teste",
            asset_class="ETF",
            account="Corretora",
            value=11_000.0,
            cost_basis=10_000.0,
            fees=500.0,
            cost_basis_known=True,
        )
        portfolio.refresh()
        expected_net = portfolio._portfolio_performance["net_return_pct"]
        expected_gross = portfolio._portfolio_performance["gross_return_pct"]
        assert expected_net is not None and expected_gross is not None
        assert expected_net < expected_gross
        assert abs(portfolio.investment_evolution.portfolio_return_pct - expected_net) < 1e-6

        # 2. HabitSimulationsPage: 5 FIRE milestones (incl. Barista FIRE), charts & Crisis Backtester
        win.goto("simulacoes")
        sims = win.pages["simulacoes"]
        sims._set_internal_view("fire")
        assert sims.fire_milestones_grid.count() == 5
        milestone_titles = [
            sims.fire_milestones_grid.itemAt(i).widget().title_label.text()
            for i in range(sims.fire_milestones_grid.count())
        ]
        assert any("trabalho parcial" in t for t in milestone_titles)
        assert len(sims.fire_trajectory_chart.series) == 5
        assert len(sims.swr_heatmap_chart.swr_rows) == 6

        sims._set_internal_view("crisis")
        assert not sims.crisis_card.isHidden()
        assert sims.crisis_table.rowCount() == 4
        assert len(sims.crisis_backtest_chart.series) == 4
        assert "Reserva (25% do capital)" in sims.crisis_ladder_label.text()

        # 3. CompoundInterestPage 2.0: effective rate + IRS 28% + real purchasing power + chart
        win.goto("juros")
        juros = win.pages["juros"]
        juros.initial.setValue(10_000.0)
        juros.monthly.setValue(0.0)
        juros.rate.setValue(6.0)
        juros.years.setValue(1.0)
        juros.inflation.setValue(2.0)
        juros.apply_irs.setChecked(False)
        juros.calculate()
        # With effective_annual_to_periodic_rate(6%, 12), 10000 after 1y == 10600.00 (not 10616.78!)
        expected_1y = 10_000.0 * (1.0 + effective_annual_to_periodic_rate(6.0, 12)) ** 12
        assert abs(juros.compound_chart.rows[-1]["nominal"] - expected_1y) < 0.05
        assert abs(juros.compound_chart.rows[-1]["nominal"] - 10_600.0) < 0.05

        juros.apply_irs.setChecked(True)
        juros.calculate()
        # Post-IRS 28% on 600 gain => 10600 - 168 = 10432
        assert abs(juros.compound_chart.rows[-1]["net_after_tax"] - 10_432.0) < 0.05
        assert juros.compound_chart.rows[-1]["real_after_tax"] < juros.compound_chart.rows[-1]["net_after_tax"]
    finally:
        if "carteira" in win.pages:
            win.pages["carteira"]._monte_carlo_timer.stop()
        if "dashboard" in win.pages:
            win.pages["dashboard"].shutdown_workers()
        win.background_task_registry.begin_shutdown()
        win.background_task_registry.wait_for_idle(timeout_ms=5000)
        win.close()
        qapp.processEvents()
        from PySide6.QtCore import QCoreApplication, QEvent

        for _ in range(3):
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            qapp.processEvents()
        win.repo.db.conn.close()

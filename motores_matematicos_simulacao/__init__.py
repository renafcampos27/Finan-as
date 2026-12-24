"""Quantitative simulation engines: historical crisis backtester and drawdown ladder."""

from __future__ import annotations

from .crisis_backtester_and_architecture_engine import (
    BacktestResult,
    CrisisScenario,
    HISTORICAL_CRISES,
    generate_market_path,
    run_crisis_backtest,
    run_timing_backtest,
    run_timing_backtest_with_series,
)
from .portfolio_stress_and_tax_optimizer import (
    CrisisAlphaDeployer,
    CrisisDeploymentOrder,
    CrisisDrawdownManager,
    DrawdownTrancheOrder,
    MacroCycleEngine,
    MacroValuationSnapshot,
)

__all__ = [
    "BacktestResult",
    "CrisisAlphaDeployer",
    "CrisisDeploymentOrder",
    "CrisisDrawdownManager",
    "CrisisScenario",
    "DrawdownTrancheOrder",
    "HISTORICAL_CRISES",
    "MacroCycleEngine",
    "MacroValuationSnapshot",
    "generate_market_path",
    "run_crisis_backtest",
    "run_timing_backtest",
    "run_timing_backtest_with_series",
]

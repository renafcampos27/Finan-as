"""Lazy PEP 562 public exports for custom QPainter charts.

Deferring chart-module imports avoids compiling/importing all 23 chart modules
before the main window or PIN screen appears, while preserving 100% of existing
public import paths and ``__all__``.
"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .advanced import MonteCarloChart, NetWorthChart, PeriodComparisonChart
    from .balance import BalanceChart
    from .bar import BarChart, MonthlyEvolutionChart, StackedExpenseChart
    from .base import Background, StableChart
    from .bubble import BubbleChart
    from .budget import BudgetForecastChart
    from .cashflow import CashflowTimelineChart
    from .commitments import FixedCommitmentsChart
    from .diagnostics import (
        CategoryForecastAccuracyChart,
        ForecastAccuracyChart,
        ForecastErrorCausesChart,
        MerchantParetoChart,
        SpendingSeasonalityChart,
    )
    from .donut import DonutChart
    from .financial_health import (
        ResilienceScenarioChart,
        ScoreBreakdownChart,
        ScoreTrendChart,
    )
    from .financial_pulse import CumulativeCashflowChart, SavingsEfficiencyChart
    from .fire_lab import (
        CompoundInterestChart,
        CrisisBacktestChart,
        FireTrajectoryChart,
        SwrSensitivityHeatmapChart,
    )
    from .fiscal_debt import DebtPayoffChart, EfaturaProgressChart
    from .habit_plan import HabitPlanTrackingChart
    from .habit_simulation import HabitImpactChart
    from .heatmap import HeatmapChart
    from .investment import (
        InvestmentEvolutionChart,
        InvestmentProjectionChart,
        PortfolioContributionChart,
    )
    from .operational import (
        BudgetVarianceHeatmapChart,
        CashRunwayProbabilityChart,
        DataQualityTrendChart,
        RecurringCommitmentsTimelineChart,
    )
    from .radar import RadarChart
    from .quant_portfolio import BenchmarkDrawdownChart, HistoricalNetWorthChart
    from .sankey import SankeyChart
    from .score import ScoreGauge
    from .treemap import TreemapChart
    from .waterfall import CashFlowWaterfallChart
    from .wealth_bridge import NetWorthBridgeChart

_LAZY_EXPORTS: dict[str, tuple[str, str]] = {
    "Background": (".base", "Background"),
    "StableChart": (".base", "StableChart"),
    "BalanceChart": (".balance", "BalanceChart"),
    "MonteCarloChart": (".advanced", "MonteCarloChart"),
    "NetWorthChart": (".advanced", "NetWorthChart"),
    "PeriodComparisonChart": (".advanced", "PeriodComparisonChart"),
    "BarChart": (".bar", "BarChart"),
    "MonthlyEvolutionChart": (".bar", "MonthlyEvolutionChart"),
    "StackedExpenseChart": (".bar", "StackedExpenseChart"),
    "StackedBarChart": (".bar", "StackedExpenseChart"),
    "BudgetForecastChart": (".budget", "BudgetForecastChart"),
    "BubbleChart": (".bubble", "BubbleChart"),
    "CashflowTimelineChart": (".cashflow", "CashflowTimelineChart"),
    "FixedCommitmentsChart": (".commitments", "FixedCommitmentsChart"),
    "DonutChart": (".donut", "DonutChart"),
    "CategoryForecastAccuracyChart": (".diagnostics", "CategoryForecastAccuracyChart"),
    "ForecastAccuracyChart": (".diagnostics", "ForecastAccuracyChart"),
    "ForecastErrorCausesChart": (".diagnostics", "ForecastErrorCausesChart"),
    "MerchantParetoChart": (".diagnostics", "MerchantParetoChart"),
    "SpendingSeasonalityChart": (".diagnostics", "SpendingSeasonalityChart"),
    "HeatmapChart": (".heatmap", "HeatmapChart"),
    "HabitImpactChart": (".habit_simulation", "HabitImpactChart"),
    "HabitPlanTrackingChart": (".habit_plan", "HabitPlanTrackingChart"),
    "ResilienceScenarioChart": (".financial_health", "ResilienceScenarioChart"),
    "ScoreBreakdownChart": (".financial_health", "ScoreBreakdownChart"),
    "ScoreTrendChart": (".financial_health", "ScoreTrendChart"),
    "CumulativeCashflowChart": (".financial_pulse", "CumulativeCashflowChart"),
    "SavingsEfficiencyChart": (".financial_pulse", "SavingsEfficiencyChart"),
    "InvestmentEvolutionChart": (".investment", "InvestmentEvolutionChart"),
    "InvestmentProjectionChart": (".investment", "InvestmentProjectionChart"),
    "PortfolioContributionChart": (".investment", "PortfolioContributionChart"),
    "BenchmarkDrawdownChart": (".quant_portfolio", "BenchmarkDrawdownChart"),
    "HistoricalNetWorthChart": (".quant_portfolio", "HistoricalNetWorthChart"),
    "CompoundInterestChart": (".fire_lab", "CompoundInterestChart"),
    "CrisisBacktestChart": (".fire_lab", "CrisisBacktestChart"),
    "FireTrajectoryChart": (".fire_lab", "FireTrajectoryChart"),
    "SwrSensitivityHeatmapChart": (".fire_lab", "SwrSensitivityHeatmapChart"),
    "DebtPayoffChart": (".fiscal_debt", "DebtPayoffChart"),
    "EfaturaProgressChart": (".fiscal_debt", "EfaturaProgressChart"),
    "RadarChart": (".radar", "RadarChart"),
    "SankeyChart": (".sankey", "SankeyChart"),
    "ScoreGauge": (".score", "ScoreGauge"),
    "TreemapChart": (".treemap", "TreemapChart"),
    "CashFlowWaterfallChart": (".waterfall", "CashFlowWaterfallChart"),
    "NetWorthBridgeChart": (".wealth_bridge", "NetWorthBridgeChart"),
    "BudgetVarianceHeatmapChart": (".operational", "BudgetVarianceHeatmapChart"),
    "CashRunwayProbabilityChart": (".operational", "CashRunwayProbabilityChart"),
    "DataQualityTrendChart": (".operational", "DataQualityTrendChart"),
    "RecurringCommitmentsTimelineChart": (
        ".operational",
        "RecurringCommitmentsTimelineChart",
    ),
}

__all__ = [
    "Background",
    "StableChart",
    "BudgetForecastChart",
    "CashflowTimelineChart",
    "FixedCommitmentsChart",
    "BalanceChart",
    "MonteCarloChart",
    "NetWorthChart",
    "PeriodComparisonChart",
    "BarChart",
    "MonthlyEvolutionChart",
    "StackedExpenseChart",
    "BubbleChart",
    "DonutChart",
    "CategoryForecastAccuracyChart",
    "ForecastAccuracyChart",
    "ForecastErrorCausesChart",
    "MerchantParetoChart",
    "SpendingSeasonalityChart",
    "HeatmapChart",
    "HabitImpactChart",
    "HabitPlanTrackingChart",
    "ResilienceScenarioChart",
    "ScoreBreakdownChart",
    "ScoreTrendChart",
    "CumulativeCashflowChart",
    "SavingsEfficiencyChart",
    "InvestmentEvolutionChart",
    "InvestmentProjectionChart",
    "PortfolioContributionChart",
    "BenchmarkDrawdownChart",
    "HistoricalNetWorthChart",
    "CompoundInterestChart",
    "CrisisBacktestChart",
    "FireTrajectoryChart",
    "SwrSensitivityHeatmapChart",
    "DebtPayoffChart",
    "EfaturaProgressChart",
    "RadarChart",
    "SankeyChart",
    "ScoreGauge",
    "TreemapChart",
    "CashFlowWaterfallChart",
    "NetWorthBridgeChart",
    "BudgetVarianceHeatmapChart",
    "CashRunwayProbabilityChart",
    "DataQualityTrendChart",
    "RecurringCommitmentsTimelineChart",
]


def __getattr__(name: str) -> Any:
    target = _LAZY_EXPORTS.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module_name, attr_name = target
    value = getattr(import_module(module_name, __name__), attr_name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))

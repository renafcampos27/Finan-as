"""Lazy PEP 562 public exports for reusable UI components.

Keeps ``from ui.components import Background`` fast at startup instead of
eagerly importing all 34+ chart widgets and secondary dialog components.
"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .bill_calendar import BillCalendarWidget
    from .buttons import ChipButton
    from .cards import (
        Background,
        CompactMetricRow,
        EmptyStateWidget,
        CardNote,
        GlassCard,
        MetricCard,
        SubtleSectionPanel,
    )
    from .chart_details import ChartDetailDialog
    from .charts import (
        BalanceChart,
        BarChart,
        BenchmarkDrawdownChart,
        BudgetForecastChart,
        BudgetVarianceHeatmapChart,
        CashFlowWaterfallChart,
        CashRunwayProbabilityChart,
        CashflowTimelineChart,
        CategoryForecastAccuracyChart,
        CompoundInterestChart,
        CrisisBacktestChart,
        CumulativeCashflowChart,
        DataQualityTrendChart,
        DebtPayoffChart,
        DonutChart,
        EfaturaProgressChart,
        FireTrajectoryChart,
        FixedCommitmentsChart,
        ForecastAccuracyChart,
        ForecastErrorCausesChart,
        HabitImpactChart,
        HabitPlanTrackingChart,
        HistoricalNetWorthChart,
        InvestmentEvolutionChart,
        InvestmentProjectionChart,
        MerchantParetoChart,
        MonteCarloChart,
        MonthlyEvolutionChart,
        NetWorthBridgeChart,
        NetWorthChart,
        PeriodComparisonChart,
        PortfolioContributionChart,
        RecurringCommitmentsTimelineChart,
        ResilienceScenarioChart,
        SavingsEfficiencyChart,
        ScoreBreakdownChart,
        ScoreGauge,
        ScoreTrendChart,
        SpendingSeasonalityChart,
        StableChart,
        StackedExpenseChart,
        SwrSensitivityHeatmapChart,
    )
    from .decision_briefing import DecisionBriefingCard, DecisionPriorityRow
    from .expense_work_time import ExpenseWorkTimeCard
    from .habit_audit import HabitAuditDialog
    from .habit_plans import HabitPlanDialog, HabitPlansCard
    from .progress import CompactProgressPill, ProgressPill

_LAZY_EXPORTS: dict[str, tuple[str, str]] = {
    "BillCalendarWidget": (".bill_calendar", "BillCalendarWidget"),
    "ChipButton": (".buttons", "ChipButton"),
    "Background": (".cards", "Background"),
    "CompactMetricRow": (".cards", "CompactMetricRow"),
    "EmptyStateWidget": (".cards", "EmptyStateWidget"),
    "CardNote": (".cards", "CardNote"),
    "GlassCard": (".cards", "GlassCard"),
    "MetricCard": (".cards", "MetricCard"),
    "SubtleSectionPanel": (".cards", "SubtleSectionPanel"),
    "ChartDetailDialog": (".chart_details", "ChartDetailDialog"),
    "CompactProgressPill": (".progress", "CompactProgressPill"),
    "ProgressPill": (".progress", "ProgressPill"),
    "HabitAuditDialog": (".habit_audit", "HabitAuditDialog"),
    "HabitPlanDialog": (".habit_plans", "HabitPlanDialog"),
    "HabitPlansCard": (".habit_plans", "HabitPlansCard"),
    "ExpenseWorkTimeCard": (".expense_work_time", "ExpenseWorkTimeCard"),
    "DecisionBriefingCard": (".decision_briefing", "DecisionBriefingCard"),
    "DecisionPriorityRow": (".decision_briefing", "DecisionPriorityRow"),
    "BalanceChart": (".charts.balance", "BalanceChart"),
    "BarChart": (".charts.bar", "BarChart"),
    "MonthlyEvolutionChart": (".charts.bar", "MonthlyEvolutionChart"),
    "StackedExpenseChart": (".charts.bar", "StackedExpenseChart"),
    "StableChart": (".charts.base", "StableChart"),
    "BudgetForecastChart": (".charts.budget", "BudgetForecastChart"),
    "CashflowTimelineChart": (".charts.cashflow", "CashflowTimelineChart"),
    "FixedCommitmentsChart": (".charts.commitments", "FixedCommitmentsChart"),
    "DonutChart": (".charts.donut", "DonutChart"),
    "CategoryForecastAccuracyChart": (
        ".charts.diagnostics",
        "CategoryForecastAccuracyChart",
    ),
    "ForecastAccuracyChart": (".charts.diagnostics", "ForecastAccuracyChart"),
    "ForecastErrorCausesChart": (".charts.diagnostics", "ForecastErrorCausesChart"),
    "MerchantParetoChart": (".charts.diagnostics", "MerchantParetoChart"),
    "SpendingSeasonalityChart": (".charts.diagnostics", "SpendingSeasonalityChart"),
    "HabitImpactChart": (".charts.habit_simulation", "HabitImpactChart"),
    "HabitPlanTrackingChart": (".charts.habit_plan", "HabitPlanTrackingChart"),
    "ResilienceScenarioChart": (".charts.financial_health", "ResilienceScenarioChart"),
    "ScoreBreakdownChart": (".charts.financial_health", "ScoreBreakdownChart"),
    "ScoreTrendChart": (".charts.financial_health", "ScoreTrendChart"),
    "CumulativeCashflowChart": (".charts.financial_pulse", "CumulativeCashflowChart"),
    "SavingsEfficiencyChart": (".charts.financial_pulse", "SavingsEfficiencyChart"),
    "InvestmentEvolutionChart": (".charts.investment", "InvestmentEvolutionChart"),
    "InvestmentProjectionChart": (".charts.investment", "InvestmentProjectionChart"),
    "PortfolioContributionChart": (".charts.investment", "PortfolioContributionChart"),
    "BenchmarkDrawdownChart": (".charts.quant_portfolio", "BenchmarkDrawdownChart"),
    "HistoricalNetWorthChart": (".charts.quant_portfolio", "HistoricalNetWorthChart"),
    "CompoundInterestChart": (".charts.fire_lab", "CompoundInterestChart"),
    "CrisisBacktestChart": (".charts.fire_lab", "CrisisBacktestChart"),
    "FireTrajectoryChart": (".charts.fire_lab", "FireTrajectoryChart"),
    "SwrSensitivityHeatmapChart": (".charts.fire_lab", "SwrSensitivityHeatmapChart"),
    "DebtPayoffChart": (".charts.fiscal_debt", "DebtPayoffChart"),
    "EfaturaProgressChart": (".charts.fiscal_debt", "EfaturaProgressChart"),
    "MonteCarloChart": (".charts.advanced", "MonteCarloChart"),
    "NetWorthChart": (".charts.advanced", "NetWorthChart"),
    "PeriodComparisonChart": (".charts.advanced", "PeriodComparisonChart"),
    "ScoreGauge": (".charts.score", "ScoreGauge"),
    "CashFlowWaterfallChart": (".charts.waterfall", "CashFlowWaterfallChart"),
    "NetWorthBridgeChart": (".charts.wealth_bridge", "NetWorthBridgeChart"),
    "BudgetVarianceHeatmapChart": (
        ".charts.operational",
        "BudgetVarianceHeatmapChart",
    ),
    "CashRunwayProbabilityChart": (
        ".charts.operational",
        "CashRunwayProbabilityChart",
    ),
    "DataQualityTrendChart": (".charts.operational", "DataQualityTrendChart"),
    "RecurringCommitmentsTimelineChart": (
        ".charts.operational",
        "RecurringCommitmentsTimelineChart",
    ),
}

__all__ = [
    "Background",
    "CompactMetricRow",
    "EmptyStateWidget",
    "CardNote",
    "GlassCard",
    "MetricCard",
    "SubtleSectionPanel",
    "BillCalendarWidget",
    "ChipButton",
    "ChartDetailDialog",
    "ProgressPill",
    "CompactProgressPill",
    "HabitAuditDialog",
    "HabitPlanDialog",
    "HabitPlansCard",
    "ExpenseWorkTimeCard",
    "DecisionBriefingCard",
    "DecisionPriorityRow",
    "StableChart",
    "BalanceChart",
    "DonutChart",
    "CategoryForecastAccuracyChart",
    "ForecastAccuracyChart",
    "ForecastErrorCausesChart",
    "FixedCommitmentsChart",
    "MerchantParetoChart",
    "SpendingSeasonalityChart",
    "HabitImpactChart",
    "HabitPlanTrackingChart",
    "BarChart",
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
    "MonteCarloChart",
    "NetWorthChart",
    "NetWorthBridgeChart",
    "PeriodComparisonChart",
    "ResilienceScenarioChart",
    "ScoreBreakdownChart",
    "ScoreTrendChart",
    "MonthlyEvolutionChart",
    "StackedExpenseChart",
    "ScoreGauge",
    "BudgetForecastChart",
    "BudgetVarianceHeatmapChart",
    "CashRunwayProbabilityChart",
    "CashflowTimelineChart",
    "CashFlowWaterfallChart",
    "CumulativeCashflowChart",
    "DataQualityTrendChart",
    "SavingsEfficiencyChart",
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

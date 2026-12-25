#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Finanças Pessoais – Liquid Glass
Nova interface PySide6 para a app local de finanças pessoais.
Mantém a base de dados e a app clássica intactas; esta é apenas uma camada visual moderna.
"""

from __future__ import annotations

import json
import sys
from datetime import date, timedelta
from html import escape
from math import fsum
from typing import TYPE_CHECKING, Any, Optional


from utils.qt_runtime import configure_qt_runtime

configure_qt_runtime()

try:
    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtGui import QAction, QColor
    from PySide6.QtWidgets import (
        QAbstractItemView,
        QComboBox,
        QDialog,
        QDoubleSpinBox,
        QFileDialog,
        QGridLayout,
        QHBoxLayout,
        QHeaderView,
        QLabel,
        QMenu,
        QMessageBox,
        QProgressBar,
        QPushButton,
        QSizePolicy,
        QSlider,
        QSpinBox,
        QTableWidget,
        QToolTip,
    )
except (
    Exception
) as exc:  # pragma: no cover - only used when PySide6 is missing on the user's PC.
    print("PySide6 não está instalado. Instala com: pip install PySide6")
    print(exc)
    sys.exit(1)

from ui.workers import AsyncTask
from ui.portfolio_table import HoldingsTable
from ui.table_amounts import table_eur
from ui.company_analysis import CompanyAnalysisSection
from ui.components.section_bar import SectionBar
from ui.components import (
    BenchmarkDrawdownChart,
    DebtPayoffChart,
    DonutChart,
    GlassCard,
    HistoricalNetWorthChart,
    InvestmentEvolutionChart,
    InvestmentProjectionChart,
    MetricCard,
    MonteCarloChart,
    NetWorthBridgeChart,
    NetWorthChart,
    PortfolioContributionChart,
)
from ui.core import BasePage, EuroSpinBox, FlowLayout, ScrollPassthroughSlider
from ui.core.smart_table import SmartTableWidgetItem as QTableWidgetItem
from ui.dialogs import (
    HoldingDialog,
    LiabilityDialog,
    PortugueseTaxDialog,
)
from services.investment_performance import (
    HistoricalBenchmark,
    load_historical_benchmark_csv,
    portfolio_performance_attribution,
)
from services.investment_projection import build_financial_independence_outlook
from services.valuation_provenance import valuation_coverage
from utils.helpers import (
    decimal_comma,
    format_eur_number,
    APP_TITLE,
    BLUE,
    GREEN,
    MINT,
    ORANGE,
    PINK,
    PURPLE,
    RED,
    TEAL,
    YELLOW,
    add_months,
    eur,
    format_period_variation,
    iso,
    percent,
    row_get,
    safe_float,
    table_date,
)
from utils.app_logging import log_exception
from utils.company_identity import is_stock_asset_class

if TYPE_CHECKING:
    from main import LiquidFinanceApp


def _reward_reading(sharpe: float) -> str:
    """The Sharpe ratio in words; 1 is the usual line for a good one."""
    if sharpe >= 1.0:
        return "Compensa bem o risco"
    return "Compensa pouco o risco" if sharpe >= 0 else "Não compensa o risco"


_HISTORICAL_BENCHMARK_SETTING = "portfolio_historical_benchmark"


class PortfolioPage(BasePage):
    def __init__(self, app: "LiquidFinanceApp"):
        super().__init__(
            app,
            "Investimentos",
            "Investimentos registados manualmente, sem sincronização externa",
        )
        top = QHBoxLayout()
        self.add_btn = QPushButton("+ Novo investimento")
        self.add_btn.setObjectName("Primary")
        self.edit_btn = QPushButton("Editar")
        self.close_position_btn = QPushButton("Vender")
        self.close_position_btn.setToolTip("Vender parte ou fechar a posição")
        self.close_position_btn.setObjectName("Secondary")
        self.delete_btn = QPushButton("Eliminar")
        self.delete_btn.setObjectName("Danger")
        self.accounts_btn = QPushButton("🏦 Contas")
        self.accounts_btn.setToolTip("Abrir as contas e os seus saldos")
        self.accounts_btn.setObjectName("Secondary")
        self.tax_btn = QPushButton("🏛️ IRS")
        self.tax_btn.setToolTip("Mais-valias, dividendos e deduções para o IRS")
        self.tax_btn.setObjectName("Secondary")
        top.addStretch()
        top.addWidget(self.accounts_btn)
        top.addWidget(self.tax_btn)
        top.addWidget(self.close_position_btn)
        top.addWidget(self.edit_btn)
        top.addWidget(self.delete_btn)
        top.addWidget(self.add_btn)

        self.summary = QGridLayout()
        self.summary.setSpacing(14)
        self.investment_donut = DonutChart(lambda: self.app.theme)
        self.investment_donut.empty_message = "Sem investimentos registados na carteira"
        self.investment_donut.setMinimumHeight(260)
        self.investment_donut.configure_details(
            self._holding_detail_payload,
            action_label="Selecionar investimento",
            action_handler=self._select_holding_item,
            section_provider=self._company_analysis_section,
        )
        self.table = HoldingsTable(self.app)
        details_action = QAction("Ver detalhe do investimento", self.table)
        details_action.triggered.connect(self._open_selected_holding_detail)
        self.table.addAction(details_action)
        self.table.frozen.addAction(details_action)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.ActionsContextMenu)

        self.chart_card = chart_card = GlassCard(
            "Distribuição dos investimentos", strong=True
        )
        chart_card.v.addWidget(self.investment_donut)
        self.portfolio_concentration = QLabel()
        self.portfolio_concentration.setObjectName("Subtle")
        self.portfolio_concentration.setTextFormat(Qt.TextFormat.PlainText)
        self.portfolio_concentration.setWordWrap(True)
        self.portfolio_concentration.setToolTip(
            "Peso no valor atual em EUR dos investimentos registados. "
            "Registos com o mesmo ticker e bolsa contam em conjunto."
        )
        self.portfolio_concentration.hide()
        chart_card.v.addWidget(self.portfolio_concentration)
        self.valuation_coverage = QLabel()
        self.valuation_coverage.setObjectName("Subtle")
        self.valuation_coverage.setTextFormat(Qt.TextFormat.PlainText)
        self.valuation_coverage.setWordWrap(True)
        self.valuation_coverage.setMinimumWidth(0)
        chart_card.v.addWidget(self.valuation_coverage)
        self.holdings_summary = QLabel()
        self.holdings_summary.setObjectName("Subtle")
        self.holdings_summary.setWordWrap(True)
        self.table_card = table_card = GlassCard(
            "Ativos · resultado líquido", strong=True
        )
        table_card.v.addWidget(self.holdings_summary)
        self.received_dividends = QLabel()
        self.received_dividends.setObjectName("Subtle")
        self.received_dividends.setWordWrap(True)
        dividends_shortcut = QPushButton("Ver no Centro Fiscal")
        dividends_shortcut.setObjectName("Secondary")
        dividends_shortcut.setAccessibleName("Abrir os dividendos no Centro Fiscal")
        dividends_shortcut.clicked.connect(lambda: self.open_tax_dialog(initial_tab=3))
        dividends_row = QHBoxLayout()
        dividends_row.setSpacing(8)
        dividends_row.addWidget(self.received_dividends, 1)
        dividends_row.addWidget(dividends_shortcut)
        table_card.v.addLayout(dividends_row)
        self.compact_holdings = QPushButton()
        self.compact_holdings.setObjectName("Secondary")
        self.compact_holdings.setCheckable(True)
        self.compact_holdings.setChecked(self.table.compact)
        self.compact_holdings.setAccessibleName("Vista compacta dos investimentos")
        self.compact_holdings.setToolTip(
            "Tipo, conta, capital investido, comissões e contribuição"
        )
        self._name_columns_button(self.table.compact)
        self.compact_holdings.toggled.connect(self.table.switch_layout)
        self.compact_holdings.toggled.connect(self._name_columns_button)
        table_card.v.addWidget(self.compact_holdings, 0, Qt.AlignRight)
        table_card.v.addWidget(self.table)
        self.holdings_empty = self.add_empty_state(
            table_card,
            self.table,
            "💼",
            "Ainda não tens investimentos",
            "Junta o primeiro para veres quanto rende.",
            "+ Novo investimento",
            self.add_holding,
        )

        self.portfolio_contribution_chart = PortfolioContributionChart(
            lambda: self.app.theme
        )
        self.portfolio_contribution_chart.configure_details(
            self._portfolio_contribution_detail_payload,
            action_label="Selecionar investimento",
            action_handler=self._select_contribution_holding,
        )
        self.portfolio_contribution_card = GlassCard(
            "🧭 Rentabilidade e contribuição por ativo",
            strong=True,
        )
        self.portfolio_contribution_card.setProperty(
            "pageCardKey",
            "portfolio_contribution",
        )
        self.portfolio_contribution_card.set_note(
            "method",
            "Cada barra mostra quantos pontos percentuais esse ativo acrescenta "
            "ou retira à rentabilidade líquida total. As comissões são deduzidas.",
        )
        self.portfolio_contribution_card.v.addWidget(self.portfolio_contribution_chart)

        self.net_worth_chart = NetWorthChart(lambda: self.app.theme)
        self.net_worth_chart.configure_details(
            self._net_worth_detail_payload,
        )
        self.historical_net_worth_chart = HistoricalNetWorthChart(
            lambda: self.app.theme
        )
        self._net_worth_view_mode = "auto"
        nw_view_row = QHBoxLayout()
        nw_view_row.setContentsMargins(0, 0, 0, 0)
        nw_view_row.setSpacing(6)
        self.nw_history_btn = QPushButton("📈 Evolução histórica")
        self.nw_history_btn.setObjectName("WorkspaceTab")
        self.nw_history_btn.setCheckable(True)
        self.nw_history_btn.setCursor(Qt.PointingHandCursor)
        self.nw_composition_btn = QPushButton("📊 Composição atual")
        self.nw_composition_btn.setObjectName("WorkspaceTab")
        self.nw_composition_btn.setCheckable(True)
        self.nw_composition_btn.setCursor(Qt.PointingHandCursor)
        nw_view_row.addWidget(self.nw_history_btn)
        nw_view_row.addWidget(self.nw_composition_btn)
        nw_view_row.addStretch(1)
        self.net_worth_status = QLabel()
        self.net_worth_status.setWordWrap(True)
        self.net_worth_status.setTextFormat(Qt.RichText)
        self.liability_table = QTableWidget(0, 7)
        self.liability_table.setProperty("columnPersistenceId", "portfolio.liabilities")
        self.liability_table.setHorizontalHeaderLabels(
            [
                "ID",
                "Dívida",
                "Tipo",
                "Entidade",
                "Capital",
                "Juro",
                "Prestação",
            ]
        )
        self.liability_table.setColumnHidden(0, True)
        self.liability_table.horizontalHeader().setSectionResizeMode(
            1, QHeaderView.Stretch
        )
        for column in range(2, 7):
            self.liability_table.horizontalHeader().setSectionResizeMode(
                column, QHeaderView.ResizeToContents
            )
        self.liability_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.liability_table.setAlternatingRowColors(True)
        self.liability_table.verticalHeader().setVisible(False)
        self.liability_table.setMinimumHeight(190)
        liability_actions = QHBoxLayout()
        self.open_debt_optimizer_btn = QPushButton("⚡ Otimizar dívidas && Euribor →")
        self.open_debt_optimizer_btn.setObjectName("Secondary")
        self.add_liability_btn = QPushButton("+ Nova dívida")
        self.add_liability_btn.setObjectName("CardAction")
        self.edit_liability_btn = QPushButton("Editar dívida")
        self.delete_liability_btn = QPushButton("Eliminar dívida")
        liability_actions.addWidget(self.open_debt_optimizer_btn)
        liability_actions.addStretch(1)
        liability_actions.addWidget(self.edit_liability_btn)
        liability_actions.addWidget(self.delete_liability_btn)
        liability_actions.addWidget(self.add_liability_btn)
        self.net_worth_card = GlassCard(
            "💎 Património completo · evolução, ativos e passivos", strong=True
        )
        self.net_worth_card.v.addWidget(self.net_worth_status)
        self.net_worth_card.v.addLayout(nw_view_row)
        self.net_worth_card.v.addWidget(self.historical_net_worth_chart)
        self.net_worth_card.v.addWidget(self.net_worth_chart)
        self.net_worth_card.v.addLayout(liability_actions)
        self.net_worth_card.v.addWidget(self.liability_table)

        # Institutional Quantitative Cockpit (XIRR, TWR, Sharpe/Sortino, Drawdown, VaR/CVaR)
        self.quant_benchmark = QComboBox()
        for label, rate_pct in (
            ("MSCI World (7,0%/ano)", 7.0),
            ("S&P 500 (8,5%/ano)", 8.5),
            ("Carteira 60/40 (5,5%/ano)", 5.5),
            ("Conservador (3,5%/ano)", 3.5),
        ):
            self.quant_benchmark.addItem(label, rate_pct)
        self.quant_benchmark.setAccessibleName("Referência para comparar a carteira")
        self.quant_benchmark.setMinimumWidth(260)
        self.quant_benchmark.setMaximumWidth(320)
        self.quant_benchmark.setMinimumHeight(40)
        self.quant_reference_label = QLabel("Comparar com")
        self.quant_reference_label.setBuddy(self.quant_benchmark)
        self.quant_reference_label.setMinimumHeight(40)
        benchmark_csv = QPushButton("Histórico por CSV")
        benchmark_csv.setObjectName("Secondary")
        benchmark_csv.setToolTip(
            "CSV com datas AAAA-MM-DD e níveis de um índice de preços em EUR. "
            "Colunas: date,value,name,currency,return_type,source. "
            "Usa EUR em currency e price em return_type."
        )
        benchmark_menu = QMenu(benchmark_csv)
        benchmark_menu.addAction("Carregar série CSV…", self._load_benchmark_csv)
        self.quant_remove_history = benchmark_menu.addAction(
            "Remover histórico", lambda: self._replace_historical_benchmark(None)
        )
        benchmark_csv.setMenu(benchmark_menu)
        self._quant_history, self._quant_history_active = self._saved_historical_benchmark()
        self._update_benchmark_options()
        quant_controls = FlowLayout(margin=0, hspacing=8, vspacing=4)
        quant_controls.addWidget(self.quant_reference_label)
        quant_controls.addWidget(self.quant_benchmark)
        quant_controls.addWidget(benchmark_csv)
        self.quant_status_label = QLabel()
        self.quant_status_label.setObjectName("Subtle")
        self.quant_status_label.setTextFormat(Qt.TextFormat.PlainText)
        self.quant_status_label.setWordWrap(True)
        self.quant_metrics_grid = QGridLayout()
        self.quant_metrics_grid.setSpacing(10)
        self.register_responsive_grid(
            self.quant_metrics_grid, max_columns=4, min_column_width=190
        )
        self.benchmark_drawdown_chart = BenchmarkDrawdownChart(lambda: self.app.theme)
        self.quant_cockpit_card = GlassCard(
            "📐 Rentabilidade e risco",
            strong=True,
        )
        self.quant_cockpit_card.setProperty("pageCardKey", "portfolio_quant_cockpit")
        self.quant_cockpit_card.v.addLayout(quant_controls)
        self.quant_cockpit_card.v.addWidget(self.quant_status_label)
        self.quant_cockpit_card.v.addLayout(self.quant_metrics_grid)
        self.quant_cockpit_card.v.addWidget(self.benchmark_drawdown_chart)

        self.bridge_period = QComboBox()
        for label, months in (
            ("3 meses", 3),
            ("6 meses", 6),
            ("12 meses", 12),
            ("24 meses", 24),
        ):
            self.bridge_period.addItem(label, months)
        self.bridge_period.setCurrentIndex(2)
        self.bridge_period.setAccessibleName("Período da ponte do património")
        self.bridge_period.setMaximumWidth(180)
        self.bridge_period.setFixedHeight(36)
        bridge_controls = QHBoxLayout()
        bridge_controls.setContentsMargins(0, 0, 0, 0)
        bridge_controls.addWidget(QLabel("Período"))
        bridge_controls.addWidget(self.bridge_period)
        bridge_controls.addStretch(1)
        self.net_worth_bridge_summary = QLabel()
        self.net_worth_bridge_summary.setObjectName("Subtle")
        self.net_worth_bridge_summary.setWordWrap(True)
        self.net_worth_bridge_chart = NetWorthBridgeChart(lambda: self.app.theme)
        self.net_worth_bridge_chart.configure_details(
            self._net_worth_bridge_detail_payload,
        )
        self.net_worth_bridge_card = GlassCard(
            "🌉 Ponte do património · o que mudou", strong=True
        )
        if self.net_worth_bridge_card.title_label is not None:
            self.net_worth_bridge_card.title_label.setMinimumWidth(0)
            self.net_worth_bridge_card.title_label.setWordWrap(True)
            self.net_worth_bridge_card.title_label.setSizePolicy(
                QSizePolicy.Ignored,
                QSizePolicy.Preferred,
            )
        self.net_worth_bridge_card.v.addLayout(bridge_controls)
        self.net_worth_bridge_card.v.addWidget(self.net_worth_bridge_summary)
        self.net_worth_bridge_card.v.addWidget(self.net_worth_bridge_chart)

        self.investment_evolution = InvestmentEvolutionChart(lambda: self.app.theme)
        self.investment_evolution.configure_details(
            lambda _item: {
                "title": "Evolução da carteira",
                "explanation": (
                    "Compara o capital aplicado com o valor total registado na "
                    "data selecionada. A diferença corresponde ao ganho ou perda."
                ),
            }
        )
        self.investment_evolution.setMinimumHeight(360)
        self.evolution_card = evolution_card = GlassCard(
            "Evolução · investido face ao valor total", strong=True
        )
        evolution_card.v.addWidget(self.investment_evolution)

        self._projection_average_income = 0.0
        self._projection_average_savings = 0.0
        self._projection_context_months = 0
        self._projection_mode_cache = "monthly"
        self._projection_monthly_amount = 250
        self._projection_single_amount = 5_000
        self._monte_carlo_history_points = 0
        self._monte_carlo_asset_weights: list[float] = []
        self.projection_chart = InvestmentProjectionChart(lambda: self.app.theme)
        self.projection_chart.configure_details(
            lambda _item: {
                "title": "Simulação de investimento",
                "explanation": (
                    "Mostra o capital aplicado e os três cenários líquidos de "
                    "inflação, impostos e comissões no horizonte selecionado."
                ),
            }
        )

        self.projection_mode = QComboBox()
        self.projection_mode.addItem("Mensal", "monthly")
        self.projection_mode.addItem("Único", "single")
        self.projection_mode.setAccessibleName("Modo do investimento")
        self.projection_initial = EuroSpinBox()
        self.projection_initial.setRange(0.0, 10_000_000.0)
        self.projection_initial.setDecimals(2)
        self.projection_initial.setSingleStep(500.0)
        self.projection_initial.setSuffix(" €")
        self.projection_initial.setAccessibleName("Capital inicial")

        self.projection_slider = ScrollPassthroughSlider(Qt.Horizontal)
        self.projection_slider.setRange(0, 5_000)
        self.projection_slider.setSingleStep(25)
        self.projection_slider.setPageStep(250)
        self.projection_slider.setTickInterval(500)
        self.projection_slider.setTickPosition(QSlider.TicksBelow)
        self.projection_slider.setValue(250)
        self.projection_slider.setAccessibleName("Reforço mensal a investir")
        self.projection_slider.setAccessibleDescription(
            "Escolhe entre zero e cinco mil euros por mês."
        )

        self.projection_amount_label = QLabel()
        self.projection_amount_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.projection_amount_label.setAccessibleName("Valor do investimento")
        self.projection_rate = QDoubleSpinBox()
        self.projection_rate.setRange(0.0, 25.0)
        self.projection_rate.setDecimals(1)
        self.projection_rate.setSingleStep(0.5)
        self.projection_rate.setSuffix(" % / ano")
        self.projection_rate.setValue(5.0)
        self.projection_rate.setKeyboardTracking(False)
        self.projection_rate.setAccessibleName("Rentabilidade anual estimada")

        self.projection_inflation = QDoubleSpinBox()
        self.projection_inflation.setRange(-5.0, 20.0)
        self.projection_inflation.setDecimals(1)
        self.projection_inflation.setSingleStep(0.5)
        self.projection_inflation.setSuffix(" % / ano")
        self.projection_inflation.setValue(2.0)
        self.projection_inflation.setKeyboardTracking(False)
        self.projection_inflation.setAccessibleName("Inflação anual estimada")
        self.projection_tax = QDoubleSpinBox()
        self.projection_tax.setRange(0.0, 100.0)
        self.projection_tax.setDecimals(1)
        self.projection_tax.setSingleStep(1.0)
        self.projection_tax.setSuffix(" %")
        self.projection_tax.setValue(28.0)
        self.projection_tax.setKeyboardTracking(False)
        self.projection_tax.setAccessibleName("Imposto sobre ganhos")
        self.projection_fee = QDoubleSpinBox()
        self.projection_fee.setRange(0.0, 20.0)
        self.projection_fee.setDecimals(2)
        self.projection_fee.setSingleStep(0.1)
        self.projection_fee.setSuffix(" %")
        self.projection_fee.setValue(0.0)
        self.projection_fee.setKeyboardTracking(False)
        self.projection_fee.setAccessibleName("Comissão sobre cada novo reforço")
        self.projection_years = QComboBox()
        for horizon_years in (1, 3, 5, 10, 15, 20, 30, 50):
            label = "1 ano" if horizon_years == 1 else f"{horizon_years} anos"
            self.projection_years.addItem(label, horizon_years)
        self.projection_years.setCurrentIndex(2)  # 5 anos (default compatível)
        self.projection_years.setAccessibleName("Horizonte da projeção de investimento")
        self.projection_reset_btn = QPushButton("↺ Repor simulação")
        self.projection_reset_btn.setObjectName("CardAction")
        self.projection_reset_btn.setToolTip("Repõe todos os parâmetros recomendados")

        projection_controls = QGridLayout()
        projection_controls.setContentsMargins(0, 0, 0, 0)
        projection_controls.setHorizontalSpacing(12)
        projection_controls.setVerticalSpacing(7)
        projection_controls.addWidget(QLabel("Modo"), 0, 0)
        projection_controls.addWidget(self.projection_mode, 0, 1)
        projection_controls.addWidget(QLabel("Capital inicial"), 0, 2)
        projection_controls.addWidget(self.projection_initial, 0, 3)
        self.projection_amount_title = QLabel("Reforço mensal pretendido")
        projection_controls.addWidget(self.projection_amount_title, 1, 0)
        projection_controls.addWidget(self.projection_amount_label, 1, 1)
        projection_controls.addWidget(QLabel("Rentabilidade base"), 1, 2)
        projection_controls.addWidget(self.projection_rate, 1, 3)
        projection_controls.addWidget(self.projection_slider, 2, 0, 1, 4)
        projection_controls.addWidget(QLabel("Inflação"), 3, 0)
        projection_controls.addWidget(self.projection_inflation, 3, 1)
        projection_controls.addWidget(QLabel("Imposto sobre ganhos"), 3, 2)
        projection_controls.addWidget(self.projection_tax, 3, 3)
        projection_controls.addWidget(QLabel("Comissão por reforço"), 4, 0)
        projection_controls.addWidget(self.projection_fee, 4, 1)
        projection_controls.addWidget(QLabel("Horizonte"), 4, 2)
        projection_controls.addWidget(self.projection_years, 4, 3)
        projection_controls.addWidget(self.projection_reset_btn, 5, 3)
        projection_controls.setColumnStretch(0, 1)
        projection_controls.setColumnStretch(1, 1)
        projection_controls.setColumnStretch(2, 1)

        self.projection_effort_label = QLabel()
        self.projection_effort_label.setWordWrap(True)
        self.projection_effort_label.setAccessibleName(
            "Esforço financeiro do reforço mensal"
        )
        self.projection_effort = QProgressBar()
        self.projection_effort.setRange(0, 100)
        self.projection_effort.setTextVisible(True)
        self.projection_effort.setMinimumHeight(23)
        self.projection_effort.setAccessibleName(
            "Percentagem do rendimento mensal usada no investimento"
        )
        projection_controls.addWidget(self.projection_effort_label, 6, 0, 1, 4)
        projection_controls.addWidget(self.projection_effort, 7, 0, 1, 4)

        self.projection_outcome = QLabel()
        self.projection_outcome.setWordWrap(True)
        self.projection_outcome.setAccessibleName("Resultado projetado no horizonte selecionado")
        projection_controls.addWidget(self.projection_outcome, 8, 0, 1, 4)

        self.projection_card = GlassCard(
            "🎚️ Simulador de investimento · 1 a 50 anos", strong=True
        )
        self.projection_card.set_confidence_badge(
            "Confiança inicial · a calcular histórico",
            "warning",
        )
        self.projection_card.set_note(
            "method",
            "≈ Estimado · Compara cenários pessimista, base e otimista (±2 p.p.). "
            "Separa o capital nominal dos euros de hoje; cada reforço é "
            "corrigido apenas pelo tempo em que esteve investido.",
        )
        self.projection_card.v.addLayout(projection_controls)
        self.projection_card.v.addWidget(self.projection_chart)
        self.register_filter_panel(self.projection_card)

        self.monte_carlo_chart = MonteCarloChart(lambda: self.app.theme)
        self.monte_carlo_chart.configure_details(
            lambda _item: {
                "title": "Chegas ao teu objetivo?",
                "explanation": (
                    "Simula muitos futuros possíveis (método de Monte Carlo): um "
                    "cenário mau, um do meio e um bom."
                ),
            }
        )
        self.monte_carlo_years = QComboBox()
        for years in (5, 10, 20, 30):
            self.monte_carlo_years.addItem(f"{years} anos", years)
        self.monte_carlo_years.setCurrentIndex(1)
        self.monte_carlo_volatility = QDoubleSpinBox()
        self.monte_carlo_volatility.setRange(0.0, 80.0)
        self.monte_carlo_volatility.setDecimals(1)
        self.monte_carlo_volatility.setValue(12.0)
        self.monte_carlo_volatility.setSuffix(" % / ano")
        self.monte_carlo_target = EuroSpinBox()
        self.monte_carlo_target.setRange(0.0, 100_000_000.0)
        self.monte_carlo_target.setDecimals(0)
        self.monte_carlo_target.setSingleStep(5_000.0)
        self.monte_carlo_target.setValue(100_000.0)
        self.monte_carlo_target.setSuffix(" €")
        self.monte_carlo_simulations = QComboBox()
        for simulations in (500, 1_000, 2_000):
            self.monte_carlo_simulations.addItem(
                f"{simulations:,}".replace(",", " "), simulations
            )
        self.monte_carlo_simulations.setCurrentIndex(1)
        self.monte_carlo_correlation = QDoubleSpinBox()
        self.monte_carlo_correlation.setRange(-20.0, 100.0)
        self.monte_carlo_correlation.setDecimals(0)
        self.monte_carlo_correlation.setSingleStep(5.0)
        self.monte_carlo_correlation.setValue(40.0)
        self.monte_carlo_correlation.setSuffix(" %")
        self.monte_carlo_correlation.setAccessibleName(
            "Correlação estimada entre os investimentos"
        )
        monte_controls = QGridLayout()
        monte_controls.setHorizontalSpacing(12)
        monte_controls.setVerticalSpacing(8)
        monte_controls.addWidget(QLabel("Daqui a"), 0, 0)
        monte_controls.addWidget(self.monte_carlo_years, 0, 1)
        monte_controls.addWidget(QLabel("Oscilação"), 0, 2)
        monte_controls.addWidget(self.monte_carlo_volatility, 0, 3)
        monte_controls.addWidget(QLabel("Objetivo"), 1, 0)
        monte_controls.addWidget(self.monte_carlo_target, 1, 1)
        monte_controls.addWidget(QLabel("Simulações"), 1, 2)
        monte_controls.addWidget(self.monte_carlo_simulations, 1, 3)
        monte_controls.addWidget(QLabel("Correlação entre ativos"), 2, 0)
        monte_controls.addWidget(self.monte_carlo_correlation, 2, 1)
        for column in range(4):
            monte_controls.setColumnStretch(column, 1)
        self.monte_carlo_result = QLabel()
        self.monte_carlo_result.setWordWrap(True)
        self.monte_carlo_result.setAccessibleName("Resultado da simulação Monte Carlo")
        self.monte_carlo_method = QLabel()
        self.monte_carlo_method.setObjectName("Subtle")
        self.monte_carlo_method.setWordWrap(True)
        self.monte_carlo_card = GlassCard(
            "🎲 Chegas ao teu objetivo?", strong=True
        )
        self.monte_carlo_card.set_confidence_badge(
            "Confiança inicial · a calcular histórico",
            "warning",
        )
        self.monte_carlo_card.v.addLayout(monte_controls)
        self._monte_carlo_pending = False
        self._monte_carlo_task = AsyncTask(
            self,
            registry=self.app.background_task_registry,
            label="Simulação Monte Carlo",
        )
        self._monte_carlo_task.result.connect(self._on_monte_carlo_result)
        self._monte_carlo_task.error.connect(self._on_monte_carlo_error)
        self._monte_carlo_task.finished.connect(self._on_monte_carlo_finished)
        self._monte_carlo_timer = QTimer(self)
        self._monte_carlo_timer.setSingleShot(True)
        self._monte_carlo_timer.setInterval(180)
        self._monte_carlo_timer.timeout.connect(self._update_monte_carlo)
        self.monte_carlo_card.v.addWidget(self.monte_carlo_result)

        self.monte_carlo_card.v.addWidget(self.monte_carlo_method)
        self.monte_carlo_card.v.addWidget(self.monte_carlo_chart)

        self.fire_card = GlassCard(
            "Caminho para a independência financeira 🔥", strong=True
        )
        self.fire_lbl = QLabel()
        self.fire_lbl.setWordWrap(True)
        self.fire_lbl.setTextFormat(Qt.RichText)
        self.fire_lbl.setStyleSheet(f"color: {self.app.theme.text}; font-size: 14px;")

        self.fire_progress = QProgressBar()
        self.fire_progress.setTextVisible(True)
        self.fire_progress.setMinimumHeight(24)

        self.fire_card.v.addWidget(self.fire_lbl)
        self.fire_card.v.addWidget(self.fire_progress)

        # Debt Payoff Optimizer (Avalanche vs. Snowball) & Portuguese Mortgage (CH) Euribor Shock
        self._ch_prefilled_from_db = False
        self.debt_extra_payment = EuroSpinBox()
        self.debt_extra_payment.setRange(0.0, 50_000.0)
        self.debt_extra_payment.setDecimals(2)
        self.debt_extra_payment.setSingleStep(50.0)
        self.debt_extra_payment.setValue(150.0)
        self.debt_extra_payment.setSuffix(" €/mês")
        self.debt_extra_payment.setMinimumHeight(40)
        self.debt_extra_payment.setMinimumWidth(160)
        self.debt_extra_payment.setAccessibleName("Reforço mensal extra para amortização de dívidas")

        self.debt_add_shortcut_btn = QPushButton("＋ Nova dívida")
        self.debt_add_shortcut_btn.setObjectName("Secondary")
        self.debt_add_shortcut_btn.setMinimumHeight(38)

        debt_ctrl = QHBoxLayout()
        debt_ctrl.setContentsMargins(0, 0, 0, 0)
        debt_ctrl.setSpacing(10)
        debt_ctrl.addWidget(QLabel("Reforço mensal extra:"))
        debt_ctrl.addWidget(self.debt_extra_payment)
        debt_ctrl.addStretch(1)
        debt_ctrl.addWidget(self.debt_add_shortcut_btn)

        self.debt_metrics_grid = QGridLayout()
        self.debt_metrics_grid.setSpacing(10)
        self.register_responsive_grid(
            self.debt_metrics_grid, max_columns=4, min_column_width=190
        )
        self.debt_payoff_chart = DebtPayoffChart(lambda: self.app.theme)
        self.debt_payoff_chart.setMinimumHeight(300)
        self.debt_order_label = QLabel()
        self.debt_order_label.setObjectName("Subtle")
        self.debt_order_label.setWordWrap(True)

        self.debt_optimizer_card = GlassCard(
            "⚡ Otimizador de Dívidas · Avalanche vs. Bola de Neve",
            strong=True,
        )
        self.debt_optimizer_card.setProperty("pageCardKey", "portfolio_debt_optimizer")
        self.debt_optimizer_card.v.addLayout(debt_ctrl)
        self.debt_optimizer_card.v.addLayout(self.debt_metrics_grid)
        self.debt_optimizer_card.v.addWidget(self.debt_payoff_chart)
        self.debt_optimizer_card.v.addWidget(self.debt_order_label)

        # Portuguese Mortgage (Crédito Habitação) Euribor Shock + DL 74-A/2017 Early Repayment
        ch_ctrl = QGridLayout()
        ch_ctrl.setSpacing(10)
        self.ch_principal = EuroSpinBox()
        self.ch_principal.setRange(0.0, 5_000_000.0)
        self.ch_principal.setDecimals(2)
        self.ch_principal.setSingleStep(5_000.0)
        self.ch_principal.setValue(150_000.0)
        self.ch_principal.setSuffix(" €")
        self.ch_principal.setMinimumHeight(40)

        self.ch_years = QSpinBox()
        self.ch_years.setRange(1, 45)
        self.ch_years.setValue(25)
        self.ch_years.setSuffix(" anos")
        self.ch_years.setMinimumHeight(40)

        self.ch_euribor = QDoubleSpinBox()
        self.ch_euribor.setRange(-0.50, 12.00)
        self.ch_euribor.setDecimals(2)
        self.ch_euribor.setSingleStep(0.10)
        self.ch_euribor.setValue(2.50)
        self.ch_euribor.setSuffix(" %")
        self.ch_euribor.setMinimumHeight(40)

        self.ch_spread = QDoubleSpinBox()
        self.ch_spread.setRange(0.00, 6.00)
        self.ch_spread.setDecimals(2)
        self.ch_spread.setSingleStep(0.05)
        self.ch_spread.setValue(0.85)
        self.ch_spread.setSuffix(" %")
        self.ch_spread.setMinimumHeight(40)

        self.ch_amortization = EuroSpinBox()
        self.ch_amortization.setRange(0.0, 2_000_000.0)
        self.ch_amortization.setDecimals(2)
        self.ch_amortization.setSingleStep(1_000.0)
        self.ch_amortization.setValue(10_000.0)
        self.ch_amortization.setSuffix(" €")
        self.ch_amortization.setMinimumHeight(40)

        self.ch_rate_type = QComboBox()
        self.ch_rate_type.addItem("Taxa Variável (comissão máx. 0,5%)", True)
        self.ch_rate_type.addItem("Taxa Fixa (comissão máx. 2,0%)", False)
        self.ch_rate_type.setMinimumHeight(40)

        ch_ctrl.addWidget(QLabel("Capital em dívida (CH):"), 0, 0)
        ch_ctrl.addWidget(self.ch_principal, 0, 1)
        ch_ctrl.addWidget(QLabel("Prazo restante:"), 0, 2)
        ch_ctrl.addWidget(self.ch_years, 0, 3)
        ch_ctrl.addWidget(QLabel("Euribor atual:"), 0, 4)
        ch_ctrl.addWidget(self.ch_euribor, 0, 5)
        ch_ctrl.addWidget(QLabel("Spread:"), 1, 0)
        ch_ctrl.addWidget(self.ch_spread, 1, 1)
        ch_ctrl.addWidget(QLabel("Amortização extraordinária:"), 1, 2)
        ch_ctrl.addWidget(self.ch_amortization, 1, 3)
        ch_ctrl.addWidget(QLabel("Regime (DL 74-A/2017):"), 1, 4)
        ch_ctrl.addWidget(self.ch_rate_type, 1, 5)

        self.ch_summary_lbl = QLabel()
        self.ch_summary_lbl.setWordWrap(True)
        self.ch_summary_lbl.setTextFormat(Qt.RichText)

        self.ch_shock_table = QTableWidget(0, 6)
        self.ch_shock_table.setProperty("columnPersistenceId", "portfolio.mortgage_shock")
        self.ch_shock_table.setHorizontalHeaderLabels(
            [
                "Choque Euribor",
                "Euribor",
                "TAN Total",
                "Prestação Mensal",
                "Impacto Mensal",
                "Juros Totais Restantes",
            ]
        )
        ch_hdr = self.ch_shock_table.horizontalHeader()
        ch_hdr.setMinimumSectionSize(115)
        for col, w in enumerate((145, 115, 115, 165, 165, 200)):
            self.ch_shock_table.setColumnWidth(col, w)
        ch_hdr.setStretchLastSection(True)
        self.ch_shock_table.verticalHeader().setVisible(False)
        self.ch_shock_table.setAlternatingRowColors(True)
        self.ch_shock_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.ch_shock_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.ch_shock_table.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.ch_shock_table.setMinimumHeight(255)

        self.mortgage_shock_card = GlassCard(
            "🏠 Simulador Crédito Habitação PT · Choque Euribor & DL 74-A/2017",
            strong=True,
        )
        self.mortgage_shock_card.setProperty("pageCardKey", "portfolio_mortgage_shock")
        self.mortgage_shock_card.v.addLayout(ch_ctrl)
        self.mortgage_shock_card.v.addWidget(self.ch_summary_lbl)
        self.mortgage_shock_card.v.addWidget(self.ch_shock_table)

        self.register_responsive_grid(
            self.summary, max_columns=4, min_column_width=190
        )

        self.section_bar = SectionBar(
            (
                ("portfolio", "💼 Carteira"),
                ("wealth", "💎 Património"),
                ("debt", "💳 Dívidas e casa"),
                ("projections", "🎲 Projeções"),
                ("fire", "🔥 Independência FIRE"),
                ("all", "📑 Tudo"),
            )
        )
        self.section_bar.changed.connect(self._set_portfolio_section)
        self.section_buttons = self.section_bar.buttons

        grid = QGridLayout()
        grid.setSpacing(16)
        grid.addWidget(self.net_worth_card, 0, 0, 1, 2)
        grid.addWidget(self.net_worth_bridge_card, 1, 0, 1, 2)
        self.holdings_grid = QGridLayout()
        self.holdings_grid.setSpacing(16)
        self.holdings_grid.addWidget(self.chart_card, 0, 0)
        self.holdings_grid.addWidget(self.table_card, 0, 1)
        self.holdings_grid.setColumnStretch(0, 1)
        self.holdings_grid.setColumnStretch(1, 2)
        grid.addLayout(self.holdings_grid, 3, 0, 1, 2)
        grid.addWidget(self.portfolio_contribution_card, 4, 0, 1, 2)
        grid.addWidget(self.evolution_card, 5, 0, 1, 2)
        grid.addWidget(self.quant_cockpit_card, 11, 0, 1, 2)
        grid.addWidget(self.debt_optimizer_card, 6, 0, 1, 2)
        grid.addWidget(self.mortgage_shock_card, 7, 0, 1, 2)
        grid.addWidget(self.projection_card, 8, 0, 1, 2)
        grid.addWidget(self.monte_carlo_card, 9, 0, 1, 2)
        grid.addWidget(self.fire_card, 10, 0, 1, 2)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 2)

        self.add_page_actions(top)
        self.body.addLayout(self.summary)
        self.body.addWidget(self.section_bar)
        self.body.addLayout(grid)

        saved_section = str(
            self.repo.setting("portfolio_active_section", "portfolio") or "portfolio"
        )
        if saved_section not in self.section_buttons:
            saved_section = "portfolio"
        self._set_portfolio_section(saved_section, persist=False)
        self.add_btn.clicked.connect(self.add_holding)
        self.edit_btn.clicked.connect(self.edit_selected)
        self.close_position_btn.clicked.connect(self.close_selected_position)
        self.delete_btn.clicked.connect(self.delete_selected)
        self.accounts_btn.clicked.connect(lambda: self.app.goto("contas"))
        self.tax_btn.clicked.connect(lambda: self.open_tax_dialog())
        self.table.itemDoubleClicked.connect(lambda *_: self.edit_selected())
        self.add_liability_btn.clicked.connect(self.add_liability)
        self.edit_liability_btn.clicked.connect(self.edit_liability)
        self.delete_liability_btn.clicked.connect(self.delete_liability)
        self.enable_with_selection(
            self.table, self.edit_btn, self.close_position_btn, self.delete_btn
        )
        self.enable_with_selection(
            self.liability_table, self.edit_liability_btn, self.delete_liability_btn
        )
        self.open_debt_optimizer_btn.clicked.connect(
            lambda _checked=False: self._set_portfolio_section("debt")
        )
        self.debt_add_shortcut_btn.clicked.connect(self.add_liability)
        self.debt_extra_payment.valueChanged.connect(
            lambda _v: self._refresh_debt_optimizer()
        )
        for ch_ctrl_widget in (
            self.ch_principal,
            self.ch_years,
            self.ch_euribor,
            self.ch_spread,
            self.ch_amortization,
        ):
            ch_ctrl_widget.valueChanged.connect(lambda _v: self._refresh_mortgage_shock())
        self.ch_rate_type.currentIndexChanged.connect(
            lambda _i: self._refresh_mortgage_shock()
        )
        self.liability_table.itemDoubleClicked.connect(lambda *_: self.edit_liability())
        self.nw_history_btn.clicked.connect(
            lambda _checked=False: self._set_net_worth_view("history")
        )
        self.nw_composition_btn.clicked.connect(
            lambda _checked=False: self._set_net_worth_view("composition")
        )
        self.quant_benchmark.currentIndexChanged.connect(self._select_quant_benchmark)
        self.bridge_period.currentIndexChanged.connect(
            lambda _index: self._refresh_net_worth_bridge()
        )
        self.projection_slider.valueChanged.connect(
            lambda _value: self._update_projection()
        )
        self.projection_mode.currentIndexChanged.connect(
            lambda _index: self._change_projection_mode()
        )
        self.projection_initial.valueChanged.connect(
            lambda _value: self._update_projection()
        )
        self.projection_rate.valueChanged.connect(
            lambda _value: self._update_projection()
        )
        self.projection_inflation.valueChanged.connect(
            lambda _value: self._update_projection()
        )
        self.projection_tax.valueChanged.connect(
            lambda _value: self._update_projection()
        )
        self.projection_fee.valueChanged.connect(
            lambda _value: self._update_projection()
        )
        self.projection_years.currentIndexChanged.connect(
            lambda _index: self._update_projection()
        )
        self.projection_reset_btn.clicked.connect(self._reset_projection)
        for control in (
            self.monte_carlo_years,
            self.monte_carlo_volatility,
            self.monte_carlo_target,
            self.monte_carlo_simulations,
            self.monte_carlo_correlation,
        ):
            try:
                control.currentIndexChanged.connect(
                    lambda *_: self._schedule_monte_carlo()
                )
            except AttributeError:
                control.valueChanged.connect(lambda *_: self._schedule_monte_carlo())
        self.refresh()

    def focus_primary_filters(self):
        self._set_portfolio_section("projections")
        return super().focus_primary_filters()

    def _set_net_worth_view(self, mode: str, *, auto_points: int | None = None) -> None:
        if mode == "auto":
            resolved = "history" if int(auto_points or 0) >= 2 else "composition"
        else:
            self._net_worth_view_mode = mode
            resolved = mode
        show_history = resolved == "history"
        self.historical_net_worth_chart.setVisible(show_history)
        self.net_worth_chart.setVisible(not show_history)
        for btn, active in (
            (self.nw_history_btn, show_history),
            (self.nw_composition_btn, not show_history),
        ):
            btn.setChecked(active)
            btn.setProperty("active", "true" if active else "false")
            self._repolish(btn)

    def _saved_historical_benchmark(self) -> tuple[HistoricalBenchmark | None, bool]:
        value = self.repo.setting(_HISTORICAL_BENCHMARK_SETTING, "")
        if not value:
            return None, False
        try:
            data = json.loads(value)
            if not isinstance(data, dict) or not isinstance(data.get("series"), str):
                raise ValueError("Invalid saved benchmark")
            return HistoricalBenchmark.from_setting(data["series"]), data.get("active") is True
        except (ValueError, RecursionError) as exc:
            log_exception("PortfolioPage._saved_historical_benchmark", exc)
            return None, False

    def _save_historical_benchmark(
        self, benchmark: HistoricalBenchmark | None, active: bool
    ) -> None:
        value = (
            json.dumps({"series": benchmark.to_setting(), "active": active})
            if benchmark is not None
            else ""
        )
        self.repo.set_setting(_HISTORICAL_BENCHMARK_SETTING, value)

    def _update_benchmark_options(self) -> None:
        blocked = self.quant_benchmark.blockSignals(True)
        try:
            history_index = self.quant_benchmark.findData("historical")
            has_history = self._quant_history is not None
            if has_history and history_index < 0:
                self.quant_benchmark.addItem("Índice histórico por CSV", "historical")
                history_index = self.quant_benchmark.count() - 1
            elif not has_history and history_index >= 0:
                was_selected = self.quant_benchmark.currentIndex() == history_index
                self.quant_benchmark.removeItem(history_index)
                if was_selected:
                    self.quant_benchmark.setCurrentIndex(0)
            if self._quant_history_active:
                self.quant_benchmark.setCurrentIndex(history_index)
            elif self.quant_benchmark.currentData() == "historical":
                self.quant_benchmark.setCurrentIndex(0)
            self.quant_remove_history.setEnabled(has_history)
        finally:
            self.quant_benchmark.blockSignals(blocked)

    def _select_quant_benchmark(self, _index: int) -> None:
        active = self.quant_benchmark.currentData() == "historical"
        if active != self._quant_history_active:
            try:
                self._save_historical_benchmark(self._quant_history, active)
            except Exception as exc:
                QMessageBox.warning(self, APP_TITLE, f"Não foi possível guardar a referência: {exc}")
                self._update_benchmark_options()
                return
            self._quant_history_active = active
        self._refresh_quant_cockpit()

    def _replace_historical_benchmark(self, benchmark: HistoricalBenchmark | None) -> None:
        active = benchmark is not None
        try:
            self._save_historical_benchmark(benchmark, active)
        except Exception as exc:
            QMessageBox.warning(self, APP_TITLE, f"Não foi possível guardar a referência: {exc}")
            return
        self._quant_history = benchmark
        self._quant_history_active = active
        self._update_benchmark_options()
        self._refresh_quant_cockpit()

    def _load_benchmark_csv(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Carregar o histórico do índice", "", "CSV (*.csv)"
        )
        if not path:
            return
        try:
            benchmark = load_historical_benchmark_csv(path)
        except OSError:
            QMessageBox.warning(self, APP_TITLE, "Não foi possível ler o ficheiro CSV.")
            return
        except ValueError as exc:
            QMessageBox.warning(self, APP_TITLE, f"Não foi possível carregar a série: {exc}")
            return
        self._replace_historical_benchmark(benchmark)

    def _refresh_quant_cockpit(self) -> None:
        if not self.should_compute_card(self.quant_cockpit_card):
            return
        history = self._quant_history if self._quant_history_active else None
        privacy = bool(getattr(self.app.theme, "privacy", False))
        bench_rate = safe_float(self.quant_benchmark.currentData(), 7.0)
        bench_label = f"Simulada · {self.quant_benchmark.currentText()}"
        self.quant_reference_label.setText(
            "Referência histórica" if history is not None else "Comparar com"
        )
        quant = self.analytics_service.portfolio_quant_metrics(
            benchmark_annual_pct=bench_rate,
            benchmark_label=bench_label,
            historical_benchmark=history,
        )
        self._quant_metrics = dict(quant)
        self.benchmark_drawdown_chart.set_data(
            dict(quant, benchmark_label="Referência histórica")
            if privacy and history is not None else quant
        )
        status = [str(quant.get("status_note") or "")]
        if history is not None:
            status.append(str(quant.get("benchmark_status") or ""))
            if not privacy:
                status.append(f"{history.name} · Fonte: {history.source}")
        self.quant_status_label.setText("\n".join(filter(None, status)))

        while self.quant_metrics_grid.count():
            item = self.quant_metrics_grid.takeAt(0)
            widget = item.widget() if item is not None else None
            if widget is not None:
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()

        xirr_val = quant.get("xirr_pct")
        twr_val = quant.get("twrr_pct")
        cagr_val = quant.get("cagr_pct")
        sharpe_val = quant.get("sharpe_ratio")
        sortino_val = quant.get("sortino_ratio")
        calmar_val = quant.get("calmar_ratio")
        max_dd = safe_float(quant.get("max_drawdown_pct"))
        var_val = quant.get("var_95_pct")
        cvar_val = quant.get("cvar_95_pct")
        alpha_val = quant.get("alpha_vs_benchmark_pp")

        def _fmt_ratio(val: Any) -> str:
            if val is None:
                return "—"
            if privacy:
                return "•••"
            return f"{safe_float(val):.2f}".replace(".", ",")

        def _fmt_signed_pct(val: Any) -> str:
            if val is None:
                return "—"
            if privacy:
                return "•••%"
            num = safe_float(val)
            prefix = "+" if num > 0 else ""
            return f"{prefix}{num:.1f}%".replace(".", ",")

        xirr_main = _fmt_signed_pct(xirr_val) if xirr_val is not None else _fmt_signed_pct(twr_val)
        xirr_title = "Rendimento por ano" if xirr_val is not None else "Rendimento da carteira"
        xirr_sub = (
            f"{_fmt_signed_pct(twr_val)} no total, sem contar com reforços"
            if twr_val is not None
            else ""
            if xirr_val is not None
            else (
                f"{_fmt_signed_pct(alpha_val)} face à referência"
                if alpha_val is not None
                else "Indica as datas de compra"
            )
        )
        sharpe_sub = (
            _reward_reading(safe_float(sharpe_val))
            if sharpe_val is not None and not privacy
            else ("" if sharpe_val is not None else "Precisa de mais registos da carteira")
        )
        dd_sub = (
            f"De {table_date(quant.get('drawdown_peak_date')) or '—'}"
            f" a {table_date(quant.get('drawdown_trough_date')) or '—'}"
            if max_dd > 0.0
            else "Ainda não houve quedas"
        )
        var_text = (
            f"−{safe_float(var_val):.1f}%".replace(".", ",")
            if var_val is not None and not privacy
            else ("•••%" if var_val is not None else "—")
        )
        cvar_sub = (
            f"Nos piores meses, em média {'•••%' if privacy else f'−{safe_float(cvar_val):.1f}%'.replace('.', ',')}"
            if cvar_val is not None
            else "Precisa de 5 registos da carteira"
        )

        quant_cards = [
            MetricCard(
                xirr_title,
                xirr_main,
                xirr_sub,
                GREEN if safe_float(xirr_val if xirr_val is not None else twr_val) >= 0 else RED,
                "⚡",
                f"XIRR {_fmt_signed_pct(xirr_val)} · TWR {_fmt_signed_pct(twr_val)}"
                f" · CAGR {_fmt_signed_pct(cagr_val)}",
            ),
            MetricCard(
                "Retorno face ao risco",
                _fmt_ratio(sharpe_val),
                sharpe_sub,
                GREEN if safe_float(sharpe_val) >= 1.0 else (BLUE if sharpe_val is not None else ORANGE),
                "⚖️",
                f"Rácio de Sharpe {_fmt_ratio(sharpe_val)} · Sortino {_fmt_ratio(sortino_val)}"
                f" · Calmar {_fmt_ratio(calmar_val)}. Acima de 1 é bom.",
            ),
            MetricCard(
                "Maior queda",
                "•••%" if privacy else f"−{abs(max_dd):.1f}%".replace(".", ","),
                dd_sub,
                RED if max_dd >= 15.0 else (ORANGE if max_dd > 0.0 else GREEN),
                "📉",
                "Max drawdown: a maior descida desde um máximo.",
            ),
            MetricCard(
                "Risco num mês mau",
                var_text,
                cvar_sub,
                ORANGE if var_val is not None else BLUE,
                "🛡️",
                "VaR 95% (Cornish-Fisher): só 1 em cada 20 períodos é pior do que isto.",
            ),
        ]
        for idx, card in enumerate(quant_cards):
            self.quant_metrics_grid.addWidget(card, 0, idx)
        self.reflow_responsive_grid(self.quant_metrics_grid)

    def _name_columns_button(self, compact: bool) -> None:
        self.compact_holdings.setText(
            "Ver todas as colunas" if compact else "Ver menos colunas"
        )

    def clear_summary(self):
        while self.summary.count():
            item = self.summary.takeAt(0)
            widget = item.widget() if item is not None else None
            if widget is not None:
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()

    def _refresh_net_worth_bridge(self) -> None:
        if not self.should_compute_card(self.net_worth_bridge_card):
            return
        reference = date.today()
        months = int(self.bridge_period.currentData() or 12)
        start = add_months(reference, -months) + timedelta(days=1)
        data = self.analytics_service.net_worth_bridge(
            start.isoformat(),
            reference.isoformat(),
        )
        self._net_worth_bridge_data = dict(data)
        self.net_worth_bridge_chart.set_data(data)
        change = safe_float(data.get("change"))
        direction = "aumentou" if change >= 0 else "diminuiu"
        variation = format_period_variation(
            safe_float(data.get("closing_net_worth")),
            safe_float(data.get("opening_net_worth")),
            privacy=self.app.theme.privacy,
        )
        percent_text = f" ({variation['display']}"
        if variation["huge"]:
            percent_text += f"; {variation['context']}"
        percent_text += ")"
        coverage = safe_float(
            data.get("explained_change_pct", data.get("coverage_pct"))
        )
        components = list(data.get("coverage_components") or [])
        missing_components = [
            str(component.get("label") or "")
            for component in components
            if bool(component.get("required")) and not bool(component.get("complete"))
        ]
        history_label = (
            "histórico completo"
            if bool(data.get("history_complete"))
            else (
                "histórico parcial"
                + (f" ({', '.join(missing_components)})" if missing_components else "")
            )
        )
        coverage_label = f"{coverage:.0f}% da variação explicada · {history_label}"
        self.net_worth_bridge_summary.setText(
            f"Entre {start.strftime('%d/%m/%Y')} e "
            f"{reference.strftime('%d/%m/%Y')}, o património {direction} "
            f"<b>{eur(abs(change), self.app.theme.privacy)}</b>{percent_text} · "
            f"{coverage_label}. {data.get('method_label', '')}"
        )

    def _net_worth_bridge_detail_payload(self, item: dict) -> dict:
        value = safe_float(item.get("value"))
        role = str(item.get("role") or "")
        metrics = [
            {
                "label": "Valor" if role == "total" else "Impacto",
                "value": eur(value, self.app.theme.privacy),
                "tone": ("positive" if value >= 0 else "negative"),
            }
        ]
        if role != "total":
            metrics.extend(
                [
                    {
                        "label": "Antes",
                        "value": eur(
                            item.get("before", item.get("start", 0)),
                            self.app.theme.privacy,
                        ),
                        "tone": "neutral",
                    },
                    {
                        "label": "Depois",
                        "value": eur(
                            item.get("after", item.get("end", 0)),
                            self.app.theme.privacy,
                        ),
                        "tone": "neutral",
                    },
                ]
            )
        data = getattr(self, "_net_worth_bridge_data", {})
        metrics.append(
            {
                "label": "Variação explicada",
                "value": percent(
                    data.get(
                        "explained_change_pct",
                        data.get("coverage_pct", 0),
                    )
                ),
                "tone": "positive" if data.get("complete") else "warning",
            }
        )
        metrics.append(
            {
                "label": "Histórico dos estados",
                "value": ("Completo" if data.get("history_complete") else "Parcial"),
                "tone": ("positive" if data.get("history_complete") else "warning"),
            }
        )
        return {
            "icon": "🌉",
            "title": "Ponte do património",
            "subtitle": str(item.get("label") or "Etapa"),
            "explanation": str(item.get("explanation") or ""),
            "metrics": metrics,
        }

    def _open_tax_dialog(self, initial_tab: int = 0) -> None:
        dialog = PortugueseTaxDialog(self.repo, self, initial_tab=initial_tab)
        try:
            dialog.exec()
        finally:
            dialog.deleteLater()

    def open_tax_dialog(self, initial_tab: int = 0) -> None:
        self._open_tax_dialog(initial_tab=initial_tab)
        self._refresh_received_dividends()

    def _refresh_received_dividends(self) -> None:
        today = date.today()
        start = date(today.year, 1, 1).isoformat()
        end = today.isoformat()
        rows = self.repo.dividends(fiscal_year=today.year)
        gross = fsum(
            safe_float(row_get(row, "gross_amount_eur"))
            for row in rows
            if start <= str(row_get(row, "payment_date")) <= end
        )
        self.received_dividends.setText(
            "Dividendos recebidos este ano · "
            f"{eur(gross, self.app.theme.privacy)} brutos"
        )

    def _refresh_debt_optimizer(self, liabilities: list[Any] | None = None) -> None:
        from services.debt_optimizer import (
            compare_avalanche_vs_snowball,
            debts_from_liability_rows,
        )

        rows = list(liabilities) if liabilities is not None else list(self.repo.liabilities())
        debts = debts_from_liability_rows(rows)
        comp = compare_avalanche_vs_snowball(
            debts,
            extra_monthly_payment=self.debt_extra_payment.value(),
        )
        self._debt_comparison = comp
        self.debt_payoff_chart.set_data(comp)

        while self.debt_metrics_grid.count():
            item = self.debt_metrics_grid.takeAt(0)
            widget = item.widget() if item is not None else None
            if widget is not None:
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()

        privacy = bool(getattr(self.app.theme, "privacy", False))
        av = comp["avalanche"]
        sn = comp["snowball"]
        if not debts:
            cards = (
                ("Dívidas ativas", "0", "", GREEN, "✅"),
                ("Estratégia", "Avalanche", "juro mais alto primeiro", BLUE, "⚡"),
                ("Reforço simulado", eur(self.debt_extra_payment.value(), privacy), "", PURPLE, "💶"),
                ("Poupança de juros", eur(0.0, privacy), "adiciona dívidas para simular", ORANGE, "📉"),
            )
            self.debt_order_label.setText(
                "Regista os teus créditos (habitação, automóvel, cartões) em «＋ Nova dívida» "
                "para simular o calendário de liquidação Avalanche vs. Bola de Neve."
            )
        else:
            int_vs_sn = safe_float(comp["interest_saved_vs_snowball"])
            savings_known = comp["interest_saved_vs_baseline"] is not None
            int_saved = safe_float(comp["interest_saved_vs_baseline"])
            if not comp["plan_pays_off"]:
                free_value = "Nunca"
                free_note = "o que pagas não cobre os juros; aumenta o reforço"
            else:
                free_value = f"{av.months_to_free} meses"
                free_note = f"previsão {av.payoff_date[:7]}" + (
                    f" · poupa {int(comp['months_saved_vs_baseline'])}m vs. mínimo"
                    if savings_known
                    else ""
                )
            cards = (
                (
                    "Livre de dívidas (Avalanche)",
                    free_value,
                    free_note,
                    GREEN if comp["plan_pays_off"] else ORANGE,
                    "🏁",
                ),
                (
                    "Juros poupados vs. mínimo",
                    eur(int_saved, privacy) if savings_known else "—",
                    f"vs. Bola de Neve: {eur(int_vs_sn, privacy)}"
                    if savings_known
                    else "só com o mínimo, a dívida nunca acaba",
                    GREEN if int_saved > 0 else BLUE,
                    "💰",
                ),
                (
                    "Juros totais (Avalanche)",
                    eur(av.total_interest_paid, privacy) if comp["plan_pays_off"] else "—",
                    f"Bola de Neve: {eur(sn.total_interest_paid, privacy)}"
                    if comp["plan_pays_off"]
                    else "sem fim previsto",
                    ORANGE,
                    "📊",
                ),
                (
                    "Estratégia recomendada",
                    str(comp["recommended_strategy"]).split("(")[0].strip(),
                    f"{len(debts)} crédito(s) · total {eur(av.starting_balance, privacy)}",
                    BLUE,
                    "⚡",
                ),
            )
            order_steps = "  →  ".join(
                f"{idx + 1}.º {'Dívida' if privacy else item['name']} (Mês {item['month']})"
                for idx, item in enumerate(av.payoff_order[:6])
            )
            self.debt_order_label.setText(
                f"Ordem ótima (Avalanche): {order_steps}."
                if order_steps
                else "A simulação excedeu 480 meses; aumenta o reforço mensal para acelerar a amortização."
            )
        for idx, m in enumerate(cards):
            self.debt_metrics_grid.addWidget(MetricCard(*m), 0, idx)
        self.reflow_responsive_grid(self.debt_metrics_grid)

        # Auto-prefill Portuguese Mortgage simulator once from a Crédito Habitação liability if present
        if not self._ch_prefilled_from_db:
            for d in debts:
                if "habita" in d.liability_type.casefold() or "casa" in d.name.casefold() or "hipotec" in d.name.casefold():
                    self._ch_prefilled_from_db = True
                    b1 = self.ch_principal.blockSignals(True)
                    self.ch_principal.setValue(d.balance)
                    self.ch_principal.blockSignals(b1)
                    if d.annual_interest_pct > 0.5:
                        b2 = self.ch_euribor.blockSignals(True)
                        self.ch_euribor.setValue(max(0.0, d.annual_interest_pct - self.ch_spread.value()))
                        self.ch_euribor.blockSignals(b2)
                    break

    def _refresh_mortgage_shock(self) -> None:
        from services.debt_optimizer import simulate_portuguese_mortgage_euribor_shock

        res = simulate_portuguese_mortgage_euribor_shock(
            principal=self.ch_principal.value(),
            remaining_years=self.ch_years.value(),
            current_euribor_pct=self.ch_euribor.value(),
            spread_pct=self.ch_spread.value(),
            early_amortization_eur=self.ch_amortization.value(),
            is_variable_rate=bool(self.ch_rate_type.currentData()),
        )
        self._mortgage_shock = res
        privacy = bool(getattr(self.app.theme, "privacy", False))
        self.ch_summary_lbl.setText(
            f"<b>Prestação atual (TAN {decimal_comma(res['base_tan_pct'], 2)}%):</b> {eur(res['base_monthly_payment'], privacy)}/mês  ·  "
            f"<b>Após amortizar {eur(res['early_amortization_eur'], privacy)}:</b> "
            f"{eur(res['monthly_payment_after_amort'], privacy)}/mês "
            f"(−{eur(res['monthly_relief_eur'], privacy)}/mês)<br>"
            f"<b>Comissão DL 74-A/2017 ({decimal_comma(res['early_amortization_fee_pct'])}%):</b> "
            f"{eur(res['early_amortization_fee_eur'], privacy)}  ·  "
            f"<b>Poupança líquida de juros:</b> <span style='color:{self.ink(GREEN).name()}; font-weight:700;'>"
            f"{eur(res['net_interest_saved_eur'], privacy)}</span>."
        )
        rows = list(res["shock_rows"])
        self.ch_shock_table.setRowCount(len(rows))
        for idx, row in enumerate(rows):
            delta_str = (
                "••••• €"
                if privacy
                else (
                    "0,00 €"
                    if abs(row.delta_monthly) < 0.01
                    else (f"+{eur(row.delta_monthly)}" if row.delta_monthly > 0 else eur(row.delta_monthly))
                )
            )
            vals = [
                row.label,
                f"{row.euribor_pct:.2f}%".replace(".", ","),
                f"{row.tan_pct:.2f}%".replace(".", ","),
                eur(row.monthly_payment, privacy),
                delta_str,
                eur(row.total_interest_remaining, privacy),
            ]
            for col, val in enumerate(vals):
                item = QTableWidgetItem(val)
                if col >= 1:
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                if col == 4 and not privacy:
                    if row.delta_monthly > 0.01:
                        item.setForeground(self.ink(RED))
                    elif row.delta_monthly < -0.01:
                        item.setForeground(self.ink(GREEN))
                self.ch_shock_table.setItem(idx, col, item)
            self.ch_shock_table.setRowHeight(idx, 34)
        total_h = self.ch_shock_table.horizontalHeader().height() + 34 * len(rows) + 10
        self.ch_shock_table.setMinimumHeight(max(220, total_h))
        self.ch_shock_table.setMaximumHeight(max(240, total_h + 12))

    @staticmethod
    def _rgba(color_value: str, alpha: int) -> str:
        color = QColor(str(color_value or BLUE))
        if not color.isValid():
            color = QColor(BLUE)
        return (
            f"rgba({color.red()},{color.green()},{color.blue()},"
            f"{max(0, min(255, int(alpha)))})"
        )

    def _refresh_projection_context(self) -> None:
        history = list(self.analytics_service.monthly_summary(4))
        completed = history[:-1] if len(history) > 1 else history
        usable = [row for row in completed[-3:] if safe_float(row.get("income")) > 0]
        if not usable:
            usable = [row for row in history if safe_float(row.get("income")) > 0][-3:]
        self._projection_context_months = len(usable)
        if not usable:
            self._projection_average_income = 0.0
            self._projection_average_savings = 0.0
            return
        self._projection_average_income = sum(
            safe_float(row.get("income")) for row in usable
        ) / len(usable)
        self._projection_average_savings = sum(
            safe_float(row.get("savings")) for row in usable
        ) / len(usable)

    def _projection_mode(self) -> str:
        return str(self.projection_mode.currentData() or "monthly")

    def _change_projection_mode(self) -> None:
        previous = self._projection_mode_cache
        if previous == "monthly":
            self._projection_monthly_amount = self.projection_slider.value()
        else:
            self._projection_single_amount = self.projection_slider.value()
        mode = self._projection_mode()
        self._projection_mode_cache = mode
        blocked = self.projection_slider.blockSignals(True)
        try:
            if mode == "single":
                self.projection_slider.setRange(0, 100_000)
                self.projection_slider.setSingleStep(250)
                self.projection_slider.setPageStep(2_500)
                self.projection_slider.setTickInterval(10_000)
                self.projection_slider.setValue(self._projection_single_amount)
                self.projection_amount_title.setText("Investimento único pretendido")
                self.projection_slider.setAccessibleDescription(
                    "Escolhe um investimento único entre zero e cem mil euros."
                )
            else:
                self.projection_slider.setRange(0, 5_000)
                self.projection_slider.setSingleStep(25)
                self.projection_slider.setPageStep(250)
                self.projection_slider.setTickInterval(500)
                self.projection_slider.setValue(self._projection_monthly_amount)
                self.projection_amount_title.setText("Reforço mensal pretendido")
                self.projection_slider.setAccessibleDescription(
                    "Escolhe entre zero e cinco mil euros por mês."
                )
        finally:
            self.projection_slider.blockSignals(blocked)
        self._update_projection()

    def _reset_projection(self) -> None:
        widgets = (
            self.projection_mode,
            self.projection_slider,
            self.projection_initial,
            self.projection_rate,
            self.projection_inflation,
            self.projection_tax,
            self.projection_fee,
            self.projection_years,
        )
        previous = [widget.blockSignals(True) for widget in widgets]
        try:
            self._projection_mode_cache = "monthly"
            self._projection_monthly_amount = 250
            self._projection_single_amount = 5_000
            self.projection_mode.setCurrentIndex(0)
            self.projection_slider.setRange(0, 5_000)
            self.projection_slider.setSingleStep(25)
            self.projection_slider.setPageStep(250)
            self.projection_slider.setTickInterval(500)
            self.projection_slider.setValue(250)
            self.projection_initial.setValue(0.0)
            self.projection_rate.setValue(5.0)
            self.projection_inflation.setValue(2.0)
            self.projection_tax.setValue(28.0)
            self.projection_fee.setValue(0.0)
            self.projection_years.setCurrentIndex(2)
            self.projection_amount_title.setText("Reforço mensal pretendido")
        finally:
            for widget, blocked in zip(widgets, previous):
                widget.blockSignals(blocked)
        self._update_projection()

    def _apply_projection_styles(self, effort_color: str) -> None:
        theme = self.app.theme
        primary = str(theme.primary_color)
        secondary = str(theme.secondary_color)
        self.projection_slider.setStyleSheet(
            "QSlider::groove:horizontal { height: 8px; "
            f"background: {theme.scroll_handle}; border-radius: 4px; }}"
            "QSlider::sub-page:horizontal { "
            "background: qlineargradient(x1:0,y1:0,x2:1,y2:0, "
            f"stop:0 {secondary}, stop:1 {primary}); border-radius: 4px; }}"
            "QSlider::add-page:horizontal { "
            f"background: {theme.scroll_handle}; border-radius: 4px; }}"
            "QSlider::handle:horizontal { "
            f"background: {theme.input_popup}; border: 2px solid {primary}; "
            "width: 20px; height: 20px; margin: -7px 0; border-radius: 10px; }"
        )
        self.projection_amount_label.setStyleSheet(
            f"color: {primary}; font-size: 20px; font-weight: 800;"
        )
        input_style = (
            "QDoubleSpinBox, QComboBox { "
            f"background: {theme.field}; color: {theme.field_text}; "
            f"border: 1.2px solid {theme.field_border}; }}"
        )
        for input_widget in (
            self.projection_mode,
            self.projection_initial,
            self.projection_rate,
            self.projection_inflation,
            self.projection_tax,
            self.projection_fee,
            self.projection_years,
        ):
            input_widget.setStyleSheet(input_style)
        self.projection_effort_label.setStyleSheet(
            "font-weight: 700; padding: 8px 11px; "
            f"background: {self._rgba(effort_color, 24)}; "
            f"border: 1px solid {self._rgba(effort_color, 68)}; "
            "border-radius: 10px;"
        )
        self.projection_effort.setStyleSheet(
            "QProgressBar { "
            f"border: 1px solid {theme.border}; border-radius: 8px; "
            f"background: {theme.scroll_handle}; color: {theme.text}; "
            "text-align: center; font-weight: 700; } "
            "QProgressBar::chunk { "
            f"background: {effort_color}; border-radius: 7px; }}"
        )
        self.projection_outcome.setStyleSheet(
            "font-weight: 700; padding: 8px 11px; "
            f"background: {self._rgba(GREEN, 20)}; "
            f"border: 1px solid {self._rgba(GREEN, 58)}; "
            "border-radius: 10px;"
        )

    def _update_projection_effort(self, amount: float) -> None:
        income = self._projection_average_income
        savings = self._projection_average_savings
        mode = self._projection_mode()
        income_pct = amount / income * 100.0 if income > 0 else 0.0
        savings_pct = amount / savings * 100.0 if savings > 0 else 0.0
        savings_months = amount / savings if savings > 0 else 0.0

        if amount <= 0:
            status, effort_color = "🧭 Define um valor de investimento", BLUE
        elif income <= 0:
            status, effort_color = "⚪ Sem histórico de rendimento suficiente", BLUE
        elif savings <= 0:
            status, effort_color = "🚨 Sem poupança média positiva disponível", RED
        elif mode == "single" and savings_months > 6:
            status, effort_color = "🚨 Exige mais de seis meses de poupança", RED
        elif mode == "single" and savings_months > 3:
            status, effort_color = "⚠️ Esforço único elevado", ORANGE
        elif mode == "single" and savings_months <= 1:
            status, effort_color = "✅ Esforço único confortável", GREEN
        elif mode == "single":
            status, effort_color = "🟦 Esforço único moderado", BLUE
        elif amount > savings * 1.25:
            status, effort_color = "🚨 Esforço acima da poupança disponível", RED
        elif amount > savings or income_pct > 25:
            status, effort_color = "⚠️ Esforço financeiro elevado", ORANGE
        elif amount <= savings * 0.5 and income_pct <= 10:
            status, effort_color = "✅ Esforço financeiro confortável", GREEN
        else:
            status, effort_color = "🟦 Esforço financeiro moderado", BLUE

        details: list[str] = []
        confidence_tone = (
            "positive"
            if self._projection_context_months >= 12
            else "neutral"
            if self._projection_context_months >= 6
            else "warning"
        )
        confidence_label = (
            "elevada"
            if self._projection_context_months >= 12
            else "moderada"
            if self._projection_context_months >= 6
            else "limitada"
        )
        self.projection_card.set_confidence_badge(
            f"Confiança {confidence_label} · "
            f"{self._projection_context_months} meses completos",
            confidence_tone,
        )
        if mode == "single" and savings > 0:
            details.append(f"{savings_months:.1f} meses de poupança".replace(".", ","))
        elif income > 0:
            details.append(f"{percent(income_pct)} do rendimento médio")
        if mode == "monthly" and savings > 0:
            details.append(f"{percent(savings_pct)} da poupança média")
        headline = status + (" · " + " · ".join(details) if details else "")

        if self._projection_context_months:
            months_label = (
                "mês completo"
                if self._projection_context_months == 1
                else "meses completos"
            )
            capacity = (
                f"Base: {self._projection_context_months} {months_label} · "
                f"rendimento {eur(income, self.app.theme.privacy)} · "
                f"poupança {eur(savings, self.app.theme.privacy)} · "
                + (
                    f"equivale a {savings_months:.1f} meses de poupança".replace(
                        ".", ","
                    )
                    if mode == "single" and savings > 0
                    else f"folga após reforço {eur(savings - amount, self.app.theme.privacy)}"
                )
            )
        else:
            capacity = (
                "Regista pelo menos um mês com rendimento para calcular o esforço."
            )
        self.projection_effort_label.setText(f"{headline}\n{capacity}")
        self.projection_effort_label.setAccessibleDescription(capacity)
        if mode == "single" and savings > 0:
            self.projection_effort.setValue(
                max(0, min(100, int(round(savings_months / 12.0 * 100))))
            )
            self.projection_effort.setFormat(
                f"{savings_months:.1f} meses de poupança".replace(".", ",")
            )
        else:
            self.projection_effort.setValue(
                max(0, min(100, int(round(income_pct)))) if income > 0 else 0
            )
            self.projection_effort.setFormat(
                f"{percent(income_pct)} do rendimento médio"
                if income > 0
                else "Sem base de rendimento"
            )
        self._apply_projection_styles(effort_color)

    def _update_projection(self) -> None:
        amount = float(self.projection_slider.value())
        annual_rate = self.projection_rate.value()
        mode = self._projection_mode()
        horizon_years = int(self.projection_years.currentData() or 5)
        projection = self.analytics_service.investment_projection(
            amount,
            annual_rate,
            horizon_years,
            mode=mode,
            initial_capital=self.projection_initial.value(),
            inflation_pct=self.projection_inflation.value(),
            tax_pct=self.projection_tax.value(),
            fee_pct=self.projection_fee.value(),
        )
        projection_coverage = dict(projection.get("data_coverage") or {})
        self.show_data_basis(self.projection_card, projection_coverage)
        amount_suffix = " / mês" if mode == "monthly" else " · único"
        self.projection_amount_label.setText(
            f"{eur(amount, self.app.theme.privacy)}{amount_suffix}"
        )
        self.projection_slider.setToolTip(
            ("Reforço mensal: " if mode == "monthly" else "Investimento único: ")
            + eur(amount, self.app.theme.privacy)
        )
        self.projection_chart.set_projection(projection)
        rows = list(projection.get("rows") or [])
        if rows:
            last = rows[-1]
            real_gain = safe_float(last.get("gain_real", last.get("gain")))
            real_gain_prefix = "+" if real_gain > 0 else ""
            real_return = safe_float(
                last.get("return_real_pct", last.get("return_pct"))
            )
            real_return_prefix = "+" if real_return > 0 else ""
            nominal_gain = safe_float(last.get("gain_nominal"))
            nominal_prefix = "+" if nominal_gain > 0 else ""
            self.projection_outcome.setText(
                f"🎯 Em {int(last.get('year', 5))} anos · euros de hoje: "
                f"{eur(last.get('projected_real', last.get('projected_base', 0)), self.app.theme.privacy)} · "
                f"contribuições equivalentes {eur(last.get('invested_real', 0), self.app.theme.privacy)} · "
                f"ganho real {real_gain_prefix}{eur(real_gain, self.app.theme.privacy)} "
                f"({real_return_prefix}{percent(real_return)})\n"
                f"Nominal: capital {eur(last.get('projected_nominal', 0), self.app.theme.privacy)} · "
                f"total entregue {eur(last.get('invested_nominal', last.get('invested', 0)), self.app.theme.privacy)} · "
                f"ganho {nominal_prefix}{eur(nominal_gain, self.app.theme.privacy)} "
                f"({percent(last.get('return_nominal_pct', 0))}).\n"
                f"Faixa: {eur(last.get('projected_pessimistic', 0), self.app.theme.privacy)} "
                f"a {eur(last.get('projected_optimistic', 0), self.app.theme.privacy)} · "
                f"custos acumulados {eur(last.get('fees_paid', 0), self.app.theme.privacy)} · "
                f"imposto estimado {eur(last.get('taxes_paid', 0), self.app.theme.privacy)}."
            )
        else:
            self.projection_outcome.setText("Sem projeção disponível.")
        self._update_projection_effort(amount)
        self._schedule_monte_carlo()

    def _schedule_monte_carlo(self) -> None:
        if hasattr(self, "_monte_carlo_timer"):
            self._monte_carlo_timer.start()

    def _update_monte_carlo(self) -> None:
        if not self.should_compute_card(self.monte_carlo_card):
            return
        amount = float(self.projection_slider.value())
        annual_rate = self.projection_rate.value()
        volatility = self.monte_carlo_volatility.value()
        years = int(self.monte_carlo_years.currentData() or 10)
        simulations = int(self.monte_carlo_simulations.currentData() or 1_000)
        target = self.monte_carlo_target.value()
        mode = self._projection_mode()
        initial_capital = self.projection_initial.value()
        inflation_pct = self.projection_inflation.value()
        tax_pct = self.projection_tax.value()
        fee_pct = self.projection_fee.value()
        correlation_pct = self.monte_carlo_correlation.value()
        weights = list(self._monte_carlo_asset_weights)
        points = self._monte_carlo_history_points

        if self._monte_carlo_task.is_running():
            self._monte_carlo_pending = True
            self._monte_carlo_task.cancel()
            return

        self._monte_carlo_pending = False

        # ``data_coverage_snapshot`` runs SQL, so it must never execute on the
        # worker thread: the analytics service holds the GUI-thread connection
        # (opened with ``check_same_thread=False``).  Capture the coverage on
        # this (GUI) thread and let the worker run the pure Monte Carlo math.
        from services.financial_intelligence import (
            monte_carlo_projection as build_monte_carlo_projection,
        )

        coverage = dict(
            self.analytics_service.data_coverage_snapshot(
                iso(add_months(date.today().replace(day=1), -24, 1)),
                iso(date.today()),
            )
        )

        def calc_fn():
            return build_monte_carlo_projection(
                amount,
                annual_rate,
                volatility,
                years,
                simulations=simulations,
                target=target,
                mode=mode,
                initial_capital=initial_capital,
                inflation_pct=inflation_pct,
                tax_pct=tax_pct,
                fee_pct=fee_pct,
                correlation_pct=correlation_pct,
                asset_weights=weights,
                history_points=points,
            ) | {"data_coverage": coverage}

        calc_fn.requires_sqlite_lock = False
        self._monte_carlo_task.start(calc_fn)

    def _on_monte_carlo_finished(self, _cancelled: bool) -> None:
        if getattr(self, "_monte_carlo_pending", False):
            self._monte_carlo_pending = False
            self._update_monte_carlo()

    def _on_monte_carlo_result(self, result: dict[str, Any]) -> None:
        monte_carlo_coverage = dict(result.get("data_coverage") or {})
        self.show_data_basis(self.monte_carlo_card, monte_carlo_coverage)
        self.monte_carlo_chart.set_data(result)
        confidence_label = str(result.get("confidence_label") or "Dados limitados")
        confidence_key = str(result.get("confidence") or "").casefold()
        self.monte_carlo_card.set_confidence_badge(
            f"Confiança · {confidence_label}",
            "positive"
            if "elev" in confidence_key or "high" in confidence_key
            else "neutral"
            if "moder" in confidence_key or "medium" in confidence_key
            else "warning",
        )
        rows = list(result.get("rows") or [])
        if not rows:
            self.monte_carlo_result.setText("Sem simulações disponíveis.")
            return
        final = rows[-1]
        probability = safe_float(result.get("probability_target"))
        tone = GREEN if probability >= 70 else ORANGE if probability >= 40 else RED
        self.monte_carlo_result.setStyleSheet(
            "font-weight: 700; padding: 8px 11px; "
            f"background: {self._rgba(tone, 24)}; "
            f"border: 1px solid {self._rgba(tone, 70)}; border-radius: 10px;"
        )
        self.monte_carlo_result.setText(
            f"🎯 Probabilidade de atingir {eur(result.get('target', 0), self.app.theme.privacy)}: "
            f"{percent(probability)} em {int(final.get('year', 0))} anos. "
            f"Mediana {eur(final.get('p50', 0), self.app.theme.privacy)} · "
            f"faixa P10–P90 {eur(final.get('p10', 0), self.app.theme.privacy)} a "
            f"{eur(final.get('p90', 0), self.app.theme.privacy)}.\n"
            f"Risco de terminar abaixo das contribuições reais: "
            f"{percent(result.get('probability_loss_real', 0))} · "
            f"drawdown mediano {percent(result.get('median_max_drawdown_pct', 0))} · "
            f"{result.get('confidence_label', '')}."
        )
        self.monte_carlo_method.setText(
            f"{result.get('data_warning', '')}\n{result.get('method_label', '')}"
        )

    def _on_monte_carlo_error(self, err: str) -> None:
        self.monte_carlo_result.setText(
            "Não foi possível calcular a simulação Monte Carlo."
        )

    def _reflow_cards(self) -> None:
        # Keep the distribution and holdings together. A narrow table must
        # still have room for the pinned name and a complete monetary amount.
        grid = self.holdings_grid
        columns = self._responsive_column_count(
            2, max(470, self.fontMetrics().height() * 26), 16
        )
        stacked = columns == 1
        position = (1, 0) if stacked else (0, 1)
        if grid.getItemPosition(grid.indexOf(self.table_card))[:2] != position:
            grid.removeWidget(self.table_card)
            grid.addWidget(self.table_card, *position)
            grid.setColumnStretch(1, 0 if stacked else 2)

    def _portfolio_section_groups(self) -> dict[str, tuple[GlassCard, ...]]:
        return {
            "portfolio": (
                self.chart_card,
                self.table_card,
                self.portfolio_contribution_card,
                self.evolution_card,
                self.quant_cockpit_card,
            ),
            "wealth": (self.net_worth_card, self.net_worth_bridge_card),
            "debt": (
                self.debt_optimizer_card,
                self.mortgage_shock_card,
            ),
            "projections": (
                self.projection_card,
                self.monte_carlo_card,
            ),
            "fire": (self.fire_card,),
        }

    def _apply_portfolio_section_visibility(self) -> None:
        section_key = getattr(self, "_active_portfolio_section", "portfolio")
        for group_key, cards in self._portfolio_section_groups().items():
            show = section_key in ("all", group_key)
            for card in cards:
                if card is not None:
                    card.setVisible(show and self.card_should_show(card))
        self.updateGeometry()
        sync = getattr(self.app, "sync_content_size", None)
        if callable(sync):
            sync()

    def _set_portfolio_section(self, section_key: str, *, persist: bool = True) -> None:
        if section_key not in self.section_buttons:
            section_key = "portfolio"
        self._active_portfolio_section = section_key
        if persist:
            try:
                self.repo.set_setting("portfolio_active_section", section_key)
            except Exception:
                pass
        for key, btn in self.section_buttons.items():
            is_active = key == section_key
            btn.setChecked(is_active)
            btn.setProperty("active", "true" if is_active else "false")
            self._repolish(btn)
        self._apply_portfolio_section_visibility()
        if persist and section_key in ("portfolio", "all") and not getattr(self, "_quant_metrics", None):
            self._refresh_quant_cockpit()

    def apply_card_preferences(self) -> None:
        super().apply_card_preferences()
        if hasattr(self, "section_buttons"):
            self._apply_portfolio_section_visibility()

    def update_export_privacy_labels(self) -> None:
        super().update_export_privacy_labels()
        # Inactive pages refresh lazily. Mask provenance before the next navigation.
        if self.app.theme.privacy and hasattr(self, "valuation_coverage"):
            QToolTip.hideText()
            if self.app.stack.currentWidget() is not self:
                # The frozen viewport shares this model. Drop both private
                # text and numeric sort roles until the lazy page refresh.
                self.table.setRowCount(0)
            self.valuation_coverage.setText("Avaliações · dados ocultos")
            self.valuation_coverage.setToolTip("")
            self.valuation_coverage.setAccessibleDescription("")
            for index in range(self.summary.count()):
                card = self.summary.itemAt(index).widget()
                if card is not None:
                    card.setToolTip("")
                    card.setAccessibleDescription("")

    def _refresh_portfolio_concentration(self, positions: list[dict[str, Any]]) -> None:
        if self.app.theme.privacy:
            self.portfolio_concentration.setText("Concentração da carteira · dados ocultos")
            self.portfolio_concentration.show()
            return

        grouped: dict[int | tuple[str, str], tuple[str, float]] = {}
        for position in positions:
            value = safe_float(position["value"])
            if value <= 0:
                continue
            company = self._holding_company_identities.get(position["entity_id"])
            key = company or position["id"]
            previous = grouped.get(key)
            if previous is not None and company is not None:
                grouped[key] = (" · ".join(company), previous[1] + value)
            else:
                grouped[key] = (position["label"], value)

        if not grouped:
            self.portfolio_concentration.clear()
            self.portfolio_concentration.hide()
            return

        ordered = sorted(grouped.values(), key=lambda entry: entry[1], reverse=True)
        total = fsum(value for _, value in ordered)
        label, largest = ordered[0]
        summary = f"Maior posição · {label} ({percent(largest / total * 100)})"
        leading = ordered[:3]
        if len(leading) > 1:
            weight = fsum(value for _, value in leading) / total * 100
            summary += f"\n{len(leading)} maiores posições · {percent(weight)}"
        self.portfolio_concentration.setText(summary)
        self.portfolio_concentration.show()

    def refresh(self):
        rows = self.repo.holdings()
        valuations = self.repo.holding_valuations() if rows else {}
        self._holding_company_identities = self.repo.holding_company_identities() if rows else {}
        self._holding_rows = list(rows)
        self._holdings_by_id = {
            int(row_get(row, "id") or 0): row
            for row in rows
            if int(row_get(row, "id") or 0) > 0
        }
        self._holdings_by_stable_id = {
            str(row_get(row, "stable_id") or ""): row
            for row in rows
            if str(row_get(row, "stable_id") or "").strip()
        }
        liabilities = self.repo.liabilities()
        net_worth = self.analytics_service.net_worth_snapshot()
        performance = portfolio_performance_attribution(rows)
        self._portfolio_performance = dict(performance)
        attribution_by_id = {
            int(item.get("id", 0) or 0): item for item in performance.get("rows", [])
        }
        cost = safe_float(performance.get("total_cost_basis"))
        fees = safe_float(performance.get("total_fees"))
        gross_gain = safe_float(performance.get("gross_gain"))
        gain = safe_float(performance.get("net_gain"))
        gross_return_value = performance.get("gross_return_pct")
        return_value = performance.get("net_return_pct")
        gross_ret = safe_float(gross_return_value)
        ret = safe_float(return_value)
        performance_available = return_value is not None
        performance_coverage = safe_float(performance.get("data_coverage_pct"))
        self.clear_summary()
        cards = [
            (
                "Património líquido",
                eur(net_worth.get("net_worth", 0), self.app.theme.privacy),
                "",
                GREEN if safe_float(net_worth.get("net_worth")) >= 0 else RED,
                "💎",
                "Ativos menos passivos",
            ),
            (
                "Ativos totais",
                eur(net_worth.get("total_assets", 0), self.app.theme.privacy),
                "",
                BLUE,
                "📈",
                "Contas e investimentos",
            ),
            (
                "Passivos",
                eur(net_worth.get("total_liabilities", 0), self.app.theme.privacy),
                (
                    f"{percent(net_worth.get('debt_ratio_pct', 0), self.app.theme.privacy)} dos ativos"
                    if safe_float(net_worth.get("total_liabilities")) > 0
                    else ""
                ),
                RED if safe_float(net_worth.get("total_liabilities")) > 0 else GREEN,
                "🧾",
            ),
            (
                "Ganho líquido da carteira",
                eur(gain, self.app.theme.privacy) if performance_available else "—",
                (
                    percent(ret, self.app.theme.privacy)
                    + (
                        f" · só {percent(performance_coverage, self.app.theme.privacy)} dos dados"
                        if performance_coverage < 99.95
                        else ""
                    )
                    if performance_available
                    else "Confirma o capital investido e o câmbio de aquisição para calcular"
                ),
                GREEN
                if performance_available and gain >= 0
                else RED
                if performance_available
                else BLUE,
                "↕",
            ),
        ]
        summary_cards = []
        for i, m in enumerate(cards):
            card = MetricCard(*m)
            summary_cards.append(card)
            self.summary.addWidget(card, 0, i)
        self.reflow_responsive_grid(self.summary)

        # Financial independence uses up to 12 complete observed months. The
        # current partial month is excluded and no synthetic expense is inserted.
        complete_months = self.analytics_service.monthly_summary(13)
        investable_capital = max(
            0.0,
            safe_float(net_worth.get("liquid_assets"))
            + safe_float(net_worth.get("investment_assets"))
            - safe_float(net_worth.get("total_liabilities")),
        )
        fire = build_financial_independence_outlook(
            complete_months,
            investable_capital=investable_capital,
            annual_rate_pct=self.projection_rate.value(),
            inflation_pct=self.projection_inflation.value(),
            tax_pct=self.projection_tax.value(),
            contribution_fee_pct=self.projection_fee.value(),
        )
        prog_pct = (
            min(100, max(0, round(safe_float(fire.get("progress_pct")))))
            if fire.get("available")
            else 0
        )
        self.fire_progress.setValue(prog_pct)
        self.fire_progress.setFormat(
            f"{prog_pct}% do objetivo"
            if fire.get("available")
            else "Dados insuficientes"
        )
        self.fire_progress.setStyleSheet(
            f"QProgressBar {{ border: 1px solid {self.app.theme.border}; border-radius: 12px; background: {self.app.theme.bg1}; text-align: center; color: {self.app.theme.text}; font-weight: bold; }} QProgressBar::chunk {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {ORANGE}, stop:1 {YELLOW}); border-radius: 11px; }}"
        )

        if not fire.get("available"):
            self.fire_lbl.setText(
                "<h3 style='margin-bottom: 4px;'>Estimativa ainda indisponível</h3>"
                f"<p style='margin-top: 0;'>{fire.get('reason')} "
                f"Meses completos encontrados: <b>{int(fire.get('months_used', 0))}</b>. "
                "Não foi criado qualquer valor de despesas artificial.</p>"
            )
        elif prog_pct < 25:
            badge = "🥉"
        elif prog_pct < 50:
            badge = "🥈"
        elif prog_pct < 90:
            badge = "🥇"
        else:
            badge = "💎"

        if fire.get("available") and investable_capital >= safe_float(
            fire.get("target")
        ):
            txt = (
                f"<h3 style='color: {self.ink(GREEN).name()};'>Atingiste o objetivo estimado de independência financeira! 💎🏆</h3>"
                f"<p>O capital investível líquido de <b>{eur(investable_capital, self.app.theme.privacy)}</b> "
                f"cobre o objetivo de {eur(fire.get('target', 0), self.app.theme.privacy)}, "
                f"calculado com uma retirada anual de {percent(fire.get('withdrawal_rate_pct', 4))}.</p>"
            )
            if not getattr(self, "_confetti_shown", False):
                self.app.show_confetti()
                self._confetti_shown = True
        elif fire.get("available"):
            months_to_target = fire.get("months_to_target")
            if months_to_target is not None:
                years = int(months_to_target) // 12
                remaining_months = int(months_to_target) % 12
                horizon = (
                    f"{years} ano(s) e {remaining_months} mês(es)"
                    if remaining_months
                    else f"{years} ano(s)"
                )
                projection_text = f"projeção aproximada: <b>{horizon}</b>"
            else:
                projection_text = "sem data projetável enquanto a poupança média mensal não for positiva"
            txt = (
                "<h3 style='margin-bottom: 4px;'>Objetivo estimado: "
                f"<span style='color: #F59E0B;'>{eur(fire.get('target', 0), self.app.theme.privacy)}</span> {badge}</h3>"
                f"<p style='margin-top: 0;'>Capital investível líquido atual: "
                f"<b>{eur(investable_capital, self.app.theme.privacy)}</b> · {projection_text}. "
                f"Base: {int(fire.get('months_used', 0))} meses completos "
                f"({fire.get('period_start')} a {fire.get('period_end')}, confiança {fire.get('confidence')}), "
                f"despesa média {eur(fire.get('average_expenses', 0), self.app.theme.privacy)}/mês, "
                f"poupança média {eur(fire.get('average_savings', 0), self.app.theme.privacy)}/mês "
                f"e retorno real líquido estimado de {percent(fire.get('annual_real_rate_pct', 0))}/ano.</p>"
            )
        if fire.get("available"):
            self.fire_lbl.setText(txt)

        colours = [GREEN, BLUE, PURPLE, ORANGE, PINK, TEAL, YELLOW, MINT]
        donut_data = []
        holding_name_counts: dict[str, int] = {}
        for holding_row in rows:
            base_name = str(
                row_get(holding_row, "name")
                or row_get(holding_row, "asset_class")
                or "Investimento"
            )
            holding_name_counts[base_name] = holding_name_counts.get(base_name, 0) + 1
        for i, r in enumerate(rows):
            rate = safe_float(row_get(r, "exchange_rate", 1.0), 1.0)
            if rate <= 0:
                rate = 1.0
            value = safe_float(r["value"]) * rate
            if value > 0:
                label = str(r["name"] or r["asset_class"] or "Investimento")
                if holding_name_counts.get(label, 0) > 1:
                    label = (
                        f"{label} · {str(row_get(r, 'account') or 'Manual')} "
                        f"#{int(row_get(r, 'id') or 0)}"
                    )
                donut_data.append(
                    {
                        "id": int(row_get(r, "id") or 0),
                        "entity_id": str(row_get(r, "stable_id") or ""),
                        "label": label,
                        "value": value,
                        "color": colours[i % len(colours)],
                    }
                )
        self.investment_donut.set_data(donut_data)
        self._refresh_portfolio_concentration(donut_data)
        coverage, explanation = valuation_coverage(
            donut_data, valuations, today=date.today(), privacy=self.app.theme.privacy
        )
        self.valuation_coverage.setText(coverage)
        self.valuation_coverage.setToolTip(explanation)
        self.valuation_coverage.setAccessibleDescription(explanation)
        fee_impact = safe_float(performance.get("fee_impact_pp"))
        fee_impact_text = (
            "••• p.p."
            if self.app.theme.privacy
            else f"−{abs(fee_impact):.1f}".replace(".", ",") + " p.p."
        )
        if performance_available:
            performance_text = (
                f"Capital conhecido {eur(cost, self.app.theme.privacy)} + comissões "
                f"{eur(fees, self.app.theme.privacy)} · ganho bruto "
                f"{eur(gross_gain, self.app.theme.privacy)} ({percent(gross_ret, self.app.theme.privacy)}) · "
                f"ganho líquido {eur(gain, self.app.theme.privacy)} ({percent(ret, self.app.theme.privacy)}) · "
                f"diferença bruto/líquido (bases distintas) {fee_impact_text} · "
                f"comissões/custo {percent(performance.get('fees_pct_of_cost', 0), self.app.theme.privacy)}"
            )
        else:
            performance_text = (
                "Rentabilidade não disponível: nenhum ativo tem capital investido "
                "conhecido e superior a zero."
            )
        self.holdings_summary.setToolTip(
            f"Cobertura do custo de aquisição: {percent(performance_coverage, self.app.theme.privacy)} · "
            f"{performance_text}"
        )
        self.holdings_summary.setText(
            performance_text
            if not performance_available
            else f"Investiste {eur(cost, self.app.theme.privacy)} e pagaste "
            f"{eur(fees, self.app.theme.privacy)} em comissões."
            + (
                " Falta o custo de alguns ativos."
                if safe_float(performance_coverage) < 99.95
                else ""
            )
        )
        self._refresh_received_dividends()
        self.portfolio_contribution_chart.set_data(performance)
        self.net_worth_chart.set_data(net_worth)
        hist_nw = self.analytics_service.historical_net_worth_series(24)
        self.historical_net_worth_chart.set_data(hist_nw)
        if self._net_worth_view_mode == "auto":
            self._set_net_worth_view("auto", auto_points=int(hist_nw.get("point_count") or 0))
        else:
            self._set_net_worth_view(self._net_worth_view_mode)
        quality = dict(net_worth.get("data_quality") or {})
        unknown_count = len(quality.get("unknown_accounts") or [])
        linked_count = len(quality.get("linked_holdings") or [])
        if not self.app.theme.privacy:
            account_count = len(net_worth.get("account_rows") or [])
            reference = f"Cálculo em {date.today():%d/%m/%Y} · registos locais"
            balances = (
                f"{account_count - unknown_count}/{account_count} contas com saldo de referência."
                if account_count else "Sem contas registadas."
            )
            assets = (
                f"{balances} Ativos ligados a contas contam apenas na conta.\n"
                f"Distribuição dos investimentos · {coverage}"
            )
            debt = "Dívidas registadas e saldos negativos das contas."
            for card, info in zip(summary_cards, (
                f"{assets}\n{debt}", assets, debt,
                f"Custo de aquisição conhecido · {percent(performance_coverage)}\n{coverage}",
            )):
                hint = f"{reference}\n{info}"
                card.setToolTip(hint)
                card.setAccessibleDescription(hint)
        self.net_worth_status.setText(
            f"<b>Liquidez:</b> {eur(net_worth.get('liquid_assets', 0), self.app.theme.privacy)} · "
            f"<b>Investimentos:</b> {eur(net_worth.get('investment_assets', 0), self.app.theme.privacy)} · "
            f"<b>Objetivos:</b> {eur(net_worth.get('goal_assets', 0), self.app.theme.privacy)} · "
            f"<b>Prestação mensal das dívidas:</b> "
            f"{eur(net_worth.get('monthly_debt_payment', 0), self.app.theme.privacy)} · "
            f"<b>Juro médio ponderado:</b> {percent(net_worth.get('weighted_interest_pct', 0), self.app.theme.privacy)}<br>"
            f"<b>Qualidade do património:</b> {quality.get('label', 'Parcial')} "
            f"({percent(quality.get('score_pct', 0), self.app.theme.privacy)}) · {'•••' if self.app.theme.privacy else unknown_count} conta(s) sem "
            f"saldo de referência · {'•••' if self.app.theme.privacy else linked_count} ativo(s) sem dupla contagem."
        )
        self.liability_table.clearContents()
        self.liability_table.setRowCount(len(liabilities))
        for liability_row, liability in enumerate(liabilities):
            values = [
                row_get(liability, "id"),
                row_get(liability, "name"),
                row_get(liability, "liability_type"),
                row_get(liability, "account"),
                eur(row_get(liability, "balance"), self.app.theme.privacy),
                percent(row_get(liability, "interest_rate")),
                eur(row_get(liability, "monthly_payment"), self.app.theme.privacy),
            ]
            for column, value in enumerate(values):
                item = QTableWidgetItem(str(value))
                if column >= 4:
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                if column in (4, 5):
                    item.setForeground(self.ink(RED))
                self.liability_table.setItem(liability_row, column, item)
        self._refresh_net_worth_bridge()
        self._refresh_quant_cockpit()
        self._refresh_debt_optimizer(liabilities)
        self._refresh_mortgage_shock()
        evolution_rows = self.repo.investment_evolution()
        self._monte_carlo_history_points = len(evolution_rows)
        def _rate_val(item: Any) -> float:
            try:
                r = float(row_get(item, "exchange_rate", 1.0) or 1.0)
                return r if r > 0 else 1.0
            except (TypeError, ValueError):
                return 1.0

        self._monte_carlo_asset_weights = [
            max(0.0, safe_float(row_get(row, "value")) * _rate_val(row))
            for row in rows
            if safe_float(row_get(row, "value")) > 0
        ]
        self.investment_evolution.set_data(
            evolution_rows,
            ret if performance_available else gross_ret,
        )
        self._refresh_projection_context()
        self._update_projection()

        previous_id = self.selected_id()
        portfolio_value = fsum(item["value"] for item in donut_data)
        privacy = self.app.theme.privacy
        self.table.clearContents()
        self.table.setRowCount(len(rows))
        self.show_empty_state(self.holdings_empty, self.table, not rows)
        for widget in (self.holdings_summary, self.compact_holdings):
            widget.setVisible(bool(rows))
        for row, r in enumerate(rows):
            attribution = attribution_by_id.get(int(r["id"]), {})
            row_available = bool(attribution.get("performance_available"))
            row_gain = safe_float(attribution.get("net_gain"))
            row_return = safe_float(attribution.get("net_return_pct"))
            contribution = safe_float(attribution.get("contribution_pp"))
            curr = str(row_get(r, "currency", "EUR") or "EUR").strip().upper()
            rate = _rate_val(r)
            val_eur = safe_float(attribution.get("current_value", safe_float(r["value"]) * rate))
            cost_eur = safe_float(attribution.get("cost_basis", safe_float(r["cost_basis"]) * rate))
            fees_eur = safe_float(attribution.get("fees", safe_float(row_get(r, "fees")) * rate))
            weight = 100 * max(0.0, val_eur) / portfolio_value if portfolio_value > 0 else None
            return_label = percent(row_return, privacy)
            if not privacy and row_return > 0 and return_label != percent(0):
                return_label = "+" + return_label
            vals = [
                r["id"],
                "Dados ocultos" if self.app.theme.privacy else r["name"],
                "Dados ocultos" if self.app.theme.privacy else r["asset_class"],
                "Dados ocultos" if self.app.theme.privacy else r["account"],
                table_eur(val_eur, privacy),
                table_eur(cost_eur, privacy) if row_available else "—",
                table_eur(fees_eur, privacy),
                table_eur(row_gain, privacy, signed=True) if row_available else "—",
                return_label if row_available else "—",
                (
                    "••• p.p."
                    if self.app.theme.privacy
                    else f"{contribution:+.1f}".replace(".", ",") + " p.p."
                )
                if row_available
                else "—",
                percent(weight, privacy) if weight is not None else "—",
            ]
            measures = (val_eur, cost_eur, fees_eur, row_gain, row_return, contribution, weight)
            for col, val in enumerate(vals):
                item = QTableWidgetItem(str(val))
                if col >= 4:
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                    if not privacy and val != "—":
                        item.set_sort_value(measures[col - 4])
                if col in (7, 8, 9) and row_available and row_gain and not privacy:
                    item.setForeground(self.ink(self.app.theme.positive if row_gain > 0 else self.app.theme.negative))
                if col == 1 and not privacy:
                    item.setToolTip(escape(str(val)))
                if col == 4:
                    source, as_of = valuations.get(
                        str(row_get(r, "stable_id") or ""), ("manual", "")
                    )
                    origin = "Valor do extrato" if source == "statement" else "Valor manual"
                    if as_of:
                        stamp = (
                            "data oculta" if self.app.theme.privacy
                            else date.fromisoformat(as_of).strftime("%d/%m/%Y")
                        )
                    else:
                        stamp = "data desconhecida"
                    tooltip = f"{origin} · {stamp}"
                    if curr != "EUR":
                        val_str = (
                            "••••" if self.app.theme.privacy
                            else f"{format_eur_number(safe_float(r['value']))}"
                        )
                        fx = "••••" if self.app.theme.privacy else f"{decimal_comma(rate, 4)}"
                        tooltip += f"\n{val_str} {curr} (câmbio: {fx})"
                    item.setToolTip(tooltip)
                    item.setData(Qt.ItemDataRole.AccessibleDescriptionRole, tooltip)
                self.table.setItem(row, col, item)
        self.table.fit_content(self.page_density)
        if previous_id is not None:
            self._select_id(previous_id)

    def selected_id(self) -> Optional[int]:
        row = self.table.currentRow()
        item = self.table.item(row, 0) if row >= 0 else None
        # BUG-UI-03: seleção vazia ou texto não numérico devolve None em vez
        # de crashar com ValueError (os callers já verificam None).
        try:
            return int(item.text()) if item else None
        except (AttributeError, TypeError, ValueError):
            return None

    def _open_selected_holding_detail(self) -> None:
        holding = getattr(self, "_holdings_by_id", {}).get(self.selected_id())
        if holding is not None:
            self.investment_donut.open_detail({
                "id": row_get(holding, "id"),
                "entity_id": row_get(holding, "stable_id"),
                "label": row_get(holding, "name"),
            })

    def _company_analysis_section(self, item: dict) -> CompanyAnalysisSection | None:
        if self.app.theme.privacy:
            return None
        holding = self._holdings_by_id.get(int(item.get("id") or 0))
        if holding is None or not is_stock_asset_class(row_get(holding, "asset_class")):
            return None
        identity = self._holding_company_identities.get(str(row_get(holding, "stable_id") or ""))
        return CompanyAnalysisSection(self.repo, identity, str(row_get(holding, "name") or ""))

    def _holding_detail_payload(self, item: dict) -> dict:
        name = str(item.get("label") or item.get("name") or "Investimento")
        holding_id = int(item.get("id", 0) or 0)
        holding = getattr(self, "_holdings_by_id", {}).get(holding_id)
        if holding is None:
            return {
                "title": "Distribuição dos investimentos",
                "subtitle": name,
            }
        attribution = next(
            (
                dict(row)
                for row in getattr(
                    self,
                    "_portfolio_performance",
                    {},
                ).get("rows", [])
                if int(row.get("id", 0) or 0) == holding_id
            ),
            {},
        )
        value = safe_float(attribution.get("current_value", row_get(holding, "value")))
        cost = safe_float(attribution.get("cost_basis", row_get(holding, "cost_basis")))
        fees = safe_float(attribution.get("fees", row_get(holding, "fees")))
        performance_available = bool(attribution.get("performance_available"))
        gross_gain = (
            safe_float(attribution.get("gross_gain"), value - cost)
            if performance_available
            else None
        )
        gain = (
            safe_float(attribution.get("net_gain"), value - cost - fees)
            if performance_available
            else None
        )
        net_return = safe_float(attribution.get("net_return_pct"))
        contribution = safe_float(attribution.get("contribution_pp"))
        return {
            "icon": "📈",
            "title": "Detalhe do investimento",
            "subtitle": name,
            "explanation": (
                "O ganho bruto compara valor atual e capital investido. O ganho "
                "líquido também deduz as comissões registadas; a contribuição "
                "mostra o impacto deste ativo na rentabilidade total."
                if performance_available
                else "A rentabilidade fica indisponível porque o custo de aquisição "
                "não foi confirmado. O valor atual continua incluído na carteira."
            ),
            "metrics": [
                {
                    "label": "Valor atual",
                    "value": eur(value, self.app.theme.privacy),
                    "tone": (
                        "positive"
                        if performance_available and safe_float(gain) >= 0
                        else "negative"
                        if performance_available
                        else "neutral"
                    ),
                },
                {
                    "label": "Capital investido",
                    "value": (
                        eur(cost, self.app.theme.privacy)
                        if performance_available
                        else "—"
                    ),
                    "tone": "neutral",
                },
                {
                    "label": "Comissões",
                    "value": eur(fees, self.app.theme.privacy),
                    "tone": "warning" if fees > 0 else "neutral",
                },
                {
                    "label": "Ganho bruto",
                    "value": (
                        eur(gross_gain, self.app.theme.privacy)
                        if performance_available
                        else "—"
                    ),
                    "tone": (
                        "positive"
                        if performance_available and safe_float(gross_gain) >= 0
                        else "negative"
                        if performance_available
                        else "neutral"
                    ),
                },
                {
                    "label": "Ganho líquido",
                    "value": (
                        eur(gain, self.app.theme.privacy)
                        if performance_available
                        else "—"
                    ),
                    "tone": (
                        "positive"
                        if performance_available and safe_float(gain) >= 0
                        else "negative"
                        if performance_available
                        else "neutral"
                    ),
                },
                {
                    "label": "Rentabilidade líquida",
                    "value": percent(net_return) if performance_available else "—",
                    "tone": (
                        "positive"
                        if performance_available and safe_float(gain) >= 0
                        else "negative"
                        if performance_available
                        else "neutral"
                    ),
                },
                {
                    "label": "Contribuição",
                    "value": (
                        f"{contribution:+.1f}".replace(".", ",") + " p.p."
                        if performance_available
                        else "—"
                    ),
                    "tone": (
                        "positive"
                        if performance_available and contribution >= 0
                        else "negative"
                        if performance_available
                        else "neutral"
                    ),
                },
            ],
            "rows_title": "Classificação",
            "rows": [
                {
                    "date": "Ativo",
                    "title": str(row_get(holding, "asset_class") or "Sem tipo"),
                    "subtitle": str(row_get(holding, "account") or "Sem conta"),
                    "value": percent(
                        value
                        / max(
                            1.0,
                            sum(
                                safe_float(row_get(row, "value"))
                                for row in getattr(self, "_holding_rows", [])
                            ),
                        )
                        * 100
                    ),
                    "tone": "neutral",
                }
            ],
        }

    def _portfolio_contribution_detail_payload(
        self,
        item: dict,
    ) -> dict:
        name = str(item.get("name") or "Investimento")
        performance_available = bool(item.get("performance_available"))
        net_gain = safe_float(item.get("net_gain"))
        contribution = safe_float(item.get("contribution_pp"))
        return {
            "icon": "🧭",
            "title": "Contribuição para a carteira",
            "subtitle": (
                f"{name} · {item.get('asset_class', 'Outro')} · "
                f"{item.get('account', 'Manual')}"
            ),
            "explanation": (
                "A contribuição em pontos percentuais é o ganho líquido deste "
                "ativo dividido pelo capital total comprometido na carteira. "
                "A soma de todos os ativos coincide com a rentabilidade líquida "
                "ponderada."
                if performance_available
                else "O valor atual é conhecido, mas não existe um custo de aquisição "
                "válido. Este ativo fica fora da rentabilidade percentual."
            ),
            "metrics": [
                {
                    "label": "Valor atual",
                    "value": eur(
                        item.get("current_value", 0),
                        self.app.theme.privacy,
                    ),
                    "tone": "neutral",
                },
                {
                    "label": "Capital + comissões",
                    "value": (
                        eur(item.get("cash_invested", 0), self.app.theme.privacy)
                        if performance_available
                        else "—"
                    ),
                    "tone": "neutral",
                },
                {
                    "label": "Comissões",
                    "value": eur(
                        item.get("fees", 0),
                        self.app.theme.privacy,
                    ),
                    "tone": (
                        "warning" if safe_float(item.get("fees")) > 0 else "neutral"
                    ),
                },
                {
                    "label": "Ganho líquido",
                    "value": (
                        eur(net_gain, self.app.theme.privacy)
                        if performance_available
                        else "—"
                    ),
                    "tone": (
                        "positive"
                        if performance_available and net_gain >= 0
                        else "negative"
                        if performance_available
                        else "neutral"
                    ),
                },
                {
                    "label": "Rentabilidade do ativo",
                    "value": (
                        percent(item.get("net_return_pct", 0))
                        if performance_available
                        else "—"
                    ),
                    "tone": (
                        "positive"
                        if performance_available and net_gain >= 0
                        else "negative"
                        if performance_available
                        else "neutral"
                    ),
                },
                {
                    "label": "Contribuição total",
                    "value": (
                        f"{contribution:+.1f}".replace(".", ",") + " p.p."
                        if performance_available
                        else "—"
                    ),
                    "tone": (
                        "positive"
                        if performance_available and contribution >= 0
                        else "negative"
                        if performance_available
                        else "neutral"
                    ),
                },
            ],
        }

    def _select_contribution_holding(self, item: dict) -> None:
        holding_id = int(item.get("id", 0) or 0)
        if holding_id:
            self._select_id(holding_id)

    def _select_holding_item(self, item: dict) -> None:
        holding_id = int(item.get("id", 0) or 0)
        if holding_id:
            self._select_id(holding_id)

    def _net_worth_detail_payload(self, _item: dict) -> dict:
        data = self.analytics_service.net_worth_snapshot()
        net = safe_float(data.get("net_worth"))
        quality = dict(data.get("data_quality") or {})
        return {
            "icon": "💎",
            "title": "Património completo",
            "subtitle": "Ativos, passivos e património líquido",
            "explanation": (
                "O património líquido resulta dos ativos disponíveis menos "
                "todas as dívidas registadas. Os saldos de referência e as ligações "
                "a ativos monetários determinam a qualidade do total."
            ),
            "metrics": [
                {
                    "label": "Ativos",
                    "value": eur(data.get("total_assets", 0), self.app.theme.privacy),
                    "tone": "positive",
                },
                {
                    "label": "Passivos",
                    "value": eur(
                        data.get("total_liabilities", 0),
                        self.app.theme.privacy,
                    ),
                    "tone": "negative",
                },
                {
                    "label": "Património líquido",
                    "value": eur(net, self.app.theme.privacy),
                    "tone": "positive" if net >= 0 else "negative",
                },
                {
                    "label": "Rácio de dívida",
                    "value": percent(data.get("debt_ratio_pct", 0)),
                    "tone": "warning",
                },
                {
                    "label": "Qualidade dos dados",
                    "value": (
                        f"{quality.get('label', 'Parcial')} · "
                        f"{percent(quality.get('score_pct', 0))}"
                    ),
                    "tone": (
                        "positive"
                        if safe_float(quality.get("score_pct")) >= 90
                        else "warning"
                    ),
                },
            ],
        }

    def _select_id(self, hid: int) -> None:
        for r in range(self.table.rowCount()):
            item = self.table.item(r, 0)
            if item and item.text() == str(hid):
                self.table.selectRow(r)
                self.table.scrollToItem(item, QAbstractItemView.PositionAtCenter)
                break

    def add_holding(self):
        d = HoldingDialog(self.app)
        if d.exec() == QDialog.Accepted:
            data = d.get_data()
            if not data["name"]:
                QMessageBox.warning(self, APP_TITLE, "Indica o nome do investimento.")
                return
            if data["cost_basis_known"] and data["cost"] <= 0:
                QMessageBox.warning(
                    self,
                    APP_TITLE,
                    "Se conheces o capital investido, indica um valor superior a zero. "
                    "Caso contrário, desmarca essa opção.",
                )
                return
            try:
                self.repo.add_holding(
                    data["name"],
                    data["asset_class"],
                    data["account"],
                    data["value"],
                    data["cost"],
                    data["notes"],
                    fees=data["fees"],
                    cost_basis_known=data["cost_basis_known"],
                    linked_account=data["linked_account"],
                    currency=data["currency"],
                    exchange_rate=data["exchange_rate"],
                    acquisition_date=data.get("acquisition_date", ""),
                    jurisdiction=data.get("jurisdiction", "PT"),
                    valuation_source=data.get("valuation_source"),
                    valuation_date=data.get("valuation_date", ""),
                    company_ticker=data.get("company_ticker"),
                    company_exchange=data.get("company_exchange"),
                )
                self.app.notify_data_changed("Investimento adicionado.")
            except Exception as exc:
                log_exception("PortfolioPage.add_holding", exc)
                QMessageBox.critical(
                    self, APP_TITLE, f"Erro ao adicionar investimento: {exc}"
                )

    def edit_selected(self):
        hid = self.selected_id()
        if not hid:
            QMessageBox.information(self, APP_TITLE, "Seleciona um investimento.")
            return
        holding = self.repo.holding_by_id(hid)
        if not holding:
            QMessageBox.warning(
                self, APP_TITLE, "Não encontrei o investimento selecionado."
            )
            self.refresh()
            return
        d = HoldingDialog(self.app, holding)
        if d.exec() == QDialog.Accepted:
            data = d.get_data()
            if not data["name"]:
                QMessageBox.warning(self, APP_TITLE, "Indica o nome do investimento.")
                return
            if data["cost_basis_known"] and data["cost"] <= 0:
                QMessageBox.warning(
                    self,
                    APP_TITLE,
                    "Se conheces o capital investido, indica um valor superior a zero. "
                    "Caso contrário, desmarca essa opção.",
                )
                return
            try:
                self.repo.update_holding(
                    hid,
                    data["name"],
                    data["asset_class"],
                    data["account"],
                    data["value"],
                    data["cost"],
                    data["notes"],
                    fees=data["fees"],
                    cost_basis_known=data["cost_basis_known"],
                    linked_account=data["linked_account"],
                    currency=data["currency"],
                    exchange_rate=data["exchange_rate"],
                    acquisition_date=data.get("acquisition_date", ""),
                    jurisdiction=data.get("jurisdiction", "PT"),
                    valuation_source=data.get("valuation_source"),
                    valuation_date=data.get("valuation_date", ""),
                    company_ticker=data.get("company_ticker"),
                    company_exchange=data.get("company_exchange"),
                )
                self.app.notify_data_changed("Investimento atualizado.")
                self._select_id(hid)
            except Exception as exc:
                log_exception("PortfolioPage.edit_selected", exc)
                QMessageBox.critical(
                    self, APP_TITLE, f"Erro ao atualizar investimento: {exc}"
                )

    def close_selected_position(self) -> None:
        """BUG-INV-01: Dedicated flow to close/sell an investment holding."""
        hid = self.selected_id()
        if not hid:
            QMessageBox.information(
                self, APP_TITLE, "Seleciona um investimento para fechar a posição."
            )
            return
        holding = self.repo.holding_by_id(hid)
        if not holding:
            QMessageBox.warning(
                self, APP_TITLE, "Não encontrei o investimento selecionado."
            )
            self.refresh()
            return

        from ui.dialogs import ClosePositionDialog

        dlg = ClosePositionDialog(self.app, holding)
        if dlg.exec() != QDialog.Accepted:
            return

        data = dlg.get_data()
        holding_name = str(row_get(holding, "name") or "Investimento")
        try:
            self.repo.record_investment_disposal(
                hid,
                sale_date=data["sale_date"],
                sale_value_eur=data["sale_value"],
                sale_fees_eur=data["sale_fees"],
                account=data["account"],
                create_transaction=data["create_transaction"],
                archive_holding=data["archive_holding"],
                acquisition_exchange_rate=data.get("acquisition_exchange_rate"),
                journal=getattr(self.app, "change_journal_service", None),
            )
            msg = f"Posição em «{holding_name}» encerrada; comprovativo da venda preservado."
            self.app.notify_data_changed(msg)
            if hasattr(self.app, "refresh_undo_actions"):
                self.app.refresh_undo_actions()
            self.refresh()
        except Exception as exc:
            log_exception("PortfolioPage.close_selected_position", exc)
            QMessageBox.critical(
                self, APP_TITLE, f"Erro ao fechar posição de investimento: {exc}"
            )

    def delete_selected(self):
        hid = self.selected_id()
        if not hid:
            QMessageBox.information(self, APP_TITLE, "Seleciona um investimento.")
            return
        holding = self.repo.holding_by_id(hid)
        name = (
            str(row_get(holding, "name") or "")
            if holding
            else (
                self.table.item(self.table.currentRow(), 1).text()
                if self.table.currentRow() >= 0 and self.table.item(self.table.currentRow(), 1)
                else "este investimento"
            )
        )
        linked = str(row_get(holding, "linked_account") or "").strip() if holding else ""
        linked_warning = (
            f"\n\n⚠️ Atenção: Este investimento está associado à conta «{linked}».\n"
            "A sua eliminação afeta o património, mas o saldo da conta permanece inalterado."
            if linked
            else ""
        )
        msg = (
            f"Queres mesmo eliminar «{name}»?{linked_warning}\n\n"
            "Esta ação pode ser desfeita mais tarde com Ctrl+Z."
        )
        if QMessageBox.question(self, APP_TITLE, msg) == QMessageBox.Yes:
            try:
                journal_svc = getattr(self.app, "change_journal_service", None)
                if journal_svc and hasattr(journal_svc, "delete_holding"):
                    journal_svc.delete_holding(
                        hid, label=f"Eliminar investimento · {name}"
                    )
                else:
                    self.repo.delete_holding(hid)
                self.app.notify_data_changed("Investimento eliminado.")
                if hasattr(self.app, "refresh_undo_actions"):
                    self.app.refresh_undo_actions()
            except Exception as exc:
                log_exception("PortfolioPage.delete_selected", exc)
                QMessageBox.critical(
                    self, APP_TITLE, f"Erro ao eliminar investimento: {exc}"
                )

    def selected_liability_id(self) -> Optional[int]:
        try:
            row = self.liability_table.currentRow()
            if row < 0:
                return None
            item = self.liability_table.item(row, 0)
            if not item:
                return None
            txt = (item.text() or "").strip()
            return int(txt) if txt.isdigit() else None
        except Exception:
            return None

    def add_liability(self) -> None:
        try:
            dialog = LiabilityDialog(self.app)
            if dialog.exec() != QDialog.Accepted:
                return
            data = dialog.get_data()
            if not data["name"]:
                QMessageBox.warning(self, APP_TITLE, "Indica o nome da dívida.")
                return
            self.repo.add_liability(
                data["name"],
                data["liability_type"],
                data["account"],
                data["balance"],
                data["interest_rate"],
                data["monthly_payment"],
                data["notes"],
            )
            self.app.notify_data_changed("Dívida adicionada ao património.")
        except Exception as exc:
            log_exception("PortfolioPage.add_liability", exc)
            QMessageBox.critical(
                self, APP_TITLE, f"Erro ao adicionar dívida: {exc}"
            )

    def edit_liability(self) -> None:
        liability_id = self.selected_liability_id()
        if not liability_id:
            QMessageBox.information(self, APP_TITLE, "Seleciona uma dívida.")
            return
        try:
            liability = self.repo.liability_by_id(liability_id)
            if liability is None:
                self.refresh()
                return
            dialog = LiabilityDialog(self.app, liability)
            if dialog.exec() != QDialog.Accepted:
                return
            data = dialog.get_data()
            if not data["name"]:
                QMessageBox.warning(
                    self,
                    APP_TITLE,
                    "O nome da dívida não pode ficar em branco. "
                    "A atualização foi cancelada.",
                )
                return
            self.repo.update_liability(
                liability_id,
                data["name"],
                data["liability_type"],
                data["account"],
                data["balance"],
                data["interest_rate"],
                data["monthly_payment"],
                data["notes"],
            )
            self.app.notify_data_changed("Dívida atualizada.")
        except Exception as exc:
            log_exception("PortfolioPage.edit_liability", exc)
            QMessageBox.critical(
                self, APP_TITLE, f"Erro ao atualizar dívida: {exc}"
            )

    def delete_liability(self) -> None:
        liability_id = self.selected_liability_id()
        if not liability_id:
            QMessageBox.information(self, APP_TITLE, "Seleciona uma dívida.")
            return
        try:
            row = self.liability_table.currentRow()
            item = self.liability_table.item(row, 1) if row >= 0 else None
            name = (
                item.text().strip()
                if (item and item.text() and item.text().strip())
                else "esta dívida"
            )
            if (
                QMessageBox.question(
                    self,
                    APP_TITLE,
                    f"Eliminar a dívida {name}?\n\nEsta ação pode ser desfeita com Ctrl+Z.",
                )
                != QMessageBox.Yes
            ):
                return
            if self.delete_with_undo(
                "liabilities", liability_id, f"Eliminar dívida · {name}"
            ):
                self.app.notify_data_changed("Dívida eliminada.")
        except Exception as exc:
            log_exception("PortfolioPage.delete_liability", exc)
            QMessageBox.critical(
                self, APP_TITLE, f"Erro ao eliminar dívida: {exc}"
            )


from .subscriptions import SubscriptionsPage as SubscriptionsPage

InvestmentsPage = PortfolioPage

__all__ = ["PortfolioPage", "InvestmentsPage"]

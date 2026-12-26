#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Finanças Pessoais – Liquid Glass
Nova interface PySide6 para a app local de finanças pessoais.
Mantém a base de dados e a app clássica intactas; esta é apenas uma camada visual moderna.
"""

from __future__ import annotations


import html as html_lib


import sys
from datetime import date, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from utils.qt_runtime import configure_qt_runtime

configure_qt_runtime()

try:
    from PySide6.QtCore import QDate, Qt
    from PySide6.QtWidgets import (
        QComboBox,
        QDateEdit,
        QFileDialog,
        QFrame,
        QGridLayout,
        QHBoxLayout,
        QHeaderView,
        QLabel,
        QMessageBox,
        QPushButton,
        QSizePolicy,
        QTableWidget,
        QTextEdit,
        QVBoxLayout,
    )
except (
    Exception
) as exc:  # pragma: no cover - only used when PySide6 is missing on the user's PC.
    print("PySide6 não está instalado. Instala com: pip install PySide6")
    print(exc)
    sys.exit(1)

from ui.components.buttons import WrappedTextButton
from ui.components.cards import EmptyStateWidget
from services.tax_center import build_efatura_deductions_summary
from ui.components.money_cards import TaxCard
from ui.components.section_bar import SectionBar
from ui.components import (
    BalanceChart,
    CategoryForecastAccuracyChart,
    DonutChart,
    ForecastAccuracyChart,
    ForecastErrorCausesChart,
    CardNote,
    GlassCard,
    MerchantParetoChart,
    MetricCard,
    PeriodComparisonChart,
    ScoreBreakdownChart,
    ScoreGauge,
    ScoreTrendChart,
    SpendingSeasonalityChart,
)
from ui.chart_detail_support import (
    movement_detail_payload,
    movement_evidence_rows,
    card_opens_movements,
    open_movements_view,
    period_for_chart_item,
)
from services.product_review import ProductReviewService

from utils.output_security import (
    html_text,
    mask_euro_amounts,
    privacy_export_cell,
    safe_hex_colour,
)
from utils.app_logging import log_exception
from ui.core import (
    BasePage,
    EdgePropagatingScrollArea,
    FlowLayout,
    prepare_date_edit,
)
from ui.core.smart_table import SmartTableWidgetItem as QTableWidgetItem
from utils.helpers import (
    add_months,
    decimal_comma,
    APP_TITLE,
    BLUE,
    GREEN,
    ORANGE,
    PT_MONTHS,
    PURPLE,
    RED,
    eur,
    format_period_variation,
    format_iso_date,
    month_label,
    percent,
    rolling_month_window,
    safe_float,
    safe_year_from_combo,
)

if TYPE_CHECKING:
    from main import LiquidFinanceApp


def _private_count(value: Any, privacy: bool) -> str:
    return "•••" if privacy else str(value)


def _private_text(value: Any, privacy: bool) -> str:
    return str(privacy_export_cell(value, "description", privacy))


class ScoreDetailsPage(BasePage):
    def __init__(self, app: "LiquidFinanceApp"):
        super().__init__(
            app,
            "Nota financeira",
            "Nota explicável, confiança dos dados, evolução e ações prioritárias",
        )
        self._data: dict = {}
        self._selected_dimension_key = ""
        self._selected_action_page = "dashboard"
        top = QHBoxLayout()
        self.year = QComboBox()
        self.year.addItems([str(y) for y in self.repo.available_years()])
        self.month = QComboBox()
        self.month.addItems([name.capitalize() for name in PT_MONTHS])
        self.month.setCurrentIndex(date.today().month - 1)
        top.addWidget(QLabel("Mês"))
        top.addWidget(self.month)
        top.addWidget(QLabel("Ano"))
        top.addWidget(self.year)
        top.addStretch()

        self.summary = QGridLayout()
        self.summary.setSpacing(10)
        self.register_responsive_grid(self.summary)

        self.visual_grid = QGridLayout()
        self.visual_grid.setSpacing(12)
        self.register_responsive_grid(
            self.visual_grid,
            max_columns=2,
            min_column_width=500,
        )
        self.breakdown_card = GlassCard("🧭 O que conta para a nota", strong=True)
        self.gauge_container = QHBoxLayout()
        self.gauge_container.setAlignment(Qt.AlignCenter)
        self.score_status = QLabel()
        self.score_status.setWordWrap(True)
        self.score_status.setAlignment(Qt.AlignCenter)
        self.breakdown = ScoreBreakdownChart(lambda: self.app.theme)
        self.breakdown.configure_details(
            lambda _item: {
                "title": "Componente da nota financeira",
                "explanation": (
                    "Mostra a pontuação, o peso e o estado do componente "
                    "selecionado no mês em análise."
                ),
            },
            action_label="Analisar componente",
        )
        self.breakdown.dimension_clicked.connect(self._select_dimension)
        self.breakdown_card.v.addLayout(self.gauge_container)
        self.breakdown_card.v.addWidget(self.score_status)
        self.breakdown_card.v.addWidget(self.breakdown)

        self.trend_card = GlassCard("📈 Evolução nos últimos 12 meses", strong=True)
        self.trend_card.set_compact_header()
        self.trend = ScoreTrendChart(lambda: self.app.theme)
        self.trend.configure_details(
            lambda _item: {
                "title": "Evolução da nota financeira",
                "explanation": (
                    "Cada ponto é recalculado apenas com os dados disponíveis "
                    "até ao final do respetivo mês."
                ),
            },
            action_label="Abrir mês",
        )
        self.trend.month_clicked.connect(self._open_trend_month)
        self.causes_label = QLabel()
        self.causes_label.setWordWrap(True)
        self.causes_label.setObjectName("Subtle")
        self.trend_card.v.addWidget(self.trend)
        self.trend_card.v.addWidget(self.causes_label)
        self.visual_grid.addWidget(self.breakdown_card, 0, 0)
        self.visual_grid.addWidget(self.trend_card, 0, 1)

        self.dimension_card = GlassCard("🔎 Leitura selecionada", strong=True)
        dimension_row = QHBoxLayout()
        self.dimension_detail = QLabel()
        self.dimension_detail.setWordWrap(True)
        self.dimension_open_btn = QPushButton("Abrir área relacionada →")
        self.dimension_open_btn.setObjectName("Secondary")
        self.dimension_open_btn.clicked.connect(self._open_dimension_action)
        dimension_row.addWidget(self.dimension_detail, 1)
        dimension_row.addWidget(self.dimension_open_btn)
        self.dimension_card.v.addLayout(dimension_row)

        self.table = QTableWidget(0, 6)
        self.table.setProperty("columnPersistenceId", "score.components")
        self.table.setHorizontalHeaderLabels(
            ["Dimensão", "Estado", "Nota", "Pontos", "Máximo", "Leitura"]
        )
        self.table.horizontalHeader().setSectionResizeMode(5, QHeaderView.Stretch)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setMinimumHeight(300)
        self.table.cellClicked.connect(self._select_table_dimension)
        self.exact_card = GlassCard("📋 Cálculo detalhado", strong=True)
        self.exact_card.v.addWidget(self.table)

        self.actions_card = GlassCard("🚀 Próximas melhores ações", strong=True)
        self.actions_content = QVBoxLayout()
        self.actions_content.setContentsMargins(0, 0, 0, 0)
        self.actions_content.setSpacing(9)
        self.method_hint = CardNote(self.actions_card)
        self.actions_card.v.addLayout(self.actions_content)

        self.add_page_actions(top)
        self.body.addLayout(self.summary)
        self.no_grade = EmptyStateWidget(
            "🩺",
            "Ainda não há nota",
            "Regista o que recebes e gastas durante um mês para a app a calcular.",
            "Registar movimento",
            lambda: self.app.quick_add(),
        )
        self.no_grade.hide()
        self.body.addWidget(self.no_grade)
        self.body.addLayout(self.visual_grid)
        self.body.addWidget(self.dimension_card)
        self.body.addWidget(self.actions_card)
        self.body.addWidget(self.exact_card)
        self.year.currentIndexChanged.connect(self.refresh)
        self.month.currentIndexChanged.connect(self.refresh)
        self.refresh()

    def ym(self):
        year = safe_year_from_combo(self.year)
        month = max(1, min(12, self.month.currentIndex() + 1))
        return f"{year:04d}-{month:02d}"

    @staticmethod
    def _clear_layout(layout) -> None:
        while layout.count():
            item = layout.takeAt(0)
            if item.widget():
                widget = item.widget()
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()
            elif item.layout():
                ScoreDetailsPage._clear_layout(item.layout())

    @staticmethod
    def _tone_colour(tone: str) -> str:
        return {
            "positive": GREEN,
            "warning": ORANGE,
            "negative": RED,
            "neutral": BLUE,
        }.get(str(tone), BLUE)

    def _open_trend_month(self, month_key: str) -> None:
        try:
            year, month = int(month_key[:4]), int(month_key[5:7])
        except (TypeError, ValueError):
            return
        self.year.blockSignals(True)
        self.month.blockSignals(True)
        if self.year.findText(str(year)) < 0:
            self.year.addItem(str(year))
        self.year.setCurrentText(str(year))
        self.month.setCurrentIndex(month - 1)
        self.year.blockSignals(False)
        self.month.blockSignals(False)
        self.refresh()

    def _select_table_dimension(self, row: int, _column: int) -> None:
        dimensions = list(self._data.get("dimensions") or [])
        if 0 <= row < len(dimensions):
            self._select_dimension(str(dimensions[row].get("key") or ""))

    def _select_dimension(self, key: str) -> None:
        dimension = next(
            (
                row
                for row in self._data.get("dimensions", [])
                if str(row.get("key")) == str(key)
            ),
            None,
        )
        if not dimension:
            return
        self._selected_dimension_key = str(key)
        self._selected_action_page = str(dimension.get("action_page") or "dashboard")
        self.breakdown.set_data(
            list(self._data.get("dimensions") or []), self._selected_dimension_key
        )
        delta = safe_float(dimension.get("delta"))
        self.dimension_detail.setText(
            f"{dimension.get('marker', '')} <b>{dimension.get('icon', '')} "
            f"{dimension.get('name', '')}</b> · "
            f"<b>{safe_float(dimension.get('score')):.0f}/100</b> · "
            f"{dimension.get('status', '')} · "
            + (
                f"{'+' if delta > 0 else ''}{decimal_comma(delta)} face ao mês anterior."
                if dimension.get("comparable")
                else ""
            )
            + "<br>"
            f"{self._reading_text(dimension)}<br>"
            f"<b>Ação:</b> {dimension.get('action', '')}"
        )
        self.dimension_detail.setTextFormat(Qt.RichText)

    def _reading_text(self, row: dict[str, Any]) -> str:
        reading = str(row.get("reading") or "")
        return mask_euro_amounts(reading) if self.app.theme.privacy else reading

    def _open_dimension_action(self) -> None:
        self.app.goto(self._selected_action_page)

    def apply_card_preferences(self) -> None:
        super().apply_card_preferences()
        self._hide_without_grade()

    def _hide_without_grade(self) -> None:
        graded = bool(getattr(self, "_data", {}).get("available", True))
        self.no_grade.setVisible(not graded)
        if not graded:
            for card in (
                self.breakdown_card,
                self.trend_card,
                self.dimension_card,
                self.actions_card,
                self.exact_card,
            ):
                card.hide()

    def _fill_summary(self, data: dict) -> None:
        self._clear_layout(self.summary)
        delta = safe_float(data.get("delta_1m"))
        confidence = safe_float(data.get("confidence"))
        emergency = safe_float(data.get("emergency_months"))
        cards = [
            MetricCard(
                "Nota financeira",
                f"{data.get('score', 0)}/100 · {data.get('grade', '—')}",
                f"{data.get('marker', '')} {data.get('status', '')}",
                self._tone_colour(str(data.get("tone"))),
                "🩺",
                tone=str(data.get("tone") or "neutral"),
                progress=safe_float(data.get("score")),
                trend=[safe_float(row.get("score")) for row in data.get("trend", [])],
            ),
            MetricCard(
                "Variação mensal",
                f"{'+' if delta > 0 else ''}{delta:.0f} pontos"
                if data.get("previous_available", True)
                else "—",
                "" if data.get("previous_available", True) else "sem mês anterior",
                GREEN if delta > 0 else RED if delta < 0 else BLUE,
                "📈" if delta > 0 else "📉" if delta < 0 else "➡️",
            ),
            MetricCard(
                "Confiança dos dados",
                f"{confidence:.0f}% · {data.get('confidence_label', '')}",
                "",
                GREEN if confidence >= 80 else ORANGE if confidence >= 55 else RED,
                "🔬",
                "Depende do histórico, do número de movimentos e das categorias",
                tone="positive"
                if confidence >= 80
                else "warning"
                if confidence >= 55
                else "negative",
                progress=confidence,
            ),
            MetricCard(
                "Reserva financeira",
                f"{emergency:.1f} meses".replace(".", ","),
                "recomendado: 3 a 6",
                GREEN if emergency >= 6 else ORANGE if emergency >= 3 else RED,
                "🛟",
                tone="positive"
                if emergency >= 6
                else "warning"
                if emergency >= 3
                else "negative",
                progress=min(100.0, emergency / 6.0 * 100.0),
            ),
        ]
        for index, card in enumerate(cards):
            self.summary.addWidget(card, 0, index)
            self.summary.setColumnStretch(index, 1)
        self.reflow_responsive_grid(self.summary)

    def _fill_actions(self, data: dict) -> None:
        self._clear_layout(self.actions_content)
        actions_layout = QGridLayout()
        actions_layout.setSpacing(9)
        for index, action in enumerate(data.get("actions", [])):
            impact = safe_float(action.get("impact_points"))
            button = WrappedTextButton(
                f"{action.get('priority', index + 1)}. {action.get('icon', '')}  "
                f"{action.get('title', '')}\n"
                f"{action.get('message', '')}\n"
                f"Potencial: +{decimal_comma(impact)} pontos · nota ≈ {action.get('projected_score', 0)}  →"
            )
            button.setObjectName("Secondary")
            button.setMinimumHeight(88)
            target_page = str(action.get("page") or "dashboard")
            button.clicked.connect(
                lambda _checked=False, page=target_page: self.app.goto(page)
            )

            actions_layout.addWidget(button, 0, index)
            actions_layout.setColumnStretch(index, 1)
        self.actions_content.addLayout(actions_layout)
        self.method_hint.setText(str(data.get("method_label") or ""))

    def refresh(self):
        data = self.analytics_service.detailed_financial_score(self.ym())
        self._data = data
        self.apply_card_preferences()
        if not data.get("available", True):
            self._clear_layout(self.summary)
            return
        self._fill_summary(data)

        self._clear_layout(self.gauge_container)

        gauge = ScoreGauge(lambda: self.app.theme, data["score"])
        self.gauge_container.addWidget(gauge, alignment=Qt.AlignCenter)
        self.score_status.setText(
            f"{data.get('marker', '')} <b>{data.get('status', '')}</b> · "
            f"nota <b>{data.get('grade', '—')}</b> · confiança "
            f"<b>{data.get('confidence', 0)}% ({data.get('confidence_label', '')})</b>"
            f" · dados até <b>{format_iso_date(data.get('data_as_of'), 'sem movimentos')}</b>"
        )
        self.score_status.setTextFormat(Qt.RichText)
        data_date = format_iso_date(data.get("data_as_of"), "sem movimentos")
        confidence = safe_float(data.get("confidence"))
        data_tone = (
            "positive"
            if confidence >= 80
            else "warning"
            if confidence >= 55
            else "negative"
        )
        self.breakdown_card.set_context_badge(f"Dados até {data_date}", data_tone)
        dimensions = list(data.get("dimensions") or [])
        if not self._selected_dimension_key or not any(
            row.get("key") == self._selected_dimension_key for row in dimensions
        ):
            weakest = min(
                dimensions, key=lambda row: safe_float(row.get("score")), default={}
            )
            self._selected_dimension_key = str(weakest.get("key") or "")
        self.breakdown.set_data(dimensions, self._selected_dimension_key)
        self.trend.set_data(list(data.get("trend") or []), self.ym())
        causes = data.get("causes", [])
        self.causes_label.setText(
            "<b>Principais causas face ao mês anterior</b><br>"
            + "<br>".join(str(row.get("message") or "") for row in causes)
            if causes
            else ""
        )
        self.causes_label.setTextFormat(Qt.RichText)

        rows = dimensions
        self.table.setRowCount(len(rows))
        for r, row in enumerate(rows):
            score = safe_float(row.get("points"))
            maxv = safe_float(row.get("max_points"))
            vals = [
                f"{row.get('icon', '')} {row.get('name', '')}",
                f"{row.get('marker', '')} {row.get('status', '')}",
                f"{safe_float(row.get('score')):.0f}/100",
                f"{score:.1f}".replace(".", ","),
                f"{maxv:.0f}",
                self._reading_text(row),
            ]
            for c, v in enumerate(vals):
                item = QTableWidgetItem(str(v))
                if c in (2, 3, 4):
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                if c in (1, 2, 5):
                    item.setForeground(
                        self.ink(self._tone_colour(str(row.get("tone") or "neutral")))
                    )
                self.table.setItem(r, c, item)
        self._fill_actions(data)
        self._select_dimension(self._selected_dimension_key)


class PdfReportsPage(BasePage):
    NEEDS_MOVEMENTS = True

    def __init__(self, app: "LiquidFinanceApp"):
        super().__init__(app, "Relatórios", "Relatório mensal/anual exportável")
        top = QHBoxLayout()
        self.year = QComboBox()
        self.year.addItems([str(y) for y in self.repo.available_years()])
        self.month = QComboBox()
        self.month.addItem("Ano completo")
        self.month.addItems([name.capitalize() for name in PT_MONTHS])
        self.export = QPushButton("Exportar PDF")
        self.export.setObjectName("CardAction")
        top.addWidget(QLabel("Ano"))
        top.addWidget(self.year)
        top.addWidget(QLabel("Período"))
        top.addWidget(self.month)
        top.addStretch()
        top.addWidget(self.export)
        self.preview = QTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setObjectName("PaperPreview")  # Shown as it will print.
        self.preview.setMinimumHeight(320)
        self.preview.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        card = GlassCard("Pré-visualização", strong=True)
        card.v.addWidget(self.preview)
        self.add_page_actions(top)
        self.body.addWidget(card)
        self.year.currentIndexChanged.connect(self.refresh)
        self.month.currentIndexChanged.connect(self.refresh)
        self.export.clicked.connect(self.export_pdf)
        self.refresh()

    def html(self):
        y = safe_year_from_combo(self.year)
        privacy = self.app.theme.privacy

        def money(value: Any) -> str:
            return eur(value, privacy)

        is_year = self.month.currentIndex() == 0
        if is_year:
            start, end = f"{y}-01-01", f"{y}-12-31"
            title = f"Relatório anual {y}"
            period_key = f"{y}"
        else:
            m = self.month.currentIndex()
            start, end, ym = self.repo.month_period(y, m)
            title = f"Relatório mensal · {month_label(ym)}"
            period_key = ym
        totals = self.repo.totals_for_payment_period(start, end)
        cats = self.repo.top_categories_payment_period(start, end)
        income = safe_float(totals["income"])
        expenses = safe_float(totals["expenses"])
        savings = safe_float(totals["savings"])
        rate = (savings / income * 100) if income else 0
        score = (
            self.analytics_service.detailed_financial_score(start[:7])["score"]
            if not is_year
            else "—"
        )
        review = (
            self.analytics_service.monthly_review_data(period_key)
            if not is_year
            else {"uncategorized": 0, "no_attachment": 0, "duplicates": []}
        )
        alerts = []
        if review.get("uncategorized"):
            alerts.append(f"{_private_count(review['uncategorized'], privacy)} movimentos sem categoria clara")
        if review.get("no_attachment"):
            alerts.append(f"{_private_count(review['no_attachment'], privacy)} despesas relevantes sem anexo")
        if review.get("duplicates"):
            alerts.append(f"{_private_count(len(review['duplicates']), privacy)} possíveis duplicados")
        if review.get("invalid_dates"):
            alerts.append(f"{_private_count(review['invalid_dates'], privacy)} datas inválidas na base")
        if review.get("invalid_amounts"):
            alerts.append(f"{_private_count(review['invalid_amounts'], privacy)} valores inválidos na base")
        if not alerts:
            alerts.append("Sem alertas críticos no período")
        recommendation = (
            "Mantém o ritmo e canaliza excedente para objetivos/investimentos."
            if rate >= 20
            else (
                "Revê categorias variáveis e subscrições para aproximar a poupança de 20%."
                if rate >= 10
                else "Prioridade: reduzir despesas variáveis, rever pagamentos recorrentes e criar margem mensal."
            )
        )
        cat_rows = "".join(
            f"<tr><td><span style='display:inline-block;width:10px;height:10px;background:{safe_hex_colour(colour)};border-radius:5px;margin-right:7px'></span>{html_text(_private_text(c, privacy))}</td><td style='text-align:right'>{money(v)}</td><td style='text-align:right'>{percent((safe_float(v) / expenses * 100) if expenses else 0, self.app.theme.privacy)}</td></tr>"
            for c, v, colour in cats
        )
        alert_rows = "".join(f"<li>{html_text(a)}</li>" for a in alerts)
        annual_sections = ""
        if is_year:
            annual = self.analytics_service.annual_report_data(y)
            month_rows = "".join(
                "<tr>"
                f"<td>{PT_MONTHS[int(row['month']) - 1].capitalize()}</td>"
                f"<td style='text-align:right'>{money(row['income'])}</td>"
                f"<td style='text-align:right'>{money(row['expenses'])}</td>"
                f"<td style='text-align:right'>{money(row['savings'])}</td>"
                "</tr>"
                for row in annual.get("monthly", [])
            )
            investment_available = bool(annual.get("investment_available"))
            investment_performance_available = (
                annual.get("investment_net_return_pct") is not None
            )
            holding_rows = "".join(
                "<tr>"
                f"<td>{html_lib.escape(_private_text(row.get('name') or 'Ativo', privacy))}</td>"
                f"<td>{html_lib.escape(str(row.get('asset_class') or 'Outro'))}</td>"
                f"<td style='text-align:right'>{money(row.get('cost_basis', 0)) if row.get('performance_available') else '—'}</td>"
                f"<td style='text-align:right'>{money(row.get('fees', 0))}</td>"
                f"<td style='text-align:right'>{money(row.get('current_value', 0))}</td>"
                f"<td style='text-align:right'>{money(row.get('net_gain', 0)) if row.get('performance_available') else '—'}</td>"
                f"<td style='text-align:right'>{('••• p.p.' if privacy else format(safe_float(row.get('contribution_pp')), '+.1f') + ' p.p.') if row.get('performance_available') else '—'}</td>"
                "</tr>"
                for row in annual.get("investment_attribution", [])
            ) or (
                "<tr><td colspan='7'>Sem detalhe histórico da carteira.</td></tr>"
                if investment_available
                else "<tr><td colspan='7'>Sem registos dos investimentos neste ano.</td></tr>"
            )
            supplier_rows = (
                "".join(
                    "<tr>"
                    f"<td>{html_lib.escape(_private_text(row.get('supplier') or 'Sem fornecedor', privacy))}</td>"
                    f"<td style='text-align:right'>{_private_count(int(row.get('documents', 0) or 0), privacy)}</td>"
                    f"<td style='text-align:right'>{money(row.get('total', 0))}</td>"
                    "</tr>"
                    for row in annual.get("document_suppliers", [])
                )
                or "<tr><td colspan='3'>Sem documentos associados neste ano.</td></tr>"
            )
            compared = self.repo.totals_for_payment_period(f"{y - 1}-01-01", f"{y - 1}-12-31")
            explanation_rows = "" if not (compared["income"] or compared["expenses"]) else "".join(
                "<li>"
                f"<b>{html_lib.escape(str(row.get('title') or 'Variação'))}:</b> "
                f"{money(row.get('delta', 0))} ({percent(row.get('change_pct', 0), self.app.theme.privacy)}). "
                f"{html_lib.escape(_private_text(row.get('message') or '', privacy))}</li>"
                for row in annual.get("explanations", [])
            )
            documents = annual.get("documents", {}) or {}
            annual_sections = f"""
            <h2>Evolução mensal</h2>
            <table width='100%' cellspacing='0' cellpadding='7' style='border-collapse:collapse'>
            <tr style='background:#F8FAFC'><th align='left'>Mês</th><th align='right'>Receitas</th><th align='right'>Despesas</th><th align='right'>Poupança</th></tr>
            {month_rows}</table>
            <h2>Investimentos</h2>
            <p><b>Valor no período:</b> {money(annual.get("investment_total", 0)) if investment_available else "Sem snapshot"} ·
            <b>Capital aplicado:</b> {money(annual.get("investment_cost", 0)) if investment_available else "—"} ·
            <b>Comissões:</b> {money(annual.get("investment_fees", 0)) if investment_available else "—"} ·
            <b>Ganho líquido:</b> {money(annual.get("investment_net_gain", 0)) if investment_performance_available else "—"} ·
            <b>Rentabilidade líquida ponderada:</b> {percent(annual.get("investment_net_return_pct", 0), self.app.theme.privacy) if investment_performance_available else "—"} ·
            <b>Cobertura do custo:</b> {percent(annual.get("investment_data_coverage_pct", 0), self.app.theme.privacy) if investment_available else "—"} ·
            <b>Diferença bruto/líquido (bases distintas):</b> {("•••" if privacy else format(safe_float(annual.get("investment_fee_impact_pp")), ".1f")) + " p.p." if investment_performance_available else "—"} ·
            <b>Data do estado:</b> {annual.get("investment_as_of") or "—"}</p>
            <table width='100%' cellspacing='0' cellpadding='7' style='border-collapse:collapse'>
            <tr style='background:#F8FAFC'><th align='left'>Ativo</th><th align='left'>Tipo</th><th align='right'>Investido</th><th align='right'>Comissões</th><th align='right'>Valor atual</th><th align='right'>Ganho líquido</th><th align='right'>Contribuição</th></tr>
            {holding_rows}</table>
            <h2>Documentos e faturas</h2>
            <p><b>Documentos:</b> {_private_count(int(documents.get('document_count', 0) or 0), privacy)} ·
            <b>Fornecedores:</b> {_private_count(int(documents.get('supplier_count', 0) or 0), privacy)} ·
            <b>Total documentado:</b> {money(documents.get("documented_total", 0))}</p>
            <table width='100%' cellspacing='0' cellpadding='7' style='border-collapse:collapse'>
            <tr style='background:#F8FAFC'><th align='left'>Fornecedor</th><th align='right'>Documentos</th><th align='right'>Total</th></tr>
            {supplier_rows}</table>
            {f"<h2>O que mudou face a {y - 1}</h2><ul>{explanation_rows}</ul>" if explanation_rows else ""}
            """
        scope_summary = html_lib.escape(ProductReviewService(self.repo).period_summary_text(
            start, end, privacy=privacy
        ))
        return f"""<html><body style='font-family:Segoe UI,Arial;color:#172033;margin:28px'>
        <h1 style='margin-bottom:4px'>{title}</h1>
        <p style='color:#64748B'>Gerado em {datetime.now().strftime("%d/%m/%Y %H:%M")}</p>
        <table width='100%' cellspacing='0' cellpadding='10' style='border-collapse:collapse;margin:18px 0'>
        <tr style='background:#F1F5F9'><th align='left'>Receitas</th><th align='left'>Despesas</th><th align='left'>Poupança</th><th align='left'>Taxa</th><th align='left'>Nota</th></tr>
        <tr><td><b>{money(income)}</b></td><td><b>{money(expenses)}</b></td><td><b>{money(savings)}</b></td><td><b>{percent(rate, self.app.theme.privacy)}</b></td><td><b>{score}</b></td></tr>
        </table>
        <h2>Categorias</h2>
        <table width='100%' cellspacing='0' cellpadding='8' style='border-collapse:collapse'>
        <tr style='background:#F8FAFC'><th align='left'>Categoria</th><th align='right'>Total</th><th align='right'>Peso</th></tr>{cat_rows}</table>
        {annual_sections}
        <h2>Alertas</h2><ul>{alert_rows}</ul>
        <h2>Recomendação</h2><p>{recommendation}</p>
        <p style='white-space:pre-wrap;color:#64748B'>{scope_summary}</p>
        </body></html>"""

    def refresh(self):
        self.preview.setHtml(self.html())
        self.export.setText(
            "Exportar relatório anual PDF"
            if self.month.currentIndex() == 0
            else "Exportar relatório mensal PDF"
        )

    def export_pdf(self):
        y = safe_year_from_combo(self.year)
        period = (
            f"{y:04d}"
            if self.month.currentIndex() == 0
            else f"{y:04d}-{self.month.currentIndex():02d}"
        )
        self._on_export_html_ready(self.html(), period)

    def _on_export_html_ready(self, html_content: str, ym: str):
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Exportar PDF",
            str(Path.home() / f"relatorio_{ym}.pdf"),
            "PDF (*.pdf)",
        )
        if not path:
            return
        try:
            from services.export_documents import render_html_to_pdf

            render_html_to_pdf(html_content, path)
            self.app.show_toast("Relatório PDF exportado com sucesso!", "✅")
        except PermissionError as exc:
            log_exception(f"Ficheiro PDF bloqueado em {path}", exc)
            self.app.show_toast(f"Ficheiro '{Path(path).name}' em uso. Feche-o e tente novamente.", "❌", tone="danger")
        except Exception as exc:
            log_exception(f"Falha ao exportar PDF para {path}", exc)
            self.app.show_toast(f"Erro ao exportar PDF: {exc}", "❌", tone="danger")


class ReportsPage(BasePage):
    NEEDS_MOVEMENTS = True

    def __init__(self, app: "LiquidFinanceApp"):
        super().__init__(
            app, "Análises", "Relatórios, evolução mensal e distribuição por categoria"
        )
        top = QHBoxLayout()
        self.range = QComboBox()
        self.range.addItems(["3 meses", "6 meses", "12 meses"])
        self.export_btn = QPushButton("Exportar resumo TXT")
        top.addWidget(QLabel("Período"))
        top.addWidget(self.range)
        top.addStretch()
        top.addWidget(self.export_btn)
        self.summary = QGridLayout()
        self.summary.setSpacing(14)
        self.register_responsive_grid(self.summary)

        comparison_controls = QGridLayout()
        comparison_controls.setHorizontalSpacing(10)
        comparison_controls.setVerticalSpacing(8)
        today = date.today()
        current_start, current_end, _days = rolling_month_window(
            today,
            self.months(),
        )
        # The same days, that many months before.
        previous_end = add_months(today, -self.months())
        previous_start, _previous_end, _previous_days = rolling_month_window(
            previous_end,
            self.months(),
        )
        self.compare_current_start = QDateEdit()
        self.compare_current_end = QDateEdit()
        self.compare_reference_start = QDateEdit()
        self.compare_reference_end = QDateEdit()
        for editor in (
            self.compare_current_start,
            self.compare_current_end,
            self.compare_reference_start,
            self.compare_reference_end,
        ):
            prepare_date_edit(editor, self.app.theme)
        self.compare_current_start.setDate(
            QDate(current_start.year, current_start.month, current_start.day)
        )
        self.compare_current_end.setDate(
            QDate(current_end.year, current_end.month, current_end.day)
        )
        self.compare_reference_start.setDate(
            QDate(previous_start.year, previous_start.month, previous_start.day)
        )
        self.compare_reference_end.setDate(
            QDate(previous_end.year, previous_end.month, previous_end.day)
        )
        self.compare_btn = QPushButton("Comparar períodos")
        self.compare_btn.setObjectName("Primary")
        self.compare_sync_btn = QPushButton(f"Usar {self.months()} meses")
        self.compare_sync_btn.setObjectName("Secondary")
        self.compare_sync_btn.setToolTip(
            "Usar o período selecionado no topo e comparar com os meses imediatamente anteriores"
        )
        comparison_controls.addWidget(QLabel("Período atual"), 0, 0)
        comparison_controls.addWidget(self.compare_current_start, 0, 1)
        comparison_controls.addWidget(QLabel("até"), 0, 2)
        comparison_controls.addWidget(self.compare_current_end, 0, 3)
        comparison_controls.addWidget(QLabel("Referência"), 1, 0)
        comparison_controls.addWidget(self.compare_reference_start, 1, 1)
        comparison_controls.addWidget(QLabel("até"), 1, 2)
        comparison_controls.addWidget(self.compare_reference_end, 1, 3)
        comparison_controls.addWidget(self.compare_sync_btn, 0, 4)
        comparison_controls.addWidget(self.compare_btn, 1, 4)
        self.comparison_summary = QGridLayout()
        self.comparison_summary.setSpacing(12)
        self.register_responsive_grid(self.comparison_summary)
        self.period_comparison_chart = PeriodComparisonChart(lambda: self.app.theme)
        self.period_comparison_chart.configure_details(
            self._comparison_detail_payload,
            action_label="Abrir período atual",
            action_handler=self._open_comparison_current,
        )
        self.period_comparison_scroll = EdgePropagatingScrollArea()
        self.period_comparison_scroll.setObjectName("ComparisonCategoryScroll")
        self.period_comparison_scroll.setWidgetResizable(True)
        self.period_comparison_scroll.setFrameShape(QFrame.NoFrame)
        self.period_comparison_scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarAlwaysOff
        )
        self.period_comparison_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.period_comparison_scroll.setMinimumHeight(300)
        self.period_comparison_scroll.setMaximumHeight(460)
        self.period_comparison_scroll.setSizePolicy(
            QSizePolicy.Expanding,
            QSizePolicy.Fixed,
        )
        self.period_comparison_scroll.setWidget(self.period_comparison_chart)
        self.comparison_card = GlassCard("↔ Comparador de períodos", strong=True)
        self.comparison_card.v.addLayout(comparison_controls)
        self.comparison_card.v.addLayout(self.comparison_summary)
        self.comparison_scope_hint = CardNote(self.comparison_card, "scope")
        self.comparison_card.v.addWidget(self.period_comparison_scroll)
        self.comparison_explanations_card = GlassCard(
            "💡 Explicação das variações", strong=True
        )

        self.anomaly_table = QTableWidget(0, 5)
        self.anomaly_table.setProperty("columnPersistenceId", "reports.anomalies")
        self.anomaly_table.setHorizontalHeaderLabels(
            ["Prioridade", "Data", "Anomalia", "Categoria", "Valor"]
        )
        self.anomaly_table.horizontalHeader().setSectionResizeMode(
            2, QHeaderView.Stretch
        )
        for column in (0, 1, 3, 4):
            self.anomaly_table.horizontalHeader().setSectionResizeMode(
                column, QHeaderView.ResizeToContents
            )
        self.anomaly_table.setAlternatingRowColors(True)
        self.anomaly_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.anomaly_table.verticalHeader().setVisible(False)
        self.anomaly_table.setMinimumHeight(260)
        self.anomaly_card = GlassCard("🔎 Deteção de anomalias", strong=True)
        self.anomaly_card.setProperty("pageCardKey", "anomalies_period")
        self.anomaly_card.set_note(
            "method",
            "Deteta valores fora do padrão da categoria, possíveis duplicados e aumentos recorrentes. "
            "Faz duplo clique para abrir os movimentos relacionados.",
        )
        self.anomaly_card.v.addWidget(self.anomaly_table)

        self.forecast_accuracy_chart = ForecastAccuracyChart(lambda: self.app.theme)
        self.forecast_accuracy_chart.configure_details(
            self._forecast_accuracy_detail_payload,
            action_label="Abrir despesas do mês",
            action_handler=self._open_forecast_month,
        )
        self.forecast_accuracy_card = GlassCard(
            "🎯 Previsão vs. realidade",
            strong=True,
        )
        self.forecast_accuracy_card.setProperty(
            "pageCardKey",
            "forecast_accuracy",
        )
        self.forecast_accuracy_card.set_note(
            "method",
            "Teste histórico honesto: compara previsão e despesa real sem usar "
            "dados futuros. A precisão é a percentagem de resultados que ficou "
            "dentro da faixa prevista; o erro pontual aparece como diagnóstico.",
        )
        self.forecast_accuracy_card.v.addWidget(self.forecast_accuracy_chart)

        self.forecast_causes_month = QComboBox()
        self.forecast_causes_month.setMinimumWidth(180)
        causes_controls = FlowLayout(hspacing=8, vspacing=8)
        causes_controls.addWidget(QLabel("Mês explicado"))
        causes_controls.addWidget(self.forecast_causes_month)
        self.forecast_causes_summary = QLabel()
        self.forecast_causes_summary.setObjectName("Subtle")
        self.forecast_causes_summary.setWordWrap(True)
        self.forecast_causes_chart = ForecastErrorCausesChart(lambda: self.app.theme)
        self.forecast_causes_chart.configure_details(
            self._forecast_cause_detail_payload,
            action_label="Abrir categoria no mês",
            action_handler=self._open_forecast_cause,
        )
        self.forecast_causes_card = GlassCard(
            "🧭 Porque falhou a previsão?",
            strong=True,
        )
        self.forecast_causes_card.setProperty(
            "pageCardKey",
            "forecast_error_causes",
        )
        self.forecast_causes_card.v.addLayout(causes_controls)
        self.forecast_causes_card.v.addWidget(self.forecast_causes_summary)
        self.forecast_causes_card.v.addWidget(self.forecast_causes_chart)

        self.category_accuracy_summary = QLabel()
        self.category_accuracy_summary.setObjectName("Subtle")
        self.category_accuracy_summary.setWordWrap(True)
        self.category_accuracy_chart = CategoryForecastAccuracyChart(
            lambda: self.app.theme
        )
        self.category_accuracy_chart.configure_details(
            self._category_accuracy_detail_payload,
            action_label="Abrir histórico da categoria",
            action_handler=self._open_category_accuracy,
        )
        self.category_accuracy_card = GlassCard(
            "🧩 Cobertura das faixas por categoria",
            strong=True,
        )
        self.category_accuracy_card.setProperty(
            "pageCardKey",
            "forecast_category_accuracy",
        )
        self.category_accuracy_card.v.addWidget(self.category_accuracy_summary)
        self.category_accuracy_card.v.addWidget(self.category_accuracy_chart)

        self.seasonality_category = QComboBox()
        self.seasonality_category.addItem("Todas as categorias", "")
        for category in self.repo.categories("expense"):
            self.seasonality_category.addItem(category, category)
        self.seasonality_category.setMinimumWidth(220)
        seasonality_controls = FlowLayout(hspacing=8, vspacing=8)
        seasonality_controls.addWidget(QLabel("Categoria"))
        seasonality_controls.addWidget(self.seasonality_category)
        self.seasonality_chart = SpendingSeasonalityChart(lambda: self.app.theme)
        self.seasonality_chart.configure_details(
            self._seasonality_detail_payload,
            action_label="Abrir período analisado",
            action_handler=self._open_seasonality_period,
        )
        self.seasonality_card = GlassCard(
            "🗓 Sazonalidade das despesas",
            strong=True,
        )
        self.seasonality_card.setProperty(
            "pageCardKey",
            "spending_seasonality",
        )
        self.seasonality_card.v.addLayout(seasonality_controls)
        self.seasonality_card.set_note(
            "method",
            "Média diária por dia da semana e mês, incluindo os dias sem despesa. "
            "Passa o cursor por cada célula para ver total e movimentos.",
        )
        self.seasonality_card.v.addWidget(self.seasonality_chart)

        self.merchant_limit = QComboBox()
        for label, value in (("Top 8", 8), ("Top 12", 12), ("Top 16", 16)):
            self.merchant_limit.addItem(label, value)
        self.merchant_limit.setCurrentIndex(1)
        merchant_controls = FlowLayout(hspacing=8, vspacing=8)
        merchant_controls.addWidget(QLabel("Detalhe"))
        merchant_controls.addWidget(self.merchant_limit)
        self.merchant_pareto_summary = QLabel()
        self.merchant_pareto_summary.setObjectName("Subtle")
        self.merchant_pareto_summary.setWordWrap(True)
        self.merchant_pareto_chart = MerchantParetoChart(lambda: self.app.theme)
        self.merchant_pareto_chart.configure_details(
            self._merchant_detail_payload,
            action_label="Abrir comerciante",
            action_handler=self._open_merchant_movements,
        )
        self.merchant_pareto_card = GlassCard(
            "🏪 Concentração 80/20 por comerciante",
            strong=True,
        )
        self.merchant_pareto_card.setProperty(
            "pageCardKey",
            "merchant_pareto",
        )
        self.merchant_pareto_card.v.addLayout(merchant_controls)
        self.merchant_pareto_card.v.addWidget(self.merchant_pareto_summary)
        self.merchant_pareto_card.v.addWidget(self.merchant_pareto_chart)

        self.balance_chart = BalanceChart(lambda: self.app.theme)
        self.balance_chart.configure_details(
            self._balance_detail_payload,
            action_label="Abrir movimentos do ponto",
            action_handler=self._open_balance_movements,
        )
        self.balance_chart.setMinimumHeight(450)
        self.category_chart = DonutChart(lambda: self.app.theme)
        self.category_chart.configure_details(
            self._category_detail_payload,
            action_label="Abrir categoria",
        )
        self.category_chart.category_clicked.connect(self._open_report_category)
        self.category_chart.setMinimumHeight(260)
        self.balance_card = GlassCard("📈 Evolução do saldo no período", strong=True)
        self.balance_card.setProperty("pageCardKey", "balance_period")
        self.balance_card.v.addWidget(self.balance_chart)
        self.category_card = GlassCard("🍩 Categorias do período", strong=True)
        # Keep the customization preference stable while the visible title is
        # updated with the selected 3/6/12-month range.
        self.category_card.setProperty("pageCardKey", "categories_period")
        self.category_card.v.addWidget(self.category_chart)
        self.table = QTableWidget(0, 5)
        self.table.setProperty("columnPersistenceId", "reports.period_comparison")
        self.table.setHorizontalHeaderLabels(
            ["Mês", "Receitas", "Despesas", "Poupança", "Taxa"]
        )
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.setMinimumHeight(280)
        self.table.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.history_card = GlassCard("📅 Histórico do período por mês", strong=True)
        self.history_card.setProperty("pageCardKey", "history_period")
        self.history_card.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.history_card.v.addWidget(self.table)

        self.section_bar = SectionBar(
            (
                ("overview", "📊 Resumo"),
                ("compare", "↔️ Comparar períodos"),
                ("forecast", "🎯 Previsões e anomalias"),
                ("seasonality", "🗓️ Hábitos e comerciantes"),
                ("tax", "🧾 IRS"),
                ("all", "📑 Tudo"),
            )
        )
        self.section_bar.changed.connect(self._set_reports_section)
        self.section_buttons = self.section_bar.buttons

        self.add_page_actions(top)
        self.body.addLayout(self.summary)
        self.body.addWidget(self.section_bar)
        self.register_filter_panel(self.comparison_card)
        self.body.addWidget(self.balance_card)
        self.body.addWidget(self.category_card)
        self.body.addWidget(self.comparison_card)
        self.body.addWidget(self.comparison_explanations_card)
        self.body.addWidget(self.history_card)
        self.body.addWidget(self.anomaly_card)
        self.body.addWidget(self.forecast_accuracy_card)
        self.body.addWidget(self.forecast_causes_card)
        self.body.addWidget(self.category_accuracy_card)
        self.body.addWidget(self.seasonality_card)
        self.body.addWidget(self.merchant_pareto_card)
        self.tax_card = TaxCard(
            lambda: self.app.pages["carteira"].open_tax_dialog(initial_tab=1), self
        )
        self.body.addWidget(self.tax_card)

        saved_section = str(
            self.repo.setting("reports_active_section", "overview") or "overview"
        )
        if saved_section not in self.section_buttons:
            saved_section = "overview"
        self._set_reports_section(saved_section, persist=False)

        self.range.currentIndexChanged.connect(self._on_report_range_changed)
        self.export_btn.clicked.connect(self.export_txt)
        self.compare_btn.clicked.connect(self._refresh_period_comparison)
        self.compare_sync_btn.clicked.connect(self._sync_comparison_to_selected_range)
        self.anomaly_table.cellDoubleClicked.connect(self._open_anomaly)
        self.forecast_causes_month.currentIndexChanged.connect(
            self._refresh_forecast_causes
        )
        self.seasonality_category.currentIndexChanged.connect(
            lambda *_: self._refresh_spending_diagnostics()
        )
        self.merchant_limit.currentIndexChanged.connect(
            lambda *_: self._refresh_spending_diagnostics()
        )
        self.refresh()

    def clear_summary(self):
        while self.summary.count():
            item = self.summary.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

    def _reports_section_groups(self) -> dict[str, tuple[GlassCard, ...]]:
        return {
            "overview": (
                self.balance_card,
                self.category_card,
                self.history_card,
            ),
            "compare": (self.comparison_card, self.comparison_explanations_card),
            "forecast": (
                self.anomaly_card,
                self.forecast_accuracy_card,
                self.forecast_causes_card,
                self.category_accuracy_card,
            ),
            "seasonality": (
                self.seasonality_card,
                self.merchant_pareto_card,
            ),
            "tax": (self.tax_card,),
        }

    def _apply_reports_section_visibility(self) -> None:
        section_key = getattr(self, "_active_reports_section", "overview")
        for group_key, cards in self._reports_section_groups().items():
            show = section_key in ("all", group_key)
            for card in cards:
                if card is not None:
                    card.setVisible(show and self.card_should_show(card))
        self._offer_first_step()
        self.updateGeometry()
        sync = getattr(self.app, "sync_content_size", None)
        if callable(sync):
            sync()

    def focus_primary_filters(self):
        self._set_reports_section("compare")
        return super().focus_primary_filters()

    def _set_reports_section(self, section_key: str, *, persist: bool = True) -> None:
        if section_key not in self.section_buttons:
            section_key = "overview"
        self._active_reports_section = section_key
        if persist:
            try:
                self.repo.set_setting("reports_active_section", section_key)
            except Exception:
                pass
        for key, btn in self.section_buttons.items():
            is_active = key == section_key
            btn.setChecked(is_active)
            btn.setProperty("active", "true" if is_active else "false")
            self._repolish(btn)
        self._apply_reports_section_visibility()

    def apply_card_preferences(self) -> None:
        super().apply_card_preferences()
        if hasattr(self, "section_buttons"):
            self._apply_reports_section_visibility()

    @staticmethod
    def _clear_metric_layout(layout: QGridLayout) -> None:
        while layout.count():
            item = layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

    def _sync_comparison_to_selected_range(
        self,
        _checked: bool = False,
        *,
        refresh: bool = True,
    ) -> None:
        months = self.months()
        current_start, current_end, _days = rolling_month_window(
            date.today(),
            months,
        )
        reference_end = add_months(date.today(), -months)
        reference_start, _end, _reference_days = rolling_month_window(
            reference_end,
            months,
        )
        for editor, value in (
            (self.compare_current_start, current_start),
            (self.compare_current_end, current_end),
            (self.compare_reference_start, reference_start),
            (self.compare_reference_end, reference_end),
        ):
            editor.setDate(QDate(value.year, value.month, value.day))
        self.compare_sync_btn.setText(f"Usar {months} meses")
        if refresh:
            self._refresh_period_comparison()

    def _on_report_range_changed(self, _index: int) -> None:
        self._sync_comparison_to_selected_range(refresh=False)
        self.refresh()

    def _refresh_period_comparison(self) -> None:
        current_start = self.compare_current_start.date().toPython()
        current_end = self.compare_current_end.date().toPython()
        reference_start = self.compare_reference_start.date().toPython()
        reference_end = self.compare_reference_end.date().toPython()
        if current_start > current_end or reference_start > reference_end:
            QMessageBox.warning(
                self, APP_TITLE, "A data inicial não pode ser posterior à data final."
            )
            return
        comparison = self.analytics_service.compare_periods(
            current_start.isoformat(),
            current_end.isoformat(),
            reference_start.isoformat(),
            reference_end.isoformat(),
        )
        self._comparison_data = comparison
        self.period_comparison_chart.set_data(comparison)
        category_rows = list(comparison.get("categories", []) or [])
        active_categories = sum(
            1
            for row in category_rows
            if safe_float(row.get("current")) or safe_float(row.get("reference"))
        )
        inactive_categories = max(0, len(category_rows) - active_categories)
        self.comparison_scope_hint.setText(
            f"{_private_count(len(category_rows), self.app.theme.privacy)} categorias no comparador · "
            f"{_private_count(active_categories, self.app.theme.privacy)} com movimentos nos intervalos escolhidos"
            + (
                f" · {_private_count(inactive_categories, self.app.theme.privacy)} sem movimentos aparecem a zero."
                if inactive_categories
                else "."
            )
        )
        self._clear_metric_layout(self.comparison_summary)
        definitions = (
            ("income", "Receitas", GREEN, "📥", True),
            ("expenses", "Despesas", RED, "📤", False),
            ("savings", "Poupança", BLUE, "💰", True),
        )
        for index, (key, title, color, icon, increase_is_good) in enumerate(
            definitions
        ):
            metric = comparison.get("metrics", {}).get(key, {})
            current = safe_float(metric.get("current"))
            reference = safe_float(metric.get("reference"))
            delta = safe_float(metric.get("delta"))
            variation = format_period_variation(
                current,
                reference,
                privacy=self.app.theme.privacy,
            )
            private = self.app.theme.privacy
            good = delta >= 0 if increase_is_good else delta <= 0
            if abs(delta) < 0.005:
                status, tone = "Estável", "neutral"
            else:
                if key == "savings":
                    direction = "Aumentou" if delta > 0 else "Diminuiu"
                else:
                    direction = "Aumentaram" if delta > 0 else "Diminuíram"
                status = direction + (" · Melhorou" if good else " · Piorou")
                tone = "positive" if good else "negative"
            self.comparison_summary.addWidget(
                MetricCard(
                    title,
                    eur(current, self.app.theme.privacy),
                    (
                        ("+" if delta >= 0.005 and not private else "")
                        + eur(delta, private)
                        + f" · {variation['display']}"
                        + (f" ({variation['context']})" if variation["huge"] and not private else "")
                    ),
                    color,
                    icon,
                    status="" if private else status,
                    tone="neutral" if private else tone,
                ),
                0,
                index,
            )
        self.reflow_responsive_grid(self.comparison_summary)
        if self.should_compute_card(self.comparison_explanations_card):
            while self.comparison_explanations_card.v.count() > 1:
                item = self.comparison_explanations_card.v.takeAt(1)
                if item.widget():
                    item.widget().deleteLater()
            theme = self.app.theme
            tone_colors = {
                "positive": theme.positive,
                "negative": theme.negative,
                "warning": theme.warning,
                "neutral": theme.primary_color,
            }
            explanations = self.analytics_service.explain_period_variation(comparison)
            for explanation in explanations:
                delta = safe_float(explanation.get("delta"))
                is_material = abs(delta) >= 25.0
                raw_tone = str(explanation.get("tone") or "neutral")
                accent_hex = (
                    tone_colors.get(raw_tone, theme.primary_color)
                    if is_material
                    else theme.surface_subtle_border
                )
                delta_color = (
                    tone_colors.get(raw_tone, theme.primary_color)
                    if is_material
                    else theme.text
                )
                delta_text = (
                    ("+" if delta > 0 and not theme.privacy else "")
                    + eur(delta, theme.privacy)
                )
                variation = format_period_variation(
                    safe_float(explanation.get("current")),
                    safe_float(explanation.get("reference")),
                    privacy=theme.privacy,
                )
                change_text = str(variation["display"])
                context_text = f" · {variation['context']}" if variation["huge"] else ""
                label = QLabel(
                    f"<b>{html_text(_private_text(explanation.get('title'), theme.privacy))}</b> "
                    f"<span style='color:{delta_color}; font-weight:600;'>· {delta_text} ({change_text})</span>"
                    f"{context_text}<br>"
                    f"<span style='color:{theme.muted}'>"
                    f"{html_text(_private_text(explanation.get('message'), theme.privacy))} "
                    f"{variation['explanation'] if variation['huge'] else ''}</span>"
                )
                label.setWordWrap(True)
                label.setStyleSheet(
                    f"color: {theme.text}; "
                    f"background: {theme.surface_subtle}; "
                    f"border: 1px solid {theme.surface_subtle_border}; "
                    f"border-left: 3px solid {accent_hex}; "
                    f"border-radius: 10px; padding: 10px 12px;"
                )
                self.comparison_explanations_card.v.addWidget(label)

    def _refresh_anomalies(self) -> None:
        _start, end, days, period_label = self._period_window(self.months())
        self._anomalies = self.analytics_service.detect_financial_anomalies(
            date.fromisoformat(end), max(180, days + 120), days
        )
        if self.anomaly_card.title_label is not None:
            self.anomaly_card.title_label.setText(
                f"🔎 Deteção de anomalias · {period_label}"
            )
        self.anomaly_table.clearContents()
        self.anomaly_table.setRowCount(len(self._anomalies))
        severity_labels = {
            "critical": ("🚨 Crítica", RED),
            "warning": ("⚠️ Atenção", ORANGE),
            "info": ("ℹ️ Informação", BLUE),
        }
        for row, anomaly in enumerate(self._anomalies):
            label, color = severity_labels.get(
                str(anomaly.get("severity")), ("ℹ️ Informação", BLUE)
            )
            values = [
                label,
                anomaly.get("date") or "—",
                _private_text(f"{anomaly.get('title')} · {anomaly.get('message')}", self.app.theme.privacy),
                _private_text(anomaly.get("category") or "—", self.app.theme.privacy),
                eur(anomaly.get("amount", 0), self.app.theme.privacy),
            ]
            for column, value in enumerate(values):
                item = QTableWidgetItem(str(value))
                if column == 0:
                    item.setForeground(self.ink(color))
                if column == 4:
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                self.anomaly_table.setItem(row, column, item)

    def _open_anomaly(self, row: int, _column: int = 0) -> None:
        if not (0 <= row < len(getattr(self, "_anomalies", []))):
            return
        anomaly = self._anomalies[row]
        movements = self.app.pages.get("movimentos")
        if movements is None:
            return
        if hasattr(movements, "set_analysis_scope"):
            movements.set_analysis_scope(None)
        day = QDate.fromString(str(anomaly.get("date") or "")[:10], "yyyy-MM-dd")
        movements.search.setText(str(anomaly.get("search") or ""))
        if day.isValid():
            movements.period.setCurrentText("Personalizado")
            movements.start.setDate(day)
            movements.end.setDate(day)
        movements.refresh()
        self.app.goto("movimentos")

    def _reset_page_filters(self) -> None:
        self.range.setCurrentText("3 meses")
        self.seasonality_category.setCurrentIndex(0)
        self.merchant_limit.setCurrentIndex(1)
        today = date.today()
        current_start = today.replace(day=1)
        previous_end = add_months(today, -1)
        previous_start = previous_end.replace(day=1)
        self.compare_current_start.setDate(
            QDate(current_start.year, current_start.month, current_start.day)
        )
        self.compare_current_end.setDate(QDate(today.year, today.month, today.day))
        self.compare_reference_start.setDate(
            QDate(previous_start.year, previous_start.month, previous_start.day)
        )
        self.compare_reference_end.setDate(
            QDate(previous_end.year, previous_end.month, previous_end.day)
        )
        self.refresh()

    def _refresh_spending_diagnostics(self) -> None:
        start, end, _days, period_label = self._period_window(self.months())
        if any(
            self.should_compute_card(card)
            for card in (
                self.forecast_accuracy_card,
                self.forecast_causes_card,
            )
        ):
            forecast = self.analytics_service.forecast_accuracy(visible_months=12)
            self._forecast_accuracy_data = dict(forecast)
            self.forecast_accuracy_chart.set_data(forecast)
            forecast_coverage = dict(forecast.get("data_coverage") or {})
            self.show_data_basis(self.forecast_accuracy_card, forecast_coverage)
            self.show_data_basis(self.forecast_causes_card, forecast_coverage)
            previous_month = str(self.forecast_causes_month.currentData() or "")
            forecast_rows = list(forecast.get("rows", []) or [])
            self.forecast_causes_month.blockSignals(True)
            self.forecast_causes_month.clear()
            for row in forecast_rows:
                month = str(row.get("month") or "")
                self.forecast_causes_month.addItem(month_label(month), month)
            selected_index = self.forecast_causes_month.findData(previous_month)
            if selected_index < 0 and forecast_rows:
                worst = max(
                    forecast_rows,
                    key=lambda row: abs(safe_float(row.get("actual_delta"))),
                )
                selected_index = self.forecast_causes_month.findData(
                    str(worst.get("month") or "")
                )
            if selected_index >= 0:
                self.forecast_causes_month.setCurrentIndex(selected_index)
            self.forecast_causes_month.blockSignals(False)
            self._refresh_forecast_causes()
            if self.forecast_accuracy_card.title_label is not None:
                accuracy = safe_float(forecast.get("accuracy_pct"))
                status = "🟢" if accuracy >= 80 else "🟠" if accuracy >= 60 else "🔴"
                self.forecast_accuracy_card.title_label.setText(
                    f"{status} Previsão vs. realidade"
                )

        if self.should_compute_card(self.category_accuracy_card):
            category_accuracy = self.analytics_service.category_forecast_accuracy(
                visible_months=12
            )
            self._category_accuracy_data = dict(category_accuracy)
            self.category_accuracy_chart.set_data(category_accuracy)
            category_coverage = dict(category_accuracy.get("data_coverage") or {})
            self.show_data_basis(self.category_accuracy_card, category_coverage)
            best = dict(category_accuracy.get("best") or {})
            hardest = dict(category_accuracy.get("hardest") or {})
            if best and hardest:
                self.category_accuracy_summary.setText(
                    f"Maior qualidade: {best.get('category')} "
                    f"({percent(best.get('accuracy_pct', 0), self.app.theme.privacy)}; "
                    f"cobertura {percent(best.get('interval_coverage_pct', 0), self.app.theme.privacy)}). "
                    f"Menor qualidade: {hardest.get('category')} "
                    f"({percent(hardest.get('accuracy_pct', 0), self.app.theme.privacy)}). "
                    "A nota penaliza erro e faixas demasiado largas."
                )
            else:
                self.category_accuracy_summary.setText(
                    "Ainda não existem meses suficientes para comparar categorias."
                )

        if self.should_compute_card(self.seasonality_card):
            category = str(self.seasonality_category.currentData() or "")
            seasonality = self.analytics_service.spending_seasonality(
                start,
                end,
                category=category,
            )
            self.seasonality_chart.set_data(seasonality)
            if self.seasonality_card.title_label is not None:
                scope = category or "todas as categorias"
                self.seasonality_card.title_label.setText(
                    f"🗓 Sazonalidade · {scope} · {period_label}"
                )

        if self.should_compute_card(self.merchant_pareto_card):
            pareto = self.analytics_service.merchant_pareto(
                start,
                end,
                limit=int(self.merchant_limit.currentData() or 12),
            )
            self.merchant_pareto_chart.set_data(pareto)
            merchant_count = int(pareto.get("merchants_count", 0) or 0)
            concentration = int(pareto.get("concentration_80_count", 0) or 0)
            self.merchant_pareto_summary.setText(
                (
                    f"{merchant_count} comerciante(s) no período · "
                    f"os primeiros {concentration} concentram cerca de 80% da despesa."
                )
                if merchant_count
                else "Sem despesas com comerciante ou descrição no período."
            )
            if self.merchant_pareto_card.title_label is not None:
                self.merchant_pareto_card.title_label.setText(
                    f"🏪 Concentração 80/20 por comerciante · {period_label}"
                )

    def months(self) -> int:
        # BUG-UI-05: an empty combo must not crash the page; fall back to the
        # last 6 months so every caller keeps a sane rolling window.
        text = self.range.currentText() if self.range.count() else ""
        if not text:
            return 6
        try:
            return int(text.split()[0])
        except (ValueError, IndexError):
            return 6

    @staticmethod
    def _period_window(
        months: int, reference: date | None = None
    ) -> tuple[str, str, int, str]:
        """Return the rolling window represented by the period selector."""
        selected_months = max(1, int(months or 1))
        end = reference or date.today()
        start, end, days = rolling_month_window(end, selected_months)
        label = f"últimos {selected_months} meses"
        return start.isoformat(), end.isoformat(), days, label

    def _report_period(self) -> tuple[str, str]:
        start = str(getattr(self, "_report_start", "") or "")
        end = str(getattr(self, "_report_end", "") or "")
        if start and end:
            return start, end
        start, end, _days, _label = self._period_window(self.months())
        return start, end

    def _comparison_detail_payload(self, item: dict[str, Any]) -> dict[str, Any]:
        comparison = dict(getattr(self, "_comparison_data", {}) or {})
        current = dict(comparison.get("current") or {})
        reference = dict(comparison.get("reference") or {})
        category = str(item.get("category") or "Categoria")
        current_rows = movement_evidence_rows(
            self.repo,
            self.app.theme,
            str(current.get("start") or ""),
            str(current.get("end") or ""),
            category=category,
            kind="Despesas",
            limit=6,
        )
        reference_rows = movement_evidence_rows(
            self.repo,
            self.app.theme,
            str(reference.get("start") or ""),
            str(reference.get("end") or ""),
            category=category,
            kind="Despesas",
            limit=6,
        )
        for row in current_rows:
            row["subtitle"] = f"Atual · {row.get('subtitle', '')}"
        for row in reference_rows:
            row["subtitle"] = f"Referência · {row.get('subtitle', '')}"
        delta = safe_float(item.get("delta"))
        return {
            "icon": "↔",
            "title": "Comparação de períodos",
            "subtitle": category,
            "explanation": (
                "Compara a mesma categoria nos dois intervalos escolhidos. "
                "A evidência identifica de que período vem cada movimento."
            ),
            "metrics": [
                {
                    "label": "Período atual",
                    "value": eur(item.get("current", 0), self.app.theme.privacy),
                    "tone": "neutral",
                },
                {
                    "label": "Referência",
                    "value": eur(item.get("reference", 0), self.app.theme.privacy),
                    "tone": "neutral",
                },
                {
                    "label": "Diferença",
                    "value": eur(delta, self.app.theme.privacy),
                    "tone": "negative" if delta > 0 else "positive",
                },
                {
                    "label": "Variação",
                    "value": percent(item.get("change_pct", 0), self.app.theme.privacy),
                    "tone": "negative" if delta > 0 else "positive",
                },
            ],
            "rows_title": "Movimentos nos dois períodos",
            "rows": current_rows + reference_rows,
            "show_empty_rows": True,
            "empty_rows_text": "Não existem movimentos nesta categoria.",
        }

    def _open_comparison_current(self, item: dict[str, Any]) -> None:
        comparison = dict(getattr(self, "_comparison_data", {}) or {})
        current = dict(comparison.get("current") or {})
        open_movements_view(
            self.app,
            start=str(current.get("start") or ""),
            end=str(current.get("end") or ""),
            kind="Despesas",
            category=str(item.get("category") or ""),
        )

    def _forecast_month_period(
        self,
        item: dict[str, Any],
    ) -> tuple[str, str]:
        start, end = self._report_period()
        return period_for_chart_item(
            item,
            fallback_start=start,
            fallback_end=end,
            clip_to_fallback=False,
        )

    def _forecast_accuracy_detail_payload(
        self,
        item: dict[str, Any],
    ) -> dict[str, Any]:
        start, end = self._forecast_month_period(item)
        payload = movement_detail_payload(
            self.repo,
            self.app.theme,
            title="Previsão vs. realidade",
            item=item,
            start=start,
            end=end,
            kind="Despesas",
            explanation=(
                "A previsão foi calculada apenas com meses anteriores. "
                "Os movimentos abaixo formam o valor real usado na comparação."
            ),
            rows_title="Despesas reais do mês",
        )
        payload["icon"] = "🎯"
        return payload

    def _open_forecast_month(self, item: dict[str, Any]) -> None:
        start, end = self._forecast_month_period(item)
        open_movements_view(
            self.app,
            start=start,
            end=end,
            kind="Despesas",
        )

    def _selected_forecast_row(self) -> dict[str, Any]:
        month = str(self.forecast_causes_month.currentData() or "")
        rows = list(getattr(self, "_forecast_accuracy_data", {}).get("rows", []))
        return next(
            (dict(row) for row in rows if str(row.get("month") or "") == month),
            {},
        )

    def _refresh_forecast_causes(self, _index: int = -1) -> None:
        row = self._selected_forecast_row()
        self.forecast_causes_chart.set_data(row)
        if not row:
            self.forecast_causes_summary.setText(
                "Ainda não existe um mês completo com erro explicável."
            )
            return
        difference = safe_float(row.get("actual")) - safe_float(row.get("predicted"))
        direction = (
            "acima do previsto"
            if difference > 0
            else "abaixo do previsto"
            if difference < 0
            else "igual ao previsto"
        )
        self.forecast_causes_summary.setText(
            f"{_private_text(row.get('cause_headline', ''), self.app.theme.privacy)} O total real ficou "
            f"{eur(abs(difference), self.app.theme.privacy)} {direction}. "
            "As barras reconciliam as categorias que empurraram a despesa "
            "para cima ou para baixo."
        )

    def _forecast_cause_detail_payload(
        self,
        item: dict[str, Any],
    ) -> dict[str, Any]:
        row = self._selected_forecast_row()
        start, end = self._forecast_month_period(row)
        category = str(item.get("category") or "")
        effective_category = "" if category == "Estimativa geral" else category
        payload = movement_detail_payload(
            self.repo,
            self.app.theme,
            title="Causa do erro da previsão",
            item=item,
            start=start,
            end=end,
            category=effective_category,
            kind="Despesas",
            subtitle=f"{category} · {row.get('month', '')}",
            explanation=str(item.get("reason") or "Variação face ao padrão recente."),
            rows_title="Despesas reais que explicam a categoria",
        )
        payload["icon"] = "🧭"
        return payload

    def _open_forecast_cause(self, item: dict[str, Any]) -> None:
        row = self._selected_forecast_row()
        start, end = self._forecast_month_period(row)
        category = str(item.get("category") or "")
        open_movements_view(
            self.app,
            start=start,
            end=end,
            kind="Despesas",
            category="" if category == "Estimativa geral" else category,
        )

    def _category_accuracy_period(self) -> tuple[str, str]:
        data = dict(getattr(self, "_category_accuracy_data", {}) or {})
        start = str(data.get("period_start") or "")
        end = str(data.get("period_end") or "")
        return (start, end) if start and end else self._report_period()

    def _category_accuracy_detail_payload(
        self,
        item: dict[str, Any],
    ) -> dict[str, Any]:
        start, end = self._category_accuracy_period()
        category = str(item.get("category") or "")
        payload = movement_detail_payload(
            self.repo,
            self.app.theme,
            title="Qualidade prevista da categoria",
            item=item,
            start=start,
            end=end,
            category=category,
            kind="Despesas",
            subtitle=f"{category} · {item.get('status', '')}",
            explanation=(
                "A qualidade combina erro pontual, resultados dentro da faixa, "
                "calibração e largura do intervalo sem usar dados futuros. "
                "Assim, uma faixa demasiado larga deixa de parecer precisa só "
                "porque inclui todos os resultados."
            ),
            rows_title="Maiores movimentos no histórico avaliado",
        )
        payload["icon"] = "🧩"
        return payload

    def _open_category_accuracy(self, item: dict[str, Any]) -> None:
        start, end = self._category_accuracy_period()
        open_movements_view(
            self.app,
            start=start,
            end=end,
            kind="Despesas",
            category=str(item.get("category") or ""),
        )

    def _seasonality_detail_payload(
        self,
        item: dict[str, Any],
    ) -> dict[str, Any]:
        start, end = self._report_period()
        category = str(self.seasonality_category.currentData() or "")
        return movement_detail_payload(
            self.repo,
            self.app.theme,
            title="Sazonalidade das despesas",
            item=item,
            start=start,
            end=end,
            category=category,
            kind="Despesas",
            month_number=int(item.get("month", 1) or 1),
            weekday=int(item.get("weekday", 0) or 0),
            subtitle=(
                f"{item.get('weekday_label') or ''} · {item.get('month_label') or ''}"
            ),
            explanation=(
                "A célula agrega apenas este dia da semana e este mês do ano "
                "dentro do período analisado; os dias sem despesa entram na média."
            ),
            rows_title="Movimentos exatos desta célula",
        )

    def _open_seasonality_period(self, _item: dict[str, Any]) -> None:
        start, end = self._report_period()
        open_movements_view(
            self.app,
            start=start,
            end=end,
            kind="Despesas",
            category=str(self.seasonality_category.currentData() or ""),
        )

    @staticmethod
    def _is_aggregate_merchant(merchant: str) -> bool:
        return merchant.startswith("Outros (") and merchant.endswith(")")

    def _merchant_detail_payload(self, item: dict[str, Any]) -> dict[str, Any]:
        start, end = self._report_period()
        merchant = str(item.get("merchant") or "Sem comerciante")
        aggregate = self._is_aggregate_merchant(merchant)
        return movement_detail_payload(
            self.repo,
            self.app.theme,
            title="Concentração por comerciante",
            item=item,
            start=start,
            end=end,
            kind="Despesas",
            search_text="" if aggregate else merchant,
            subtitle=merchant,
            explanation=(
                "Este ponto reúne os comerciantes fora do limite visível; "
                "a lista mostra as maiores despesas do período."
                if aggregate
                else (
                    "A barra soma os movimentos cuja descrição ou comerciante "
                    "corresponde à seleção."
                )
            ),
            rows_title="Movimentos que formam este total",
        )

    def _open_merchant_movements(self, item: dict[str, Any]) -> None:
        start, end = self._report_period()
        merchant = str(item.get("merchant") or "")
        open_movements_view(
            self.app,
            start=start,
            end=end,
            kind="Despesas",
            search_text="" if self._is_aggregate_merchant(merchant) else merchant,
        )

    def _balance_point_period(self, item: dict[str, Any]) -> tuple[str, str]:
        start, end = self._report_period()
        return period_for_chart_item(
            item,
            fallback_start=start,
            fallback_end=end,
        )

    def _balance_detail_payload(self, item: dict[str, Any]) -> dict[str, Any]:
        start, end = self._balance_point_period(item)
        return movement_detail_payload(
            self.repo,
            self.app.theme,
            title="Evolução do saldo",
            item=item,
            start=start,
            end=end,
            explanation=(
                "Mostra o saldo no ponto selecionado e os movimentos financeiros "
                "que ocorreram nesse intervalo."
            ),
        )

    def _open_balance_movements(self, item: dict[str, Any]) -> None:
        start, end = self._balance_point_period(item)
        open_movements_view(self.app, start=start, end=end)

    def _category_detail_payload(self, item: dict[str, Any]) -> dict[str, Any]:
        start, end = self._report_period()
        category = str(item.get("label") or item.get("category") or "")
        return movement_detail_payload(
            self.repo,
            self.app.theme,
            title="Categorias do período",
            item=item,
            start=start,
            end=end,
            category=category,
            kind="Despesas",
            subtitle=category,
        )

    def _open_report_category(self, category: str) -> None:
        start, end = self._report_period()
        open_movements_view(
            self.app,
            start=start,
            end=end,
            kind="Despesas",
            category=category,
        )

    def _refresh_tax(self) -> None:
        year = date.today().year
        self.tax_card.set_summary(
            build_efatura_deductions_summary(
                self.repo.q(
                    "SELECT t.date, COALESCE(NULLIF(m.payment_date,''),t.date) AS payment_date, "
                    "t.description, t.amount, t.category FROM transactions t "
                    "LEFT JOIN transaction_meta m ON m.transaction_id=t.id "
                    "WHERE t.amount<0 AND COALESCE(NULLIF(m.payment_date,''),t.date) BETWEEN ? AND ?",
                    (f"{year}-01-01", date.today().isoformat()),
                ),
                fiscal_year=year,
            ),
            privacy=self.app.theme.privacy,
        )

    def refresh(self):
        self._refresh_tax()
        months = self.months()
        start, end, days, period_label = self._period_window(months)
        self._report_start = start
        self._report_end = end
        balance_points = self.analytics_service.balance_forecast_series(
            historical_days=days,
            forecast_days=30,
        )
        self.balance_chart.set_points(balance_points)
        balance_coverage = next(
            (
                dict(point.get("data_coverage") or {})
                for point in balance_points
                if point.get("data_coverage")
            ),
            {},
        )
        if balance_coverage:
            self.show_data_basis(self.balance_card, balance_coverage)
        self.category_chart.set_data(self.analytics_service.category_totals(start, end))
        if self.category_card.title_label is not None:
            self.category_card.title_label.setText(
                f"🍩 Categorias do período · {period_label}"
            )
        self.category_chart.setAccessibleDescription(
            f"Distribuição das despesas por categoria nos {period_label}, "
            f"de {start} a {end}."
        )
        if self.balance_card.title_label is not None:
            self.balance_card.title_label.setText(
                f"📈 Evolução do saldo · {period_label}"
            )
        if self.history_card.title_label is not None:
            self.history_card.title_label.setText(
                f"📅 Histórico mensal · {period_label}"
            )

        summaries = self.analytics_service.monthly_summary_for_period(start, end)
        income = sum(safe_float(r.get("income", 0)) for r in summaries)
        expenses = sum(
            safe_float(r.get("expenses", r.get("expense", 0))) for r in summaries
        )
        savings = income - expenses
        rate = (savings / income * 100) if income else 0
        # The month in progress would pull the average down.
        whole = [r for r in summaries if str(r.get("month")) < end[:7]] or summaries
        monthly = sum(
            safe_float(r.get("income")) - safe_float(r.get("expenses", r.get("expense")))
            for r in whole
        ) / max(1, len(whole))
        self.clear_summary()
        for i, m in enumerate(
            [
                (
                    "Receitas",
                    eur(income, self.app.theme.privacy),
                    "",
                    GREEN,
                    "↓",
                ),
                (
                    "Despesas",
                    eur(expenses, self.app.theme.privacy),
                    "",
                    RED,
                    "↑",
                ),
                (
                    "Poupança",
                    eur(savings, self.app.theme.privacy),
                    f"{percent(rate, self.app.theme.privacy)} das receitas" if income else "",
                    BLUE,
                    "=",
                ),
                (
                    "Poupança por mês",
                    eur(monthly, self.app.theme.privacy),
                    "",
                    PURPLE,
                    "≈",
                ),
            ]
        ):
            card = MetricCard(*m)
            if i < 3:
                kind = ("Receitas", "Despesas", "Todos")[i]
                card_opens_movements(card, self.app, start=start, end=end, kind=kind)
            self.summary.addWidget(card, 0, i)
        self.reflow_responsive_grid(self.summary)
        self.table.setRowCount(len(summaries))
        for row, r in enumerate(summaries):
            inc = safe_float(r.get("income", 0))
            exp = safe_float(r.get("expenses", r.get("expense", 0)))
            sav = safe_float(r.get("savings", inc - exp))
            sr = (sav / inc * 100) if inc else safe_float(r.get("savings_rate", 0))
            vals = [
                r.get("month", ""),
                eur(inc, self.app.theme.privacy),
                eur(exp, self.app.theme.privacy),
                eur(sav, self.app.theme.privacy),
                percent(sr, self.app.theme.privacy),
            ]
            for col, val in enumerate(vals):
                item = QTableWidgetItem(str(val))
                if col > 0:
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                self.table.setItem(row, col, item)
        if self.should_compute_card(self.comparison_card) or self.should_compute_card(
            self.comparison_explanations_card
        ):
            self._refresh_period_comparison()
        if self.should_compute_card(self.anomaly_card):
            self._refresh_anomalies()
        if any(
            self.should_compute_card(card)
            for card in (
                self.forecast_accuracy_card,
                self.forecast_causes_card,
                self.category_accuracy_card,
                self.seasonality_card,
                self.merchant_pareto_card,
            )
        ):
            self._refresh_spending_diagnostics()

    def export_txt(self):
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Exportar análise",
            str(Path.home() / "analise_financeira.txt"),
            "Texto (*.txt)",
        )
        if not path:
            return
        try:
            start, end, _days, _label = self._period_window(self.months())
            summaries = self.analytics_service.monthly_summary_for_period(start, end)
            privacy = self.app.theme.privacy
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write("Análise financeira\n\n")
                for r in summaries:
                    inc = safe_float(r.get("income", 0))
                    exp = safe_float(r.get("expenses", r.get("expense", 0)))
                    sav = safe_float(r.get("savings", inc - exp))
                    sr = (sav / inc * 100) if inc else safe_float(r.get("savings_rate", 0))
                    rate_str = "•••%" if privacy else f"{decimal_comma(sr)}%"
                    f.write(
                        f"{r.get('month', '')}: receitas {eur(inc, privacy)}, "
                        f"despesas {eur(exp, privacy)}, poupança {eur(sav, privacy)}, "
                        f"taxa {rate_str}\n"
                    )
            QMessageBox.information(self, APP_TITLE, f"Exportado para:\n{path}")
        except PermissionError as exc:
            log_exception(f"Ficheiro de análise bloqueado em {path}", exc)
            QMessageBox.critical(
                self,
                "Ficheiro em Uso",
                f"Não foi possível gravar '{Path(path).name}'. O ficheiro está aberto noutro programa. Feche o ficheiro e tente novamente.",
            )
        except Exception as exc:
            log_exception(f"Falha ao exportar análise para {path}", exc)
            QMessageBox.critical(self, APP_TITLE, f"Erro ao exportar análise:\n{exc}")


from .history import HistoryPage as HistoryPage

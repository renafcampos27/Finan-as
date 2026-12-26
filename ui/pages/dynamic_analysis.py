from __future__ import annotations

import csv
from datetime import date
from math import fsum
from pathlib import Path
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QDate, Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDateEdit,
    QFileDialog,
    QGridLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
)

from database.repo.analysis_scope import AnalysisScope
from ui.components import BarChart, GlassCard, MetricCard
from ui.chart_detail_support import (
    open_movements_view,
    period_for_chart_item,
)
from ui.core import BasePage, clear_layout_recursive, prepare_date_edit
from ui.core.smart_table import SmartTableWidgetItem as QTableWidgetItem
from utils.category_style import category_color
from utils.output_security import csv_decimal_row, privacy_export_row
from utils.app_logging import log_exception
from utils.helpers import (
    APP_TITLE,
    BLUE,
    GREEN,
    ORANGE,
    PINK,
    PURPLE,
    TEAL,
    YELLOW,
    eur,
    format_iso_date,
    percent,
    safe_float,
    to_qdate,
)

if TYPE_CHECKING:
    from main import LiquidFinanceApp


class DynamicAnalysisPage(BasePage):
    NEEDS_MOVEMENTS = True

    def __init__(self, app: "LiquidFinanceApp"):
        super().__init__(
            app,
            "Análise dinâmica",
            "Agrupa e filtra por categoria, comerciante ou forma de pagamento",
        )
        filters = GlassCard(strong=True)
        self.filters_card = filters
        grid = QGridLayout()
        grid.setSpacing(10)
        self.basis = QComboBox()
        self.basis.addItems(["Pagamento", "Compra"])
        self.group = QComboBox()
        self.group.addItems(
            [
                "Categoria",
                "Subcategoria",
                "Comerciante",
                "Forma de pagamento",
                "Conta",
                "Etiqueta",
                "Mês",
            ]
        )
        self.kind = QComboBox()
        self.kind.addItems(["Despesas", "Receitas", "Todos", "Saldo"])
        self.start = QDateEdit()
        prepare_date_edit(self.start, self.app.theme)
        self.start.setDate(to_qdate(date.today().replace(month=1, day=1)))
        self.end = QDateEdit()
        prepare_date_edit(self.end, self.app.theme)
        self.end.setDate(QDate.currentDate())
        self.refresh_btn = QPushButton("Atualizar análise")
        self.refresh_btn.setObjectName("Primary")
        self.export_btn = QPushButton("Exportar CSV")
        grid.addWidget(QLabel("Base"), 0, 0)
        grid.addWidget(self.basis, 0, 1)
        grid.addWidget(QLabel("Agrupar por"), 0, 2)
        grid.addWidget(self.group, 0, 3)
        grid.addWidget(QLabel("Tipo"), 0, 4)
        grid.addWidget(self.kind, 0, 5)
        grid.addWidget(QLabel("Início"), 1, 0)
        grid.addWidget(self.start, 1, 1)
        grid.addWidget(QLabel("Fim"), 1, 2)
        grid.addWidget(self.end, 1, 3)
        grid.addWidget(self.refresh_btn, 1, 4)
        grid.addWidget(self.export_btn, 1, 5)
        filters.v.addLayout(grid)
        self.summary = QGridLayout()
        self.summary.setSpacing(14)
        self.register_responsive_grid(
            self.summary, max_columns=4, min_column_width=190
        )
        self.chart = BarChart(lambda: self.app.theme)
        self.chart.setAccessibleName("Resultados da análise dinâmica")
        self.chart.configure_details(
            self._group_detail_payload,
            action_label="Abrir movimentos relacionados",
            action_handler=self._open_group_movements,
        )
        self.results_card = GlassCard("Top resultados", strong=True)
        self.results_card.set_compact_header()
        self.results_card.v.addWidget(self.chart)
        self.table = QTableWidget(0, 4)
        self.table.cellDoubleClicked.connect(self._open_table_group)
        self.table.setProperty("columnPersistenceId", "dynamic_analysis.results")
        self.table.setHorizontalHeaderLabels(["Grupo", "Total", "Movimentos", "Peso"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        table_card = GlassCard("Tabela dinâmica", strong=True)
        table_card.v.addWidget(self.table)
        body_grid = QGridLayout()
        body_grid.setSpacing(16)
        body_grid.addWidget(self.results_card, 0, 0)
        body_grid.addWidget(table_card, 0, 1)
        body_grid.setColumnStretch(0, 1)
        body_grid.setColumnStretch(1, 1)
        self.register_filter_panel(filters)
        self.body.addWidget(filters)
        self.body.addLayout(self.summary)
        self.body.addLayout(body_grid)
        self.refresh_btn.clicked.connect(self.refresh)
        self.export_btn.clicked.connect(self.export_csv)
        self.group.currentTextChanged.connect(self._show_all_dates_for_tags)
        for w in [self.basis, self.group, self.kind, self.start, self.end]:
            text_changed = getattr(w, "currentTextChanged", None)
            if text_changed is not None:
                text_changed.connect(lambda *_: self.refresh())
            date_changed = getattr(w, "dateChanged", None)
            if date_changed is not None:
                date_changed.connect(lambda *_: self.refresh())
        self.refresh()

    def rows(self) -> list[dict[str, Any]]:
        return self.repo.dynamic_grouped(
            self.start.date().toPython().isoformat(),
            self.end.date().toPython().isoformat(),
            self.group.currentText(),
            self.basis.currentText(),
            self.kind.currentText(),
        )

    def _open_table_group(self, row: int, _column: int) -> None:
        cell = self.table.item(row, 0)
        if cell:
            self._open_group_movements({"label": cell.text(), "table": True})

    def _group_detail_scope(self, item: dict[str, Any]) -> AnalysisScope:
        label = str(item.get("label") or "")
        keys = self._group_keys.get(label)
        if not item.get("table") and label == self._other_label:
            keys = self._other_keys
        if not keys:
            raise ValueError("O grupo já não está disponível. Atualiza a análise.")
        start = self.start.date().toPython().isoformat()
        end = self.end.date().toPython().isoformat()
        group = self.group.currentText()
        if group == "Mês" and len(keys) == 1:
            first, last = period_for_chart_item(
                {"month": keys[0], "resolution": "monthly"},
                fallback_start=start, fallback_end=end,
            )
            start, end = max(start, first), min(end, last)
        return AnalysisScope(start, end, self.basis.currentText(), self.kind.currentText(),
                             group, keys, label)

    def _group_detail_payload(self, item: dict[str, Any]) -> dict[str, Any]:
        scope = self._group_detail_scope(item)
        private = self.app.theme.privacy
        data = self.repo.transactions_filtered_payload_operation(
            scope=scope, limit=10, include_summary=False
        )()
        rows = []
        for row in data["rows"]:
            subtitle = f"{row['category']} · {row['account']}"
            if row["split_contribution"]:
                subtitle += " · original " + eur(row["original_amount"], private)
            rows.append({
                "date": format_iso_date(row["financial_date"]),
                "title": "Movimento" if private else row["description"],
                "subtitle": "•••" if private else subtitle,
                "value": eur(row["amount"], private),
                "tone": "positive" if row["amount"] > 0 else "negative",
            })
        return {
            "title": "Detalhe da análise dinâmica",
            "subtitle": f"{scope.group} · " + ("•••" if private else scope.label),
            "explanation": f"Data de {scope.basis.lower()} · {scope.kind}. "
                           "Nas categorias, o valor corresponde à parte selecionada da divisão.",
            "rows_title": "Movimentos mais recentes (até 10)",
            "rows": rows, "show_empty_rows": True,
            "empty_rows_text": "Sem movimentos nesta seleção.",
        }

    def _open_group_movements(self, item: dict[str, Any]) -> None:
        try:
            scope = self._group_detail_scope(item)
        except ValueError:
            self.refresh()
            return
        open_movements_view(self.app, start=scope.start, end=scope.end,
                            kind=scope.kind, scope=scope)

    def _show_all_dates_for_tags(self, group: str) -> None:
        """A trip or a project is asked for as a whole, not for this month."""
        if group != "Etiqueta":
            return
        first = self.repo.q("SELECT MIN(date) AS day FROM transactions")[0]["day"]
        day = QDate.fromString(str(first or "")[:10], "yyyy-MM-dd")
        if day.isValid() and day < self.start.date():
            self.start.blockSignals(True)
            self.start.setDate(day)
            self.start.blockSignals(False)

    def _reset_page_filters(self) -> None:
        controls = [self.basis, self.group, self.kind, self.start, self.end]
        for control in controls:
            control.blockSignals(True)
        self.basis.setCurrentText("Pagamento")
        self.group.setCurrentText("Categoria")
        self.kind.setCurrentText("Despesas")
        self.start.setDate(to_qdate(date.today().replace(month=1, day=1)))
        self.end.setDate(QDate.currentDate())
        for control in controls:
            control.blockSignals(False)
        self.refresh()

    def clear_summary(self) -> None:
        clear_layout_recursive(self.summary)

    def refresh(self) -> None:
        rows = self.rows()
        kind = self.kind.currentText()
        amounts = [safe_float(row["total"]) for row in rows]
        total_magnitude = sum(abs(amount) for amount in amounts)
        total = fsum(amounts) if kind == "Saldo" else total_magnitude
        movements = (rows[0]["unique_count"] if rows and "unique_count" in rows[0]
                     else sum(int(r["movements"]) for r in rows))
        self._group_keys = {r["label"]: (r.get("key", r["label"]),) for r in rows}
        self.clear_summary()
        metrics = [
            (
                "Total",
                eur(total, self.app.theme.privacy),
                "",
                BLUE,
                "Σ",
            ),
            ("Movimentos", str(movements), "", GREEN, "#"),
            ("Grupos", str(len(rows)), "", PURPLE, "▥"),
        ]
        for i, m in enumerate(metrics):
            self.summary.addWidget(MetricCard(*m), 0, i)
        self.reflow_responsive_grid(self.summary)
        by_category = self.group.currentText() == "Categoria"
        colors = [GREEN, BLUE, PURPLE, ORANGE, PINK, TEAL, YELLOW]
        self.chart.set_items(
            [
                (
                    r["label"],
                    safe_float(r["total"]),
                    category_color(r["label"])
                    if by_category
                    else colors[i % len(colors)],
                )
                for i, r in enumerate(rows[:10])
            ],
            signed=kind == "Saldo",
        )
        self._other_label = self.chart.items[-1][0] if self.chart.other_members else None
        self._other_keys = tuple(self._group_keys[name][0] for name in self.chart.other_members)
        self.table.clearContents()
        self.table.setRowCount(len(rows))
        for row, r in enumerate(rows):
            weight = abs(amounts[row]) / total_magnitude * 100 if total_magnitude else 0
            vals = [
                r["label"],
                eur(r["total"], self.app.theme.privacy),
                str(r["movements"]),
                percent(weight),
            ]
            for col, val in enumerate(vals):
                item = QTableWidgetItem(str(val))
                if col in (1, 2, 3):
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                self.table.setItem(row, col, item)

    def export_csv(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Exportar análise dinâmica",
            str(Path.home() / "analise_dinamica.csv"),
            "CSV (*.csv)",
        )
        if not path:
            return
        try:
            rows = self.rows()
            with open(path, "w", newline="", encoding="utf-8-sig") as f:
                writer = csv.writer(f, delimiter=";")
                writer.writerow(["grupo", "total", "movimentos"])
                group_text = self.group.currentText()
                group_field = (
                    "merchant"
                    if group_text == "Comerciante"
                    else "account"
                    if group_text in ("Conta", "Forma de pagamento")
                    else "category"
                    if group_text in ("Categoria", "Subcategoria")
                    else "group"
                )
                for r in rows:
                    writer.writerow(
                        csv_decimal_row(privacy_export_row(
                            [r["label"], r["total"], r["movements"]],
                            [group_field, "total", "count"],
                            self.app.theme.privacy,
                            mask_categories=self.app.theme.privacy,
                        ))
                    )
            QMessageBox.information(self, APP_TITLE, f"Exportado para:\n{path}")
        except Exception as exc:
            log_exception(f"Falha ao exportar análise dinâmica para {path}", exc)
            QMessageBox.critical(self, APP_TITLE, f"Erro ao exportar CSV:\n{exc}")

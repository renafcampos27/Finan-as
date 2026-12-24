"""Annual company reports in the investment detail dialog."""

from __future__ import annotations

import re
import sqlite3
from datetime import date

from PySide6.QtCore import QDate, QLocale, Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QComboBox,
    QDateEdit,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QGridLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from services.company_fundamentals import (
    CompanyAnnualReport,
    company_report_with_peers,
    save_company_report,
)
from ui.core.layouts import FlowLayout
from ui.core.widgets import LiquidSheetDialog
from utils.app_logging import log_exception


_FIGURES = (
    ("revenue", "Receitas"),
    ("prior_revenue", "Receitas do exercício anterior"),
    ("operating_income", "Resultado operacional"),
    ("operating_cash_flow", "Fluxo de caixa operacional"),
)
_MILLION = 1_000_000
_PT = QLocale(QLocale.Language.Portuguese, QLocale.Country.Portugal)


def _format_pct(value: float | None, *, signed: bool = False) -> str:
    if value is None:
        return "N/D"
    prefix = "+" if signed and value > 0 else ""
    return f"{prefix}{_PT.toString(value, 'f', 1)}%"


class CompanyReportDialog(LiquidSheetDialog):
    """Capture figures and dates exactly as presented in an annual report."""

    def __init__(
        self,
        parent: QWidget,
        *,
        identity: tuple[str, str] | None = None,
        name: str = "",
        existing: CompanyAnnualReport | None = None,
        reference: CompanyAnnualReport | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Registar relatório anual")
        self.setMinimumWidth(420)
        self.report: CompanyAnnualReport | None = None
        self.reference = reference

        form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.set_content_layout(form)
        model = existing or reference
        ticker, exchange = identity or ("", "")
        self.ticker = QLineEdit(ticker)
        self.exchange = QLineEdit(exchange)
        self.name = QLineEdit(existing.name if existing else name)
        self.sector = QLineEdit(model.sector if model else "")
        self.currency = QLineEdit(model.currency if model else "")
        self.source = QLineEdit(existing.source_url if existing else "")
        self.source.setPlaceholderText("https://…")
        self.currency.setPlaceholderText("EUR, USD…")
        for label, field, limit in (
            ("Ticker", self.ticker, 24),
            ("Bolsa", self.exchange, 24),
            ("Empresa", self.name, 100),
            ("Setor", self.sector, 80),
            ("Moeda", self.currency, 3),
        ):
            field.setMaxLength(limit)
            form.addRow(label, field)
        for field in (self.ticker, self.exchange):
            field.setReadOnly(identity is not None)
        for field in (self.sector, self.currency):
            field.setReadOnly(reference is not None)

        year = date.today().year - 1
        self.period_start = QDateEdit(QDate(model.period_start if model else date(year, 1, 1)))
        self.period_end = QDateEdit(QDate(model.period_end if model else date(year, 12, 31)))
        for label, field in (
            ("Início do exercício", self.period_start),
            ("Fecho do exercício", self.period_end),
        ):
            field.setDisplayFormat("dd/MM/yyyy")
            field.setMaximumDate(QDate.currentDate())
            field.setCalendarPopup(reference is None)
            field.setReadOnly(reference is not None)
            form.addRow(label, field)

        hint = QLabel("Valores em milhões, sem separador de milhares.")
        hint.setWordWrap(True)
        hint.setObjectName("Subtle")
        form.addRow(hint)
        self.figures: dict[str, QLineEdit] = {}
        for key, label in _FIGURES:
            field = QLineEdit()
            field.setMaxLength(32)
            if existing is not None:
                millions = getattr(existing, key) / _MILLION
                field.setText(f"{millions:.6f}".rstrip("0").rstrip(".").replace(".", ","))
            self.figures[key] = field
            form.addRow(label, field)
        self.source.setMaxLength(2048)
        form.addRow("Link do relatório", self.source)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Save).setText("Guardar relatório")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Cancelar")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.set_action_buttons(buttons)

    def accept(self) -> None:
        figures: dict[str, float] = {}
        for key, label in _FIGURES:
            field = self.figures[key]
            value = field.text().strip()
            if not re.fullmatch(r"[+-]?[0-9]+(?:[.,][0-9]{1,6})?", value):
                QMessageBox.warning(self, self.windowTitle(), f"Indica um valor válido em «{label}».")
                field.setFocus()
                return
            figures[key] = float(value.replace(",", ".")) * _MILLION
        try:
            report = CompanyAnnualReport(
                ticker=self.ticker.text(),
                exchange=self.exchange.text(),
                name=self.name.text(),
                sector=self.sector.text(),
                currency=self.currency.text(),
                period_start=self.period_start.date().toPython(),
                period_end=self.period_end.date().toPython(),
                source_url=self.source.text(),
                **figures,
            )
            if self.reference is not None and report.identity == self.reference.identity:
                raise ValueError("Indica uma empresa diferente para comparar.")
        except ValueError as exc:
            QMessageBox.warning(self, self.windowTitle(), str(exc))
            return
        self.report = report
        super().accept()


class CompanyAnalysisSection(QWidget):
    """Expandable published figures and a comparison with an equivalent report."""

    def __init__(self, repo, identity: tuple[str, str] | None, holding_name: str) -> None:
        super().__init__()
        self.repo = repo
        self.identity = identity
        self.holding_name = holding_name
        self.report: CompanyAnnualReport | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        self.toggle = QToolButton()
        self.toggle.setObjectName("Secondary")
        self.toggle.setText("Análise da empresa")
        self.toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.toggle.setArrowType(Qt.ArrowType.RightArrow)
        self.toggle.setCheckable(True)
        self.toggle.toggled.connect(self._toggle_body)
        layout.addWidget(self.toggle, alignment=Qt.AlignmentFlag.AlignLeft)

        self.body = QFrame()
        self.body.setObjectName("ChartCalculationHost")
        body_layout = QVBoxLayout(self.body)
        body_layout.setContentsMargins(12, 10, 12, 10)
        body_layout.setSpacing(8)
        self.status = self._label()
        body_layout.addWidget(self.status)

        controls = FlowLayout(margin=0, hspacing=7, vspacing=5)
        self.edit_report = QPushButton("Registar relatório…")
        self.edit_report.setObjectName("Secondary")
        self.edit_report.clicked.connect(lambda: self._register_report(peer=False))
        controls.addWidget(self.edit_report)
        self.add_peer = QPushButton("Registar empresa para comparar…")
        self.add_peer.setObjectName("Secondary")
        self.add_peer.clicked.connect(lambda: self._register_report(peer=True))
        controls.addWidget(self.add_peer)

        self.peers = QComboBox()
        self.peers.setAccessibleName("Comparar com outra empresa")
        self.peers.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.peers.setMinimumContentsLength(14)
        self.peers.currentIndexChanged.connect(self._show_reports)
        body_layout.addWidget(self.peers)

        self.data = QWidget()
        grid = QGridLayout(self.data)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(4)
        for row, name in enumerate(("Empresa", "Exercício", "Crescimento das receitas", "Margem operacional", "Fluxo de caixa operacional"), 0):
            grid.addWidget(self._label(name), row, 0)
        self.columns: list[list[QLabel]] = []
        self.source_buttons: list[QPushButton] = []
        for col in (1, 2):
            labels = [self._label() for _ in range(5)]
            self.columns.append(labels)
            for row, label in enumerate(labels):
                grid.addWidget(label, row, col)
            source = QPushButton("Abrir relatório de origem")
            source.setObjectName("Secondary")
            source.setAccessibleName(
                f"Abrir relatório de origem da {'empresa analisada' if col == 1 else 'empresa comparada'}"
            )
            source.clicked.connect(lambda _checked=False, idx=col - 1: self._open_source(idx))
            self.source_buttons.append(source)
            grid.addWidget(source, len(labels), col)
            grid.setColumnStretch(col, 1)
        body_layout.addWidget(self.data)
        body_layout.addLayout(controls)
        self.body.hide()
        layout.addWidget(self.body)

    @staticmethod
    def _label(text: str = "") -> QLabel:
        label = QLabel(text)
        label.setObjectName("ChartCalculationRow")
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setWordWrap(True)
        return label

    def _toggle_body(self, expanded: bool) -> None:
        self.toggle.setArrowType(Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow)
        if expanded:
            self._reload(self.peers.currentData())
        self.body.setVisible(expanded)

    def _reload(self, peer: CompanyAnnualReport | None = None) -> None:
        self.report, candidates = (
            company_report_with_peers(self.repo, *self.identity) if self.identity else (None, ())
        )
        self.edit_report.setVisible(self.identity is not None)
        self.add_peer.setVisible(self.report is not None)
        self.peers.blockSignals(True)
        self.peers.clear()
        self.peers.addItem("Comparar com…")
        if self.report is not None:
            for candidate in candidates:
                self.peers.addItem(f"{candidate.name} · {candidate.ticker}", candidate)
                if peer is not None and candidate.identity == peer.identity:
                    self.peers.setCurrentIndex(self.peers.count() - 1)
        self.peers.blockSignals(False)
        self.peers.setVisible(self.report is not None)
        self.peers.setEnabled(self.peers.count() > 1)

        if self.identity is None:
            self.status.setText("Indica o ticker e a bolsa em Editar investimento.")
        elif self.report is None:
            self.status.setText(f"{' · '.join(self.identity)} · Regista os dados do relatório anual da empresa.")
        elif self.peers.count() == 1:
            self.status.setText("A comparação precisa de outro relatório do mesmo setor, exercício e moeda.")
        else:
            self.status.clear()
        self.status.setVisible(bool(self.status.text()))
        self._show_reports()

    def _show_reports(self) -> None:
        self.data.setVisible(self.report is not None)
        for report, labels, source in zip(
            (self.report, self.peers.currentData()), self.columns, self.source_buttons
        ):
            visible = report is not None
            for label in labels:
                label.setVisible(visible)
            source.setVisible(visible)
            if report is None:
                continue
            period = f"{report.period_start:%d/%m/%Y} – {report.period_end:%d/%m/%Y}"
            cash_flow = _PT.toString(report.operating_cash_flow / _MILLION, "f", 6).rstrip("0").rstrip(",")
            values = (
                f"{report.name} · {report.ticker} · {report.exchange}",
                period,
                _format_pct(report.revenue_growth_pct, signed=True),
                _format_pct(report.operating_margin_pct),
                f"{cash_flow} M {report.currency}",
            )
            for label, value in zip(labels, values):
                label.setText(value)
            source.setToolTip(report.source_url)

    def _register_report(self, *, peer: bool) -> None:
        dialog = CompanyReportDialog(
            self.window(),
            identity=None if peer else self.identity,
            name="" if peer else self.holding_name,
            existing=None if peer else self.report,
            reference=self.report if peer else None,
        )
        try:
            if dialog.exec() != QDialog.DialogCode.Accepted or dialog.report is None:
                return
            save_company_report(self.repo, dialog.report)
            self._reload(dialog.report if peer else None)
        except (OSError, ValueError, sqlite3.Error) as exc:
            log_exception("Failed to save company report", exc)
            QMessageBox.warning(self, "Registar relatório anual", "Não foi possível guardar o relatório.")
        finally:
            dialog.deleteLater()

    def _open_source(self, index: int) -> None:
        report = self.peers.currentData() if index else self.report
        if report is not None:
            QDesktopServices.openUrl(QUrl(report.source_url))

"""Small cards that say who owes you, what to put aside and what IRS returns."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QComboBox,
    QFormLayout,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QWidget,
)

from ui.components.cards import GlassCard
from ui.components.progress import ProgressPill
from ui.core.theme import theme_for_widget
from ui.core.widgets import EuroSpinBox, LiquidSheetDialog
from utils.helpers import BLUE, GREEN, eur


def _clear(grid: QGridLayout) -> None:
    while grid.count():
        widget = grid.takeAt(0).widget()
        if widget is not None:
            widget.hide()
            widget.deleteLater()


class OwedCard(GlassCard):
    """One line for each person, with what is still missing."""

    def __init__(self, received: Callable[[str], None], parent: QWidget | None = None) -> None:
        super().__init__("🤝 A receber de", parent, strong=True)
        self.setProperty("pageCardKey", "owed_by_person")
        self.set_compact_header()
        self._received = received
        self.buttons: dict[str, QPushButton] = {}
        self.grid = QGridLayout()
        self.grid.setHorizontalSpacing(12)
        self.grid.setVerticalSpacing(8)
        self.grid.setColumnStretch(0, 1)
        self.v.addLayout(self.grid)

    def set_people(self, people: list[dict[str, Any]], *, privacy: bool) -> None:
        _clear(self.grid)
        self.buttons = {}
        for row, person in enumerate(people):
            name = QLabel("•••" if privacy else str(person["name"]))
            name.setObjectName("TodayName")
            name.setToolTip("" if privacy else "\n".join(person["labels"]))
            value = QLabel(eur(person["amount"], privacy))
            value.setObjectName("TodayValue")
            button = QPushButton("Já recebi")
            button.setObjectName("DecisionAction")
            button.setCursor(Qt.PointingHandCursor)
            button.setAccessibleName(f"Já recebi de {person['name']}")
            button.setEnabled(not privacy)
            button.clicked.connect(
                lambda _checked=False, who=person["name"]: self._received(who)
            )
            self.grid.addWidget(name, row, 0)
            self.grid.addWidget(value, row, 1, Qt.AlignRight | Qt.AlignVCenter)
            self.grid.addWidget(button, row, 2)
            self.buttons[str(person["name"])] = button


class YearlyBillsCard(GlassCard):
    """What to put aside each month so that yearly bills never surprise."""

    def __init__(self, make_goal: Callable[[], None], parent: QWidget | None = None) -> None:
        super().__init__("🐷 Contas anuais", parent, strong=True)
        self.setProperty("pageCardKey", "yearly_bills")
        self.set_compact_header()
        line = QHBoxLayout()
        self.amount = QLabel()
        self.amount.setObjectName("TodayAmount")
        self.detail = QLabel()
        self.detail.setObjectName("TodayDetail")
        self.detail.setWordWrap(True)
        self.goal_btn = QPushButton("Criar objetivo")
        self.goal_btn.setObjectName("DecisionAction")
        self.goal_btn.setCursor(Qt.PointingHandCursor)
        self.goal_btn.clicked.connect(lambda: make_goal())
        line.setSpacing(14)
        line.addWidget(self.amount)
        line.addWidget(self.detail, 1)
        line.addWidget(self.goal_btn)
        self.v.addLayout(line)

    def set_bills(self, bills: list[dict[str, Any]], *, privacy: bool, planned: bool) -> None:
        self.amount.setText(f"{eur(sum(b['monthly'] for b in bills), privacy)} por mês")
        self.detail.setText(
            "" if privacy else " · ".join(f"{b['name']} {eur(b['amount'])}" for b in bills)
        )
        self.goal_btn.setVisible(not planned and not privacy)


_TAX_NAMES = {
    "gerais": "Despesas gerais",
    "saude": "Saúde",
    "educacao": "Educação",
    "habitacao": "Renda da casa",
    "iva_fatura": "Restaurantes, oficinas, cultura…",
}


class TaxCard(GlassCard):
    """How much each kind of expense already takes off the IRS."""

    def __init__(self, details: Callable[[], None], parent: QWidget | None = None) -> None:
        super().__init__("🧾 IRS", parent, strong=True)
        self.setProperty("pageCardKey", "irs_deductions")
        self.set_compact_header()
        self.total = QLabel()
        self.total.setObjectName("TodayAmount")
        self.v.addWidget(self.total)
        self.grid = QGridLayout()
        self.grid.setHorizontalSpacing(18)
        self.grid.setVerticalSpacing(8)
        self.v.addLayout(self.grid)
        self.details_btn = QPushButton("Ver detalhes")
        self.details_btn.setObjectName("DecisionAction")
        self.details_btn.setCursor(Qt.PointingHandCursor)
        self.details_btn.clicked.connect(lambda: details())
        self.v.addWidget(self.details_btn, 0, Qt.AlignRight)

    def set_summary(self, summary: dict[str, Any], *, privacy: bool) -> None:
        _clear(self.grid)
        self.set_card_title(f"🧾 IRS {summary['fiscal_year']}")
        total = float(summary["total_deduction_effective_eur"])
        self.total.setText(f"Já descontas {eur(total, privacy)}")
        self.set_note(
            "method", "Estimativa com os teus movimentos. Confirma as faturas no e-Fatura."
        )
        buckets = [b for b in summary["buckets"] if b.key in _TAX_NAMES]
        for index, bucket in enumerate(buckets):
            full = bucket.deduction_eur >= bucket.cap_eur - 0.005
            pill = ProgressPill(
                _TAX_NAMES[bucket.key],
                f"{eur(bucket.deduction_eur, privacy)} de {eur(bucket.cap_eur, privacy)}",
                bucket.progress_pct / 100.0,
                GREEN if full else BLUE,
                lambda: theme_for_widget(self),
            )
            pill.setToolTip(f"Gastaste {eur(bucket.spent_eur, privacy)} · {bucket.legal_ref}")
            self.grid.addWidget(pill, index // 2, index % 2)


class ShareExpenseDialog(LiquidSheetDialog):
    """Who owes a part of an expense, and how much."""

    def __init__(self, parent: QWidget, amount: float, people: list[str]) -> None:
        super().__init__(parent)
        self.setWindowTitle("Quem te deve?")
        self.setMinimumWidth(400)
        form = QFormLayout()
        self.set_content_layout(form)
        self.person = QComboBox()
        self.person.setEditable(True)
        self.person.addItems(people)
        self.person.setCurrentIndex(-1)
        self.person.clearEditText()
        self.person.lineEdit().setPlaceholderText("Ex.: Ana, seguro, empresa")
        self.amount = EuroSpinBox()
        self.amount.setRange(0.0, abs(amount))
        self.amount.setSuffix(" €")
        self.amount.setValue(round(abs(amount) / 2, 2))
        form.addRow("Quem", self.person)
        form.addRow("Quanto", self.amount)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Save).setText("Guardar")
        buttons.button(QDialogButtonBox.Cancel).setText("Cancelar")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.set_action_buttons(buttons)

    def accept(self) -> None:  # type: ignore[override]
        if not self.person.currentText().strip():
            self.person.setFocus()
            return
        if self.amount.value() <= 0:
            self.amount.setFocus()
            return
        super().accept()

    def values(self) -> tuple[str, float]:
        return self.person.currentText().strip(), self.amount.value()


def ask_who_owes(
    parent: QWidget, amount: float, people: list[str]
) -> tuple[str, float] | None:
    dialog = ShareExpenseDialog(parent, amount, people)
    return dialog.values() if dialog.exec() == QDialog.Accepted else None


__all__ = ["OwedCard", "ShareExpenseDialog", "TaxCard", "YearlyBillsCard", "ask_who_owes"]

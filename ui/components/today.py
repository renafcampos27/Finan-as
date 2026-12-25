"""The two blocks that open the Dashboard: what can be spent, what comes next."""

from __future__ import annotations

from datetime import date
from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ui.components.cards import GlassCard
from ui.components.elided_label import ElidedLabel
from utils.helpers import eur, safe_float

MAX_BILLS = 4


def _repolish(widget: QWidget) -> None:
    widget.style().unpolish(widget)
    widget.style().polish(widget)


class SpendTodayCard(GlassCard):
    """One number for the day; how it was reached is one hover away."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__("Podes gastar por dia", parent, strong=True)
        self.set_compact_header(top_margin=10, bottom_margin=12, spacing=4)
        self.setProperty("pageCardKey", "dashboard_today")
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Maximum)
        row = QHBoxLayout()
        row.setSpacing(18)
        self.amount_label = QLabel("—")
        self.amount_label.setObjectName("TodayAmount")
        row.addWidget(self.amount_label, 0, Qt.AlignVCenter)
        rest = QVBoxLayout()
        rest.setSpacing(6)
        self.left_label = QLabel()
        self.left_label.setObjectName("TodayDetail")
        self.left_label.setWordWrap(True)
        rest.addWidget(self.left_label)
        self.bar = QProgressBar()
        self.bar.setObjectName("TodayBar")
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(8)
        self.bar.setRange(0, 100)
        rest.addWidget(self.bar)
        row.addLayout(rest, 1)
        self.v.addLayout(row)

    def set_data(self, info: dict[str, Any], *, privacy: bool) -> None:
        if not info.get("available"):
            self.amount_label.setText("—")
            self.left_label.setText(
                "Indica o saldo da tua conta para veres quanto podes gastar."
                if info.get("needs_balance")
                else "Regista movimentos para veres quanto podes gastar."
            )
            self.bar.hide()
            self.set_note("allowance", "")
            return
        amount = safe_float(info.get("amount"))
        until = date.fromisoformat(str(info["until"])).strftime("%d/%m")
        from_budget = info.get("limited_by") == "budget"
        self.amount_label.setText(eur(safe_float(info.get("daily_allowance")), privacy))
        self.amount_label.setProperty("tone", str(info.get("tone") or "neutral"))
        _repolish(self.amount_label)
        if amount >= 0:
            where = "no orçamento" if from_budget else "na conta"
            self.left_label.setText(f"Restam {eur(amount, privacy)} {where} até {until}")
        elif from_budget:
            self.left_label.setText(f"O orçamento passou {eur(-amount, privacy)}")
        else:
            self.left_label.setText(
                f"Faltam {eur(-amount, privacy)} para as contas até {until}"
            )
        used = info.get("budget_used")
        self.bar.setVisible(from_budget and used is not None and not privacy)
        if used is not None:
            self.bar.setValue(max(0, min(100, round(100 * safe_float(used)))))
            self.bar.setAccessibleName("Parte do orçamento do mês já usada")
            self.bar.setToolTip(f"{round(100 * safe_float(used))}% do orçamento já usado")
        self.set_note(
            "allowance",
            f"Saldo {eur(safe_float(info.get('liquid_balance')), privacy)}, menos "
            f"{eur(safe_float(info.get('committed_30d')), privacy)} de contas nos "
            "próximos 30 dias. Conta o que for mais apertado: esse valor ou o que "
            "resta do orçamento do mês."
        )


class UpcomingBillsCard(GlassCard):
    """The next bills, soonest first."""

    open_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__("📅 Próximos pagamentos", parent, strong=True)
        self.set_compact_header(top_margin=10, bottom_margin=12, spacing=7)
        self.v.setAlignment(Qt.AlignTop)
        self.host = QWidget()
        self.grid = QGridLayout(self.host)
        self.grid.setContentsMargins(0, 2, 0, 2)
        self.grid.setHorizontalSpacing(12)
        self.grid.setVerticalSpacing(10)
        self.grid.setColumnStretch(1, 1)
        self.v.addWidget(self.host)
        self.open_btn = QPushButton("Ver calendário  →")
        self.open_btn.setObjectName("DecisionAction")
        self.open_btn.setCursor(Qt.PointingHandCursor)
        self.open_btn.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        self.open_btn.clicked.connect(self.open_requested)
        self.v.addWidget(self.open_btn, 0, Qt.AlignRight)

    def set_events(
        self, events: list[dict[str, Any]], *, privacy: bool, today: date
    ) -> None:
        while self.grid.count():
            widget = self.grid.takeAt(0).widget()
            if widget is not None:
                widget.hide()
                widget.deleteLater()
        bills = sorted(
            (
                event
                for event in events
                if safe_float(event.get("amount")) < 0
                and str(event.get("date") or "") >= today.isoformat()
            ),
            key=lambda event: str(event["date"]),
        )[:MAX_BILLS]
        if not bills:
            empty = QLabel("Nada a pagar nos próximos 90 dias.")
            empty.setObjectName("TodayDetail")
            empty.setWordWrap(True)
            self.grid.addWidget(empty, 0, 0, 1, 3)
        for row, bill in enumerate(bills):
            day = date.fromisoformat(str(bill["date"])[:10])
            name = str(bill.get("name") or "Pagamento")
            for column, (text, style, align) in enumerate(
                (
                    (self._day_text(day, today), "TodayWhen", Qt.AlignLeft),
                    (name, "TodayName", Qt.AlignLeft),
                    (
                        eur(abs(safe_float(bill["amount"])), privacy),
                        "TodayValue",
                        Qt.AlignRight,
                    ),
                )
            ):
                label = ElidedLabel(text) if column == 1 else QLabel(text)
                label.setObjectName(style)
                label.setTextFormat(Qt.PlainText)
                if column == 1:
                    label.setToolTip(name)
                    self.grid.addWidget(label, row, column)
                else:
                    self.grid.addWidget(label, row, column, align | Qt.AlignVCenter)

    @staticmethod
    def _day_text(day: date, today: date) -> str:
        away = (day - today).days
        return {0: "Hoje", 1: "Amanhã"}.get(away, day.strftime("%d/%m"))


__all__ = ["SpendTodayCard", "UpcomingBillsCard"]

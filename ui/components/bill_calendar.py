"""Native 7x5 Visual Monthly Bill Calendar combining scheduled payments and subscriptions."""

from __future__ import annotations

import calendar
from datetime import date
from typing import Any, Callable, Iterable, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ui.core.theme import Theme
from services.payments import next_business_day
from utils.helpers import PT_MONTHS, eur, row_get, safe_float


_WEEKDAYS_PT = ("Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom")


def _safe_iso_date(raw: Any) -> Optional[date]:
    text = str(raw or "").strip()[:10]
    if len(text) < 10:
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def _period_matches_month(period: str, anchor: Optional[date], year: int, month: int) -> bool:
    norm = str(period or "Mensal").strip().casefold()
    if "mensal" in norm or "month" in norm:
        return True
    ref = anchor or date(year, month, 1)
    diff = (year - ref.year) * 12 + (month - ref.month)
    if "trimestr" in norm or "quarter" in norm:
        return diff % 3 == 0
    if "semestr" in norm:
        return diff % 6 == 0
    if "anual" in norm or "year" in norm:
        return month == ref.month
    return True


def build_monthly_bill_events(
    year: int,
    month: int,
    scheduled_payments: Iterable[Any],
    subscriptions: Iterable[Any],
    paid: Iterable[tuple[str, int]] = (),
) -> dict[int, list[dict[str, Any]]]:
    """Map day-of-month (1..31) -> list of recurring bills & subscriptions due in (year, month)."""
    paid = set(paid)
    _, days_in_month = calendar.monthrange(int(year), int(month))
    month_first = date(int(year), int(month), 1)
    month_last = date(int(year), int(month), days_in_month)
    by_day: dict[int, list[dict[str, Any]]] = {}

    for row in scheduled_payments or []:
        amount = abs(safe_float(row_get(row, "amount")))
        if amount <= 0.0:
            continue
        start_d = _safe_iso_date(row_get(row, "start_date"))
        if start_d is not None and start_d > month_last:
            continue
        months_total = int(row_get(row, "months_total", 0) or 0)
        interval = max(1, int(row_get(row, "interval_months", 1) or 1))
        if start_d is not None:
            elapsed = (year - start_d.year) * 12 + (month - start_d.month)
            if elapsed < 0 or elapsed % interval:
                continue
            if 0 < months_total <= elapsed // interval:
                continue
        raw_day = int(row_get(row, "debit_day", 1) or 1)
        due_day = max(1, min(days_in_month, raw_day))
        if start_d is not None and date(year, month, due_day) < start_d:
            continue
        # The bank moves a weekend debit to the next working day.
        shifted = next_business_day(date(year, month, due_day))
        due_day = shifted.day if shifted.month == month else due_day
        payment_id = int(row_get(row, "id", 0) or 0)
        income = str(row_get(row, "flow_kind", "expense") or "expense") == "income"
        by_day.setdefault(due_day, []).append(
            {
                "kind": "income" if income else "scheduled",
                "badge": "A receber" if income else "Pagamento",
                "name": str(row_get(row, "name") or "Pagamento agendado"),
                "amount": round(amount, 2),
                "category": str(row_get(row, "category") or "Compromissos"),
                "method": str(row_get(row, "payment_method") or ""),
                "day": due_day,
                "id": payment_id,
                "paid": ("scheduled", payment_id) in paid,
            }
        )

    for row in subscriptions or []:
        if not bool(int(row_get(row, "active", 1) or 0)):
            continue
        amount = abs(safe_float(row_get(row, "amount")))
        if amount <= 0.0:
            continue
        period = str(row_get(row, "period", "Mensal") or "Mensal")
        next_d = _safe_iso_date(row_get(row, "next_renewal_date"))
        if not _period_matches_month(period, next_d, year, month):
            continue
        raw_day = int(
            row_get(row, "renewal_day", next_d.day if next_d is not None else 1) or 1
        )
        due_day = max(1, min(days_in_month, raw_day))
        # Avoid projecting non-monthly subscriptions before their first recorded month if far past
        _ = month_first
        by_day.setdefault(due_day, []).append(
            {
                "kind": "subscription",
                "badge": "Subscrição",
                "name": str(row_get(row, "name") or "Subscrição"),
                "amount": round(amount, 2),
                "category": str(row_get(row, "category") or "Subscrições"),
                "method": str(row_get(row, "payment_method") or ""),
                "day": due_day,
                "id": int(row_get(row, "id", 0) or 0),
                "paid": ("subscription", int(row_get(row, "id", 0) or 0)) in paid,
            }
        )

    for day_events in by_day.values():
        day_events.sort(key=lambda item: (-item["amount"], item["name"].casefold()))
    return by_day


def _total(events: Iterable[dict[str, Any]], *, income: bool) -> float:
    return sum(
        safe_float(event.get("amount"))
        for event in events
        if (event.get("kind") == "income") == income
    )


class _CalendarDayCell(QFrame):
    """Clickable cell representing a single calendar day in the 7x5 grid."""

    clicked = Signal(int)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.day_number: Optional[int] = None
        self.setObjectName("BillCalendarCell")
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumHeight(82)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(7, 5, 7, 5)
        lay.setSpacing(3)

        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(4)
        self.day_lbl = QLabel("")
        self.day_lbl.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.total_lbl = QLabel("")
        self.total_lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        top.addWidget(self.day_lbl)
        top.addStretch(1)
        top.addWidget(self.total_lbl)
        lay.addLayout(top)

        self.pills_box = QVBoxLayout()
        self.pills_box.setContentsMargins(0, 0, 0, 0)
        self.pills_box.setSpacing(2)
        lay.addLayout(self.pills_box)
        lay.addStretch(1)

    def mousePressEvent(self, event):  # type: ignore[override]
        if self.day_number is not None and event.button() == Qt.LeftButton:
            self.clicked.emit(self.day_number)
        super().mousePressEvent(event)

    def set_cell_state(
        self,
        *,
        day: Optional[int],
        events: list[dict[str, Any]],
        is_today: bool,
        is_selected: bool,
        theme: Theme,
    ) -> None:
        self.day_number = day
        while self.pills_box.count():
            item = self.pills_box.takeAt(0)
            w = item.widget() if item is not None else None
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()

        dark = bool(getattr(theme, "dark", False))
        privacy = bool(getattr(theme, "privacy", False))
        border_col = str(getattr(theme, "border", "#334155" if dark else "#CBD5E1"))
        text_col = str(getattr(theme, "text", "#F8FAFC" if dark else "#0F172A"))
        muted_col = str(getattr(theme, "muted", "#94A3B8" if dark else "#64748B"))
        primary_col = str(getattr(theme, "primary_color", "#2563EB"))

        if day is None:
            self.day_lbl.setText("")
            self.total_lbl.setText("")
            self.setCursor(Qt.ArrowCursor)
            empty_bg = "rgba(15, 23, 42, 0.22)" if dark else "rgba(241, 245, 249, 0.55)"
            self.setStyleSheet(
                f"QFrame#BillCalendarCell {{ background: {empty_bg}; border: 1px solid {border_col}; border-radius: 10px; }}"
            )
            return

        self.setCursor(Qt.PointingHandCursor)
        cell_bg = (
            "rgba(30, 41, 59, 0.88)"
            if dark
            else "rgba(255, 255, 255, 0.94)"
        )
        if is_selected:
            border_style = f"2px solid {primary_col}"
            cell_bg = "rgba(37, 99, 235, 0.22)" if dark else "rgba(219, 234, 254, 0.72)"
        elif is_today:
            border_style = "2px solid #10B981"
        else:
            border_style = f"1px solid {border_col}"

        self.setStyleSheet(
            f"QFrame#BillCalendarCell {{ background: {cell_bg}; border: {border_style}; border-radius: 10px; }}"
        )

        day_color = "#10B981" if is_today else (primary_col if is_selected else text_col)
        self.day_lbl.setText(f"{day} · Hoje" if is_today else str(day))
        self.day_lbl.setStyleSheet(
            f"font-size: 11px; font-weight: {'800' if (is_today or is_selected or events) else '600'}; color: {day_color}; background: transparent;"
        )

        if events:
            to_pay = _total(events, income=False)
            to_receive = _total(events, income=True)
            red = "#F87171" if dark else "#DC2626"
            green = "#4ADE80" if dark else "#15803D"
            self.total_lbl.setText(
                eur(to_pay, privacy) if to_pay else f"+{eur(to_receive, privacy)}"
            )
            self.total_lbl.setStyleSheet(
                f"font-size: 10px; font-weight: 700; color: {red if to_pay else green}; "
                "background: transparent;"
            )
            for ev in events[:2]:
                is_sub = ev.get("kind") == "subscription"
                pill_bg = (
                    ("rgba(139, 92, 246, 0.28)" if dark else "rgba(139, 92, 246, 0.14)")
                    if is_sub
                    else ("rgba(37, 99, 235, 0.28)" if dark else "rgba(37, 99, 235, 0.14)")
                )
                pill_fg = (
                    ("#DDD6FE" if dark else "#5B21B6")
                    if is_sub
                    else ("#BFDBFE" if dark else "#1D4ED8")
                )
                if ev.get("kind") == "income":
                    pill_bg = "rgba(34, 197, 94, 0.24)" if dark else "rgba(34, 197, 94, 0.16)"
                    pill_fg = "#BBF7D0" if dark else "#166534"
                label_txt = "Débito" if privacy else str(ev.get("name") or "")[:15]
                mark = "✓ " if ev.get("paid") else "↻ " if is_sub else "• "
                pill = QLabel(f"{mark}{label_txt}")
                pill.setStyleSheet(
                    f"background: {pill_bg}; color: {pill_fg}; border-radius: 5px; "
                    "padding: 1px 5px; font-size: 10px; font-weight: 600;"
                )
                self.pills_box.addWidget(pill)
            if len(events) > 2:
                more = QLabel(f"+{len(events) - 2} mais")
                more.setStyleSheet(
                    f"color: {muted_col}; font-size: 9px; font-weight: 700; background: transparent;"
                )
                self.pills_box.addWidget(more)
        else:
            self.total_lbl.setText("")


class BillCalendarWidget(QFrame):
    """Interactive 7x5 monthly visual calendar for scheduled payments and subscriptions."""

    day_selected = Signal(int, int, int)
    settle_requested = Signal(str, int)

    def __init__(
        self,
        theme_provider: Callable[[], Theme],
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.theme_provider = theme_provider
        self.setObjectName("BillCalendarWidget")
        today = date.today()
        self.current_year = today.year
        self.current_month = today.month
        self.selected_day: Optional[int] = today.day
        self._scheduled_rows: list[Any] = []
        self._subscription_rows: list[Any] = []
        self._paid_in: Callable[[int, int], Iterable[tuple[str, int]]] | None = None
        self._events_by_day: dict[int, list[dict[str, Any]]] = {}
        self._cells: list[_CalendarDayCell] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(6, 4, 6, 4)
        root.setSpacing(10)

        # Navigation + monthly commitment summary
        nav = QHBoxLayout()
        nav.setSpacing(8)
        self.prev_btn = QPushButton("◀ Anterior")
        self.prev_btn.setObjectName("Secondary")
        self.prev_btn.setMinimumHeight(34)
        self.today_btn = QPushButton("Hoje")
        self.today_btn.setObjectName("Secondary")
        self.today_btn.setMinimumHeight(34)
        self.next_btn = QPushButton("Seguinte ▶")
        self.next_btn.setObjectName("Secondary")
        self.next_btn.setMinimumHeight(34)

        self.month_title = QLabel()
        self.month_title.setAlignment(Qt.AlignCenter)

        self.month_total_badge = QLabel()
        self.month_total_badge.setAlignment(Qt.AlignRight | Qt.AlignVCenter)

        nav.addWidget(self.prev_btn)
        nav.addWidget(self.today_btn)
        nav.addWidget(self.next_btn)
        nav.addWidget(self.month_title, 1)
        nav.addWidget(self.month_total_badge)
        root.addLayout(nav)

        # Legend row
        legend_row = QHBoxLayout()
        legend_row.setSpacing(14)
        self.legend_label = QLabel(
            "🔵 Pagamento    🟣 Subscrição    🟢 A receber"
        )
        self.legend_label.setObjectName("Subtle")
        legend_row.addWidget(self.legend_label)
        legend_row.addStretch(1)
        root.addLayout(legend_row)

        # Weekday header + 7x6 grid (last row auto-hidden when month fits in 5 weeks)
        self.grid = QGridLayout()
        self.grid.setSpacing(6)
        self._weekday_labels: list[QLabel] = []
        for col, wd in enumerate(_WEEKDAYS_PT):
            lbl = QLabel(wd)
            lbl.setAlignment(Qt.AlignCenter)
            self._weekday_labels.append(lbl)
            self.grid.addWidget(lbl, 0, col)
            self.grid.setColumnStretch(col, 1)

        for idx in range(42):
            cell = _CalendarDayCell(self)
            cell.clicked.connect(self._on_day_clicked)
            self._cells.append(cell)
            self.grid.addWidget(cell, 1 + idx // 7, idx % 7)
        root.addLayout(self.grid)

        # Selected day detail box
        self.detail_frame = QFrame(self)
        self.detail_frame.setObjectName("BillCalendarDayDetail")
        detail_lay = QVBoxLayout(self.detail_frame)
        detail_lay.setContentsMargins(12, 8, 12, 8)
        detail_lay.setSpacing(4)
        self.detail_title = QLabel()
        self.detail_body = QLabel()
        self.detail_body.setWordWrap(True)
        detail_lay.addWidget(self.detail_title)
        detail_lay.addWidget(self.detail_body)
        self.settle_row = QHBoxLayout()
        self.settle_row.setSpacing(8)
        detail_lay.addLayout(self.settle_row)
        root.addWidget(self.detail_frame)

        self.prev_btn.clicked.connect(self.prev_month)
        self.next_btn.clicked.connect(self.next_month)
        self.today_btn.clicked.connect(self.goto_today)
        self._rebuild()

    def set_data(
        self,
        scheduled_payments: Iterable[Any],
        subscriptions: Iterable[Any],
        paid_in: Callable[[int, int], Iterable[tuple[str, int]]] | None = None,
    ) -> None:
        self._paid_in = paid_in
        self._scheduled_rows = list(scheduled_payments or [])
        self._subscription_rows = list(subscriptions or [])
        self._rebuild()

    def set_month(self, year: int, month: int) -> None:
        self.current_year = int(year)
        self.current_month = max(1, min(12, int(month)))
        _, dim = calendar.monthrange(self.current_year, self.current_month)
        if self.selected_day is not None:
            self.selected_day = min(self.selected_day, dim)
        self._rebuild()

    def prev_month(self) -> None:
        if self.current_month == 1:
            self.set_month(self.current_year - 1, 12)
        else:
            self.set_month(self.current_year, self.current_month - 1)

    def next_month(self) -> None:
        if self.current_month == 12:
            self.set_month(self.current_year + 1, 1)
        else:
            self.set_month(self.current_year, self.current_month + 1)

    def goto_today(self) -> None:
        today = date.today()
        self.selected_day = today.day
        self.set_month(today.year, today.month)

    def _on_day_clicked(self, day: int) -> None:
        self.selected_day = day
        self._rebuild()
        self.day_selected.emit(self.current_year, self.current_month, day)

    def _rebuild(self) -> None:
        theme = self.theme_provider()
        dark = bool(getattr(theme, "dark", False))
        privacy = bool(getattr(theme, "privacy", False))
        text_col = str(getattr(theme, "text", "#F8FAFC" if dark else "#0F172A"))
        muted_col = str(getattr(theme, "muted", "#94A3B8" if dark else "#64748B"))
        border_col = str(getattr(theme, "border", "#334155" if dark else "#CBD5E1"))
        primary_col = str(getattr(theme, "primary_color", "#2563EB"))

        self._events_by_day = build_monthly_bill_events(
            self.current_year,
            self.current_month,
            self._scheduled_rows,
            self._subscription_rows,
            self._paid_in(self.current_year, self.current_month) if self._paid_in else (),
        )

        month_name = PT_MONTHS[self.current_month - 1].capitalize()
        self.month_title.setText(f"{month_name} {self.current_year}")
        self.month_title.setStyleSheet(
            f"font-size: 16px; font-weight: 800; color: {text_col};"
        )

        today = date.today()
        over = (self.current_year, self.current_month) < (today.year, today.month)
        month_events = [
            ev
            for day in self._events_by_day.values()
            for ev in day
            if over or not ev.get("paid")
        ]
        to_receive = _total(month_events, income=True)
        badge_bg = "rgba(37, 99, 235, 0.22)" if dark else "rgba(219, 234, 254, 0.85)"
        self.month_total_badge.setText(
            f"{'Contas' if over else 'Falta pagar'} "
            f"{eur(_total(month_events, income=False), privacy)}"
            + (
                f"  ·  {'Receitas' if over else 'Falta receber'} {eur(to_receive, privacy)}"
                if to_receive
                else ""
            )
        )
        self.month_total_badge.setStyleSheet(
            f"background: {badge_bg}; color: {'#93C5FD' if dark else '#1D4ED8'}; "
            "border-radius: 10px; padding: 5px 12px; font-weight: 700; font-size: 12px;"
        )

        for lbl in self._weekday_labels:
            lbl.setStyleSheet(
                f"font-size: 11px; font-weight: 700; color: {muted_col}; padding-bottom: 2px;"
            )

        first_wd, days_in_month = calendar.monthrange(self.current_year, self.current_month)
        needs_sixth_row = (first_wd + days_in_month) > 35

        for idx, cell in enumerate(self._cells):
            if idx >= 35 and not needs_sixth_row:
                cell.setVisible(False)
                continue
            cell.setVisible(True)
            day_num = idx - first_wd + 1
            if 1 <= day_num <= days_in_month:
                is_today = (
                    today.year == self.current_year
                    and today.month == self.current_month
                    and today.day == day_num
                )
                cell.set_cell_state(
                    day=day_num,
                    events=self._events_by_day.get(day_num, []),
                    is_today=is_today,
                    is_selected=(self.selected_day == day_num),
                    theme=theme,
                )
            else:
                cell.set_cell_state(
                    day=None,
                    events=[],
                    is_today=False,
                    is_selected=False,
                    theme=theme,
                )

        # Detail panel for selected day
        detail_bg = "rgba(15, 23, 42, 0.60)" if dark else "rgba(248, 250, 252, 0.96)"
        self.detail_frame.setStyleSheet(
            f"QFrame#BillCalendarDayDetail {{ background: {detail_bg}; border: 1px solid {border_col}; border-radius: 12px; }}"
        )
        sel = self.selected_day or 1
        sel = max(1, min(days_in_month, sel))
        day_events = self._events_by_day.get(sel, [])
        self.detail_title.setText(
            f"📅 Dia {sel:02d} de {month_name} {self.current_year}  ·  "
            f"{len(day_events)} {'evento' if len(day_events) == 1 else 'eventos'}"
        )
        self.detail_title.setStyleSheet(
            f"font-size: 13px; font-weight: 800; color: {primary_col}; background: transparent;"
        )
        if not day_events:
            self.detail_body.setText("Sem pagamentos agendados ou subscrições previstas neste dia.")
        else:
            parts = []
            for ev in day_events:
                name_txt = "Dados ocultos" if privacy else str(ev["name"])
                cat_txt = "—" if privacy else str(ev["category"])
                icon = {"subscription": "🟣", "income": "🟢"}.get(ev["kind"], "🔵")
                parts.append(
                    f"{'✓' if ev.get('paid') else icon} <b>{name_txt}</b> ({ev['badge']} · {cat_txt}) — <b>{eur(ev['amount'], privacy)}</b>"
                )
            self.detail_body.setText("<br>".join(parts))
        self._offer_to_settle([] if privacy or over else day_events)
        self.detail_body.setStyleSheet(
            f"font-size: 12px; color: {text_col}; background: transparent;"
        )


    def _offer_to_settle(self, events: list[dict[str, Any]]) -> None:
        """One button for each bill of the day that is still to be paid."""
        while self.settle_row.count():
            old = self.settle_row.takeAt(0).widget()
            if old is not None:
                old.hide()
                old.deleteLater()
        for ev in events:
            if ev.get("paid") or not ev.get("id") or self._paid_in is None:
                continue
            words = "Já recebi" if ev["kind"] == "income" else "Já paguei"
            button = QPushButton(f"{words} · {ev['name']}" if len(events) > 1 else words)
            button.setObjectName("DecisionAction")
            button.setCursor(Qt.PointingHandCursor)
            button.setAccessibleName(f"{words}: {ev['name']}")
            kind = "subscription" if ev["kind"] == "subscription" else "scheduled"
            button.clicked.connect(
                lambda _checked=False, kind=kind, key=ev["id"]: self.settle_requested.emit(kind, key)
            )
            self.settle_row.addWidget(button)
        self.settle_row.addStretch(1)


__all__ = ["BillCalendarWidget", "build_monthly_bill_events"]

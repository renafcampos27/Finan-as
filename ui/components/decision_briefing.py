"""Responsive card for explainable financial priorities."""

from __future__ import annotations

import sys
from datetime import date
from typing import Any

from utils.qt_runtime import configure_qt_runtime

configure_qt_runtime()

try:
    from PySide6.QtCore import Signal, Qt
    from PySide6.QtWidgets import (
        QFrame,
        QHBoxLayout,
        QLabel,
        QPushButton,
        QSizePolicy,
        QVBoxLayout,
        QWidget,
    )
except Exception as exc:  # pragma: no cover - only used when PySide6 is missing.
    print("PySide6 não está instalado. Instala com: pip install PySide6")
    print(exc)
    sys.exit(1)

from ui.components.cards import GlassCard
from ui.components.elided_label import ElidedLabel
from utils.helpers import eur, percent, safe_float


def _format_date(value: Any) -> str:
    try:
        parsed = date.fromisoformat(str(value or "")[:10])
    except (TypeError, ValueError):
        return "—"
    return parsed.strftime("%d/%m/%Y")


def _format_metric(metric: dict[str, Any], privacy: bool) -> str:
    kind = str(metric.get("kind") or "money")
    value = metric.get("value")
    if kind == "money":
        return eur(safe_float(value), privacy)
    if kind == "percent":
        return percent(safe_float(value))
    if kind == "months":
        return f"{safe_float(value):.1f} meses".replace(".", ",")
    if kind == "days":
        return f"{max(0, int(safe_float(value)))} dias"
    if kind == "count":
        return str(max(0, int(safe_float(value))))
    if kind == "date":
        return _format_date(value)
    return str(value or "—")


class DecisionPriorityRow(QFrame):
    """One thing to deal with: what, how much, and the way there."""

    action_requested = Signal(str, str, str)

    def __init__(
        self,
        priority: dict[str, Any],
        *,
        privacy: bool,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.priority = dict(priority)
        tone = str(priority.get("tone") or "neutral")
        self.setObjectName("DecisionPriorityRow")
        self.setProperty("tone", tone)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 8, 4, 8)
        layout.setSpacing(10)

        self.dot = QLabel("●")
        self.dot.setObjectName("DecisionDot")
        self.dot.setProperty("tone", tone)
        layout.addWidget(self.dot, 0, Qt.AlignVCenter)
        self.title_label = ElidedLabel(str(priority.get("title") or ""))
        self.title_label.setObjectName("DecisionPriorityTitle")
        layout.addWidget(self.title_label, 1)

        impact_amount = max(0.0, safe_float(priority.get("impact_amount")))
        self.impact_label = QLabel(eur(impact_amount, privacy))
        self.impact_label.setObjectName("DecisionValue")
        self.impact_label.setVisible(impact_amount > 0)
        layout.addWidget(self.impact_label, 0, Qt.AlignVCenter)

        self.action_button = QPushButton(f"{str(priority.get('action') or 'Abrir')}  →")
        self.action_button.setObjectName("DecisionAction")
        self.action_button.setCursor(Qt.PointingHandCursor)
        self.action_button.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        self.action_button.clicked.connect(self._request_action)
        layout.addWidget(self.action_button, 0, Qt.AlignVCenter)

        # Why it is here, on which period and how sure: one hover away.
        metrics = " · ".join(
            f"{metric.get('label', '')}: {_format_metric(metric, privacy)}"
            for metric in priority.get("metrics", [])
            if isinstance(metric, dict)
        )
        reason = [
            str(priority.get("title") or ""),
            str(priority.get("message") or ""),
            metrics,
            f"Período: {priority.get('scope_label') or 'não identificado'}",
            " · ".join(
                part
                for part in (
                    str(priority.get("confidence_label") or "Confiança inicial"),
                    str(priority.get("evidence") or ""),
                )
                if part
            ),
        ]
        self.reason = "\n".join(part for part in reason if part)
        for widget in (self, self.title_label, self.impact_label):
            widget.setToolTip(self.reason)
        self.setAccessibleName(
            f"Prioridade {priority.get('rank', 1)}: {priority.get('title', '')}"
        )
        self.setAccessibleDescription(self.reason)

    def _request_action(self) -> None:
        self.action_requested.emit(
            str(self.priority.get("page") or "dashboard"),
            str(self.priority.get("category") or ""),
            str(self.priority.get("search") or ""),
        )


class DecisionBriefingCard(GlassCard):
    """What deserves attention now, most urgent first."""

    action_requested = Signal(str, str, str)

    def __init__(
        self,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__("🧠 A tratar", parent, strong=True)
        self.set_compact_header(top_margin=10, bottom_margin=12, spacing=7)
        self.v.setAlignment(Qt.AlignTop)
        self._data: dict[str, Any] = {}
        self.priority_rows: list[DecisionPriorityRow] = []
        self._review_primary_page = "movimentos"

        self.calm_label = QLabel()
        self.calm_label.setObjectName("TodayDetail")
        self.calm_label.setWordWrap(True)
        self.calm_label.hide()
        self.v.addWidget(self.calm_label)

        self.rows_host = QWidget()
        self.rows_host.setObjectName("DecisionRows")
        self.rows_layout = QVBoxLayout(self.rows_host)
        self.rows_layout.setContentsMargins(0, 0, 0, 0)
        self.rows_layout.setSpacing(0)
        self.v.addWidget(self.rows_host)

        self.review_queue_btn = QPushButton()
        self.review_queue_btn.setObjectName("DecisionAction")
        self.review_queue_btn.setCursor(Qt.PointingHandCursor)
        self.review_queue_btn.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        self.review_queue_btn.clicked.connect(self._open_review_queue)
        self.review_queue_btn.hide()
        self.v.addWidget(self.review_queue_btn, 0, Qt.AlignLeft)

    def _open_review_queue(self) -> None:
        self.action_requested.emit(self._review_primary_page, "", "")

    def set_data(
        self,
        data: dict[str, Any] | None,
        *,
        privacy: bool,
        max_items: int = 3,
    ) -> None:
        self._data = dict(data or {})
        review = dict(self._data.get("review_queue") or {})
        review_total = max(0, int(safe_float(review.get("total"))))
        self._review_primary_page = str(review.get("primary_page") or "movimentos")
        self.review_queue_btn.setText(f"📋 Por rever ({review_total})  →")
        self.review_queue_btn.setToolTip(
            " · ".join(
                f"{int(item.get('count', 0))} {str(item.get('label', '')).lower()}"
                for item in review.get("items", [])
                if isinstance(item, dict) and int(item.get("count", 0)) > 0
            )
        )
        self.review_queue_btn.setVisible(review_total > 0)

        while self.rows_layout.count():
            widget = self.rows_layout.takeAt(0).widget()
            if widget is not None:
                widget.deleteLater()
        self.priority_rows.clear()
        for priority in [
            dict(row)
            for row in self._data.get("priorities", [])
            if isinstance(row, dict)
        ][: max(1, min(6, int(max_items or 3)))]:
            row = DecisionPriorityRow(priority, privacy=privacy, parent=self.rows_host)
            row.action_requested.connect(self.action_requested)
            self.priority_rows.append(row)
            self.rows_layout.addWidget(row)

        count = len(self.priority_rows)
        headline = str(self._data.get("headline") or "Sem leitura disponível")
        self.calm_label.setText(f"✓ {headline}" if self._data else headline)
        self.calm_label.setVisible(not count)
        self.set_note(
            "priorities",
            "\n".join(
                part
                for part in (
                    f"Dados até {_format_date(self._data.get('as_of'))} · "
                    f"{self._data.get('coverage_label') or 'Confiança inicial'}",
                    str(self._data.get("scope_summary") or "").strip(),
                    str(self._data.get("method_label") or "").strip(),
                )
                if part
            )
        )
        self.setAccessibleDescription(f"{headline}. {count} prioridades.")
        self.refresh_compact_heights()
        self.updateGeometry()


__all__ = ["DecisionBriefingCard", "DecisionPriorityRow"]

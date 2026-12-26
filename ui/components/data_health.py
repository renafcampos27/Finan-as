"""How complete and tidy the stored movements are."""

from __future__ import annotations

from datetime import date
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QMessageBox, QPushButton, QVBoxLayout, QWidget

from services.data_health import DataHealthService
from ui.components.cards import GlassCard
from ui.components.charts import DataQualityTrendChart
from ui.core.theme import theme_for_widget
from utils.helpers import safe_float


def private_count(value: Any, privacy: bool) -> str:
    return "•••" if privacy else str(value)


class DataHealthSection(QWidget):
    def __init__(self, app: Any, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.app = app
        self.repo = app.repo
        self.data_health_service = DataHealthService(
            self.repo, backup_service=getattr(app, "backup_service", None)
        )
        self.data_health_status = QLabel()
        self.data_health_status.setObjectName("MetricStatus")
        self.data_health_status.setWordWrap(True)
        self.data_health_details = QLabel()
        self.data_health_details.setObjectName("Subtle")
        self.data_health_details.setWordWrap(True)
        self.demo_review_btn = QPushButton("Rever perfil de demonstração")
        self.demo_review_btn.setObjectName("Secondary")
        self.demo_review_btn.clicked.connect(self._show_demo_review)
        self.data_health_card = GlassCard("🧬 Saúde dos dados", strong=True)
        self.data_health_card.setProperty("pageCardKey", "data_health")
        self.data_health_card.v.addWidget(self.data_health_status)
        self.data_health_card.v.addWidget(self.data_health_details)
        self.data_health_card.v.addWidget(self.demo_review_btn, 0, Qt.AlignLeft)

        self.data_quality_chart = DataQualityTrendChart(lambda: theme_for_widget(self))
        self.data_quality_chart.configure_details(
            self._data_quality_detail_payload,
            action_label="Abrir movimentos",
            action_handler=lambda _item: self.app.goto("movimentos"),
        )
        self.data_quality_card = GlassCard("📈 Qualidade ao longo do ano", strong=True)
        self.data_quality_card.setProperty("pageCardKey", "data_quality_trend")
        self.data_quality_card.v.addWidget(self.data_quality_chart)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        layout.addWidget(self.data_health_card)
        layout.addWidget(self.data_quality_card)

    def _private(self) -> bool:
        return bool(getattr(getattr(self.app, "theme", None), "privacy", False))

    @staticmethod
    def _set_status_tone(label: QLabel, tone: str) -> None:
        label.setProperty("tone", tone)
        style = label.style()
        if style is not None:
            style.unpolish(label)
            style.polish(label)

    def _data_quality_detail_payload(self, item: dict[str, Any]) -> dict[str, Any]:
        score = safe_float(item.get("score"))
        return {
            "icon": "🧬",
            "title": "Qualidade dos movimentos",
            "subtitle": str(item.get("month") or ""),
            "explanation": (
                "O indicador usa apenas meses com movimentos válidos. Categorias "
                "genéricas, duplicados candidatos e descrições vazias reduzem a nota."
            ),
            "metrics": [
                {
                    "label": "Qualidade",
                    "value": f"{score:.1f}/100".replace(".", ","),
                    "tone": str(item.get("tone") or "neutral"),
                },
                {
                    "label": "Movimentos",
                    "value": str(int(item.get("total", 0) or 0)),
                    "tone": "neutral",
                    "sensitive": True,
                },
                {
                    "label": "Categorias genéricas",
                    "value": str(int(item.get("generic", 0) or 0)),
                    "tone": "warning",
                    "sensitive": True,
                },
                {
                    "label": "Duplicados candidatos",
                    "value": str(int(item.get("duplicates", 0) or 0)),
                    "tone": "negative",
                    "sensitive": True,
                },
            ],
        }

    def _show_demo_review(self) -> None:
        review = dict(getattr(self, "_demo_review", {}) or {})
        if not review:
            return
        candidate_total = sum(
            int(review.get(key, 0) or 0)
            for key in (
                "transaction_candidates",
                "subscription_candidates",
                "holding_candidates",
                "goal_candidates",
            )
        )
        confidence = (
            "Perfil completo identificado com confiança elevada."
            if bool(review.get("safe_to_offer_removal"))
            else "Perfil parcial ou misturado: revisão manual obrigatória."
        )
        QMessageBox.information(
            self,
            "Revisão segura dos dados de demonstração",
            f"{review.get('message', '')}\n\n"
            f"{confidence}\n"
            f"Registos candidatos: {candidate_total} · "
            f"adicionais: {int(review.get('extra_financial_records', 0) or 0)}.\n\n"
            "Esta janela nunca apaga dados. Uma eventual remoção exige primeiro "
            "um backup completo verificado, nova confirmação da assinatura e "
            "confirmação explícita do utilizador.",
        )

    def refresh(self, today: date) -> None:
        if self.data_health_service.repo is not self.repo:
            self.data_health_service = DataHealthService(
                self.repo,
                backup_service=self.app.backup_service,
            )
        snapshot = self.data_health_service.snapshot(
            reference_date=today,
            months=12,
        )
        self._data_health_snapshot = snapshot
        self._demo_review = dict(snapshot.get("demo_review") or {})
        score = int(snapshot.get("score", 0) or 0)
        tone = str(snapshot.get("tone") or "neutral")
        self._set_status_tone(self.data_health_status, tone)
        self.data_health_status.setText(
            f"{snapshot.get('marker', '')} Qualidade e integridade: "
            f"{score}/100 · {snapshot.get('status', '')}"
        )
        database_label = (
            "base verificada no arranque"
            if bool(snapshot.get("database_verified"))
            else "verificação da base por confirmar"
        )
        issues = [
            f"{private_count(count, self._private())} {label}"
            for key, label in (
                ("invalid", "com erros"),
                ("category_inconsistencies", "com categoria errada"),
                ("generic", "em categorias genéricas"),
                ("duplicate_candidates", "possíveis duplicados"),
                ("attachments_unverified", "anexos por verificar"),
            )
            if (count := int(snapshot.get(key, 0) or 0))
        ]
        to_review = f"<br>⚠️ A rever: {' · '.join(issues)}" if issues else ""
        self.data_health_details.setText(
            f"🗃️ {private_count(int(snapshot.get('transactions', 0) or 0), self._private())} movimentos · "
            f"{database_label}{to_review}"
        )
        candidate_total = sum(
            int(self._demo_review.get(key, 0) or 0)
            for key in (
                "transaction_candidates",
                "subscription_candidates",
                "holding_candidates",
                "goal_candidates",
            )
        )
        can_review = (
            bool(self._demo_review.get("marker_present")) or candidate_total >= 20
        )
        self.demo_review_btn.setVisible(can_review)
        self.data_quality_chart.set_data(list(snapshot.get("trend") or []))


__all__ = ["DataHealthSection"]

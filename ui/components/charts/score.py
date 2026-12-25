import math
from typing import Callable

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QConicalGradient, QPainter, QPen
from PySide6.QtWidgets import QWidget

from ui.components.charts.utils import (
    _chart_accent,
    _chart_grid,
    _chart_muted,
    _chart_negative,
    _chart_positive,
    _chart_text,
    _chart_tooltip_bg,
    chart_font,
    draw_chart_surface,
)
from ui.core import Theme

RED = "#FF3B30"
GREEN = "#34C759"


class ScoreGauge(QWidget):
    def __init__(self, theme_provider: Callable[[], Theme], score: int = 0):
        super().__init__()
        self.theme_provider = theme_provider
        self.score = score
        self.anim_progress = 1.0
        self.setMinimumSize(140, 140)
        self.setMaximumSize(180, 180)

    def set_score(self, score: int | float) -> None:
        self.score = max(0, min(100, int(round(float(score)))))
        self.update()

    def render_chart(self, painter: QPainter) -> None:
        theme = self.theme_provider()
        draw_chart_surface(painter, self.rect(), theme=theme, radius=12.0)

        w, h = float(self.width()), float(self.height())
        side = min(w, h) - 36.0
        if side <= 40.0:
            return
        cx, cy = w / 2.0, h / 2.0 + 6.0
        arc_rect = QRectF(cx - side / 2.0, cy - side / 2.0, side, side)

        # Same words and limits as services.financial_health, shown beside it.
        score_clamped = max(0.0, min(100.0, float(self.score)))
        if score_clamped >= 80.0:
            sem_col = _chart_positive(theme)
            status_text = "Forte"
        elif score_clamped >= 40.0:
            sem_col = QColor(
                getattr(theme, "warning", "#F59E0B" if theme.dark else "#D97706")
            )
            status_text = "Estável" if score_clamped >= 60.0 else "Atenção"
        else:
            sem_col = _chart_negative(theme)
            status_text = "Crítico"

        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)

        # Background 270-degree track (start=225°, span=-270°)
        track_pen = QPen(_chart_grid(theme), 12.0, Qt.SolidLine, Qt.RoundCap)
        painter.setPen(track_pen)
        painter.drawArc(arc_rect, 225 * 16, -270 * 16)

        # Active gradient arc + glow + tip indicator
        span_deg = (
            -270.0
            * (score_clamped / 100.0)
            * float(getattr(self, "anim_progress", 1.0))
        )
        if abs(span_deg) > 0.5:
            glow_col = QColor(sem_col)
            glow_col.setAlpha(48)
            glow_pen = QPen(glow_col, 18.0, Qt.SolidLine, Qt.RoundCap)
            painter.setPen(glow_pen)
            painter.drawArc(arc_rect, 225 * 16, int(span_deg * 16))

            grad = QConicalGradient(QPointF(cx, cy), 225.0)
            grad.setColorAt(0.0, _chart_accent(theme))
            grad.setColorAt(0.5, sem_col)
            grad.setColorAt(1.0, sem_col)
            active_pen = QPen(grad, 12.0, Qt.SolidLine, Qt.RoundCap)
            painter.setPen(active_pen)
            painter.drawArc(arc_rect, 225 * 16, int(span_deg * 16))

            end_deg = 225.0 + span_deg
            end_rad = math.radians(end_deg)
            r = side / 2.0
            tip_pt = QPointF(cx + r * math.cos(end_rad), cy - r * math.sin(end_rad))
            painter.setPen(Qt.NoPen)
            painter.setBrush(glow_col)
            painter.drawEllipse(tip_pt, 10.0, 10.0)
            painter.setPen(QPen(sem_col, 2.2))
            painter.setBrush(_chart_tooltip_bg(theme))
            painter.drawEllipse(tip_pt, 4.5, 4.5)

        # Hierarchical typography inside gauge
        painter.setPen(_chart_text(theme))
        painter.setFont(chart_font(30, bold=True))
        score_str = (
            "•••" if getattr(theme, "privacy", False) else f"{int(round(score_clamped))}"
        )
        painter.drawText(
            QRectF(cx - 60.0, cy - 26.0, 120.0, 36.0),
            Qt.AlignCenter,
            score_str,
        )

        painter.setPen(_chart_muted(theme))
        painter.setFont(chart_font(11, bold=False))
        painter.drawText(
            QRectF(cx - 50.0, cy + 8.0, 100.0, 18.0),
            Qt.AlignCenter,
            "/ 100",
        )

        painter.setPen(sem_col)
        painter.setFont(chart_font(11, bold=True))
        painter.drawText(
            QRectF(cx - 70.0, cy + 28.0, 140.0, 22.0),
            Qt.AlignCenter,
            status_text,
        )
        painter.restore()

    def paintEvent(self, event):
        p = QPainter(self)
        try:
            p.setRenderHint(QPainter.Antialiasing)
            self.render_chart(p)
        finally:
            p.end()

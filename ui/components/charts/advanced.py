from __future__ import annotations

from typing import Any, Callable, Optional

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

from ui.components.charts.base import StableChart
from ui.components.charts.utils import (
    _chart_accent,
    _chart_bg,
    _chart_grid,
    _chart_muted,
    _chart_negative,
    _chart_positive,
    _chart_secondary,
    _chart_text,
)
from ui.core.theme import Theme
from utils.helpers import eur, format_period_variation, percent, safe_float


class MonteCarloChart(StableChart):
    def __init__(
        self, theme_provider: Callable[[], Theme], parent: Optional[QWidget] = None
    ) -> None:
        super().__init__(theme_provider, parent)
        self.set_detail_field_types(
            {
                "year": "count",
                "invested": "money",
                "p10": "money",
                "p25": "money",
                "p50": "money",
                "p75": "money",
                "p90": "money",
                "probability_target": "percent",
                "probability_loss_real": "percent",
            }
        )
        self.rows: list[dict[str, float]] = []
        self.target = 0.0
        self.hover_index: Optional[int] = None
        self.setMinimumHeight(390)
        self.setMouseTracking(True)
        self.setAccessibleName("Distribuição da simulação Monte Carlo")

    def set_data(self, data: dict[str, Any]) -> None:
        cleaned_rows: list[dict[str, float]] = []
        for row in data.get("rows", []) or []:
            item: dict[str, float] = {
                "year": float(row.get("year", 0)),
                "invested": safe_float(row.get("invested")),
                "p10": safe_float(row.get("p10")),
                "p50": safe_float(row.get("p50")),
                "p90": safe_float(row.get("p90")),
                "probability_target": safe_float(row.get("probability_target")),
                "probability_loss_real": safe_float(row.get("probability_loss_real")),
            }
            if "p25" in row:
                item["p25"] = safe_float(row.get("p25"))
            if "p75" in row:
                item["p75"] = safe_float(row.get("p75"))
            cleaned_rows.append(item)
        self.rows = cleaned_rows
        self.target = safe_float(data.get("target"))
        self.hover_index = None
        theme = self.theme_provider()
        if self.rows:
            last = self.rows[-1]
            self.setAccessibleDescription(
                f"Mediana final {eur(last['p50'], theme.privacy)}, intervalo P10 a P90 "
                f"entre {eur(last['p10'], theme.privacy)} e {eur(last['p90'], theme.privacy)}; "
                f"probabilidade do objetivo {percent(last['probability_target'])}."
            )
        self.invalidate_cache()

    def mouseMoveEvent(self, event):  # type: ignore[override]
        if not self.rows:
            super().mouseMoveEvent(event)
            return
        plot = QRectF(72, 42, max(100, self.width() - 94), max(100, self.height() - 92))
        hovered = None
        if plot.contains(event.position()):
            ratio = (event.position().x() - plot.left()) / max(1.0, plot.width())
            hovered = max(
                0, min(len(self.rows) - 1, int(round(ratio * (len(self.rows) - 1))))
            )
        if hovered != self.hover_index:
            self.hover_index = hovered
            self.invalidate_cache()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):  # type: ignore[override]
        if self.hover_index is not None:
            self.hover_index = None
            self.invalidate_cache()
        super().leaveEvent(event)

    def render_chart(self, painter: QPainter) -> None:
        from ui.components.charts.utils import (
            build_smooth_bezier_path,
            chart_font,
            draw_chart_surface,
            draw_chart_tooltip,
            draw_crosshair_and_halo,
            format_compact_eur,
        )

        theme = self.theme_provider()
        draw_chart_surface(painter, self.rect(), theme=theme, radius=12.0)
        if not self.rows:
            self.draw_empty(painter, "Sem simulações disponíveis")
            return
        plot = QRectF(
            72.0,
            42.0,
            max(100.0, self.width() - 94.0),
            max(100.0, self.height() - 92.0),
        )
        min_sim = min(
            0.0,
            *(min(row["p10"], row["p50"], row["invested"]) for row in self.rows),
        )
        low = min_sim * 1.10 if min_sim < 0.0 else 0.0
        max_sim = max(
            (max(row["p90"], row["invested"]) for row in self.rows),
            default=1.0,
        )
        target_in_scale = 0.0 < self.target <= max_sim * 1.35
        high = max(
            low + 1.0,
            max(1.0, max_sim, self.target if target_in_scale else 0.0) * 1.10,
        )
        span = max(1.0, high - low)

        def point(index: int, val: float) -> QPointF:
            if len(self.rows) == 1:
                x = plot.center().x()
            else:
                x = plot.left() + (index / max(1, len(self.rows) - 1)) * plot.width()
            y = plot.bottom() - ((val - low) / span) * plot.height()
            return QPointF(x, y)

        # 1. Grid + compact Y-axis
        painter.setFont(chart_font(10))
        for index in range(5):
            y = plot.top() + plot.height() * index / 4.0
            value = high - span * index / 4.0
            painter.setPen(QPen(_chart_grid(theme), 1.0))
            painter.drawLine(int(plot.left()), int(y), int(plot.right()), int(y))
            painter.setPen(_chart_muted(theme))
            painter.drawText(
                QRectF(2.0, y - 10.0, 64.0, 20.0),
                Qt.AlignRight | Qt.AlignVCenter,
                format_compact_eur(value, theme.privacy),
            )

        if low < 0.0 < high:
            zero_y = plot.bottom() - ((0.0 - low) / span) * plot.height()
            painter.setPen(QPen(_chart_muted(theme), 1.1, Qt.DashLine))
            painter.drawLine(
                int(plot.left()), int(zero_y), int(plot.right()), int(zero_y)
            )

        pts_p90 = [point(i, r["p90"]) for i, r in enumerate(self.rows)]
        pts_p10 = [point(i, r["p10"]) for i, r in enumerate(self.rows)]
        pts_p75 = [
            point(
                i,
                safe_float(r["p75"])
                if "p75" in r
                else (0.55 * r["p90"] + 0.45 * r["p50"]),
            )
            for i, r in enumerate(self.rows)
        ]
        pts_p25 = [
            point(
                i,
                safe_float(r["p25"])
                if "p25" in r
                else (0.55 * r["p10"] + 0.45 * r["p50"]),
            )
            for i, r in enumerate(self.rows)
        ]
        pts_p50 = [point(i, r["p50"]) for i, r in enumerate(self.rows)]
        pts_inv = [point(i, r["invested"]) for i, r in enumerate(self.rows)]

        sec_col = _chart_secondary(theme)
        acc_col = _chart_accent(theme)
        pos_col = _chart_positive(theme)

        if len(self.rows) == 1:
            painter.setPen(QPen(sec_col, 2.0, Qt.DotLine))
            painter.drawLine(pts_p90[0], pts_p10[0])
            painter.setPen(Qt.NoPen)
            painter.setBrush(pos_col)
            painter.drawEllipse(pts_inv[0], 4.0, 4.0)
            draw_crosshair_and_halo(
                painter, pts_p50[0], plot, acc_col, theme=theme, draw_vertical=False
            )
        else:
            # 2. Outer Band P10–P90 (alpha=32 + dotted boundary)
            outer_band = QPainterPath(pts_p90[0])
            for pt in pts_p90[1:]:
                outer_band.lineTo(pt)
            for pt in reversed(pts_p10):
                outer_band.lineTo(pt)
            outer_band.closeSubpath()

            c_outer = QColor(sec_col)
            c_outer.setAlpha(32)
            painter.setPen(Qt.NoPen)
            painter.setBrush(c_outer)
            painter.drawPath(outer_band)

            border_outer = QColor(sec_col)
            border_outer.setAlpha(95)
            painter.setPen(QPen(border_outer, 1.1, Qt.DotLine))
            painter.setBrush(Qt.NoBrush)
            painter.drawPath(build_smooth_bezier_path(pts_p90, clamp_monotone=True))
            painter.drawPath(build_smooth_bezier_path(pts_p10, clamp_monotone=True))

            # 3. Inner Interquartile Band P25–P75 (alpha=68)
            inner_band = QPainterPath(pts_p75[0])
            for pt in pts_p75[1:]:
                inner_band.lineTo(pt)
            for pt in reversed(pts_p25):
                inner_band.lineTo(pt)
            inner_band.closeSubpath()

            c_inner = QColor(acc_col)
            c_inner.setAlpha(68)
            painter.setPen(Qt.NoPen)
            painter.setBrush(c_inner)
            painter.drawPath(inner_band)

            # 4. Invested capital (dashed) & Median P50 (2.6px smooth curve)
            painter.setPen(QPen(pos_col, 1.8, Qt.DashLine))
            painter.setBrush(Qt.NoBrush)
            painter.drawPath(build_smooth_bezier_path(pts_inv, clamp_monotone=True))

            painter.setPen(
                QPen(acc_col, 2.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
            )
            painter.drawPath(build_smooth_bezier_path(pts_p50, clamp_monotone=True))

        # 5. Target line or out-of-scale badge
        if self.target > 0:
            neg_col = _chart_negative(theme)
            if target_in_scale:
                target_y = plot.bottom() - ((self.target - low) / span) * plot.height()
                painter.setPen(QPen(neg_col, 1.4, Qt.DotLine))
                painter.drawLine(
                    int(plot.left()), int(target_y), int(plot.right()), int(target_y)
                )
                painter.setFont(chart_font(10, bold=True))
                painter.setPen(neg_col)
                painter.drawText(
                    QRectF(plot.left() + 6.0, target_y - 20.0, 220.0, 18.0),
                    Qt.AlignLeft | Qt.AlignVCenter,
                    f"Objetivo · {eur(self.target, theme.privacy)}",
                )
            else:
                painter.setFont(chart_font(10, bold=True))
                painter.setPen(neg_col)
                painter.drawText(
                    QRectF(plot.right() - 250.0, 8.0, 250.0, 22.0),
                    Qt.AlignRight | Qt.AlignVCenter,
                    f"🎯 Objetivo: {format_compact_eur(self.target, theme.privacy)} (acima da escala)",
                )

        painter.setPen(_chart_text(theme))
        painter.setFont(chart_font(10, bold=True))
        painter.drawText(
            QRectF(plot.left(), 8.0, 320.0, 22.0),
            Qt.AlignLeft | Qt.AlignVCenter,
            "Euros de hoje · P10–P90 · P25–P75 · Mediana P50",
        )

        painter.setFont(chart_font(10))
        for index, row in enumerate(self.rows):
            if index == 0 or index == len(self.rows) - 1 or int(row["year"]) % 5 == 0:
                x = pts_p50[index].x()
                painter.setPen(_chart_muted(theme))
                painter.drawText(
                    QRectF(x - 28.0, plot.bottom() + 8.0, 56.0, 20.0),
                    Qt.AlignHCenter,
                    f"{int(row['year'])}a",
                )

        if self.hover_index is not None and 0 <= self.hover_index < len(self.rows):
            idx = self.hover_index
            row = self.rows[idx]
            anchor = pts_p50[idx]
            draw_crosshair_and_halo(painter, anchor, plot, acc_col, theme=theme)
            tooltip_rows: list[tuple[str, str, QColor | None]] = [
                ("P90 (Otimista)", eur(row["p90"], theme.privacy), sec_col),
            ]
            if "p75" in row:
                tooltip_rows.append(
                    ("P75 (Quartil sup.)", eur(row["p75"], theme.privacy), acc_col)
                )
            tooltip_rows.append(
                ("Mediana P50", eur(row["p50"], theme.privacy), acc_col)
            )
            if "p25" in row:
                tooltip_rows.append(
                    ("P25 (Quartil inf.)", eur(row["p25"], theme.privacy), _chart_muted(theme))
                )
            tooltip_rows.extend(
                [
                    (
                        "P10 (Conservador)",
                        eur(row["p10"], theme.privacy),
                        _chart_muted(theme),
                    ),
                    ("Capital Investido", eur(row["invested"], theme.privacy), pos_col),
                    (
                        "Prob. Objetivo",
                        percent(row["probability_target"], theme.privacy),
                        None,
                    ),
                    (
                        "Risco Perda Real",
                        percent(row["probability_loss_real"], theme.privacy),
                        _chart_negative(theme),
                    ),
                ]
            )
            draw_chart_tooltip(
                painter,
                anchor,
                f"Ano {int(row['year'])}",
                tooltip_rows,
                self.rect(),
                theme=theme,
                accent_color=acc_col,
            )


class NetWorthChart(StableChart):
    def __init__(
        self, theme_provider: Callable[[], Theme], parent: Optional[QWidget] = None
    ) -> None:
        super().__init__(theme_provider, parent)
        self.data: dict[str, Any] = {}
        self.setMinimumHeight(270)
        self.setAccessibleName("Composição do património líquido")

    def set_data(self, data: dict[str, Any]) -> None:
        self.data = dict(data or {})
        theme = self.theme_provider()
        self.setAccessibleDescription(
            f"Ativos {eur(data.get('total_assets', 0), theme.privacy)}, passivos "
            f"{eur(data.get('total_liabilities', 0), theme.privacy)} e património líquido "
            f"{eur(data.get('net_worth', 0), theme.privacy)}."
        )
        self.invalidate_cache()

    def _current_detail_item(self) -> dict[str, Any] | None:
        return dict(self.data) if self.data else None

    def render_chart(self, painter: QPainter) -> None:
        theme = self.theme_provider()
        painter.fillRect(self.rect(), _chart_bg(theme))
        assets = safe_float(self.data.get("total_assets"))
        liabilities = safe_float(self.data.get("total_liabilities"))
        if assets <= 0 and liabilities <= 0:
            self.draw_empty(
                painter, "Regista ativos ou dívidas para compor o património"
            )
            return
        maximum = max(1.0, assets, liabilities)
        left = 150.0
        width = max(120.0, self.width() - left - 34.0)
        for index, (label, value, color) in enumerate(
            (
                ("Ativos", assets, _chart_positive(theme)),
                ("Passivos", liabilities, _chart_negative(theme)),
            )
        ):
            y = 48.0 + index * 64.0
            painter.setPen(_chart_text(theme))
            painter.setFont(QFont("Segoe UI", 9, QFont.Bold))
            painter.drawText(
                QRectF(8, y, 132, 25), Qt.AlignRight | Qt.AlignVCenter, label
            )
            painter.setPen(Qt.NoPen)
            painter.setBrush(_chart_grid(theme))
            painter.drawRoundedRect(QRectF(left, y + 4, width, 18), 9, 9)
            painter.setBrush(color)
            painter.drawRoundedRect(
                QRectF(left, y + 4, max(2.0, width * value / maximum), 18), 9, 9
            )
            painter.setPen(_chart_text(theme))
            painter.drawText(
                QRectF(left, y + 27, width, 22),
                Qt.AlignLeft,
                eur(value, theme.privacy),
            )
        net = assets - liabilities
        painter.setPen(_chart_accent(theme) if net >= 0 else _chart_negative(theme))
        painter.setFont(QFont("Segoe UI", 11, QFont.Bold))
        painter.drawText(
            QRectF(left, 180, width, 34),
            Qt.AlignLeft | Qt.AlignVCenter,
            f"Património líquido  {eur(net, theme.privacy)}",
        )
        painter.setPen(_chart_muted(theme))
        painter.setFont(QFont("Segoe UI", 8))
        debt_ratio = safe_float(self.data.get("debt_ratio_pct"))
        painter.drawText(
            QRectF(left, 214, width, 24),
            Qt.AlignLeft | Qt.AlignVCenter,
            f"Rácio de dívida {percent(debt_ratio)} · prestação mensal "
            f"{eur(self.data.get('monthly_debt_payment', 0), theme.privacy)}",
        )


class PeriodComparisonChart(StableChart):
    def __init__(
        self, theme_provider: Callable[[], Theme], parent: Optional[QWidget] = None
    ) -> None:
        super().__init__(theme_provider, parent)
        self.rows: list[dict[str, Any]] = []
        self.hover_index: Optional[int] = None
        self._row_rects: list[QRectF] = []
        self.setMinimumHeight(390)
        self.setAccessibleName("Comparação de despesas entre dois períodos")

    def set_data(self, data: dict[str, Any]) -> None:
        self.rows = [dict(row) for row in (data.get("categories", []) or [])]
        self.hover_index = None
        self._row_rects.clear()
        self.setMinimumHeight(max(390, 52 + len(self.rows) * 46))
        self.updateGeometry()
        if self.rows:
            active = [
                row
                for row in self.rows
                if safe_float(row.get("current")) or safe_float(row.get("reference"))
            ]
            largest = active[0] if active else self.rows[0]
            largest_variation = format_period_variation(
                safe_float(largest.get("current")),
                safe_float(largest.get("reference")),
            )
            self.setAccessibleDescription(
                f"{len(self.rows)} categorias comparadas; {len(active)} com movimentos. "
                f"Maior categoria: {largest.get('category')}, variação "
                f"{largest_variation['display']}, {largest_variation['context']}."
            )
        self.invalidate_cache()

    def mouseMoveEvent(self, event):  # type: ignore[override]
        hovered = next(
            (
                index
                for index, rect in enumerate(self._row_rects)
                if rect.contains(event.position())
            ),
            None,
        )
        if hovered != self.hover_index:
            self.hover_index = hovered
            self.setCursor(
                Qt.PointingHandCursor if hovered is not None else Qt.ArrowCursor
            )
            self.invalidate_cache()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):  # type: ignore[override]
        self.hover_index = None
        self._row_rects.clear()
        self.setCursor(Qt.ArrowCursor)
        self.invalidate_cache()
        super().leaveEvent(event)

    def render_chart(self, painter: QPainter) -> None:
        theme = self.theme_provider()
        painter.fillRect(self.rect(), _chart_bg(theme))
        self._row_rects = []
        if not self.rows:
            self.draw_empty(painter, "Sem despesas nos períodos selecionados")
            return
        label_width = min(190.0, max(125.0, self.width() * 0.22))
        plot_left = label_width + 16
        plot_width = max(100.0, self.width() - plot_left - 96)
        maximum = max(
            1.0,
            *(
                max(safe_float(row.get("current")), safe_float(row.get("reference")))
                for row in self.rows
            ),
        )
        row_height = max(36.0, min(46.0, (self.height() - 58.0) / len(self.rows)))
        current_color = _chart_accent(theme)
        reference_color = _chart_secondary(theme)
        painter.setFont(QFont("Segoe UI", 8, QFont.Bold))
        painter.setPen(_chart_text(theme))
        painter.drawText(
            QRectF(plot_left, 8, 250, 22), Qt.AlignLeft, "Atual  ·  Referência"
        )
        for index, row in enumerate(self.rows):
            y = 38.0 + index * row_height
            row_rect = QRectF(0, y - 2, self.width(), row_height)
            self._row_rects.append(row_rect)
            if index == self.hover_index:
                highlight = QColor(current_color)
                highlight.setAlpha(24 if theme.dark else 18)
                painter.fillRect(row_rect, highlight)
            category = str(row.get("category") or "Outros")
            painter.setPen(_chart_text(theme))
            painter.setFont(QFont("Segoe UI", 8, QFont.Bold))
            painter.drawText(
                QRectF(6, y, label_width, row_height - 4),
                Qt.AlignRight | Qt.AlignVCenter,
                category,
            )
            current = safe_float(row.get("current"))
            reference = safe_float(row.get("reference"))
            for offset, value, color in (
                (5.0, current, current_color),
                (21.0, reference, reference_color),
            ):
                painter.setPen(Qt.NoPen)
                painter.setBrush(color)
                painter.drawRoundedRect(
                    QRectF(
                        plot_left,
                        y + offset,
                        max(1.5, plot_width * value / maximum),
                        10,
                    ),
                    5,
                    5,
                )
            change = safe_float(row.get("change_pct"))
            variation = format_period_variation(
                current,
                reference,
                privacy=theme.privacy,
            )
            painter.setPen(
                _chart_negative(theme)
                if change > 0
                else _chart_positive(theme)
                if change < 0
                else _chart_muted(theme)
            )
            painter.drawText(
                QRectF(plot_left + plot_width + 8, y + 5, 82, 28),
                Qt.AlignLeft | Qt.AlignVCenter,
                ("—" if current == 0 and reference == 0 else str(variation["display"])),
            )

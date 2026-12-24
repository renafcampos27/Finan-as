"""Native QPainter 2.0 quantitative portfolio and historical net-worth charts."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Callable, Optional

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFontMetrics,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
)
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
    build_smooth_bezier_path,
    chart_font,
    draw_area_gradient,
    draw_chart_surface,
    draw_chart_tooltip,
    draw_crosshair_and_halo,
    format_compact_eur,
)
from ui.core.theme import Theme
from utils.helpers import eur, safe_float


def _short_date(raw: str, *, full: bool = False) -> str:
    try:
        parsed = datetime.strptime(str(raw)[:10], "%Y-%m-%d")
        return parsed.strftime("%d/%m/%Y" if full else "%d/%m" if parsed.year == datetime.today().year else "%m/%y")
    except (TypeError, ValueError):
        return str(raw or "")[:10]


def _fmt_pct(value: float, *, signed: bool = True, privacy: bool = False) -> str:
    if privacy:
        return "•••%"
    prefix = "+" if signed and value > 0 else ""
    return f"{prefix}{value:.1f}%".replace(".", ",")


class HistoricalNetWorthChart(StableChart):
    """Multi-period stacked area chart of Liquid Cash, Investments and Net Worth."""

    def __init__(
        self,
        theme_provider: Callable[[], Theme],
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(theme_provider, parent)
        self.rows: list[dict[str, Any]] = []
        self.hover_index: Optional[int] = None
        self.setMinimumHeight(310)
        self.setMouseTracking(True)
        self.setAccessibleName("Evolução histórica do património líquido")
        self.set_detail_field_types(
            {
                "liquid_assets": "money",
                "investment_assets": "money",
                "goal_assets": "money",
                "total_assets": "money",
                "total_liabilities": "money",
                "net_worth": "money",
            }
        )

    def set_data(self, data: dict[str, Any]) -> None:
        raw_rows = list((data or {}).get("rows") or [])
        cleaned: list[dict[str, Any]] = []
        for row in raw_rows:
            day = str(row.get("date") or "")[:10]
            if not day:
                continue
            liquid = max(0.0, safe_float(row.get("liquid_assets")))
            inv = max(0.0, safe_float(row.get("investment_assets")))
            goals = max(0.0, safe_float(row.get("goal_assets")))
            liab = max(0.0, safe_float(row.get("total_liabilities")))
            total_assets = max(liquid + inv, safe_float(row.get("total_assets")))
            nw = safe_float(row.get("net_worth"), total_assets - liab)
            cleaned.append(
                {
                    "date": day,
                    "liquid_assets": liquid,
                    "investment_assets": inv,
                    "goal_assets": goals,
                    "total_assets": total_assets,
                    "total_liabilities": liab,
                    "net_worth": nw,
                }
            )
        self.rows = cleaned
        self.hover_index = None
        theme = self.theme_provider()
        if self.rows:
            last = self.rows[-1]
            self.setAccessibleDescription(
                f"{len(self.rows)} pontos históricos. Património líquido atual "
                f"{eur(last['net_worth'], theme.privacy)}, liquidez "
                f"{eur(last['liquid_assets'], theme.privacy)} e investimentos "
                f"{eur(last['investment_assets'], theme.privacy)}."
            )
        else:
            self.setAccessibleDescription("Sem histórico patrimonial registado.")
        self.invalidate_cache()

    def _current_detail_item(self) -> dict[str, Any] | None:
        if not self.rows:
            return None
        idx = self.hover_index if self.hover_index is not None else len(self.rows) - 1
        return dict(self.rows[max(0, min(len(self.rows) - 1, idx))])

    def _plot_rect(self) -> QRectF:
        return QRectF(
            74.0,
            46.0,
            max(120.0, self.width() - 98.0),
            max(110.0, self.height() - 98.0),
        )

    def mouseMoveEvent(self, event):  # type: ignore[override]
        if not self.rows:
            super().mouseMoveEvent(event)
            return
        plot = self._plot_rect()
        if plot.contains(event.position()):
            ratio = (event.position().x() - plot.left()) / max(1.0, plot.width())
            self.hover_index = max(
                0, min(len(self.rows) - 1, int(round(ratio * max(0, len(self.rows) - 1))))
            )
        else:
            self.hover_index = None
        self.invalidate_cache()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):  # type: ignore[override]
        self.hover_index = None
        self.invalidate_cache()
        super().leaveEvent(event)

    def render_chart(self, painter: QPainter) -> None:
        theme = self.theme_provider()
        draw_chart_surface(painter, self.rect(), theme=theme, radius=12.0)
        if not self.rows:
            self.draw_empty(painter, "Regista saldos ou investimentos para ver a evolução do património")
            return

        plot = self._plot_rect()
        all_vals = [0.0]
        for row in self.rows:
            all_vals.extend(
                [
                    row["liquid_assets"],
                    row["liquid_assets"] + row["investment_assets"],
                    row["net_worth"],
                    -row["total_liabilities"] if row["total_liabilities"] > 0 else 0.0,
                ]
            )
        low_raw = min(all_vals)
        high_raw = max(all_vals)
        span_raw = max(1.0, high_raw - low_raw)
        low = low_raw - span_raw * 0.08 if low_raw < 0 else 0.0
        high = max(low + 1.0, high_raw + span_raw * 0.14)
        span = max(1.0, high - low)

        def pt(index: int, value: float) -> QPointF:
            if len(self.rows) == 1:
                x = plot.center().x()
            else:
                x = plot.left() + plot.width() * index / max(1, len(self.rows) - 1)
            y = plot.bottom() - plot.height() * (value - low) / span
            return QPointF(x, y)

        # 1. Grid + Y-axis labels
        painter.setFont(chart_font(10))
        for step in range(5):
            y = plot.top() + plot.height() * step / 4.0
            val = high - span * step / 4.0
            painter.setPen(QPen(_chart_grid(theme), 1.0))
            painter.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
            painter.setPen(_chart_muted(theme))
            painter.drawText(
                QRectF(4.0, y - 9.0, 64.0, 18.0),
                Qt.AlignRight | Qt.AlignVCenter,
                format_compact_eur(val, theme.privacy),
            )

        zero_y = plot.bottom() - plot.height() * (0.0 - low) / span
        if low < 0.0 < high:
            painter.setPen(QPen(_chart_muted(theme), 1.0, Qt.DashLine))
            painter.drawLine(QPointF(plot.left(), zero_y), QPointF(plot.right(), zero_y))

        pts_liq = [pt(i, r["liquid_assets"]) for i, r in enumerate(self.rows)]
        pts_tot = [pt(i, r["liquid_assets"] + r["investment_assets"]) for i, r in enumerate(self.rows)]
        pts_nw = [pt(i, r["net_worth"]) for i, r in enumerate(self.rows)]
        has_liab = any(r["total_liabilities"] > 0.0 for r in self.rows)
        pts_liab = [pt(i, -r["total_liabilities"]) for i, r in enumerate(self.rows)]

        liq_col = QColor("#06B6D4" if theme.dark else "#0891B2")
        inv_col = _chart_accent(theme)
        nw_col = _chart_positive(theme)
        liab_col = _chart_negative(theme)

        # 2. Stacked areas (Liquidity base + Investments layer)
        if len(self.rows) >= 2:
            liq_curve = build_smooth_bezier_path(pts_liq, clamp_monotone=True)
            draw_area_gradient(
                painter, liq_curve, pts_liq[0], pts_liq[-1], zero_y, liq_col,
                top_alpha=72, mid_alpha=36, bottom_alpha=8,
            )

            # Investments stacked band between pts_liq and pts_tot
            inv_band = QPainterPath(pts_tot[0])
            for p in pts_tot[1:]:
                inv_band.lineTo(p)
            for p in reversed(pts_liq):
                inv_band.lineTo(p)
            inv_band.closeSubpath()
            inv_fill = QColor(inv_col)
            inv_fill.setAlpha(58 if theme.dark else 42)
            painter.setPen(Qt.NoPen)
            painter.setBrush(inv_fill)
            painter.drawPath(inv_band)

            # Soft border for total assets
            inv_border = QColor(inv_col)
            inv_border.setAlpha(150)
            painter.setPen(QPen(inv_border, 1.5))
            painter.setBrush(Qt.NoBrush)
            painter.drawPath(build_smooth_bezier_path(pts_tot, clamp_monotone=True))

            # Optional liabilities negative area
            if has_liab:
                liab_fill = QColor(liab_col)
                liab_fill.setAlpha(46)
                liab_path = QPainterPath(QPointF(pts_liab[0].x(), zero_y))
                for p in pts_liab:
                    liab_path.lineTo(p)
                liab_path.lineTo(QPointF(pts_liab[-1].x(), zero_y))
                liab_path.closeSubpath()
                painter.setPen(Qt.NoPen)
                painter.setBrush(liab_fill)
                painter.drawPath(liab_path)
                painter.setPen(QPen(liab_col, 1.5, Qt.DashLine))
                painter.setBrush(Qt.NoBrush)
                painter.drawPath(build_smooth_bezier_path(pts_liab, clamp_monotone=True))

            # Bold Net Worth line on top
            nw_pen = QPen(nw_col, 2.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
            painter.setPen(nw_pen)
            painter.drawPath(build_smooth_bezier_path(pts_nw, clamp_monotone=True))
        else:
            # Single-point marker with honest explanation
            painter.setPen(QPen(_chart_bg(theme), 2.0))
            painter.setBrush(nw_col)
            painter.drawEllipse(pts_nw[0], 6.0, 6.0)
            painter.setFont(chart_font(10))
            painter.setPen(_chart_muted(theme))
            painter.drawText(
                QRectF(plot.left(), plot.bottom() - 24.0, plot.width(), 20.0),
                Qt.AlignCenter,
                "Histórico iniciado hoje · novos snapshots diários desenharão a curva patrimonial",
            )

        # 3. Legend header
        painter.setFont(chart_font(10, bold=True))
        legend_items = [
            ("Património líquido", nw_col),
            ("Investimentos", inv_col),
            ("Liquidez", liq_col),
        ]
        if has_liab:
            legend_items.append(("Passivos", liab_col))
        fm = QFontMetrics(painter.font())
        lx = plot.left()
        for label, col in legend_items:
            if lx > plot.right() - 75.0:
                break
            painter.setPen(Qt.NoPen)
            painter.setBrush(col)
            painter.drawEllipse(QRectF(lx, 15.0, 9.0, 9.0))
            painter.setPen(_chart_text(theme))
            w = fm.horizontalAdvance(label) + 6
            painter.drawText(QRectF(lx + 13.0, 10.0, w, 20.0), Qt.AlignVCenter, label)
            lx += 13.0 + w + 12.0

        # End value pill on top-right (leave 38px clearance for StableChart's '⋯' action button)
        last = self.rows[-1]
        pill_text = f"Atual: {format_compact_eur(last['net_worth'], theme.privacy)}"
        pill_w = min(170.0, fm.horizontalAdvance(pill_text) + 22.0)
        pill_right = plot.right() - 38.0
        if pill_right - pill_w > lx:
            pill_rect = QRectF(pill_right - pill_w, 9.0, pill_w, 22.0)
            p_fill = QColor(nw_col)
            p_fill.setAlpha(34)
            painter.setPen(QPen(nw_col, 1.0))
            painter.setBrush(p_fill)
            painter.drawRoundedRect(pill_rect, 11.0, 11.0)
            painter.setPen(_chart_text(theme))
            painter.drawText(pill_rect, Qt.AlignCenter, pill_text)

        # 4. X-axis dates
        painter.setFont(chart_font(10))
        step = max(1, len(self.rows) // 6)
        for i, row in enumerate(self.rows):
            if i == 0 or i == len(self.rows) - 1 or i % step == 0:
                painter.setPen(_chart_muted(theme))
                painter.drawText(
                    QRectF(pts_nw[i].x() - 32.0, plot.bottom() + 8.0, 64.0, 18.0),
                    Qt.AlignHCenter | Qt.AlignTop,
                    _short_date(str(row["date"])),
                )

        # 5. Hover crosshair + Glassmorphism tooltip
        if self.hover_index is not None and 0 <= self.hover_index < len(self.rows):
            idx = self.hover_index
            row = self.rows[idx]
            anchor = pts_nw[idx]
            draw_crosshair_and_halo(painter, anchor, plot, nw_col, theme=theme)
            tip_rows: list[tuple[str, str, QColor | None]] = [
                ("Património líquido", eur(row["net_worth"], theme.privacy), nw_col),
                ("Investimentos", eur(row["investment_assets"], theme.privacy), inv_col),
                ("Liquidez", eur(row["liquid_assets"], theme.privacy), liq_col),
            ]
            if row["goal_assets"] > 0:
                tip_rows.append(("Objetivos", eur(row["goal_assets"], theme.privacy), _chart_secondary(theme)))
            if row["total_liabilities"] > 0:
                tip_rows.append(("Passivos", eur(row["total_liabilities"], theme.privacy), liab_col))
            draw_chart_tooltip(
                painter,
                anchor,
                _short_date(str(row["date"]), full=True),
                tip_rows,
                self.rect(),
                theme=theme,
                accent_color=nw_col,
            )


class BenchmarkDrawdownChart(StableChart):
    """Dual-pane institutional quant chart: Base-100 Portfolio vs Benchmark + Underwater Drawdown."""

    def __init__(
        self,
        theme_provider: Callable[[], Theme],
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(theme_provider, parent)
        self.supports_zoom = True
        self.series: list[dict[str, Any]] = []
        self.meta: dict[str, Any] = {}
        self.hover_index: Optional[int] = None
        self._zoom_level = 1.0
        self._pan_ratio = 0.0
        self._drag_start_x: Optional[float] = None
        self._drag_start_pan = 0.0
        self.setMinimumHeight(370)
        self.setMouseTracking(True)
        self.setAccessibleName("Carteira Base 100 face ao benchmark e drawdown submerso")

    def set_data(self, quant_data: dict[str, Any]) -> None:
        self.meta = dict(quant_data or {})
        self.series = [dict(row) for row in (self.meta.get("series") or [])]
        self.hover_index = None
        self._zoom_level = 1.0
        self._pan_ratio = 0.0
        theme = self.theme_provider()
        twr = self.meta.get("twrr_pct")
        mdd = safe_float(self.meta.get("max_drawdown_pct"))
        self.setAccessibleDescription(
            f"Comparação Base 100 com {len(self.series)} pontos. "
            f"TWR {_fmt_pct(safe_float(twr), privacy=theme.privacy) if twr is not None else 'N/D'}, "
            f"drawdown máximo {_fmt_pct(-abs(mdd), signed=False, privacy=theme.privacy)}."
        )
        self.invalidate_cache()

    def reset_zoom(self) -> None:  # type: ignore[override]
        self._zoom_level = 1.0
        self._pan_ratio = 0.0
        self.invalidate_cache()

    def _visible_slice(self) -> tuple[int, int]:
        n = len(self.series)
        if n <= 2 or self._zoom_level <= 1.01:
            return 0, n
        visible = max(2, int(round(n / self._zoom_level)))
        max_start = max(0, n - visible)
        start = max(0, min(max_start, int(round(self._pan_ratio * max_start))))
        return start, min(n, start + visible)

    def _plot_rect(self) -> QRectF:
        return QRectF(
            68.0,
            44.0,
            max(120.0, self.width() - 92.0),
            max(130.0, self.height() - 96.0),
        )

    def _pane_rects(self) -> tuple[QRectF, QRectF]:
        full = self._plot_rect()
        gap = 20.0
        usable_h = max(90.0, full.height() - gap)
        upper_h = usable_h * 0.65
        lower_h = usable_h - upper_h
        upper = QRectF(full.left(), full.top(), full.width(), upper_h)
        lower = QRectF(full.left(), upper.bottom() + gap, full.width(), lower_h)
        return upper, lower

    def wheelEvent(self, event):  # type: ignore[override]
        if len(self.series) < 4:
            super().wheelEvent(event)
            return
        delta = event.angleDelta().y()
        if delta == 0:
            super().wheelEvent(event)
            return
        factor = 1.25 if delta > 0 else 0.8
        new_zoom = max(1.0, min(max(1.0, len(self.series) / 3.0), self._zoom_level * factor))
        if abs(new_zoom - self._zoom_level) > 1e-3:
            self._zoom_level = new_zoom
            if self._zoom_level <= 1.01:
                self._pan_ratio = 0.0
            self.invalidate_cache()
            event.accept()
            return
        super().wheelEvent(event)

    def mousePressEvent(self, event):  # type: ignore[override]
        if event.button() == Qt.LeftButton and self._zoom_level > 1.01:
            self._drag_start_x = event.position().x()
            self._drag_start_pan = self._pan_ratio
            self.setCursor(Qt.ClosedHandCursor)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):  # type: ignore[override]
        if self._drag_start_x is not None:
            self._drag_start_x = None
            self.setCursor(Qt.ArrowCursor)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event):  # type: ignore[override]
        if self._zoom_level > 1.01:
            self.reset_zoom()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def mouseMoveEvent(self, event):  # type: ignore[override]
        full = self._plot_rect()
        if self._drag_start_x is not None and self._zoom_level > 1.01:
            dx = event.position().x() - self._drag_start_x
            self._pan_ratio = max(0.0, min(1.0, self._drag_start_pan - dx / max(1.0, full.width())))
            self.invalidate_cache()
            return
        start, end = self._visible_slice()
        count = end - start
        if count > 0 and full.contains(event.position()):
            ratio = (event.position().x() - full.left()) / max(1.0, full.width())
            rel = max(0, min(count - 1, int(round(ratio * max(0, count - 1)))))
            self.hover_index = start + rel
        else:
            self.hover_index = None
        self.invalidate_cache()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):  # type: ignore[override]
        self.hover_index = None
        self._drag_start_x = None
        self.invalidate_cache()
        super().leaveEvent(event)

    def render_chart(self, painter: QPainter) -> None:
        theme = self.theme_provider()
        draw_chart_surface(painter, self.rect(), theme=theme, radius=12.0)
        if not self.series:
            self.draw_empty(
                painter,
                "Regista pelo menos 2 snapshots da carteira para comparar Base 100 e Drawdown",
            )
            return

        start, end = self._visible_slice()
        visible = self.series[start:end]
        upper, lower = self._pane_rects()
        n = len(visible)
        historical = self.meta.get("benchmark_kind") == "historical"
        benchmark_values = [row.get("benchmark_index") for row in visible]

        # Upper pane scale (Base 100)
        upper_vals = [100.0]
        for row in visible:
            upper_vals.extend(
                [
                    safe_float(row.get("portfolio_index"), 100.0),
                    safe_float(row.get("inflation_index"), 100.0),
                ]
            )
        upper_vals.extend(safe_float(value, 100.0) for value in benchmark_values if value is not None)
        u_low = min(upper_vals)
        u_high = max(upper_vals)
        u_pad = max((u_high - u_low) * 0.18, 2.0)
        u_low = max(0.0, u_low - u_pad)
        u_high = u_high + u_pad
        u_span = max(1.0, u_high - u_low)

        def u_pt(rel_i: int, val: float) -> QPointF:
            x = upper.center().x() if n == 1 else upper.left() + upper.width() * rel_i / max(1, n - 1)
            y = upper.bottom() - upper.height() * (val - u_low) / u_span
            return QPointF(x, y)

        # Lower pane scale (Drawdown <= 0%)
        dd_vals = [min(0.0, safe_float(r.get("drawdown_pct"))) for r in visible]
        dd_floor = min(-5.0, min(dd_vals) * 1.25)

        def d_pt(rel_i: int, dd_val: float) -> QPointF:
            x = lower.center().x() if n == 1 else lower.left() + lower.width() * rel_i / max(1, n - 1)
            ratio = abs(min(0.0, dd_val)) / max(1.0, abs(dd_floor))
            y = lower.top() + lower.height() * min(1.0, ratio)
            return QPointF(x, y)

        # Grid upper
        painter.setFont(chart_font(10))
        for step in range(4):
            y = upper.top() + upper.height() * step / 3.0
            val = u_high - u_span * step / 3.0
            painter.setPen(QPen(_chart_grid(theme), 1.0))
            painter.drawLine(QPointF(upper.left(), y), QPointF(upper.right(), y))
            painter.setPen(_chart_muted(theme))
            painter.drawText(
                QRectF(4.0, y - 9.0, 58.0, 18.0),
                Qt.AlignRight | Qt.AlignVCenter,
                "•••" if theme.privacy else f"{val:.0f}",
            )

        # Base-100 guide line
        if u_low <= 100.0 <= u_high:
            y100 = u_pt(0, 100.0).y()
            guide = QColor(_chart_muted(theme))
            guide.setAlpha(110)
            painter.setPen(QPen(guide, 1.0, Qt.DotLine))
            painter.drawLine(QPointF(upper.left(), y100), QPointF(upper.right(), y100))

        # Grid lower (Drawdown)
        for step, ratio in enumerate((0.0, 0.5, 1.0)):
            y = lower.top() + lower.height() * ratio
            val = dd_floor * ratio
            painter.setPen(QPen(_chart_grid(theme), 1.0))
            painter.drawLine(QPointF(lower.left(), y), QPointF(lower.right(), y))
            painter.setPen(_chart_muted(theme))
            painter.drawText(
                QRectF(4.0, y - 9.0, 58.0, 18.0),
                Qt.AlignRight | Qt.AlignVCenter,
                "•••%" if theme.privacy else f"{val:.0f}%",
            )

        painter.setFont(chart_font(10, bold=True))
        painter.setPen(_chart_muted(theme))
        painter.drawText(
            QRectF(lower.left(), lower.top() - 17.0, 220.0, 16.0),
            Qt.AlignLeft | Qt.AlignVCenter,
            "Drawdown submerso (queda face ao pico)",
        )

        pts_port = [u_pt(i, safe_float(r.get("portfolio_index"), 100.0)) for i, r in enumerate(visible)]
        pts_infl = [u_pt(i, safe_float(r.get("inflation_index"), 100.0)) for i, r in enumerate(visible)]
        pts_dd = [d_pt(i, min(0.0, safe_float(r.get("drawdown_pct")))) for i, r in enumerate(visible)]

        port_col = _chart_accent(theme)
        bench_col = QColor("#A855F7" if theme.dark else "#7C3AED")
        infl_col = _chart_muted(theme)
        dd_col = _chart_negative(theme)

        benchmark_segments: list[list[QPointF]] = [[]]
        for i, value in enumerate(benchmark_values):
            if value is None:
                if benchmark_segments[-1]:
                    benchmark_segments.append([])
            else:
                benchmark_segments[-1].append(u_pt(i, safe_float(value, 100.0)))

        if n >= 2:
            # Inflation dotted baseline
            painter.setPen(QPen(infl_col, 1.3, Qt.DotLine))
            painter.setBrush(Qt.NoBrush)
            painter.drawPath(build_smooth_bezier_path(pts_infl, clamp_monotone=True))

            # Keep gaps in the historical series visible.
            for segment in filter(None, benchmark_segments):
                if len(segment) == 1:
                    painter.setPen(Qt.NoPen)
                    painter.setBrush(bench_col)
                    painter.drawEllipse(segment[0], 3.0, 3.0)
                    painter.setBrush(Qt.NoBrush)
                    continue
                painter.setPen(QPen(bench_col, 2.0, Qt.DashLine))
                if historical:
                    path = QPainterPath(segment[0])
                    for point in segment[1:]:
                        path.lineTo(point)
                    painter.drawPath(path)
                else:
                    painter.drawPath(build_smooth_bezier_path(segment, clamp_monotone=True))

            # Portfolio TWR smooth area + solid curve
            port_path = build_smooth_bezier_path(pts_port, clamp_monotone=True)
            draw_area_gradient(
                painter, port_path, pts_port[0], pts_port[-1], upper.bottom(), port_col,
                top_alpha=56, mid_alpha=18, bottom_alpha=0,
            )
            painter.setPen(QPen(port_col, 2.7, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            painter.setBrush(Qt.NoBrush)
            painter.drawPath(port_path)

            # Underwater drawdown crimson area
            dd_path = QPainterPath(QPointF(pts_dd[0].x(), lower.top()))
            for p in pts_dd:
                dd_path.lineTo(p)
            dd_path.lineTo(QPointF(pts_dd[-1].x(), lower.top()))
            dd_path.closeSubpath()
            dd_grad = QLinearGradient(0.0, lower.top(), 0.0, lower.bottom())
            c0 = QColor(dd_col)
            c0.setAlpha(45)
            c1 = QColor(dd_col)
            c1.setAlpha(130)
            dd_grad.setColorAt(0.0, c0)
            dd_grad.setColorAt(1.0, c1)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QBrush(dd_grad))
            painter.drawPath(dd_path)
            painter.setPen(QPen(dd_col, 1.8))
            painter.setBrush(Qt.NoBrush)
            painter.drawPath(build_smooth_bezier_path(pts_dd, clamp_monotone=True))
        else:
            painter.setPen(QPen(_chart_bg(theme), 2.0))
            painter.setBrush(port_col)
            painter.drawEllipse(pts_port[0], 5.5, 5.5)

        # Header Legend
        painter.setFont(chart_font(10, bold=True))
        bench_name = str(self.meta.get("benchmark_label") or "Benchmark")
        legend_items = [("Carteira TWR (Base 100)", port_col, Qt.SolidLine)]
        if any(benchmark_segments):
            legend_items.append((bench_name, bench_col, Qt.DashLine))
        legend_items.append(("Inflação", infl_col, Qt.DotLine))
        fm = QFontMetrics(painter.font())
        lx = upper.left()
        for label, col, style in legend_items:
            if lx > upper.right() - 80.0:
                break
            painter.setPen(QPen(col, 2.2, style))
            painter.drawLine(QPointF(lx, 19.0), QPointF(lx + 16.0, 19.0))
            painter.setPen(_chart_text(theme))
            text_w = min(175, fm.horizontalAdvance(label) + 4)
            painter.drawText(
                QRectF(lx + 21.0, 9.0, text_w, 20.0),
                Qt.AlignVCenter,
                fm.elidedText(label, Qt.ElideRight, int(text_w)),
            )
            lx += 21.0 + text_w + 12.0

        # Max DD callout badge on lower right
        mdd_pct = safe_float(self.meta.get("max_drawdown_pct"))
        mdd_text = f"Max DD: {_fmt_pct(-abs(mdd_pct), signed=False, privacy=theme.privacy)}"
        mdd_w = fm.horizontalAdvance(mdd_text) + 18.0
        mdd_rect = QRectF(lower.right() - mdd_w, lower.top() - 19.0, mdd_w, 18.0)
        dd_bg = QColor(dd_col if mdd_pct > 0 else _chart_positive(theme))
        dd_bg.setAlpha(32)
        painter.setPen(QPen(dd_col if mdd_pct > 0 else _chart_positive(theme), 1.0))
        painter.setBrush(dd_bg)
        painter.drawRoundedRect(mdd_rect, 9.0, 9.0)
        painter.setPen(_chart_text(theme))
        painter.drawText(mdd_rect, Qt.AlignCenter, mdd_text)

        # Flat-valuation notice banner (honest feedback, no fabricated lines)
        if n >= 2 and not bool(self.meta.get("has_price_variation")):
            painter.setFont(chart_font(10))
            painter.setPen(_chart_muted(theme))
            painter.drawText(
                QRectF(upper.left() + 6.0, upper.bottom() - 22.0, upper.width() - 12.0, 18.0),
                Qt.AlignLeft | Qt.AlignVCenter,
                "Snapshots com valorização constante · atualiza os preços dos ativos para medir volatilidade e drawdown reais",
            )

        # X-axis dates
        painter.setFont(chart_font(10))
        step = max(1, n // 6)
        for i, row in enumerate(visible):
            if i == 0 or i == n - 1 or i % step == 0:
                painter.setPen(_chart_muted(theme))
                painter.drawText(
                    QRectF(pts_dd[i].x() - 32.0, lower.bottom() + 8.0, 64.0, 18.0),
                    Qt.AlignHCenter | Qt.AlignTop,
                    _short_date(str(row.get("date") or "")),
                )

        # Shared vertical crosshair & Glassmorphism tooltip
        if self.hover_index is not None and start <= self.hover_index < end:
            rel = self.hover_index - start
            row = visible[rel]
            anchor = pts_port[rel]
            full_rect = QRectF(upper.left(), upper.top(), upper.width(), lower.bottom() - upper.top())
            draw_crosshair_and_halo(painter, anchor, full_rect, port_col, theme=theme)
            painter.setPen(QPen(_chart_bg(theme), 1.8))
            painter.setBrush(dd_col)
            painter.drawEllipse(pts_dd[rel], 4.2, 4.2)

            p_idx = safe_float(row.get("portfolio_index"), 100.0)
            tooltip_rows = [
                ("Carteira (Base 100)", "•••" if theme.privacy else f"{p_idx:.1f}".replace(".", ","), port_col)
            ]
            benchmark_value = benchmark_values[rel]
            if benchmark_value is None:
                tooltip_rows.append((bench_name, "Sem observação", bench_col))
            else:
                b_idx = safe_float(benchmark_value, 100.0)
                alpha = p_idx - b_idx
                tooltip_rows.extend([
                    (bench_name, "•••" if theme.privacy else f"{b_idx:.1f}".replace(".", ","), bench_col),
                    ("Diferença vs referência", "••• p.p." if theme.privacy else f"{alpha:+.1f} p.p.".replace(".", ","), _chart_positive(theme) if alpha >= 0 else dd_col),
                ])
                observation = row.get("benchmark_observation_date")
                if historical and observation and not theme.privacy:
                    tooltip_rows.append(("Data da referência", _short_date(str(observation), full=True), None))
            tooltip_rows.extend([
                ("Drawdown", _fmt_pct(safe_float(row.get("drawdown_pct")), signed=False, privacy=theme.privacy), dd_col),
                ("Valor da carteira", eur(row.get("total", 0.0), theme.privacy), None),
            ])
            draw_chart_tooltip(
                painter,
                anchor,
                _short_date(str(row.get("date") or ""), full=True),
                tooltip_rows,
                self.rect(),
                theme=theme,
                accent_color=port_col,
            )


__all__ = [
    "BenchmarkDrawdownChart",
    "HistoricalNetWorthChart",
]

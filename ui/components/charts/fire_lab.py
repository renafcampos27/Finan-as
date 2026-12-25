"""Native QPainter 2.0 FIRE Lab, Crisis Backtester & Compound Interest charts."""

from __future__ import annotations

from typing import Any, Callable, Optional

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QWidget

from ui.components.charts.base import StableChart
from ui.components.charts.utils import (
    _chart_accent,
    _chart_bg,
    _chart_grid,
    _chart_muted,
    _chart_negative,
    _chart_positive,
    _chart_text,
    adaptive_text_color,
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


class FireTrajectoryChart(StableChart):
    """30-year FIRE decumulation curves: Guyton-Klinger guardrails + 4 SRR stress scenarios."""

    _SCENARIO_META: tuple[tuple[str, str, str, Qt.PenStyle], ...] = (
        ("baseline_steady", "Estável (Base)", "#16A34A", Qt.SolidLine),
        ("guyton_klinger", "Guyton-Klinger (Dinâmico)", "#0A84FF", Qt.SolidLine),
        ("dotcom_2000", "Dot-com (2000)", "#F59E0B", Qt.DashLine),
        ("gfc_2008", "Crise 2008 (GFC)", "#EF4444", Qt.DashLine),
        ("stagflation_1973", "Estagflação (1973)", "#A855F7", Qt.DotLine),
    )

    def __init__(
        self,
        theme_provider: Callable[[], Theme],
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(theme_provider, parent)
        self.supports_zoom = False
        self.series: dict[str, list[float]] = {}
        self.gk_events: dict[int, str] = {}
        self.gk_withdrawals: list[float] = []
        self.focus_scenario: str = "all"
        self.hover_year: Optional[int] = None
        self.setMinimumHeight(330)
        self.setMouseTracking(True)
        self.setAccessibleName("Trajetórias de sobrevivência FIRE a 30 anos")

    def set_data(
        self,
        *,
        srr_batch: dict[str, Any],
        gk_history: list[dict[str, Any]],
        initial_capital: float,
        focus_scenario: str = "all",
    ) -> None:
        self.series = {}
        for key in ("baseline_steady", "dotcom_2000", "gfc_2008", "stagflation_1973"):
            res = srr_batch.get(key)
            if res is not None:
                balances = getattr(res, "yearly_balances", None)
                if balances:
                    self.series[key] = [max(0.0, safe_float(v)) for v in balances]

        if gk_history:
            gk_vals = [max(0.0, safe_float(initial_capital))]
            self.gk_events = {}
            self.gk_withdrawals = [safe_float(gk_history[0].get("withdrawal"))]
            for row in gk_history:
                year_i = int(row.get("year", 0) or 0)
                gk_vals.append(max(0.0, safe_float(row.get("ending_capital"))))
                self.gk_withdrawals.append(safe_float(row.get("withdrawal")))
                rule = str(row.get("rule_triggered") or "")
                if rule.startswith("Prosperidade"):
                    self.gk_events[year_i] = "prosperity"
                elif rule.startswith("Preservação"):
                    self.gk_events[year_i] = "preservation"
            self.series["guyton_klinger"] = gk_vals
        else:
            self.gk_events = {}
            self.gk_withdrawals = []

        self.focus_scenario = str(focus_scenario or "all")
        self.hover_year = None
        self.setAccessibleDescription(
            f"Simulação de {len(self.series)} trajetórias FIRE até 30 anos com "
            f"{len(self.gk_events)} ajustes de guardrails Guyton-Klinger."
        )
        self.invalidate_cache()

    def _plot_rect(self) -> QRectF:
        return QRectF(
            74.0,
            52.0,
            max(120.0, self.width() - 98.0),
            max(110.0, self.height() - 102.0),
        )

    def _horizon_len(self) -> int:
        return max((len(vals) for vals in self.series.values()), default=0)

    def mouseMoveEvent(self, event):  # type: ignore[override]
        n = self._horizon_len()
        if n <= 1:
            super().mouseMoveEvent(event)
            return
        plot = self._plot_rect()
        if plot.contains(event.position()):
            ratio = (event.position().x() - plot.left()) / max(1.0, plot.width())
            self.hover_year = max(0, min(n - 1, int(round(ratio * (n - 1)))))
        else:
            self.hover_year = None
        self.invalidate_cache()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):  # type: ignore[override]
        self.hover_year = None
        self.invalidate_cache()
        super().leaveEvent(event)

    def render_chart(self, painter: QPainter) -> None:
        theme = self.theme_provider()
        draw_chart_surface(painter, self.rect(), theme=theme, radius=12.0)
        n = self._horizon_len()
        if n < 2:
            self.draw_empty(painter, "Define capital e despesas anuais para simular as trajetórias FIRE")
            return

        plot = self._plot_rect()
        # Cap outliers softly only if all values are finite; keep true max
        max_val = max(
            1.0,
            *(max(vals, default=0.0) for vals in self.series.values()),
        )
        high = max_val * 1.12

        def pt(year_idx: int, value: float) -> QPointF:
            x = plot.left() + plot.width() * year_idx / max(1, n - 1)
            y = plot.bottom() - plot.height() * max(0.0, value) / high
            return QPointF(x, y)

        # 1. Grid + Y-axis
        painter.setFont(chart_font(10))
        for step in range(5):
            y = plot.top() + plot.height() * step / 4.0
            val = high * (1.0 - step / 4.0)
            painter.setPen(QPen(_chart_grid(theme), 1.0))
            painter.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
            painter.setPen(_chart_muted(theme))
            painter.drawText(
                QRectF(4.0, y - 9.0, 64.0, 18.0),
                Qt.AlignRight | Qt.AlignVCenter,
                format_compact_eur(val, theme.privacy),
            )

        # 2. Curves
        points_map: dict[str, list[QPointF]] = {}
        for key, _label, hex_col, style in self._SCENARIO_META:
            vals = self.series.get(key)
            if not vals:
                continue
            pts = [pt(i, v) for i, v in enumerate(vals)]
            points_map[key] = pts
            col = QColor(hex_col)
            is_focused = self.focus_scenario in ("all", key)
            if not is_focused:
                col.setAlpha(68)
                width = 1.4
            elif key == "guyton_klinger":
                width = 2.8
            else:
                width = 2.2
            path = build_smooth_bezier_path(pts, clamp_monotone=True)
            if key == "guyton_klinger" and is_focused:
                draw_area_gradient(
                    painter, path, pts[0], pts[-1], plot.bottom(), col,
                    top_alpha=44, mid_alpha=12, bottom_alpha=0,
                )
            painter.setPen(QPen(col, width, style, Qt.RoundCap, Qt.RoundJoin))
            painter.setBrush(Qt.NoBrush)
            painter.drawPath(path)

        # 3. Guyton-Klinger guardrail event markers (↑ Prosperity / ↓ Preservation)
        gk_pts = points_map.get("guyton_klinger", [])
        if gk_pts and self.focus_scenario in ("all", "guyton_klinger"):
            for yr, kind in self.gk_events.items():
                if 0 <= yr < len(gk_pts):
                    p = gk_pts[yr]
                    marker_col = _chart_positive(theme) if kind == "prosperity" else _chart_negative(theme)
                    diamond = QPolygonF(
                        [
                            QPointF(p.x(), p.y() - 5.5),
                            QPointF(p.x() + 5.5, p.y()),
                            QPointF(p.x(), p.y() + 5.5),
                            QPointF(p.x() - 5.5, p.y()),
                        ]
                    )
                    painter.setPen(QPen(_chart_bg(theme), 1.4))
                    painter.setBrush(marker_col)
                    painter.drawPolygon(diamond)

        # 4. Header legend (wrapping cleanly across 2 rows if narrow)
        painter.setFont(chart_font(10, bold=True))
        fm = QFontMetrics(painter.font())
        lx = plot.left()
        ly = 10.0
        for key, label, hex_col, style in self._SCENARIO_META:
            if key not in self.series:
                continue
            item_w = 20.0 + fm.horizontalAdvance(label) + 12.0
            if lx + item_w > plot.right() and lx > plot.left():
                lx = plot.left()
                ly += 18.0
            col = QColor(hex_col)
            if self.focus_scenario not in ("all", key):
                col.setAlpha(90)
            painter.setPen(QPen(col, 2.2, style))
            painter.drawLine(QPointF(lx, ly + 8.0), QPointF(lx + 14.0, ly + 8.0))
            painter.setPen(_chart_text(theme))
            painter.drawText(
                QRectF(lx + 18.0, ly, fm.horizontalAdvance(label) + 4.0, 17.0),
                Qt.AlignVCenter,
                label,
            )
            lx += item_w

        # 5. X-axis years
        painter.setFont(chart_font(10))
        step = max(1, (n - 1) // 6)
        for yr in range(n):
            if yr == 0 or yr == n - 1 or yr % step == 0:
                x = pt(yr, 0.0).x()
                painter.setPen(_chart_muted(theme))
                painter.drawText(
                    QRectF(x - 24.0, plot.bottom() + 8.0, 48.0, 18.0),
                    Qt.AlignHCenter | Qt.AlignTop,
                    f"Ano {yr}",
                )

        # 6. Hover crosshair + comparison tooltip
        if self.hover_year is not None and 0 <= self.hover_year < n:
            yr = self.hover_year
            anchor_key = (
                self.focus_scenario
                if self.focus_scenario in points_map
                else ("guyton_klinger" if "guyton_klinger" in points_map else next(iter(points_map)))
            )
            anchor = points_map[anchor_key][yr]
            draw_crosshair_and_halo(painter, anchor, plot, _chart_accent(theme), theme=theme)
            tip_rows: list[tuple[str, str, QColor | None]] = []
            for key, label, hex_col, _style in self._SCENARIO_META:
                vals = self.series.get(key)
                if vals and yr < len(vals):
                    tip_rows.append((label, eur(vals[yr], theme.privacy), QColor(hex_col)))
            if yr in self.gk_events:
                ev_txt = "↑ Prosperidade (+10%)" if self.gk_events[yr] == "prosperity" else "↓ Preservação (−10%)"
                tip_rows.append(("Guardrail GK", ev_txt, _chart_positive(theme) if self.gk_events[yr] == "prosperity" else _chart_negative(theme)))
            if yr < len(self.gk_withdrawals):
                tip_rows.append(("Levantamento GK", eur(self.gk_withdrawals[yr], theme.privacy) + "/ano", None))
            draw_chart_tooltip(
                painter,
                anchor,
                f"Ano {yr} da reforma",
                tip_rows,
                self.rect(),
                theme=theme,
                accent_color=_chart_accent(theme),
            )


class SwrSensitivityHeatmapChart(StableChart):
    """Interactive SWR x Horizon matrix showing remaining capital ratio under Guyton-Klinger."""

    _HORIZONS: tuple[int, ...] = (10, 15, 20, 25, 30)

    def __init__(
        self,
        theme_provider: Callable[[], Theme],
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(theme_provider, parent)
        self.swr_rows: list[float] = []
        self.grid_cells: dict[tuple[int, int], dict[str, Any]] = {}
        self.initial_capital: float = 0.0
        self.selected_swr: float = 4.0
        self.hover_cell: Optional[tuple[int, int]] = None
        self._cell_rects: dict[tuple[int, int], QRectF] = {}
        self.setMinimumHeight(255)
        self.setMouseTracking(True)
        self.setAccessibleName("Matriz de sensibilidade SWR por horizonte temporal")

    def set_data(
        self,
        sensitivity_grid: dict[float, list[dict[str, Any]]],
        *,
        initial_capital: float,
        selected_swr: float = 4.0,
    ) -> None:
        self.initial_capital = max(0.0, safe_float(initial_capital))
        self.selected_swr = safe_float(selected_swr, 4.0)
        self.swr_rows = sorted(float(k) for k in (sensitivity_grid or {}).keys())
        self.grid_cells = {}
        for r_idx, swr in enumerate(self.swr_rows):
            history = sensitivity_grid.get(swr) or []
            for c_idx, yr in enumerate(self._HORIZONS):
                if 1 <= yr <= len(history):
                    snap = history[yr - 1]
                    ending = max(0.0, safe_float(snap.get("ending_capital")))
                    ratio_pct = (ending / self.initial_capital * 100.0) if self.initial_capital > 0 else 0.0
                    survived = ending > 0.0
                    triggers = sum(
                        1
                        for row in history[:yr]
                        if str(row.get("rule_triggered") or "").startswith(("Preservação", "Prosperidade"))
                    )
                    self.grid_cells[(r_idx, c_idx)] = {
                        "swr": swr,
                        "year": yr,
                        "ending_capital": ending,
                        "ratio_pct": ratio_pct,
                        "survived": survived,
                        "withdrawal": safe_float(snap.get("withdrawal")),
                        "triggers": triggers,
                    }
        self.hover_cell = None
        self.invalidate_cache()

    def _plot_rect(self) -> QRectF:
        return QRectF(
            74.0,
            46.0,
            max(140.0, self.width() - 94.0),
            max(120.0, self.height() - 96.0),
        )

    def mouseMoveEvent(self, event):  # type: ignore[override]
        hit = next(
            (key for key, rect in self._cell_rects.items() if rect.contains(event.position())),
            None,
        )
        if hit != self.hover_cell:
            self.hover_cell = hit
            self.invalidate_cache()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):  # type: ignore[override]
        self.hover_cell = None
        self.invalidate_cache()
        super().leaveEvent(event)

    @staticmethod
    def _cell_color(ratio_pct: float, survived: bool, dark: bool) -> QColor:
        if not survived or ratio_pct <= 0.5:
            return QColor("#991B1B" if dark else "#DC2626")
        if ratio_pct < 40.0:
            return QColor("#B45309" if dark else "#F59E0B")
        if ratio_pct < 85.0:
            return QColor("#0E7490" if dark else "#0891B2")
        if ratio_pct < 120.0:
            return QColor("#15803D" if dark else "#16A34A")
        return QColor("#047857" if dark else "#059669")

    def render_chart(self, painter: QPainter) -> None:
        theme = self.theme_provider()
        draw_chart_surface(painter, self.rect(), theme=theme, radius=12.0)
        self._cell_rects = {}
        if not self.swr_rows or self.initial_capital <= 0:
            self.draw_empty(painter, "Define capital inicial positivo para gerar a matriz SWR")
            return

        plot = self._plot_rect()
        n_rows = len(self.swr_rows)
        n_cols = len(self._HORIZONS)
        gap = 5.0
        cell_w = max(28.0, (plot.width() - gap * (n_cols - 1)) / n_cols)
        cell_h = max(20.0, (plot.height() - gap * (n_rows - 1)) / n_rows)

        # Header title + column labels
        painter.setFont(chart_font(10, bold=True))
        painter.setPen(_chart_text(theme))
        painter.drawText(
            QRectF(plot.left(), 8.0, plot.width(), 18.0),
            Qt.AlignLeft | Qt.AlignVCenter,
            "Capital remanescente (% do inicial) · Guyton-Klinger por taxa SWR e horizonte",
        )
        painter.setFont(chart_font(10, bold=True))
        for c_idx, yr in enumerate(self._HORIZONS):
            cx = plot.left() + c_idx * (cell_w + gap)
            painter.setPen(_chart_muted(theme))
            painter.drawText(
                QRectF(cx, 26.0, cell_w, 16.0),
                Qt.AlignCenter,
                f"{yr} anos",
            )

        for r_idx, swr in enumerate(self.swr_rows):
            cy = plot.top() + r_idx * (cell_h + gap)
            is_selected_row = abs(swr - self.selected_swr) < 0.26
            painter.setFont(chart_font(10, bold=is_selected_row))
            painter.setPen(_chart_accent(theme) if is_selected_row else _chart_muted(theme))
            painter.drawText(
                QRectF(6.0, cy, 60.0, cell_h),
                Qt.AlignRight | Qt.AlignVCenter,
                f"{swr:.1f}%".replace(".", ","),
            )
            for c_idx in range(n_cols):
                cx = plot.left() + c_idx * (cell_w + gap)
                rect = QRectF(cx, cy, cell_w, cell_h)
                self._cell_rects[(r_idx, c_idx)] = rect
                cell = self.grid_cells.get((r_idx, c_idx))
                if not cell:
                    continue
                fill = self._cell_color(cell["ratio_pct"], cell["survived"], theme.dark)
                is_hover = self.hover_cell == (r_idx, c_idx)
                border_pen = QPen(
                    _chart_text(theme) if is_hover else (
                        _chart_accent(theme) if is_selected_row else QColor(255, 255, 255, 28)
                    ),
                    2.0 if is_hover else (1.5 if is_selected_row else 0.8),
                )
                painter.setPen(border_pen)
                painter.setBrush(fill)
                painter.drawRoundedRect(rect, 7.0, 7.0)

                painter.setFont(chart_font(10, bold=True))
                painter.setPen(adaptive_text_color(fill))
                label = (
                    "•••%"
                    if theme.privacy
                    else (
                        "Esgot."
                        if not cell["survived"]
                        else f"{min(999, round(cell['ratio_pct']))}%"
                    )
                )
                painter.drawText(rect, Qt.AlignCenter, label)

        # Footer legend
        painter.setFont(chart_font(10))
        painter.setPen(_chart_muted(theme))
        painter.drawText(
            QRectF(plot.left(), plot.bottom() + 12.0, plot.width(), 20.0),
            Qt.AlignLeft | Qt.AlignVCenter,
            "Verde: preserva/cresce capital (≥85%) · Azul: sustentável (40–84%) · Âmbar: atenção (<40%) · Vermelho: esgotamento",
        )

        # Hover tooltip
        if self.hover_cell is not None and self.hover_cell in self.grid_cells:
            cell = self.grid_cells[self.hover_cell]
            rect = self._cell_rects[self.hover_cell]
            status = "✅ Sobreviveu" if cell["survived"] else "⚠️ Capital esgotado"
            draw_chart_tooltip(
                painter,
                rect.center(),
                f"SWR {cell['swr']:.1f}% · Ano {cell['year']}".replace(".", ","),
                [
                    ("Estado", status, _chart_positive(theme) if cell["survived"] else _chart_negative(theme)),
                    ("Saldo nominal", eur(cell["ending_capital"], theme.privacy), None),
                    ("% do capital inicial", "•••%" if theme.privacy else f"{cell['ratio_pct']:.0f}%", None),
                    ("Levantamento anual", eur(cell["withdrawal"], theme.privacy), None),
                    ("Guardrails acionados", "•••" if theme.privacy else f"{cell['triggers']}x", None),
                ],
                self.rect(),
                theme=theme,
                accent_color=_chart_accent(theme),
            )


class CrisisBacktestChart(StableChart):
    """Comparative monthly wealth trajectory of 4 investment timing strategies across a crisis."""

    _STRATEGY_STYLES: tuple[tuple[str, str, Qt.PenStyle], ...] = (
        ("1. Tudo no início", "#EF4444", Qt.DashLine),
        ("2. Aos poucos, em 24 meses", "#F59E0B", Qt.DotLine),
        ("3. Mais quando cai", "#0A84FF", Qt.SolidLine),
        ("4. Reserva para as quedas", "#10B981", Qt.SolidLine),
    )

    def __init__(
        self,
        theme_provider: Callable[[], Theme],
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(theme_provider, parent)
        self.payload: dict[str, Any] = {}
        self.series: dict[str, list[float]] = {}
        self.prices: list[float] = []
        self.results_by_name: dict[str, Any] = {}
        self.hover_month: Optional[int] = None
        self.setMinimumHeight(340)
        self.setMouseTracking(True)
        self.setAccessibleName("Comparação de estratégias de investimento em crises históricas")

    def set_data(self, backtest_payload: dict[str, Any]) -> None:
        self.payload = dict(backtest_payload or {})
        self.series = {
            str(k): [max(0.0, safe_float(v)) for v in (vals or [])]
            for k, vals in (self.payload.get("series") or {}).items()
        }
        self.prices = [safe_float(p, 100.0) for p in (self.payload.get("prices") or [])]
        self.results_by_name = {
            str(getattr(r, "strategy_name", "")): r
            for r in (self.payload.get("results") or [])
        }
        self.hover_month = None
        scenario = self.payload.get("scenario")
        name = getattr(scenario, "name", "Crise")
        self.setAccessibleDescription(
            f"Backtest comparativo de 4 estratégias no cenário {name} ao longo de {max(0, len(self.prices) - 1)} meses."
        )
        self.invalidate_cache()

    def _plot_rect(self) -> QRectF:
        return QRectF(
            74.0,
            52.0,
            max(120.0, self.width() - 98.0),
            max(110.0, self.height() - 102.0),
        )

    def mouseMoveEvent(self, event):  # type: ignore[override]
        n = len(self.prices)
        if n <= 1:
            super().mouseMoveEvent(event)
            return
        plot = self._plot_rect()
        if plot.contains(event.position()):
            ratio = (event.position().x() - plot.left()) / max(1.0, plot.width())
            self.hover_month = max(0, min(n - 1, int(round(ratio * (n - 1)))))
        else:
            self.hover_month = None
        self.invalidate_cache()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):  # type: ignore[override]
        self.hover_month = None
        self.invalidate_cache()
        super().leaveEvent(event)

    def render_chart(self, painter: QPainter) -> None:
        theme = self.theme_provider()
        draw_chart_surface(painter, self.rect(), theme=theme, radius=12.0)
        n = len(self.prices)
        if n < 2 or not self.series:
            self.draw_empty(painter, "Seleciona uma crise para executar o backtest comparativo")
            return

        plot = self._plot_rect()
        all_vals = [v for vals in self.series.values() for v in vals]
        low_raw = min(all_vals, default=0.0)
        high_raw = max(all_vals, default=1.0)
        span_raw = max(1.0, high_raw - low_raw)
        low = max(0.0, low_raw - span_raw * 0.08)
        high = max(low + 1.0, high_raw + span_raw * 0.14)
        span = max(1.0, high - low)

        def pt(month_idx: int, value: float) -> QPointF:
            x = plot.left() + plot.width() * month_idx / max(1, n - 1)
            y = plot.bottom() - plot.height() * (value - low) / span
            return QPointF(x, y)

        # Subtle crash-trough shaded zone (from month 0 to trough_month)
        scenario = self.payload.get("scenario")
        trough = int(getattr(scenario, "trough_month", 0) or 0)
        if 0 < trough < n:
            trough_x = pt(trough, low).x()
            crash_band = QRectF(plot.left(), plot.top(), max(2.0, trough_x - plot.left()), plot.height())
            band_col = QColor(_chart_negative(theme))
            band_col.setAlpha(18 if theme.dark else 14)
            painter.setPen(Qt.NoPen)
            painter.setBrush(band_col)
            painter.drawRect(crash_band)
            painter.setFont(chart_font(9, bold=True))
            painter.setPen(_chart_negative(theme))
            drop_pct = safe_float(getattr(scenario, "peak_to_trough_drop", 0.0)) * 100.0
            painter.drawText(
                QRectF(plot.left() + 6.0, plot.top() + 4.0, max(120.0, crash_band.width() - 8.0), 16.0),
                Qt.AlignLeft | Qt.AlignVCenter,
                f"Queda até fundo M{trough} ({drop_pct:.1f}%)".replace(".", ","),
            )

        # Grid + Y-axis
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

        # Strategy curves
        pts_map: dict[str, list[QPointF]] = {}
        for name, hex_col, style in self._STRATEGY_STYLES:
            vals = self.series.get(name)
            if not vals:
                continue
            pts = [pt(i, v) for i, v in enumerate(vals[:n])]
            pts_map[name] = pts
            col = QColor(hex_col)
            path = build_smooth_bezier_path(pts, clamp_monotone=True)
            if name == "4. Reserva para as quedas":
                draw_area_gradient(
                    painter, path, pts[0], pts[-1], plot.bottom(), col,
                    top_alpha=42, mid_alpha=12, bottom_alpha=0,
                )
            painter.setPen(QPen(col, 2.7 if name == "4. Reserva para as quedas" else 2.0, style, Qt.RoundCap, Qt.RoundJoin))
            painter.setBrush(Qt.NoBrush)
            painter.drawPath(path)

        # Header legend
        painter.setFont(chart_font(10, bold=True))
        fm = QFontMetrics(painter.font())
        lx = plot.left()
        ly = 10.0
        for name, hex_col, style in self._STRATEGY_STYLES:
            if name not in pts_map:
                continue
            item_w = 20.0 + fm.horizontalAdvance(name) + 12.0
            if lx + item_w > plot.right() and lx > plot.left():
                lx = plot.left()
                ly += 18.0
            painter.setPen(QPen(QColor(hex_col), 2.2, style))
            painter.drawLine(QPointF(lx, ly + 8.0), QPointF(lx + 14.0, ly + 8.0))
            painter.setPen(_chart_text(theme))
            painter.drawText(
                QRectF(lx + 18.0, ly, fm.horizontalAdvance(name) + 4.0, 17.0),
                Qt.AlignVCenter,
                name,
            )
            lx += item_w

        # X-axis months
        painter.setFont(chart_font(10))
        step = max(1, (n - 1) // 6)
        for m in range(n):
            if m == 0 or m == n - 1 or m % step == 0:
                x = pt(m, low).x()
                painter.setPen(_chart_muted(theme))
                painter.drawText(
                    QRectF(x - 24.0, plot.bottom() + 8.0, 48.0, 18.0),
                    Qt.AlignHCenter | Qt.AlignTop,
                    f"M{m}",
                )

        # Hover crosshair & tooltip
        if self.hover_month is not None and 0 <= self.hover_month < n:
            m = self.hover_month
            anchor_list = pts_map.get("4. Reserva para as quedas") or next(iter(pts_map.values()))
            anchor = anchor_list[m]
            draw_crosshair_and_halo(painter, anchor, plot, _chart_positive(theme), theme=theme)
            mkt_price = self.prices[m]
            peak_so_far = max(self.prices[: m + 1]) if self.prices else 100.0
            mkt_dd = (mkt_price - peak_so_far) / peak_so_far * 100.0 if peak_so_far > 0 else 0.0
            tip_rows: list[tuple[str, str, QColor | None]] = [
                ("Índice Mercado", f"{mkt_price:.1f} ({mkt_dd:.1f}%)".replace(".", ","), _chart_muted(theme)),
            ]
            for name, hex_col, _style in self._STRATEGY_STYLES:
                vals = self.series.get(name)
                if vals and m < len(vals):
                    tip_rows.append((name, eur(vals[m], theme.privacy), QColor(hex_col)))
            draw_chart_tooltip(
                painter,
                anchor,
                f"Mês {m}",
                tip_rows,
                self.rect(),
                theme=theme,
                accent_color=_chart_positive(theme),
            )


class CompoundInterestChart(StableChart):
    """Year-by-year compounding chart: Invested Capital vs Nominal vs Net (post-IRS) vs Real."""

    def __init__(
        self,
        theme_provider: Callable[[], Theme],
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(theme_provider, parent)
        self.rows: list[dict[str, float]] = []
        self.apply_irs: bool = True
        self.hover_index: Optional[int] = None
        self.setMinimumHeight(290)
        self.setMouseTracking(True)
        self.setAccessibleName("Curva de crescimento de juros compostos")

    def set_data(self, rows: list[dict[str, float]], *, apply_irs: bool = True) -> None:
        self.rows = [dict(r) for r in (rows or [])]
        self.apply_irs = bool(apply_irs)
        self.hover_index = None
        self.invalidate_cache()

    def _plot_rect(self) -> QRectF:
        return QRectF(
            74.0,
            46.0,
            max(120.0, self.width() - 98.0),
            max(110.0, self.height() - 96.0),
        )

    def mouseMoveEvent(self, event):  # type: ignore[override]
        if len(self.rows) < 2:
            super().mouseMoveEvent(event)
            return
        plot = self._plot_rect()
        if plot.contains(event.position()):
            ratio = (event.position().x() - plot.left()) / max(1.0, plot.width())
            self.hover_index = max(0, min(len(self.rows) - 1, int(round(ratio * (len(self.rows) - 1)))))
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
        n = len(self.rows)
        if n < 2:
            self.draw_empty(painter, "Define os parâmetros para visualizar o efeito dos juros compostos")
            return

        plot = self._plot_rect()
        high = max(
            1.0,
            *(
                max(
                    safe_float(r.get("nominal")),
                    safe_float(r.get("net_after_tax")),
                    safe_float(r.get("real_after_tax")),
                    safe_float(r.get("invested")),
                )
                for r in self.rows
            ),
        ) * 1.12

        def pt(index: int, value: float) -> QPointF:
            x = plot.left() + plot.width() * index / max(1, n - 1)
            y = plot.bottom() - plot.height() * max(0.0, value) / high
            return QPointF(x, y)

        painter.setFont(chart_font(10))
        for step in range(5):
            y = plot.top() + plot.height() * step / 4.0
            val = high * (1.0 - step / 4.0)
            painter.setPen(QPen(_chart_grid(theme), 1.0))
            painter.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
            painter.setPen(_chart_muted(theme))
            painter.drawText(
                QRectF(4.0, y - 9.0, 64.0, 18.0),
                Qt.AlignRight | Qt.AlignVCenter,
                format_compact_eur(val, theme.privacy),
            )

        pts_inv = [pt(i, safe_float(r.get("invested"))) for i, r in enumerate(self.rows)]
        pts_nom = [pt(i, safe_float(r.get("nominal"))) for i, r in enumerate(self.rows)]
        pts_net = [pt(i, safe_float(r.get("net_after_tax"))) for i, r in enumerate(self.rows)]
        pts_real = [pt(i, safe_float(r.get("real_after_tax"))) for i, r in enumerate(self.rows)]

        inv_col = _chart_muted(theme)
        nom_col = _chart_accent(theme)
        net_col = _chart_positive(theme)
        real_col = QColor("#F59E0B")

        # Invested base area
        inv_path = build_smooth_bezier_path(pts_inv, clamp_monotone=True)
        draw_area_gradient(
            painter, inv_path, pts_inv[0], pts_inv[-1], plot.bottom(), inv_col,
            top_alpha=46, mid_alpha=20, bottom_alpha=5,
        )

        # Nominal / Net area
        top_pts = pts_net if self.apply_irs else pts_nom
        top_col = net_col if self.apply_irs else nom_col
        top_path = build_smooth_bezier_path(top_pts, clamp_monotone=True)
        draw_area_gradient(
            painter, top_path, top_pts[0], top_pts[-1], plot.bottom(), top_col,
            top_alpha=52, mid_alpha=18, bottom_alpha=0,
        )

        # Curves
        painter.setPen(QPen(inv_col, 1.8, Qt.DotLine))
        painter.setBrush(Qt.NoBrush)
        painter.drawPath(inv_path)

        if self.apply_irs:
            painter.setPen(QPen(nom_col, 1.8, Qt.DashLine))
            painter.drawPath(build_smooth_bezier_path(pts_nom, clamp_monotone=True))

        painter.setPen(QPen(top_col, 2.7, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.drawPath(top_path)

        painter.setPen(QPen(real_col, 2.1, Qt.DashLine))
        painter.drawPath(build_smooth_bezier_path(pts_real, clamp_monotone=True))

        # Legend
        painter.setFont(chart_font(10, bold=True))
        fm = QFontMetrics(painter.font())
        legend_items = [
            ("Líquido (pós-IRS 28%)" if self.apply_irs else "Nominal acumulado", top_col, Qt.SolidLine),
            ("Poder de compra real", real_col, Qt.DashLine),
            ("Total investido", inv_col, Qt.DotLine),
        ]
        if self.apply_irs:
            legend_items.insert(1, ("Bruto nominal", nom_col, Qt.DashLine))
        lx = plot.left()
        for label, col, style in legend_items:
            if lx > plot.right() - 70.0:
                break
            painter.setPen(QPen(col, 2.2, style))
            painter.drawLine(QPointF(lx, 18.0), QPointF(lx + 14.0, 18.0))
            painter.setPen(_chart_text(theme))
            w = fm.horizontalAdvance(label) + 4
            painter.drawText(QRectF(lx + 18.0, 9.0, w, 18.0), Qt.AlignVCenter, label)
            lx += 18.0 + w + 12.0

        # X-axis labels
        painter.setFont(chart_font(10))
        step = max(1, (n - 1) // 6)
        for i, row in enumerate(self.rows):
            if i == 0 or i == n - 1 or i % step == 0:
                x = pt(i, 0.0).x()
                painter.setPen(_chart_muted(theme))
                painter.drawText(
                    QRectF(x - 24.0, plot.bottom() + 8.0, 48.0, 18.0),
                    Qt.AlignHCenter | Qt.AlignTop,
                    f"{int(row.get('year', i))}a",
                )

        if self.hover_index is not None and 0 <= self.hover_index < n:
            idx = self.hover_index
            row = self.rows[idx]
            anchor = top_pts[idx]
            draw_crosshair_and_halo(painter, anchor, plot, top_col, theme=theme)
            tip_rows: list[tuple[str, str, QColor | None]] = [
                ("Bruto nominal", eur(row.get("nominal", 0.0), theme.privacy), nom_col),
            ]
            if self.apply_irs:
                tip_rows.append(("Líquido pós-IRS", eur(row.get("net_after_tax", 0.0), theme.privacy), net_col))
            tip_rows.extend(
                [
                    ("Poder de compra real", eur(row.get("real_after_tax", 0.0), theme.privacy), real_col),
                    ("Total investido", eur(row.get("invested", 0.0), theme.privacy), inv_col),
                ]
            )
            draw_chart_tooltip(
                painter,
                anchor,
                f"Ano {int(row.get('year', idx))}",
                tip_rows,
                self.rect(),
                theme=theme,
                accent_color=top_col,
            )


__all__ = [
    "CompoundInterestChart",
    "CrisisBacktestChart",
    "FireTrajectoryChart",
    "SwrSensitivityHeatmapChart",
]

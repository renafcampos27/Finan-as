"""Native QPainter 2.0 charts for the Portuguese Fiscal Center and Debt Payoff Optimizer."""

from __future__ import annotations

from dataclasses import asdict, is_dataclass
from typing import Any, Callable, Optional

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QFontMetrics,
    QLinearGradient,
    QPainter,
    QPen,
)
from PySide6.QtWidgets import QWidget

from ui.components.charts.base import StableChart
from ui.components.charts.utils import (
    _chart_accent,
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


def _to_dict(item: Any) -> dict[str, Any]:
    if isinstance(item, dict):
        return dict(item)
    if is_dataclass(item) and not isinstance(item, type):
        return asdict(item)
    return {
        key: getattr(item, key)
        for key in dir(item)
        if not key.startswith("_") and not callable(getattr(item, key))
    }


class EfaturaProgressChart(StableChart):
    """Horizontal rounded progress bars for Portuguese e-Fatura 2025/2026 IRS buckets."""

    def __init__(
        self,
        theme_provider: Callable[[], Theme],
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(theme_provider, parent)
        self.buckets: list[dict[str, Any]] = []
        self.meta: dict[str, Any] = {}
        self.hover_index: Optional[int] = None
        self._row_rects: list[QRectF] = []
        self.setMinimumHeight(310)
        self.setMouseTracking(True)
        self.setAccessibleName("Progresso das deduções e-Fatura à coleta de IRS")
        self.set_detail_field_types(
            {
                "spent_eur": "money",
                "deduction_eur": "money",
                "cap_eur": "money",
                "remaining_deduction_eur": "money",
                "spend_needed_for_cap_eur": "money",
            }
        )

    def set_data(self, summary: dict[str, Any]) -> None:
        payload = dict(summary or {})
        raw_buckets = list(payload.get("buckets") or [])
        cleaned: list[dict[str, Any]] = []
        for item in raw_buckets:
            d = _to_dict(item)
            cap = max(0.0, safe_float(d.get("cap_eur")))
            ded = max(0.0, safe_float(d.get("deduction_eur")))
            prog = min(100.0, max(0.0, safe_float(d.get("progress_pct"))))
            if prog == 0.0 and cap > 0.0 and ded > 0.0:
                prog = min(100.0, round(ded / cap * 100.0, 1))
            cleaned.append(
                {
                    "key": str(d.get("key") or ""),
                    "label": str(d.get("label") or "Dedução"),
                    "legal_ref": str(d.get("legal_ref") or ""),
                    "rate_pct": safe_float(d.get("rate_pct")),
                    "cap_eur": cap,
                    "spent_eur": max(0.0, safe_float(d.get("spent_eur"))),
                    "deduction_eur": ded,
                    "progress_pct": prog,
                    "remaining_deduction_eur": max(
                        0.0, safe_float(d.get("remaining_deduction_eur"), max(0.0, cap - ded))
                    ),
                    "spend_needed_for_cap_eur": max(
                        0.0, safe_float(d.get("spend_needed_for_cap_eur"))
                    ),
                    "subject_to_global_cap": bool(d.get("subject_to_global_cap", True)),
                }
            )
        self.buckets = cleaned
        self.meta = {
            "fiscal_year": int(payload.get("fiscal_year") or 2026),
            "total_deduction_effective_eur": safe_float(
                payload.get("total_deduction_effective_eur")
            ),
            "global_cap_eur": payload.get("global_cap_eur"),
            "remaining_headroom_eur": safe_float(payload.get("remaining_headroom_eur")),
        }
        self.hover_index = None
        theme = self.theme_provider()
        if self.buckets:
            self.setAccessibleDescription(
                f"Dedução e-Fatura estimada em {self.meta['fiscal_year']}: "
                f"{eur(self.meta['total_deduction_effective_eur'], theme.privacy)} "
                f"em {len(self.buckets)} categorias legais."
            )
        else:
            self.setAccessibleDescription("Sem deduções e-Fatura calculadas.")
        self.invalidate_cache()

    def _current_detail_item(self) -> dict[str, Any] | None:
        if not self.buckets:
            return None
        idx = self.hover_index if self.hover_index is not None else 0
        return dict(self.buckets[max(0, min(len(self.buckets) - 1, idx))])

    def _plot_rect(self) -> QRectF:
        return QRectF(
            18.0,
            40.0,
            max(160.0, self.width() - 36.0),
            max(120.0, self.height() - 94.0),  # bottom margin >= 54px invariant
        )

    def mouseMoveEvent(self, event):  # type: ignore[override]
        pos = event.position()
        hit: Optional[int] = None
        for idx, rect in enumerate(self._row_rects):
            if rect.contains(pos):
                hit = idx
                break
        if hit != self.hover_index:
            self.hover_index = hit
            self.invalidate_cache()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):  # type: ignore[override]
        if self.hover_index is not None:
            self.hover_index = None
            self.invalidate_cache()
        super().leaveEvent(event)

    def render_chart(self, painter: QPainter) -> None:
        theme = self.theme_provider()
        draw_chart_surface(painter, self.rect(), theme=theme, radius=12.0)
        self._row_rects = []
        if not self.buckets:
            self.draw_empty(
                painter,
                "Sem despesas classificáveis para estimar deduções e-Fatura neste ano",
            )
            return

        plot = self._plot_rect()
        text_col = _chart_text(theme)
        muted_col = _chart_muted(theme)
        pos_col = _chart_positive(theme)
        accent_col = _chart_accent(theme)
        sec_col = _chart_secondary(theme)
        warn_col = QColor("#F59E0B" if theme.dark else "#D97706")
        grid_col = _chart_grid(theme)

        # Header strip (leaving 38px clearance for StableChart's '⋯' action button)
        year = self.meta.get("fiscal_year", 2026)
        painter.setFont(chart_font(10, bold=True))
        painter.setPen(text_col)
        painter.drawText(
            QRectF(plot.left(), 10.0, max(120.0, plot.width() - 210.0), 22.0),
            Qt.AlignVCenter | Qt.AlignLeft,
            f"Deduções e-Fatura {year} · Progresso face aos tetos legais",
        )

        tot_eff = safe_float(self.meta.get("total_deduction_effective_eur"))
        pill_text = f"Total efetivo: {eur(tot_eff, theme.privacy)}"
        fm = QFontMetrics(painter.font())
        pill_w = min(200.0, fm.horizontalAdvance(pill_text) + 22.0)
        pill_right = plot.right() - 38.0
        if pill_right - pill_w > plot.left() + 180.0:
            pill_rect = QRectF(pill_right - pill_w, 9.0, pill_w, 22.0)
            p_fill = QColor(pos_col)
            p_fill.setAlpha(34)
            painter.setPen(QPen(pos_col, 1.0))
            painter.setBrush(p_fill)
            painter.drawRoundedRect(pill_rect, 11.0, 11.0)
            painter.setPen(pos_col)
            painter.drawText(pill_rect, Qt.AlignCenter, pill_text)

        n = len(self.buckets)
        row_h = plot.height() / max(1, n)
        label_w = min(215.0, max(135.0, plot.width() * 0.30))
        value_w = min(155.0, max(110.0, plot.width() * 0.22))
        bar_left = plot.left() + label_w + 10.0
        bar_w = max(80.0, plot.right() - value_w - 10.0 - bar_left)

        for idx, bucket in enumerate(self.buckets):
            y0 = plot.top() + idx * row_h
            row_rect = QRectF(plot.left(), y0 + 2.0, plot.width(), max(22.0, row_h - 4.0))
            self._row_rects.append(row_rect)

            if self.hover_index == idx:
                hl = QColor(accent_col)
                hl.setAlpha(28 if theme.dark else 18)
                painter.setPen(Qt.NoPen)
                painter.setBrush(hl)
                painter.drawRoundedRect(row_rect, 8.0, 8.0)

            # Category label + legal ref
            painter.setFont(chart_font(10, bold=True))
            painter.setPen(text_col)
            lbl_fm = QFontMetrics(painter.font())
            elided_lbl = lbl_fm.elidedText(bucket["label"], Qt.ElideRight, int(label_w))
            painter.drawText(
                QRectF(plot.left() + 6.0, y0 + 2.0, label_w - 6.0, row_h * 0.54),
                Qt.AlignVCenter | Qt.AlignLeft,
                elided_lbl,
            )
            painter.setFont(chart_font(8.5))
            painter.setPen(muted_col)
            sub_txt = f"{bucket['legal_ref']} · {bucket['rate_pct']:.1f}%".replace(".", ",")
            painter.drawText(
                QRectF(plot.left() + 6.0, y0 + row_h * 0.48, label_w - 6.0, row_h * 0.46),
                Qt.AlignVCenter | Qt.AlignLeft,
                sub_txt,
            )

            # Rounded bar track
            bar_h = min(16.0, max(10.0, row_h * 0.38))
            bar_y = y0 + (row_h - bar_h) * 0.5
            track_rect = QRectF(bar_left, bar_y, bar_w, bar_h)
            track_bg = QColor("#1F2937" if theme.dark else "#E2E8F0")
            track_bg.setAlpha(185 if theme.dark else 210)
            painter.setPen(Qt.NoPen)
            painter.setBrush(track_bg)
            painter.drawRoundedRect(track_rect, bar_h * 0.5, bar_h * 0.5)

            # Bar fill
            ratio = max(0.0, min(1.0, bucket["progress_pct"] / 100.0))
            if bucket["progress_pct"] >= 99.5:
                c_start, c_end = pos_col, QColor("#10B981")
            elif bucket["key"] == "ppr":
                c_start, c_end = sec_col, accent_col
            elif bucket["progress_pct"] >= 40.0:
                c_start, c_end = accent_col, QColor("#06B6D4")
            else:
                c_start, c_end = warn_col, QColor("#F97316")

            if ratio > 0.0:
                fill_w = max(bar_h, bar_w * ratio)
                fill_rect = QRectF(bar_left, bar_y, min(bar_w, fill_w), bar_h)
                grad = QLinearGradient(fill_rect.left(), 0, fill_rect.right(), 0)
                grad.setColorAt(0.0, c_start)
                grad.setColorAt(1.0, c_end)
                painter.setBrush(grad)
                painter.drawRoundedRect(fill_rect, bar_h * 0.5, bar_h * 0.5)

            # Cap marker at 100%
            painter.setPen(QPen(grid_col, 1.2, Qt.DashLine))
            painter.drawLine(
                QPointF(bar_left + bar_w, bar_y - 3.0),
                QPointF(bar_left + bar_w, bar_y + bar_h + 3.0),
            )

            # Right numeric readout
            right_x = bar_left + bar_w + 10.0
            painter.setFont(chart_font(9.5, bold=True))
            painter.setPen(pos_col if bucket["progress_pct"] >= 99.5 else text_col)
            ded_str = (
                "••• €"
                if theme.privacy
                else f"{format_compact_eur(bucket['deduction_eur'], False)} / {format_compact_eur(bucket['cap_eur'], False)}"
            )
            painter.drawText(
                QRectF(right_x, y0 + 2.0, value_w - 6.0, row_h * 0.54),
                Qt.AlignVCenter | Qt.AlignRight,
                ded_str,
            )
            painter.setFont(chart_font(8.5))
            painter.setPen(pos_col if bucket["progress_pct"] >= 99.5 else muted_col)
            pct_str = "•••%" if theme.privacy else f"{bucket['progress_pct']:.0f}% do teto"
            painter.drawText(
                QRectF(right_x, y0 + row_h * 0.48, value_w - 6.0, row_h * 0.46),
                Qt.AlignVCenter | Qt.AlignRight,
                pct_str,
            )

        # Bottom summary strip (inside >= 54px bottom margin)
        footer_y = plot.bottom() + 14.0
        painter.setPen(QPen(grid_col, 1.0))
        painter.drawLine(QPointF(plot.left(), plot.bottom() + 6.0), QPointF(plot.right(), plot.bottom() + 6.0))
        global_cap = self.meta.get("global_cap_eur")
        cap_txt = (
            "Ilimitado (1.º escalão)"
            if global_cap is None
            else eur(safe_float(global_cap), theme.privacy)
        )
        headroom = safe_float(self.meta.get("remaining_headroom_eur"))
        painter.setFont(chart_font(9.0))
        painter.setPen(muted_col)
        painter.drawText(
            QRectF(plot.left(), footer_y, plot.width(), 24.0),
            Qt.AlignVCenter | Qt.AlignLeft,
            f"Teto global Art. 78.º n.º 7 (excl. DGF): {cap_txt}  ·  Margem ainda aproveitável: {eur(headroom, theme.privacy)}",
        )

        # Interactive hover tooltip
        if self.hover_index is not None and 0 <= self.hover_index < len(self.buckets):
            b = self.buckets[self.hover_index]
            r = self._row_rects[self.hover_index]
            anchor = QPointF(bar_left + bar_w * min(0.85, max(0.15, b["progress_pct"] / 100.0)), r.center().y())
            tip_rows: list[tuple[str, str, QColor | None]] = [
                ("Despesa elegível", eur(b["spent_eur"], theme.privacy), text_col),
                ("Dedução estimada", eur(b["deduction_eur"], theme.privacy), pos_col),
                ("Teto legal", eur(b["cap_eur"], theme.privacy), accent_col),
            ]
            if b["remaining_deduction_eur"] > 0.01:
                tip_rows.append(
                    (
                        "Falta deduzir",
                        eur(b["remaining_deduction_eur"], theme.privacy),
                        warn_col,
                    )
                )
                tip_rows.append(
                    (
                        "Despesa p/ maximizar",
                        eur(b["spend_needed_for_cap_eur"], theme.privacy),
                        muted_col,
                    )
                )
            else:
                tip_rows.append(("Estado", "Teto legal atingido (100%)", pos_col))
            draw_chart_tooltip(
                painter,
                anchor,
                f"{b['label']} ({b['legal_ref']})",
                tip_rows,
                self.rect(),
                theme=theme,
                accent_color=accent_col,
            )


class DebtPayoffChart(StableChart):
    """Multi-curve debt balance trajectory comparing Avalanche vs. Snowball vs. Minimum-Only."""

    def __init__(
        self,
        theme_provider: Callable[[], Theme],
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(theme_provider, parent)
        self.avalanche_series: list[float] = []
        self.snowball_series: list[float] = []
        self.baseline_series: list[float] = []
        self.meta: dict[str, Any] = {}
        self.hover_index: Optional[int] = None
        self.setMinimumHeight(290)
        self.setMouseTracking(True)
        self.setAccessibleName("Trajetória de amortização de dívidas: Avalanche vs. Bola de Neve")
        self.set_detail_field_types(
            {
                "avalanche_balance": "money",
                "snowball_balance": "money",
                "baseline_balance": "money",
            }
        )

    def set_data(self, comparison: dict[str, Any]) -> None:
        payload = dict(comparison or {})
        av = _to_dict(payload.get("avalanche") or {})
        sn = _to_dict(payload.get("snowball") or {})
        bl = _to_dict(payload.get("baseline") or {})

        self.avalanche_series = [max(0.0, safe_float(v)) for v in (av.get("monthly_balances") or [])]
        self.snowball_series = [max(0.0, safe_float(v)) for v in (sn.get("monthly_balances") or [])]
        self.baseline_series = [max(0.0, safe_float(v)) for v in (bl.get("monthly_balances") or [])]
        if payload.get("baseline_pays_off") is False:
            # That debt only grows. Drawn to the end it would flatten the plan.
            horizon = max(len(self.avalanche_series), len(self.snowball_series))
            self.baseline_series = self.baseline_series[:horizon]
        self.meta = {
            "avalanche_months": int(av.get("months_to_free") or 0),
            "snowball_months": int(sn.get("months_to_free") or 0),
            "baseline_months": int(bl.get("months_to_free") or 0),
            "interest_saved_vs_baseline": safe_float(payload.get("interest_saved_vs_baseline")),
            "savings_known": payload.get("interest_saved_vs_baseline") is not None,
            "plan_pays_off": bool(payload.get("plan_pays_off", True)),
            "interest_saved_vs_snowball": safe_float(payload.get("interest_saved_vs_snowball")),
            "months_saved_vs_baseline": int(payload.get("months_saved_vs_baseline") or 0),
        }
        self.hover_index = None
        theme = self.theme_provider()
        if self.avalanche_series and self.avalanche_series[0] > 0.0:
            if not self.meta["plan_pays_off"]:
                description = "Com estes pagamentos, a dívida nunca fica liquidada."
            elif self.meta["savings_known"]:
                description = (
                    f"Avalanche liquida em {self.meta['avalanche_months']} meses, "
                    f"poupando {eur(self.meta['interest_saved_vs_baseline'], theme.privacy)} em juros face ao mínimo."
                )
            else:
                description = (
                    f"Avalanche liquida em {self.meta['avalanche_months']} meses. "
                    "Só com o pagamento mínimo, a dívida nunca acaba."
                )
            self.setAccessibleDescription(description)
        else:
            self.setAccessibleDescription("Sem passivos ativos para simular amortização.")
        self.invalidate_cache()

    def _horizon(self) -> int:
        return max(
            len(self.avalanche_series),
            len(self.snowball_series),
            len(self.baseline_series),
        )

    def _series_at(self, series: list[float], idx: int) -> float:
        if not series:
            return 0.0
        if idx < len(series):
            return series[idx]
        return 0.0

    def _current_detail_item(self) -> dict[str, Any] | None:
        horizon = self._horizon()
        if horizon <= 0:
            return None
        idx = self.hover_index if self.hover_index is not None else min(horizon - 1, self.meta.get("avalanche_months", 0))
        idx = max(0, min(horizon - 1, idx))
        return {
            "month": idx,
            "avalanche_balance": self._series_at(self.avalanche_series, idx),
            "snowball_balance": self._series_at(self.snowball_series, idx),
            "baseline_balance": self._series_at(self.baseline_series, idx),
        }

    def _plot_rect(self) -> QRectF:
        return QRectF(
            76.0,
            46.0,
            max(140.0, self.width() - 100.0),
            max(110.0, self.height() - 100.0),  # bottom margin = 54px (>= 48px invariant)
        )

    def mouseMoveEvent(self, event):  # type: ignore[override]
        horizon = self._horizon()
        if horizon < 2:
            super().mouseMoveEvent(event)
            return
        plot = self._plot_rect()
        if plot.contains(event.position()):
            ratio = (event.position().x() - plot.left()) / max(1.0, plot.width())
            idx = max(0, min(horizon - 1, int(round(ratio * (horizon - 1)))))
            if idx != self.hover_index:
                self.hover_index = idx
                self.invalidate_cache()
        elif self.hover_index is not None:
            self.hover_index = None
            self.invalidate_cache()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):  # type: ignore[override]
        if self.hover_index is not None:
            self.hover_index = None
            self.invalidate_cache()
        super().leaveEvent(event)

    def render_chart(self, painter: QPainter) -> None:
        theme = self.theme_provider()
        draw_chart_surface(painter, self.rect(), theme=theme, radius=12.0)
        horizon = self._horizon()
        max_val = max(
            max(self.avalanche_series, default=0.0),
            max(self.snowball_series, default=0.0),
            max(self.baseline_series, default=0.0),
        )
        if horizon < 2 or max_val <= 0.0:
            self.draw_empty(
                painter,
                "Regista dívidas com taxa de juro para comparar Avalanche vs. Bola de Neve",
            )
            return

        plot = self._plot_rect()
        grid_col = _chart_grid(theme)
        muted_col = _chart_muted(theme)
        text_col = _chart_text(theme)
        av_col = _chart_positive(theme)
        sn_col = QColor("#F59E0B" if theme.dark else "#D97706")
        bl_col = _chart_negative(theme)

        # Downsample display points cleanly for very long horizons (>180 months)
        step = max(1, (horizon - 1) // 90)
        sample_indices = list(range(0, horizon, step))
        if sample_indices[-1] != horizon - 1:
            sample_indices.append(horizon - 1)

        def pt(month_idx: int, val: float) -> QPointF:
            x = plot.left() + (month_idx / max(1, horizon - 1)) * plot.width()
            y = plot.bottom() - (max(0.0, val) / max(1.0, max_val * 1.05)) * plot.height()
            return QPointF(x, y)

        # Horizontal grid & Y labels
        painter.setFont(chart_font(9.0))
        for k in range(5):
            frac = k / 4.0
            y = plot.bottom() - frac * plot.height()
            val = frac * max_val * 1.05
            painter.setPen(QPen(grid_col, 1.0, Qt.DashLine if k > 0 else Qt.SolidLine))
            painter.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
            painter.setPen(muted_col)
            painter.drawText(
                QRectF(6.0, y - 9.0, plot.left() - 14.0, 18.0),
                Qt.AlignRight | Qt.AlignVCenter,
                format_compact_eur(val, theme.privacy),
            )

        # Curves
        pts_bl = [pt(i, self._series_at(self.baseline_series, i)) for i in sample_indices]
        pts_sn = [pt(i, self._series_at(self.snowball_series, i)) for i in sample_indices]
        pts_av = [pt(i, self._series_at(self.avalanche_series, i)) for i in sample_indices]

        # Baseline (dashed red/muted)
        if len(pts_bl) >= 2:
            painter.setPen(QPen(bl_col, 1.8, Qt.DashLine, Qt.RoundCap))
            painter.setBrush(Qt.NoBrush)
            painter.drawPath(build_smooth_bezier_path(pts_bl, clamp_monotone=True))

        # Snowball (solid amber)
        if len(pts_sn) >= 2:
            painter.setPen(QPen(sn_col, 2.2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            painter.setBrush(Qt.NoBrush)
            painter.drawPath(build_smooth_bezier_path(pts_sn, clamp_monotone=True))

        # Avalanche (bold emerald + translucent gradient fill)
        if len(pts_av) >= 2:
            av_path = build_smooth_bezier_path(pts_av, clamp_monotone=True)
            draw_area_gradient(
                painter,
                av_path,
                pts_av[0],
                pts_av[-1],
                plot.bottom(),
                av_col,
                top_alpha=68,
                mid_alpha=28,
                bottom_alpha=4,
            )
            painter.setPen(QPen(av_col, 2.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            painter.setBrush(Qt.NoBrush)
            painter.drawPath(av_path)

        # Legend header
        painter.setFont(chart_font(10.0, bold=True))
        fm = QFontMetrics(painter.font())
        lx = plot.left()
        for label, col in (
            ("Avalanche", av_col),
            ("Bola de Neve", sn_col),
            ("Só mínimos", bl_col),
        ):
            if lx > plot.right() - 80.0:
                break
            painter.setPen(Qt.NoPen)
            painter.setBrush(col)
            painter.drawEllipse(QRectF(lx, 15.0, 9.0, 9.0))
            painter.setPen(text_col)
            w = fm.horizontalAdvance(label) + 6
            painter.drawText(QRectF(lx + 13.0, 10.0, w, 20.0), Qt.AlignVCenter, label)
            lx += 13.0 + w + 14.0

        # Savings pill at top-right (38px clearance for '⋯' export button)
        saved_int = safe_float(self.meta.get("interest_saved_vs_baseline"))
        saved_m = int(self.meta.get("months_saved_vs_baseline") or 0)
        pill_text = (
            "Dívida sem fim"
            if not self.meta.get("plan_pays_off", True)
            else "Mínimo nunca acaba"
            if not self.meta.get("savings_known", True)
            else f"Poupa {format_compact_eur(saved_int, theme.privacy)} · −{saved_m}m"
            if saved_m > 0
            else f"Poupa {format_compact_eur(saved_int, theme.privacy)}"
        )
        pill_w = min(200.0, fm.horizontalAdvance(pill_text) + 22.0)
        pill_right = plot.right() - 38.0
        if pill_right - pill_w > lx:
            pill_rect = QRectF(pill_right - pill_w, 9.0, pill_w, 22.0)
            p_fill = QColor(av_col)
            p_fill.setAlpha(34)
            painter.setPen(QPen(av_col, 1.0))
            painter.setBrush(p_fill)
            painter.drawRoundedRect(pill_rect, 11.0, 11.0)
            painter.setPen(av_col)
            painter.drawText(pill_rect, Qt.AlignCenter, pill_text)

        # X axis labels (inside 54px bottom margin)
        painter.setFont(chart_font(9.0))
        painter.setPen(muted_col)
        tick_count = min(6, max(2, int(plot.width() // 115)))
        for t in range(tick_count):
            m_idx = int(round(t * (horizon - 1) / max(1, tick_count - 1)))
            x = plot.left() + (m_idx / max(1, horizon - 1)) * plot.width()
            if m_idx == 0:
                lbl = "Hoje"
            elif horizon > 36 and m_idx % 12 == 0:
                lbl = f"Ano {m_idx // 12}"
            else:
                lbl = f"Mês {m_idx}"
            painter.drawText(
                QRectF(x - 36.0, plot.bottom() + 10.0, 72.0, 20.0),
                Qt.AlignCenter,
                lbl,
            )

        # Hover crosshair & tooltip
        if self.hover_index is not None and 0 <= self.hover_index < horizon:
            m = self.hover_index
            av_v = self._series_at(self.avalanche_series, m)
            sn_v = self._series_at(self.snowball_series, m)
            bl_v = self._series_at(self.baseline_series, m)
            anchor = pt(m, av_v)
            draw_crosshair_and_halo(painter, anchor, plot, av_col, theme=theme)
            title = "Início (Mês 0)" if m == 0 else f"Mês {m} ({m / 12.0:.1f} anos)".replace(".", ",")
            tip_rows: list[tuple[str, str, QColor | None]] = [
                ("Avalanche", eur(av_v, theme.privacy), av_col),
                ("Bola de Neve", eur(sn_v, theme.privacy), sn_col),
                ("Só mínimos", eur(bl_v, theme.privacy), bl_col),
            ]
            if bl_v > av_v + 0.01:
                tip_rows.append(("Menos dívida vs. mínimo", eur(bl_v - av_v, theme.privacy), av_col))
            draw_chart_tooltip(
                painter,
                anchor,
                title,
                tip_rows,
                self.rect(),
                theme=theme,
                accent_color=av_col,
            )


__all__ = ["DebtPayoffChart", "EfaturaProgressChart"]

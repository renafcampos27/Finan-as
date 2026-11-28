"""Unit tests for ui/components/charts/presentation.py."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPointF, QRectF, QSizeF
from PySide6.QtGui import QFont, QImage, QPainter

from ui.components.charts.presentation import (
    chart_font,
    draw_ghost_axes,
    fit_tooltip_rect,
    format_axis_money,
    monotone_cubic_path,
    paint_hover_card,
)
from ui.core.theme import Theme


def test_format_axis_money_sub_thousand() -> None:
    assert format_axis_money(0.0) == "0 €"
    assert format_axis_money(-0.0) == "0 €"
    assert format_axis_money(-0.4) == "0 €"
    assert format_axis_money(-0.1) == "0 €"
    assert format_axis_money(-0.6) == "-1 €"
    assert format_axis_money(150.0) == "150 €"
    assert format_axis_money(999.4) == "999 €"
    assert format_axis_money(999.96) == "1000 €"
    assert format_axis_money(-75.0) == "-75 €"


def test_format_axis_money_thousands_k() -> None:
    assert format_axis_money(1000.0) == "1,0 k€"
    assert format_axis_money(1500.0) == "1,5 k€"
    assert format_axis_money(25400.0) == "25,4 k€"
    assert format_axis_money(-12300.0) == "-12,3 k€"
    assert format_axis_money(999_999.96) == "1,0 M€"


def test_format_axis_money_millions_m() -> None:
    assert format_axis_money(1_000_000.0) == "1,0 M€"
    assert format_axis_money(1_250_000.0) == "1,2 M€"
    assert format_axis_money(-2_500_000.0) == "-2,5 M€"


def test_format_axis_money_privacy_and_nonfinite() -> None:
    assert format_axis_money(54321.0, privacy=True) == "••••• €"
    assert format_axis_money(float("nan")) == "0 €"
    assert format_axis_money(float("inf")) == "0 €"


def test_chart_font_scales() -> None:
    axis_font = chart_font("axis")
    assert isinstance(axis_font, QFont)
    assert axis_font.pointSize() == 8

    title_font = chart_font("title")
    assert title_font.pointSize() == 11
    assert title_font.weight() == QFont.Weight.DemiBold


def test_fit_tooltip_rect_clamping() -> None:
    bounds = QRectF(0.0, 0.0, 500.0, 300.0)
    size = QSizeF(100.0, 50.0)

    # Near top-left: must not overflow top (flips below anchor) and must clamp left
    anchor_top_left = QPointF(10.0, 10.0)
    rect = fit_tooltip_rect(anchor_top_left, size, bounds)
    assert rect.left() >= bounds.left()
    assert rect.right() <= bounds.right()
    assert rect.top() >= bounds.top()
    assert rect.bottom() <= bounds.bottom()

    # Near bottom-right: must stay within bounds
    anchor_bottom_right = QPointF(495.0, 295.0)
    rect2 = fit_tooltip_rect(anchor_bottom_right, size, bounds)
    assert rect2.left() >= bounds.left()
    assert rect2.right() <= bounds.right()
    assert rect2.top() >= bounds.top()
    assert rect2.bottom() <= bounds.bottom()


def test_monotone_cubic_path() -> None:
    assert monotone_cubic_path([]).isEmpty()

    single = monotone_cubic_path([QPointF(10, 10)])
    assert single.elementCount() == 1

    line = monotone_cubic_path([QPointF(10, 10), QPointF(50, 50)])
    assert line.elementCount() == 2

    # Monotone series
    points = [QPointF(0, 10), QPointF(20, 30), QPointF(40, 30), QPointF(60, 50)]
    spline = monotone_cubic_path(points)
    assert spline.elementCount() > 2

    # Duplicate X coordinates (must not raise ZeroDivisionError)
    duplicate_x = [QPointF(10, 20), QPointF(10, 50), QPointF(20, 60)]
    spline_dup = monotone_cubic_path(duplicate_x)
    assert spline_dup.elementCount() > 2

    # Extreme spike
    spike = [QPointF(0, 0), QPointF(10, 1_000_000), QPointF(20, 0)]
    spline_spike = monotone_cubic_path(spike)
    assert spline_spike.elementCount() > 2

    # NaN / non-finite coordinates filtered safely
    with_nan = [QPointF(0, 0), QPointF(float("nan"), 10), QPointF(20, 20)]
    spline_nan = monotone_cubic_path(with_nan)
    assert spline_nan.elementCount() == 2


def test_paint_hover_card_and_ghost_axes() -> None:
    image = QImage(300, 200, QImage.Format_ARGB32_Premultiplied)
    image.fill(0)
    painter = QPainter(image)
    try:
        theme = Theme(dark=False)
        rect = QRectF(20, 20, 120, 60)
        paint_hover_card(painter, rect, theme, surface="opaque_light")
        draw_ghost_axes(painter, QRectF(0, 0, 300, 200), theme)
    finally:
        painter.end()


def test_fit_tooltip_rect_clamps_oversized_tooltip() -> None:
    bounds = QRectF(0.0, 0.0, 140.0, 80.0)
    oversized = QSizeF(260.0, 120.0)
    rect = fit_tooltip_rect(QPointF(10.0, 10.0), oversized, bounds)
    assert rect.left() >= bounds.left()
    assert rect.right() <= bounds.right()
    assert rect.top() >= bounds.top()
    assert rect.bottom() <= bounds.bottom()
    assert rect.width() <= bounds.width() - 12.0 + 1e-6
    assert rect.height() <= bounds.height() - 12.0 + 1e-6


def test_format_compact_eur_scales_and_privacy() -> None:
    from ui.components.charts.utils import format_compact_eur

    assert format_compact_eur(0) == "0 €"
    assert format_compact_eur(-0.0) == "0 €"
    assert format_compact_eur(845.2) == "845 €"
    assert format_compact_eur(1_250) == "1,2 k€"
    assert format_compact_eur(15_000) == "15 k€"
    assert format_compact_eur(2_400_000) == "2,4 M€"
    assert format_compact_eur(-3_500, show_sign=True) == "-3,5 k€"
    assert format_compact_eur(3_500, show_sign=True) == "+3,5 k€"
    assert format_compact_eur(12_345, privacy=True) == "••• €"


def test_build_smooth_bezier_path_monotone_no_overshoot() -> None:
    """Verify Fritsch-Carlson monotone spline never overshoots local extrema."""
    from ui.components.charts.utils import build_smooth_bezier_path

    points = [
        QPointF(0.0, 200.0),
        QPointF(50.0, 200.0),
        QPointF(100.0, 40.0),
        QPointF(150.0, 40.0),
        QPointF(200.0, 200.0),
    ]
    path = build_smooth_bezier_path(points, tension=0.35, clamp_monotone=True)
    assert not path.isEmpty()
    for step in range(201):
        pt = path.pointAtPercent(step / 200.0)
        assert 40.0 - 1e-4 <= pt.y() <= 200.0 + 1e-4, f"Overshoot at y={pt.y()}"


def test_draw_chart_tooltip_clamps_to_all_four_viewport_edges() -> None:
    from PySide6.QtGui import QColor
    from PySide6.QtWidgets import QApplication

    from ui.components.charts.utils import draw_chart_tooltip

    _app = QApplication.instance() or QApplication([])
    assert _app is not None
    image = QImage(320, 220, QImage.Format_ARGB32_Premultiplied)
    bounds = QRectF(0.0, 0.0, 320.0, 220.0)
    theme = Theme(dark=True)

    anchors = [
        QPointF(2.0, 2.0),
        QPointF(318.0, 2.0),
        QPointF(2.0, 218.0),
        QPointF(318.0, 218.0),
    ]
    painter = QPainter(image)
    try:
        for anchor in anchors:
            rect = draw_chart_tooltip(
                painter,
                anchor,
                "Categoria muito longa para testar clamping no viewport",
                [
                    ("Despesas Mensais", "12 450,00 €", QColor("#FF453A")),
                    ("Quota no Orçamento", "84,2%", QColor("#0A84FF")),
                ],
                bounds,
                theme=theme,
                accent_color=QColor("#0A84FF"),
            )
            assert rect.left() >= bounds.left() + 8.0 - 1e-3
            assert rect.top() >= bounds.top() + 8.0 - 1e-3
            assert rect.right() <= bounds.right() - 8.0 + 1e-3
            assert rect.bottom() <= bounds.bottom() - 8.0 + 1e-3
    finally:
        painter.end()


def test_relative_luminance_and_adaptive_text_color() -> None:
    from PySide6.QtGui import QColor

    from ui.components.charts.utils import adaptive_text_color, relative_luminance

    dark_bg = QColor("#161b22")
    light_bg = QColor("#FDE68A")
    assert relative_luminance(dark_bg) < 0.15
    assert relative_luminance(light_bg) > 0.65
    assert adaptive_text_color(dark_bg).name().lower() == "#f8fafc"
    assert adaptive_text_color(light_bg).name().lower() == "#0f172a"


def test_phase2_charts_render_hover_and_edge_cases_without_error() -> None:
    from PySide6.QtWidgets import QApplication

    from ui.components.charts import (
        BarChart,
        BubbleChart,
        HeatmapChart,
        MonteCarloChart,
        MonthlyEvolutionChart,
        RadarChart,
        SankeyChart,
        ScoreGauge,
    )

    app = QApplication.instance() or QApplication([])
    theme = Theme(dark=True)

    # 1. ScoreGauge
    gauge = ScoreGauge(lambda: theme, score=84)
    gauge.set_score(92)
    assert gauge.score == 92
    gauge.resize(160, 160)
    assert not gauge.grab().isNull()
    gauge.close()

    # 2. MonteCarloChart with negative P10 + out-of-scale target + hover
    mc = MonteCarloChart(lambda: theme)
    mc.resize(640, 390)
    mc.set_data(
        {
            "target": 500_000.0,
            "rows": [
                {
                    "year": 1,
                    "invested": 1_200.0,
                    "p10": -500.0,
                    "p50": 1_300.0,
                    "p90": 2_200.0,
                    "probability_target": 12.0,
                    "probability_loss_real": 28.0,
                },
                {
                    "year": 5,
                    "invested": 6_000.0,
                    "p10": -1_200.0,
                    "p50": 7_500.0,
                    "p90": 14_000.0,
                    "probability_target": 18.0,
                    "probability_loss_real": 22.0,
                },
            ],
        }
    )
    mc.hover_index = 1
    assert not mc.grab().isNull()
    assert mc._paint_error == ""
    mc.close()

    # 3. Single-point MonthlyEvolutionChart + hover
    monthly = MonthlyEvolutionChart(lambda: theme)
    monthly.resize(520, 300)
    monthly.set_rows(
        [{"month": "2026-07", "label": "Jul", "income": 2500.0, "expenses": 1400.0}]
    )
    monthly.hover_index = 0
    assert not monthly.grab().isNull()
    assert monthly._paint_error == ""
    monthly.close()

    # 4. RadarChart, BubbleChart, SankeyChart, BarChart, HeatmapChart with hover
    radar = RadarChart(lambda: theme)
    radar.resize(500, 420)
    radar.set_data({"Casa": 900.0, "Comida": 450.0, "Lazer": 210.0, "Saúde": 120.0})
    radar.hover_index = 0
    assert not radar.grab().isNull()
    assert radar._paint_error == ""
    assert len(radar._hit_regions) == 4
    radar.close()

    bubble = BubbleChart(lambda: theme)
    bubble.resize(500, 420)
    bubble.set_data({"Casa": 900.0, "Comida": 450.0, "Lazer": 210.0})
    bubble.hovered_label = "Casa"
    assert not bubble.grab().isNull()
    assert bubble._paint_error == ""
    assert len(bubble._hit_regions) == 3
    bubble.close()

    sankey = SankeyChart(lambda: theme)
    sankey.resize(620, 440)
    sankey.set_data({"Casa": 900.0, "Comida": 450.0, "Lazer": 210.0})
    sankey.hovered_label = "Casa"
    assert not sankey.grab().isNull()
    assert sankey._paint_error == ""
    sankey.close()

    bar = BarChart(lambda: theme)
    bar.resize(500, 280)
    bar.set_items([("Casa", 900.0, "#0A84FF"), ("Comida", 450.0, "#30D158")])
    bar.hover_index = 0
    assert not bar.grab().isNull()
    assert bar._paint_error == ""
    bar.close()

    heat = HeatmapChart(lambda: theme)
    heat.resize(700, 220)
    heat.set_data(
        [
            {"date": "2026-07-01", "expense": 0.0},
            {"date": "2026-07-02", "expense": 45.0},
            {"date": "2026-07-03", "expense": 180.0},
        ]
    )
    heat.hover_index = 2
    assert not heat.grab().isNull()
    assert heat._paint_error == ""
    heat.close()
    app.processEvents()

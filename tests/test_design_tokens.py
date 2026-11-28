"""Contratos da base de design: tokens, contraste e escala."""

from __future__ import annotations

import pytest

from ui.core import design_tokens as tokens

PALETTES = {
    "Azul": ("#0A84FF", "#30D158"),
    "Verde": ("#30D158", "#0A84FF"),
    "Roxo": ("#BF5AF2", "#FF375F"),
    "Rosa": ("#FF375F", "#FF9F0A"),
    "Laranja": ("#FF9F0A", "#FFD60A"),
}


@pytest.mark.parametrize("mode", ["light", "dark"])
@pytest.mark.parametrize("role", list(tokens.SEMANTIC_ROLES))
def test_semantic_colours_are_readable(mode: str, role: str) -> None:
    colour = getattr(tokens.SEMANTIC[mode], role)
    assert tokens.contrast_ratio(colour, tokens.TEXT_SURFACE[mode]) >= 4.5


@pytest.mark.parametrize("mode", ["light", "dark"])
@pytest.mark.parametrize("role", list(tokens.SEMANTIC_ROLES))
@pytest.mark.parametrize("step", ["tint", "tint_strong"])
def test_semantic_text_on_own_tint(mode: str, role: str, step: str) -> None:
    rendered = tokens.semantic_tokens(mode)[f"{role}_on_{step}"]
    background = tokens.blend_alpha(
        getattr(tokens.SEMANTIC[mode], role),
        tokens.CARD_SURFACE[mode],
        tokens.ALPHA[step],
    )
    assert tokens.contrast_ratio(rendered, background) >= 4.5


@pytest.mark.parametrize("mode", ["light", "dark"])
@pytest.mark.parametrize("name", list(PALETTES))
def test_accent_text_is_readable_for_every_palette(mode: str, name: str) -> None:
    accent, secondary = PALETTES[name]
    assert tokens.contrast_ratio(
        tokens.accent_text(accent, mode), tokens.TEXT_SURFACE[mode]
    ) >= 4.5
    assert tokens.contrast_ratio(
        tokens.accent_text(secondary, mode), tokens.TEXT_SURFACE[mode]
    ) >= 4.5


@pytest.mark.parametrize("mode", ["light", "dark"])
def test_series_are_unique_and_visible(mode: str) -> None:
    palette = tokens.SERIES[mode]
    assert len(palette) == 10
    assert len(set(palette)) == 10
    for colour in palette:
        assert tokens.contrast_ratio(colour, tokens.CARD_SURFACE[mode]) >= 3.0


@pytest.mark.parametrize(
    ("base", "chrome", "expected"),
    [
        (64, tokens.SIDEBAR_CHROME_COMPACT_PX, (60, 64, 68, 73)),
        (142, tokens.SIDEBAR_CHROME_COMPACT_PX, (131, 142, 153, 171)),
        (224, tokens.SIDEBAR_CHROME_PX, (205, 224, 243, 271)),
        (236, tokens.SIDEBAR_CHROME_PX, (216, 236, 256, 286)),
    ],
)
def test_sidebar_width_follows_the_text_scale(
    base: int, chrome: int, expected: tuple[int, int, int, int]
) -> None:
    for factor, width in zip((0.9, 1.0, 1.1, 1.25), expected, strict=True):
        assert tokens.scaled_sidebar_width(base, factor, chrome=chrome) == width


def test_sidebar_width_is_unchanged_at_100_percent() -> None:
    assert tokens.scaled_sidebar_width(142, 1.0, chrome=28) == 142
    assert tokens.scaled_sidebar_width(224, 1.0) == 224


@pytest.mark.parametrize("dark", [False, True])
@pytest.mark.parametrize("accent_name", list(PALETTES))
@pytest.mark.parametrize(
    "scale_label",
    ["Pequeno (90%)", "Normal (100%)", "Grande (110%)", "Muito Grande (125%)"],
)
def test_theme_stylesheet_resolves_all_tokens_and_accent_rgb(
    dark: bool, accent_name: str, scale_label: str
) -> None:
    import re
    from PySide6.QtGui import QColor
    from ui.core.theme import Theme

    theme = Theme(dark=dark, primary_color_name=accent_name, font_scale=scale_label)
    css = theme.stylesheet()

    unresolved = re.findall(r"@[A-Za-z0-9_]+@", css)
    assert unresolved == [], f"Unresolved QSS tokens: {unresolved}"
    assert QColor(*theme.painter_border_rgba).isValid()
    assert theme.primary_rgb in css
    if accent_name != "Azul":
        assert "10,132,255" not in css


def test_theme_font_scale_changes_content_qss_sizes() -> None:
    from ui.core.theme import Theme

    css_normal = Theme(dark=True, font_scale="Normal (100%)").stylesheet()
    css_large = Theme(dark=True, font_scale="Muito Grande (125%)").stylesheet()

    assert "QLabel#Title { font-size: 24px;" in css_normal
    assert "QLabel#Title { font-size: 30px;" in css_large
    assert "QLabel#SectionTitle { font-size: 16px;" in css_normal
    assert "QLabel#SectionTitle { font-size: 20px;" in css_large


def test_glass_card_manage_height_floor_prevents_ratchet() -> None:
    from PySide6.QtWidgets import QApplication, QGridLayout, QWidget
    from ui.components.cards import CompactMetricRow, MetricCard, SubtleSectionPanel

    qapp = QApplication.instance() or QApplication([])
    host = QWidget()
    grid = QGridLayout(host)
    card = MetricCard(
        "Projeção do mês",
        "985,00 €",
        "32,83 € por dia",
        "#FF9F0A",
        "🔥",
        status="🕒 Jornada de 40.0 h/semana · clica para ajustar o valor do teu tempo",
        tone="warning",
        progress=0.6,
        trend=[1.0, 2.0, 1.5],
    )
    card.set_data_coverage(
        "📐 Base real: 4 mês(es) completos · saldos 1/1 · custos 5/5 · 0 movimentos inválidos",
        "warning",
    )
    card.manage_height_floor(0)
    grid.addWidget(card, 0, 0)

    host.resize(1200, 400)
    host.show()
    qapp.processEvents()
    wide_before = card.minimumHeight()

    host.resize(260, 400)
    qapp.processEvents()
    narrow_min = card.minimumHeight()
    assert narrow_min >= wide_before

    host.resize(1200, 400)
    qapp.processEvents()
    wide_after = card.minimumHeight()
    assert wide_after <= wide_before + 4, (
        f"Height ratchet leaked: wide_before={wide_before}, narrow={narrow_min}, wide_after={wide_after}"
    )

    panel = SubtleSectionPanel("Detalhes", tone="positive", parent=host)
    panel.set_tone("warning")
    assert panel.property("tone") == "warning"

    row = CompactMetricRow(
        "Reserva de emergência",
        "6,3 meses",
        "Meta 6m",
        clickable=True,
        parent=host,
    )
    row.set_data("6,5 meses", "Atualizado")
    assert row.value_label.text() == "6,5 meses"
    host.close()

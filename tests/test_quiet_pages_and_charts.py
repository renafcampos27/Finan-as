"""Pages and charts explain themselves on hover; only real warnings take space."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication, QLabel, QWidget

from ui.components.cards import CardNote, GlassCard
from ui.core.page import BasePage


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def _shown(card: GlassCard) -> list[str]:
    return [x.text() for x in card.findChildren(QLabel) if x.isVisible()]


def test_note_is_on_hover_only_and_replaces_its_previous_text(app) -> None:
    card = GlassCard("Evolução")
    note = CardNote(card, text="Primeiro texto")
    card.set_note("data", "Dados até <b>24/12/2026</b>")
    note.setText("Texto novo")
    note.setVisible(True)
    card.show()
    app.processEvents()
    assert _shown(card) == ["Evolução"]
    assert card.toolTip() == "Texto novo\n\nDados até 24/12/2026"
    assert card.accessibleDescription() == card.toolTip()
    card.set_note("data", "")
    assert card.toolTip() == "Texto novo"
    card.close()


@pytest.mark.parametrize(
    ("snapshot", "warning"),
    [
        ({}, ""),
        ({"active_months": 5}, ""),
        ({"active_months": 1}, "⚠️ Poucos dados, só 1 mês"),
        ({"active_months": 0}, "⚠️ Ainda sem meses com movimentos"),
        (
            {"active_months": 8, "invalid_transactions_excluded": 2},
            "⚠️ 2 movimentos com erros ficaram de fora",
        ),
    ],
)
def test_only_thin_or_broken_data_is_announced(snapshot, warning) -> None:
    assert BasePage.data_basis_warning(snapshot) == warning


def test_data_report_is_hidden_until_there_is_a_problem(app) -> None:
    class Page(BasePage):
        def __init__(self) -> None:  # only what the method reads
            QWidget.__init__(self)
            self.analytics_service = SimpleNamespace(
                data_coverage_label=lambda data: f"Base real: {data['active_months']}"
            )

    page, card = Page(), GlassCard("Previsão")
    card.show()
    page.show_data_basis(card, {"active_months": 9})
    assert _shown(card) == ["Previsão"]
    assert "Base real: 9" in card.toolTip()
    page.show_data_basis(card, {"active_months": 1})
    assert "⚠️ Poucos dados, só 1 mês" in _shown(card)
    page.show_data_basis(card, {"active_months": 9})
    assert _shown(card) == ["Previsão"]
    card.close()
    page.deleteLater()

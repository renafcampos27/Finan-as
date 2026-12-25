"""Simple cards show a title and a value; explanations stay out of the way."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from ui.components.cards import MetricCard
from ui.core.page import BasePage


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def _card(**kwargs) -> MetricCard:
    return MetricCard("Passivos", "0 €", "", "#30D158", "🧾", **kwargs)


def test_card_without_extra_line_shows_only_title_and_value(app) -> None:
    card = _card()
    card.show()
    app.processEvents()
    visible = [
        label.text()
        for label in card.findChildren(QLabel)
        if label.isVisible() and label is not card.icon_badge
    ]
    assert visible == ["Passivos", "0 €"]
    card.close()


def test_hint_is_on_hover_and_for_screen_readers_but_not_on_the_card(app) -> None:
    card = MetricCard("Ativos", "10 €", "", "#30D158", "📈", "Contas e investimentos")
    assert card.toolTip() == "Contas e investimentos"
    assert "Contas e investimentos" in card.accessibleDescription()
    assert all(
        "Contas e investimentos" not in label.text()
        for label in card.findChildren(QLabel)
    )
    card.close()


def test_hint_and_click_action_share_the_tooltip(app) -> None:
    card = _card(hint="Dia 25 de 31", clickable=True, action_hint="Abrir despesas")
    assert card.toolTip() == "Dia 25 de 31\nAbrir despesas"
    card.set_clickable(False)
    assert card.toolTip() == "Dia 25 de 31"
    card.close()


def test_warning_and_status_stay_visible(app) -> None:
    card = _card(status="Défice previsto", tone="negative")
    card.show()
    app.processEvents()
    assert card.status_label.isVisible()
    assert not card.delta_label.isVisible()
    card.close()


def test_data_report_is_not_added_to_single_number_cards(app) -> None:
    """The report stays on the forecast chart, not inside each number."""
    source = SimpleNamespace(active_months=4)
    card = MetricCard("Previsão fim do mês", "985 €", "", "#FF9F0A", "🔮")

    class Page(BasePage):
        def __init__(self) -> None:  # only what the method reads
            super(BasePage, self).__init__()
            self.analytics_service = SimpleNamespace(
                data_coverage_snapshot=lambda *_a: vars(source)
            )

    page = Page()
    card.setParent(page)
    page.apply_default_forecast_coverage()
    label = getattr(card, "data_coverage_label", None)
    assert label is None or not label.text()
    page.deleteLater()


def test_values_in_a_row_stay_at_the_same_height(app) -> None:
    host = QWidget()
    row = QHBoxLayout(host)
    cards = [
        _card(),
        MetricCard("Ganho", "10 €", "14,6%", "#30D158", "↕"),
        _card(status="Risco baixo", progress=0.4),
    ]
    for card in cards:
        row.addWidget(card)
    host.resize(900, 160)
    host.show()
    app.processEvents()
    assert len({card.title_label.y() for card in cards}) == 1
    assert len({card.value_label.y() for card in cards}) == 1
    host.close()


def test_cards_do_not_take_the_free_height_of_the_page(app) -> None:
    host = QWidget()
    column = QVBoxLayout(host)
    row = QHBoxLayout()
    cards = [_card(), MetricCard("Ganho", "10 €", "14,6%", "#30D158", "↕")]
    for card in cards:
        row.addWidget(card)
    column.addLayout(row)
    column.addWidget(QWidget(), 0)
    host.resize(700, 900)
    host.show()
    app.processEvents()
    assert not column.itemAt(0).expandingDirections() & Qt.Orientation.Vertical
    host.close()

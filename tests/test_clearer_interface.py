"""Forms, dates, lists and buttons behave the same way on every page."""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QApplication, QMessageBox, QWidget

from ui.components.charts.score import ScoreGauge
from ui.core.page import BasePage
from ui.core.theme import Theme, readable_ink
from ui.dialogs import (
    CHOOSE_CATEGORY,
    ScheduledPaymentDialog,
    SubscriptionDialog,
    TransactionDialog,
)
from utils.helpers import file_size, month_label, table_date

LIGHT_SURFACE = "#FFFFFF"


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def repo(tmp_path):
    from database.engine import FinanceDB
    from database.repo import Repo

    repo = Repo(FinanceDB(tmp_path / "forms.sqlite3"))
    yield repo
    repo.db.conn.close()


@pytest.fixture
def warnings(monkeypatch):
    shown: list[str] = []
    monkeypatch.setattr(
        QMessageBox, "warning", lambda *args: shown.append(str(args[1]))
    )
    return shown


def test_new_movement_asks_for_the_category(app, repo, warnings) -> None:
    dialog = TransactionDialog(repo)
    assert dialog.category.currentIndex() == -1
    assert dialog.category.placeholderText() == CHOOSE_CATEGORY
    dialog.desc.setText("Compra")
    dialog.amount.setValue(12.5)
    dialog.accept()
    assert warnings == ["Categoria em falta"]
    assert dialog.result() == 0

    dialog.category.setCurrentIndex(0)
    dialog.accept()
    assert dialog.result() == 1
    assert dialog.extended_data()["category"] == dialog.category.itemText(0)


def test_changing_the_type_does_not_pick_another_category(app, repo) -> None:
    dialog = TransactionDialog(repo)
    expense = next(
        name
        for name in repo.categories("expense")
        if name not in repo.categories("income")
    )
    dialog.category.setCurrentIndex(dialog.category.findData(expense))
    dialog.kind.setCurrentText("Receita")
    assert dialog.category.currentIndex() == -1


def test_future_payment_asks_for_the_category(app, repo, warnings) -> None:
    dialog = ScheduledPaymentDialog(repo)
    dialog.name.setText("Seguro")
    dialog.amount.setValue(30)
    dialog.accept()
    assert warnings == ["Categoria em falta"]
    assert dialog.result() == 0


def test_new_subscription_only_suggests_its_own_category(app, repo) -> None:
    dialog = SubscriptionDialog(repo)
    assert dialog.category.currentText() in {"Subscrições", ""}


@pytest.mark.parametrize(
    ("raw", "shown"),
    [("2026-12", "Dezembro 2026"), ("2026-13", "2026-13"), ("", ""), (None, "")],
)
def test_months_have_one_format(raw, shown) -> None:
    assert month_label(raw) == shown


@pytest.mark.parametrize(
    ("raw", "shown"),
    [
        ("2026-12-24", "24/12/2026"),
        ("2026-12-24 10:30:00", "24/12/2026"),
        ("Sem prazo", "Sem prazo"),
        (None, ""),
    ],
)
def test_dates_have_one_format(raw, shown) -> None:
    assert table_date(raw) == shown


def test_file_sizes_use_the_decimal_comma() -> None:
    assert file_size(2_136_000) == "2,0 MB"
    assert file_size(2048) == "2 KB"


def _contrast(first: str, second: str) -> float:
    def luminance(color: str) -> float:
        parts = [int(color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
        parts = [
            p / 12.92 if p <= 0.03928 else ((p + 0.055) / 1.055) ** 2.4 for p in parts
        ]
        return 0.2126 * parts[0] + 0.7152 * parts[1] + 0.0722 * parts[2]

    high, low = sorted((luminance(first), luminance(second)), reverse=True)
    return (high + 0.05) / (low + 0.05)


@pytest.mark.parametrize(
    "accent",
    ["#30D158", "#FF453A", "#FF9F0A", "#0A84FF", "#BF5AF2", "#FF375F", "#64D2FF"],
)
def test_coloured_text_can_be_read_on_a_light_surface(accent) -> None:
    assert _contrast(readable_ink(accent, dark=False), LIGHT_SURFACE) >= 4.5
    assert readable_ink(accent, dark=True) == accent


def test_gauge_uses_the_same_words_as_the_score(app) -> None:
    from services.financial_health import _tone

    painted: list[str] = []

    class Gauge(ScoreGauge):
        pass

    for score in (95, 80, 70, 60, 50, 40, 20):
        gauge = Gauge(lambda: Theme(dark=False), score)
        gauge.resize(170, 170)
        painted.append(_gauge_word(gauge))
        assert painted[-1] == _tone(score)[1]


def _gauge_word(gauge: ScoreGauge) -> str:
    """Collect the words drawn by the gauge without reading pixels."""
    from unittest.mock import MagicMock, patch

    painter = MagicMock()
    with patch("ui.components.charts.score.draw_chart_surface"), patch(
        "ui.components.charts.score.QFontMetrics", create=True
    ):
        gauge.render_chart(painter)
    words = [
        str(value)
        for call in painter.drawText.call_args_list
        for value in call.args
        if isinstance(value, str)
    ]
    return next(
        word for word in words if word in {"Forte", "Estável", "Atenção", "Crítico"}
    )


def test_empty_state_takes_the_place_of_the_table(app) -> None:
    host = QWidget()
    table, empty = QWidget(host), QWidget(host)
    BasePage.show_empty_state(empty, table, True)
    assert table.isHidden() and not empty.isHidden()
    BasePage.show_empty_state(empty, table, False)
    assert empty.isHidden() and not table.isHidden()
    host.deleteLater()

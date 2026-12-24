"""Regressions for the eight defects confirmed in the December 2026 UI audit."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox, QPushButton, QWidget

from ui.core.theme import Theme, apply_tooltip_theme

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def repo(tmp_path):
    from database.engine import FinanceDB
    from database.repo import Repo

    value = Repo(FinanceDB(tmp_path / "finance.sqlite3"))
    yield value
    value.close()


def _luminance(colour: QColor) -> float:
    def channel(value: float) -> float:
        return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4

    return (
        0.2126 * channel(colour.redF())
        + 0.7152 * channel(colour.greenF())
        + 0.0722 * channel(colour.blueF())
    )


def _contrast(first: QColor, second: QColor) -> float:
    high, low = sorted((_luminance(first), _luminance(second)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def test_movements_default_to_newest_date_not_insertion_order(qapp):
    from ui.models.movements import MovementsTableModel

    rows = [
        {"id": 3, "date": "2026-12-04", "amount": -1.0},
        {"id": 1, "date": "2026-12-21", "amount": -5.0},
        {"id": 2, "date": "2026-12-04", "amount": -9.0},
    ]
    model = MovementsTableModel(Theme())
    model.set_rows(rows)
    model.sort(8, Qt.AscendingOrder)
    model.sort(1, Qt.DescendingOrder)
    # Same-day rows keep the query's ID order even after another column sort.
    assert [model.transaction_id(row) for row in range(3)] == [1, 3, 2]


def test_movements_page_installs_the_date_sort_before_enabling_sorting():
    source = (ROOT / "ui/pages/movements.py").read_text(encoding="utf-8")
    indicator = source.index("header.setSortIndicator(1, Qt.DescendingOrder)")
    assert indicator < source.index("table.setSortingEnabled(True)")


@pytest.mark.parametrize("dark", [False, True])
def test_plain_buttons_and_combo_arrows_are_legible(qapp, dark):
    theme = Theme(dark=dark)
    host = QWidget()
    host.setStyleSheet(theme.stylesheet())
    button = QPushButton("", host)
    button.resize(120, 44)
    host.resize(200, 80)
    host.setAttribute(Qt.WA_DontShowOnScreen, True)
    host.show()
    qapp.processEvents()
    surface = host.grab().toImage().pixelColor(button.geometry().center())
    assert _contrast(surface, QColor(theme.text)) >= 4.5
    host.close()

    svg = Path(theme.combo_arrow).read_text(encoding="utf-8")
    stroke = QColor(re.search(r'stroke="(#[0-9A-Fa-f]{6})"', svg).group(1))
    assert _contrast(stroke, QColor(theme.combo_surface)) >= 4.5


def test_changing_light_and_dark_keeps_the_global_sheet_and_themes_messages(qapp):
    previous, palette = qapp.styleSheet(), qapp.palette()
    message = QMessageBox(QMessageBox.Information, "Teste", "Mensagem")
    message.setAttribute(Qt.WA_DontShowOnScreen, True)
    try:
        apply_tooltip_theme(Theme(dark=False))
        light = qapp.styleSheet()
        dark = Theme(dark=True)
        apply_tooltip_theme(dark)
        assert qapp.styleSheet() == light
        message.show()
        QTest.qWait(30)
        assert dark.message_surface in message.styleSheet()
    finally:
        message.close()
        message.deleteLater()
        qapp.setStyleSheet(previous)
        qapp.setPalette(palette)


def test_new_profile_classifies_essentials_and_respects_the_user_choice(repo):
    buckets = repo.category_budget_buckets()
    assert buckets["Casa e contas"] == buckets["Supermercado"] == "Necessidades"
    assert buckets["Lazer"] == "Desejos"

    repo.set_category_budget_bucket("Supermercado", "Desejos")
    assert repo.category_budget_buckets()["Supermercado"] == "Desejos"


def test_ampersands_are_escaped_in_buttons_and_tabs():
    pattern = re.compile(
        r"(?:QPushButton|QToolButton|QCheckBox|QRadioButton|addTab)\("
        r"[^\n]*[\"'][^\"'\n]* & [^\"'\n]*[\"']"
    )
    offenders = [
        f"{path.relative_to(ROOT)}: {match.group(0)}"
        for path in (ROOT / "ui").rglob("*.py")
        for match in pattern.finditer(path.read_text(encoding="utf-8"))
    ]
    assert not offenders


@pytest.mark.parametrize("width", [280, 330, 410])
@pytest.mark.parametrize("first_height", [60, 100, 120])
def test_metric_card_rows_never_overlap_after_growing(qapp, width, first_height):
    from ui.components.cards import MetricCard

    host = QWidget()
    host.setAttribute(Qt.WA_DontShowOnScreen, True)
    host.setStyleSheet(Theme().stylesheet())
    card = MetricCard(
        "Confiança da análise",
        "Confiança baixa",
        "4/12 meses · 100% completos",
        "#FF9F0A",
        "🧪",
        status="Qualidade da base histórica",
        tone="warning",
        progress=53,
        parent=host,
    )
    host.show()
    # The page first gives the card too little height, then the right one.
    card.resize(width, first_height)
    qapp.processEvents()
    card.resize(
        width, max(card.v.heightForWidth(width), card.v.minimumSize().height())
    )
    QTest.qWait(20)
    assert card.v.geometry().size() == card.contentsRect().size()
    rows = [
        card.value_label, card.delta_label, card.status_label, card.progress_bar,
    ]
    for upper, lower in zip(rows, rows[1:]):
        assert upper.geometry().bottom() <= lower.geometry().top()
    host.close()


def test_cash_and_deposits_are_not_taxed_as_capital_gains(qapp, repo):
    from ui.dialogs import PortugueseTaxDialog

    for name, asset_class in (
        ("Conta à ordem", "Dinheiro"),
        ("Depósito a prazo", "Depósito"),
        ("ETF global", "ETF"),
    ):
        repo.db.conn.execute(
            "INSERT INTO holdings(name,asset_class,value,cost_basis,cost_basis_known) VALUES(?,?,?,?,1)",
            (name, asset_class, 1100.0, 1000.0),
        )
    repo.db.conn.commit()
    dialog = PortugueseTaxDialog(repo)
    try:
        table = dialog.table
        rows = {
            table.item(row, 0).text(): [
                table.item(row, column).text() for column in range(table.columnCount())
            ]
            for row in range(table.rowCount())
        }
        for name in ("Conta à ordem", "Depósito a prazo"):
            assert rows[name][4] == rows[name][6] == "Não aplicável"
            assert "Anexo G" not in rows[name][5]
        assert "Anexo G" in rows["ETF global"][5]
        assert dialog._last_net_taxable_gain == pytest.approx(100.0)
    finally:
        dialog.close()
        dialog.deleteLater()

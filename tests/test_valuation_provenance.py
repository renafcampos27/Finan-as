"""Provenance is independent of performance coverage and statement verification."""

from datetime import date, timedelta

from PySide6.QtWidgets import QApplication

from main import LiquidFinanceApp
from services.valuation_provenance import valuation_coverage


def test_coverage_weights_dated_positive_positions_and_explains_freshness():
    positions = [
        {"entity_id": "one", "value": 20},
        {"entity_id": "two", "value": 50},
        {"entity_id": "three", "value": 30},
        {"entity_id": "zero", "value": 0},
    ]
    values = {
        "one": ("statement", "2026-01-01"),
        "two": ("manual", "2026-01-02"),
        "zero": ("statement", "2024-01-01"),
    }
    text, detail = valuation_coverage(
        positions, values, today=date(2026, 2, 2), privacy=False
    )
    assert "Parcial" in text and "70,0% do valor com data" in text
    assert "01/01/2026 a 02/01/2026" in text
    assert "Extrato (1)" in text and "Manual (2)" in text
    assert "Desatualizado (1)" in text
    assert "mais de 31 dias" in detail and "2 de 3 posições" in detail
    assert "Confirmado" not in text


def test_no_guessed_dates_or_false_full_coverage():
    positions = [{"entity_id": "A", "value": 100000}, {"entity_id": "B", "value": 1}]
    values = {"A": ("statement", "2026-02-02"), "B": ("manual", "invalid")}
    today = date(2026, 2, 1)
    for data in (positions, []):
        text, _ = valuation_coverage(data, values, today=today, privacy=False)
        assert "Indisponível" in text
        assert "%" not in text and "2026" not in text
    values["A"] = ("statement", today.isoformat())
    text, _ = valuation_coverage(positions, values, today=today, privacy=False)
    assert "Parcial" in text and "<100,0%" in text
    assert "Desatualizado" not in text


def test_portfolio_coverage_uses_eur_and_masks_accessibility_and_totals(empty_profile):
    app = QApplication.instance() or QApplication([])
    win = LiquidFinanceApp()
    try:
        win.repo.set_setting("backup_on_close", "0")
        win.auto_backup_timer.stop()
        win.subscription_reminder_timer.stop()
        when = date.today() - timedelta(days=32)
        win.repo.add_holding(
            "Foreign",
            "ETF",
            "Broker A",
            100,
            50,
            currency="USD",
            exchange_rate=0.8,
            valuation_source="statement",
            valuation_date=when.isoformat(),
        )
        win.repo.add_holding("Domestic", "ETF", "Broker B", 20, 10)
        win.goto("carteira")
        win._finish_page_transition()
        page = win.pages["carteira"]
        page.refresh()
        label = page.valuation_coverage
        assert "80,0%" in label.text() and "Desatualizado (1)" in label.text()
        assert "1 de 2 posições" in label.toolTip()
        assert label.toolTip() == label.accessibleDescription()
        assert f"{when:%d/%m/%Y}" in page.summary.itemAt(0).widget().toolTip()
        assert "Extrato" in page.summary.itemAt(3).widget().accessibleDescription()
        win.toggle_privacy()
        assert label.text() == "Avaliações · dados ocultos"
        assert not label.toolTip() and not label.accessibleDescription()
        for index in range(4):
            card = page.summary.itemAt(index).widget()
            assert (
                f"{when:%d/%m/%Y}" not in card.toolTip() + card.accessibleDescription()
            )
        win.toggle_privacy()
        assert "80,0%" in label.text()
        win.goto("dinamica")
        win._finish_page_transition()
        win.toggle_privacy()
        assert label.text() == "Avaliações · dados ocultos"
        assert not label.toolTip() and not label.accessibleDescription()
        assert not page.summary.itemAt(0).widget().toolTip()
    finally:
        win.close()
        app.processEvents()

"""Verify position concentration on the actual portfolio page."""

from PySide6.QtWidgets import QApplication

from main import LiquidFinanceApp


def test_concentration_reconciles_with_holdings_and_keeps_chart_selection(empty_profile):
    qapp = QApplication.instance() or QApplication([])
    window = LiquidFinanceApp()
    try:
        repo = window.repo
        repo.set_setting("backup_on_close", "0")
        window.auto_backup_timer.stop()
        window.subscription_reminder_timer.stop()
        window.goto("carteira")
        window._finish_page_transition()
        page = window.pages["carteira"]
        page.refresh()
        assert page.portfolio_concentration.isHidden()

        first_id = repo.add_holding(
            "Example company", "Ações", "Broker A", 400, 325,
            company_ticker="TEST", company_exchange="NASDAQ",
        )
        repo.add_holding(
            "Same issuer", "Ações", "Broker B", 300, 240,
            company_ticker="TEST", company_exchange="NASDAQ", currency="USD", exchange_rate=0.8,
        )
        repo.add_holding(
            "Other listing", "Ações", "Broker A", 200, 190,
            company_ticker="TEST", company_exchange="LSE",
        )
        repo.add_holding("Legacy name", "Ações", "Broker A", 200, 190)
        repo.add_holding("Legacy name", "Ações", "Broker B", 150, 145)
        repo.add_holding("Fund A", "ETF", "Broker A", 50, 45)
        repo.add_holding("Zero value", "ETF", "Broker A", 0, 10)
        for index in range(9):
            repo.add_holding(f"Additional fund {index}", "ETF", "Broker A", 10, 9)

        page.refresh()
        assert not page.portfolio_concentration.isHidden()
        assert page.portfolio_concentration.text() == (
            "Maior posição · TEST · NASDAQ (48,1%)\n"
            "3 maiores posições · 78,2%"
        )
        assert any(label.startswith("Outros ") for label, *_ in page.investment_donut.data)
        assert sum(value for _label, value, _color in page.investment_donut.data) == 1330
        assert page.investment_donut.open_detail({"id": first_id, "label": "Example company"})
        assert page.selected_id() == first_id

        window.toggle_privacy()
        assert page.portfolio_concentration.text() == "Concentração da carteira · dados ocultos"
    finally:
        window.close()
        qapp.processEvents()

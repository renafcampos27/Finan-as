"""Verify the new portfolio controls through the real application page."""

from datetime import date, timedelta

from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QMessageBox, QPushButton

from main import LiquidFinanceApp
from ui.dialogs import PortugueseTaxDialog


def test_portfolio_reference_and_received_dividends(tmp_path, empty_profile, monkeypatch):
    qapp = QApplication.instance() or QApplication([])
    window = LiquidFinanceApp()
    try:
        repo = window.repo
        repo.set_setting("backup_on_close", "0")
        window.auto_backup_timer.stop()
        window.subscription_reminder_timer.stop()
        today = date.today()
        previous = today - timedelta(days=7)
        repo.add_holding(
            "Synthetic", "Ação", "Test Broker", 1250, 1000,
            valuation_source="statement", valuation_date=previous.isoformat(),
        )
        repo.record_investment_snapshot(previous.isoformat())
        repo.add_dividend(asset_symbol="TEST", payment_date=today.isoformat(), gross_amount_eur=125)
        repo.add_dividend(
            asset_symbol="TEST", payment_date=f"{today.year - 1}-12-31", gross_amount_eur=500
        )
        repo.add_dividend(
            asset_symbol="TEST", payment_date=(today + timedelta(days=1)).isoformat(),
            gross_amount_eur=900,
        )
        window.goto("carteira")
        window._finish_page_transition()
        page = window.pages["carteira"]
        page.refresh()
        assert page.table.item(0, 4).toolTip() == f"Valor do extrato · {previous:%d/%m/%Y}"
        assert "125 € brutos" in page.received_dividends.text()
        assert page.quant_reference_label.text() == "Taxa de referência simulada"

        def tax_dialog_exec(dialog):
            assert "Dividendos" in dialog.tax_tabs.tabText(dialog.tax_tabs.currentIndex())
            repo.add_dividend(asset_symbol="OTHER", payment_date=today.isoformat(), gross_amount_eur=20)
            return QDialog.DialogCode.Accepted

        monkeypatch.setattr(PortugueseTaxDialog, "exec", tax_dialog_exec)
        shortcut = next(
            button for button in page.table_card.findChildren(QPushButton)
            if button.accessibleName() == "Abrir os dividendos no Centro Fiscal"
        )
        shortcut.click()
        assert "145 € brutos" in page.received_dividends.text()

        index_csv = tmp_path / "synthetic-index.csv"
        index_csv.write_text(
            "date,value,name,currency,return_type,source\n"
            f"{previous},100,Example Index,EUR,price,Example Source\n"
            f"{today},110,Example Index,EUR,price,Example Source\n",
            encoding="utf-8",
        )
        monkeypatch.setattr(
            QFileDialog, "getOpenFileName", lambda *_args: (str(index_csv), "CSV (*.csv)")
        )
        page._load_benchmark_csv()
        assert page.quant_reference_label.text() == "Referência histórica"
        assert page._quant_metrics["benchmark_kind"] == "historical"
        assert any(row["benchmark_index"] == 110 for row in page._quant_metrics["series"])
        assert "Example Source" in page.quant_status_label.text()

        history, active = page._saved_historical_benchmark()
        assert history is not None and active
        assert history.name == "Example Index"

        reports = []
        monkeypatch.setattr(QMessageBox, "warning", lambda *_args: reports.append(_args[-1]))
        index_csv.write_text("invalid", encoding="utf-8")
        page._load_benchmark_csv()
        assert reports and page._saved_historical_benchmark() == (history, True)

        window.toggle_privacy()
        page.refresh()
        assert "145" not in page.received_dividends.text()
        assert page.table.item(0, 4).toolTip() == "Valor do extrato · data oculta"
        assert "Example Source" not in page.quant_status_label.text()
        assert page.benchmark_drawdown_chart.meta["benchmark_label"] == "Referência histórica"

        page.quant_benchmark.setCurrentIndex(0)
        assert page._saved_historical_benchmark() == (history, False)
        assert page._quant_metrics["benchmark_kind"] == "simulated"
        page.quant_benchmark.setCurrentIndex(page.quant_benchmark.findData("historical"))
        assert page._saved_historical_benchmark() == (history, True)
        page.quant_remove_history.trigger()
        assert page._saved_historical_benchmark() == (None, False)
        assert page.quant_benchmark.findData("historical") == -1
        assert page.quant_benchmark.currentIndex() == 0
    finally:
        window.close()
        qapp.processEvents()

"""Verify company reports and comparison from the existing investment detail."""

from PySide6.QtWidgets import QApplication, QDialog, QMessageBox

from main import LiquidFinanceApp
from services.company_fundamentals import latest_company_report
from ui.company_analysis import CompanyAnalysisSection, CompanyReportDialog
from ui.components.chart_details import ChartDetailDialog


def test_investment_detail_opens_company_analysis_and_compares_report(empty_profile, monkeypatch):
    qapp = QApplication.instance() or QApplication([])
    window = LiquidFinanceApp()
    try:
        repo = window.repo
        repo.set_setting("backup_on_close", "0")
        window.auto_backup_timer.stop()
        window.subscription_reminder_timer.stop()
        holding_id = repo.add_holding(
            "Microsoft", "Ações", "Test broker", 1250, 1000,
            company_ticker="MSFT", company_exchange="NASDAQ",
        )
        fund_id = repo.add_holding("Synthetic ETF", "ETF", "Test broker", 500, 300)
        unknown_id = repo.add_holding("Synthetic stock", "Ações", "Test broker", 300, 200)
        window.goto("carteira")
        window._finish_page_transition()
        page = window.pages["carteira"]
        page.refresh()
        assert page._company_analysis_section({"id": fund_id}) is None

        missing = page._company_analysis_section({"id": unknown_id})
        assert missing is not None
        missing.toggle.click()
        assert "ticker e a bolsa" in missing.status.text()
        assert missing.edit_report.isHidden()
        missing.deleteLater()

        warnings = []
        monkeypatch.setattr(QMessageBox, "warning", lambda *_args: warnings.append(_args[-1]))

        def enter_peer(editor):
            assert editor.reference is not None
            assert editor.period_end.date().toPython() == editor.reference.period_end
            editor.ticker.setText("PEER")
            editor.exchange.setText("NASDAQ")
            editor.name.setText("Synthetic peer")
            editor.figures["revenue"].setText("120,50")
            editor.figures["prior_revenue"].setText("100")
            editor.figures["operating_income"].setText("-9")
            editor.figures["operating_cash_flow"].setText("18")
            editor.source.setText("https://example.org/annual-report")
            editor.accept()
            return editor.result()

        monkeypatch.setattr(CompanyReportDialog, "exec", enter_peer)
        visited = []

        def read_detail(dialog):
            section = dialog.findChild(CompanyAnalysisSection)
            assert section is not None and section.body.isHidden()
            section.toggle.click()
            assert section.report.name == "Microsoft"
            assert section.columns[0][2].text() == "+17,8%"
            assert section.columns[0][3].text() == "46,8%"
            section.add_peer.click()
            assert section.peers.currentData().name == "Synthetic peer"
            assert section.columns[1][2].text() == "+20,5%"
            assert section.columns[1][3].text() == "-7,5%"
            assert section.source_buttons[1].toolTip() == "https://example.org/annual-report"
            assert not warnings
            visited.append(section.report.identity)
            return QDialog.DialogCode.Rejected

        monkeypatch.setattr(ChartDetailDialog, "exec", read_detail)
        page._select_id(holding_id)
        with monkeypatch.context() as native:
            native.setenv("FINANCAS_PESSOAIS_TESTING", "0")
            page._open_selected_holding_detail()
        assert visited == [("MSFT", "NASDAQ")]
        stored = latest_company_report(repo, "PEER", "NASDAQ")
        assert stored is not None and stored.revenue == 120_500_000
        window.toggle_privacy()
        assert page._company_analysis_section({"id": holding_id}) is None
    finally:
        window.close()
        qapp.processEvents()

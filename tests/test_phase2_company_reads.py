"""Check the query count for one real company detail refresh."""

from dataclasses import replace

from PySide6.QtWidgets import QApplication

from services.company_fundamentals import save_company_report
from ui.company_analysis import CompanyAnalysisSection


class Reports:
    def __init__(self):
        self.reads = 0
        self.settings = {}

    def set_setting(self, key, value):
        self.settings[key] = value

    def q(self, sql, bounds):
        assert "FROM settings" in sql
        self.reads += 1
        return [
            {"key": k, "value": v}
            for k, v in self.settings.items()
            if bounds[0] <= k < bounds[1]
        ]


def test_reload_reads_once_and_uses_fresh_reports():
    app = QApplication.instance() or QApplication([])
    repo = Reports()
    section = CompanyAnalysisSection(repo, ("msft", " nasdaq "), "Microsoft")
    try:
        assert repo.reads == 0
        section.toggle.click()
        assert repo.reads == 1
        assert section.report.ticker == "MSFT"
        assert section.peers.count() == 1
        peer = replace(section.report, ticker="PEER", name="Synthetic peer")
        save_company_report(repo, peer)
        section._reload(peer)
        assert repo.reads == 2
        assert section.peers.currentData() == peer
        save_company_report(repo, replace(peer, currency="EUR"))
        section.toggle.click()
        assert repo.reads == 2
        section.toggle.click()
        assert repo.reads == 3
        assert section.peers.count() == 1
        section.identity = None
        section._reload()
        assert repo.reads == 3 and section.report is None
    finally:
        section.close()
        app.processEvents()

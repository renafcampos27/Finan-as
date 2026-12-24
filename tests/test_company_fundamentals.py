"""Verify published figures, comparable periods and local report storage."""

from dataclasses import replace
from datetime import date

import pytest

from database.engine import FinanceDB
from database.repo import Repo
from services.company_fundamentals import (
    CompanyAnnualReport,
    comparable_company_reports,
    latest_company_report,
    load_company_reports,
    save_company_report,
)


@pytest.fixture
def reports_repo(tmp_path, empty_profile):
    repo = Repo(FinanceDB(tmp_path / "company-reports.sqlite3"))
    try:
        yield repo
    finally:
        repo.db.close()


def _report(**changes):
    values = {
        "ticker": "xmpl",
        "exchange": "nasdaq",
        "name": "Example",
        "sector": "Tecnologia",
        "period_start": date(2025, 7, 1),
        "period_end": date(2026, 6, 30),
        "currency": "USD",
        "revenue": 6000,
        "prior_revenue": 5000,
        "operating_income": -600,
        "operating_cash_flow": -300,
        "source_url": "https://example.com/annual-report",
    }
    return CompanyAnnualReport(**(values | changes))


def test_published_microsoft_report(reports_repo):
    microsoft = latest_company_report(reports_repo, "msft", " nasdaq ")
    assert microsoft is not None
    assert latest_company_report(reports_repo, "msft", "nyse") is None
    assert microsoft.period_start == date(2025, 7, 1)
    assert microsoft.period_end == date(2026, 6, 30)
    assert microsoft.revenue_growth_pct == pytest.approx((331_839 / 281_724 - 1) * 100)
    assert microsoft.operating_margin_pct == pytest.approx(155_237 / 331_839 * 100)
    assert microsoft.operating_cash_flow == 182_935_000_000
    assert microsoft.source_url == "https://www.microsoft.com/investor/reports/ar26/"


def test_reports_update_only_the_same_listing_and_year(reports_repo):
    report = _report()
    older = replace(report, period_start=date(2024, 7, 1), period_end=date(2025, 6, 30))
    other_exchange = replace(report, exchange="NYSE")
    for row in (older, other_exchange, report):
        save_company_report(reports_repo, row)
    corrected = replace(report, revenue=9000)
    save_company_report(reports_repo, corrected)
    assert latest_company_report(reports_repo, "XMPL", "NASDAQ") == corrected
    assert latest_company_report(reports_repo, "XMPL", "NYSE") == other_exchange
    assert older in load_company_reports(reports_repo)
    assert report not in load_company_reports(reports_repo)
    assert corrected.operating_margin_pct == pytest.approx(-600 / 9000 * 100)


def test_compare_matches_currency_sector_and_exact_fiscal_window(reports_repo):
    microsoft = latest_company_report(reports_repo, "MSFT", "NASDAQ")
    match = _report(sector="TECNOLÓGIA")
    for row in (
        match,
        _report(ticker="OTHER", sector="Energia"),
        _report(ticker="SHIFT", period_start=date(2025, 6, 29), period_end=date(2026, 6, 28)),
        _report(ticker="FOREX", currency="EUR"),
        _report(ticker="OLDER", period_start=date(2024, 7, 1), period_end=date(2025, 6, 30)),
    ):
        save_company_report(reports_repo, row)
    assert comparable_company_reports(reports_repo, microsoft) == (match,)
    assert comparable_company_reports(reports_repo, match) == (microsoft,)


@pytest.mark.parametrize(
    "changes",
    [
        {"ticker": "", "exchange": ""},
        {"source_url": "http://example.com/report"},
        {"source_url": "https://user@example.com/report"},
        {"source_url": "https://example.com:bad/report"},
        {"source_url": "https://example.com/re\tport"},
        {"prior_revenue": -1},
        {"operating_income": float("nan")},
        {"period_start": date(2026, 4, 1)},
    ],
)
def test_invalid_report_is_rejected(changes):
    with pytest.raises(ValueError):
        _report(**changes)


def test_missing_denominators_do_not_create_ratios_and_bad_setting_is_ignored(reports_repo):
    zero = _report(revenue=0, prior_revenue=0)
    assert zero.revenue_growth_pct is None
    assert zero.operating_margin_pct is None
    reports_repo.set_setting("company_report:NASDAQ:XMPL:2026-06-30", "{")
    assert latest_company_report(reports_repo, "XMPL", "NASDAQ") is None

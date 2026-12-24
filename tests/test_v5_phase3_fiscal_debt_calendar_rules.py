"""Comprehensive test suite for V5 Fase 3 (Fiscal Center PT, Debt Optimizer, Bill Calendar, Rule Manager Dry-Run, Unified Budgets)."""

from __future__ import annotations

import os
from datetime import date, timedelta
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("FINANCAS_PESSOAIS_TESTING", "1")

import pytest
from PySide6.QtWidgets import QApplication

from database.engine import FinanceDB
from database.repo import Repo
from services.change_journal import ChangeJournalService
from services.debt_optimizer import (
    DebtAccount,
    compare_avalanche_vs_snowball,
    simulate_portuguese_mortgage_euribor_shock,
)
from services.tax_center import (
    art78_global_deduction_cap,
    build_crypto_365_countdown,
    build_efatura_deductions_summary,
    compare_28pct_vs_englobamento,
)
from ui.components.bill_calendar import BillCalendarWidget, build_monthly_bill_events
from ui.components.charts.fiscal_debt import DebtPayoffChart, EfaturaProgressChart
from ui.core.theme import Theme


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def _make_repo(tmp_path: Path) -> Repo:
    db = FinanceDB(tmp_path / "phase3_test.db")
    return Repo(db)


# ---------------------------------------------------------------------------
# 1. Schema Migration v33 (holdings.historical_exchange_rate + dividends CRUD)
# ---------------------------------------------------------------------------


def test_schema_v33_migration_and_dividends_crud(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    try:
        assert repo.db.schema_version() == 34
        holding_cols = {str(r["name"]) for r in repo.q("PRAGMA table_info(holdings)")}
        assert "historical_exchange_rate" in holding_cols

        hid = repo.add_holding(
            "Apple Inc.",
            "Ações",
            "Degiro",
            1200.0,
            1000.0,
            "",
            currency="USD",
            exchange_rate=0.92,
            historical_exchange_rate=0.89,
            acquisition_date="2024-03-10",
            jurisdiction="US",
        )
        row = repo.q("SELECT historical_exchange_rate FROM holdings WHERE id=?", (hid,))[0]
        assert float(row["historical_exchange_rate"]) == pytest.approx(0.89, rel=1e-4)

        div_id = repo.add_dividend(
            asset_symbol="AAPL",
            payment_date="2026-05-15",
            gross_amount_eur=100.0,
            foreign_tax_withheld_eur=15.0,
            country_code="US",
            has_treaty_form=True,
            domestic_tax_withheld_eur=0.0,
            notes="Q2 dividend",
        )
        assert div_id > 0
        divs_2026 = repo.dividends(fiscal_year=2026)
        assert len(divs_2026) == 1
        assert divs_2026[0]["asset_symbol"] == "AAPL"
        assert divs_2026[0]["country_code"] == "US"
        assert float(divs_2026[0]["gross_amount_eur"]) == pytest.approx(100.0)
        assert repo.dividends(fiscal_year=2025) == []

        repo.delete_dividend(div_id)
        assert repo.dividends(fiscal_year=2026) == []
    finally:
        repo.close()


# ---------------------------------------------------------------------------
# 2. Portuguese Fiscal Center Engines (e-Fatura 2025/2026, Englobamento, Crypto)
# ---------------------------------------------------------------------------


def test_efatura_deductions_2025_vs_2026_and_statutory_caps() -> None:
    txs_2025 = [
        {"date": "2025-02-01", "amount": -6000.0, "category": "Habitação", "description": "Renda apartamento"},
        {"date": "2025-03-01", "amount": -1000.0, "category": "Supermercado", "description": "Pingo Doce"},
        {"date": "2025-04-01", "amount": -500.0, "category": "Saúde", "description": "Farmácia central"},
        {"date": "2025-05-01", "amount": -1000.0, "category": "Educação", "description": "Propina universidade"},
    ]
    txs_2026 = [dict(t, date=t["date"].replace("2025", "2026")) for t in txs_2025]

    res_2025 = build_efatura_deductions_summary(
        txs_2025,
        fiscal_year=2025,
        monoparental=False,
        ppr_age_band="under_35",
        ppr_manual_contribution_eur=2000.0,
        taxable_income_eur=25_000.0,
    )
    res_2026 = build_efatura_deductions_summary(
        txs_2026,
        fiscal_year=2026,
        monoparental=True,
        displaced_student=True,
        ppr_age_band="over_50",
        ppr_manual_contribution_eur=2000.0,
        taxable_income_eur=25_000.0,
    )

    b25 = {b.key: b for b in res_2025["buckets"]}
    b26 = {b.key: b for b in res_2026["buckets"]}

    # Statutory OE 2025 vs OE 2026 rent cap: 700 EUR (2025) vs 900 EUR (2026)
    assert b25["habitacao"].cap_eur == 700.0
    assert b25["habitacao"].deduction_eur == 700.0
    assert b26["habitacao"].cap_eur == 900.0
    assert b26["habitacao"].deduction_eur == 900.0

    # Monoparental DGF 45% up to 335 EUR vs standard 35% up to 250 EUR
    assert b25["gerais"].cap_eur == 250.0
    assert b26["gerais"].cap_eur == 335.0
    assert b26["gerais"].deduction_eur == 335.0

    # Displaced student education cap 1100 vs 800
    assert b25["educacao"].cap_eur == 800.0
    assert b26["educacao"].cap_eur == 1100.0

    # PPR caps by age band: <35 -> 400, >50 -> 300
    assert b25["ppr"].cap_eur == 400.0
    assert b26["ppr"].cap_eur == 300.0

    # Art. 78.º n.º 7 global ceiling: unlimited in 1st bracket, 1000 EUR at >= 80k
    assert art78_global_deduction_cap(8_000.0) is None
    assert art78_global_deduction_cap(90_000.0) == 1_000.0


def test_compare_28pct_vs_englobamento_and_crypto_365_clock() -> None:
    # Low taxable income (10k): progressive marginal rate < 28% -> Englobamento wins
    low = compare_28pct_vs_englobamento(
        taxable_income_eur=10_000.0,
        net_capital_gain_eur=2_000.0,
    )
    assert low["recommended_regime"] == "Englobamento"
    assert low["tax_englobamento_eur"] < low["tax_autonomous_28pct_eur"]

    # High taxable income (50k): marginal rate 44.6% > 28% -> 28% Autonomous wins
    high = compare_28pct_vs_englobamento(
        taxable_income_eur=50_000.0,
        net_capital_gain_eur=5_000.0,
    )
    assert high["recommended_regime"] == "Taxa Autónoma (28%)"
    assert high["tax_autonomous_28pct_eur"] == pytest.approx(1_400.0)
    assert high["tax_englobamento_eur"] > high["tax_autonomous_28pct_eur"]

    # Prior-year capital losses (Art. 55.º) ONLY deductible under Englobamento!
    with_losses = compare_28pct_vs_englobamento(
        taxable_income_eur=50_000.0,
        net_capital_gain_eur=5_000.0,
        prior_year_losses_eur=5_000.0,
    )
    assert with_losses["tax_autonomous_28pct_eur"] == pytest.approx(1_400.0)
    assert with_losses["tax_englobamento_eur"] == 0.0
    assert with_losses["recommended_regime"] == "Englobamento"

    # Crypto 365-day countdown
    today = date(2026, 6, 1)
    holdings = [
        {
            "name": "Bitcoin Cold",
            "asset_class": "Cripto manual",
            "value": 5000.0,
            "cost_basis": 3000.0,
            "acquisition_date": (today - timedelta(days=400)).isoformat(),
            "jurisdiction": "PT",
        },
        {
            "name": "Ethereum Spot",
            "asset_class": "Cripto manual",
            "value": 3000.0,
            "cost_basis": 2000.0,
            "acquisition_date": (today - timedelta(days=300)).isoformat(),
            "jurisdiction": "PT",
        },
        {
            "name": "BTC Offshore",
            "asset_class": "Cripto manual",
            "value": 2000.0,
            "cost_basis": 1000.0,
            "acquisition_date": (today - timedelta(days=500)).isoformat(),
            "jurisdiction": "KY",
        },
    ]
    clock = build_crypto_365_countdown(holdings, as_of=today)
    by_name = {r["name"]: r for r in clock}
    assert by_name["Bitcoin Cold"]["days_remaining"] == 0
    assert by_name["Bitcoin Cold"]["tax_if_sold_today_eur"] == 0.0
    assert by_name["Ethereum Spot"]["days_remaining"] == 65
    assert by_name["Ethereum Spot"]["tax_if_sold_today_eur"] == pytest.approx(280.0)
    assert by_name["BTC Offshore"]["is_offshore"] is True
    assert by_name["BTC Offshore"]["tax_if_sold_today_eur"] == pytest.approx(350.0)


# ---------------------------------------------------------------------------
# 3. Debt Payoff Optimizer & Portuguese Mortgage (CH) Euribor Shock
# ---------------------------------------------------------------------------


def test_debt_avalanche_beats_snowball_and_mortgage_euribor_shock() -> None:
    debts = [
        DebtAccount("Cartão Crédito", 4_000.0, 18.5, 120.0, "Cartão de crédito"),
        DebtAccount("Crédito Automóvel", 12_000.0, 7.5, 260.0, "Crédito automóvel"),
        DebtAccount("Pequeno Empréstimo", 1_800.0, 4.0, 90.0, "Outro"),
    ]
    comp = compare_avalanche_vs_snowball(debts, extra_monthly_payment=200.0)
    av = comp["avalanche"]
    sn = comp["snowball"]
    bl = comp["baseline"]

    assert av.converged and sn.converged and bl.converged
    assert av.total_interest_paid < sn.total_interest_paid < bl.total_interest_paid
    assert comp["interest_saved_vs_snowball"] > 0.0
    assert comp["interest_saved_vs_baseline"] > 0.0
    assert av.months_to_free < bl.months_to_free

    # Portuguese Mortgage (CH) Euribor shock + DL 74-A/2017 fee (0.5% var / 2.0% fix)
    var_res = simulate_portuguese_mortgage_euribor_shock(
        principal=150_000.0,
        remaining_years=25,
        current_euribor_pct=2.50,
        spread_pct=0.85,
        early_amortization_eur=10_000.0,
        is_variable_rate=True,
    )
    fix_res = simulate_portuguese_mortgage_euribor_shock(
        principal=150_000.0,
        remaining_years=25,
        current_euribor_pct=2.50,
        spread_pct=0.85,
        early_amortization_eur=10_000.0,
        is_variable_rate=False,
    )
    assert var_res["early_amortization_fee_pct"] == 0.5
    assert var_res["early_amortization_fee_eur"] == pytest.approx(50.0)
    assert fix_res["early_amortization_fee_pct"] == 2.0
    assert fix_res["early_amortization_fee_eur"] == pytest.approx(200.0)
    assert var_res["net_interest_saved_eur"] > fix_res["net_interest_saved_eur"] > 0.0
    assert len(var_res["shock_rows"]) == 6
    # +200 bps must significantly raise monthly payment vs Atual
    pmt_by_bps = {r.shock_bps: r.monthly_payment for r in var_res["shock_rows"]}
    assert pmt_by_bps[200] > pmt_by_bps[0] > pmt_by_bps[-100]


# ---------------------------------------------------------------------------
# 4. Dry-Run Category Rules & CategoryRuleManagerDialog (Zero DB mutation on preview)
# ---------------------------------------------------------------------------


def test_category_rules_dry_run_and_dialog_undoable_apply(tmp_path: Path, qapp) -> None:
    from ui.rule_manager_dialog import CategoryRuleManagerDialog

    repo = _make_repo(tmp_path)
    try:
        tx1 = repo.add_transaction("2026-04-02", "Pingo Doce Telheiras", -48.50, "Outros", "Conta principal", "expense")
        tx2 = repo.add_transaction("2026-04-05", "EDP Comercial Energia", -65.00, "Outros", "Conta principal", "expense")
        repo.add_category_rule("Pingo Doce", "Supermercado", [])

        # 1. Dry-run preview MUST NOT mutate database
        preview = repo.preview_category_rules()
        assert preview["changed_ids"] == [tx1]
        match, = preview["sample_rows"]
        assert match["id"] == tx1
        assert match["old_category"] == "Diversos"
        assert match["new_category"] == "Supermercado"
        row_after_preview = repo.q("SELECT category FROM transactions WHERE id=?", (tx1,))[0]
        assert row_after_preview["category"] == "Diversos"

        # 2. Draft rule preview (EDP) works without saving to DB
        draft = repo.preview_category_rules(keyword="EDP", category="Casa")
        assert draft["changed_ids"] == [tx2] and draft["sample_rows"][0]["id"] == tx2

        # 3. Dialog runs Dry-Run and applies inside ChangeJournal (undoable!)
        journal = ChangeJournalService(repo)
        dlg = CategoryRuleManagerDialog(
            repo,
            change_journal_service=journal,
        )
        try:
            assert dlg.preview_table.rowCount() == 1
            assert dlg.apply_btn.isEnabled()
            applied = dlg.apply_rules_now()
            assert applied == 1
            assert repo.q("SELECT category FROM transactions WHERE id=?", (tx1,))[0]["category"] == "Supermercado"
            # Undo via ChangeJournal restores "Diversos"!
            assert journal.undo_latest()
            assert repo.q("SELECT category FROM transactions WHERE id=?", (tx1,))[0]["category"] == "Diversos"
        finally:
            dlg.close()
            dlg.deleteLater()
    finally:
        repo.close()


# ---------------------------------------------------------------------------
# 5. Native QPainter 2.0 Charts & 7x5 Bill Calendar Rendering + Privacy Mode
# ---------------------------------------------------------------------------


def test_phase3_charts_and_bill_calendar_render_cleanly(qapp) -> None:
    events = build_monthly_bill_events(
        2026,
        2,  # February (28 days) tests day-31 clamping!
        scheduled_payments=[
            {"name": "Renda Casa", "amount": 850.0, "category": "Habitação", "debit_day": 31, "start_date": "2025-01-01", "months_total": 0},
        ],
        subscriptions=[
            {"name": "Netflix", "amount": 15.99, "category": "Subscrições", "renewal_day": 14, "period": "Mensal", "active": 1},
            {"name": "Pausada", "amount": 9.99, "category": "Subscrições", "renewal_day": 14, "period": "Mensal", "active": 0},
        ],
    )
    assert 28 in events and events[28][0]["name"] == "Renda Casa"
    assert 14 in events and len(events[14]) == 1 and events[14][0]["name"] == "Netflix"

    for dark, privacy in ((False, False), (True, False), (True, True)):
        theme = Theme(dark=dark, privacy=privacy)

        ef_chart = EfaturaProgressChart(lambda t=theme: t)
        ef_chart.resize(760, 320)
        ef_summary = build_efatura_deductions_summary(
            [{"date": "2026-02-10", "amount": -600.0, "category": "Saúde", "description": "Clínica"}],
            fiscal_year=2026,
            ppr_manual_contribution_eur=1000.0,
        )
        ef_chart.set_data(ef_summary)
        assert not ef_chart.grab().isNull()
        assert not getattr(ef_chart, "_paint_error", "")
        ef_chart.deleteLater()

        debt_chart = DebtPayoffChart(lambda t=theme: t)
        debt_chart.resize(760, 320)
        debt_chart.set_data(
            compare_avalanche_vs_snowball(
                [
                    DebtAccount("Cartão", 3000.0, 19.0, 100.0),
                    DebtAccount("Auto", 9000.0, 7.0, 220.0),
                ],
                extra_monthly_payment=150.0,
            )
        )
        assert not debt_chart.grab().isNull()
        assert not getattr(debt_chart, "_paint_error", "")
        debt_chart.deleteLater()

        cal = BillCalendarWidget(lambda t=theme: t)
        cal.resize(900, 560)
        cal.set_month(2026, 2)
        cal.set_data(
            [{"name": "Renda Casa", "amount": 850.0, "category": "Habitação", "debit_day": 31, "start_date": "2025-01-01", "months_total": 0}],
            [{"name": "Netflix", "amount": 15.99, "category": "Subscrições", "renewal_day": 14, "period": "Mensal", "active": 1}],
        )
        assert not cal.grab().isNull()
        if privacy:
            assert "•••••" in cal.month_total_badge.text()
        cal.deleteLater()


# ---------------------------------------------------------------------------
# 6. Full Dialog & Page Integration (PortugueseTaxDialog 4 tabs, PortfolioPage Debt, BudgetsPage Unified)
# ---------------------------------------------------------------------------


def test_portuguese_tax_dialog_4_tabs_end_to_end(tmp_path: Path, qapp) -> None:
    from ui.dialogs import PortugueseTaxDialog

    repo = _make_repo(tmp_path)
    try:
        repo.add_holding(
            "Bitcoin",
            "Cripto manual",
            "Kraken",
            4500.0,
            2500.0,
            "",
            acquisition_date=(date.today() - timedelta(days=200)).isoformat(),
            jurisdiction="PT",
        )
        repo.add_transaction(
            f"{date.today().year}-02-15",
            "Farmácia Sá da Bandeira",
            -250.0,
            "Saúde",
            "Conta principal",
            "expense",
        )
        repo.add_dividend(
            asset_symbol="MSFT",
            payment_date=f"{date.today().year}-03-20",
            gross_amount_eur=200.0,
            foreign_tax_withheld_eur=30.0,
            country_code="US",
            has_treaty_form=True,
        )

        dlg = PortugueseTaxDialog(repo)
        try:
            assert dlg.tax_tabs.count() == 4
            assert dlg.table.rowCount() == 1
            assert dlg.crypto_clock_table.rowCount() == 1
            assert dlg.div_table.rowCount() == 1
            assert dlg._efatura_summary["transactions_scanned"] >= 1
            assert dlg._dividends_summary["total_tax_credit_art81"] == pytest.approx(30.0)
            assert dlg._dividends_summary["total_net_portuguese_tax_payable"] == pytest.approx(26.0)
            # Switch through every tab cleanly
            for idx in range(4):
                dlg.tax_tabs.setCurrentIndex(idx)
                assert not dlg.grab().isNull()
        finally:
            dlg.close()
            dlg.deleteLater()
    finally:
        repo.close()

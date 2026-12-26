"""Figures that agree everywhere and the daily tasks built on them."""

from __future__ import annotations

import os
from datetime import date, timedelta
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from database.engine import FinanceDB
from database.repo import Repo
from services.alert_center import collect_alerts, shown_alerts, warranties_to_check
from services.analytics import AnalyticsService
from services.change_journal import ChangeJournalService
from services.imports import ImportService
from services.payments import PaymentsService
from services.quick_entry import parse_entry
from services.reimbursements import ReimbursementsService
from services.spending_allowance import current_allowance, spending_allowance
from services.tax_center import _classify_efatura_expense, build_efatura_deductions_summary
from ui.components.icon_text import IconButton, IconTitle
from ui.components.line_icons import split_icon
from utils.helpers import decimal_commas, period_so_far, rolling_month_window

TODAY = date.today()
ISO = TODAY.isoformat()
MAIN = "Conta principal"


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def repo(tmp_path):
    database = FinanceDB(tmp_path / "figures.sqlite3")
    yield Repo(database)
    database.conn.close()


@pytest.fixture
def journal(repo):
    return ChangeJournalService(repo)


@pytest.fixture
def payments(repo, journal):
    return PaymentsService(repo, journal)


def spend(repo, amount, category="Restaurantes", day=ISO, name="Jantar", tags=""):
    return repo.add_transaction_with_meta(
        day, name, amount, category, MAIN, "", tags=tags, payment_date=day, purchase_date=day
    )


def balance(repo, name=MAIN):
    return round(
        next(a["balance"] for a in repo.account_balances() if a["account"] == name), 2
    )


# -- balances ---------------------------------------------------------------
def test_what_is_spent_after_stating_todays_balance_counts(repo):
    spend(repo, -20)  # already in the balance the user reads at the bank
    repo.set_financial_account_reference(MAIN, 1000, ISO, balance_known=True)
    assert balance(repo) == 1000
    spend(repo, -12.5)
    assert balance(repo) == 987.5


def test_a_past_balance_is_the_one_of_the_end_of_that_day(repo):
    yesterday = (TODAY - timedelta(days=1)).isoformat()
    repo.set_financial_account_reference(MAIN, 500, yesterday, balance_known=True)
    spend(repo, -10, day=yesterday)
    assert balance(repo) == 500


# -- periods ----------------------------------------------------------------
def test_periods_are_whole_months_that_stop_today():
    assert rolling_month_window(date(2026, 12, 26), 3)[0] == date(2026, 10, 1)
    assert period_so_far("2026-12-01", "2026-12-31", date(2026, 12, 26)) == (
        "2026-12-01", "2026-12-26",
    )
    assert period_so_far("2027-01-01", "2027-01-31", date(2026, 12, 26))[1] == "2027-01-31"
    assert decimal_commas("Nota 3.5. Objetivo: 3–6.") == "Nota 3,5. Objetivo: 3–6."


def test_merchants_without_a_name_are_not_added_together(repo):
    spend(repo, -10, name="Padaria")
    spend(repo, -30, name="Farmácia")
    rows = AnalyticsService(repo).merchant_pareto(ISO, ISO)["rows"]
    assert {row["merchant"]: row["total"] for row in rows} == {"Padaria": 10, "Farmácia": 30}


# -- money that comes back --------------------------------------------------
def test_money_paid_back_lowers_the_expense_and_can_be_undone(repo, journal):
    dinner = spend(repo, -90)
    repo.save_transaction_splits(dinner, [("Restaurantes", 50), ("Lazer", 50)])
    wallet = ReimbursementsService(repo)
    wallet.create(dinner, 60, counterpart="Ana")
    before = repo.cash_balance(ISO)
    assert [(p["name"], p["amount"]) for p in wallet.by_person()] == [("Ana", 60.0)]

    assert wallet.settle("ana", journal) == 1
    totals = repo.totals_for_payment_period(ISO, ISO)
    assert (totals["income"], totals["expenses"]) == (0, 30)
    spent = {name: total for name, total, _c in repo.top_categories_payment_period(ISO, ISO)}
    assert spent == {"Restaurantes": 15, "Lazer": 15}
    assert repo.cash_balance(ISO) == before + 60
    assert wallet.by_person() == []

    journal.undo_latest()
    assert repo.totals_for_payment_period(ISO, ISO)["expenses"] == 90
    assert wallet.by_person()[0]["amount"] == 60


# -- what can be spent ------------------------------------------------------
def test_unmarked_rent_and_spending_without_a_limit_leave_less():
    day = date(2026, 12, 26)
    plan = [
        {"budget": 1000, "spent": 500, "previous_spend": 900},
        {"budget": 0, "spent": 200, "previous_spend": 100},
    ]
    assert spending_allowance(5000, [], plan, day).budget_left == 300
    # One limit for one habit is not a plan for the whole month.
    habit = [
        {"budget": 100, "spent": 40, "previous_spend": 80},
        {"budget": 0, "spent": 900, "previous_spend": 1000},
    ]
    assert spending_allowance(5000, [], habit, day).budget_left == 60
    assert spending_allowance(2000, [], [], day, unmarked_bills=1110).cash_left == 890


def test_savings_are_not_money_to_spend(repo):
    repo.create_account("Poupança")
    repo.set_account_kind("Poupança", "savings")
    repo.set_financial_account_reference("Poupança", 5000, ISO, balance_known=True)
    repo.set_financial_account_reference(MAIN, 100, ISO, balance_known=True)
    assert current_allowance(AnalyticsService(repo)).balance == 100


# -- alarms and grade -------------------------------------------------------
def test_the_usual_rent_is_not_an_unusual_expense(repo):
    for back in range(5):
        day = (TODAY - timedelta(days=30 * back + 1)).isoformat()
        spend(repo, -980, "Casa e contas", day, "Renda")
        spend(repo, -60, "Casa e contas", day, "Luz")
        spend(repo, -30, "Casa e contas", day, "Internet")
    spend(repo, -900, "Casa e contas", ISO, "Obras")
    names = {
        alert["search"]
        for alert in AnalyticsService(repo).detect_financial_anomalies(TODAY)
        if alert["kind"] == "spike"
    }
    assert names == {"Obras"}


def test_the_grade_only_compares_what_is_known_in_both_months(repo):
    for back in range(1, 4):
        day = (TODAY.replace(day=1) - timedelta(days=30 * back)).isoformat()
        spend(repo, -500, day=day)
        spend(repo, 1000, "Rendimentos", day, "Salário")
    score = AnalyticsService(repo).detailed_financial_score(ISO[:7])
    assert not any(cause["key"] == "debt" for cause in score["causes"])


# -- scheduled --------------------------------------------------------------
def test_yearly_bills_are_spread_and_settled_once(repo, payments):
    entry = repo.add_scheduled_payment("Seguro", "Transporte", "", 600, MAIN, "", ISO, TODAY.day, 0)
    repo.set_scheduled_interval(entry, 12)
    row = repo.scheduled_payment_by_id(entry)
    assert payments.due_date_for_payment(row, 1).year == TODAY.year + 1
    assert payments.yearly_bills() == [{"name": "Seguro", "amount": 600.0, "monthly": 50.0}]
    movement = repo.transaction_by_id(payments.settle_next(entry))
    assert (movement["amount"], movement["date"]) == (-600, ISO)
    assert payments.generate_due_scheduled_payments(TODAY + timedelta(days=40)) == 0
    with pytest.raises(ValueError):
        repo.set_scheduled_interval(entry, 5)


def test_an_instalment_lowers_the_debt_and_undo_restores_it(repo, payments, journal):
    repo.add_liability("Casa", "Crédito habitação", "", 100_000, 3.0, 450)
    loan = repo.liabilities()[0]["id"]
    entry = repo.add_scheduled_payment("Prestação", "Casa e contas", "", 450, MAIN, "", ISO, TODAY.day, 0)
    repo.set_loan_payment(entry, loan)
    payments.settle_next(entry)
    assert repo.liability_by_id(loan)["balance"] == 99_800  # 250 € were interest
    journal.undo_latest()
    assert repo.liability_by_id(loan)["balance"] == 100_000


def test_a_limit_can_be_undone(repo, journal):
    key = {"month": ISO[:7], "category": "Lazer"}
    before = repo.category_budget("Lazer", ISO[:7])
    journal.run_with_settings(
        "monthly_category_budgets", key,
        lambda: repo.set_category_budget("Lazer", 999, ISO[:7]), label="Orçamento",
    )
    assert repo.category_budget("Lazer", ISO[:7]) == 999
    journal.undo_latest()
    assert repo.category_budget("Lazer", ISO[:7]) == before


# -- import and quick entry -------------------------------------------------
def test_a_statement_goes_to_the_chosen_account_with_known_categories(repo):
    repo.create_account("Banco Dois")
    spend(repo, -5, "Lazer", name="Quiosque")
    service = ImportService(repo, None)
    rows = [
        {"Data": "2026-12-01", "Descrição": "Quiosque", "Valor": "-3,00"},
        {"Data": "2026-12-02", "Descrição": "Coisa rara", "Valor": "-4,00"},
        {"Data": "2026-12-03", "Descrição": "Coisa rara", "Valor": "-6,00"},
    ]
    mapping = {"date": "Data", "desc": "Descrição", "amount": "Valor", "into_account": "Banco Dois"}
    batch = service.review_batch(rows, mapping).suggestions_accepted()
    batch = service.choose_category(batch, "coisa rara", "Saúde")
    result = service.import_reviewed_batch(batch)
    saved = repo.q(
        "SELECT category, account FROM transactions WHERE id IN (%s) ORDER BY date"
        % ",".join(map(str, result.created_ids))
    )
    assert [tuple(row) for row in saved] == [
        ("Lazer", "Banco Dois"), ("Saúde", "Banco Dois"), ("Saúde", "Banco Dois"),
    ]


def test_quick_entry_understands_days():
    saturday = date(2026, 12, 26)
    assert parse_entry("jantar 30 euros sexta", saturday).day == date(2026, 12, 25)
    assert parse_entry("consulta 40 amanhã", saturday).day == date(2026, 12, 27)
    place = parse_entry("quinta da Rosa 12,50", saturday)
    assert (place.description, place.day) == ("Quinta da Rosa", saturday)


# -- tags, IRS and warranties -----------------------------------------------
def test_a_trip_is_added_up_by_its_tag(repo):
    spend(repo, -90, tags="Lisboa, férias")
    spend(repo, -200, "Lazer", name="Hotel", tags="lisboa")
    spend(repo, -7)
    rows = repo.dynamic_grouped("2000-01-01", ISO, "Etiqueta")
    assert {row["key"]: (row["total"], row["movements"]) for row in rows} == {
        "lisboa": (290, 2), "férias": (90, 1),
    }
    assert "férias" in repo.known_tags()


def test_irs_limits_follow_the_year_and_skip_what_is_not_an_expense():
    rent = [{"date": "2027-01-05", "amount": -9000, "category": "Casa", "description": "Renda"}]
    caps = {
        year: next(
            b.cap_eur
            for b in build_efatura_deductions_summary(rent, fiscal_year=year)["buckets"]
            if b.key == "habitacao"
        )
        for year in (2026, 2027)
    }
    assert caps == {2026: 900, 2027: 1000}
    for name in ("Levantamento", "IMI", "Comissão do banco", "MB WAY Ana", "Prestação da casa"):
        assert _classify_efatura_expense("Diversos", name) == ""
    assert _classify_efatura_expense("Lazer", "Teatro") == "iva_fatura"


def test_a_warranty_about_to_end_is_an_alert(repo, tmp_path):
    movement = spend(repo, -300, "Diversos", name="Máquina")
    repo.add_transaction_attachment(
        transaction_id=movement, file_name="fatura.pdf", stored_name="fatura.pdf",
        stored_path=str(tmp_path / "fatura.pdf"), original_path="", file_type="pdf",
        description="", supplier="", invoice_date="", total_amount=0,
    )
    document = repo.document_attachments()[0]["id"]
    repo.set_warranty(document, (TODAY + timedelta(days=10)).isoformat())
    ending = warranties_to_check(repo, TODAY)
    assert [item["name"] for item in ending] == ["Máquina"]

    quiet = SimpleNamespace(financial_alert_center=lambda _day: [])
    review = SimpleNamespace(
        administrative_items=lambda **_k: [], visible_alerts=lambda alerts: list(alerts)
    )
    alerts = collect_alerts(quiet, review, TODAY, unsorted=8, overdue=1, warranties=ending)
    assert [a["title"] for a in alerts] == [
        "Pagamentos em atraso", "Garantia a acabar", "Movimentos por categorizar",
    ]
    repo.save_dismissed_financial_alerts([alerts[0]["key"]])
    assert len(shown_alerts(repo, review, alerts)) == 2
    repo.set_warranty(document, "")
    assert warranties_to_check(repo, TODAY) == []


# -- icons ------------------------------------------------------------------
def test_labels_show_a_line_icon_and_keep_their_text(qapp):
    assert split_icon("🏠  Início") == ("home", "Início")
    assert split_icon("Início") == ("", "Início")
    button = IconButton("🏠  Início")
    button.grab()
    assert button.text() == "🏠  Início" and not button.icon().isNull()
    assert "🏠" not in super(IconButton, button).text()
    alone = IconButton("🔔")
    assert super(IconButton, alone).text() == ""
    title = IconTitle("🧾 IRS")
    assert title.text() == "🧾 IRS" and super(IconTitle, title).text() == "IRS"

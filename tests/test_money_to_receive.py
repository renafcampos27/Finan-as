"""Scheduled income, the notices of the day before and the short forms."""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QDate
from PySide6.QtWidgets import QApplication, QWidget

from database.engine import FinanceDB
from database.repo import Repo
from services.cashflow_forecast import CashflowForecastService
from services.payments import PaymentsService
from ui.components.bill_calendar import build_monthly_bill_events
from ui.desktop_notices import DesktopNotices, notice_text
from ui.dialogs import HoldingDialog, ScheduledPaymentDialog, TransactionDialog
from utils.helpers import eur

TODAY = date(2026, 12, 22)


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def repo(tmp_path):
    database = FinanceDB(tmp_path / "receive.sqlite3")
    yield Repo(database)
    database.conn.close()


@pytest.fixture
def payments(repo):
    return PaymentsService(repo)


def salary(repo, start="2026-12-23", months=0, amount=1500.0):
    return repo.add_scheduled_payment(
        "Salário", "Rendimentos", "", amount, "Conta principal", "", start,
        int(start[8:]), months, kind="income",
    )


def rent(repo, start="2026-12-23"):
    return repo.add_scheduled_payment(
        "Renda", "Habitação", "", 600, "Conta principal", "", start, int(start[8:]), 0
    )


def test_income_is_posted_as_money_in_and_bills_as_money_out(repo, payments):
    salary(repo)
    rent(repo)
    assert payments.generate_due_scheduled_payments(date(2026, 12, 23)) == 2
    amounts = {r["description"]: r["amount"] for r in repo.q("SELECT * FROM transactions")}
    assert amounts == {"Salário": 1500.0, "Renda": -600.0}
    assert payments.generate_due_scheduled_payments(date(2026, 12, 23)) == 0


def test_editing_a_scheduled_income_keeps_it_as_income(repo):
    entry = salary(repo)
    repo.update_scheduled_payment(
        entry, "Ordenado", "Rendimentos", "", 1600, "Conta principal", "",
        "2026-12-23", 23, 0,
    )
    row = repo.scheduled_payment_by_id(entry)
    assert (row["flow_kind"], row["category"], row["amount"]) == (
        "income", "Rendimentos", 1600.0,
    )


def test_an_imported_salary_is_recognised_by_its_category(repo, payments):
    salary(repo)
    repo.add_transaction("2026-12-22", "TRF EMPRESA LDA", 1500, "Rendimentos", "Conta principal")
    assert payments.generate_due_scheduled_payments(date(2026, 12, 23)) == 0
    assert payments.last_generation_report["recognised"] == 1
    assert len(repo.q("SELECT id FROM transactions")) == 1


def test_forecast_counts_a_planned_salary_once(repo, payments):
    for month in ("09", "10", "11"):
        repo.add_transaction(
            f"2026-{month}-23", "TRF EMPRESA LDA", 1500, "Rendimentos", "Conta principal"
        )
    forecast = CashflowForecastService(repo, payments)
    guessed = forecast.cashflow_calendar_forecast(30, TODAY)["events"]
    assert [event["source"] for event in guessed] == ["recurring_income"]
    salary(repo)
    events = forecast.cashflow_calendar_forecast(30, TODAY)["events"]
    assert [(event["source"], event["amount"]) for event in events] == [
        ("scheduled_income", 1500.0)
    ]


def test_income_is_not_a_commitment(repo, payments):
    salary(repo)
    rent(repo)
    timeline = CashflowForecastService(repo, payments).fixed_commitments_evolution(3, TODAY)
    assert {event["name"] for event in timeline["events"]} == {"Renda"}
    by_day = build_monthly_bill_events(2026, 12, repo.scheduled_payments(), [])
    assert {event["name"]: event["kind"] for event in by_day[23]} == {
        "Salário": "income", "Renda": "scheduled",
    }


def test_due_soon_lists_both_ways(repo, payments):
    salary(repo)
    rent(repo)
    items = payments.due_soon(TODAY, within_days=1)
    assert [(i["name"], i["income"], i["days"]) for i in items] == [
        ("Renda", False, 1), ("Salário", True, 1),
    ]
    assert payments.due_soon(date(2026, 12, 10), within_days=1) == []
    title, text = notice_text(items, privacy=False)
    assert text.splitlines()[0] == f"Amanhã sai Renda: {eur(600)}"
    assert text.splitlines()[1] == f"Amanhã recebes Salário: {eur(1500)}"
    hidden = notice_text(items, privacy=True)[1]
    assert "Renda" not in hidden and "600" not in hidden


def test_notice_comes_once_a_day_and_only_in_the_background(qapp, repo, payments, monkeypatch):
    class Window(QWidget):
        active = True

        def isActiveWindow(self):
            return self.active

    window = Window()
    window.repo, window.payments_service = repo, payments
    window.theme = SimpleNamespace(privacy=False)
    rent(repo)
    notices = DesktopNotices(window)
    shown: list = []
    monkeypatch.setattr(notices, "_show", lambda items: shown.append(items) or True)
    assert not notices.check(TODAY)
    window.active = False
    assert notices.check(TODAY)
    assert not notices.check(TODAY)
    notices.set_enabled(False)
    assert not notices.check(date(2026, 12, 23))
    assert len(shown) == 1
    notices.stop()


def test_income_form_starts_as_a_monthly_entry(qapp, repo):
    owner = QWidget()
    form = ScheduledPaymentDialog(repo, owner, income=True)
    names = {form.category.itemText(i) for i in range(form.category.count())}
    assert "Rendimentos" in names and "Habitação" not in names
    assert (form.get_data()["kind"], form.get_data()["months"]) == ("income", 0)
    form.repeat.setCurrentIndex(form.repeat.findData(-1))
    assert form.get_data()["months"] == 12
    form.repeat.setCurrentIndex(form.repeat.findData(1))
    assert form.get_data()["months"] == 1


def test_movement_form_is_short_and_dates_go_together(qapp, repo):
    form = TransactionDialog(repo)
    assert not form.notes.isVisibleTo(form)
    assert not form.account.isVisibleTo(form)  # a single account: nothing to choose
    form.payment_date.setDate(QDate(2026, 12, 3))
    assert form.extended_data()["purchase_date"] == "2026-12-03"
    form.purchase_date.setDate(QDate(2026, 12, 1))
    form.payment_date.setDate(QDate(2026, 12, 5))
    assert form.extended_data()["purchase_date"] == "2026-12-01"
    assert form.extended_data()["payment_method"] == ""


def test_account_shows_when_there_is_more_than_one(qapp, repo):
    repo.create_account("Poupança")
    form = TransactionDialog(repo)
    assert form.account.isVisibleTo(form)


def test_editing_opens_the_details_only_when_there_are_some(qapp, repo):
    plain = repo.add_transaction("2026-12-01", "Café", -1, "Restaurantes", "Conta principal")
    noted = repo.add_transaction(
        "2026-12-01", "Jantar", -20, "Restaurantes", "Conta principal", "aniversário"
    )
    for movement, opened in ((plain, False), (noted, True)):
        form = TransactionDialog(repo, None, row=repo.transaction_by_id(movement))
        assert form.details_btn.isChecked() is opened


def test_investment_form_hides_the_rate_in_euros_and_keeps_dates(qapp, repo):
    owner = QWidget()
    owner.repo = repo
    form = HoldingDialog(owner)
    assert not form.account.isVisibleTo(form)
    form.details_btn.setChecked(True)
    assert not form.exchange_rate.isVisibleTo(form)
    form.currency.setCurrentText("USD")
    assert form.exchange_rate.isVisibleTo(form)
    assert form.get_data()["valuation_date"] == form.get_data()["acquisition_date"] == ""
    form.valuation_date.setDate(QDate(2026, 11, 30))
    form.acquisition_date.setDate(QDate(2024, 2, 29))
    data = form.get_data()
    assert (data["valuation_date"], data["acquisition_date"]) == ("2026-11-30", "2024-02-29")

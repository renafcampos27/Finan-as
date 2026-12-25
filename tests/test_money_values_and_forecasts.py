"""Amounts are saved as typed and forecasts do not repeat what is already paid."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import pytest

from database.engine import FinanceDB
from database.repo import Repo
from services.analytics import AnalyticsService
from services.change_journal import ChangeJournalService
from services.debt_optimizer import DebtAccount, compare_avalanche_vs_snowball
from services.payments import PaymentsService
from services.tax_center import (
    _classify_efatura_expense,
    build_crypto_365_countdown,
    build_efatura_deductions_summary,
)

ACCOUNT = "Conta principal"
TODAY = date(2026, 12, 24)


@pytest.fixture
def repo(tmp_path: Path):
    database = FinanceDB(tmp_path / "valores.sqlite3")
    yield Repo(database)
    database.conn.close()


@pytest.fixture
def payments(repo):
    return PaymentsService(repo)


@pytest.fixture
def analytics(repo, payments):
    return AnalyticsService(repo, payments)


def _spend(repo, day: str, name: str, amount: float, category: str = "Casa e contas") -> int:
    return repo.add_transaction(day, name, -abs(amount), category, ACCOUNT)


def _schedule(repo, name="Renda", amount=600.0, start="2026-07-05", day=5, months=0) -> int:
    return repo.add_scheduled_payment(
        name, "Casa e contas", "", amount, ACCOUNT, "", start, day, months
    )


def _change_day(repo, payment_id: int, day: int) -> None:
    row = repo.scheduled_payment_by_id(payment_id)
    repo.update_scheduled_payment(
        payment_id, row["name"], row["category"], "", row["amount"], ACCOUNT, "",
        row["start_date"], day, row["months_total"],
    )


# --- 1 and 2: typing amounts ----------------------------------------------


@pytest.fixture
def qapp():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


@pytest.mark.parametrize(
    ("typed", "value"),
    [
        ("1.500", 1500), ("1.234,56", 1234.56), ("1.234.567,89", 1234567.89),
        ("10.000", 10000), ("1500,50", 1500.5), ("3.14", 3.14), ("12.5", 12.5),
        ("100.01", 100.01), ("0.50", 0.5),
    ],
)
def test_typed_amount_is_the_amount_saved(qapp, typed, value):
    from PySide6.QtTest import QTest

    from ui.core.widgets import EuroSpinBox

    box = EuroSpinBox()
    box.setRange(0, 100_000_000)
    box.setSuffix(" €")
    box.selectAll()
    QTest.keyClicks(box.lineEdit(), typed)
    box.interpretText()
    assert box.value() == pytest.approx(value)
    box.close()


def test_correcting_the_cents_does_not_become_thousands(qapp):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from ui.core.widgets import EuroSpinBox

    box = EuroSpinBox()
    box.setRange(0, 1_000_000)
    box.selectAll()
    QTest.keyClicks(box.lineEdit(), "1.5")
    QTest.keyClick(box.lineEdit(), Qt.Key.Key_Backspace)
    QTest.keyClicks(box.lineEdit(), "75")
    box.interpretText()
    assert box.value() == pytest.approx(1.75)
    box.close()


@pytest.mark.parametrize("typed", [None, "0"])
def test_movement_without_amount_is_refused(qapp, repo, monkeypatch, typed):
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QDialog, QMessageBox

    from ui.dialogs import TransactionDialog

    warnings: list[str] = []
    monkeypatch.setattr(
        QMessageBox, "warning", staticmethod(lambda *args, **_kw: warnings.append(args[2]))
    )
    dialog = TransactionDialog(repo, None)
    dialog.desc.setText("Sem valor")
    if typed:
        dialog.amount.selectAll()
        QTest.keyClicks(dialog.amount.lineEdit(), typed)
    dialog.accept()
    assert dialog.result() != QDialog.DialogCode.Accepted
    assert "não pode ser zero" in warnings[-1]
    dialog.close()


# --- 3 and 4: scheduled payments ------------------------------------------


@pytest.mark.parametrize("new_day", [1, 8, 28])
def test_changing_the_debit_day_does_not_repeat_paid_months(repo, payments, new_day):
    payment = _schedule(repo)
    assert payments.generate_due_scheduled_payments(TODAY) == 6
    _change_day(repo, payment, new_day)
    assert payments.generate_due_scheduled_payments(TODAY) == 0
    # The next month is still charged, on the new day.
    assert payments.generate_due_scheduled_payments(date(2027, 1, 29)) == 1


def test_month_end_moved_by_a_weekend_is_still_that_month(repo, payments):
    # 31 January 2026 is a Saturday, so the charge is posted on 2 February.
    payment = _schedule(repo, start="2026-01-31", day=31)
    assert payments.generate_due_scheduled_payments(date(2026, 2, 3)) == 1
    _change_day(repo, payment, 10)
    assert payments.generate_due_scheduled_payments(date(2026, 2, 12)) == 1
    assert [row["date"] for row in repo.q("SELECT date FROM transactions ORDER BY date")] == [
        "2026-02-02", "2026-02-10",
    ]


def test_instalments_do_not_finish_early_after_a_change(repo, payments):
    payment = _schedule(repo, months=12)
    payments.generate_due_scheduled_payments(TODAY)
    _change_day(repo, payment, 8)
    payments.generate_due_scheduled_payments(TODAY)
    row = repo.scheduled_payment_by_id(payment)
    assert (row["months_paid"], row["active"]) == (6, 1)


def test_rent_already_in_the_statement_is_recognised(repo, payments, analytics):
    _schedule(repo)
    for month in range(7, 13):
        # Banks write the name their own way, on a nearby day, uncategorised.
        _spend(repo, f"2026-{month:02d}-03", "TRF RENDA CASA", 600, "Diversos")

    summary = analytics.cashflow_calendar_forecast(30, TODAY)["summaries"]["30"]
    assert summary["known_commitments"] == pytest.approx(600)
    assert summary["overdue_count"] == 0

    assert payments.generate_due_scheduled_payments(TODAY) == 0
    assert payments.last_generation_report["recognised"] == 6
    assert repo.movement_count() == 6
    assert payments.generate_due_scheduled_payments(TODAY) == 0


def test_recognised_payments_are_kept_with_the_undo_journal(repo):
    payments = PaymentsService(repo, ChangeJournalService(repo))
    payment = _schedule(repo, start="2026-11-05")
    _spend(repo, "2026-11-05", "Renda", 600)
    assert payments.generate_due_scheduled_payments(TODAY) == 1
    assert repo.scheduled_payment_occurrence_count(payment) == 2


@pytest.mark.parametrize(
    ("name", "amount", "day"),
    [("Prenda", 600, "2026-12-05"), ("Renda", 450, "2026-12-05"), ("Renda", 600, "2026-11-10")],
)
def test_other_movements_are_not_taken_for_the_payment(repo, payments, name, amount, day):
    _schedule(repo, start="2026-12-05")
    _spend(repo, day, name, amount)
    assert payments.generate_due_scheduled_payments(TODAY) == 1


def test_one_movement_pays_only_one_month(repo, payments):
    _schedule(repo, start="2026-11-05")
    _spend(repo, "2026-11-20", "Renda", 600)
    _spend(repo, "2026-12-04", "Renda", 600)
    assert payments.generate_due_scheduled_payments(TODAY) == 1


def test_commitments_list_shows_a_payment_never_posted(repo, analytics):
    _schedule(repo, start="2025-01-05")
    events = analytics.recurring_commitment_timeline(3, TODAY)["events"]
    dates = [event["date"] for event in events if event["source"] == "scheduled"]
    assert dates == ["2027-01-05", "2027-02-05", "2027-03-05"]


# --- 5: paying a subscription early ---------------------------------------


@pytest.mark.parametrize(
    ("period", "due", "expected"),
    [
        ("Mensal", "2027-01-05", date(2027, 2, 5)),
        ("Anual", "2027-01-05", date(2028, 1, 5)),
        ("Mensal", "2026-12-24", date(2027, 1, 24)),
        ("Anual", "2026-11-30", date(2027, 11, 30)),
    ],
)
def test_payment_settles_the_right_renewal(repo, payments, period, due, expected):
    repo.add_subscription(
        "Net", 15, "Subscrições", int(due[-2:]), period, next_renewal_date=due
    )
    row = repo.subscriptions()[0]
    assert payments.next_due_after_payment(row, TODAY) == expected


def test_early_payment_is_not_charged_again(repo, payments):
    repo.add_subscription("Net", 15, "Subscrições", 5, "Mensal", next_renewal_date="2027-01-05")
    row = repo.subscriptions()[0]
    next_due = payments.next_due_after_payment(row, TODAY)
    repo.record_subscription_payment(row["id"], TODAY.isoformat(), next_due.isoformat())
    repo.process_due_subscriptions(reference_date=date(2027, 1, 6))
    assert repo.movement_count() == 1


# --- 6: forecasts ---------------------------------------------------------


def _income(repo, days: list[str], amount: float, name: str = "Empresa") -> None:
    for day in days:
        repo.add_transaction(day, name, amount, "Rendimentos", ACCOUNT)


@pytest.mark.parametrize(
    ("days", "amount", "expected"),
    [
        # Ended in August.
        (["2026-06-01", "2026-07-01", "2026-08-01"], 1500, 0),
        # Every month, with December late.
        (["2026-09-28", "2026-10-28", "2026-11-28"], 1500, 4500),
        # Every second month.
        (["2026-07-10", "2026-09-10", "2026-11-10"], 200, 400),
    ],
)
def test_income_follows_its_own_rhythm(repo, analytics, days, amount, expected):
    _income(repo, days, amount)
    summary = analytics.cashflow_calendar_forecast(90, TODAY)["summaries"]["90"]
    assert summary["expected_income"] == pytest.approx(expected)


def test_weekly_income_is_counted_every_week(repo, analytics):
    _income(repo, [(TODAY - timedelta(days=7 * n)).isoformat() for n in range(10)], 50)
    summary = analytics.cashflow_calendar_forecast(90, TODAY)["summaries"]["90"]
    assert summary["expected_income"] == pytest.approx(600)  # 12 weeks in 90 days


def test_dashboard_and_calendar_agree(repo, analytics):
    today = date.today()
    repo.add_transaction((today - timedelta(days=1)).isoformat(), "Saldo", 900, "Rendimentos", ACCOUNT)
    due = today + timedelta(days=8)
    _schedule(repo, "Oficina", 350, due.isoformat(), due.day, 1)
    series = analytics.balance_forecast_series(90, 30)
    calendar = analytics.cashflow_calendar_forecast(30, today)["summaries"]["30"]
    assert series[-1]["balance"] == pytest.approx(550)
    assert series[-1]["balance"] == pytest.approx(calendar["ending_balance"])


@pytest.mark.parametrize("day", [1, 2, 10, 24])
def test_paid_rent_is_not_projected_again(repo, analytics, day):
    repo.set_category_budget("Casa e contas", 600)
    _spend(repo, "2026-12-01", "Renda", 600)
    reference = date(2026, 12, day)
    smart = next(
        row for row in analytics.smart_budget_analysis("2026-12", reference)["rows"]
        if row["category"] == "Casa e contas"
    )
    month = next(
        row for row in analytics.monthly_budget_forecast("2026-12", reference)["rows"]
        if row["category"] == "Casa e contas"
    )
    assert smart["projected"] == pytest.approx(600)
    assert smart["breach_date"] == ""
    assert month["projected"] == pytest.approx(600)
    assert month["forecast_status"] != "Em risco"


def test_bill_still_to_come_is_expected_and_daily_spending_keeps_its_pace(repo, analytics):
    for month in (10, 11):
        _spend(repo, f"2026-{month}-20", "Ginásio Forte", 40, "Lazer")
        _spend(repo, f"2026-{month}-03", "Cinema", 10, "Lazer")
        _spend(repo, f"2026-{month}-13", "Cinema", 10, "Lazer")
    _spend(repo, "2026-12-03", "Cinema", 10, "Lazer")
    row = next(
        row for row in analytics.smart_budget_analysis("2026-12", date(2026, 12, 10))["rows"]
        if row["category"] == "Lazer"
    )
    # 10 € spent + 1 €/day for 21 days + the gym of the 20th.
    assert row["projected"] == pytest.approx(10 + 21 + 40)


def test_everyday_spending_is_still_projected(repo, analytics):
    for day in (2, 5, 8):
        _spend(repo, f"2026-12-{day:02d}", "Mercado", 50, "Supermercado")
    row = next(
        row for row in analytics.smart_budget_analysis("2026-12", date(2026, 12, 10))["rows"]
        if row["category"] == "Supermercado"
    )
    assert row["projected"] == pytest.approx(150 / 10 * 31)


# --- 7: tax centre --------------------------------------------------------


@pytest.mark.parametrize(
    ("category", "description", "bucket"),
    [
        ("Lazer", "Prendas de Natal", "gerais"),
        ("Casa e contas", "Renda de dezembro", "habitacao"),
        ("Casa e contas", "NOS fibra óptica", "gerais"),
        ("Saúde", "Óptica Central", "saude"),
        ("Casa e contas", "Informação predial", "gerais"),
        ("Educação", "Propinas", "educacao"),
        ("Educação", "Explicações de matemática", "educacao"),
        ("Lazer", "Passeio de barco", "gerais"),
        ("Transporte", "Passe Navegante", "iva_fatura"),
        ("Restaurantes", "Jantar", "iva_fatura"),
        ("Investimentos", "Compra de ETF", ""),
        ("Investimentos", "PPR Alves", "ppr"),
    ],
)
def test_expenses_are_classified_by_whole_words(category, description, bucket):
    assert _classify_efatura_expense(category, description) == bucket


def test_buying_an_investment_gives_no_deduction():
    rows = [{"date": "2026-03-01", "amount": -2000, "category": "Investimentos",
             "description": "Compra de ETF"}]
    summary = build_efatura_deductions_summary(rows, fiscal_year=2026)
    assert all(bucket.spent_eur == 0 for bucket in summary["buckets"])


@pytest.mark.parametrize(
    ("name", "asset_class", "is_crypto"),
    [
        ("Netherlands ETF", "ETF", False), ("Solaria", "Ações", False),
        ("Solaria", "", False), ("Bitcoin", "Cripto", True),
        ("Carteira fria", "Criptomoedas", True), ("ETH", "", True), ("BTC", "Outro", True),
    ],
)
def test_only_crypto_gets_the_crypto_exemption(name, asset_class, is_crypto):
    rows = build_crypto_365_countdown(
        [{"name": name, "asset_class": asset_class, "value": 3000, "cost_basis": 2000,
          "acquisition_date": "2024-01-01"}],
        as_of=TODAY,
    )
    assert bool(rows) is is_crypto


# --- 8: debts -------------------------------------------------------------


def test_minimum_below_the_interest_has_no_savings_to_show():
    result = compare_avalanche_vs_snowball(
        [DebtAccount("Cartão", 4000, 22.0, 60)], extra_monthly_payment=120
    )
    assert result["avalanche"].converged
    assert result["baseline_pays_off"] is False
    assert result["interest_saved_vs_baseline"] is None
    assert result["months_saved_vs_baseline"] is None


def test_normal_debt_still_shows_its_savings():
    result = compare_avalanche_vs_snowball(
        [DebtAccount("Carro", 4000, 8.0, 120)], extra_monthly_payment=100
    )
    assert result["interest_saved_vs_baseline"] > 0
    assert result["months_saved_vs_baseline"] > 0

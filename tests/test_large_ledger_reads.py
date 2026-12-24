"""Shared and batched reads must return exactly what separate reads returned."""

from __future__ import annotations

import random
import sqlite3
from datetime import date, datetime, timedelta

import pytest

from database.engine import FinanceDB
from database.repo import Repo
from services.analytics import AnalyticsService
from utils.config import parse_date
from utils.helpers import parse_flexible_date

TODAY = date.today()


@pytest.fixture
def repo(tmp_path):
    value = Repo(FinanceDB(tmp_path / "finance.sqlite3"))
    for name in ("Conta principal", "Poupança", "Cartão"):
        value.account_identity(name)
    connection = value.db.conn
    connection.execute(
        "UPDATE financial_accounts SET balance_known=1,reference_balance=1500,"
        "reference_date=? WHERE name='Poupança'",
        ((TODAY - timedelta(days=100)).isoformat(),),
    )
    connection.commit()
    accounts = {
        row["name"]: row["stable_id"]
        for row in value.q("SELECT name,stable_id FROM financial_accounts")
    }
    rng = random.Random(3)
    for index in range(600):
        account = rng.choice([*accounts, "Conta antiga"])
        day = (TODAY - timedelta(days=rng.randrange(420))).isoformat()
        amount = 900.0 if index % 20 == 0 else -round(rng.uniform(1, 80), 2)
        cursor = connection.execute(
            "INSERT INTO transactions(date,description,amount,category,account,kind,"
            "account_id) VALUES(?,?,?,?,?,?,?)",
            (
                day, rng.choice(["Loja", "Netflix", "Renda"]), amount,
                "Rendimentos" if amount > 0 else rng.choice(["Supermercado", "Lazer"]),
                account, "income" if amount > 0 else "expense",
                accounts.get(account, "conta-removida"),
            ),
        )
        if index % 3 == 0:
            paid = (TODAY - timedelta(days=rng.randrange(420))).isoformat()
            connection.execute(
                "INSERT OR REPLACE INTO transaction_meta(transaction_id,payment_date)"
                " VALUES(?,?)",
                (cursor.lastrowid, paid if index % 2 else ""),
            )
    connection.commit()
    yield value
    value.close()


def _days():
    return [
        (TODAY - timedelta(days=offset)).isoformat()
        for offset in (0, 1, 40, 99, 100, 101, 250, 419, 900)
    ]


def _expected_balance(repo, account, day):
    """Straightforward version of the documented balance rule."""
    total = 0.0
    reference = str(account["reference_date"] or "")[:10]
    known = bool(account["balance_known"]) and bool(reference)
    for row in repo.q(
        "SELECT t.amount,COALESCE(NULLIF(m.payment_date,''),t.date) AS day "
        "FROM transactions t LEFT JOIN transaction_meta m ON m.transaction_id=t.id "
        "WHERE t.account_id=?",
        (account["stable_id"],),
    ):
        if not known:
            total += row["amount"] if row["day"] <= day else 0
        elif reference <= day:
            total += row["amount"] if reference < row["day"] <= day else 0
        elif day < row["day"] <= reference:
            total -= row["amount"]
    return total + (float(account["reference_balance"]) if known else 0.0)


def test_batched_balances_match_the_rule_and_the_single_read(repo):
    batches = repo.db.account_balances_on(_days())
    accounts = repo.q("SELECT * FROM financial_accounts WHERE is_active=1")
    for day, balances in zip(_days(), batches):
        assert balances == repo.db.account_balances(day)
        by_id = {row["account_id"]: row for row in balances if not row["orphan"]}
        for account in accounts:
            assert by_id[account["stable_id"]]["balance"] == pytest.approx(
                _expected_balance(repo, account, day)
            )
    assert any(row["orphan"] for row in batches[0])
    # Before the first movement there is no orphan history to report.
    assert not any(row["orphan"] for row in batches[-1])


@pytest.mark.parametrize("span", [1, 31, 180])
def test_date_index_filter_does_not_change_period_results(repo, monkeypatch, span):
    end = TODAY.isoformat()
    start = (TODAY - timedelta(days=span)).isoformat()
    fast = (
        repo.totals_for_payment_period(start, end),
        [dict(row) for row in repo.category_spend_with_splits(start, end)],
    )
    monkeypatch.setattr(Repo, "_DATE_INDEX_MAX_DAYS", -1)
    repo._read_cache = None
    slow = (
        repo.totals_for_payment_period(start, end),
        [dict(row) for row in repo.category_spend_with_splits(start, end)],
    )
    assert fast[0].keys() == slow[0].keys()
    for key, value in slow[0].items():
        assert fast[0][key] == (pytest.approx(value) if isinstance(value, float) else value)
    assert [row["category"] for row in fast[1]] == [row["category"] for row in slow[1]]
    assert [row["total"] for row in fast[1]] == pytest.approx(
        [row["total"] for row in slow[1]]
    )


def test_cached_read_is_dropped_by_any_committed_change(repo):
    calls = []

    def load():
        calls.append(1)
        return repo.scalar("SELECT COUNT(*) FROM transactions")

    first = repo.cached_read("count", load)
    assert repo.cached_read("count", load) == first and len(calls) == 1

    repo.add_transaction(TODAY.isoformat(), "Nova", -5.0, "Lazer")
    assert repo.cached_read("count", load) == first + 1

    # A write from another connection, such as a background worker.
    other = sqlite3.connect(repo.db.path)
    other.execute("DELETE FROM transaction_meta")
    other.execute("DELETE FROM transactions WHERE description='Nova'")
    other.commit()
    other.close()
    assert repo.cached_read("count", load) == first

    # Saving a table layout does not change financial data.
    repo.set_setting("table_columns:teste", "{}")
    before = len(calls)
    repo.cached_read("count", load)
    assert len(calls) == before


def test_uncommitted_data_is_never_cached(repo):
    def load():
        return repo.scalar("SELECT COUNT(*) FROM transactions")

    committed = repo.cached_read("count", load)
    repo.db.conn.execute("DELETE FROM transactions")
    assert repo.cached_read("count", load) == 0
    repo.db.conn.rollback()
    assert repo.cached_read("count", load) == committed


def test_callers_cannot_corrupt_shared_results(repo):
    balances = repo.account_balances()
    expected = [dict(row) for row in balances]
    balances[0]["balance"] = -1
    balances.clear()
    assert repo.account_balances() == expected

    analytics = AnalyticsService(repo)
    month = TODAY.strftime("%Y-%m")
    score = analytics.detailed_financial_score(month)
    trend = list(score["trend"])
    score["trend"].clear()
    score["dimensions"][0]["score"] = -1
    assert analytics.detailed_financial_score(month)["trend"] == trend
    assert analytics.detailed_financial_score(month)["dimensions"][0]["score"] >= 0


def test_score_is_reused_until_the_ledger_changes(repo, monkeypatch):
    analytics = AnalyticsService(repo)
    month = TODAY.strftime("%Y-%m")
    service = analytics.health_service
    compute = service._compute_financial_score
    calls = []
    monkeypatch.setattr(
        service,
        "_compute_financial_score",
        lambda *args: calls.append(1) or compute(*args),
    )
    first = analytics.detailed_financial_score(month)
    assert analytics.detailed_financial_score(month) == first and len(calls) == 1

    repo.add_transaction(TODAY.isoformat(), "Prémio", 5000.0, "Rendimentos")
    changed = analytics.detailed_financial_score(month)
    assert len(calls) == 2
    assert changed != first
    repo._read_cache = None
    assert AnalyticsService(repo).detailed_financial_score(month) == changed


def test_score_reads_the_ledger_for_balances_once(repo):
    statements = []
    repo.db.conn.set_trace_callback(statements.append)
    AnalyticsService(repo).detailed_financial_score(TODAY.strftime("%Y-%m"))
    repo.db.conn.set_trace_callback(None)
    assert sum("WITH resolved AS" in statement for statement in statements) == 1


@pytest.mark.parametrize(
    "text",
    ["2026-02-28", " 2026-12-31 ", "2024-02-29", "2026-02-30", "2026-13-01",
     "2026-W01-1", "20260101", "2026/01/01", "", "0000-01-01", "２０２６-01-01"],
)
def test_fast_date_parsing_accepts_the_same_values(text):
    try:
        expected = datetime.strptime(text.strip(), "%Y-%m-%d").date()
        if len(text.strip()) != 10:
            raise ValueError
    except ValueError:
        with pytest.raises(ValueError):
            parse_date(text)
    else:
        assert parse_date(text) == expected
        assert parse_flexible_date(text) == expected

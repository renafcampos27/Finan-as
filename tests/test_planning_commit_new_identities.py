"""Planning writes that create an account or category must be durable."""

from __future__ import annotations

import sqlite3

import pytest

from database.broker_evidence import install_broker_evidence
from database.engine import FinanceDB
from database.repo import Repo


@pytest.fixture
def repo(tmp_path):
    value = Repo(FinanceDB(tmp_path / "finance.sqlite3"))
    value.db.conn.commit()
    yield value
    value.close()


def _subscription(repo, account="Conta principal", category="Subscrições"):
    return repo.add_subscription("Serviço", 10, category, 5, "Mensal", account=account)


def _update_subscription(repo):
    row_id = _subscription(repo)
    repo.db.conn.commit()
    repo.update_subscription(
        row_id, "Serviço", 12, "Categoria nova", 5, "Mensal", account="Banco novo"
    )


def _liability(repo, account="Banco novo"):
    return repo.add_liability("Crédito", "Outro", account, 100, 1, 10)


def _update_liability(repo):
    row_id = _liability(repo, "")
    repo.db.conn.commit()
    repo.update_liability(row_id, "Crédito", "Outro", "Banco novo", 90, 1, 10)


def _holding(repo, linked="Banco novo"):
    return repo.add_holding("ETF", "ETF", "Manual", 100, 90, linked_account=linked)


def _update_holding(repo):
    row_id = _holding(repo, "")
    repo.db.conn.commit()
    repo.update_holding(
        row_id, "ETF", "ETF", "Manual", 110, 90, linked_account="Banco novo"
    )


WRITES = {
    "add_subscription_account": (
        lambda repo: _subscription(repo, account="Banco novo"), "subscriptions"),
    "add_subscription_category": (
        lambda repo: _subscription(repo, category="Categoria nova"), "subscriptions"),
    "update_subscription": (_update_subscription, "subscriptions"),
    "add_liability": (_liability, "liabilities"),
    "update_liability": (_update_liability, "liabilities"),
    "add_holding": (_holding, "holdings"),
    "update_holding": (_update_holding, "holdings"),
    "add_monthly_goal": (
        lambda repo: repo.add_monthly_goal(
            "2026-12", "Meta", "Gastar no máximo", "Categoria nova", 50),
        "monthly_goals"),
}


@pytest.mark.parametrize("name", WRITES)
def test_new_account_or_category_does_not_leave_the_write_pending(repo, name):
    write, table = WRITES[name]
    write(repo)
    assert not repo.db.conn.in_transaction
    # A second connection only sees committed data.
    other = sqlite3.connect(repo.db.path)
    try:
        assert other.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 1
    finally:
        other.close()


def test_failed_write_does_not_keep_the_new_account(repo, monkeypatch):
    def fail(*_args, **_kwargs):
        raise RuntimeError("history failure")

    monkeypatch.setattr(repo, "record_financial_state_snapshot", fail)
    with pytest.raises(RuntimeError, match="history failure"):
        _subscription(repo, account="Banco novo")
    assert not repo.db.conn.in_transaction
    assert not repo.scalar(
        "SELECT COUNT(*) FROM financial_accounts WHERE name='Banco novo'"
    )


def test_broker_evidence_migration_can_be_replayed(repo):
    connection = repo.db.conn
    transaction_id = repo.add_transaction("2026-12-01", "Compra", -5.0, "Diversos")
    connection.execute(
        "INSERT INTO broker_import_evidence VALUES(?,?,?,?,?,?)",
        (transaction_id, "Trade Republic", "acc_1", "Corretora", "2026-12-01", "a" * 64),
    )
    install_broker_evidence(connection)
    assert repo.scalar("SELECT COUNT(*) FROM broker_import_evidence") == 1

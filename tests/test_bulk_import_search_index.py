"""Bulk imports write the search index once and leave the schema untouched."""

from __future__ import annotations

import sqlite3
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest

import database.repo.transactions as transactions_module
from database.engine import FinanceDB
from database.repo import Repo
from database.retained_schema import LEGACY_SEARCH_SQL
from database.schema_contract import normalized_sql
from services.change_journal import ChangeJournalService

ROWS = 60


@pytest.fixture
def make_repo(tmp_path: Path):
    opened: list[Repo] = []

    def _make(name: str = "bulk") -> Repo:
        repo = Repo(FinanceDB(tmp_path / f"{name}.sqlite3"))
        opened.append(repo)
        repo.import_transactions_batch(_rows(3, prefix="Antigo"))
        return repo

    yield _make
    for repo in opened:
        repo.db.conn.close()


def _rows(count: int = ROWS, *, prefix: str = "Compra") -> list[dict[str, Any]]:
    return [
        {
            "date": (date(2026, 11, 30) - timedelta(days=index * 7 % 300)).isoformat(),
            "description": f"{prefix} número {index}",
            "amount": -(index % 40 + 1.25),
            "category": "diversos" if index % 2 else "Alimentação",
            "account": "Conta principal",
            "merchant": f"Loja{index}",
            "external_reference": f"REF{index:04d}",
            "payment_method": "MB Way",
            "notes": f"nota {index}",
        }
        for index in range(count)
    ]


def _triggers(repo: Repo) -> list[tuple[str, str]]:
    return transactions_module._movement_triggers(repo.db.conn)


def _index(repo: Repo) -> list[tuple[int, str]]:
    return [
        (int(row[0]), str(row[1]))
        for row in repo.db.conn.execute(
            "SELECT rowid,search_text FROM transaction_search_fts ORDER BY rowid"
        )
    ]


def _matches(repo: Repo, text: str) -> list[int]:
    return [
        int(row[0])
        for row in repo.db.conn.execute(
            "SELECT rowid FROM transaction_search_fts WHERE transaction_search_fts MATCH ? "
            "ORDER BY rowid",
            (f'"{text}"',),
        )
    ]


def _assert_healthy(repo: Repo) -> None:
    connection = repo.db.conn
    connection.execute(
        "INSERT INTO transaction_search_fts(transaction_search_fts) VALUES('integrity-check')"
    )
    connection.commit()
    assert connection.execute("PRAGMA temp_store").fetchone()[0] == 2
    assert [row[0] for row in connection.execute("SELECT id FROM transactions ORDER BY id")] == [
        rowid for rowid, _ in _index(repo)
    ]


def _use_legacy_search_triggers(repo: Repo) -> None:
    for name, sql in LEGACY_SEARCH_SQL.items():
        repo.db.conn.execute(f"DROP TRIGGER {name}")
        repo.db.conn.execute(sql)
    repo.db.conn.commit()


@pytest.mark.parametrize("legacy", [False, True])
@pytest.mark.parametrize("commit", [True, False])
def test_index_and_triggers_match_the_row_by_row_path(make_repo, monkeypatch, commit, legacy) -> None:
    results = []
    for name, threshold in (("bulk", 1), ("row_by_row", 10**9)):
        monkeypatch.setattr(transactions_module, "_DEFERRED_SEARCH_MIN_ROWS", threshold)
        repo = make_repo(name)
        if legacy:
            _use_legacy_search_triggers(repo)
        before = _triggers(repo)
        created = repo.import_transactions_batch(_rows(), commit=commit)
        repo.db.conn.commit()
        assert _triggers(repo) == before
        _assert_healthy(repo)
        # A later single movement must still go through the same triggers.
        repo.db.conn.execute(
            "INSERT INTO transactions(date,description,amount,category,account,kind) "
            "VALUES('2026-12-01','Depois',-5,'diversos','conta principal','expense')"
        )
        repo.db.conn.commit()
        results.append((created, _index(repo), [_matches(repo, t) for t in ("Loja7", "REF0007", "número 7")]))
    assert results[0] == results[1]
    assert len(results[0][0]) == ROWS


def test_each_imported_movement_is_indexed_once(make_repo) -> None:
    repo = make_repo()
    statements: list[str] = []
    repo.db.conn.set_trace_callback(statements.append)
    repo.import_transactions_batch(_rows())
    repo.db.conn.set_trace_callback(None)
    writes = [text for text in statements if "INTO 'main'.'transaction_search_fts_content'" in text]
    assert len(writes) == ROWS


def test_search_finds_imported_movements(make_repo) -> None:
    repo = make_repo()
    created = repo.import_transactions_batch(_rows())
    for text in ("Compra número 42", "Loja42", "REF0042", "nota 42"):
        assert _matches(repo, text) == [created[42]]


def test_schema_contract_is_the_same_after_import(make_repo) -> None:
    repo = make_repo()

    def schema() -> dict[str, str]:
        return {
            str(row[0]): normalized_sql(row[1])
            for row in repo.db.conn.execute("SELECT name,sql FROM sqlite_master WHERE sql IS NOT NULL")
        }

    before = schema()
    repo.import_transactions_batch(_rows())
    assert schema() == before
    path = repo.db.path
    repo.db.conn.close()
    reopened = FinanceDB(path)
    try:
        assert transactions_module._movement_triggers(reopened.conn)
    finally:
        reopened.conn.close()


@pytest.mark.parametrize("bad_field", ["amount", "date"])
@pytest.mark.parametrize("commit", [True, False])
def test_failed_import_leaves_nothing_behind(make_repo, commit, bad_field) -> None:
    repo = make_repo()
    before = _triggers(repo), _index(repo)
    rows = _rows()
    rows[45][bad_field] = "inválido"
    with pytest.raises(ValueError):
        repo.import_transactions_batch(rows, commit=commit, chunk_size=20)
    assert not repo.db.conn.in_transaction
    assert (_triggers(repo), _index(repo)) == before
    _assert_healthy(repo)


def test_owner_that_commits_after_a_failure_keeps_triggers_and_index(make_repo) -> None:
    repo = make_repo()
    before = _triggers(repo)
    # The movement is stored, but its metadata is rejected.
    repo.db.conn.execute(
        "CREATE TEMP TRIGGER fail_meta BEFORE INSERT ON main.transaction_meta "
        "WHEN NEW.external_reference='REF0045' BEGIN SELECT RAISE(ABORT,'falha simulada'); END"
    )
    repo.db.conn.commit()
    repo.db.conn.execute("BEGIN IMMEDIATE")
    with pytest.raises(sqlite3.IntegrityError, match="falha simulada"):
        repo.import_transactions_batch(_rows(), commit=False)
    assert repo.db.conn.in_transaction
    repo.db.conn.commit()
    assert _triggers(repo) == before
    assert len(_matches(repo, "Compra número")) == 46
    _assert_healthy(repo)


def test_undo_removes_a_bulk_import_and_its_index(make_repo) -> None:
    repo = make_repo()
    before = _triggers(repo), _index(repo)
    journal = ChangeJournalService(repo)
    created = journal.run_with_created_transactions(
        lambda: repo.import_transactions_batch(_rows(), commit=False), label="Importação",
    )
    assert len(created) == ROWS
    journal.undo_latest()
    assert (_triggers(repo), _index(repo)) == before
    _assert_healthy(repo)


def test_existing_temporary_tables_survive(make_repo) -> None:
    repo = make_repo()
    repo.db.conn.execute("CREATE TEMP TABLE kept(value)")
    repo.db.conn.execute("INSERT INTO kept VALUES(7)")
    repo.db.conn.commit()
    repo.import_transactions_batch(_rows())
    assert repo.db.conn.execute("SELECT value FROM kept").fetchone()[0] == 7
    _assert_healthy(repo)

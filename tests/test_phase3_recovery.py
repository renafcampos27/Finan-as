"""Exercise the actual startup guard and rollback with synthetic schema-33 data."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import shutil
from contextlib import closing
from pathlib import Path

import pytest

from database.engine import FinanceDB
from database.protection import (
    DataCompatibilityError,
    DataIntegrityError,
    DataProtectionError,
    DataProtectionGuard,
)
from database.repo import Repo
from database.schema_contract import inspect_schema_contract, migration_dry_run
from services.imports import ImportService
from utils.config import paths_for_database


def _evidence(path: Path) -> tuple:
    with closing(FinanceDB.open_read_only(path)) as db:
        assert db.conn.execute("PRAGMA query_only").fetchone()[0] == 1
        assert db.conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert not db.conn.execute("PRAGMA foreign_key_check").fetchall()
        tables = (
            "transactions",
            "transaction_meta",
            "transaction_attachments",
            "dividends",
            "financial_state_snapshots",
            "financial_accounts",
        )
        records = tuple(
            tuple(map(tuple, db.conn.execute(f"SELECT * FROM {name} ORDER BY 1")))
            for name in tables
        )
        assert all(records)
        balances = tuple(
            map(
                tuple,
                db.conn.execute(
                    "SELECT account_id,SUM(amount) FROM transactions GROUP BY account_id ORDER BY 1"
                ),
            )
        )
        attachment = next(db.attachments_directory.rglob("receipt.txt"))
        digest = hashlib.sha256(attachment.read_bytes()).hexdigest()
        assert (
            digest
            == db.conn.execute(
                "SELECT content_sha256 FROM transaction_attachments"
            ).fetchone()[0]
        )
        return records, balances, digest, Repo(db).cash_balance("2026-04-30")


@pytest.fixture
def prior(tmp_path, empty_profile):
    """Stop the real migration registry at 33, without rewriting a later ledger."""
    path = tmp_path / "source.sqlite3"

    class Previous(FinanceDB):
        CURRENT_SCHEMA_VERSION = 33
        REQUIRED_SCHEMA_VERSIONS = tuple(range(1, 34))

        def _migration_steps(self):
            return [row for row in super()._migration_steps() if row[0] <= 33]

    db = Previous.__new__(Previous)
    db.path = path
    db.conn = sqlite3.connect(path)
    db.conn.row_factory = sqlite3.Row
    db._startup_progress = None
    db._closed = db._read_only = False
    db.attachments_directory = paths_for_database(path).attachments
    with closing(db):
        db.init_schema()
        db._ensure_migrations()
        db.ensure_analytics_tables()
        db.seed_if_empty()
        db._ensure_stable_financial_entity_identity()
        db.ensure_reference_data()
        db._ensure_stable_financial_entity_identity()
        db.conn.commit()
        assert db.schema_version() == 33
        repo = Repo(db)
        tx = repo.add_transaction(
            "2026-04-05", "Synthetic", -12.34, "Casa", "Synthetic A"
        )
        account = repo.transaction_by_id(tx)
        notes = "Importado por extrato · " + json.dumps(
            {
                "broker_dialect": "DEGIRO",
                "source_sha256": "a" * 64,
                "import_transaction_id": tx,
                "import_account_id": account["account_id"],
                "import_account": account["account"],
                "movement_date": "2026-04-02",
            }
        )
        db.conn.execute("UPDATE transactions SET notes=? WHERE id=?", (notes, tx))
        db.conn.commit()
        repo.update_transaction_with_meta(tx, {}, merchant="Synthetic supplier")
        repo.add_transaction("2026-04-06", "Deposit", 125, "Salário", "Synthetic B")
        repo.add_dividend(
            asset_symbol="SYN",
            payment_date="2026-04-06",
            gross_amount_eur=48.25,
            foreign_tax_withheld_eur=2.15,
        )
        repo.record_financial_state_snapshot("2026-04-30")
        receipt = db.attachments_directory / str(tx) / "receipt.txt"
        receipt.parent.mkdir(parents=True)
        receipt.write_bytes(b"Synthetic receipt")
        repo.add_transaction_attachment(
            transaction_id=tx,
            file_name=receipt.name,
            stored_name=receipt.name,
            stored_path=f"{tx}/{receipt.name}",
            original_path="",
            file_type="TXT",
            description="Receipt",
            supplier="",
            invoice_date="2026-04-05",
            total_amount=12.34,
            content_sha256=hashlib.sha256(receipt.read_bytes()).hexdigest(),
            file_size=receipt.stat().st_size,
            file_mtime_ns=receipt.stat().st_mtime_ns,
        )
    return path, _evidence(path)


def _guard(path: Path, version: int) -> DataProtectionGuard:
    paths = paths_for_database(path)
    return DataProtectionGuard(
        path,
        supported_schema_version=version,
        required_schema_versions=range(1, version + 1),
        financial_profile=True,
        attachments_directory=paths.attachments,
        history_directory=paths.history,
        preferences_file=paths.backup_preferences,
        protection_directory=paths.protections,
    )


def test_upgrade_preserves_evidence_and_blocks_previous_writer(prior):
    path, before = prior
    with closing(FinanceDB.open_read_only(path)) as db:
        plan = migration_dry_run(db.conn)
        assert not plan["would_block"], plan["issues"]
        assert plan["pending_migrations"][0]["version"] == 34
        assert db.schema_version() == 33
    with closing(FinanceDB(path)) as db:
        assert db.schema_version() == FinanceDB.CURRENT_SCHEMA_VERSION
        assert db.conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert db.conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert inspect_schema_contract(db.conn, allow_legacy=False)["ok"]
        (evidence,) = db.conn.execute(
            "SELECT e.transaction_id,e.account_id,e.source_sha256,t.id,t.account_id "
            "FROM broker_import_evidence e JOIN transactions t ON t.id=e.transaction_id"
        )
        assert tuple(evidence[:3]) == (*evidence[3:], "a" * 64)
        assert ImportService(Repo(db)).latest_broker_import_dates() == [
            ("DEGIRO", "Synthetic A", "2026-04-02")
        ]
    assert _evidence(path) == before
    guard = _guard(path, FinanceDB.CURRENT_SCHEMA_VERSION)
    (archive,) = guard.protection_directory.glob("antes_atualizacao_*.zip")
    assert guard.validate_archive(archive)["source_schema_version"] == 33
    with pytest.raises(DataCompatibilityError):
        _guard(path, 33).prepare()
    assert _evidence(path) == before
    guard.restore_archive(archive)
    with closing(FinanceDB.open_read_only(path)) as db:
        assert db.schema_version() == 33
    assert _evidence(path) == before


def test_recover_interrupted_upgrade_before_retry(prior):
    path, before = prior
    guard = _guard(path, FinanceDB.CURRENT_SCHEMA_VERSION)
    session = guard.prepare()
    assert session.backup_path and guard.incomplete_marker.is_file()
    with closing(sqlite3.connect(path)) as conn:
        conn.execute("UPDATE transactions SET description='interrupted'")
        conn.commit()
    next(guard.attachments_directory.rglob("receipt.txt")).write_bytes(b"interrupted")
    with closing(FinanceDB(path)) as db:
        assert db.schema_version() == FinanceDB.CURRENT_SCHEMA_VERSION
    assert not guard.incomplete_marker.exists()
    assert _evidence(path) == before


def test_disk_full_during_migration_preserves_previous_profile(prior, monkeypatch):
    path, before = prior
    full = []
    original = FinanceDB._apply_pending_migrations

    def exhaust_database(self, **kwargs):
        original(self, **kwargs)
        if self.path == path:
            # SQLite's own database page ceiling triggers SQLITE_FULL without filling the disk.
            pages = self.conn.execute("PRAGMA page_count").fetchone()[0]
            self.conn.execute(f"PRAGMA max_page_count={pages}")

            try:
                self.conn.execute("CREATE TABLE simulated_pressure(data BLOB)")
                self.conn.execute(
                    "INSERT INTO simulated_pressure VALUES(zeroblob(8388608))"
                )
            except sqlite3.OperationalError as exc:
                full.append(exc.sqlite_errorcode)
                raise

    monkeypatch.setattr(FinanceDB, "_apply_pending_migrations", exhaust_database)
    with pytest.raises(DataProtectionError) as caught:
        FinanceDB(path)
    assert isinstance(caught.value.__cause__, sqlite3.OperationalError)
    assert caught.value.__cause__.sqlite_errorcode == sqlite3.SQLITE_FULL
    assert full == [sqlite3.SQLITE_FULL]
    with closing(FinanceDB.open_read_only(path)) as db:
        assert db.schema_version() == 33
    assert _evidence(path) == before


@pytest.mark.parametrize("damage", ["missing", "altered"])
def test_failed_schema_contract_blocks_writes(prior, damage):
    path, before = prior
    FinanceDB(path).close()
    with closing(sqlite3.connect(path)) as conn:
        if damage == "missing":
            conn.execute("DROP INDEX idx_broker_import_latest")
        else:
            conn.execute("DROP TRIGGER trg_transaction_search_insert")
            conn.execute(
                "CREATE TRIGGER trg_transaction_search_insert AFTER INSERT ON transactions BEGIN SELECT 1; END"
            )
        conn.commit()
    fingerprint = hashlib.sha256(path.read_bytes()).hexdigest()
    with pytest.raises(DataIntegrityError):
        FinanceDB(path)
    assert hashlib.sha256(path.read_bytes()).hexdigest() == fingerprint
    assert _evidence(path) == before


def test_restore_refuses_low_space_before_writing(prior, monkeypatch):
    path, before = prior
    FinanceDB(path).close()
    guard = _guard(path, FinanceDB.CURRENT_SCHEMA_VERSION)
    (archive,) = guard.protection_directory.glob("antes_atualizacao_*.zip")
    no_space = shutil.disk_usage(path.parent)._replace(free=0)
    monkeypatch.setattr(shutil, "disk_usage", lambda _: no_space)
    with pytest.raises(DataIntegrityError, match="espaço livre"):
        guard.restore_archive(archive)
    with closing(FinanceDB.open_read_only(path)) as db:
        assert db.schema_version() == FinanceDB.CURRENT_SCHEMA_VERSION
    assert _evidence(path) == before

"""Confirmed statement provenance. All writes use the caller's transaction."""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Iterable, Iterator
from typing import Any

from database.validation import sql_iso_date
from services.account_identity import account_identity_key
from utils.helpers import require_iso_date

PREFIX = "Importado por extrato · "
BROKERS = (
    "DEGIRO",
    "XTB",
    "Trading 212",
    "Interactive Brokers (IBKR)",
    "Trade Republic",
)
Evidence = tuple[int, str, str, str, str, str]


def insert_evidence(connection: sqlite3.Connection, rows: Iterable[Evidence]) -> None:
    connection.executemany(
        """INSERT INTO broker_import_evidence(
            transaction_id,broker,account_id,account_name,movement_date,source_sha256
        ) VALUES(?,?,?,?,?,?)""",
        rows,
    )


def legacy_ids(connection: sqlite3.Connection) -> set[int]:
    from services.change_journal import decompress_payload

    ids: set[int] = set()
    for (payload,) in connection.execute(
        "SELECT payload_json FROM change_journal WHERE action_type='import' AND status='available'"
    ):
        try:
            item = json.loads(decompress_payload(payload))
        except Exception:
            # Unreadable historical evidence cannot confirm a statement row.
            continue
        if isinstance(item, dict) and item.get("undo_kind") == "delete_created":
            values = item.get("transaction_ids")
            if isinstance(values, list):
                ids.update(i for i in values if type(i) is int)
    return ids


def verified_rows(
    connection: sqlite3.Connection, rows: Iterable[Any]
) -> Iterator[Evidence]:
    """Accept ID-bound rows or journal-confirmed legacy rows with matching raw dates."""
    from services.imports import ImportService

    known_ids = None
    headers_cache: dict[tuple[str, ...], tuple[str, str]] = {}
    for tx, day, name, account_id, notes in rows:
        if not isinstance(notes, str) or not notes.startswith(PREFIX):
            continue
        try:
            data = json.loads(notes[len(PREFIX) :])
            if not isinstance(data, dict):
                continue
            fingerprint = data.get("source_sha256")
            if not isinstance(fingerprint, str) or not re.fullmatch(
                "[0-9a-f]{64}", fingerprint
            ):
                continue
            if "broker_dialect" in data or "import_transaction_id" in data:
                bound_id = data.get("import_transaction_id")
                if type(bound_id) is not int or bound_id != tx:
                    continue
                broker = data.get("broker_dialect")
                if broker not in BROKERS:
                    continue
                day = require_iso_date(data.get("movement_date"))
                account_id = data.get("import_account_id")
                name = data.get("import_account")
            else:
                original = data.get("original")
                if not isinstance(original, dict):
                    continue
                keys = tuple(original)
                if keys not in headers_cache:
                    headers_cache[keys] = (
                        ImportService.detect_bank_dialect(list(keys)),
                        ImportService.suggested_mapping(list(keys)).get("date", ""),
                    )
                broker, date_key = headers_cache[keys]
                if broker not in BROKERS or not date_key:
                    continue
                raw = original.get(date_key)
                if not isinstance(raw, str):
                    continue
                parsed = ImportService._parse_row_date(
                    raw, str(data.get("date_format") or "")
                )
                if parsed is None or parsed.isoformat() != day:
                    continue
                if known_ids is None:
                    known_ids = legacy_ids(connection)
                if tx not in known_ids:
                    continue
            if (
                not isinstance(name, str)
                or not name.strip()
                or not isinstance(account_id, str)
                or (account_id and not account_id.strip())
                or "\x00" in name
                or "\x00" in account_id
            ):
                continue
            identity = account_id or "legacy:" + account_identity_key(name)
            name.encode("utf-8")
            identity.encode("utf-8")
        except (ValueError, TypeError, RecursionError, OverflowError):
            continue
        yield tx, broker, identity, name, day, fingerprint


def statement_rows(connection: sqlite3.Connection) -> sqlite3.Cursor:
    return connection.execute(
        "SELECT id,date,account,account_id,notes FROM transactions WHERE notes LIKE ? AND notes NOT LIKE ?",
        (PREFIX + "%", PREFIX + '{"broker_dialect": ""%'),
    )


def recover_rows(
    connection: sqlite3.Connection, ids: list[int], *, legacy_only: bool = False
) -> None:
    """Recover missing evidence for pre-v34 undo or legacy import clients."""
    for start in range(0, len(ids), 400):
        chunk = ids[start : start + 400]
        marks = ",".join("?" for _ in chunk)
        extra = "AND t.notes NOT LIKE ?" if legacy_only else ""
        args = [*chunk, PREFIX + "%"]
        if legacy_only:
            args.append(PREFIX + '{"broker_dialect":%')
        rows = connection.execute(
            f"""
            SELECT t.id,t.date,t.account,t.account_id,t.notes FROM transactions t
            WHERE t.id IN ({marks}) AND t.notes LIKE ? {extra}
            AND NOT EXISTS (SELECT 1 FROM broker_import_evidence e WHERE e.transaction_id=t.id)
        """,
            args,
        )
        insert_evidence(connection, list(verified_rows(connection, rows)))


def install_broker_evidence(connection: sqlite3.Connection) -> None:
    allowed = ",".join("'" + b.replace("'", "''") + "'" for b in BROKERS)
    connection.execute(f"""
        CREATE TABLE IF NOT EXISTS broker_import_evidence(
            transaction_id INTEGER PRIMARY KEY REFERENCES transactions(id) ON DELETE CASCADE,
            broker TEXT NOT NULL CHECK(broker IN ({allowed})),
            account_id TEXT NOT NULL CHECK(length(trim(account_id))>0),
            account_name TEXT NOT NULL CHECK(length(trim(account_name))>0),
            movement_date TEXT NOT NULL CHECK({sql_iso_date("movement_date")}),
            source_sha256 TEXT NOT NULL CHECK(length(source_sha256)=64 AND source_sha256 NOT GLOB '*[^0-9a-f]*')
        )
    """)
    # Replaying the migration keeps evidence that was already verified.
    known = {row[0] for row in connection.execute("SELECT transaction_id FROM broker_import_evidence")}
    insert_evidence(
        connection,
        [
            evidence
            for evidence in verified_rows(connection, statement_rows(connection))
            if evidence[0] not in known
        ],
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_broker_import_latest ON broker_import_evidence(broker,account_id,movement_date DESC)"
    )


LATEST_SQL = """
    WITH latest AS (
        SELECT broker, account_id, MAX(movement_date) AS last_day
        FROM broker_import_evidence GROUP BY broker,account_id
    )
    SELECT l.broker, COALESCE(a.name, (
        SELECT e.account_name FROM broker_import_evidence e
        WHERE e.broker=l.broker AND e.account_id=l.account_id AND e.movement_date=l.last_day
        ORDER BY e.transaction_id LIMIT 1
    )), l.last_day FROM latest l
    LEFT JOIN financial_accounts a ON a.stable_id=l.account_id
"""

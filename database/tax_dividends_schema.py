"""Schema v33: dividends ledger table and historical FX rate column on holdings."""

from __future__ import annotations

import sqlite3
from typing import Any

from database.validation import sql_finite_number, sql_iso_date


def install_tax_dividends_schema(db: Any) -> None:
    """Add ``historical_exchange_rate`` to holdings and create the ``dividends`` table."""
    holding_cols = {
        str(row["name"]) for row in db.query("PRAGMA table_info(holdings)")
    }
    if "historical_exchange_rate" not in holding_cols:
        try:
            db.conn.execute(
                "ALTER TABLE holdings ADD COLUMN historical_exchange_rate REAL"
            )
        except sqlite3.OperationalError as exc:
            if "duplicate column" not in str(exc).casefold():
                raise

    db.run_schema_script(
        f"""
        CREATE TABLE IF NOT EXISTS dividends (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            asset_symbol TEXT NOT NULL CHECK(LENGTH(TRIM(asset_symbol))>0),
            asset_name TEXT NOT NULL DEFAULT '',
            payment_date TEXT NOT NULL CHECK({sql_iso_date("payment_date")}),
            gross_amount_eur REAL NOT NULL CHECK({sql_finite_number("gross_amount_eur", non_negative=True)}),
            foreign_tax_withheld_eur REAL NOT NULL DEFAULT 0 CHECK({sql_finite_number("foreign_tax_withheld_eur", non_negative=True)}),
            domestic_tax_withheld_eur REAL NOT NULL DEFAULT 0 CHECK({sql_finite_number("domestic_tax_withheld_eur", non_negative=True)}),
            country_code TEXT NOT NULL DEFAULT 'US' CHECK(LENGTH(TRIM(country_code))>=2),
            has_treaty_form INTEGER NOT NULL DEFAULT 1 CHECK(has_treaty_form IN (0, 1)),
            notes TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS idx_dividends_payment_date
            ON dividends(payment_date);
        """
    )


__all__ = ["install_tax_dividends_schema"]

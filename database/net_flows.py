"""Money that came back lowers the expense it belongs to, not just the balance.

A dinner of 90 € with 60 € paid back costs 30 €. Totals by period, category and
merchant read movements through ``flow_table`` so that both sides of a linked
repayment cancel out. Account balances keep reading the plain ledger.
"""

from __future__ import annotations

from typing import Any

PLAIN_TABLE = "transactions"


def _net_table(repo: Any) -> str:
    if not repo.q("SELECT 1 FROM reimbursement_receipts LIMIT 1"):
        return PLAIN_TABLE
    names = [str(row["name"]) for row in repo.q("PRAGMA table_info(transactions)")]
    columns = ",".join(f"x.{name}" for name in names if name != "amount")
    returned = "COALESCE(paid.cents,0)/100.0 - COALESCE(got.cents,0)/100.0"
    net = f"ROUND(x.amount + {returned}, 2)"
    return f"""(
        SELECT {columns}, {net} AS amount,
               CASE WHEN x.amount=0 THEN 1.0 ELSE {net}/x.amount END AS net_factor
        FROM transactions x
        LEFT JOIN (
            SELECT c.source_transaction_id AS id, SUM(r.amount_cents) AS cents
            FROM reimbursement_receipts r
            JOIN reimbursement_claims c ON c.id=r.claim_id
            GROUP BY c.source_transaction_id
        ) paid ON paid.id=x.id
        LEFT JOIN (
            SELECT receipt_transaction_id AS id, SUM(amount_cents) AS cents
            FROM reimbursement_receipts GROUP BY receipt_transaction_id
        ) got ON got.id=x.id
    )"""


def flow_table(repo: Any) -> str:
    """What to read as ``transactions``: the ledger, net of linked repayments."""
    cached = getattr(type(repo), "cached_read", None)
    if not callable(cached):
        return PLAIN_TABLE
    return str(repo.cached_read(("flow_table",), lambda: _net_table(repo)))


def flow_factor(repo: Any) -> str:
    """How much of ``t`` is left; parts of a divided expense shrink with it."""
    return "1.0" if flow_table(repo) == PLAIN_TABLE else "t.net_factor"


__all__ = ["flow_factor", "flow_table"]

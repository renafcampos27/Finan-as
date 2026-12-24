"""Protect the Dashboard cash and net worth snapshot against duplicate ledger reads."""

from contextlib import closing
from datetime import date, timedelta
from unittest.mock import patch

from database.engine import FinanceDB
from database.repo import Repo
from services.analytics import AnalyticsService
from ui.dashboard_worker import DashboardWorker


def test_dashboard_uses_one_ledger_balance_and_preserves_net_worth(
    tmp_path, empty_profile
):
    today = date.today()
    opening = (today - timedelta(days=2)).isoformat()
    end = today.isoformat()
    with closing(FinanceDB(tmp_path / "dashboard.sqlite3")) as db:
        repo = Repo(db)
        repo.set_financial_account_reference("Bank", 1000, opening, balance_known=True)
        repo.add_transaction(opening, "Already counted", 300, "Salário", "Bank")
        repo.add_transaction(end, "Groceries", -20, "Casa", "Bank")
        repo.add_transaction(
            (today + timedelta(days=1)).isoformat(), "Later", -5, "Casa", "Bank"
        )
        repo.add_holding("Linked", "ETF", "Bank", 900, 850, linked_account="Bank")
        repo.add_holding(
            "Manual", "ETF", "Broker", 100, 100, currency="USD", exchange_rate=0.8
        )
        repo.add_liability("Loan", "Personal", "Bank", 50, 0, 0)
        expected = (980.0, 1010.0)
        assert (repo.cash_balance(), repo.net_worth()) == expected

        analytics = AnalyticsService(repo)
        worker = DashboardWorker(
            1, repo, analytics, opening, end, 3, "daily", "none", enabled_modules=set()
        )
        with patch.object(
            db, "cash_and_net_worth", wraps=db.cash_and_net_worth
        ) as pair:
            with patch.object(db, "cash_balance", wraps=db.cash_balance) as cash:
                result = worker._load_data(repo, analytics)
                assert (result["balance"], result["net"]) == expected
                pair.assert_called_once_with()
                assert [call.args for call in cash.call_args_list if not call.args] == [
                    ()
                ]


def test_wal_snapshot_is_stable_then_sees_newly_committed_movements(
    tmp_path, empty_profile
):
    path = tmp_path / "snapshot.sqlite3"
    today = date.today().isoformat()
    with (
        closing(FinanceDB(path)) as writer,
        closing(FinanceDB.open_read_only(path)) as reader,
    ):
        assert reader.conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        reader.conn.execute("BEGIN")
        assert reader.cash_and_net_worth() == (0, 0)
        Repo(writer).add_transaction(today, "Expense", -12.34, "Casa", "Bank")
        assert reader.cash_and_net_worth() == (0, 0)
        reader.conn.rollback()
        reader.conn.execute("BEGIN")
        assert reader.cash_and_net_worth() == (-12.34, -12.34)

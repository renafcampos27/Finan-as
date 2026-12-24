"""Reconcile incremental pages and full exports with the unpaged query."""

import csv
import sqlite3
from contextlib import closing

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from database.engine import FinanceDB
from database.repo import Repo
from database.repo.analysis_scope import AnalysisScope
from main import LiquidFinanceApp


def populate(repo, n):
    db = repo.db.conn
    db.executemany(
        "INSERT INTO transactions(date,description,amount,category,account,kind) "
        "VALUES('2026-03-01',?,?,'Casa','Conta principal','expense')",
        [(f"Comida {i:04d}", -1 - i % 4) for i in range(n)],
    )
    db.execute(
        "INSERT INTO transaction_meta(transaction_id,purchase_date,payment_date,merchant) "
        "SELECT id,'2026-02-01','2026-03-15','Mercado' FROM transactions WHERE id%2=0"
    )
    db.commit()


def test_cursor_ties_filters_and_analysis_export(tmp_path, empty_profile):
    with closing(FinanceDB(tmp_path / "pages.sqlite3")) as db:
        repo = Repo(db)
        populate(repo, 620)
        scope = AnalysisScope(
            "2026-02-01",
            "2026-02-28",
            "Compra",
            "Despesas",
            "Comerciante",
            ("Mercado",),
            "Mercado",
        )
        for selected in (None, scope):
            values = (
                "2026-03-01",
                "2026-03-31",
                "Comida",
                "Casa",
                "Despesas",
                "Sem anexos",
            )
            rows = list(repo.iter_filtered_export(*values, scope=selected))
            assert len(rows) == (310 if selected else 620)
            expected = [r["id"] for r in rows]
            assert expected[:310] == list(range(620, 0, -2))
            cursor = None
            ids = []
            while len(ids) < len(rows):
                result = repo.transactions_filtered_payload_operation(
                    *values[:5],
                    attachments=values[5],
                    scope=selected,
                    after=cursor,
                    limit=73,
                    include_summary=cursor is None,
                )()
                assert result["rows"]
                if not cursor:
                    assert result["summary"]["movement_count"] == len(rows)
                    assert result["summary"]["expenses"] == -sum(
                        r["amount"] for r in rows
                    )
                else:
                    assert result["summary"] == {}
                ids.extend(r["id"] for r in result["rows"])
                cursor = result["next_cursor"]
            assert ids == expected


def test_visible_pages_reuse_summary_invalidate_on_writes_and_keep_selection(
    empty_profile, monkeypatch, tmp_path
):
    app = QApplication.instance() or QApplication([])
    win = LiquidFinanceApp()
    try:
        win.repo.set_setting("backup_on_close", "0")
        win.auto_backup_timer.stop()
        win.subscription_reminder_timer.stop()
        win.goto("movimentos")
        win._finish_page_transition()
        populate(win.repo, 870)
        page = win.pages["movimentos"]
        page._live_refresh_timer.stop()

        def settle():
            for _ in range(500):
                app.processEvents()
                if not page._loader_task.is_running() and not page._pending_load:
                    return
                QTest.qWait(10)
            raise AssertionError("query did not finish")

        settle()
        page.period.setCurrentText("Tudo")
        settle()
        original = win.repo.transactions_filtered_payload_operation
        requests = []

        def observed(*args, **kwargs):
            requests.append(kwargs)
            return original(*args, **kwargs)

        monkeypatch.setattr(
            win.repo, "transactions_filtered_payload_operation", observed
        )
        page.table.sortByColumn(8, Qt.AscendingOrder)
        page.table.selectRow(1)
        selected = page.selected_id()
        assert selected
        win.repo.set_setting("table_columns:v2:test", "{}")
        page.load_more_rows()
        settle()
        assert requests[-1]["limit"] == 250 and not requests[-1]["include_summary"]
        assert requests[-1]["after"] is not None
        assert page.selected_id() == selected
        assert page.movements_model.rowCount() == 500
        amounts = [r["amount"] for r in page.movements_model._rows]
        assert amounts == sorted(amounts)
        assert len(page.rows()) == 870
        # Export the whole filtered snapshot, even with only 500 rows loaded.
        path = tmp_path / "out.csv"
        monkeypatch.setattr(
            QFileDialog, "getSaveFileName", lambda *_: (str(path), "CSV")
        )
        monkeypatch.setattr(QMessageBox, "information", lambda *_: None)
        errors = []
        monkeypatch.setattr(QMessageBox, "critical", lambda *args: errors.append(args))
        page.export_csv()
        assert not errors
        with path.open(encoding="utf-8-sig", newline="") as stream:
            exported = list(csv.DictReader(stream, delimiter=";"))
        assert [int(r["id"]) for r in exported] == [r["id"] for r in page.rows()]
        with monkeypatch.context() as patch:
            patch.setattr(win.theme, "privacy", True)
            page.export_csv()
        masked = path.read_text(encoding="utf-8-sig")
        assert "Comida" not in masked and "••••• €" in masked

        def broken(*args, **kwargs):
            yield exported[0]
            raise OSError("synthetic read error")

        with monkeypatch.context() as patch:
            patch.setattr(win.repo, "iter_filtered_export", broken)
            page.export_csv()
        assert len(errors) == 1 and "synthetic read error" in errors[0][-1]
        assert path.read_text(encoding="utf-8-sig") == masked
        with closing(sqlite3.connect(win.repo.db.path)) as writer:
            writer.execute("UPDATE transactions SET amount=-100 WHERE id=870")
            writer.commit()
        page.load_more_rows()
        settle()
        assert requests[-1]["after"] is None and requests[-1]["include_summary"]
        assert page._current_summary == page.filtered_summary()
        win.repo.db.conn.execute("DELETE FROM transactions WHERE id=870")
        win.repo.db.conn.commit()
        page.load_more_rows()
        settle()
        assert requests[-1]["after"] is None
        assert page._current_summary["movement_count"] == 869
        assert page.movements_model.rowCount() == 869
        page.refresh()
        settle()
        # A concurrent insert while a page is in flight must restart the read.
        page.load_more_rows()
        win.repo.db.conn.execute(
            "INSERT INTO transactions(date,description,amount,category,account,kind) "
            "VALUES('2026-03-20','New',-5,'Casa','Conta principal','expense')"
        )
        win.repo.db.conn.commit()
        settle()
        assert requests[-1]["after"] is None
        assert page._current_summary["movement_count"] == 870
        assert any(row["description"] == "New" for row in page.movements_model._rows)
        page.search.setText("Comida 0001")
        page._search_timer.stop()
        page.load_more_rows()
        settle()
        assert page.movements_model.rowCount() == 1
        assert page._current_summary["movement_count"] == 1
    finally:
        win.close()
        for _ in range(250):
            if win._database_closed:
                break
            QTest.qWait(20)

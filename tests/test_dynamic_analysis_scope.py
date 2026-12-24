"""Regression checks for the exact selection behind Análise Dinâmica."""

import csv

import pytest
from PySide6.QtCore import QDate, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from database.engine import FinanceDB
from database.repo import Repo
from database.repo.analysis_scope import AnalysisScope
from main import LiquidFinanceApp
from services.export_documents import build_movements_pdf_html
from ui.chart_detail_support import open_movements_view


@pytest.fixture
def repo(tmp_path):
    db = FinanceDB(tmp_path / "analysis.sqlite3")
    try:
        yield Repo(db)
    finally:
        db.close()


def seed(repo):
    tx = repo.add_transaction("2026-02-02", "Mesmo nome", -100, "Casa", "Banco A")
    repo.update_transaction_with_meta(
        tx,
        {},
        merchant="Loja",
        payment_method="Cartão",
        subcategory="Fruta",
        purchase_date="2026-01-30",
        payment_date="2026-02-02",
    )
    repo.save_transaction_splits(tx, [("Saúde", 30), ("Casa", 70)])
    other = repo.add_transaction("2026-01-29", "Loja", -20, "Casa", "Banco B")
    repo.update_transaction_with_meta(other, {}, merchant="Loja Nova")
    refund = repo.add_transaction("2026-01-28", "Reembolso", 15, "Salário", "Banco B")
    repo.db.conn.execute(
        "INSERT INTO transactions(date,description,amount,category) VALUES(?,?,?,?)",
        ("2026-01-29", "Interna", -70, "Transferência Interna"),
    )
    repo.db.conn.commit()
    return tx, other, refund


def test_reconcile_all_dimensions(repo):
    tx, other, refund = seed(repo)
    period = "2026-01-15", "2026-01-31"
    for group in (
        "Categoria",
        "Conta",
        "Comerciante",
        "Subcategoria",
        "Forma de pagamento",
        "Mês",
    ):
        for basis in ("Pagamento", "Compra"):
            for kind in ("Despesas", "Receitas", "Todos", "Saldo"):
                groups = repo.dynamic_grouped(*period, group, basis, kind)
                for entry in groups:
                    scope = AnalysisScope(
                        *period, basis, kind, group, (entry["key"],), entry["label"]
                    )
                    result = repo.transactions_filtered_payload_operation(scope=scope)()
                    rows, totals = result["rows"], result["summary"]
                    ids = {r["id"] for r in rows}
                    assert (
                        len(rows)
                        == len(ids)
                        == entry["movements"]
                        == totals["movement_count"]
                    )
                    assert ids <= {tx, other, refund}
                    assert basis == "Compra" or tx not in ids
                    signed = kind == "Saldo"
                    assert (
                        sum(r["amount"] if signed else abs(r["amount"]) for r in rows)
                        == entry["total"]
                    )
                    assert (
                        totals["income"] + (-1 if signed else 1) * totals["expenses"]
                        == entry["total"]
                    )
                    if entry["label"] in (
                        "Loja",
                        "Fruta",
                        "Cartão",
                        "Banco A",
                        "Saúde",
                    ):
                        assert ids == {tx}
                    if entry["label"] in ("Sem subcategoria", "Não definido"):
                        assert tx not in ids
                    if entry["label"] == "Saúde":
                        assert (
                            rows[0]["amount"] == -30
                            and rows[0]["original_amount"] == -100
                        )
    scope = AnalysisScope(
        *period, "Compra", "Saldo", "Categoria", ("Casa", "Saúde"), "Outros"
    )
    data = repo.transactions_filtered_payload_operation(scope=scope, limit=1)()
    assert len(data["rows"]) == 1 and data["rows"][0]["amount"] == -100
    assert data["summary"]["movement_count"] == 2 and data["summary"]["expenses"] == 120
    narrowed = repo.transactions_filtered_payload_operation(
        scope=scope, category="Saúde"
    )()
    assert narrowed["summary"]["expenses"] == 30
    assert [r["amount"] for r in narrowed["rows"]] == [-30]
    assert (
        repo.transactions_filtered_payload_operation(
            scope=scope, search="impossivel"
        )()["rows"]
        == []
    )


def test_split_tie_preserves_existing_rows(repo):
    tx = repo.add_transaction("2026-01-02", "Teste", -0.25, "Casa", "Banco")
    repo.save_transaction_splits(tx, [("Casa", 14), ("Saúde", 86)])

    def amounts():
        return [
            r[0]
            for r in repo.db.conn.execute(
                "SELECT amount FROM transaction_splits WHERE transaction_id=? ORDER BY id",
                (tx,),
            )
        ]

    assert amounts() == [0.03, 0.22]
    repo.db.conn.execute(
        "UPDATE transaction_splits SET amount=CASE percent WHEN 14 THEN 0.04 ELSE 0.21 END"
    )
    repo.db.conn.commit()
    repo.update_transaction_with_meta(tx, {"amount": -0.25, "description": "Teste 2"})
    assert amounts() == [0.04, 0.21]


def test_ui_scope_preview_list_export_and_clear(empty_profile, tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    win = LiquidFinanceApp()
    try:
        win.repo.set_setting("backup_on_close", "0")
        win.auto_backup_timer.stop()
        win.subscription_reminder_timer.stop()
        tx, other, refund = seed(win.repo)
        win.goto("dinamica")
        win._finish_page_transition()
        page = win.pages["dinamica"]
        page.start.setDate(QDate(2026, 1, 15))
        page.end.setDate(QDate(2026, 1, 31))
        page.basis.setCurrentText("Compra")
        page.kind.setCurrentText("Saldo")
        page.group.setCurrentText("Mês")
        month = page._group_detail_scope({"label": "2026-01"})
        assert (month.start, month.end) == ("2026-01-15", "2026-01-31")
        for group, label in (
            ("Conta", "Banco A"),
            ("Subcategoria", "Fruta"),
            ("Forma de pagamento", "Cartão"),
            ("Comerciante", "Loja"),
            ("Categoria", "Saúde"),
        ):
            page.group.setCurrentText(group)
            item = {"label": label}
            preview = page._group_detail_payload(item)
            assert len(preview["rows"]) == 1
            page._open_group_movements(item)
            mov = win.pages["movimentos"]
            assert [r["id"] for r in mov.rows()] == [tx]
            assert mov._active_scope().basis == "Compra"
            assert label in mov.analysis_chip.text()
        for _ in range(250):
            QTest.qWait(20)
            if not mov._loader_task.is_running() and not mov._pending_load:
                break
        assert mov.movements_model.rowCount() == 1
        assert mov.movements_model.row_object(0)["amount"] == -30
        assert (
            not mov.movements_model.flags(mov.movements_model.index(0, 8))
            & Qt.ItemIsEditable
        )
        assert mov.filtered_summary()["expenses"] == 30
        assert mov.kind.currentText() == "Saldo"
        assert mov._current_summary["expenses"] == 30
        assert "original" in mov.movements_model._row_tooltip(mov.rows()[0])
        assert mov._active_scope().kind == "Saldo"
        assert dict((k, v) for k, v, _ in page.chart.items)["Saúde"] == -30
        assert "original" in preview["rows"][0]["subtitle"]
        assert "2026-01-30" in build_movements_pdf_html(mov.rows())
        assert "100 €" not in build_movements_pdf_html(mov.rows(), privacy=True)
        path = tmp_path / "filtered.csv"
        monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: (str(path), ""))
        monkeypatch.setattr(QMessageBox, "information", lambda *a: None)

        def exported():
            mov.export_csv()
            with path.open(encoding="utf-8-sig") as file:
                return list(csv.DictReader(file, delimiter=";"))

        (row,) = exported()
        assert float(row["valor"]) == -30 and float(row["valor_original"]) == -100
        assert row["data_analise"] == "2026-01-30"
        win.theme.privacy = True
        mov.update_export_privacy_labels()
        assert "Saúde" not in mov.analysis_chip.text()
        (private,) = exported()
        assert "100" not in private["valor_original"] and "30" not in private["valor"]
        win.theme.privacy = False
        state = mov.filter_state()
        mov.analysis_chip.click()
        assert mov._active_scope() is None
        mov.apply_filter_state(state)
        assert [r["id"] for r in mov.rows()] == [tx]
        open_movements_view(win, start="2026-01-15", end="2026-01-31")
        assert mov._active_scope() is None
        assert tx not in {r["id"] for r in mov.rows()}
        assert mov.kind.findText("Saldo") == -1
        for i in range(10):
            added = win.repo.add_transaction(
                "2026-01-19", f"Extra {i}", -(i + 1), "Casa", "Banco A"
            )
            win.repo.update_transaction_with_meta(added, {}, merchant=f"Grupo {i}")
        page.group.setCurrentText("Comerciante")
        page.kind.setCurrentText("Despesas")
        page.refresh()
        assert len(page.chart.other_members) == 2
        item = {"label": page.chart.items[-1][0]}
        page._open_group_movements(item)
        assert {r["merchant"] for r in mov.rows()} == set(page.chart.other_members)
        assert mov.filtered_summary()["expenses"] == page.chart.items[-1][1]
        mov._reset_page_filters()
        assert mov._active_scope() is None
    finally:
        win.close()
        app.processEvents()


def test_missing_values_and_stable_account_scope(repo):
    tx, other, refund = seed(repo)
    period = "2026-01-15", "2026-01-31"
    repo.update_transaction_with_meta(other, {}, merchant="Não definido")
    groups = repo.dynamic_grouped(*period, "Comerciante", "Compra", "Todos")
    assert len({g["label"] for g in groups}) == 3
    for key, expected in (("", refund), ("Não definido", other)):
        scope = AnalysisScope(*period, "Compra", "Todos", "Comerciante", (key,), "Loja")
        assert [
            r["id"]
            for r in repo.transactions_filtered_payload_operation(scope=scope)()["rows"]
        ] == [expected]
    key = next(
        g["key"]
        for g in repo.dynamic_grouped(*period, "Conta", "Compra")
        if g["label"] == "Banco A"
    )
    assert key.startswith("id:")
    repo.db.conn.execute("UPDATE transactions SET account='Alterada' WHERE id=?", (tx,))
    repo.db.conn.commit()
    scope = AnalysisScope(*period, "Compra", "Todos", "Conta", (key,), "Banco A")
    assert [
        r["id"]
        for r in repo.transactions_filtered_payload_operation(scope=scope)()["rows"]
    ] == [tx]
    repo.db.conn.execute("DELETE FROM transactions WHERE id=?", (tx,))
    repo.db.conn.commit()
    data = repo.transactions_filtered_payload_operation(scope=scope)()
    assert data["rows"] == [] and data["summary"]["movement_count"] == 0

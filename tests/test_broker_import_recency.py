"""Verify that the broker import date describes confirmed ledger rows."""

import json
from types import SimpleNamespace

import pytest

from database.engine import FinanceDB
from database.repo import Repo
from services.change_journal import ChangeJournalService
from services.imports import ImportService


MAPPING = {
    "date": "Data",
    "desc": "Descrição",
    "amount": "Valor",
    "account": "Conta",
    "reference": "Ref",
}


@pytest.fixture
def service(tmp_path, empty_profile):
    repo = Repo(FinanceDB(tmp_path / "ledger.sqlite3"))
    journal = ChangeJournalService(
        repo,
        attachments_directory=tmp_path / "attachments",
        journal_storage=tmp_path / "journal",
    )
    yield ImportService(repo, change_journal=journal)
    repo.db.close()


def _row(date, ref, account="Conta A", broker="DEGIRO"):
    return {
        "Data": date, "Descrição": f"Fluxo {ref}", "Valor": "10",
        "Conta": account, "Ref": ref, broker: "",
    }


def _import(service, rows, fingerprint="a"):
    return service.import_rows(
        rows, MAPPING, apply_rules=False, ignore_duplicates=True,
        source_sha256=fingerprint * 64,
    )


def test_recency_tracks_original_date_and_account_across_ledger_edits(service):
    first = _row("2026-11-30", "1")
    imported_id = _import(service, [first]).created_ids[0]
    _import(service, [_row("2026-11-24", "2", "Conta B")])
    _import(service, [_row("2026-11-25", "3", "Conta A", "XTB")])
    assert _import(service, [first]).skipped_duplicates == 1
    service.repo.update_transaction(imported_id, date="2026-12-01", account="Outra conta")
    assert service.latest_broker_import_dates() == [
        ("DEGIRO", "Conta A", "2026-11-30"),
        ("DEGIRO", "Conta B", "2026-11-24"),
        ("XTB", "Conta A", "2026-11-25"),
    ]

    cloned_id = service.repo.duplicate_transaction(imported_id)
    service.repo.delete_transaction(imported_id)
    assert service.repo.transaction_by_id(cloned_id)
    assert service.latest_broker_import_dates() == [
        ("DEGIRO", "Conta B", "2026-11-24"),
        ("XTB", "Conta A", "2026-11-25"),
    ]


def test_only_committed_rows_of_a_reviewed_batch_advance_latest_date(service):
    first = _row("2026-11-28", "old")
    _import(service, [first])
    rows = [first, _row("2026-11-30", "new"), _row("2026-12-01", "excluded")]
    review = service.review_batch(rows, MAPPING, apply_rules=False, source_sha256="b" * 64)
    review = review.choose(3, "exclude")
    result = service.import_reviewed_batch(review)
    assert result.created == 1
    assert result.skipped_duplicates == 1
    assert service.latest_broker_import_dates() == [("DEGIRO", "Conta A", "2026-11-30")]
    assert service.change_journal.undo_latest()
    assert service.latest_broker_import_dates() == [("DEGIRO", "Conta A", "2026-11-28")]


def test_legacy_recency_requires_live_import_entry_and_confirmed_raw_date(service):
    original = _row("2026-11-23", "legacy")
    evidence = {"original": original, "source_sha256": "c" * 64, "date_format": ""}
    payload = {
        "date": "2026-11-23", "description": "legacy", "amount": 10, "account": "Conta A",
        "notes": "Importado por extrato · " + json.dumps(evidence, ensure_ascii=False),
    }
    proven, edited = service.repo.import_transactions_batch([payload, {**payload, "date": "2026-12-04"}])
    service.change_journal.record_created_transactions([proven, edited], label="Importação legada")
    copy = service.repo.duplicate_transaction(proven)
    assert service.latest_broker_import_dates() == [("DEGIRO", "Conta A", "2026-11-23")]
    service.repo.delete_transaction(proven)
    assert service.repo.transaction_by_id(copy)
    assert service.latest_broker_import_dates() == []


def test_current_imports_need_no_legacy_journal_lookup(service, monkeypatch):
    def unexpected_lookup(_connection):
        pytest.fail("The legacy journal should only be read for candidate legacy rows")

    monkeypatch.setattr("database.broker_evidence.legacy_ids", unexpected_lookup)
    assert service.latest_broker_import_dates() == []
    _import(service, [_row("2026-11-24", "bank", broker="Banco")])
    _import(service, [_row("2026-11-25", "broker")])
    assert service.latest_broker_import_dates() == [("DEGIRO", "Conta A", "2026-11-25")]


def test_import_page_masks_history_in_privacy_mode(service):
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtWidgets import QApplication
    from ui.pages.tools import SmartImportPage

    qapp = QApplication.instance() or QApplication([])
    app = SimpleNamespace(
        repo=service.repo, import_service=service, analytics_service=None,
        payments_service=None, theme=SimpleNamespace(privacy=False),
    )
    page = SmartImportPage(app)
    try:
        page.refresh()
        assert "sem movimentos importados confirmados" in page.broker_import_status.text()
        _import(service, [_row("2026-11-30", "1")])
        page.refresh()
        assert page.broker_import_status.text() == "DEGIRO / Conta A · Último movimento importado · 30/11/2026"
        app.theme.privacy = True
        page.update_export_privacy_labels()
        assert page.broker_import_status.text() == "Histórico de importação oculto"
    finally:
        page.close()
        page.deleteLater()
        QCoreApplication.sendPostedEvents(page, QEvent.DeferredDelete)
        qapp.processEvents()



def test_indexed_date_survives_note_edit_rename_and_delete_undo(service):
    tx = _import(service, [_row("2026-11-18", "ABC")]).created_ids[0]
    db = service.repo.db.conn
    service.repo.update_transaction(tx, notes="Observação manual", date="2026-12-10")
    db.execute("UPDATE financial_accounts SET name='Renomeada' WHERE name='Conta A'")
    db.execute("UPDATE transactions SET account='Renomeada' WHERE id=?", (tx,))
    db.commit()
    expected = [("DEGIRO", "Renomeada", "2026-11-18")]
    assert service.latest_broker_import_dates() == expected
    service.change_journal.delete_transactions([tx], label="Teste")
    assert service.latest_broker_import_dates() == []
    assert service.change_journal.undo_latest()
    assert service.latest_broker_import_dates() == expected
    assert service.repo.transaction_by_id(tx)["notes"] == "Observação manual"
    assert db.execute("PRAGMA foreign_key_check").fetchall() == []


def test_index_lookup_uses_no_transaction_notes_and_honours_rollback(service):
    from database.broker_evidence import LATEST_SQL
    conn = service.repo.db.conn
    _import(service, [_row("2026-11-18", "A")])
    plan = [r[3] for r in conn.execute("EXPLAIN QUERY PLAN " + LATEST_SQL)]
    assert any("idx_broker_import_latest" in step for step in plan)
    assert all("transactions" not in step for step in plan)
    conn.execute("SAVEPOINT rollback_import")
    from database.broker_evidence import PREFIX
    service.repo.import_transactions_batch([{
        "date": "2026-12-12", "description": "Reverter", "amount": 1, "account": "Conta A",
        "bind_import_provenance": True,
        "notes": PREFIX + json.dumps({"broker_dialect": "DEGIRO", "movement_date": "2026-12-12",
                                     "source_sha256": "b" * 64}),
    }], commit=False)
    assert service.latest_broker_import_dates()[0][2] == "2026-12-12"
    conn.execute("ROLLBACK TO rollback_import")
    conn.execute("RELEASE rollback_import")
    assert service.latest_broker_import_dates()[0][2] == "2026-11-18"


def test_rebuild_ignores_invalid_evidence_and_unconfirmed_legacy(service):
    from database.broker_evidence import PREFIX, verified_rows, statement_rows
    from database.broker_evidence import recover_rows
    db = service.repo.db.conn
    tx = _import(service, [_row("2026-10-10","1")]).created_ids[0]
    valid = json.loads(service.repo.transaction_by_id(tx)["notes"].removeprefix(PREFIX))
    for changes in ({"movement_date":"2026-02-31"}, {"movement_date":""},
                    {"import_transaction_id": True}, {"source_sha256":"bad"},
                    {"import_account_id":"   "}, {"import_account":"\x00"},
                    {"broker_dialect":"Unknown"}, {"import_transaction_id": tx+1}):
        raw = json.dumps({**valid, **changes}, sort_keys=True)
        assert not list(verified_rows(db, [(tx,"2026-10-10","A","id",PREFIX+raw)]))
    rows = list(verified_rows(db, statement_rows(db)))
    assert len(rows) == 1
    db.execute("DELETE FROM broker_import_evidence")
    recover_rows(db, [tx])
    assert service.latest_broker_import_dates() == [("DEGIRO","Conta A","2026-10-10")]
    legacy = {"original":_row("2026-10-10","2"), "source_sha256":"d"*64}
    assert not list(verified_rows(db, [(9999,"2026-10-10","A","id",PREFIX+json.dumps(legacy))]))
    db.rollback()


def test_imported_rule_preview_and_undo_preserve_evidence(service):
    tx = _import(service, [_row("2026-11-18", "XYZ")]).created_ids[0]
    repo = service.repo
    before = service.latest_broker_import_dates()
    old = repo.transaction_by_id(tx)["category"]
    repo.add_category_rule("Fluxo XYZ", "Rendimento especial", [])
    preview = repo.preview_category_rules([tx])
    assert preview["changed_ids"] == [tx]
    service.change_journal.run_with_snapshot(
        [tx], lambda: repo.apply_category_rules_to_transactions([tx], commit=False),
        label="Importação revista", action_type="bulk_edit",
    )
    assert repo.transaction_by_id(tx)["category"] == "Rendimento especial"
    assert service.change_journal.undo_latest()
    assert repo.transaction_by_id(tx)["category"] == old
    assert service.latest_broker_import_dates() == before

"""Regressions for broken subscription forms, AI rules, sheets and undo."""

from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from PySide6.QtCore import QPoint, QRect
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox, QPushButton, QVBoxLayout, QWidget

from database.engine import FinanceDB
from database.repo import Repo
from services.change_journal import ChangeJournalService


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def repo(tmp_path):
    value = Repo(FinanceDB(tmp_path / "finance.sqlite3"))
    value.db.conn.commit()
    yield value
    value.close()


@pytest.fixture
def journal(repo, tmp_path):
    return ChangeJournalService(
        repo,
        attachments_directory=tmp_path / "files",
        journal_storage=tmp_path / "journal",
    )


def _rows(repo, table):
    return [dict(row) for row in repo.q(f"SELECT * FROM {table} ORDER BY id")]


def _subscription(repo):
    return repo.add_subscription(
        "Streaming", 12.99, "Subscrições", 5, "Mensal", next_renewal_date="2027-01-05"
    )


CREATE = {
    "subscriptions": _subscription,
    "goals": lambda repo: repo.add_goal("Viagem", 1000, 100, 50, "2027-06-01"),
    "monthly_goals": lambda repo: repo.add_monthly_goal(
        "2026-12", "Poupar", "Poupar pelo menos", "", 200
    ),
    "scheduled_payments": lambda repo: repo.add_scheduled_payment(
        "Seguro", "Diversos", "", 40, "Conta principal", "", "2026-12-01", 1, 12
    ),
    "planned_purchases": lambda repo: repo.add_planned_purchase(
        "Portátil", 900, 100, "2027-03-01", "Alta"
    ),
}


@pytest.mark.parametrize("table", CREATE)
def test_deleting_a_planning_record_can_be_undone(repo, journal, table):
    repo.db.conn.execute(f"DELETE FROM {table}")
    repo.db.conn.commit()
    CREATE[table](repo)
    before = _rows(repo, table)
    assert len(before) == 1

    journal.delete_planning_entity(table, before[0]["id"], label="Eliminar")
    assert not repo.db.conn.in_transaction
    assert _rows(repo, table) == []

    assert journal.undo_latest()["status"] == "undone"
    assert not repo.db.conn.in_transaction
    assert _rows(repo, table) == before


def test_undo_restores_subscription_history_and_survives_a_reused_id(repo, journal):
    repo.db.conn.execute("DELETE FROM subscriptions")
    repo.db.conn.commit()
    old = _subscription(repo)
    kept = repo.add_transaction("2026-11-05", "Streaming", -12.99, "Subscrições")
    lost = repo.add_transaction("2026-12-05", "Streaming", -12.99, "Subscrições")
    for day, transaction in (("2026-11-05", kept), ("2026-12-05", lost)):
        repo.db.conn.execute(
            "INSERT INTO subscription_occurrences(subscription_id,due_date,transaction_id)"
            " VALUES(?,?,?)",
            (old, day, transaction),
        )
    repo.db.conn.commit()

    journal.delete_planning_entity("subscriptions", old, label="Eliminar")
    # A restored or migrated database may have lost its ID sequence.
    replacement = repo.add_subscription("Outra", 5, "Subscrições", 1, "Mensal")
    repo.db.conn.execute("UPDATE subscriptions SET id=? WHERE id=?", (old, replacement))
    replacement = old
    repo.db.conn.execute("DELETE FROM transactions WHERE id=?", (lost,))
    repo.db.conn.commit()

    journal.undo_latest()
    names = {row["name"]: row["id"] for row in _rows(repo, "subscriptions")}
    assert names["Outra"] == replacement
    restored = names["Streaming"]
    assert restored != replacement
    # The charge history must return, or the app would bill those dates again.
    assert [
        (row["subscription_id"], row["due_date"], row["transaction_id"])
        for row in _rows(repo, "subscription_occurrences")
    ] == [(restored, "2026-11-05", kept), (restored, "2026-12-05", None)]


def test_undo_reconnects_goal_movements(repo, journal):
    goal = repo.add_goal("Férias", 1000, 100, 50, "2027-06-01")
    linked = repo.add_transaction("2026-12-01", "Depósito", -50, "Diversos")
    repo.db.conn.execute("UPDATE transactions SET goal_id=? WHERE id=?", (goal, linked))
    repo.db.conn.commit()
    before = repo.q("SELECT * FROM transactions WHERE id=?", (linked,))[0]

    journal.delete_planning_entity("goals", goal, label="Eliminar")
    detached = repo.q("SELECT * FROM transactions WHERE id=?", (linked,))[0]
    assert detached["goal_id"] is None and detached["goal_name_snapshot"] == "Férias"

    journal.undo_latest()
    assert dict(repo.q("SELECT * FROM transactions WHERE id=?", (linked,))[0]) == dict(before)


def test_failed_delete_keeps_the_record_and_leaves_no_undo_entry(
    repo, journal, monkeypatch
):
    goal = repo.add_goal("Férias", 1000, 100, 50, "2027-06-01")

    def fail(*_args, **_kwargs):
        raise RuntimeError("history failure")

    monkeypatch.setattr(repo, "record_financial_state_snapshot", fail)
    with pytest.raises(RuntimeError, match="history failure"):
        journal.delete_planning_entity("goals", goal, label="Eliminar")
    assert repo.goal_by_id(goal) is not None
    assert journal.latest_available() is None


def test_tampered_planning_payload_is_refused(repo, journal):
    goal = repo.add_goal("Férias", 1000, 100, 50, "2027-06-01")
    journal.delete_planning_entity("goals", goal, label="Eliminar")
    for change in (
        {"table": "settings"},
        {"children": {"transactions": []}},
        {"links": {"transactions": [{"id": 1, "amount": 5}]}},
        {"row": {"id": goal, "nonexistent": 1}},
    ):
        payload = {
            "undo_kind": "restore_deleted_planning", "table": "goals",
            "row": {"id": goal, "name": "Férias"}, "children": {}, "links": {},
        } | change
        repo.db.conn.execute("UPDATE change_journal SET payload_json=?", (json.dumps(payload),))
        repo.db.conn.commit()
        with pytest.raises(RuntimeError):
            journal.undo_latest()
        assert repo.goal_by_id(goal) is None


@pytest.mark.parametrize("editing", [False, True])
def test_subscription_form_saves(qapp, repo, monkeypatch, editing):
    import ui.pages.subscriptions as module

    subscription = _subscription(repo) if editing else None
    count = len(_rows(repo, "subscriptions"))

    class Dialog(module.SubscriptionDialog):
        def exec(self):
            self.name.setText("Ginásio")
            self.amount.setValue(30)
            self.renewal.setValue(12)
            return QDialog.Accepted

    monkeypatch.setattr(module, "SubscriptionDialog", Dialog)
    owner = QWidget()
    page = SimpleNamespace(
        repo=repo, app=owner, selected_id=lambda: subscription, _select_id=MagicMock()
    )
    owner.notify_data_changed = MagicMock()
    action = module.SubscriptionsPage.edit_selected if editing else module.SubscriptionsPage.add_subscription
    action(page)

    rows = {row["name"]: row for row in _rows(repo, "subscriptions")}
    assert rows["Ginásio"]["renewal_day"] == 12
    assert len(rows) == count + (0 if editing else 1)
    owner.notify_data_changed.assert_called_once()


def test_ai_receives_learned_rules_and_the_confirmation_mentions_them(
    qapp, repo, monkeypatch
):
    import ui.pages.ai as module

    repo.add_category_rule("ginasio xpto", "Lazer", [])
    prompts, texts = [], []
    service = MagicMock()
    service.repo = repo
    service.preferences.return_value = {
        "anonymize": True,
        "ask_before_details": True,
    }
    service.uncategorized_context.return_value = []
    service.sanitize_transaction_rows.return_value = [
        {"id": 1, "description": "x", "amount": -1}
    ]
    service.sanitize_text.side_effect = str
    service.detailed_payload_fields.return_value = ["descrição"]
    service.month_context.return_value = {}
    service.prepare_generate.side_effect = lambda prompt, **_k: prompts.append(prompt)

    def confirm(box):
        texts.append(box.informativeText())
        return QMessageBox.Yes

    monkeypatch.setattr(QMessageBox, "exec", confirm)

    class Page(QWidget):
        run_ai = module.AIAssistantPage.run_ai
        _confirm_detailed_payload = module.AIAssistantPage._confirm_detailed_payload

        def __getattr__(self, name):
            value = MagicMock()
            setattr(self, name, value)
            return value

    page = Page()
    page.ai_service = service
    page.ai_task = MagicMock()
    page.ai_task.is_running.return_value = False
    page.app = SimpleNamespace(theme=SimpleNamespace(privacy=False))
    page.run_ai("categories")

    assert texts and "regra(s) de categorias" in texts[0]
    assert prompts and "ginasio xpto" in prompts[0]


def test_sheet_of_a_tall_scrolled_page_stays_inside_the_window(qapp):
    from PySide6.QtWidgets import QScrollArea

    from ui.core.widgets import LiquidSheetDialog

    window = QScrollArea()
    window.setGeometry(100, 100, 900, 600)
    page = QWidget()
    page.setFixedSize(880, 1800)
    window.setWidget(page)
    window.show()
    qapp.processEvents()
    dialog = LiquidSheetDialog(page)
    try:
        layout = QVBoxLayout()
        button = QPushButton("Guardar")
        layout.addWidget(button)
        dialog.set_content_layout(layout)
        dialog.show()
        qapp.processEvents()
        visible = QRect(window.mapToGlobal(QPoint(0, 0)), window.size())
        assert visible.contains(dialog.geometry())
        assert dialog.height() <= 600
    finally:
        dialog.close()
        window.close()

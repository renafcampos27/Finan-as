"""Search, selection, forms, exports and idle cost of the daily screens."""

from __future__ import annotations

import os
import time
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest

from database.engine import FinanceDB
from database.repo import Repo
from services.analytics import AnalyticsService
from services.app_updates import remove_old_downloads
from services.change_journal import ChangeJournalService
from services.imports import ImportService
from services.payments import PaymentsService
from utils.helpers import decimal_comma
from utils.output_security import csv_decimal_row

ACCOUNT = "Conta principal"


@pytest.fixture
def qapp():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


@pytest.fixture
def repo(tmp_path: Path):
    database = FinanceDB(tmp_path / "diario.sqlite3")
    yield Repo(database)
    database.conn.close()


# --- Search ---------------------------------------------------------------


@pytest.fixture
def searchable(repo):
    repo.add_transaction("2026-12-24", "Café Avião", -3.5, "Diversos", ACCOUNT)
    repo.add_transaction("2026-12-10", "Pão & Açúcar", -1234.56, "Diversos", ACCOUNT)
    repo.add_transaction("2026-12-11", "Cafeteira", -20, "Diversos", ACCOUNT)
    return repo


@pytest.mark.parametrize(
    ("text", "found"),
    [
        ("cafe", {"Café Avião", "Cafeteira"}), ("CAFÉ", {"Café Avião", "Cafeteira"}),
        ("cafe aviao", {"Café Avião"}), ("pão", {"Pão & Açúcar"}), ("ac", {"Pão & Açúcar"}),
        ("acucar", {"Pão & Açúcar"}), ("1234,56", {"Pão & Açúcar"}),
        ("1.234,56 €", {"Pão & Açúcar"}), ("24/12/2026", {"Café Avião"}),
        ("cafa", set()), ("100%", set()), ("'; DROP TABLE transactions; --", set()),
    ],
)
def test_search_ignores_accents_and_finds_amounts_and_dates(searchable, text, found):
    rows = searchable.transactions_filtered(search=text)
    assert {row["description"] for row in rows} == found


# --- Files ----------------------------------------------------------------


def test_exported_decimals_use_the_portuguese_comma():
    assert csv_decimal_row(["Casa", 1234.5, 3, None]) == ["Casa", "1234,50", 3, None]
    assert csv_decimal_row([0.92345678], exact=True) == ["0,92345678"]
    assert decimal_comma(2.55) == "2,5" or decimal_comma(2.55) == "2,6"


@pytest.mark.parametrize(
    ("headers", "bank"),
    [
        (["Data mov.", "Data valor", "Descrição", "Débito", "Crédito", "Saldo contabilístico"], "CGD"),
        (["Data Operação", "Data valor", "Descrição", "Montante( EUR )", "Saldo Contabilístico( EUR )"], "Santander"),
        (["Data lançamento", "Data valor", "Descrição", "Montante", "Tipo", "Saldo"], "BCP"),
    ],
)
def test_each_bank_is_named_correctly(headers, bank):
    assert bank in ImportService.detect_bank_dialect(headers)


def test_old_update_packages_are_removed_and_recent_ones_kept(tmp_path):
    folders = {}
    for name, age in (("velha", 3 * 86400), ("nova", 60)):
        folder = tmp_path / f"financas-update-{name}"
        folder.mkdir()
        marker = folder / ".update-workdir"
        marker.write_text("FinancasPessoais", encoding="ascii")
        os.utime(marker, (time.time() - age,) * 2)
        folders[name] = folder
    foreign = tmp_path / "financas-update-outra"
    foreign.mkdir()
    assert remove_old_downloads(tmp_path) == 1
    assert not folders["velha"].exists()
    assert folders["nova"].exists() and foreign.exists()


# --- Goals and debts ------------------------------------------------------


def test_spending_goal_counts_each_part_of_a_split(repo):
    movement = repo.add_transaction("2026-12-05", "Hiper", -100, "Supermercado", ACCOUNT)
    repo.save_transaction_splits(movement, [("Supermercado", 60), ("Lazer", 40)])
    analytics = AnalyticsService(repo, PaymentsService(repo))
    for category, target, state in (
        ("Supermercado", 80, "Dentro do limite"), ("Lazer", 30, "Ultrapassado"),
    ):
        repo.add_monthly_goal("2026-12", category, "Gastar no máximo", category, target)
        goal = [row for row in repo.monthly_goals("2026-12") if row["name"] == category][0]
        assert analytics.monthly_goal_progress(goal)[2] == state


def test_monthly_goal_can_be_edited(repo):
    repo.add_monthly_goal("2026-12", "Antiga", "Gastar no máximo", "Lazer", 50)
    goal = repo.monthly_goals("2026-12")[0]
    repo.update_monthly_goal(goal["id"], "Nova", "Poupar pelo menos", "", 300, "nota")
    row = repo.monthly_goals("2026-12")[0]
    assert (row["name"], row["goal_type"], row["target_value"], row["notes"]) == (
        "Nova", "Poupar pelo menos", 300, "nota",
    )
    with pytest.raises(ValueError):
        repo.update_monthly_goal(9999, "x", "y", "", 1)


def test_deleted_debt_can_be_brought_back(repo):
    journal = ChangeJournalService(repo)
    identity = repo.add_liability("Carro", "Crédito automóvel", "Banco", 9000, 3.375, 200)
    before = dict(repo.liabilities()[0])
    journal.delete_planning_entity("liabilities", identity, label="Eliminar dívida")
    assert repo.liabilities() == []
    assert journal.undo_latest()["status"] == "undone"
    assert dict(repo.liabilities()[0]) == before


# --- Forms ----------------------------------------------------------------


def test_forms_do_not_invent_data(qapp, repo):
    from ui.dialogs import (
        GoalDialog, LiabilityDialog, PlannedPurchaseDialog, SubscriptionDialog, TransactionDialog,
    )

    movement = repo.add_transaction("2026-12-05", "Sem método", -10, "Diversos", ACCOUNT)
    form = TransactionDialog(repo, None, row=repo.transaction_by_id(movement))
    assert form.extended_data()["payment_method"] == ""

    goal = GoalDialog(repo)
    assert goal.get_data()["deadline"] == ""
    goal.deadline.setDate(goal.deadline.date().addDays(3))
    assert goal.get_data()["deadline"] != ""

    row = {"name": "Bicicleta", "target_amount": 300, "saved_amount": 0, "desired_date": "",
           "priority": "Média", "notes": ""}
    assert PlannedPurchaseDialog(None, row).get_data()["date"] == ""

    repo.add_subscription("Net", 15, "Subscrições", 28, "Mensal", next_renewal_date="2026-10-28")
    late = SubscriptionDialog(repo, None, repo.subscriptions()[0])
    assert late.get_data()["next_renewal_date"] == "2026-10-28"

    repo.add_liability("Casa", "Crédito habitação", "Banco", 100000, 3.375, 500)
    assert LiabilityDialog(None, repo.liabilities()[0]).interest_rate.value() == 3.375


@pytest.mark.parametrize(("typed", "asked"), [("", False), ("Compra nova", True)])
def test_escape_asks_only_when_something_would_be_lost(qapp, repo, monkeypatch, typed, asked):
    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QMessageBox

    from ui.dialogs import TransactionDialog

    questions = []

    def question(*_args):
        questions.append(True)
        return QMessageBox.StandardButton.Yes

    monkeypatch.setattr(QMessageBox, "question", staticmethod(question))
    dialog = TransactionDialog(repo, None)
    dialog.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)

    def leave() -> None:
        dialog.desc.setText(typed)
        QTest.keyClick(dialog, Qt.Key.Key_Escape)

    QTimer.singleShot(50, leave)
    assert dialog.exec() == 0
    assert bool(questions) is asked


def test_dialogs_are_released_after_use(qapp, repo):
    from PySide6.QtCore import QCoreApplication, QEvent, Qt, QTimer
    from PySide6.QtWidgets import QWidget

    from ui.dialogs import TransactionDialog

    owner = QWidget()
    for _ in range(3):
        dialog = TransactionDialog(repo, owner)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        QTimer.singleShot(20, dialog, dialog.reject)
        dialog.exec()
        assert dialog.desc.text() == ""  # Still readable by the code that opened it.
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert owner.findChildren(TransactionDialog) == []
    owner.deleteLater()


# --- Pages ----------------------------------------------------------------


@pytest.fixture
def window(qapp, empty_profile):
    from PySide6.QtCore import Qt

    import main

    win = main.LiquidFinanceApp()
    win.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
    win.repo.set_setting("backup_on_close", "0")
    win.auto_backup_timer.stop()
    win.subscription_reminder_timer.stop()
    for day in range(1, 8):
        win.repo.add_transaction(f"2026-03-0{day}", f"Loja {day}", -day, "Diversos", ACCOUNT)
    win.resize(1440, 900)
    win.show()
    yield win
    win.close()
    win.deleteLater()
    qapp.processEvents()


def test_movements_page_keeps_the_choice_of_the_user(window):
    from PySide6.QtCore import QItemSelectionModel as Selection
    from PySide6.QtTest import QTest

    window.goto("movimentos")
    page = window.pages["movimentos"]
    page.period.setCurrentText("Tudo")
    for _ in range(50):
        QTest.qWait(100)
        if page.movements_model.rowCount() > 4:
            break
    assert not page.edit_btn.isEnabled()
    model, selection = page.movements_model, page.table.selectionModel()
    for row in range(4):
        selection.select(
            model.index(row, 0), Selection.SelectionFlag.Select | Selection.SelectionFlag.Rows
        )
    chosen = set(page.selected_ids())
    assert len(chosen) == 4 and page.edit_btn.isEnabled()
    page.force_refresh_after_save(next(iter(chosen)))
    assert set(page.selected_ids()) == chosen

    # A date chosen by hand is the period, and the split page opens the movement.
    page.period.setCurrentText("Mês atual")
    page.start.setDate(page.start.date().addMonths(-2))
    assert page.period.currentText() == "Personalizado"
    expense = next(row for row in page.repo.transactions_filtered(kind="Despesas"))
    assert window.pages["divisao"].select_transaction(expense["id"])
    assert expense["description"] in window.pages["divisao"].tx.currentText()

    # The settings page never turns privacy off by itself.
    window.goto("definicoes")
    window.goto("dashboard")
    window.toggle_privacy()
    window.goto("definicoes")
    settings = window.pages["definicoes"]
    settings.primary_color_cb.setCurrentText("Verde")
    assert window.theme.privacy and settings.privacy.isChecked()


def test_pages_agree_on_the_month_and_the_app_rests_when_idle(window):
    from PySide6.QtTest import QTest

    today = date.today()
    start, end, _key = window.repo.month_period(today.year, today.month)
    assert window.pages["panorama"].selected_period()[:2] == (start, end)
    assert window.pages["historico"].period() == (start, end)

    window.goto("dashboard")
    calls = []
    page = window.pages["dashboard"]
    original = page.reflow_dashboard
    page.reflow_dashboard = lambda: (calls.append(1), original())
    # Loading takes a while; what matters is that the layout then stays still.
    quiet = False
    for _ in range(20):
        calls.clear()
        QTest.qWait(500)
        quiet = not calls
        if quiet:
            break
    assert quiet


def test_purchase_marked_as_bought_leaves_the_plan(window, monkeypatch):
    window.repo.add_planned_purchase("Bicicleta", 300, 0, "", "Média", "")
    window.goto("planeador")
    page = window.pages["planeador"]
    page.refresh()
    page.table.selectRow(0)
    asked = {}
    monkeypatch.setattr(window, "quick_add", lambda **values: asked.update(values) or True)
    page.mark_as_bought()
    assert asked == {"description": "Bicicleta", "amount": 300}
    assert window.repo.planned_purchases() == []


def test_one_card_is_never_left_alone_on_a_row(qapp):
    from PySide6.QtWidgets import QGridLayout, QLabel, QWidget

    from ui.core.page import BasePage

    host = QWidget()
    grid = QGridLayout(host)
    for index in range(4):
        grid.addWidget(QLabel(str(index)), 0, index)
    page = SimpleNamespace(
        _responsive_grids=[], _qt_object_is_valid=lambda _item: True,
        _responsive_column_count=lambda maximum, minimum, spacing: min(3, maximum),
    )
    BasePage.reflow_responsive_grid(page, grid, 4, 200)
    rows = [grid.getItemPosition(index)[0] for index in range(grid.count())]
    assert sorted(rows) == [0, 0, 1, 1]

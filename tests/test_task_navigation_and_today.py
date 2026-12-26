"""The menu follows tasks, long pages have tabs, and everyday things are quick."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from PySide6.QtCore import QDate, Qt
from PySide6.QtGui import QColor, QValidator
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication,
    QLineEdit,
    QMessageBox,
    QVBoxLayout,
    QWidget,
)

from main import LiquidFinanceApp
from services.month_story import StoryFact, story_window
from ui.command_palette import CommandPaletteDialog
from ui.components.month_story import MonthStoryCard
from ui.components.movement_editor import MovementEditor
from ui.components.section_bar import SectionBar
from ui.components.today import SpendTodayCard, UpcomingBillsCard
from ui.core.theme import Theme
from ui.core.widgets import EuroSpinBox
from ui.navigation import NAVIGATION_GROUPS, WORKSPACES, all_navigation_items
from ui.pages.dashboard_layout import (
    DASHBOARD_CARD_SPECS,
    DASHBOARD_SECTIONS,
    plan_section_layout,
)
from utils.helpers import eur


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def window(app, empty_profile):
    win = LiquidFinanceApp()
    win.repo.set_setting("backup_on_close", "0")
    win.auto_backup_timer.stop()
    win.subscription_reminder_timer.stop()
    win.setAttribute(Qt.WA_DontShowOnScreen)
    win.resize(1440, 900)
    win.show()
    yield win
    win.close()
    for _ in range(250):
        if win._database_closed:
            break
        QTest.qWait(20)


def _load_movements(win):
    win.goto("movimentos")
    page = win.pages["movimentos"]
    page.period.setCurrentText("Tudo")
    page.refresh()
    for _ in range(400):
        QApplication.processEvents()
        if not page._loader_task.is_running() and not page._pending_load:
            break
        QTest.qWait(10)
    return page


def test_every_page_is_one_click_from_a_single_menu_entry() -> None:
    entries = [item.key for group in NAVIGATION_GROUPS for item in group.items]
    assert len(entries) == 11 and len(NAVIGATION_GROUPS) == 3
    homes = [key for space in WORKSPACES for key in space.page_keys]
    assert len(homes) == len(set(homes))
    assert all(space.primary_key in entries for space in WORKSPACES)
    assert {item.key for item in all_navigation_items()} == {*homes, *entries}


def test_every_dashboard_card_has_exactly_one_section() -> None:
    placed = [name for _key, _label, names in DASHBOARD_SECTIONS for name in names]
    assert sorted(placed) == sorted(spec.key for spec in DASHBOARD_CARD_SPECS)


def test_pairs_share_a_row_only_when_both_are_there() -> None:
    both = plan_section_layout("today", ["insights", "upcoming", "chart"], 2)
    assert [(p.key, p.row, p.column, p.column_span) for p in both] == [
        ("insights", 0, 0, 1),
        ("upcoming", 0, 1, 1),
        ("chart", 1, 0, 2),
    ]
    alone = plan_section_layout("today", ["upcoming", "chart"], 2)
    assert [(p.row, p.column_span) for p in alone] == [(0, 2), (1, 2)]
    narrow = plan_section_layout("today", ["insights", "upcoming"], 1)
    assert [p.row for p in narrow] == [0, 1]


def test_an_unknown_section_falls_back_to_the_first(app) -> None:
    bar = SectionBar((("a", "A & B"), ("b", "B")))
    chosen: list[str] = []
    bar.changed.connect(chosen.append)
    assert bar.set_active("apagado") == "a"
    bar.buttons["b"].click()
    assert chosen == ["b"] and bar.buttons["b"].isChecked()
    assert not bar.buttons["a"].isChecked()
    assert bar.buttons["a"].text() == "A && B"


def test_the_day_card_hides_every_amount_in_privacy(app) -> None:
    card = SpendTodayCard()
    info = {
        "available": True,
        "liquid_balance": 1234.0,
        "committed_30d": 34.0,
        "amount": 700.0,
        "daily_allowance": 100.0,
        "until": "2026-12-31",
        "limited_by": "budget",
        "budget_used": 0.4,
        "tone": "positive",
    }
    card.set_data(info, privacy=False)
    assert card.amount_label.text() == eur(100.0, False)
    assert card.left_label.text() == "Restam 700 € no orçamento até 31/12"
    assert not card.bar.isHidden() and card.bar.value() == 40
    card.set_data(info, privacy=True)
    shown = card.amount_label.text() + card.left_label.text() + card.toolTip()
    assert not any(figure in shown for figure in ("100", "700", "1 234", "34 €"))
    assert card.bar.isHidden()
    card.set_data({"available": False}, privacy=False)
    assert card.amount_label.text() == "—"


def test_next_bills_are_the_soonest_expenses(app) -> None:
    card, today = UpcomingBillsCard(), date(2026, 12, 25)
    card.set_events(
        [
            {"date": "2027-01-04", "amount": -13.0, "name": "Streaming"},
            {"date": "2026-12-24", "amount": -99.0, "name": "Passado"},
            {"date": "2026-12-26", "amount": -20.0, "name": "Software"},
            {"date": "2026-12-26", "amount": 900.0, "name": "Salário"},
        ],
        privacy=False,
        today=today,
    )
    texts = [
        card.grid.itemAt(i).widget().text() for i in range(card.grid.count())
    ]
    assert texts == ["Amanhã", "Software", "20 €", "04/01", "Streaming", "13 €"]


def test_the_editor_only_reports_what_changed(app) -> None:
    editor = MovementEditor()
    row = {
        "id": 7,
        "description": "Cinema",
        "amount": -19.0,
        "category": "Lazer",
        "account": "Antiga",
        "notes": "",
    }
    editor.load(row, ["Casa", "Lazer"], ["Conta principal"])
    assert editor.changes() == {} and editor.save_btn.isHidden()
    assert editor.account.currentText() == "Antiga"
    editor.amount.setValue(21.5)
    editor.category.setCurrentText("Casa")
    assert editor.changes() == {"amount": -21.5, "category": "Casa"}
    assert not editor.save_btn.isHidden()
    editor.load({**row, "description": "Outra leitura"}, ["Casa", "Lazer"], [])
    assert editor.amount.value() == 21.5, "um recarregamento não apaga o que se escreve"
    editor.restore()
    assert editor.changes() == {}
    editor.clear()
    assert editor.description.text() == "" and editor.changes() == {}


def test_the_dashboard_opens_short_and_remembers_the_tab(window) -> None:
    page = window.pages["dashboard"]
    page.start_initial_load()
    QTest.qWait(300)
    assert page._active_section == "today"
    assert not page.chart_card.isHidden() and page.donut_card.isHidden()
    page.section_bar.buttons["categories"].click()
    QTest.qWait(50)
    assert not page.donut_card.isHidden()
    assert page.today_card.isHidden() and page.metrics_host.isHidden()
    assert window.repo.setting("dashboard_section") == "categories"


def test_page_buttons_sit_beside_the_title_while_they_fit(window) -> None:
    window.goto("subscricoes")
    page = window.pages["subscricoes"]
    page.resize(2400, 700)
    assert page.header.indexOf(page._page_actions) >= 0
    page.resize(420, 700)
    assert page.header.indexOf(page._page_actions) < 0
    assert page._page_actions_row.indexOf(page._page_actions) >= 0


def test_the_bell_opens_the_alerts(window) -> None:
    window.goto("centro")
    page = window.pages["centro"]
    page.show_section("forecast")
    window.goto("dashboard")
    window.alerts_btn.click()
    assert window._current_page_key == "centro"
    assert not page.alerts.isHidden() and page.cashflow_card.isHidden()


def test_a_sentence_is_saved_or_opens_the_form_filled_in(window, monkeypatch) -> None:
    yesterday = date.today() - timedelta(days=1)
    window.repo.add_transaction(
        yesterday.isoformat(), "Almoço", -9, "Restaurantes", "Conta principal"
    )
    seen: list[tuple] = []

    def fake_exec(dialog):
        seen.append(
            (
                dialog.desc.text(),
                dialog.amount.value(),
                dialog.kind.currentText(),
                dialog.payment_date.date(),
                dialog.category.currentText(),
            )
        )
        return 0

    monkeypatch.setattr("main.TransactionDialog.exec", fake_exec)
    palette = CommandPaletteDialog(window)
    palette.search.setText("almoço 12,50 ontem")
    assert "Registar" in palette.results.item(0).text()
    palette.accept()
    assert palette.execute_selected()
    # Nothing was missing, so there is no form to confirm.
    assert seen == []
    saved = window.repo.q("SELECT * FROM transactions ORDER BY id DESC LIMIT 1")[0]
    assert (saved["description"], saved["amount"], saved["category"], saved["date"]) == (
        "Almoço", -12.5, "Restaurantes", yesterday.isoformat(),
    )

    unknown = CommandPaletteDialog(window)
    unknown.search.setText("bilhete raro 12,50 ontem")
    unknown.accept()
    assert unknown.execute_selected()
    assert [entry[:4] for entry in seen] == [
        (
            "Bilhete raro",
            12.5,
            "Despesa",
            QDate(yesterday.year, yesterday.month, yesterday.day),
        )
    ]


def test_the_answer_to_can_i_spend_is_hidden_in_privacy(window) -> None:
    palette = CommandPaletteDialog(window)
    palette.search.setText("posso gastar 300")
    assert "Resposta" in palette.results.item(0).text()
    palette.reject()
    window.theme.privacy = True
    private = CommandPaletteDialog(window)
    private.search.setText("posso gastar 300")
    assert "Mostra os valores" in private.results.item(0).text()
    private.reject()
    window.theme.privacy = False


def test_a_movement_is_corrected_beside_the_list(window, monkeypatch) -> None:
    today = date.today().isoformat()
    first = window.repo.add_transaction(today, "Cinema", -19, "Lazer", "Conta principal")
    second = window.repo.add_transaction(today, "Jantar", -30, "Restaurantes", "Conta principal")
    page = _load_movements(window)
    editor = page.movement_editor
    page._select_transaction_row(first)
    assert not page.detail_panel.isHidden() and editor.tx_id == first
    assert page.attach_btn.isHidden(), "só existe no menu"
    editor.amount.setValue(21.5)
    editor.save_btn.click()
    assert window.repo.transaction_by_id(first)["amount"] == -21.5
    assert window.change_journal_service.undo_latest() is not None
    assert window.repo.transaction_by_id(first)["amount"] == -19

    page._select_transaction_row(first)
    asked: list[str] = []

    def answer(*args):
        asked.append(str(args[2]))
        return QMessageBox.Discard

    monkeypatch.setattr(QMessageBox, "question", answer)
    editor.description.setText("Por guardar")
    page._select_transaction_row(second)
    QTest.qWait(50)
    assert len(asked) == 1 and "Por guardar" in asked[0]
    assert window.repo.transaction_by_id(first)["description"] == "Cinema"
    assert editor.tx_id == second

    page.detail_close_btn.click()
    page.force_refresh_after_save(notify_views=False)
    assert page.detail_panel.isHidden(), "fechado fica fechado depois de recarregar"


def test_a_transfer_is_not_edited_in_halves(window) -> None:
    window.repo.add_internal_transfer(
        date.today().isoformat(), 50, "Conta principal", "Poupança"
    )
    page = _load_movements(window)
    page.table.selectRow(0)
    assert not page.detail_panel.isHidden()
    assert page.movement_editor.isHidden()
    assert "Conta:" in page.detail_text.text()


@pytest.mark.parametrize("dark", [False, True])
def test_typing_is_readable_in_both_themes(dark: bool) -> None:
    theme = Theme(dark=dark)
    ink, paper = QColor(theme.field_text), QColor(theme.field_focus)
    assert abs(ink.lightness() - paper.lightness()) > 180
    assert (paper.lightness() < 60) is dark


def test_the_month_story_hides_amounts_and_opens_its_movements(app) -> None:
    card, clicked = MonthStoryCard(), []
    card.fact_clicked.connect(clicked.append)
    facts = [StoryFact("total_up", 120.0), StoryFact("down", 40.0, "Lazer")]
    running = story_window(2026, 12, date(2026, 12, 25))
    card.set_story(facts, running, privacy=False)
    assert [row.text() for row in card.rows] == [
        "▲   Gastaste mais 120 € do que em novembro, até dia 25",
        "▼   Lazer desceu 40 €",
    ]
    card.rows[1].click()
    assert clicked == [facts[1]]
    card.set_story(facts, running, privacy=True)
    assert not any("120" in row.text() or "40" in row.text() for row in card.rows)


def test_a_habit_is_simulated_without_a_wall_of_text(window) -> None:
    window.goto("simulacoes")
    page = window.pages["simulacoes"]
    page.habit_buttons["coffee"].click()
    assert not page.alternative_spin.isHidden() and page.win_probability.isHidden()
    page.habit_buttons["casino"].click()
    assert page.alternative_spin.isHidden() and not page.win_probability.isHidden()
    assert "perda esperada" in page.win_probability.toolTip()
    shown = [key for key, view in _simulation_views(page) if not view.isHidden()]
    assert shown == ["chart"]
    page.detail_bar.buttons["goal"].click()
    shown = [key for key, view in _simulation_views(page) if not view.isHidden()]
    assert shown == ["goal"]
    page.fire_tabs.buttons["rate"].click()
    assert page.fire_srr_card.isHidden() and not page.fire_gk_card.isHidden()


def _simulation_views(page):
    return (
        ("chart", page.chart_panel),
        ("table", page.results_table),
        ("goal", page.goal_panel),
    )


def test_one_month_is_not_written_in_the_plural(window) -> None:
    page = window.pages["simulacoes"]
    base = {"months": 5, "completion_date": "2027-01-01"}
    assert page._goal_scenario_text({**base, "months_gained": 1}).endswith("1 mês antes")
    assert page._goal_scenario_text({**base, "months_gained": 2}).endswith("2 meses antes")


def test_money_is_read_with_separators_and_typed_without(app) -> None:
    host = QWidget()
    row = QVBoxLayout(host)
    money, other = EuroSpinBox(), QLineEdit()
    money.setRange(0, 10_000_000)
    money.setSuffix(" €")
    row.addWidget(money)
    row.addWidget(other)
    money.setValue(1_234_567.5)
    assert money.cleanText() == "1 234 567,50"
    assert money.valueFromText("1 500 €") == 1500
    assert money.validate("1 500 €", 5)[0] == QValidator.State.Acceptable
    # Only complete groups count: this is a slip, not a thousand.
    assert money.validate("1 50 €", 4)[0] != QValidator.State.Acceptable
    host.show()
    host.activateWindow()
    money.setFocus()
    for _ in range(50):
        if money.hasFocus():
            break
        QTest.qWait(20)
    if not money.hasFocus():
        pytest.skip("sem foco de janela neste ambiente")
    assert money.cleanText() == "1234567,50" and money.value() == 1_234_567.5
    money.selectAll()
    QTest.keyClicks(money.lineEdit(), "250000,75")
    other.setFocus()
    assert money.value() == 250_000.75 and money.cleanText() == "250 000,75"
    host.close()

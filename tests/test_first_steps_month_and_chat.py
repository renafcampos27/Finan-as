"""First steps of a new profile, the joined month pages and the conversation."""

from __future__ import annotations

import time
from datetime import date

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from database.engine import FinanceDB
from database.repo import Repo
from ui.components.chat import ChatInput, ChatView, safe_markdown
from ui.components.month_review import (
    ReviewPointsCard,
    TopCategoriesCard,
    review_points,
)
from ui.components.month_tabs import MonthTabs
from ui.components.start_guide import StartGuideCard
from ui.navigation import workspace_for_page


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def repo(tmp_path):
    database = FinanceDB(tmp_path / "first.sqlite3")
    yield Repo(database)
    database.conn.close()


@pytest.fixture
def window(qapp, empty_profile):
    from main import LiquidFinanceApp

    win = LiquidFinanceApp()
    win.check_subscription_reminders = lambda: None
    win.repo.set_setting("backup_on_close", "0")
    yield win
    win.auto_backup_timer.stop()
    win._prewarm_timer.stop()
    win.pages["dashboard"].shutdown_workers()
    win.close()
    for _ in range(250):
        if win._database_closed:
            break
        QTest.qWait(20)


def test_steps_follow_what_the_profile_has(repo):
    assert repo.start_steps() == {"balance": False, "movements": False, "budget": False}
    account = "Conta principal"
    repo.set_financial_account_reference(account, 0.0, date.today().isoformat(), balance_known=True)
    assert repo.start_steps()["balance"]
    repo.add_transaction("2026-12-01", "Café", -1, "Restaurantes", account)
    assert repo.start_steps()["movements"]


def test_guide_points_to_the_next_step_and_ends(qapp):
    guide = StartGuideCard()
    assert guide.set_done({"balance": True})
    assert guide.marks["balance"].text() == "✓"
    assert not guide.actions["balance"].isVisibleTo(guide)
    assert guide.buttons["movements"].objectName() == "Primary"
    assert guide.buttons["budget"].objectName() == "Secondary"
    assert not guide.set_done(dict.fromkeys(("balance", "movements", "budget"), True))


def test_new_profile_starts_with_the_guide_alone_and_can_dismiss_it(window):
    page = window.pages["dashboard"]
    page._refresh_guide()
    assert page.start_guide.isVisibleTo(page)
    assert not page.today_card.isVisibleTo(page)
    page.start_guide.hide_btn.click()
    assert not page.start_guide.isVisibleTo(page)
    assert page.today_card.isVisibleTo(page)


def test_empty_pages_say_how_to_start(window):
    movements = window.pages["movimentos"]
    for _ in range(100):
        if movements.empty_state.isVisibleTo(movements):
            break
        QTest.qWait(20)
    assert movements.empty_state.isVisibleTo(movements)
    assert not movements.table.isVisibleTo(movements)
    budgets = window.pages["orcamentos"]
    assert budgets.no_budget.isVisibleTo(budgets)
    assert not budgets.summary_host.isVisibleTo(budgets)


def test_month_pages_are_one_tab_and_share_the_month(window):
    space = workspace_for_page("revisao")
    assert space.primary_key == "analises"
    assert {item.key for item in space.items if item.inside == "panorama"} == {
        "revisao", "historico",
    }
    window.repo.add_transaction("2026-03-05", "Café", -4, "Restaurantes", "Conta principal")
    window.goto("panorama")
    page = window.pages["panorama"]
    for combo in (page.year, window.pages["revisao"].year):
        if combo.findText("2026") < 0:
            combo.addItem("2026")
    page.show_month("2026-03")
    page.section_bar.buttons["revisao"].click()
    review = window.pages["revisao"]
    assert (window._current_page_key, review.shown_month()) == ("revisao", "2026-03")
    review.findChild(MonthTabs).buttons["historico"].click()
    notes = window.pages["historico"]
    assert (window._current_page_key, notes.shown_month()) == ("historico", "2026-03")
    assert notes.findChild(MonthTabs).active == "historico"
    notes.findChild(MonthTabs).buttons["year"].click()
    assert window._current_page_key == "panorama"
    assert (page._active_section, page.shown_month()) == ("year", "2026-03")


def test_review_lists_only_what_needs_a_look(qapp):
    assert review_points({"duplicates": [], "uncategorized": 0}) == []
    points = review_points({"uncategorized": 1, "duplicates": [1, 2], "invalid_dates": 1})
    assert [(p.key, p.count) for p in points] == [
        ("uncategorized", 1), ("duplicates", 2), ("invalid", 1),
    ]
    opened: list[str] = []
    card = ReviewPointsCard(opened.append)
    card.set_points(points, privacy=False)
    card.buttons["duplicates"].click()
    assert opened == ["duplicates"]
    assert points[0].text == "movimento sem categoria certa"


def test_review_hides_names_in_privacy_mode(qapp):
    card = TopCategoriesCard(lambda _name: None)
    card.set_categories([("Saúde", 30.0)], 60.0, privacy=True)
    texts = [
        card.grid.itemAt(i).widget().text()
        for i in range(card.grid.count())
        if hasattr(card.grid.itemAt(i).widget(), "text")
    ]
    assert not any("Saúde" in text or "30" in text for text in texts)


def test_answers_cannot_load_files_or_links():
    text = safe_markdown(
        "**Bom** <img src='file:///x'> ![a](file:///y) [b](http://z)\n[r]: http://w"
    )
    assert "**Bom**" in text and "&lt;img" in text
    assert "file:///y" not in text and "http" not in text


def test_chat_replaces_the_waiting_bubble_and_hides_amounts(qapp):
    chat = ChatView()
    chat.ask("Quanto poupei?", "A pensar…")
    chat.settle("Poupaste 921,34 €.")
    assert [(b.role, b.text) for b in chat.bubbles] == [
        ("question", "Quanto poupei?"), ("answer", "Poupaste 921,34 €."),
    ]
    chat.set_privacy(True)
    assert "921" not in chat.bubbles[-1].label.text()
    chat.set_privacy(False)
    assert "921,34" in chat.bubbles[-1].label.text()


def test_enter_sends_and_shift_enter_breaks_the_line(qapp):
    box = ChatInput()
    sent: list[bool] = []
    box.submitted.connect(lambda: sent.append(True))
    QTest.keyClicks(box, "Ola")
    QTest.keyClick(box, Qt.Key_Return, Qt.ShiftModifier)
    assert not sent and box.toPlainText() == "Ola\n"
    QTest.keyClick(box, Qt.Key_Return)
    assert sent == [True]


def test_conversation_from_question_to_saved_answer(window, monkeypatch):
    page = window.pages["ia"]
    service = page.ai_service
    page.apply_card_preferences()
    # Without Gemini there is still the month's message, but nothing to send.
    assert page.connect_card.isVisibleTo(page) and page.chat_card.isVisibleTo(page)
    assert not page.composer.isVisibleTo(page)
    assert "movimentos este mês" in page.chat.bubbles[0].text
    prefs = {**service.preferences(), "enabled": True, "has_api_key": True}
    monkeypatch.setattr(service, "preferences", lambda: prefs)
    prompts: list[str] = []

    def prepare(prompt, system_instruction=None):
        prompts.append(prompt)
        return lambda: "Podes, sem mexer na poupança."

    monkeypatch.setattr(service, "prepare_generate", prepare)
    page.refresh()
    assert page.composer.isVisibleTo(page) and not page.connect_card.isVisibleTo(page)
    page.mode_buttons["simulator"].click()
    page.question.setPlainText("Uma bicicleta de 500 €")
    page.send()
    limit = time.monotonic() + 5
    while page.chat.bubbles[-1].role != "answer" and time.monotonic() < limit:
        QTest.qWait(20)
    assert page.chat.bubbles[-1].text == "Podes, sem mexer na poupança."
    assert "Simulação desejada: " in prompts[0]
    assert page._mode == "question" and not page.question.toPlainText()
    assert page._history_total == 1

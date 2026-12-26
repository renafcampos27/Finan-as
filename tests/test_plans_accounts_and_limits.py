"""Joined plan pages, card views, account kinds, limit notices and the month's totals."""

from __future__ import annotations

from datetime import date, timedelta
from types import SimpleNamespace

import pytest
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from database.engine import FinanceDB
from database.repo import Repo
from services.analytics import AnalyticsService
from services.month_brief import month_brief
from ui.core import system_theme
from ui.dashboard_worker import _comparison_window
from ui.desktop_notices import DesktopNotices, limits_reached, limits_text
from ui.navigation import all_navigation_items, workspace_for_page
from ui.pages.catalog import AccountDialog
from ui.pages.tools import SimulatorPage
from utils.helpers import start_end_for_period

TODAY = date.today()


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def repo(tmp_path):
    database = FinanceDB(tmp_path / "plans.sqlite3")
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


def test_the_month_is_the_whole_month_in_every_page():
    start, end = start_end_for_period("Mês atual")
    assert start == TODAY.replace(day=1).isoformat()
    assert (date.fromisoformat(end) + timedelta(days=1)).day == 1


def test_a_month_is_compared_with_the_same_days_of_the_month_before():
    first, last, _label = _comparison_window(
        "2026-03-01", "2026-03-31", "previous", calendar_month=True
    )
    assert (first, last) == (date(2026, 2, 1), date(2026, 2, 28))
    first, last, _label = _comparison_window(
        "2026-03-01", "2026-03-10", "previous", calendar_month=True
    )
    assert (first, last) == (date(2026, 2, 1), date(2026, 2, 10))


@pytest.mark.parametrize(
    ("change", "annual", "words"),
    [(0, 1200, "Muda um valor"), (240, 1440, "mais"), (-100, 1100, "menos"), (-900, -20, "menos X € ao fim de um ano, e o ano fecha negativo"),
     (900, -20, "mais X € ao fim de um ano, mas o ano continua negativo")],
)
def test_simulator_compares_with_today(change, annual, words):
    assert words in SimulatorPage._conclusion(change, annual, "X €")


def test_plan_pages_are_two_and_the_old_routes_still_open(window):
    space = workspace_for_page("planeador")
    assert [item.key for item in space.items if not item.inside] == ["orcamentos", "objetivos"]
    assert "assistente" not in {item.key for item in all_navigation_items()}
    window.goto("assistente")
    assert window._current_page_key == "ia"
    window.goto("orcamentos")
    window.pages["orcamentos"].section_bar.buttons["metas_mensais"].click()
    assert window._current_page_key == "metas_mensais"
    assert window.pages["orcamentos"]._active_section != "metas_mensais"
    window.goto("definicoes")
    window.pages["definicoes"].section_bar.buttons["gestao_dados"].click()
    assert window._current_page_key == "gestao_dados"


def test_goal_cards_act_on_their_own_goal(window, monkeypatch):
    repo = window.repo
    repo.add_goal("Férias", 900, 100, 0, "", "", "standard")
    second = repo.add_goal("Casa", 5000, 200, 0, "", "", "standard")
    page = window.pages["objetivos"]
    page.refresh()
    assert not page.table.isVisibleTo(page) and page.card_view.isVisibleTo(page)
    monkeypatch.setattr(
        "ui.pages.planning.QInputDialog.getDouble", lambda *_args: (50.0, True)
    )
    card = next(card for card in page.card_view.cards if card.spec.item_id == second)
    card.primary_btn.click()
    saved = {row["name"]: row["saved_amount"] for row in repo.goals()}
    assert saved == {"Férias": 100.0, "Casa": 250.0}
    assert page.selected_id() is None
    page.card_view.switch.click()
    assert page.table.isVisibleTo(page) and not page.card_view.isVisibleTo(page)
    assert repo.setting("goals_view", "") == "table"


def test_account_kinds_follow_a_new_name_and_set_savings_aside(repo):
    repo.create_account("Mealheiro")
    repo.set_account_kind("Mealheiro", "savings")
    repo.set_financial_account_reference(
        "Mealheiro", 800, TODAY.isoformat(), balance_known=True
    )
    repo.set_financial_account_reference(
        "Conta principal", 300, TODAY.isoformat(), balance_known=True
    )
    assert repo.savings_balance() == 800
    assert repo.account_kind("Conta principal") == "current"
    with pytest.raises(ValueError):
        repo.set_account_kind("Mealheiro", "offshore")


def test_card_debt_is_typed_as_a_positive_amount(qapp):
    owner = QWidget()
    form = AccountDialog(owner, None, -250.0, "credit")
    assert (form.balance.value(), form.balance_label.text()) == (250.0, "Quanto deves")
    assert form.balance_value() == -250.0
    form.kind.setCurrentIndex(form.kind.findData("cash"))
    assert (form.balance.value(), form.balance_label.text()) == (-250.0, "Saldo")
    assert form.balance_value() == -250.0


def test_limits_are_told_once_per_step(qapp, repo):
    name = repo.category_rows("expense")[0]["name"]
    repo.set_category_budget(name, 100)
    toasts: list[str] = []

    class Window(QWidget):
        def isActiveWindow(self):
            return True

        def show_toast(self, text, *_args, **_kwargs):
            toasts.append(text)

    window = Window()
    window.repo, window.theme = repo, SimpleNamespace(privacy=False)
    notices = DesktopNotices(window)
    day = TODAY.isoformat()
    repo.add_transaction(day, "A", -80, name, "Conta principal")
    assert not notices.check_limits()
    repo.add_transaction(day, "B", -12, name, "Conta principal")
    assert notices.check_limits() and not notices.check_limits()
    repo.add_transaction(day, "C", -30, name, "Conta principal")
    assert notices.check_limits() and not notices.check_limits()
    assert toasts == [f"{name}: já usaste 92% do limite", f"{name}: passaste o limite do mês"]
    notices.stop()


def test_limit_text_hides_names_in_privacy_mode():
    reached = limits_reached({"Lazer": 50, "Sem limite": 0}, {"Lazer": 50, "Sem limite": 9})
    assert reached == [("Lazer", 100, 100.0)]
    assert "Lazer" not in limits_text(reached, privacy=True)
    assert limits_text(reached, privacy=False) == "Lazer: chegaste ao limite do mês"


def test_the_month_message_never_invents_a_saving(repo):
    analytics = AnalyticsService(repo)
    payments = analytics.payments_service
    assert "Ainda não há movimentos" in month_brief(repo, analytics, payments, TODAY)
    repo.add_transaction(TODAY.isoformat(), "Café", -10, "Restaurantes", "Conta principal")
    assert "Regista o que recebeste" in month_brief(repo, analytics, payments, TODAY)
    repo.add_transaction(TODAY.isoformat(), "Extra", 5, "Rendimentos", "Conta principal")
    assert "gastaste mais do que recebeste" in month_brief(repo, analytics, payments, TODAY)


def test_the_windows_theme_is_followed_until_one_is_chosen(repo, monkeypatch):
    monkeypatch.setattr(system_theme, "system_prefers_dark", lambda: True)
    assert system_theme.uses_dark(repo)
    repo.set_setting(system_theme.SETTING_DARK, "0")
    assert not system_theme.uses_dark(repo)
    repo.set_setting(system_theme.SETTING_FOLLOW, "1")
    assert system_theme.uses_dark(repo)


def test_the_demonstration_has_five_months_in_a_row(tmp_path):
    database = FinanceDB(tmp_path / "demo.sqlite3")
    database.seed_demo_data()
    months = {
        row["month"]
        for row in database.conn.execute(
            "SELECT DISTINCT substr(date,1,7) AS month FROM transactions"
        )
    }
    database.conn.close()
    now = TODAY.year * 12 + TODAY.month - 1
    expected = {f"{m // 12:04d}-{m % 12 + 1:02d}" for m in range(now - 4, now + 1)}
    assert expected <= months

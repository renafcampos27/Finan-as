"""Regressions for clipped tables, covered buttons and misleading labels."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from PySide6.QtCore import QDate, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication,
    QCalendarWidget,
    QDialog,
    QHBoxLayout,
    QStatusBar,
    QTableWidget,
    QTableWidgetItem,
    QWidget,
)

from ui.components.buttons import WrappedTextButton
from ui.components.page_tools import PageToolsBar
from ui.core.table_state import TableColumnWidthManager
from ui.core.theme import Theme, apply_calendar_theme


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


class _Settings:
    def __init__(self):
        self.values = {}

    def setting(self, key, default=""):
        return self.values.get(key, default)

    def set_setting(self, key, value):
        self.values[key] = value


HEADERS = ["Nome", "Categoria", "Notas", "Valor"]


@pytest.fixture
def managed(qapp):
    host = QDialog()
    host.setAttribute(Qt.WA_DontShowOnScreen, True)
    table = QTableWidget(3, 4, host)
    table.setProperty("columnPersistenceId", "tests.fit")
    table.setHorizontalHeaderLabels(HEADERS)
    for row in range(3):
        for column, text in enumerate(
            ("Armazenamento na nuvem", "Subscrições", "", "1 234 567,89 €")
        ):
            item = QTableWidgetItem(text)
            if column == 3:
                item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            table.setItem(row, column, item)
    layout = QHBoxLayout(host)
    layout.addWidget(table)
    manager = TableColumnWidthManager(_Settings(), host)
    qapp.installEventFilter(manager)  # As the main window does.
    host.resize(700, 300)
    host.show()
    manager.register_table(table)
    QTest.qWait(60)
    yield host, table, manager
    qapp.removeEventFilter(manager)
    manager.deactivate()
    host.close()


def _total(table):
    return table.horizontalHeader().length()


@pytest.mark.parametrize("width", [620, 700, 1100])
def test_columns_share_the_available_width(managed, width):
    host, table, _manager = managed
    host.resize(width, 300)
    QTest.qWait(60)
    available = table.viewport().width()
    assert available - 6 <= _total(table) <= available
    # An amount is never cut, and an empty column does not squeeze the name.
    assert table.columnWidth(3) >= table.sizeHintForColumn(3)
    assert table.columnWidth(0) > table.columnWidth(2)


def test_too_narrow_table_scrolls_instead_of_cutting_titles(managed):
    host, table, manager = managed
    host.resize(260, 300)
    QTest.qWait(60)
    header = table.horizontalHeader()
    assert _total(table) > table.viewport().width()
    for column in range(4):
        assert header.sectionSize(column) >= (
            header.sectionSizeHint(column) - manager.HEADER_SPARE_WIDTH
        )


def test_new_content_refits_the_columns(managed):
    _host, table, _manager = managed
    before = table.columnWidth(0)
    table.item(1, 0).setText("Uma subscrição com um nome bastante mais comprido")
    QTest.qWait(60)
    assert table.columnWidth(0) > before
    assert _total(table) <= table.viewport().width()


def test_widths_chosen_by_the_user_are_kept(managed):
    host, table, manager = managed
    table.horizontalHeader().resizeSection(0, 333)
    host.resize(1100, 300)
    QTest.qWait(60)
    assert table.columnWidth(0) == 333

    manager.reset_column_widths(table)
    QTest.qWait(60)
    assert table.columnWidth(0) != 333
    assert _total(table) <= table.viewport().width()


def test_hiding_a_column_gives_its_space_to_the_others(managed):
    _host, table, _manager = managed
    table.setColumnHidden(2, True)
    QTest.qWait(60)
    assert not table.property("columnWidthsCustomized")
    assert _total(table) >= table.viewport().width() - 6


def test_page_shortcuts_live_in_the_status_bar(qapp):
    bar = QStatusBar()
    calls = []
    tools = PageToolsBar(
        bar,
        on_top=lambda: calls.append("top"),
        on_filters=lambda: calls.append("filters"),
        on_reset=lambda: calls.append("reset"),
    )
    bar.addPermanentWidget(tools)
    bar.resize(900, 34)
    bar.setAttribute(Qt.WA_DontShowOnScreen, True)
    bar.show()
    tools.set_context(filter_available=False, scroll_available=True)
    qapp.processEvents()
    assert tools.isVisible() and not tools.filters_button.isVisible()
    assert bar.rect().contains(tools.geometry())
    tools.top_button.click()
    assert calls == ["top"]
    bar.close()


def test_long_action_text_wraps_and_stays_clickable(qapp):
    host = QWidget()
    host.setAttribute(Qt.WA_DontShowOnScreen, True)
    text = "1. Reserva\n" + "Reforçar o fundo de emergência até cobrir meses. " * 3
    button = WrappedTextButton(text, host)
    button.setMinimumHeight(60)
    layout = QHBoxLayout(host)
    layout.addWidget(button)
    clicks = []
    button.clicked.connect(lambda: clicks.append(1))
    host.resize(260, 80)
    host.show()
    label = button._label
    for _ in range(80):
        if label.height() >= label.heightForWidth(label.width()):
            break
        QTest.qWait(25)
    assert label.height() >= label.heightForWidth(label.width())
    assert button.rect().contains(label.geometry())
    assert button.text() == text and "\n" not in button.accessibleName()
    QTest.mouseClick(button, Qt.LeftButton, pos=label.geometry().center())
    assert clicks == [1]
    host.close()


@pytest.mark.parametrize("dark", [False, True])
def test_calendars_start_on_monday(qapp, dark):
    calendar = QCalendarWidget()
    calendar.setFirstDayOfWeek(Qt.Sunday)
    apply_calendar_theme(calendar, Theme(dark=dark))
    assert calendar.firstDayOfWeek() == Qt.Monday
    calendar.setSelectedDate(QDate(2026, 12, 24))
    calendar.deleteLater()


def test_dashboard_notices_do_not_reach_other_pages():
    from main import LiquidFinanceApp

    shown = []
    window = SimpleNamespace(
        pages={},
        _current_page_key="movimentos",
        show_toast=lambda *args, **_kwargs: shown.append(args),
    )
    LiquidFinanceApp.show_dashboard_notice(window, "Título", "Texto", "🏆")
    assert shown == []
    window._current_page_key = "dashboard"
    LiquidFinanceApp.show_dashboard_notice(window, "Título", "Texto", "🏆")
    assert len(shown) == 1


def test_single_account_transfer_does_not_suggest_the_same_account(qapp, tmp_path):
    from database.engine import FinanceDB
    from database.repo import Repo
    from ui.dialogs import TransferDialog

    repo = Repo(FinanceDB(tmp_path / "finance.sqlite3"))
    dialog = TransferDialog(repo)
    try:
        assert dialog.source.currentText() == "Conta principal"
        assert dialog.dest.currentText() == ""
        assert dialog.dest.lineEdit().placeholderText()
    finally:
        dialog.deleteLater()
        repo.close()

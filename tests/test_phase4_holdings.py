"""Portfolio visibility, selection, layout preferences and display precision."""

from types import SimpleNamespace

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from main import LiquidFinanceApp
from ui.core.smart_table import SmartTableWidgetItem
from ui.core.table_state import TableColumnWidthManager
from ui.core.theme import Theme
from ui.portfolio_table import HoldingsTable


class Settings:
    def __init__(self):
        self.data = {}

    def setting(self, key, default=""):
        return self.data.get(key, default)

    def set_setting(self, key, value):
        self.data[key] = value


def visible(table):
    header = table.horizontalHeader()
    return [
        header.logicalIndex(i)
        for i in range(header.count())
        if not header.isSectionHidden(header.logicalIndex(i))
    ]


def test_asset_pinned_with_scroll_and_saved_layout():
    app = QApplication.instance() or QApplication([])
    repo = Settings()
    repo.set_setting(HoldingsTable.SETTING, "0")
    manager = TableColumnWidthManager(repo)
    host = SimpleNamespace(theme=Theme(), repo=repo, table_column_manager=manager)
    table = HoldingsTable(host)
    manager.register_tree(table)
    table.resize(426, 264)
    table.show()
    try:
        table.setRowCount(44)
        for row in range(table.rowCount()):
            for column in range(table.columnCount()):
                value = f"Position {row:03d}" if column == table.ASSET else str(row)
                table.setItem(row, column, SmartTableWidgetItem(value))
        table.fit_content("comfortable")
        QTest.qWait(50)
        assert not table.frozen.property("columnPersistenceRegistered")
        assert table.columnWidth(1) >= 150
        table.setCurrentCell(5, 4)
        table.sortByColumn(4, Qt.DescendingOrder)
        app.processEvents()
        assert table.item(table.currentRow(), 0).text() == "5"
        assert table.item(0, 0).text() == "43"
        table.horizontalScrollBar().setValue(table.horizontalScrollBar().maximum())
        table.verticalScrollBar().setValue(12)
        app.processEvents()
        assert table.columnViewportPosition(1) < 0
        assert table.frozen.isVisible()
        assert table.frozen.x() == table.viewport().x()
        assert table.frozen.viewport().height() == table.viewport().height()
        assert table.frozen.model() is table.model()
        assert table.frozen.selectionModel() is table.selectionModel()
        assert table.frozen.rowAt(5) == table.rowAt(5)
        pos = QPoint(15, 15)
        target_row = table.frozen.indexAt(pos).row()
        QTest.mouseClick(table.frozen.viewport(), Qt.LeftButton, Qt.NoModifier, pos)
        app.processEvents()
        assert table.currentRow() == target_row and table.frozen.isVisible()
        table.setCurrentCell(12, 10)
        table.setFocus()
        for _ in range(6):
            QTest.keyClick(table, Qt.Key_Left)
            app.processEvents()
            if table.frozen.isVisible():
                assert (
                    table.visualRect(table.currentIndex()).left()
                    >= table.frozen.width()
                )
        assert table.currentRow() == 12
        table.setColumnWidth(4, 192)
        header = table.horizontalHeader()
        header.moveSection(header.visualIndex(5), 2)
        manager.set_column_visible(table, 3, False)
        original = visible(table)
        table.switch_layout(True)
        QTest.qWait(20)
        assert visible(table) == [1, 4, 7, 8, 10]
        table.setColumnWidth(4, 175)
        table.switch_layout(False)
        QTest.qWait(20)
        assert visible(table) == original
        assert table.columnWidth(4) == 192
        table.switch_layout(True)
        QTest.qWait(20)
        assert table.columnWidth(4) == 175
        table.fit_content("compact")
        assert table.verticalHeader().defaultSectionSize() < table.property(
            "comfortableRowHeight"
        )
        manager.flush()
        reopened = HoldingsTable(host)
        manager.register_table(reopened)
        app.processEvents()
        assert visible(reopened) == [1, 4, 7, 8, 10]
        assert reopened.columnWidth(4) == 175
        reopened.switch_layout(False)
        assert visible(reopened) == original
        assert reopened.columnWidth(4) == 192
        manager.reset_table_layout(reopened)
        assert visible(reopened) == list(range(1, 11))
        reopened.switch_layout(True)
        manager.reset_table_layout(reopened)
        assert visible(reopened) == [1, 4, 7, 8, 10]
        reopened.close()
    finally:
        manager.deactivate()
        table.close()


def test_holdings_weight_reconciles_with_positive_eur_chart_and_privacy(empty_profile):
    app = QApplication.instance() or QApplication([])
    win = LiquidFinanceApp()
    try:
        repo = win.repo
        repo.set_setting("backup_on_close", "0")
        # A new profile starts with the few columns that fit; this test wants all.
        assert win.pages["carteira"].table.compact
        win.pages["carteira"].compact_holdings.click()
        win.auto_backup_timer.stop()
        win.subscription_reminder_timer.stop()
        one = repo.add_holding(
            "First synthetic position",
            "ETF",
            "A",
            125,
            100,
            currency="USD",
            exchange_rate=0.8,
            historical_exchange_rate=0.8,
        )
        two = repo.add_holding("Second position", "ETF", "B", 300, 400)
        zero = repo.add_holding("Zero", "ETF", "B", 0, 0)
        win.goto("carteira")
        page = win.pages["carteira"]
        page.refresh()
        table = page.table

        def cell(hid, col):
            row = next(
                r
                for r in range(table.rowCount())
                if table.item(r, 0).text() == str(hid)
            )
            return table.item(row, col)

        assert cell(one, 10).text() == "25,0%"
        assert cell(two, 10).text() == "75,0%"
        assert cell(zero, 10).text() == "0,0%"
        assert cell(one, 4).text() == "100,00 €"
        assert cell(one, 7).text() == "+20,00 €"
        assert cell(two, 7).text().startswith("-")
        assert cell(one, 9).text().endswith(" p.p.")
        assert cell(zero, 8).text() == "—"
        assert "First synthetic position" in cell(one, 1).toolTip()
        page._select_id(one)
        page.compact_holdings.click()
        page.refresh()
        app.processEvents()
        assert page.selected_id() == one
        assert visible(table) == [1, 4, 7, 8, 10]
        win.toggle_privacy()
        assert cell(one, 1).text() == "Dados ocultos"
        assert not cell(one, 1).toolTip()
        assert cell(one, 10).text() == "•••%"
        win.toggle_privacy()
        assert cell(one, 1).toolTip()
        win.goto("dinamica")
        win.toggle_privacy()
        assert table.rowCount() == 0
        win.goto("carteira")
        assert cell(one, 1).text() == "Dados ocultos"
    finally:
        win.pages["carteira"]._monte_carlo_timer.stop()
        win.close()
        for _ in range(250):
            if win._database_closed:
                break
            QTest.qWait(20)

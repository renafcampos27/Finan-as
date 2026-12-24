"""Exercise the actual Movimentos row, editor routing and privacy switch."""

from __future__ import annotations

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QFont
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from main import LiquidFinanceApp
from ui.core.theme import Theme
from ui.models.movements import MovementsTableModel


def test_signed_money_roles_and_privacy():
    model = MovementsTableModel(Theme())
    model.set_rows(
        [
            dict(id=i, amount=a, notes="Secret", account="Secret")
            for i, a in enumerate((21, -2, 0, None))
        ]
    )
    values = [model.index(i, 8).data() for i in range(4)]
    assert values == ["+21,00 €", "-2,00 €", "0,00 €", "—"]
    index = model.index(0, 8)
    assert index.data(Qt.EditRole) == "21"
    assert index.data(Qt.TextAlignmentRole) & Qt.AlignRight
    if hasattr(QFont, "setFeature"):
        assert index.data(Qt.FontRole).featureValue(QFont.Tag("tnum")) == 1
    model.theme.privacy = True
    assert index.data() == index.data(Qt.EditRole) == "••••• €"
    assert "Secret" not in index.data(Qt.ToolTipRole)
    assert index.data(Qt.ForegroundRole) is None
    assert model.index(1, 8).data(Qt.ForegroundRole) is None


def test_expand_select_similar_sort_edit_and_mask(empty_profile, monkeypatch):
    app = QApplication.instance() or QApplication([])
    win = LiquidFinanceApp()
    try:
        win.repo.set_setting("backup_on_close", "0")
        win.auto_backup_timer.stop()
        win.subscription_reminder_timer.stop()
        first = win.repo.add_transaction(
            "2026-03-01", "Secret Shop", -10, "Casa", "Secret Account"
        )
        second = win.repo.add_transaction(
            "2026-03-02", "Secret Shop", -20, "Casa", "Secret Account"
        )
        win.repo.add_transaction("2026-03-03", "Other", -30, "Casa", "B")
        conn = win.repo.db.conn
        conn.execute(
            "INSERT OR REPLACE INTO transaction_meta(transaction_id,purchase_date,payment_date,payment_method) VALUES(?,?,?,?)",
            (first, "2026-02-27", "2026-03-01", "Secret Pay"),
        )
        conn.execute(
            "INSERT INTO transaction_attachments(transaction_id,file_name,stored_name,stored_path,original_path,file_type) VALUES(?,?,?,?,?,?)",
            (first, "Secret Bill.pdf", "file.pdf", "file.pdf", "file.pdf", "pdf"),
        )
        conn.execute(
            "INSERT INTO broker_import_evidence VALUES(?,?,?,?,?,?)",
            (first, "DEGIRO", "id", "Secret Account", "2026-03-01", "b" * 64),
        )
        conn.commit()
        win.setAttribute(Qt.WA_DontShowOnScreen)
        win.resize(1200, 850)
        win.show()
        win.goto("movimentos")
        win._finish_page_transition()
        page = win.pages["movimentos"]
        page.period.setCurrentText("Tudo")
        page.refresh()
        for _ in range(600):
            app.processEvents()
            if not page._loader_task.is_running() and not page._pending_load:
                break
            QTest.qWait(10)
        model = page.movements_model
        table = page.table
        panel = page.row_expansion
        assert model.rowCount() == 3
        page._select_transaction_row(first)
        table.setFocus()
        app.processEvents()
        row = table.currentIndex().row()
        before = table.rowHeight(row)
        QTest.keyClick(table, Qt.Key_Return, Qt.AltModifier)
        app.processEvents()
        assert model.expanded_row == row
        assert table.rowHeight(row) == before + panel.height()
        assert panel.y() == table.rowViewportPosition(row) + before
        assert not panel.isHidden() and page.detail_panel.isHidden()
        assert panel.width() == table.viewport().width()
        table.setFixedWidth(410)
        app.processEvents()
        table.horizontalScrollBar().setValue(table.horizontalScrollBar().maximum())
        app.processEvents()
        assert panel.x() == 0 and panel.width() == table.viewport().width()
        assert panel.edit.geometry().bottom() < panel.similar.geometry().top()
        assert panel.similar.geometry().bottom() < panel.height()
        assert panel.y() == table.rowViewportPosition(row) + before
        labels = " ".join(field.accessibleName() for field in panel.fields)
        for value in (
            "Secret Account",
            "Secret Pay",
            "2026-02-27",
            "2026-03-01",
            "Secret Bill.pdf",
            "DEGIRO",
        ):
            assert value in labels
        saved = page.filter_state()
        invoked = []
        monkeypatch.setattr(
            page, "edit_selected", lambda: invoked.append(page.selected_id())
        )
        panel.edit.click()
        assert invoked == [first]
        panel.similar.click()
        app.processEvents()
        assert page.selected_id() == second
        assert page.filter_state() == saved
        assert table.rowHeight(row) == before
        table.sortByColumn(8, Qt.AscendingOrder)
        app.processEvents()
        assert model.expanded_row is None
        assert page.selected_id() == second
        assert model.transaction_id(table.currentIndex().row()) == second
        page._select_transaction_row(first)
        page._show_movement_hover(
            model.row_object(table.currentIndex().row()), QPoint(2, 2)
        )
        panel.button.click()
        win.theme.privacy = True
        page.update_export_privacy_labels()
        assert all(
            "Secret" not in field.text() + field.accessibleName() + field.toolTip()
            for field in panel.fields
        )
        assert not panel.similar.isEnabled()
        assert "Secret" not in page.detail_text.text()
        assert not page._movement_hover_card.title.text()
        assert not page._movement_hover_card.details.text()
        for column in range(model.columnCount()):
            idx = model.index(table.currentIndex().row(), column)
            assert "Secret" not in str(idx.data()) + str(idx.data(Qt.ToolTipRole))
        QTest.keyClick(table, Qt.Key_Escape)
        assert panel.isHidden()
        assert "Secret" not in page.detail_text.text()
        win.theme.privacy = False
        page.update_export_privacy_labels()
        assert "Secret Account" in page.detail_text.text()
        panel.button.click()
        page.view_mode.setCurrentText("Compacta")
        assert model.expanded_row is None
        assert model.rowCount() == 3
        assert page._current_summary["expenses"] == 60
    finally:
        win.close()
        for _ in range(250):
            if win._database_closed:
                break
            QTest.qWait(20)

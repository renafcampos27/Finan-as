"""Exercise the existing keyboard palette on temporary profiles."""

from contextlib import closing
from types import SimpleNamespace

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QShortcut
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from database.engine import FinanceDB
from database.repo import Repo
from main import LiquidFinanceApp
from ui.command_palette import CommandPaletteDialog, build_command_entries


def test_search_uses_merchant_metadata_and_suppresses_private_matches(
    tmp_path, empty_profile
):
    with closing(FinanceDB(tmp_path / "palette.sqlite3")) as db:
        repo = Repo(db)
        tx = repo.add_transaction("2021-01-03", "Curso", -8, "Casa")
        db.conn.execute(
            "INSERT INTO transaction_meta(transaction_id,merchant,payment_date) "
            "VALUES(?,?,?) ON CONFLICT(transaction_id) DO UPDATE SET "
            "merchant=excluded.merchant,payment_date=excluded.payment_date",
            (tx, "ComerciantePrivado", "2021-01-04"),
        )
        db.conn.commit()
        app = SimpleNamespace(theme=SimpleNamespace(privacy=False), repo=repo)

        def search():
            return [
                e
                for e in build_command_entries("ComerciantePrivado", app)
                if e.kind == "movement"
            ]

        rows = search()
        assert len(rows) == 1
        assert rows[0].payload["id"] == tx
        assert rows[0].badge == "2021-01-04"
        app.theme.privacy = True
        assert not search()


def test_palette_recent_favorites_disabled_routes_and_search(
    empty_profile, monkeypatch
):
    app = QApplication.instance() or QApplication([])
    win = LiquidFinanceApp()
    win.auto_backup_timer.stop()
    win.subscription_reminder_timer.stop()
    win.repo.set_setting("backup_on_close", "0")
    win._prewarm_timer.stop()
    try:
        # Keep recents restricted to actual visited routes. Neither queries nor
        # privacy-mode navigation belongs in the list.
        win.goto("movimentos")
        win.goto("dashboard")
        win.goto("movimentos")
        assert win._recent_pages == ["movimentos", "dashboard"]
        win.theme.privacy = True
        win.goto("dashboard")
        assert win._recent_pages == ["movimentos", "dashboard"]
        win.theme.privacy = False
        d = CommandPaletteDialog(win)
        d.show()
        app.processEvents()
        assert d._selected().route == "movimentos"
        d.favorite_btn.click()
        assert "movimentos" in win._setting_list("sidebar_favorites", [])
        assert "★" in d._selected().badge
        d.clear_btn.click()
        assert not win._recent_pages and not d.clear_btn.isEnabled()
        assert d._selected().route == "movimentos"
        d.favorite_btn.click()
        assert "movimentos" not in win._setting_list("sidebar_favorites", [])
        assert d._selected().route == "movimentos"
        d.populate()
        d.search.setFocus()
        QTest.keyClick(d.search, Qt.Key_Down)
        assert d.results.currentRow() == 1
        QTest.keyClick(d.search, Qt.Key_Up)
        assert d.results.currentRow() == 0
        win.quick_btn.setEnabled(False)
        d.search.setText("novo movimento")
        assert not d.open_btn.isEnabled()
        assert not d.execute_selected()
        win.quick_btn.setEnabled(True)
        d.search.setText("vista")
        assert sum(entry.kind == "view" for entry in d._entries) >= 3
        win.nav_buttons["carteira"].setEnabled(False)
        d.search.setText("dividendos anuais")
        assert not d.open_btn.isEnabled() and not d.execute_selected()
        win.nav_buttons["carteira"].setEnabled(True)
        d.search.setText("carteira")
        assert d._selected().route == "carteira"
        win.nav_buttons["carteira"].setEnabled(False)
        assert not d.execute_selected()
        win.nav_buttons["carteira"].setEnabled(True)
        assert win._current_page_key == "dashboard"
        # Blocked navigation must not instantiate a page through a secondary action.
        d.search.setText("dry-run")
        assert d._selected().kind == "action"
        with monkeypatch.context() as patch:
            patch.setattr(win, "goto", lambda route: None)
            assert not d.execute_selected()
        tx1 = win.repo.add_transaction("2021-01-03", "PesquisaSecreta", -8, "Casa")
        win.repo.add_transaction("2021-01-04", "PesquisaSecreta", -10, "Casa")
        d.search.setText("PesquisaSecreta")
        win._active_palette = d
        win.toggle_privacy()
        assert d.search.text() == "" and not d._timer.isActive()
        assert not any(e.kind == "movement" or e.badge == "Recente" for e in d._entries)
        win.toggle_privacy()
        win._active_palette = None
        d.search.setText("PesquisaSecreta")
        for _ in range(300):
            if len(d._entries) == 2:
                break
            QTest.qWait(20)
        assert len(d._entries) == 2
        QTest.keyClick(d.search, Qt.Key_Down)
        assert d._selected().payload == {"id": tx1}
        d.accept()
        assert d.execute_selected()
        assert win._recent_pages == ["movimentos"]
        page = win.pages["movimentos"]
        for _ in range(300):
            if page.selected_id() == tx1 and not page._loader_task.is_running():
                break
            QTest.qWait(20)
        assert page.selected_id() == tx1 and page.period.currentText() == "Tudo"
        win.theme.privacy = True
        private = CommandPaletteDialog(win)
        private.search.setText("PesquisaSecreta")
        assert not private._entries
        assert not private._timer.isActive()
        assert not private._task.is_running()
        private.reject()
        win.theme.privacy = False
        # Exercise the actual modal command bindings. Escape cancels a
        # started query and Enter activates a page without reusing its text.
        shortcuts = {key.key().toString(): key for key in win.findChildren(QShortcut)}
        opened = []

        def close_palette():
            modal = app.activeModalWidget()
            if isinstance(modal, CommandPaletteDialog):
                opened.append(modal)
                modal.search.setText("PesquisaSecreta")
                modal._timer.stop()
                modal._search_movements()
                QTest.keyClick(modal.search, Qt.Key_Escape)

        QTimer.singleShot(20, close_palette)
        shortcuts["Ctrl+K"].activated.emit()
        assert len(opened) == 1 and win._active_palette is None

        def navigate():
            modal = app.activeModalWidget()
            if isinstance(modal, CommandPaletteDialog):
                opened.append(modal)
                modal.search.setText("dashboard")
                QTest.keyClick(modal.search, Qt.Key_Return)

        QTimer.singleShot(20, navigate)
        shortcuts["Ctrl+P"].activated.emit()
        assert len(opened) == 2 and win._current_page_key == "dashboard"
        assert win._recent_pages == ["dashboard", "movimentos"]
    finally:
        win.close()
        for _ in range(300):
            if win._database_closed:
                break
            QTest.qWait(20)

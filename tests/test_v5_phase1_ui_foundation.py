"""Phase 1 (v5.0 Foundation) UI/UX, WCAG contrast, Command Palette 2.0, Dashboard Bento & Clean Ledger tests."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication

from ui.command_palette import CommandPaletteDialog, build_command_entries
from utils.version import APP_VERSION, APP_VERSION_LABEL


def _isolated_window(tmp_path, monkeypatch):
    import database.repo.base as repo_base
    import services.documents as doc_mod
    import utils.app_logging as app_logging

    monkeypatch.setattr(repo_base, "db_path", lambda: tmp_path / "phase1_v5.sqlite3")
    monkeypatch.setattr(doc_mod, "attachments_dir", lambda: tmp_path / "anexos")
    monkeypatch.setattr(app_logging, "configure_logging", lambda *_a, **_k: None)

    from main import LiquidFinanceApp

    qapp = QApplication.instance() or QApplication([])
    win = LiquidFinanceApp()
    win.repo.set_setting("backup_on_close", "0")
    win.backup_service.run_backup_on_close = lambda silent=True: None
    win.show_toast = lambda *_a, **_k: None
    return qapp, win


def test_scoped_transparent_styles_preserve_primary_buttons_and_version_badge(
    tmp_path, monkeypatch
) -> None:
    qapp, win = _isolated_window(tmp_path, monkeypatch)
    try:
        assert "QStackedWidget#MainStack" in win.stack.styleSheet()
        assert "QWidget#ContentScrollViewport" in win.content_scroll.viewport().styleSheet()
        assert win.version_badge.text() == APP_VERSION_LABEL

        # Collapsed icon-only sidebar must show dynamic major version (never hardcoded "v3")
        win.set_sidebar_compact(True, persist=False, contextual=False)
        expected_major = f"v{APP_VERSION.split('.', 1)[0]}"
        assert win.version_badge.text() == expected_major
        assert win.version_badge.text() != "v3"

        # Ampersands in sidebar group headers must be escaped as '&&' for Qt QPushButton
        win.set_sidebar_compact(False, persist=False, contextual=False)
        header = win.nav_group_headers.get("Dinheiro & Movimentos")
        assert header is not None
        assert "&&" in header.text()
    finally:
        win.auto_backup_timer.stop()
        win.pages["dashboard"].shutdown_workers()
        win.close()
        qapp.processEvents()
        win.repo.db.conn.close()


def test_topbar_controls_subpage_favorites_and_command_palette_2(
    tmp_path, monkeypatch
) -> None:
    qapp, win = _isolated_window(tmp_path, monkeypatch)
    try:
        # Topbar executive controls exist and work
        assert hasattr(win, "palette_btn")
        assert hasattr(win, "alerts_btn")
        assert hasattr(win, "theme_toggle_btn")

        initial_dark = bool(win.theme.dark)
        win.toggle_dark_mode()
        assert bool(win.theme.dark) is (not initial_dark)
        win.toggle_dark_mode()
        assert bool(win.theme.dark) is initial_dark

        win.refresh_alert_badge(3)
        assert "3" in win.alerts_btn.text()
        assert win.alerts_btn.property("hasAlerts") == "true"
        win.refresh_alert_badge(0)
        assert win.alerts_btn.property("hasAlerts") == "false"

        # Sub-page favorites: pinning a workspace sub-page ("centro") adds it to sidebar
        win._toggle_nav_favorite("centro")
        assert "centro" in win.nav_buttons
        assert "★" in win.nav_buttons["centro"].text()

        # Command Palette 2.0: accent-insensitive + synonym search + arrow navigation
        entries_orc = build_command_entries("orcamento", win)
        assert any(e.kind == "page" and e.payload == "orcamentos" for e in entries_orc)

        entries_theme = build_command_entries("escuro", win)
        assert any(e.kind == "action" and "Tema" in e.title for e in entries_theme)

        entries_irs = build_command_entries("irs", win)
        assert any(e.kind == "action" and "IRS" in e.title for e in entries_irs)

        dlg = CommandPaletteDialog(win)
        assert dlg.results.count() >= 5
        assert dlg.results.currentRow() == 0
        # Key_Down in search QLineEdit must advance selection in QListWidget
        ev = QKeyEvent(QKeyEvent.KeyPress, Qt.Key_Down, Qt.NoModifier)
        QApplication.sendEvent(dlg.search, ev)
        assert dlg.results.currentRow() == 1
        dlg.close()
    finally:
        win.auto_backup_timer.stop()
        win.pages["dashboard"].shutdown_workers()
        win.close()
        qapp.processEvents()
        win.repo.db.conn.close()


def test_movements_clean_ledger_collapsible_filters_slideover_and_saved_filters(
    tmp_path, monkeypatch
) -> None:
    qapp, win = _isolated_window(tmp_path, monkeypatch)
    try:
        win.goto("movimentos")
        qapp.processEvents()
        mov = win.pages["movimentos"]

        # Duplicate header density button hidden; advanced filters collapsed; slide-over detail hidden
        assert not mov.density_action.isVisible()
        assert mov.advanced_filters_widget.isHidden()
        assert mov.detail_panel.isHidden()
        assert "&&" in mov.export_views_btn.text()

        # Quick filter chips synchronize with self.kind / self.attach_filter
        mov._apply_quick_filter_chip("expense")
        assert mov.kind.currentText() == "Despesas"
        assert mov.quick_filter_chips["expense"].isChecked()

        mov._apply_quick_filter_chip("all")
        assert mov.kind.currentText() == "Todos"
        assert mov.quick_filter_chips["all"].isChecked()

        # Expanding advanced filters via button or focus_primary_filters works
        mov.focus_primary_filters()
        assert not mov.advanced_filters_widget.isHidden()
        mov.set_advanced_filters_expanded(False)
        assert mov.advanced_filters_widget.isHidden()
    finally:
        win.auto_backup_timer.stop()
        win.pages["dashboard"].shutdown_workers()
        win.close()
        qapp.processEvents()
        win.repo.db.conn.close()


def test_dashboard_config_dialog_includes_all_15_cards_and_tax_header_unclipped(
    tmp_path, monkeypatch
) -> None:
    from ui.dialogs import DashboardConfigDialog, PortugueseTaxDialog

    qapp, win = _isolated_window(tmp_path, monkeypatch)
    try:
        cfg_dlg = DashboardConfigDialog({}, win.theme, win)
        keys = [
            cfg_dlg.list_widget.item(i).data(Qt.UserRole)
            for i in range(cfg_dlg.list_widget.count())
        ]
        assert len(keys) == 15
        assert "show_cashflow_pulse" in keys
        assert "show_savings_efficiency" in keys
        cfg_dlg.close()

        tax_dlg = PortugueseTaxDialog(win.repo, win)
        assert tax_dlg.table.horizontalHeader().sectionSize(0) >= 150
        tax_dlg.close()
    finally:
        win.auto_backup_timer.stop()
        win.pages["dashboard"].shutdown_workers()
        win.close()
        qapp.processEvents()
        win.repo.db.conn.close()

"""Navigation and recomputation checks with synthetic data."""

from datetime import date

from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from main import LiquidFinanceApp
from ui.named_views import comparison_dates, palette_views
from utils.helpers import start_end_for_period


def test_comparison_calendar_boundaries():
    assert comparison_dates(date(2024, 3, 10)) == (
        date(2024, 3, 1),
        date(2024, 3, 10),
        date(2024, 2, 1),
        date(2024, 2, 29),
    )
    assert comparison_dates(date(2027, 1, 1))[2:] == (
        date(2026, 12, 1),
        date(2026, 12, 31),
    )


def test_views_recompute_in_existing_pages(empty_profile, monkeypatch):
    app = QApplication.instance() or QApplication([])
    win = LiquidFinanceApp()
    try:
        win.repo.set_setting("backup_on_close", "0")
        win.auto_backup_timer.stop()
        win.subscription_reminder_timer.stop()
        win._prewarm_timer.stop()
        today = date.today()
        stamp = today.isoformat()
        repo = win.repo
        first = repo.add_transaction(stamp, "Fruit", -10, "Diversos", "Conta principal")
        repo.add_transaction(stamp, "Meal", -5, "Casa", "Conta principal")
        name = "Filtro pessoal"
        state = dict(
            search="Fruit",
            period="Mês atual",
            category="Todas",
            kind="Despesas",
            attachments="Todos",
            start="2020-01-01",
            end="2020-01-02",
        )
        repo.save_filter(name, state)
        entries = palette_views(win)

        def activate(text):
            return next(action for title, _, action, _ in entries if text in title)()

        activate(name)
        mov = win.pages["movimentos"]
        assert [row["id"] for row in mov.rows()] == [first]
        assert mov.start.date().toPython() == today.replace(day=1)
        assert mov.end.date().toPython().isoformat() == start_end_for_period("Mês atual")[1]
        repo.save_filter(name, {**state, "search": "Meal"})
        activate(name)
        assert [row["description"] for row in mov.rows()] == ["Meal"]
        activate("por classificar")
        assert [row["id"] for row in mov.rows()] == [first]
        assert mov.search.text() == "" and mov.period.currentText() == "Tudo"
        new = repo.add_transaction(
            "2025-01-01", "Old", -6, "Diversos", "Conta principal"
        )
        activate("por classificar")
        assert {row["id"] for row in mov.rows()} == {first, new}
        assert mov.filtered_summary()["expenses"] == 16
        messages = []
        monkeypatch.setattr(
            QMessageBox, "warning", lambda *args: messages.append(args[-1])
        )
        repo.save_filter(name, {**state, "category": "Removed category"})
        activate(name)
        assert messages and mov._active_scope() is not None
        assert mov.saved_filter.currentIndex() == 0
        mov.table_status.setText(f"Filtro guardado: {name}")
        with monkeypatch.context() as patch:
            patch.setattr(win.theme, "privacy", True)
            mov.update_export_privacy_labels()
            assert mov.saved_filter.currentText() == "Filtros ocultos"
            assert not mov.saved_filter.isEnabled()
            assert name not in mov.table_status.text()
            assert all(name not in title for title, *_ in palette_views(win))
            activate(name)
            assert mov._active_scope() is not None
        mov.update_export_privacy_labels()
        assert mov.saved_filter.isEnabled() and mov.saved_filter.findText(name) > 0
        repo.save_filter(name, {**state, "period": "Personalizado", "search": ""})
        activate(name)
        assert mov.filter_dates() == ("2020-01-01", "2020-01-02")
        assert not mov.rows()
        activate("mês anterior")
        app.processEvents()
        reports = win.pages["analises"]
        assert win._current_page_key == "analises"
        assert not reports.comparison_card.isHidden()
        assert tuple(
            field.date().toPython()
            for field in (
                reports.compare_current_start,
                reports.compare_current_end,
                reports.compare_reference_start,
                reports.compare_reference_end,
            )
        ) == comparison_dates(today)
        assert reports._comparison_data["metrics"]["expenses"]["current"] == 15
        status = reports.comparison_summary.itemAt(1).widget().status_label.text()
        assert "Aumentaram" in status
        with monkeypatch.context() as patch:
            patch.setattr(win.theme, "privacy", True)
            reports._refresh_period_comparison()
            for i in range(3):
                card = reports.comparison_summary.itemAt(i).widget()
                assert card.status_label.isHidden()
                assert "+" not in card.delta_label.text()
        calls = []
        portfolio = win.pages["carteira"]
        monkeypatch.setattr(
            portfolio, "open_tax_dialog", lambda initial_tab: calls.append(initial_tab)
        )
        portfolio.tax_btn.setEnabled(False)
        activate("Dividendos")
        assert not calls
        portfolio.tax_btn.setEnabled(True)
        activate("Dividendos")
        assert calls == [3]
        monkeypatch.setattr(win, "goto", lambda key: None)
        win._current_page_key = "analises"
        activate("Dividendos")
        assert calls == [3]
    finally:
        win.close()
        for _ in range(300):
            if win._database_closed:
                break
            QTest.qWait(20)
        assert win._database_closed


def test_privacy_keeps_identical_popup_styles_and_repairs_external_reset(monkeypatch):
    from ui.core.theme import Theme, apply_tooltip_theme

    app = QApplication.instance() or QApplication([])
    previous = app.styleSheet()
    palette = app.palette()
    ordinary = app.setStyleSheet
    applied = []

    def record(sheet):
        applied.append(sheet)
        ordinary(sheet)

    try:
        apply_tooltip_theme(Theme(dark=False))
        light = app.styleSheet()
        monkeypatch.setattr(app, "setStyleSheet", record)
        apply_tooltip_theme(Theme(dark=False, privacy=True))
        assert not applied
        ordinary("")
        apply_tooltip_theme(Theme(dark=False))
        assert applied == [light]
        apply_tooltip_theme(Theme(dark=True))
        assert applied == [light]
        apply_tooltip_theme(Theme(dark=True, primary_color_name="Rosa"))
        assert len(applied) == 2 and app.styleSheet() != light
    finally:
        ordinary(previous)
        app.setPalette(palette)

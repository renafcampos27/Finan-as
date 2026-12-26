from __future__ import annotations

import os
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QToolButton

from ui.components import EmptyStateWidget, GlassCard, MetricCard, SubtleSectionPanel
from ui.components.workspace import WorkspaceSwitcher
from ui.navigation import ANALYSIS_WORKSPACE


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def test_empty_state_widget_renders_and_invokes_cta(qapp) -> None:
    triggered: list[str] = []
    widget = EmptyStateWidget(
        "🎯",
        "Sem objetivos ativos",
        "Cria o teu primeiro objetivo de poupança.",
        action_text="Criar objetivo",
        action_callback=lambda: triggered.append("clicked"),
    )
    try:
        assert widget.objectName() == "EmptyStatePanel"
        assert widget.icon_label.text() == "🎯"
        assert widget.title_label.text() == "Sem objetivos ativos"
        assert widget.subtitle_label is not None
        assert "primeiro objetivo" in widget.subtitle_label.text()
        assert widget.action_btn is not None
        widget.action_btn.click()
        assert triggered == ["clicked"]
    finally:
        widget.close()
        widget.deleteLater()


def test_workspace_switcher_hides_duplicate_title_and_keeps_tabs(qapp) -> None:
    navigated: list[str] = []
    app_stub = SimpleNamespace(goto=navigated.append)
    switcher = WorkspaceSwitcher(app_stub, ANALYSIS_WORKSPACE, "analises")
    try:
        assert switcher.title_label.objectName() == "WorkspaceTitle"
        assert switcher.title_label.isHidden()
        assert switcher.buttons["analises"].property("active") == "true"
        switcher.buttons["panorama"].click()
        assert navigated == ["panorama"]
        # The month's other pages are tabs inside "Mês", not entries of their own.
        assert not {"revisao", "historico"} & set(switcher.buttons)
        switcher.set_active("historico")
        assert switcher.buttons["panorama"].property("active") == "true"
    finally:
        switcher.close()
        switcher.deleteLater()


def test_phase4_pages_end_to_end_sections_toolbars_grids_and_kpis(
    tmp_path,
    monkeypatch,
    qapp,
) -> None:
    import database.repo.base as repo_base
    import services.documents as doc_mod
    import utils.app_logging as app_log

    db_file = tmp_path / "phase4_polish.sqlite3"
    monkeypatch.setattr(repo_base, "db_path", lambda: db_file)
    monkeypatch.setattr(doc_mod, "attachments_dir", lambda: tmp_path / "anexos")
    monkeypatch.setattr(app_log, "configure_logging", lambda *_a, **_k: None)

    from main import LiquidFinanceApp

    win = LiquidFinanceApp()
    win.repo.set_setting("backup_on_close", "0")
    win.backup_service.run_backup_on_close = lambda silent=True: None
    win.auto_backup_timer.stop()
    try:
        # 1. HabitSimulationsPage: SubtleSectionPanel instead of nested GlassCard
        win.goto("simulacoes")
        sims = win.pages["simulacoes"]
        assert isinstance(sims.fire_gk_card, SubtleSectionPanel)
        assert isinstance(sims.fire_srr_card, SubtleSectionPanel)
        assert not isinstance(sims.fire_gk_card, GlassCard)
        assert not isinstance(sims.fire_srr_card, GlassCard)
        assert sims.fire_gk_label.parentWidget() is sims.fire_gk_card
        assert sims.fire_srr_label.parentWidget() is sims.fire_srr_card

        # Without movements the page would only offer to import a statement.
        win.repo.add_transaction("2026-01-05", "Café", -2, "Diversos", "Conta principal")
        # 2. ReportsPage: section tabs survive apply_card_preferences + no red wall
        win.goto("analises")
        reports = win.pages["analises"]
        assert reports._active_reports_section == "overview"
        assert not reports.balance_card.isHidden()
        assert reports.anomaly_card.isHidden()
        assert reports.seasonality_card.isHidden()

        reports.apply_card_preferences()
        assert reports.anomaly_card.isHidden()
        assert reports.seasonality_card.isHidden()

        reports._set_reports_section("forecast")
        assert reports.repo.setting("reports_active_section") == "forecast"
        assert reports.balance_card.isHidden()
        assert not reports.anomaly_card.isHidden()
        assert not reports.forecast_accuracy_card.isHidden()

        reports._set_reports_section("all")
        assert not reports.balance_card.isHidden()
        assert not reports.anomaly_card.isHidden()
        assert not reports.seasonality_card.isHidden()

        # Check variation explanations styling & privacy safety
        reports._set_reports_section("overview")
        win.theme.privacy = True
        reports._refresh_period_comparison()
        explanation_labels = [
            reports.comparison_explanations_card.v.itemAt(i).widget()
            for i in range(1, reports.comparison_explanations_card.v.count())
        ]
        for lbl in explanation_labels:
            if isinstance(lbl, QLabel):
                assert "border-left: 3px solid" in lbl.styleSheet()
                assert "rgba(255,59,48,28)" not in lbl.styleSheet()
                assert "+•••••" not in lbl.text()
        win.theme.privacy = False

        # 3. PortfolioPage: section tabs + default portfolio keeps visual-probe cards visible
        win.goto("carteira")
        portfolio = win.pages["carteira"]
        assert portfolio._active_portfolio_section == "portfolio"
        assert portfolio.net_worth_bridge_card.isHidden()
        assert not portfolio.portfolio_contribution_card.isHidden()
        assert portfolio.projection_card.isHidden()
        portfolio.apply_card_preferences()
        assert portfolio.projection_card.isHidden()
        # Financial independence has a single home, in Simulações.
        assert "fire" not in portfolio.section_buttons
        assert portfolio.net_worth_bridge_card.isHidden()
        portfolio._set_portfolio_section("wealth")
        assert not portfolio.net_worth_bridge_card.isHidden()
        portfolio._set_portfolio_section("portfolio")

        # 4. MovementsPage: consolidated dropdown toolbar + aboutToShow sync + alive buttons
        win.goto("movimentos")
        movements = win.pages["movimentos"]
        assert isinstance(movements.more_actions_btn, QToolButton)
        assert isinstance(movements.export_views_btn, QToolButton)
        assert movements.more_actions_btn.objectName() == "Secondary"
        assert movements.export_views_btn.objectName() == "Secondary"
        for hidden_btn in (
            movements.duplicate_btn,
            movements.attach_btn,
            movements.bulk_btn,
            movements.rules_btn,
            movements.duplicates_btn,
            movements.reimbursements_btn,
            movements.export_btn,
            movements.export_pdf_btn,
            movements.save_filter_btn,
            movements.load_filter_btn,
            movements.delete_filter_btn,
        ):
            assert isinstance(hidden_btn, QPushButton)
            assert hidden_btn.isHidden()
            assert hidden_btn.parentWidget() is not None

        win.theme.privacy = True
        movements.update_export_privacy_labels()
        export_menu = movements.export_views_btn.menu()
        assert export_menu is not None
        export_menu.aboutToShow.emit()
        action_texts = [a.text() for a in export_menu.actions()]
        assert any("mascarado" in text for text in action_texts)
        assert "QMenu" in export_menu.styleSheet()
        win.theme.privacy = False

        # 5. SimulatorPage & CompoundInterestPage executive MetricCards + privacy
        win.goto("simulador")
        sim_page = win.pages["simulador"]
        assert sim_page.out is sim_page.result
        assert sim_page.kpi_summary.count() == 3
        assert isinstance(sim_page.kpi_summary.itemAt(0).widget(), MetricCard)
        sim_page.expenses.setValue(500.0)
        sim_page.cut.setValue(100.0)
        win.theme.privacy = True
        sim_page.refresh()
        kpi_values = [
            sim_page.kpi_summary.itemAt(i).widget().value_label.fullText()
            for i in range(sim_page.kpi_summary.count())
        ]
        assert all("•••••" in v and not v.startswith("+") for v in kpi_values)
        assert "Ficas com mais" in sim_page.result.text()
        assert "1 200" not in sim_page.result.text()
        win.theme.privacy = False

        win.goto("juros")
        compound_page = win.pages["juros"]
        assert compound_page.out is compound_page.result
        assert compound_page.kpi_summary.count() == 3
        win.theme.privacy = True
        compound_page.refresh()
        compound_values = [
            compound_page.kpi_summary.itemAt(i).widget().value_label.fullText()
            for i in range(compound_page.kpi_summary.count())
        ]
        assert all("•••••" in v for v in compound_values)
        assert "RESULTADOS DA SIMULAÇÃO" in compound_page.result.toPlainText()
        win.theme.privacy = False

        # 6. All 7 summary grids registered in responsive grid manager
        for route in (
            "movimentos",
            "orcamentos",
            "objetivos",
            "planeador",
            "carteira",
            "dinamica",
            "subscricoes",
        ):
            win.goto(route)
            page = win.pages[route]
            registered = [grid for grid, _mc, _mw in page._responsive_grids]
            assert page.summary in registered, f"{route}.summary not registered"
    finally:
        if "dashboard" in win.pages:
            win.pages["dashboard"].shutdown_workers()
        win.background_task_registry.begin_shutdown()
        win.background_task_registry.wait_for_idle(timeout_ms=5000)
        win.close()
        qapp.processEvents()
        from PySide6.QtCore import QCoreApplication, QEvent

        for _ in range(3):
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            qapp.processEvents()
        win.repo.db.conn.close()

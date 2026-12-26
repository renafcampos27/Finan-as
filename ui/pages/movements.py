#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Finanças Pessoais – Liquid Glass
Nova interface PySide6 para a app local de finanças pessoais.
Mantém a base de dados e a app clássica intactas; esta é apenas uma camada visual moderna.
"""

from __future__ import annotations

import csv
import json
import os
import tempfile
import sys
from dataclasses import asdict, replace
from datetime import date, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Iterable, Optional

from database.repo.analysis_scope import AnalysisScope
from utils.qt_runtime import configure_qt_runtime, is_qt_valid
from utils.output_security import csv_decimal_row, privacy_export_row

configure_qt_runtime()

try:
    from PySide6.QtCore import (
        QDate,
        QModelIndex,
        QPoint,
        QPointF,
        Qt,
        QTimer,
    )
    from PySide6.QtGui import QCursor, QKeySequence, QShortcut
    from PySide6.QtWidgets import (
        QAbstractItemView,
        QApplication,
        QCheckBox,
        QComboBox,
        QDateEdit,
        QDialog,
        QDialogButtonBox,
        QFileDialog,
        QFormLayout,
        QGridLayout,
        QHBoxLayout,
        QHeaderView,
        QLabel,
        QLineEdit,
        QMenu,
        QMessageBox,
        QPushButton,
        QSizePolicy,
        QTableView,
        QTableWidget,
        QToolButton,
        QVBoxLayout,
        QWidget,
    )
except (
    Exception
) as exc:  # pragma: no cover - only used when PySide6 is missing on the user's PC.
    print("PySide6 não está instalado. Instala com: pip install PySide6")
    print(exc)
    sys.exit(1)

from ui.components import ChipButton, GlassCard, MetricCard
from ui.components.movement_table import MovementHoverCard, MovementsTableView
from ui.core.widgets import busy_cursor
from ui.core import (
    BasePage,
    FlowLayout,
    PortugueseMoneyDelegate,
    apply_menu_theme,
    prepare_date_edit,
)
from ui.core.smart_table import SmartTableWidgetItem as QTableWidgetItem
from ui.dialogs import TransactionDialog
from ui.models import MovementCategoryDelegate, MovementsTableModel
from ui.components.cards import EmptyStateWidget
from ui.components.account_picker import choose_account
from ui.components.icon_text import show_search_icon
from ui.components.money_cards import ask_who_owes
from ui.components.month_tabs import ahead_note
from ui.components.movement_editor import MovementEditor
from ui.movement_expansion import MovementExpansion
from services.export_documents import (
    AsyncPdfExporter,
    export_movements_to_pdf_file,
)
from utils.app_logging import log_exception
from utils.config import parse_date
from utils.helpers import (
    table_date,
    APP_TITLE,
    BLUE,
    GREEN,
    ORANGE,
    RED,
    eur,
    percent,
    row_get,
    safe_float,
    start_end_for_period,
    to_qdate,
)

if TYPE_CHECKING:
    from main import LiquidFinanceApp


NO_SAVED_FILTER = "Filtros guardados"


class MovementsPage(BasePage):
    _refresh_completes_asynchronously = True

    def __init__(self, app: "LiquidFinanceApp"):
        super().__init__(
            app, "Movimentos", "Pesquisa, filtros avançados, anexos e exportação"
        )
        # MovementsPage already exposes its dedicated 3-level Vista selector.
        self.density_action.setVisible(False)
        filters = GlassCard(strong=True)
        filters.v.setContentsMargins(14, 10, 14, 10)
        filters.v.setSpacing(8)
        self.filters_card = filters
        self.search = QLineEdit()
        show_search_icon(self.search)
        self.search.setPlaceholderText(
            "Pesquisar descrição, categoria, conta, etiqueta…"
        )
        self.search.setToolTip(
            "Pesquisa imediatamente o texto escrito. Os sinais % e _ são tratados como texto normal."
        )
        self.period = QComboBox()
        self.period.addItems(
            [
                "Mês atual",
                "Hoje",
                "Ontem",
                "Semana atual",
                "Últimos 7 dias",
                "Últimos 30 dias",
                "Mês anterior",
                "Ano atual",
                "Personalizado",
                "Tudo",
            ]
        )
        self.period.setMinimumWidth(132)
        self.start = QDateEdit()
        prepare_date_edit(self.start, self.app.theme)
        self.start.setDate(to_qdate(date.today().replace(day=1)))
        self.end = QDateEdit()
        prepare_date_edit(self.end, self.app.theme)
        self.end.setDate(QDate.currentDate())
        self.category = QComboBox()
        self.category.addItem("Todas")
        self.category.addItems(self.repo.categories())
        self.kind = QComboBox()
        self.kind.addItems(["Todos", "Receitas", "Despesas"])
        self.attach_filter = QComboBox()
        self.attach_filter.addItems(["Todos", "Com anexos", "Sem anexos"])
        self.view_mode = QComboBox()
        self.view_mode.addItems(["Compacta", "Normal", "Detalhada"])
        saved_view = self.repo.setting("movements_view_mode", "Normal")
        idx_view = self.view_mode.findText(saved_view)
        self.view_mode.setCurrentIndex(idx_view if idx_view >= 0 else 1)
        self.auto_refresh = QCheckBox("Atualização automática")
        self.auto_refresh.setChecked(
            self.repo.setting("movements_auto_refresh", "1") == "1"
        )
        self.saved_filter = QComboBox()
        self.saved_filter.setMinimumWidth(135)
        self.saved_filter.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.saved_filter.setToolTip("Escolhe um filtro guardado para o aplicar imediatamente")
        self.reload_saved_filters()
        self.apply_btn = QPushButton("Aplicar filtros")
        self.apply_btn.setObjectName("Secondary")
        self.export_btn = QPushButton("Exportar CSV")
        self.export_pdf_btn = QPushButton("Exportar PDF")
        self.new_transfer_btn = QPushButton("Nova transferência")
        self.edit_btn = QPushButton("Editar")
        self.delete_btn = QPushButton("Eliminar")
        self.delete_btn.setObjectName("Danger")
        self.attach_btn = QPushButton("Anexar fatura")
        self.split_btn = QPushButton("Dividir por categorias")
        self.duplicate_btn = QPushButton("Duplicar")
        self.bulk_btn = QPushButton("Ações em lote")
        self.rules_btn = QPushButton("Aplicar regras")
        self.duplicates_btn = QPushButton("Duplicados")
        self.reimbursements_btn = QPushButton("Reembolsos")
        self.save_filter_btn = QPushButton("Guardar filtro")
        self.load_filter_btn = QPushButton("Carregar filtro")
        self.delete_filter_btn = QPushButton("Eliminar filtro")
        self._sync_filter_privacy()

        # Row 0: Compact primary filter bar (frees ~400px above the fold)
        self.advanced_filters_btn = QPushButton("Mais filtros ▾")
        self.advanced_filters_btn.setObjectName("Secondary")
        self.advanced_filters_btn.setCheckable(True)
        self.advanced_filters_btn.setCursor(Qt.PointingHandCursor)
        self.advanced_filters_btn.setToolTip(
            "Mostrar ou recolher datas personalizadas, categoria, vista e atualização automática"
        )
        primary_bar = QHBoxLayout()
        primary_bar.setContentsMargins(0, 0, 0, 0)
        primary_bar.setSpacing(8)
        primary_bar.addWidget(self.search, 1)
        primary_bar.addWidget(self.period)
        primary_bar.addWidget(self.saved_filter)
        primary_bar.addWidget(self.advanced_filters_btn)
        filters.v.addLayout(primary_bar)

        # Collapsible advanced filters drawer (collapsed by default)
        self.advanced_filters_widget = QWidget(filters)
        self.advanced_filters_widget.setObjectName("MovementsAdvancedFilters")
        grid = QGridLayout(self.advanced_filters_widget)
        grid.setContentsMargins(0, 4, 0, 2)
        grid.setSpacing(8)
        grid.addWidget(QLabel("Início"), 0, 0)
        grid.addWidget(self.start, 0, 1)
        grid.addWidget(QLabel("Fim"), 0, 2)
        grid.addWidget(self.end, 0, 3)
        grid.addWidget(QLabel("Categoria"), 0, 4)
        grid.addWidget(self.category, 0, 5)
        grid.addWidget(QLabel("Tipo"), 1, 0)
        grid.addWidget(self.kind, 1, 1)
        grid.addWidget(QLabel("Anexos"), 1, 2)
        grid.addWidget(self.attach_filter, 1, 3)
        grid.addWidget(QLabel("Vista"), 1, 4)
        grid.addWidget(self.view_mode, 1, 5)
        adv_footer = QHBoxLayout()
        adv_footer.setContentsMargins(0, 0, 0, 0)
        adv_footer.setSpacing(10)
        adv_footer.addWidget(self.auto_refresh)
        adv_footer.addStretch(1)
        adv_footer.addWidget(self.apply_btn)
        grid.addLayout(adv_footer, 2, 0, 1, 6)
        self.advanced_filters_widget.setVisible(False)
        filters.v.addWidget(self.advanced_filters_widget)

        # Row 1: Quick filter chips + streamlined action controls
        btns = FlowLayout(hspacing=7, vspacing=6)
        self.quick_filter_chips: dict[str, ChipButton] = {}
        for chip_key, chip_label in (
            ("all", "Todos"),
            ("income", "Receitas"),
            ("expense", "Despesas"),
            ("attachments", "Com anexos"),
        ):
            chip = ChipButton(chip_label, chip_key == "all")
            chip.clicked.connect(
                lambda _checked=False, k=chip_key: self._apply_quick_filter_chip(k)
            )
            self.quick_filter_chips[chip_key] = chip
            btns.addWidget(chip)

        for action_button in (
            self.new_transfer_btn,
            self.edit_btn,
            self.delete_btn,
        ):
            btns.addWidget(action_button)

        def _bind_action_menu(
            menu: QMenu,
            pairs: list[tuple[Any, QPushButton]],
        ) -> None:
            def _prepare() -> None:
                apply_menu_theme(menu, self.app.theme)
                for action, btn in pairs:
                    action.setText(btn.text())
                    action.setEnabled(btn.isEnabled())
                    action.setToolTip(btn.toolTip())

            menu.aboutToShow.connect(_prepare)

        self.more_actions_btn = QToolButton(self)
        self.more_actions_btn.setText("Mais ações ▾")
        self.more_actions_btn.setObjectName("Secondary")
        self.more_actions_btn.setPopupMode(QToolButton.InstantPopup)
        self.more_actions_btn.setCursor(Qt.PointingHandCursor)
        more_menu = QMenu(self.more_actions_btn)
        more_pairs: list[tuple[Any, QPushButton]] = []
        for sec_btn in (
            self.duplicate_btn,
            self.attach_btn,
            self.split_btn,
            self.bulk_btn,
            self.rules_btn,
            self.duplicates_btn,
            self.reimbursements_btn,
        ):
            sec_btn.setParent(filters)
            sec_btn.setVisible(False)
            action = more_menu.addAction(sec_btn.text(), sec_btn.click)
            if sec_btn.toolTip():
                action.setToolTip(sec_btn.toolTip())
            more_pairs.append((action, sec_btn))
        more_menu.addSeparator()
        self.rule_manager_btn = QPushButton("Regras de categorias…", filters)
        self.rule_manager_btn.setVisible(False)
        self.rule_manager_btn.clicked.connect(self.open_rule_manager)
        rule_mgr_action = more_menu.addAction(
            self.rule_manager_btn.text(), self.rule_manager_btn.click
        )
        more_pairs.append((rule_mgr_action, self.rule_manager_btn))
        self.pt_invoice_btn = QPushButton("Ler Fatura PT / QR AT…", filters)
        self.pt_invoice_btn.setVisible(False)
        self.pt_invoice_btn.clicked.connect(self.import_pt_invoice_or_qr)
        pt_inv_action = more_menu.addAction(
            self.pt_invoice_btn.text(), self.pt_invoice_btn.click
        )
        more_pairs.append((pt_inv_action, self.pt_invoice_btn))
        _bind_action_menu(more_menu, more_pairs)
        self.more_actions_btn.setMenu(more_menu)
        btns.addWidget(self.more_actions_btn)

        self.export_views_btn = QToolButton(self)
        self.export_views_btn.setText("Exportar ▾")
        self.export_views_btn.setObjectName("Secondary")
        self.export_views_btn.setPopupMode(QToolButton.InstantPopup)
        self.export_views_btn.setCursor(Qt.PointingHandCursor)
        export_menu = QMenu(self.export_views_btn)
        export_pairs: list[tuple[Any, QPushButton]] = []
        for exp_btn in (
            self.export_btn,
            self.export_pdf_btn,
            self.save_filter_btn,
            self.load_filter_btn,
            self.delete_filter_btn,
        ):
            exp_btn.setParent(filters)
            exp_btn.setVisible(False)
            action = export_menu.addAction(exp_btn.text(), exp_btn.click)
            if exp_btn.toolTip():
                action.setToolTip(exp_btn.toolTip())
            export_pairs.append((action, exp_btn))
        _bind_action_menu(export_menu, export_pairs)
        self.export_views_btn.setMenu(export_menu)
        btns.addWidget(self.export_views_btn)

        filters.v.addLayout(btns)
        self.summary = QGridLayout()
        self.summary.setSpacing(10)
        self.register_responsive_grid(
            self.summary, max_columns=4, min_column_width=190
        )
        self.table = self._create_movements_table()
        self._movement_hover_card = MovementHoverCard(self.table.viewport())
        self._hovered_movement_id: Optional[int] = None
        self.table.setMouseTracking(True)
        self.table.viewport().setMouseTracking(True)
        self.table.movement_hovered.connect(self._movement_hover_index)
        self.table.movement_hover_left.connect(self._hide_movement_hover)
        self.table.pressed.connect(lambda *_: self._hide_movement_hover())
        self.table.horizontalScrollBar().valueChanged.connect(
            lambda *_: self._hide_movement_hover()
        )
        self.table.verticalScrollBar().valueChanged.connect(
            lambda *_: self._hide_movement_hover()
        )
        self.table.verticalScrollBar().valueChanged.connect(self._maybe_load_more)
        table_card = GlassCard("Lista de movimentos", strong=True)
        self.table_card = table_card
        # The list is a primary working area.  The 20% increase keeps more rows
        # visible on 1080p screens without preventing vertical page scrolling.
        # BUG-UI-06: hard 720px minimum forces double scrolling on 1366x768.
        # Relax to a smaller floor that grows with available space instead.
        table_card.setMinimumHeight(480)
        table_card.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.empty_state = EmptyStateWidget(
            "🧾",
            "Ainda não há movimentos",
            "Importa o extrato do teu banco ou regista o primeiro à mão.",
            "Importar extrato",
            lambda: self.app.goto("importacao"),
        )
        self.empty_state.hide()
        table_card.v.addWidget(self.empty_state)
        table_area = QHBoxLayout()
        table_area.setSpacing(14)
        table_area.addWidget(self.table, 3)
        self.detail_panel = QWidget()
        self.detail_panel.setMinimumWidth(280)
        self.detail_panel.setMaximumWidth(390)
        detail_layout = QVBoxLayout(self.detail_panel)
        detail_layout.setContentsMargins(8, 4, 4, 4)
        detail_layout.setSpacing(8)
        detail_head = QHBoxLayout()
        detail_head.setContentsMargins(0, 0, 0, 0)
        title = QLabel("Detalhe")
        title.setObjectName("SectionTitle")
        self.detail_close_btn = QPushButton("✕")
        self.detail_close_btn.setObjectName("Secondary")
        self.detail_close_btn.setFixedSize(28, 28)
        self.detail_close_btn.setStyleSheet("padding: 0px;")
        self.detail_close_btn.setCursor(Qt.PointingHandCursor)
        self.detail_close_btn.setToolTip("Fechar painel de detalhe")
        self.detail_close_btn.setAccessibleName("Fechar painel de detalhe")
        self.detail_close_btn.clicked.connect(self._close_detail_panel)
        detail_head.addWidget(title, 1)
        detail_head.addWidget(self.detail_close_btn)
        self.detail_text = QLabel(
            "Seleciona um movimento para ver detalhes, anexos, notas e ações rápidas."
        )
        self.detail_text.setTextFormat(Qt.PlainText)
        self.detail_text.setWordWrap(True)
        self.detail_text.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.detail_actions = FlowLayout(hspacing=8, vspacing=8)
        self.movement_editor = MovementEditor()
        self.movement_editor.hide()
        self.movement_editor.save_requested.connect(self.save_side_changes)
        self._asking_side_changes = False
        self.detail_edit_btn = QPushButton("Todos os campos…")
        self.detail_attach_btn = QPushButton("Anexar")
        self.detail_split_btn = QPushButton("Dividir")
        self.detail_duplicate_btn = QPushButton("Duplicar")
        for button in [
            self.detail_edit_btn,
            self.detail_attach_btn,
            self.detail_split_btn,
            self.detail_duplicate_btn,
        ]:
            self.detail_actions.addWidget(button)
        detail_layout.addLayout(detail_head)
        detail_layout.addWidget(self.movement_editor)
        detail_layout.addWidget(self.detail_text)
        detail_layout.addLayout(self.detail_actions)
        detail_layout.addStretch(1)
        self.detail_panel.setVisible(False)
        table_area.addWidget(self.detail_panel, 1)
        table_card.v.addLayout(table_area, 1)
        self.table_status = QLabel("Sem dados carregados.")
        self.table_status.setObjectName("Subtle")
        self.table_status.setWordWrap(True)
        self.load_more_btn = QPushButton("Carregar mais")
        self.load_more_btn.setObjectName("Secondary")
        self.load_more_btn.setVisible(False)
        table_status_row = QHBoxLayout()
        table_status_row.setContentsMargins(0, 0, 0, 0)
        table_status_row.setSpacing(12)
        table_status_row.addWidget(self.table_status, 0, Qt.AlignVCenter)
        self.row_expansion = MovementExpansion(self)
        self.movements_model.layoutChanged.connect(self.refresh_detail_panel)
        # The panel beside the list already shows the movement; the row can
        # still be expanded with Alt+Enter or from its menu.
        self.row_expansion.button.hide()
        table_status_row.addWidget(self.load_more_btn, 0, Qt.AlignVCenter)
        table_status_row.addStretch(1)
        table_card.v.addLayout(table_status_row)

        filters.setProperty("filtersExpanded", False)
        self.register_filter_panel(filters, expander=self.set_advanced_filters_expanded)
        self.set_advanced_filters_expanded(False)
        self.advanced_filters_btn.toggled.connect(self.set_advanced_filters_expanded)
        self.saved_filter.activated.connect(self._on_saved_filter_activated)
        self.kind.currentTextChanged.connect(lambda *_: self._sync_quick_filter_chips())
        self.attach_filter.currentTextChanged.connect(
            lambda *_: self._sync_quick_filter_chips()
        )
        self.body.addWidget(filters)
        self._analysis_scope: AnalysisScope | None = None
        self.analysis_chip = QPushButton()
        self.analysis_chip.setObjectName("Secondary")
        self.analysis_chip.setMinimumWidth(0)
        self.analysis_chip.hide()
        self.kind.currentTextChanged.connect(lambda *_: self._update_analysis_chip())
        self.analysis_chip.clicked.connect(self._remove_analysis_scope)
        self.body.addWidget(self.analysis_chip)
        self.body.addLayout(self.summary)
        self.body.addWidget(table_card, 1)
        self.apply_btn.clicked.connect(self.refresh)
        # Every filter answers at once, like the period and the search.
        for combo in (self.kind, self.category, self.attach_filter):
            combo.currentTextChanged.connect(lambda *_: self._search_timer.start())
        for day in (self.start, self.end):
            day.dateChanged.connect(self._use_custom_dates)
        self.period.currentTextChanged.connect(self.on_period_changed)
        self.search.returnPressed.connect(self.refresh)
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(180)
        self._search_timer.timeout.connect(self.refresh)
        self.search.textChanged.connect(lambda *_: self._search_timer.start())
        self.view_mode.currentTextChanged.connect(self.change_view_mode)
        self.auto_refresh.toggled.connect(self.change_auto_refresh)
        self.export_btn.clicked.connect(self.export_csv)
        self.export_pdf_btn.clicked.connect(self.export_pdf)
        self.new_transfer_btn.clicked.connect(self.add_transfer)
        self.edit_btn.clicked.connect(self.edit_selected)
        self.delete_btn.clicked.connect(self.delete_selected)
        self.attach_btn.clicked.connect(self.attach_to_selected)
        self.split_btn.clicked.connect(self.open_selected_in_splitter)
        self.duplicate_btn.clicked.connect(self.duplicate_selected)
        self.enable_with_selection(
            self.table,
            self.edit_btn,
            self.delete_btn,
            in_menus=(self.attach_btn, self.split_btn, self.duplicate_btn),
        )
        self.bulk_btn.clicked.connect(self.open_bulk_menu)
        self.rules_btn.clicked.connect(self.apply_rules_to_current_scope)
        self.duplicates_btn.clicked.connect(self.review_duplicates)
        self.reimbursements_btn.clicked.connect(self.open_reimbursements)
        self.save_filter_btn.clicked.connect(self.save_current_filter)
        self.load_filter_btn.clicked.connect(self.load_selected_filter)
        self.delete_filter_btn.clicked.connect(self.delete_selected_filter)
        self.detail_edit_btn.clicked.connect(self.edit_selected)
        self.detail_attach_btn.clicked.connect(self.attach_to_selected)
        self.detail_split_btn.clicked.connect(self.open_selected_in_splitter)
        self.detail_duplicate_btn.clicked.connect(self.duplicate_selected)
        self.load_more_btn.clicked.connect(self.load_more_rows)
        self._page_size = 250
        self._loaded_limit = self._page_size
        self._total_filtered = 0
        self._current_summary: dict[str, Any] = {}
        self._page_key: tuple[Any, ...] | None = None
        self._next_cursor: tuple[str, int] | None = None
        self._load_generation = 0
        self._pending_load = False
        self._pending_reset_limit = False
        self._pending_selected_tx_id: Optional[int] = None
        self._pending_force_replace = False
        self._auto_load_scheduled = False
        self.apply_view_mode(self.view_mode.currentText())
        self.refresh()
        self._live_refresh_timer = QTimer(self)
        self._live_refresh_timer.setInterval(5000)
        self._live_refresh_timer.timeout.connect(self._live_refresh_if_visible)
        self._live_refresh_timer.start()

    def showEvent(self, event):  # type: ignore[override]
        super().showEvent(event)

    def set_advanced_filters_expanded(self, expanded: bool) -> None:
        show = bool(expanded)
        if hasattr(self, "advanced_filters_widget"):
            self.advanced_filters_widget.setVisible(show)
        if hasattr(self, "advanced_filters_btn"):
            blocked = self.advanced_filters_btn.blockSignals(True)
            try:
                self.advanced_filters_btn.setChecked(show)
                self.advanced_filters_btn.setText(
                    "Mais filtros ▴" if show else "🎛 Mais filtros ▾"
                )
            finally:
                self.advanced_filters_btn.blockSignals(blocked)

    def _on_saved_filter_activated(self, _index: int) -> None:
        name = self.saved_filter.currentText()
        if name and name != NO_SAVED_FILTER:
            self.load_selected_filter()

    def _apply_quick_filter_chip(self, chip_key: str) -> None:
        kind_blocked = self.kind.blockSignals(True)
        attach_blocked = self.attach_filter.blockSignals(True)
        try:
            if chip_key == "all":
                self.kind.setCurrentText("Todos")
                self.attach_filter.setCurrentText("Todos")
            elif chip_key == "income":
                self.kind.setCurrentText("Receitas")
                self.attach_filter.setCurrentText("Todos")
            elif chip_key == "expense":
                self.kind.setCurrentText("Despesas")
                self.attach_filter.setCurrentText("Todos")
            elif chip_key == "attachments":
                self.attach_filter.setCurrentText(
                    "Todos"
                    if self.attach_filter.currentText() == "Com anexos"
                    else "Com anexos"
                )
        finally:
            self.kind.blockSignals(kind_blocked)
            self.attach_filter.blockSignals(attach_blocked)
        self._sync_quick_filter_chips()
        self.refresh()

    def _sync_quick_filter_chips(self) -> None:
        chips = getattr(self, "quick_filter_chips", None)
        if not chips:
            return
        kind_val = self.kind.currentText()
        attach_val = self.attach_filter.currentText()
        states = {
            "all": kind_val == "Todos" and attach_val == "Todos",
            "income": kind_val == "Receitas",
            "expense": kind_val == "Despesas",
            "attachments": attach_val == "Com anexos",
        }
        for key, btn in chips.items():
            blocked = btn.blockSignals(True)
            try:
                btn.setChecked(bool(states.get(key, False)))
            finally:
                btn.blockSignals(blocked)

    def _show_detail_panel(self, shown: bool) -> None:
        if self.detail_panel.isHidden() == shown:
            self.detail_panel.setVisible(shown)
            self.apply_view_mode(self.view_mode.currentText())

    def _close_detail_panel(self) -> None:
        self.row_expansion.collapse()
        self.table.clearSelection()
        self.table.setCurrentIndex(QModelIndex())  # A reload would reopen it.
        self._show_detail_panel(False)

    def _movement_hover_index(self, index: QModelIndex, position: QPoint) -> None:
        row = self.movements_model.row_object(index.row()) if index.isValid() else None
        if row is None:
            self._hide_movement_hover()
        else:
            self._show_movement_hover(row, position)

    def _show_movement_hover(self, row: Any, position) -> None:
        card = self._movement_hover_card
        if (
            self.app.theme.privacy
            or self.movements_model.expanded_row is not None
            or not self.detail_panel.isHidden()
        ):
            self._hide_movement_hover()
            return
        movement_id = int(row_get(row, "id", 0) or 0)
        if movement_id != self._hovered_movement_id:
            card.set_movement(row, self.app.theme.privacy)
            self._hovered_movement_id = movement_id
        viewport = self.table.viewport()
        target_width = min(500, max(300, viewport.width() - 16))
        card.setFixedWidth(target_width)
        card.adjustSize()
        card.resize(target_width, min(280, max(140, card.sizeHint().height())))
        x = min(position.x() + 18, viewport.width() - card.width() - 8)
        x = max(8, x)
        y = position.y() + 18
        if y + card.height() > viewport.height() - 8:
            y = position.y() - card.height() - 12
        y = max(8, min(y, viewport.height() - card.height() - 8))
        card.move(x, y)
        card.raise_()
        card.show()

    def _hide_movement_hover(self) -> None:
        card = getattr(self, "_movement_hover_card", None)
        if card is not None:
            card.hide()
        self._hovered_movement_id = None

    def _sync_filter_privacy(self) -> None:
        private = self.app.theme.privacy
        self.search.setEchoMode(QLineEdit.Password if private else QLineEdit.Normal)
        for control in (self.saved_filter, self.load_filter_btn, self.delete_filter_btn, self.save_filter_btn):
            control.setEnabled(not private)
        if private or self.saved_filter.itemText(0) == "Filtros ocultos":
            self.reload_saved_filters()

    def reload_saved_filters(self) -> None:
        if not hasattr(self, "saved_filter"):
            return
        current = self.saved_filter.currentText()
        self.saved_filter.blockSignals(True)
        self.saved_filter.clear()
        if self.app.theme.privacy:
            self.saved_filter.addItem("Filtros ocultos")
            self.saved_filter.blockSignals(False)
            return
        self.saved_filter.addItem(NO_SAVED_FILTER)
        for row in self.repo.saved_filters():
            self.saved_filter.addItem(str(row["name"]))
        self.saved_filter.setVisible(self.saved_filter.count() > 1)
        idx = self.saved_filter.findText(current)
        if idx >= 0:
            self.saved_filter.setCurrentIndex(idx)
        self.saved_filter.blockSignals(False)

    def save_current_filter(self) -> None:
        name = self._text_dialog(
            "Guardar filtro",
            "Nome do filtro",
            (
                self.saved_filter.currentText()
                if self.saved_filter.currentText() != NO_SAVED_FILTER
                else ""
            ),
        )
        if not name:
            return
        self.repo.save_filter(name, self.filter_state())
        self.reload_saved_filters()
        self.saved_filter.setCurrentText(name)
        self.table_status.setText(f"Filtro guardado: {name}")

    def load_selected_filter(self) -> None:
        name = self.saved_filter.currentText()
        if not name or name == "—":
            QMessageBox.information(
                self, APP_TITLE, "Escolhe primeiro um filtro guardado."
            )
            return
        rows = [r for r in self.repo.saved_filters() if str(r["name"]) == name]
        if not rows:
            QMessageBox.warning(self, APP_TITLE, "Não encontrei esse filtro guardado.")
            self.reload_saved_filters()
            return
        try:
            state = json.loads(str(rows[0]["filter_json"] or "{}"))
            if isinstance(state, str):
                state = json.loads(state)
        except (TypeError, ValueError, json.JSONDecodeError):
            QMessageBox.warning(self, APP_TITLE, "O filtro guardado está inválido.")
            return
        if not isinstance(state, dict) or not state:
            QMessageBox.warning(self, APP_TITLE, "O filtro guardado está inválido.")
            return
        if not self.apply_filter_state(state):
            self.saved_filter.setCurrentIndex(0)
            return
        self._search_timer.stop()
        self.refresh()

    def delete_selected_filter(self) -> None:
        name = self.saved_filter.currentText()
        if not name or name == "—":
            QMessageBox.information(
                self, APP_TITLE, "Escolhe primeiro um filtro guardado."
            )
            return
        if (
            QMessageBox.question(
                self, APP_TITLE, f"Eliminar o filtro guardado '{name}'?"
            )
            != QMessageBox.Yes
        ):
            return
        self.repo.delete_saved_filter(name)
        self.reload_saved_filters()
        self.table_status.setText(f"Filtro eliminado: {name}")

    def change_auto_refresh(self, checked: bool) -> None:
        self.repo.set_setting("movements_auto_refresh", "1" if checked else "0")
        if checked:
            self._live_refresh_timer.start()
            self.refresh()
        else:
            self._live_refresh_timer.stop()
            self.table_status.setText(
                "Atualização automática desligada. Usa Aplicar filtros ou F5 para atualizar."
            )

    def change_view_mode(self, mode: str) -> None:
        self.repo.set_setting("movements_view_mode", mode)
        self.apply_view_mode(mode)

    def apply_view_mode(self, mode: str) -> None:
        """Apply column density without rebuilding the table or losing filters."""
        if self.movements_model.expanded_row is not None:
            self.row_expansion.collapse()
            self.refresh_detail_panel()
        mode = mode if mode in {"Compacta", "Normal", "Detalhada"} else "Normal"
        hidden_by_mode = {
            "Compacta": {0, 2, 5, 6, 7, 9, 10},
            "Normal": {0, 9},
            "Detalhada": {0},
        }
        hidden = hidden_by_mode[mode]
        if mode == "Normal":
            hidden = hidden | self._columns_without_news()
        if not self.detail_panel.isHidden():
            # The panel shows these; the names in the list need the room.
            hidden = hidden | hidden_by_mode["Compacta"]
        for col in range(self.movements_model.columnCount()):
            self.table.setColumnHidden(col, col in hidden)

        row_height = {"Compacta": 30, "Normal": 36, "Detalhada": 46}[mode]
        self.table.verticalHeader().setDefaultSectionSize(row_height)
        self.table.setWordWrap(mode == "Detalhada")
        header = self.table.horizontalHeader()
        # Every column must remain draggable. ResizeToContents/Stretch takes
        # control away from the user and also overwrites persisted widths on
        # every automatic refresh of this table.
        header.setSectionResizeMode(QHeaderView.Interactive)
        header.setStretchLastSection(False)
        (
            self.table.resizeRowsToContents()
            if mode == "Detalhada"
            else self.table.verticalHeader().setDefaultSectionSize(row_height)
        )
        self.table.viewport().update()

    def _columns_without_news(self) -> set[int]:
        """Columns that are empty, or repeat the date, in everything listed."""
        model = self.movements_model
        count = model.rowCount()
        if not count:
            return set()
        shown = {
            column: [
                str(model.data(model.index(row, column)) or "").strip()
                for row in range(count)
            ]
            for column in (1, 2, 5, 6, 10)
        }
        useless = {
            column for column in (5, 6, 10) if not any(text not in ("", "—") for text in shown[column])
        }
        return useless | ({2} if shown[1] == shown[2] else set())

    def _rows_signature(self, rows: list[Any]) -> tuple:
        return tuple(
            (
                int(row_get(r, "id", 0) or 0),
                str(row_get(r, "date")),
                str(row_get(r, "payment_date")),
                str(row_get(r, "purchase_date")),
                str(row_get(r, "description")),
                float(row_get(r, "amount", 0) or 0),
                row_get(r, "original_amount"),
                str(row_get(r, "category")),
                str(row_get(r, "subcategory")),
                str(row_get(r, "payment_method")),
                str(row_get(r, "merchant")),
                str(row_get(r, "account")),
                str(row_get(r, "tags")),
                str(row_get(r, "notes")),
                int(row_get(r, "attachment_count", 0) or 0),
            )
            for r in rows
        )

    def _movement_reader_closed(self) -> bool:
        return (getattr(self.app, "_closing", False) is True
                or getattr(self.app, "_database_closed", False) is True
                or getattr(self.repo.db, "_closed", False) is True)

    def _page_revision(self) -> tuple[Any, ...] | None:
        # data_version is comparable only on this same connection and only
        # detects other writers. total_changes covers our own commits.
        conn = self.repo.db.conn
        if conn.in_transaction:
            return None
        version = conn.execute("PRAGMA data_version").fetchone()[0]
        return (id(conn), conn.total_changes - self.repo._layout_writes, version, self._filter_query_values(),
                self._active_scope(), self.app.theme.privacy, self.app.theme.dark)

    def _live_refresh_if_visible(self) -> None:
        try:
            if self._movement_reader_closed() or not self.auto_refresh.isChecked():
                return
            if (
                getattr(self.app, "stack", None) is not None
                and self.app.stack.currentWidget() is not self
            ):
                return
            if QApplication.activeModalWidget() is not None:
                return
            if self._loader_task.is_running():
                return
            if self._page_key is not None and self._page_key == self._page_revision():
                return
            self.refresh(reset_limit=False, force_replace=False)
        except Exception as exc:
            log_exception("Movements live refresh failed", exc)

    @staticmethod
    def _summary_signature(summary: dict[str, Any]) -> tuple:
        return (
            int(summary.get("movement_count", 0) or 0),
            float(summary.get("income", 0) or 0),
            float(summary.get("expenses", 0) or 0),
            int(summary.get("excluded_invalid_count", 0) or 0),
            str(summary.get("first_date") or ""),
            str(summary.get("last_date") or ""),
        )

    def _apply_loaded_payload(self, payload: object) -> None:
        if self._movement_reader_closed() or not isinstance(payload, dict):
            return
        if int(payload.get("generation", -1)) != self._load_generation:
            return
        rows = list(payload.get("rows") or [])
        revision = payload.get("revision")
        stable = revision is not None and revision == self._page_revision()
        self._page_key = revision if stable else None
        self._next_cursor = payload.get("next_cursor")
        if payload.get("append"):
            loaded = self.movements_model.rowCount()
            if not stable or loaded + len(rows) != self._loaded_limit:
                self._page_key = None
                self.refresh(reset_limit=False)
                return
            selected = self.selected_ids()
            position = self.table.verticalScrollBar().value()
            contiguous = self.movements_model.append_page(rows)
            if self.table.wordWrap():
                for index in range(loaded if contiguous else 0, loaded + len(rows)):
                    self.table.resizeRowToContents(index)
            if not contiguous:
                self._select_transaction_rows(selected)
                self.table.verticalScrollBar().setValue(position)
            self._last_rows_signature += self._rows_signature(rows)
            self._update_table_status(loaded + len(rows), self._current_summary)
            self.mark_data_updated()
            return
        summary = dict(payload.get("summary") or {})
        force_replace = bool(payload.get("force_replace", True))
        if (
            not force_replace
            and getattr(self, "_last_rows_signature", None)
            == self._rows_signature(rows)
            and getattr(self, "_last_summary_signature", None)
            == self._summary_signature(summary)
        ):
            self.mark_data_updated()
            return
        self._replace_model_rows(
            rows,
            payload.get("selected_tx_id"),
            summary,
        )
        self.mark_data_updated()

    def _movement_load_error(self, message: str) -> None:
        self._page_key = None
        self._loaded_limit = max(self._page_size, self.movements_model.rowCount())
        self.table_status.setText(
            "Não foi possível atualizar a lista de movimentos. Tenta novamente."
        )
        self.mark_data_refresh_failed()
        log_exception("Movements background load failed", RuntimeError(message))

    def _movement_loader_finished(self, _cancelled: bool) -> None:
        if self._movement_reader_closed():
            self._pending_load = False
            return
        if not self._pending_load:
            return
        reset_limit = self._pending_reset_limit
        selected_tx_id = self._pending_selected_tx_id
        force_replace = self._pending_force_replace
        self._pending_load = False
        self._pending_reset_limit = False
        self._pending_selected_tx_id = None
        self._pending_force_replace = False
        # The previous task has already released its thread when ``finished``
        # is emitted, so the coalesced request can start immediately.  Leaving
        # it queued on a zero-delay timer created a brief false-idle state: a
        # hover card could open and then be hidden by that unseen refresh.
        self.refresh(
            reset_limit=reset_limit,
            selected_tx_id=selected_tx_id,
            force_replace=force_replace,
        )

    def _update_load_more_state(self, loaded: int, total: int) -> None:
        remaining = max(0, int(total) - int(loaded))
        self.load_more_btn.setVisible(remaining > 0)
        if remaining > 0:
            next_count = min(self._page_size, remaining)
            self.load_more_btn.setText(f"Carregar mais {next_count}")
            self.load_more_btn.setToolTip(
                f"Ainda existem {remaining} movimentos para mostrar."
            )

    def _replace_model_rows(
        self,
        rows: list[Any],
        selected_tx_id: Optional[int] = None,
        summary: Optional[dict[str, Any]] = None,
    ) -> None:
        self._hide_movement_hover()
        if selected_tx_id is None:
            selected_tx_id = self.selected_id()
        kept = self._selection_to_keep(selected_tx_id)
        summary = dict(summary or self._summary_from_rows(rows))
        self._last_rows_signature = self._rows_signature(rows)
        self._last_summary_signature = self._summary_signature(summary)
        self._current_summary = summary
        self.movements_model.set_rows(rows, self.app.theme)
        self._refresh_summary_from_rows(rows, summary)
        self.apply_view_mode(self.view_mode.currentText())
        if len(kept) > 1:
            self._select_transaction_rows(kept)
        else:
            self._select_transaction_row(selected_tx_id)
        self._update_table_status(len(rows), summary)

    def _update_table_status(self, loaded: int, summary: dict[str, Any]) -> None:
        total = int(summary.get("movement_count", loaded) or 0)
        self._total_filtered = total
        # Nothing at all is a beginning; nothing for a filter is a search result.
        nothing = not total and not self.repo.q("SELECT 1 FROM transactions LIMIT 1")
        self.empty_state.setVisible(nothing)
        self.table.setVisible(not nothing)
        self.table_status.setVisible(not nothing)
        self._update_load_more_state(loaded, total)
        now = datetime.now().strftime("%H:%M:%S")
        if total:
            scope = (
                f"A mostrar {loaded} de {total} movimentos"
                if loaded < total
                else f"{total} movimento(s)"
            )
            excluded_invalid = int(summary.get("excluded_invalid_count", 0) or 0)
            warning = (
                f" · ⚠️ {excluded_invalid} excluído(s) dos totais por dados inválidos"
                if excluded_invalid
                else ""
            )
            self.table_status.setText(
                f"{scope} · atualizado às {now} · "
                f"vista {self.view_mode.currentText().lower()}{warning}"
            )
        else:
            self.table_status.setText(
                "Sem movimentos para estes filtros. Ajusta período, pesquisa, categoria, tipo ou anexos."
            )
        try:
            self.table.viewport().update()
            self.table.updateGeometry()
        except Exception as _exc:
            log_exception(
                f"{type(self).__name__} failed to repaint movements table", _exc
            )

    def _create_movements_table(self) -> QTableView:
        self.movements_model = MovementsTableModel(self.app.theme, self)
        table = MovementsTableView()
        table.setProperty("columnPersistenceId", "movements.list")
        table.setModel(self.movements_model)
        table.setItemDelegateForColumn(4, MovementCategoryDelegate(table))
        table.setItemDelegateForColumn(8, PortugueseMoneyDelegate(table))
        header = table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.Interactive)
        header.setStretchLastSection(False)
        header.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        header.setMinimumSectionSize(48)
        for column, width in enumerate(
            [60, 108, 108, 280, 150, 140, 125, 145, 110, 150, 82]
        ):
            header.resizeSection(column, width)
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        table.setEditTriggers(
            QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed
        )
        # Qt defaults the indicator to the hidden ID column, which would list
        # imported movements by insertion order. Match the newest-first query.
        header.setSortIndicator(1, Qt.DescendingOrder)
        table.setSortingEnabled(True)
        header.sortIndicatorChanged.connect(self._on_sort_indicator_changed)
        table.setWordWrap(False)
        table.setAlternatingRowColors(True)
        table.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        table.verticalHeader().setVisible(False)
        table.verticalHeader().setDefaultSectionSize(36)
        table.setColumnHidden(0, True)
        table.setMinimumHeight(420)
        table.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        table.setContextMenuPolicy(Qt.CustomContextMenu)
        table.customContextMenuRequested.connect(self.open_table_menu)
        delete_key = QShortcut(QKeySequence(Qt.Key_Delete), table)
        delete_key.setContext(Qt.WidgetShortcut)
        delete_key.activated.connect(self.delete_selected)
        table.selectionModel().selectionChanged.connect(
            lambda *_: self.refresh_detail_panel()
        )
        return table

    def _on_sort_indicator_changed(self, column: int, order: Qt.SortOrder) -> None:
        """BUG-MOV-05: Inform user when in-memory sorting operates on a partial page."""
        loaded = len(self.movements_model._rows)
        total = getattr(self, "_total_filtered", loaded)
        if total > loaded:
            self.table_status.setText(
                f"ℹ️ Ordenação aplicada apenas aos {loaded} movimentos visíveis (de {total} no filtro). "
                "Clica em 'Carregar mais' para ordenar um conjunto mais alargado."
            )

    def force_refresh_after_save(
        self,
        selected_tx_id: Optional[int] = None,
        *,
        notify_views: bool = True,
    ) -> bool:
        """Refresh immediately after a save without rereading the full history."""
        if not self.repo.safe_commit(
            f"{type(self).__name__} failed to commit after save"
        ):
            QMessageBox.critical(
                self,
                APP_TITLE,
                "Não foi possível confirmar a gravação. A operação foi revertida e a lista não foi atualizada.",
            )
            return False
        loader = getattr(self, "_loader_task", None)
        if loader is not None and loader.is_running():
            loader.cancel()
        self._load_generation = getattr(self, "_load_generation", 0) + 1
        self._page_key = None
        self._next_cursor = None
        if getattr(self, "_analysis_scope", None):
            self._loaded_limit = self._page_size
        payload = self._query_payload(self._loaded_limit)
        rows = list(payload.get("rows") or [])
        summary = dict(payload.get("summary") or {})
        self._replace_model_rows(rows, selected_tx_id, summary)
        QTimer.singleShot(
            180,
            lambda tx_id=selected_tx_id: self.refresh(
                reset_limit=False,
                selected_tx_id=tx_id,
                force_replace=False,
            ),
        )
        if notify_views:
            self.app.invalidate_after_movement_change(selected_tx_id=selected_tx_id)
        return True

    def _announce_learned_rule(self, count: int, category: str) -> None:
        """Say that the app will reuse this category; undoing removes the rule."""
        status_bar = getattr(self.app, "statusBar", None)
        if count and callable(status_bar):
            target = "dados ocultos" if self.app.theme.privacy else f"«{category}»"
            status_bar().showMessage(
                f"{count} regra(s) de categoria guardada(s) → {target}. "
                "Ctrl+Z desfaz a alteração e a regra.",
                9000,
            )

    def _run_journaled_change(
        self,
        ids: list[int],
        mutation: Callable[[], Any],
        *,
        label: str | Callable[[Any], str],
        action_type: str = "bulk_edit",
        journal_when: Optional[Callable[[Any], bool]] = None,
        rule_keywords: Iterable[str] = (),
    ) -> tuple[bool, Any]:
        try:
            result = self.app.change_journal_service.run_with_snapshot(
                ids,
                mutation,
                label=label,
                action_type=action_type,
                journal_when=journal_when,
                rule_keywords=rule_keywords,
            )
        except (ValueError, RuntimeError) as exc:
            log_exception("Validation error committing movement change", exc)
            QMessageBox.warning(
                self,
                APP_TITLE,
                f"Não foi possível aplicar a alteração aos movimentos:\n\n{exc}",
            )
            return False, None
        except Exception as exc:
            log_exception("Failed to commit movement change with undo history", exc)
            QMessageBox.critical(
                self,
                APP_TITLE,
                "Não foi possível aplicar a alteração. Os movimentos e o histórico de Desfazer ficaram intactos.",
            )
            return False, None
        self.app.refresh_undo_actions()
        return True, result

    def apply_inline_edit(
        self,
        tx_id: int,
        updates: dict[str, Any],
    ) -> Optional[dict[str, Any]]:
        """Validate, journal and propagate an edit made directly in the table."""

        clean = dict(updates or {})
        if "description" in clean and not str(clean["description"] or "").strip():
            QMessageBox.warning(
                self,
                "Alteração inválida",
                "A descrição do movimento não pode ficar vazia.",
            )
            return None
        try:
            self.app.change_journal_service.run_with_snapshot(
                [int(tx_id)],
                lambda: self.repo.update_transaction_fields(
                    int(tx_id),
                    clean,
                    commit=False,
                ),
                label=lambda _result: f"Edição direta · movimento {int(tx_id)}",
                action_type="inline_edit",
            )
            saved = self.repo.transaction_full_by_id(int(tx_id))
            if saved is None:
                raise RuntimeError("O movimento guardado não pôde ser relido.")
        except ValueError as exc:
            QMessageBox.warning(self, "Alteração inválida", str(exc))
            return None
        except Exception as exc:
            log_exception("Failed to journal inline movement edit", exc)
            QMessageBox.critical(
                self,
                APP_TITLE,
                "Não foi possível aplicar a alteração. O movimento e o histórico de Desfazer ficaram intactos.",
            )
            return None
        self.app.refresh_undo_actions()
        self.app.invalidate_after_movement_change(selected_tx_id=int(tx_id))
        return dict(saved)

    def set_analysis_scope(self, scope: AnalysisScope | None) -> None:
        if not self._view_state_restored:
            self.restore_page_view_state()
        if self._analysis_scope != scope:
            saldo = self.kind.findText("Saldo")
            if scope is not None and saldo < 0:
                self.kind.addItem("Saldo")
            elif scope is None and saldo >= 0:
                if self.kind.currentText() == "Saldo":
                    self.kind.setCurrentText("Todos")
                self.kind.removeItem(saldo)
            self._analysis_scope = scope
            self._page_key = None
            self._loaded_limit = self._page_size
            self._load_generation += 1
            self._pending_selected_tx_id = None
            self._last_rows_signature = None
            self._last_summary_signature = None
            self._hide_movement_hover()
            self._search_timer.stop()
            self.movements_model.set_rows([])
            self._total_filtered = 0
            self._current_summary = {}
            self.clear_layout(self.summary)
            self._update_load_more_state(0, 0)
        self._update_analysis_chip()

    def _active_scope(self) -> AnalysisScope | None:
        scope = self._analysis_scope
        if scope is None:
            return None
        start, end = self.filter_dates()
        kind = self.kind.currentText()
        return replace(scope, start=start, end=end, kind=kind)

    def _update_analysis_chip(self) -> None:
        scope = self._active_scope()
        self.analysis_chip.setVisible(scope is not None)
        if scope is None:
            self.analysis_chip.setText("")
            self.analysis_chip.setToolTip("")
            return
        label = "•••" if self.app.theme.privacy else scope.label
        text = f"{scope.group} · {label} · {scope.basis} · {scope.kind}"
        self.analysis_chip.setText(text[:95].replace("&", "&&") + "   ×")
        self.analysis_chip.setToolTip("Remover filtro da análise · " + text)

    def _remove_analysis_scope(self) -> None:
        self.set_analysis_scope(None)
        self.refresh()

    def filter_state(self) -> dict[str, Any]:
        return {
            **({"analysis_scope": asdict(self._active_scope())} if self._analysis_scope else {}),
            "search": self.search.text(),
            "period": self.period.currentText(),
            "start": self.start.date().toPython().isoformat(),
            "end": self.end.date().toPython().isoformat(),
            "category": self.category.currentText(),
            "kind": self.kind.currentText(),
            "attachments": self.attach_filter.currentText(),
            "view_mode": self.view_mode.currentText(),
            "auto_refresh": self.auto_refresh.isChecked(),
        }

    def _capture_page_filter_state(self) -> dict[str, object]:
        return {"movements": {"type": "payload", "value": self.filter_state()}}

    def _restore_page_filter_state(self, state: dict[str, object]) -> None:
        entry = state.get("movements")
        if isinstance(entry, dict) and isinstance(entry.get("value"), dict):
            self.apply_filter_state(entry["value"])

    def apply_filter_state(self, state: Optional[dict[str, Any]]) -> bool:
        if not state:
            return False
        raw = state.get("analysis_scope")
        scope = None
        if raw is not None:
            try:
                if not isinstance(raw["keys"], (tuple, list)):
                    raise ValueError("Chaves de análise inválidas.")
                scope = AnalysisScope(**{**raw, "keys": tuple(raw["keys"])})
            except (KeyError, TypeError, ValueError):
                QMessageBox.warning(self, APP_TITLE, "Filtro de análise inválido.")
                return False
        period = str(state.get("period", "Mês atual"))
        selections = (
            (self.period, period),
            (self.category, str(state.get("category", "Todas"))),
            (self.kind, str(state.get("kind", "Todos"))),
            (self.attach_filter, str(state.get("attachments", "Todos"))),
        )
        for combo, value in selections:
            if combo is self.kind and value == "Saldo" and scope is not None:
                continue
            if combo.findText(value) < 0 or (combo is self.kind and value == "Saldo"):
                QMessageBox.warning(self, APP_TITLE, "O filtro contém uma opção indisponível. Revê o filtro guardado.")
                return False
        if period == "Personalizado":
            try:
                start, end = (date.fromisoformat(str(state[key])) for key in ("start", "end"))
                if start > end:
                    raise ValueError
            except (KeyError, ValueError):
                QMessageBox.warning(self, APP_TITLE, "O intervalo do filtro guardado é inválido.")
                return False
        elif period != "Tudo":
            start, end = map(date.fromisoformat, start_end_for_period(period))

        self.set_analysis_scope(scope)
        self.search.setText(str(state.get("search", "")))
        for combo, value in selections:
            combo.setCurrentText(value)
        if period != "Tudo":
            self.start.setDate(to_qdate(start))
            self.end.setDate(to_qdate(end))
        self._update_analysis_chip()
        view = str(state.get("view_mode", ""))
        idx = self.view_mode.findText(view)
        if idx >= 0:
            self.view_mode.setCurrentIndex(idx)
        if "auto_refresh" in state:
            self.auto_refresh.setChecked(bool(state.get("auto_refresh")))
        return True

    def on_period_changed(self, text: str) -> None:
        if text != "Personalizado":
            start, end = start_end_for_period(text)
            for control, value in ((self.start, start), (self.end, end)):
                if value:
                    previous = control.blockSignals(True)
                    control.setDate(to_qdate(parse_date(value)))
                    control.blockSignals(previous)
        else:
            # The two dates are in the panel that is closed by default.
            self.set_advanced_filters_expanded(True)
        self.refresh()

    def _use_custom_dates(self, *_args: Any) -> None:
        """Choosing a date means that the period is that one."""
        first, last = self.start.date(), self.end.date()
        if first > last:
            # Follow the date that was just chosen instead of finding nothing.
            other = self.end if self.sender() is self.start else self.start
            previous = other.blockSignals(True)
            other.setDate(self.sender().date() if self.sender() is not None else first)
            other.blockSignals(previous)
        if self.period.currentText() != "Personalizado":
            previous = self.period.blockSignals(True)
            self.period.setCurrentText("Personalizado")
            self.period.blockSignals(previous)
            self.set_advanced_filters_expanded(True)
        self._search_timer.start()

    def filter_dates(self) -> tuple[str, str]:
        if self.period.currentText() == "Tudo":
            return "", ""
        if self.period.currentText() == "Personalizado":
            return (
                self.start.date().toPython().isoformat(),
                self.end.date().toPython().isoformat(),
            )
        return start_end_for_period(self.period.currentText())

    def _reset_page_filters(self) -> None:
        """Clear all movement filters and restore the standard monthly view."""
        self.set_analysis_scope(None)
        self._search_timer.stop()
        controls = [
            self.search,
            self.period,
            self.start,
            self.end,
            self.category,
            self.kind,
            self.attach_filter,
            self.view_mode,
        ]
        for control in controls:
            control.blockSignals(True)
        self.search.clear()
        self.period.setCurrentText("Mês atual")
        self.start.setDate(to_qdate(date.today().replace(day=1)))
        self.end.setDate(to_qdate(parse_date(start_end_for_period("Mês atual")[1])))
        self.category.setCurrentText("Todas")
        self.kind.setCurrentText("Todos")
        self.attach_filter.setCurrentText("Todos")
        self.view_mode.setCurrentText("Normal")
        for control in controls:
            control.blockSignals(False)
        self._sync_quick_filter_chips()
        self.apply_view_mode("Normal")
        self.refresh()

    def _filter_query_values(self) -> tuple[str, str, str, str, str, str]:
        s, e = self.filter_dates()
        return (
            s,
            e,
            self.search.text(),
            self.category.currentText(),
            self.kind.currentText(),
            self.attach_filter.currentText(),
        )

    def _query_rows(self, limit: Optional[int]) -> list[Any]:
        return list(self._query_payload(limit).get("rows") or [])

    def _query_payload(
        self,
        limit: Optional[int],
        *,
        context: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        s, e, search, category, kind, attachments = self._filter_query_values()
        operation = self.repo.transactions_filtered_payload_operation(
            s,
            e,
            search,
            category,
            kind,
            attachments=attachments,
            limit=limit,
            scope=self._active_scope(),
            context=context,
        )
        return dict(operation())

    def rows(self) -> list[Any]:
        """Return the complete filtered scope for exports and explicit bulk actions."""
        return self._query_rows(None)

    def visible_rows(self) -> list[Any]:
        return self._query_rows(self._loaded_limit)

    def filtered_summary(self) -> dict[str, Any]:
        s, e, search, category, kind, attachments = self._filter_query_values()
        if self._analysis_scope:
            return self.repo.transactions_filtered_payload_operation(
                s, e, search, category, kind, attachments=attachments,
                scope=self._active_scope(), include_rows=False,
            )()["summary"]
        return self.repo.transactions_filtered_summary_fresh(
            s,
            e,
            search,
            category,
            kind,
            attachments=attachments,
        )

    def load_more_rows(self) -> None:
        loaded = self.movements_model.rowCount()
        if self._movement_reader_closed() or loaded >= self._total_filtered or self._loader_task.is_running():
            return
        if not self._next_cursor or self._page_key is None or self._page_key != self._page_revision():
            # A write can reorder or remove any previous row. Rebase all visible
            # rows and the next page together in a fresh read-only snapshot.
            self._loaded_limit = min(self._total_filtered, loaded + self._page_size)
            self.refresh(reset_limit=False)
            return
        self._loaded_limit = min(self._total_filtered, loaded + self._page_size)
        self.refresh(reset_limit=False, append=True)

    def _maybe_load_more(self, value: int) -> None:
        scrollbar = self.table.verticalScrollBar()
        loader = getattr(self, "_loader_task", None)
        if (
            self._auto_load_scheduled
            or not self.load_more_btn.isVisible()
            or scrollbar.maximum() <= 0
            or int(value) < scrollbar.maximum() - 2
            or (loader is not None and loader.is_running())
        ):
            return
        self._auto_load_scheduled = True

        def load() -> None:
            self._auto_load_scheduled = False
            self.load_more_rows()

        QTimer.singleShot(80, load)

    def clear_layout(self, layout: QGridLayout) -> None:
        while layout.count():
            item = layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

    @staticmethod
    def _filtered_day_count(rows: list[Any], start: str = "", end: str = "") -> int:
        if start and end:
            first, last = parse_date(start), parse_date(end)
            today = date.today()
            if first <= today < last:
                last = today  # An average per day counts only the days gone by.
            return max(1, (last - first).days + 1)
        financial_dates = [
            parse_date(str(row_get(row, "payment_date") or row_get(row, "date"))[:10])
            for row in rows
            if row_get(row, "payment_date") or row_get(row, "date")
        ]
        if not financial_dates:
            return 1
        return max(1, (max(financial_dates) - min(financial_dates)).days + 1)

    @staticmethod
    def _dated_ahead(rows: list[Any], end: str) -> tuple[float, float]:
        """Money in and out of the listed movements that are still to come."""
        today = date.today().isoformat()
        if not end or end <= today:
            return 0.0, 0.0
        ahead = [
            safe_float(row_get(row, "amount"))
            for row in rows
            if str(row_get(row, "payment_date") or row_get(row, "date"))[:10] > today
        ]
        return sum(a for a in ahead if a > 0), -sum(a for a in ahead if a < 0)

    @classmethod
    def _summary_from_rows(cls, rows: list[Any]) -> dict[str, Any]:
        dates = [
            str(row_get(row, "payment_date") or row_get(row, "date") or "")[:10]
            for row in rows
            if row_get(row, "payment_date") or row_get(row, "date")
        ]
        return {
            "movement_count": len(rows),
            "income": sum(
                safe_float(row_get(row, "amount"))
                for row in rows
                if safe_float(row_get(row, "amount")) > 0
            ),
            "expenses": sum(
                abs(safe_float(row_get(row, "amount")))
                for row in rows
                if safe_float(row_get(row, "amount")) < 0
            ),
            "first_date": min(dates) if dates else "",
            "last_date": max(dates) if dates else "",
            "excluded_invalid_count": 0,
            "invalid_amounts": 0,
            "invalid_dates": 0,
        }

    def _refresh_summary_from_rows(
        self, rows: list[Any], summary: Optional[dict[str, Any]] = None
    ) -> None:
        summary = dict(summary or self._summary_from_rows(rows))
        income = safe_float(summary.get("income"))
        expenses = safe_float(summary.get("expenses"))
        total_count = int(summary.get("movement_count", len(rows)) or 0)
        excluded_invalid = int(summary.get("excluded_invalid_count", 0) or 0)
        balance = income - expenses
        s, e = self.filter_dates()
        if s and e:
            days = self._filtered_day_count([], s, e)
        else:
            try:
                first = parse_date(str(summary.get("first_date") or ""))
                last = parse_date(str(summary.get("last_date") or ""))
                days = max(1, (last - first).days + 1)
            except (AttributeError, TypeError, ValueError):
                days = self._filtered_day_count(rows)
        ahead_in, ahead_out = self._dated_ahead(rows, e)
        # As in the other pages: what has happened, and beside it what is to come.
        income, expenses = income - ahead_in, expenses - ahead_out
        balance = income - expenses
        metrics = [
            (
                "Entradas",
                eur(income, self.app.theme.privacy),
                ahead_note(ahead_in, self.app.theme.privacy),
                GREEN,
                "↓",
            ),
            (
                "Saídas",
                eur(expenses, self.app.theme.privacy),
                ahead_note(ahead_out, self.app.theme.privacy),
                RED,
                "↑",
            ),
            (
                "Saldo do período",
                eur(balance, self.app.theme.privacy),
                (
                    f"{total_count} movimentos · {excluded_invalid} a rever"
                    if excluded_invalid
                    else f"{total_count} movimentos"
                ),
                BLUE,
                "=",
            ),
            (
                "Gasto médio por dia",
                eur(expenses / days, self.app.theme.privacy),
                "",
                ORANGE,
                "≈",
            ),
        ]
        scope = self._active_scope()
        if scope and scope.kind == "Todos":
            metrics[2] = ("Volume total", eur(income + expenses, self.app.theme.privacy),
                          f"{total_count} movimentos · valores absolutos", BLUE, "Σ")
        self.clear_layout(self.summary)
        for i, m in enumerate(metrics):
            self.summary.addWidget(MetricCard(*m), 0, i)
        self.reflow_responsive_grid(self.summary)

    def refresh(
        self,
        *_args,
        reset_limit: bool = True,
        selected_tx_id: Optional[int] = None,
        force_replace: bool = True,
        append: bool = False,
    ) -> None:
        if self._movement_reader_closed():
            return
        self._update_analysis_chip()
        if reset_limit:
            self._loaded_limit = self._page_size
        if not hasattr(self, "_loader_task"):
            from ui.workers import AsyncTask

            self._loader_task = AsyncTask(
                self,
                registry=self.app.background_task_registry,
                label="Pesquisa de movimentos",
            )
            self._loader_task.result.connect(self._apply_loaded_payload)
            self._loader_task.error.connect(self._movement_load_error)
            self._loader_task.finished.connect(self._movement_loader_finished)

        self._load_generation += 1
        generation = self._load_generation
        if self._loader_task.is_running():
            self._pending_load = True
            self._pending_reset_limit = self._pending_reset_limit or reset_limit
            if selected_tx_id is not None:
                self._pending_selected_tx_id = selected_tx_id
            self._pending_force_replace = self._pending_force_replace or force_replace
            # AsyncTask forwards this to sqlite3_interrupt() on the connection
            # owned by the stale search instead of merely ignoring its result.
            self._loader_task.cancel()
            return

        s, e, search_txt, cat, kind, attach = self._filter_query_values()
        revision = self._page_revision()
        append = bool(append and self._next_cursor and revision is not None and revision == self._page_key)
        limit = self._loaded_limit - self.movements_model.rowCount() if append else self._loaded_limit
        self._page_key = None

        background_load = self.repo.transactions_filtered_payload_operation(
            s,
            e,
            search_txt,
            cat,
            kind,
            attachments=attach,
            scope=self._active_scope(),
            limit=limit,
            after=self._next_cursor if append else None,
            include_summary=not append,
            context={
                "revision": revision,
                "append": append,
                "generation": generation,
                "selected_tx_id": selected_tx_id,
                "force_replace": force_replace,
            },
        )

        if force_replace:
            self.table_status.setText("A carregar movimentos…")
        if not self._loader_task.start(background_load):
            self._pending_load = True

    def _selection_to_keep(self, tx_id: Optional[int]) -> list[int]:
        """Rows to select again after a reload.

        A reload that asks for one of the selected rows is the end of a bulk
        action or a refresh, so the others stay selected with it.
        """
        ids = self.selected_ids()
        return ids if tx_id is not None and int(tx_id) in ids else []

    def _select_transaction_row(self, tx_id: Optional[int]) -> None:
        if not tx_id or len(self._selection_to_keep(tx_id)) > 1:
            return
        for row in range(self.movements_model.rowCount()):
            if self.movements_model.transaction_id(row) == int(tx_id):
                idx = self.movements_model.index(row, 1)
                self.table.selectRow(row)
                self.table.scrollTo(idx, QAbstractItemView.PositionAtCenter)
                return

    def open_reimbursements(self) -> None:
        from services.reimbursements import ReimbursementsService
        from ui.reimbursements import ReimbursementsDialog

        dialog = ReimbursementsDialog(
            ReimbursementsService(self.repo), self, source_transaction_id=self.selected_id()
        )
        dialog.changed.connect(self.app.notify_data_changed)
        self._reimbursements_dialog = dialog
        try:
            dialog.exec()
        finally:
            self._reimbursements_dialog = None
            if is_qt_valid(dialog):
                dialog.close()
                dialog.deleteLater()

    def update_export_privacy_labels(self) -> None:
        super().update_export_privacy_labels()
        if hasattr(self, "delete_filter_btn"):
            self._sync_filter_privacy()
            if self.app.theme.privacy and hasattr(self, "table_status"):
                self.table_status.setText("Privacidade ativa")
        if hasattr(self, "analysis_chip"):
            self._update_analysis_chip()
            self._hide_movement_hover()
            # Theme replacement can precede a delayed reload of an inactive page.
            self.movements_model.theme = self.app.theme
            self.table.viewport().update()
            if self.app.theme.privacy:
                self._movement_hover_card.title.clear()
                self._movement_hover_card.details.clear()
                self.detail_text.clear()
            self.row_expansion.sync_content()
            if self.selected_ids():
                self.refresh_detail_panel()
        dialog = getattr(self, "_reimbursements_dialog", None)
        if is_qt_valid(dialog):
            dialog.sync_privacy()

    def selected_ids(self) -> list[int]:
        selected = (
            self.table.selectionModel().selectedRows()
            if self.table.selectionModel()
            else []
        )
        ids: list[int] = []
        if selected:
            for index in selected:
                tx_id = self.movements_model.transaction_id(index.row())
                if tx_id is not None and tx_id not in ids:
                    ids.append(tx_id)
        else:
            tx_id = self.selected_id()
            if tx_id is not None:
                ids.append(tx_id)
        return ids

    def selected_id(self) -> Optional[int]:
        rows = (
            self.table.selectionModel().selectedRows()
            if self.table.selectionModel()
            else []
        )
        if not rows:
            idx = self.table.currentIndex()
            row = idx.row() if idx.isValid() else -1
        else:
            row = rows[0].row()
        if row < 0:
            return None
        return self.movements_model.transaction_id(row)

    def refresh_detail_panel(self) -> None:
        # The current cell outlives a cleared selection; the panel must not.
        chosen = self.table.selectionModel().hasSelection()
        ids = self.selected_ids() if chosen else []
        if hasattr(self, "row_expansion") and self.row_expansion.sync_selection(ids):
            self.detail_panel.hide()
            return
        if not ids:
            self.detail_text.setText(
                "Seleciona um movimento para ver detalhes, anexos, notas e ações rápidas."
            )
            self._show_detail_panel(False)
            return
        if self.app.theme.privacy:
            # Typing not saved yet waits, hidden, for the values to come back.
            if not self.movement_editor.changes():
                self.movement_editor.clear()
        elif self._side_changes_pending(ids):
            # Asked outside the selection signal, which must not open a window.
            QTimer.singleShot(0, self, self._ask_about_side_changes)
            return
        self._show_detail_panel(True)
        self.movement_editor.hide()
        if self.app.theme.privacy:
            self.detail_text.setText("Dados ocultos por privacidade")
            return
        projected = {r["id"]: r for r in self.movements_model._rows} if self._analysis_scope else {}
        if len(ids) > 1:
            total = 0.0
            for tx_id in ids:
                row = projected.get(tx_id) or self.repo.transaction_by_id(tx_id)
                total += safe_float(row["amount"]) if row else 0.0
            self.detail_text.setText(
                f"{len(ids)} movimentos selecionados\n\n"
                f"Total: {eur(total, self.app.theme.privacy)}"
            )
            return
        tx_id = ids[0]
        row = self.repo.transaction_full_by_id(tx_id) or self.repo.transaction_by_id(
            tx_id
        )
        if row is None:
            self.detail_text.setText(
                "O movimento selecionado já não existe. Atualiza a lista."
            )
            return
        meta = self.repo.transaction_meta_ext(tx_id)
        attachments = self.repo.transaction_attachment_names(tx_id)
        splits = self.repo.transaction_splits(tx_id)
        attach_text = (
            "Sem anexos"
            if not attachments
            else ", ".join(attachments[:5])
            + (f" (+{len(attachments) - 5} anexos)" if len(attachments) > 5 else "")
        )
        split_text = (
            "Sem divisão"
            if not splits
            else "; ".join(
                f"{s['category']} {percent(s['percent'])}" for s in splits[:5]
            )
            + (f" (+{len(splits) - 5} partes)" if len(splits) > 5 else "")
        )
        value_label = "Valor"
        part = projected.get(tx_id)
        if part and part["split_contribution"]:
            value_label = "Parte selecionada · " + eur(part["amount"], self.app.theme.privacy) + "\nOriginal"
        # Linked transfers, divided and projected movements have rules of their
        # own: those open in the complete form.
        whole = not (part and part["split_contribution"])
        if whole and not splits and not row_get(row, "transfer_group_id"):
            kind = "income" if safe_float(row_get(row, "amount")) > 0 else "expense"
            self.movement_editor.load(
                row,
                list(self.repo.categories(kind)),
                [str(item["name"]) for item in self.repo.financial_accounts()],
            )
            self.movement_editor.show()
            facts = []
        else:
            facts = [
                str(row_get(row, "description") or ""),
                f"{value_label}: "
                f"{eur(safe_float(row_get(row, 'amount')), self.app.theme.privacy)}",
                f"Categoria: {row_get(row, 'category') or 'Sem categoria'}",
                f"Conta: {row_get(row, 'account') or '—'}",
            ]
        paid = str(row_get(row, "payment_date") or row_get(row, "date") or "")
        bought = str(row_get(row, "purchase_date") or row_get(row, "date") or "")
        facts.append(f"Pagamento: {table_date(paid)}")
        if bought and bought != paid:
            facts.append(f"Compra: {table_date(bought)}")
        for label, value in (
            ("Subcategoria", row_get(row, "subcategory")),
            ("Método", row_get(row, "payment_method")),
            ("Comerciante", row_get(row, "merchant")),
            ("Etiquetas", row_get(row, "tags")),
            ("Estado", meta.get("status")),
            ("Anexos", attach_text if attachments else ""),
            ("Divisão", split_text if splits else ""),
            ("Notas", "" if whole and not splits else row_get(row, "notes")),
        ):
            if str(value or "").strip():
                facts.append(f"{label}: {value}")
        self.detail_text.setText("\n".join(facts))

    def _side_changes_pending(self, ids: list[int]) -> bool:
        editor = self.movement_editor
        return editor.tx_id is not None and ids != [editor.tx_id] and bool(editor.changes())

    def _ask_about_side_changes(self) -> None:
        """Never drop, nor save unasked, what was typed for another movement."""
        if self._asking_side_changes or not is_qt_valid(self):
            return
        ids = self.selected_ids()
        if ids and self._side_changes_pending(ids):
            self._settle_side_changes(ids[0] if len(ids) == 1 else None)
        self.refresh_detail_panel()

    def _settle_side_changes(self, next_id: Optional[int] = None) -> bool:
        editor = self.movement_editor
        if not editor.changes():
            return True
        self._asking_side_changes = True
        try:
            answer = QMessageBox.question(
                self,
                "Alterações por guardar",
                f"Guardar as alterações a «{editor.description.text().strip()}»?",
                QMessageBox.Save | QMessageBox.Discard,
                QMessageBox.Save,
            )
        finally:
            self._asking_side_changes = False
        if answer == QMessageBox.Discard:
            editor.restore()
            return True
        return self.save_side_changes(next_id)

    def save_side_changes(self, next_id: Optional[int] = None) -> bool:
        """Save the panel through the same undoable path as a table edit."""
        editor = self.movement_editor
        updates = editor.changes()
        tx_id = editor.tx_id
        if not updates or tx_id is None:
            return True
        if self.apply_inline_edit(tx_id, updates) is None:
            return False
        editor.clear()
        self.force_refresh_after_save(next_id or tx_id, notify_views=False)
        self.app.statusBar().showMessage("Movimento guardado · Ctrl+Z desfaz", 5000)
        return True

    def prepare_to_leave(self, reason: str = "navigation") -> bool:
        return self._settle_side_changes()

    def _select_transaction_rows(self, tx_ids: list[int]) -> None:
        from PySide6.QtCore import QItemSelectionModel

        ids = {int(x) for x in tx_ids if x}
        if not ids:
            return
        self.table.clearSelection()
        selection = self.table.selectionModel()
        first_index = None
        for row in range(self.movements_model.rowCount()):
            tx_id = self.movements_model.transaction_id(row)
            if tx_id in ids:
                idx = self.movements_model.index(row, 0)
                if selection is not None:
                    selection.select(
                        idx, QItemSelectionModel.Select | QItemSelectionModel.Rows
                    )
                if first_index is None:
                    first_index = self.movements_model.index(row, 1)
        if first_index is not None:
            self.table.scrollTo(first_index, QAbstractItemView.PositionAtCenter)
        self.refresh_detail_panel()

    def _choice_dialog(
        self, title: str, label: str, values: list[str], current: str = ""
    ) -> Optional[str]:
        dialog = QDialog(self)
        dialog.setWindowTitle(title)
        dialog.setMinimumWidth(420)
        dialog.setStyleSheet(self.app.styleSheet())
        form = QFormLayout(dialog)
        combo = QComboBox()
        combo.setEditable(True)
        combo.addItems(values)
        if current:
            combo.setCurrentText(current)
        form.addRow(label, combo)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addWidget(buttons)
        if dialog.exec() == QDialog.Accepted:
            return combo.currentText().strip()
        return None

    def _text_dialog(self, title: str, label: str, current: str = "") -> Optional[str]:
        dialog = QDialog(self)
        dialog.setWindowTitle(title)
        dialog.setMinimumWidth(420)
        dialog.setStyleSheet(self.app.styleSheet())
        form = QFormLayout(dialog)
        text = QLineEdit(current)
        form.addRow(label, text)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addWidget(buttons)
        if dialog.exec() == QDialog.Accepted:
            return text.text().strip()
        return None

    def _attach_dialog_files(
        self, transaction_id: int, paths: list[Path], description: str
    ) -> None:
        failed: list[str] = []
        for path in paths:
            try:
                self.app.document_service.attach_file(
                    transaction_id,
                    path,
                    description,
                )
            except Exception as exc:
                failed.append(path.name)
                log_exception(f"Failed to attach movement document: {path}", exc)
        if failed:
            names = ", ".join(failed[:3])
            extra = "" if len(failed) <= 3 else f" e mais {len(failed) - 3}"
            QMessageBox.warning(
                self,
                APP_TITLE,
                "O movimento foi guardado, mas não foi possível adicionar "
                f"{len(failed)} anexo(s): {names}{extra}.",
            )

    def import_pt_invoice_or_qr(self) -> None:
        """Create a movement pre-filled from a pasted AT QR payload or Portuguese PDF invoice."""
        from PySide6.QtWidgets import QInputDialog
        from services.pt_invoice_parser import parse_at_qr_payload

        qr_text, ok = QInputDialog.getText(
            self,
            "Ler Fatura PT / QR AT",
            "Cola a string do QR Code AT (ex.: A:503504564*B:...*O:42.50)\n"
            "ou deixa em branco para escolher uma fatura PDF:",
        )
        if not ok:
            return
        qr_clean = str(qr_text or "").strip()
        if qr_clean:
            meta = parse_at_qr_payload(qr_clean)
            if meta is None:
                QMessageBox.warning(
                    self,
                    APP_TITLE,
                    "Não foi possível validar o código QR AT (Portaria 195/2020).\n"
                    "Confirma se contém o NIF emitente (A:) e campos separados por '*'.",
                )
                return
            self.app.quick_add(qr_payload=qr_clean)
            return
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "Escolher fatura PDF portuguesa",
            str(Path.home()),
            "Faturas PDF (*.pdf);;Todos os ficheiros (*.*)",
        )
        if file_path:
            self.app.quick_add(invoice_path=Path(file_path))

    def add_transaction(self) -> None:
        dialog = TransactionDialog(self.repo, self.app)
        # BUG-DLG-03: a 0.00 amount reaches the repo and is rejected only
        # after the dialog closed, silently discarding notes and attachments.
        # Caller-side guard: keep the SAME dialog object alive (all form
        # values preserved) and re-exec it until the amount is valid or the
        # user cancels.
        while True:
            if dialog.exec() != QDialog.Accepted:
                return
            data = dialog.extended_data()
            if not data["description"]:
                QMessageBox.warning(self, APP_TITLE, "A descrição é obrigatória.")
                return
            if abs(float(data["amount"])) < 0.01:
                QMessageBox.warning(
                    self,
                    APP_TITLE,
                    "O valor do movimento não pode ser zero. "
                    "Corrige o valor para guardar — os dados preenchidos foram mantidos.",
                )
                continue
            break
        try:
            created_ids = (
                self.app.change_journal_service.run_with_created_transactions(
                    lambda: [
                        self.repo.add_transaction_with_meta(
                            data["date"],
                            data["description"],
                            data["amount"],
                            data["category"],
                            data["account"],
                            data["notes"],
                            tags=data["tags"],
                            merchant=data["merchant"],
                            payment_method=data["payment_method"],
                            subcategory=data["subcategory"],
                            purchase_date=data["purchase_date"],
                            payment_date=data["payment_date"],
                            commit=False,
                        )
                    ],
                    label=f"Novo movimento · {data['description']}",
                    action_type="create",
                )
            )
            tx_id = created_ids[0]
        except Exception as exc:
            log_exception("Failed to create movement and metadata", exc)
            QMessageBox.critical(
                self,
                APP_TITLE,
                "Não foi possível guardar o movimento. Nenhum dado foi aplicado.",
            )
            return
        self._attach_dialog_files(
            tx_id,
            dialog.attachment_paths(),
            "Anexo adicionado ao criar movimento",
        )
        self.app.refresh_undo_actions()
        self.force_refresh_after_save(tx_id)

    def add_transfer(self) -> None:
        from ui.dialogs import TransferDialog

        dialog = TransferDialog(self.repo, self.app)
        if dialog.exec() == QDialog.Accepted:
            data = dialog.extended_data()
            amount = data["amount"]
            date = data["date"]
            source = data["source"]
            dest = data["dest"]

            try:
                created_ids = (
                    self.app.change_journal_service.run_with_created_transactions(
                        lambda: list(
                            self.repo.add_internal_transfer(
                                date,
                                amount,
                                source,
                                dest,
                                commit=False,
                            )
                        ),
                        label=f"Transferência · {source} → {dest}",
                        action_type="transfer",
                    )
                )
            except Exception as exc:
                log_exception("Failed to create journaled internal transfer", exc)
                QMessageBox.critical(
                    self,
                    APP_TITLE,
                    "Não foi possível criar a transferência. Nenhum movimento foi guardado.",
                )
                return
            tx2 = created_ids[-1]
            self.app.refresh_undo_actions()
            self.force_refresh_after_save(tx2)

    def edit_selected(self) -> None:
        ids = self.selected_ids()
        if not ids:
            QMessageBox.information(
                self, APP_TITLE, "Seleciona primeiro um movimento para editar."
            )
            return
        if len(ids) > 1:
            box = QMessageBox(self)
            box.setWindowTitle(APP_TITLE)
            box.setIcon(QMessageBox.Question)
            box.setText(
                f"Estão selecionados {len(ids)} movimentos.\n\n"
                "Pretendes abrir o menu de ações em lote ou editar individualmente o primeiro movimento selecionado?"
            )
            btn_bulk = box.addButton("Ações em Lote", QMessageBox.ActionRole)
            box.addButton("Editar Primeiro", QMessageBox.AcceptRole)
            btn_cancel = box.addButton("Cancelar", QMessageBox.RejectRole)
            box.setDefaultButton(btn_bulk)
            box.exec()
            clicked = box.clickedButton()
            if clicked == btn_cancel:
                return
            elif clicked == btn_bulk:
                self.open_bulk_menu()
                return

        tx_id = ids[0]
        row = self.repo.transaction_by_id(tx_id)
        if row is None:
            QMessageBox.warning(
                self, APP_TITLE, "O movimento selecionado já não existe."
            )
            self.refresh()
            return
        try:
            transfer = self.repo.internal_transfer_by_id(tx_id)
        except (RuntimeError, ValueError) as exc:
            QMessageBox.warning(self, APP_TITLE, str(exc))
            return
        if transfer is not None:
            from ui.dialogs import TransferDialog

            dialog = TransferDialog(self.repo, self.app, transfer=transfer)
            if dialog.exec() != QDialog.Accepted:
                return
            data = dialog.extended_data()
            try:
                applied, _result = self._run_journaled_change(
                    list(transfer["ids"]),
                    lambda: self.repo.update_internal_transfer(
                        transfer["group_id"],
                        data["date"],
                        data["amount"],
                        data["source"],
                        data["dest"],
                        commit=False,
                    ),
                    label=(
                        f"Edição de transferência · {data['source']} → {data['dest']}"
                    ),
                    action_type="edit_transfer",
                )
            except Exception as exc:
                log_exception("Failed to edit linked transfer", exc)
                QMessageBox.critical(
                    self,
                    APP_TITLE,
                    "Não foi possível atualizar a transferência. "
                    "As duas partes foram mantidas sem alterações.",
                )
                return
            if applied:
                self.force_refresh_after_save(int(transfer["ids"][-1]))
            return
        dialog = TransactionDialog(self.repo, self.app, row=row)
        # BUG-DLG-03: same caller-side zero-amount guard as add_transaction —
        # re-exec the SAME dialog (form state preserved) instead of letting a
        # 0.00 amount reach the repo and drop the user's edits.
        while True:
            if dialog.exec() != QDialog.Accepted:
                return
            data = dialog.extended_data()
            if not data["description"]:
                QMessageBox.warning(self, APP_TITLE, "A descrição é obrigatória.")
                return
            if abs(float(data["amount"])) < 0.01:
                QMessageBox.warning(
                    self,
                    APP_TITLE,
                    "O valor do movimento não pode ser zero. "
                    "Corrige o valor para guardar — os dados preenchidos foram mantidos.",
                )
                continue
            break
        category_changed = row["category"] != data["category"]
        if category_changed and self.repo.transaction_splits(tx_id):
            answer = QMessageBox.question(
                self,
                APP_TITLE,
                "Este movimento está dividido por várias categorias. Se mudares a "
                "categoria, a divisão é apagada. Continuar?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if answer != QMessageBox.Yes:
                return

        def apply_edit() -> None:
            self.repo.update_transaction_with_meta(
                tx_id,
                {
                    "date": data["date"],
                    "description": data["description"],
                    "amount": data["amount"],
                    "category": data["category"],
                    "account": data["account"],
                    "notes": data["notes"],
                    "subcategory": data["subcategory"],
                },
                tags=data["tags"],
                merchant=data["merchant"],
                payment_method=data["payment_method"],
                subcategory=data["subcategory"],
                purchase_date=data["purchase_date"],
                payment_date=data["payment_date"],
                commit=False,
            )
            if category_changed:
                self.repo.add_category_rule(
                    data["description"].lower().strip(),
                    data["category"],
                    [],
                    commit=False,
                )

        applied, _result = self._run_journaled_change(
            [tx_id],
            apply_edit,
            label=f"Edição · {data['description']}",
            action_type="edit",
            rule_keywords=[data["description"]] if category_changed else [],
        )
        if not applied:
            return
        if category_changed:
            self._announce_learned_rule(1, data["category"])
        self._attach_dialog_files(
            tx_id,
            dialog.attachment_paths(),
            "Anexo adicionado ao editar movimento",
        )
        # Verify with a direct read, then refresh now and again after the dialog
        # event loop fully returns. This covers both the database and Qt view layers.
        saved = self.repo.transaction_by_id(tx_id)
        if saved is None:
            QMessageBox.warning(
                self, APP_TITLE, "Não consegui reler o movimento guardado."
            )
            return
        self.force_refresh_after_save(tx_id)
        QTimer.singleShot(
            0,
            lambda tx_id=tx_id: self.force_refresh_after_save(
                tx_id, notify_views=False
            ),
        )
        QTimer.singleShot(
            120,
            lambda tx_id=tx_id: self.force_refresh_after_save(
                tx_id, notify_views=False
            ),
        )

    def delete_selected(self) -> None:
        ids = self.selected_ids()
        if len(ids) > 1:
            self.bulk_delete_selected(ids)
            return
        tx_id = ids[0] if ids else None
        if not tx_id:
            QMessageBox.information(
                self, APP_TITLE, "Seleciona primeiro um movimento para eliminar."
            )
            return
        row = self.repo.transaction_by_id(tx_id)
        desc = row["description"] if row else f"ID {tx_id}"
        linked_ids = self.repo.expand_transfer_linked_ids([tx_id])
        linked_note = (
            "\n\nEsta é uma transferência ligada: a saída e a entrada serão "
            "eliminadas em conjunto."
            if len(linked_ids) > 1
            else ""
        )
        reply = QMessageBox.question(
            self,
            APP_TITLE,
            f"Queres mesmo eliminar este movimento?\n\n{desc}{linked_note}\n\n"
            "Também serão removidas as divisões, metadados e anexos associados.",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if reply != QMessageBox.Yes:
            return

        try:
            self.app.change_journal_service.delete_transactions(
                [tx_id],
                label=f"Eliminação · {desc}",
            )
            self.app.document_service.invalidate_audit_cache()
        except Exception as exc:
            log_exception("Failed to delete movement", exc)
            QMessageBox.critical(
                self,
                APP_TITLE,
                "Não foi possível eliminar o movimento. Nenhum dado foi removido.",
            )
            return

        self._close_detail_panel()
        self.force_refresh_after_save(None)
        self.app.statusBar().showMessage(f"«{desc}» eliminado. Ctrl+Z para anular.", 8000)
        self.app.refresh_undo_actions()

    def duplicate_selected(self) -> None:
        tx_id = self.selected_id()
        if not tx_id:
            QMessageBox.information(
                self, APP_TITLE, "Seleciona primeiro um movimento para duplicar."
            )
            return
        row = self.repo.transaction_full_by_id(tx_id)
        if row is None:
            QMessageBox.warning(
                self, APP_TITLE, "Não encontrei o movimento selecionado."
            )
            self.refresh()
            return
        try:
            is_transfer = bool(row_get(row, "transfer_group_id", ""))

            def mutation() -> list[int]:
                if is_transfer:
                    return list(
                        self.repo.duplicate_internal_transfer(tx_id, commit=False)
                    )
                return [self.repo.duplicate_transaction(tx_id, commit=False)]

            created_ids = self.app.change_journal_service.run_with_created_transactions(
                mutation,
                label=(
                    "Duplicação de transferência"
                    if is_transfer
                    else f"Duplicação · {row_get(row, 'description')}"
                ),
                action_type="duplicate_transfer" if is_transfer else "duplicate",
            )
            new_id = created_ids[-1]
        except Exception as exc:
            log_exception("Failed to duplicate movement", exc)
            QMessageBox.critical(
                self,
                APP_TITLE,
                "Não foi possível duplicar o movimento. Nenhuma cópia foi criada.",
            )
            return
        self.app.refresh_undo_actions()
        self.force_refresh_after_save(new_id)

    def open_bulk_menu(self) -> None:
        ids = self.selected_ids()
        if not ids:
            QMessageBox.information(
                self,
                APP_TITLE,
                "Seleciona um ou mais movimentos para usar ações em lote.",
            )
            return
        menu = QMenu(self)
        apply_menu_theme(menu, self.app.theme)
        cat_action = menu.addAction(f"Alterar categoria ({len(ids)})")
        account_action = menu.addAction(f"Alterar conta ({len(ids)})")
        tags_action = menu.addAction(f"Adicionar etiquetas ({len(ids)})")
        reviewed_action = menu.addAction(f"Marcar como revisto ({len(ids)})")
        rules_action = menu.addAction(f"Aplicar regras aos selecionados ({len(ids)})")
        menu.addSeparator()
        delete_action = menu.addAction(f"Eliminar selecionados ({len(ids)})")
        action = menu.exec(QCursor.pos())
        if action == cat_action:
            self.bulk_update_category(ids)
        elif action == account_action:
            self.bulk_update_account(ids)
        elif action == tags_action:
            self.bulk_add_tags(ids)
        elif action == reviewed_action:
            applied, count = self._run_journaled_change(
                ids,
                lambda: self.repo.mark_transactions_reviewed(ids, commit=False),
                label=lambda value: f"Marcar como revisto · {value} movimento(s)",
            )
            if not applied:
                return
            self.force_refresh_after_save(ids[0] if ids else None)
            self.table_status.setText(f"{count} movimento(s) marcados como revistos.")
        elif action == rules_action:
            self.apply_rules_to_ids(ids)
        elif action == delete_action:
            self.bulk_delete_selected(ids)

    def bulk_update_category(self, ids: list[int]) -> None:
        category = self._choice_dialog(
            "Alterar categoria", "Nova categoria", self.repo.categories() or ["Outros"]
        )
        if not category:
            return

        splits_map = getattr(self.repo, "transaction_splits_by_ids", None)
        split_tx_ids = []
        if callable(splits_map):
            try:
                split_dict = splits_map(ids)
                split_tx_ids = [tid for tid, splits in split_dict.items() if splits]
            except Exception as exc:
                log_exception("Error checking transaction splits", exc)

        target_ids = list(ids)
        if split_tx_ids:
            box = QMessageBox(self)
            box.setWindowTitle(APP_TITLE)
            box.setIcon(QMessageBox.Warning)
            box.setText(
                f"Dos {len(ids)} movimentos selecionados, {len(split_tx_ids)} possuem "
                "divisões detalhadas de categorias (splits).\n\n"
                "Ao alterar a categoria em lote, as divisões desses movimentos serão removidas.\n\n"
                "Como pretendes proceder?"
            )
            btn_all = box.addButton("Remover divisões e alterar todos", QMessageBox.AcceptRole)
            btn_skip = box.addButton("Ignorar movimentos com divisões", QMessageBox.ActionRole)
            btn_cancel = box.addButton("Cancelar", QMessageBox.RejectRole)
            box.setDefaultButton(btn_skip)
            box.exec()

            clicked = box.clickedButton()
            if clicked == btn_cancel:
                return
            elif clicked == btn_skip:
                target_ids = [tid for tid in ids if tid not in split_tx_ids]
                if not target_ids:
                    QMessageBox.information(
                        self,
                        APP_TITLE,
                        "Todos os movimentos selecionados possuem divisões. Nenhuma alteração foi efetuada.",
                    )
                    return
            elif clicked == btn_all:
                target_ids = list(ids)
            else:
                return

        def apply_category_change() -> int:
            # Learn the same rules only if the whole bulk edit can be committed.
            for tx_id in target_ids:
                tx = self.repo.transaction_by_id(tx_id)
                if tx and tx["category"] != category:
                    self.repo.add_category_rule(
                        tx["description"].lower().strip(),
                        category,
                        [],
                        commit=False,
                    )
            return self.repo.update_transactions_category(
                target_ids,
                category,
                commit=False,
            )

        learned = {
            str(tx["description"] or "").strip().lower()
            for tx in map(self.repo.transaction_by_id, target_ids)
            if tx and tx["category"] != category
        }
        applied, count = self._run_journaled_change(
            target_ids,
            apply_category_change,
            label=lambda value: f"Categoria em lote · {value} movimento(s)",
            rule_keywords=learned,
        )
        if not applied:
            return
        self._announce_learned_rule(len(learned), category)
        self.force_refresh_after_save(target_ids[0] if target_ids else None)
        self.table_status.setText(
            f"{count} movimento(s) atualizados para categoria {category}."
        )

    def bulk_update_account(self, ids: list[int]) -> None:
        account = choose_account(self, self.repo, "Alterar conta")
        if not account:
            return
        applied, count = self._run_journaled_change(
            ids,
            lambda: self.repo.update_transactions_account(
                ids,
                account,
                commit=False,
            ),
            label=lambda value: f"Conta em lote · {value} movimento(s)",
        )
        if not applied:
            return
        self.force_refresh_after_save(ids[0] if ids else None)
        self.table_status.setText(
            f"{count} movimento(s) atualizados para conta {account}."
        )

    def bulk_add_tags(self, ids: list[int]) -> None:
        tags = self._text_dialog(
            "Adicionar etiquetas", "Etiquetas separadas por vírgula"
        )
        if not tags:
            return
        applied, count = self._run_journaled_change(
            ids,
            lambda: self.repo.add_tags_to_transactions(ids, tags, commit=False),
            label=lambda value: f"Etiquetas em lote · {value} movimento(s)",
        )
        if not applied:
            return
        self.force_refresh_after_save(ids[0] if ids else None)
        self.table_status.setText(f"Etiquetas adicionadas a {count} movimento(s).")

    def bulk_delete_selected(self, ids: Optional[list[int]] = None) -> None:
        ids = ids or self.selected_ids()
        if not ids:
            QMessageBox.information(
                self, APP_TITLE, "Seleciona movimentos para eliminar."
            )
            return

        expand = getattr(self.repo, "expand_transfer_linked_ids", None)
        all_ids = list(ids)
        if callable(expand):
            try:
                all_ids = list(dict.fromkeys(int(x) for x in expand(ids) if int(x or 0) > 0))
            except Exception as exc:
                log_exception("Error expanding transfer linked ids", exc)
                all_ids = list(ids)

        extra_counterparts = len(all_ids) - len(ids)
        if extra_counterparts > 0:
            msg = (
                f"Queres mesmo eliminar {len(all_ids)} movimento(s)?\n\n"
                f"⚠️ Atenção: A seleção inclui transferências entre contas. "
                f"Serão eliminadas {extra_counterparts} contraparte(s) associada(s) "
                "para manter a integridade dos saldos das contas.\n\n"
                "Também serão removidas divisões, metadados e anexos associados."
            )
        else:
            msg = (
                f"Queres mesmo eliminar {len(ids)} movimento(s)?\n\n"
                "Também serão removidas divisões, metadados e anexos associados."
            )

        reply = QMessageBox.question(
            self,
            APP_TITLE,
            msg,
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if reply != QMessageBox.Yes:
            return
        try:
            _removed, preserved_files = (
                self.app.change_journal_service.delete_transactions(
                    all_ids,
                    label=f"Eliminação em lote · {len(all_ids)} movimento(s)",
                )
            )
            self.app.document_service.invalidate_audit_cache()
        except (ValueError, RuntimeError) as exc:
            log_exception("Validation error deleting selected movements", exc)
            QMessageBox.warning(
                self,
                APP_TITLE,
                f"Não foi possível eliminar os movimentos selecionados:\n\n{exc}",
            )
            return
        except Exception as exc:
            log_exception("Failed to delete selected movements", exc)
            QMessageBox.critical(
                self,
                APP_TITLE,
                "Não foi possível eliminar a seleção. Nenhum movimento foi removido.",
            )
            return

        self.force_refresh_after_save(None)
        self.table_status.setText(
            f"{_removed} movimento(s) eliminados · "
            f"{preserved_files} anexo(s) protegido(s) para desfazer."
        )
        self.app.refresh_undo_actions()

    def apply_rules_to_ids(self, ids: list[int]) -> None:
        if not ids:
            return
        applied, count = self._run_journaled_change(
            ids,
            lambda: self.repo.apply_category_rules_to_transactions(
                ids,
                commit=False,
            ),
            label=lambda value: f"Regras de categoria · {value} movimento(s)",
            journal_when=lambda value: bool(value),
        )
        if not applied:
            return
        self.force_refresh_after_save(ids[0])
        self.table_status.setText(f"Regras aplicadas: {count} movimento(s) alterados.")

    def apply_rules_to_current_scope(self) -> None:
        ids = self.selected_ids()
        scope = "selecionados"
        if not ids:
            ids = [int(row_get(r, "id")) for r in self.rows()]
            scope = "filtrados"
        if not ids:
            QMessageBox.information(
                self, APP_TITLE, "Não há movimentos para aplicar regras."
            )
            return
        reply = QMessageBox.question(
            self,
            APP_TITLE,
            f"Aplicar regras de categorização aos {len(ids)} movimentos {scope}?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if reply != QMessageBox.Yes:
            return
        self.apply_rules_to_ids(ids)

    def open_rule_manager(self) -> None:
        from ui.rule_manager_dialog import CategoryRuleManagerDialog

        scoped_ids = self.selected_ids()
        if not scoped_ids:
            scoped_ids = [int(row_get(r, "id")) for r in self.rows() if row_get(r, "id")]
        dialog = CategoryRuleManagerDialog(
            self.repo,
            self,
            scoped_tx_ids=scoped_ids,
            change_journal_service=getattr(self.app, "change_journal_service", None),
        )
        try:
            dialog.exec()
            if dialog.applied_count > 0:
                if callable(getattr(self.app, "refresh_undo_actions", None)):
                    self.app.refresh_undo_actions()
                self.app.notify_data_changed(
                    f"Regras aplicadas: {dialog.applied_count} movimento(s) recategorizados."
                )
        finally:
            dialog.deleteLater()

    def review_duplicates(self) -> None:
        rows = self.repo.possible_duplicates()
        if not rows:
            QMessageBox.information(
                self, APP_TITLE, "Não encontrei duplicados prováveis."
            )
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Possíveis duplicados")
        dialog.setMinimumSize(760, 420)
        dialog.setStyleSheet(self.app.styleSheet())
        layout = QVBoxLayout(dialog)
        hint = QLabel(
            "Seleciona um grupo para filtrar e rever os movimentos envolvidos. A app não elimina nada automaticamente."
        )
        hint.setObjectName("Subtle")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        table = QTableWidget(0, 7)
        table.setProperty("columnPersistenceId", "movements.duplicate_review")
        table.setHorizontalHeaderLabels(
            ["Confiança", "Data", "Descrição", "Valor", "Categoria", "Qtd.", "IDs"]
        )
        table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        table.horizontalHeader().setSectionResizeMode(6, QHeaderView.Stretch)
        table.setSelectionBehavior(QTableWidget.SelectRows)
        table.setSelectionMode(QTableWidget.SingleSelection)
        table.setAlternatingRowColors(True)
        table.verticalHeader().setVisible(False)
        table.setRowCount(len(rows))
        for row, r in enumerate(rows):
            vals = [
                str(row_get(r, "confidence") or "provável").capitalize(),
                table_date(row_get(r, "date_key")),
                row_get(r, "description"),
                eur(safe_float(row_get(r, "amount_key")), self.app.theme.privacy),
                row_get(r, "category"),
                row_get(r, "count"),
                row_get(r, "ids"),
            ]
            for col, val in enumerate(vals):
                item = QTableWidgetItem(str(val))
                if col in (3, 5):
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                if col == 0:
                    confidence = str(row_get(r, "confidence") or "").casefold()
                    item.setForeground(
                        self.ink(
                            RED
                            if confidence == "certa"
                            else ORANGE
                            if confidence == "provável"
                            else "#B7791F"
                        )
                    )
                table.setItem(row, col, item)
        layout.addWidget(table, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.Open | QDialogButtonBox.Close)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        table.doubleClicked.connect(lambda *_: dialog.accept())
        if dialog.exec() != QDialog.Accepted:
            return
        current = table.currentRow()
        if current < 0:
            return
        ids_text = table.item(current, 6).text() if table.item(current, 6) else ""
        ids = [int(x) for x in ids_text.split(",") if x.strip().isdigit()]
        if not ids:
            return
        self.period.setCurrentText("Tudo")
        self.refresh()
        self._select_transaction_rows(ids)

    def open_selected_in_splitter(self) -> None:
        tx_id = self.selected_id()
        if not tx_id:
            QMessageBox.information(self, APP_TITLE, "Seleciona primeiro um movimento.")
            return
        self.app.goto("divisao")
        page = self.app.pages.get("divisao")
        if page is not None and hasattr(page, "tx"):
            try:
                page.reload_transactions()
                if not page.select_transaction(tx_id):
                    self.app.statusBar().showMessage(
                        "Só as despesas podem ser divididas por categorias.", 6000
                    )
            except Exception as exc:
                log_exception("Failed to open movement in smart splitter", exc)

    def open_table_menu(self, pos: QPointF) -> None:
        if self.movements_model.rowCount() == 0:
            return
        if self.selected_id() is None:
            index = self.table.indexAt(
                pos.toPoint() if hasattr(pos, "toPoint") else pos
            )
            if index.isValid():
                self.table.selectRow(index.row())
            else:
                return
        if self.selected_id() is None:
            return
        menu = QMenu(self)
        apply_menu_theme(menu, self.app.theme)
        expand_action = menu.addAction(self.row_expansion.button.text())
        expand_action.setEnabled(self.row_expansion.button.isEnabled())
        edit_action = menu.addAction("Editar movimento")
        duplicate_action = menu.addAction("Duplicar movimento")
        attach_action = menu.addAction("Anexar fatura/documento")
        split_action = menu.addAction("Dividir por categorias")
        owed_action = menu.addAction("Alguém me deve parte…")
        bulk_action = menu.addAction("Ações em lote")
        delete_action = menu.addAction("Eliminar movimento")
        action = menu.exec(
            self.table.viewport().mapToGlobal(
                pos.toPoint() if hasattr(pos, "toPoint") else pos
            )
        )
        if action == expand_action:
            self.row_expansion.toggle()
        elif action == edit_action:
            self.edit_selected()
        elif action == duplicate_action:
            self.duplicate_selected()
        elif action == attach_action:
            self.attach_to_selected()
        elif action == split_action:
            self.open_selected_in_splitter()
        elif action == owed_action:
            self.share_selected()
        elif action == bulk_action:
            self.open_bulk_menu()
        elif action == delete_action:
            self.delete_selected()

    def share_selected(self) -> None:
        """Remember that somebody owes a part of the selected expense."""
        from services.reimbursements import ReimbursementsService

        tx_id = self.selected_id()
        row = self.repo.transaction_by_id(tx_id) if tx_id else None
        if row is None or safe_float(row["amount"]) >= 0:
            QMessageBox.information(self, APP_TITLE, "Seleciona primeiro uma despesa.")
            return
        service = ReimbursementsService(self.repo)
        answer = ask_who_owes(self.app, safe_float(row["amount"]), service.known_people())
        if answer is None:
            return
        name, amount = answer
        try:
            service.create(int(tx_id), amount, counterpart=name, label=str(row["description"]))
        except (ValueError, RuntimeError) as exc:
            QMessageBox.warning(self, APP_TITLE, str(exc))
            return
        self.app.notify_data_changed(f"{name} deve-te {eur(amount, self.app.theme.privacy)}.")

    def attach_to_selected(self) -> None:
        tx_id = self.selected_id()
        if not tx_id:
            QMessageBox.information(self, APP_TITLE, "Seleciona primeiro um movimento.")
            return
        files, _ = QFileDialog.getOpenFileNames(
            self,
            "Escolher faturas/anexos",
            str(Path.home()),
            self.app.document_service.file_dialog_filter(),
        )
        if not files:
            return
        accepted = 0
        rejected: list[str] = []
        for f in files:
            path = Path(f)
            try:
                self.app.document_service.attach_file(
                    tx_id,
                    path,
                    "Anexo adicionado na interface Liquid Glass",
                )
            except Exception as exc:
                rejected.append(f"{path.name}: {exc}")
                log_exception(f"Failed to attach document {path}", exc)
            else:
                accepted += 1
        if accepted:
            QMessageBox.information(
                self,
                APP_TITLE,
                f"{accepted} anexo(s) associado(s) ao movimento.",
            )
            self.force_refresh_after_save(tx_id)
        if rejected:
            QMessageBox.warning(
                self,
                APP_TITLE,
                "Alguns ficheiros foram recusados por segurança:\n\n"
                + "\n".join(rejected[:6]),
            )

    def export_csv(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Exportar CSV",
            str(Path.home() / "movimentos_filtrados.csv"),
            "CSV (*.csv)",
        )
        if not path:
            return
        try:
            rows = self.repo.iter_filtered_export(
                *self._filter_query_values(), scope=self._active_scope()
            )
            # Replace only a fully written file, even if a later row fails.
            with tempfile.TemporaryDirectory(dir=Path(path).parent) as staging:
                target = Path(staging) / "export.csv"
                self._write_movements_csv(target, rows)
                os.replace(target, path)
            QMessageBox.information(self, APP_TITLE, f"Exportado para:\n{path}")
        except PermissionError as exc:
            log_exception(f"Ficheiro CSV bloqueado ou sem permissão em {path}", exc)
            QMessageBox.critical(
                self,
                "Ficheiro em Uso",
                f"Erro ao exportar CSV:\nNão foi possível gravar '{Path(path).name}'. O ficheiro está aberto noutro programa (ex.: Excel). Feche o ficheiro e tente novamente.",
            )
        except Exception as exc:
            log_exception(f"Falha ao exportar CSV para {path}", exc)
            QMessageBox.critical(self, APP_TITLE, f"Erro ao exportar CSV:\n{exc}")

    def _write_movements_csv(self, path: Path, rows: Iterable[Any]) -> None:
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f, delimiter=";")
            writer.writerow(
                [
                    "id",
                    "data_pagamento",
                    "data_compra",
                    "descricao",
                    "categoria",
                    "subcategoria",
                    "metodo",
                    "conta",
                    "valor",
                    "etiquetas",
                    "comerciante",
                    "notas",
                    "anexos",
                ] + (["data_analise", "valor_original"] if self._analysis_scope else [])
            )
            for r in rows:
                writer.writerow(
                    csv_decimal_row(privacy_export_row(
                        [
                            row_get(r, "id"),
                            row_get(r, "payment_date") or row_get(r, "date"),
                            row_get(r, "purchase_date") or row_get(r, "date"),
                            row_get(r, "description"),
                            row_get(r, "category"),
                            row_get(r, "subcategory"),
                            row_get(r, "payment_method"),
                            row_get(r, "account"),
                            row_get(r, "amount"),
                            row_get(r, "tags"),
                            row_get(r, "merchant"),
                            row_get(r, "notes"),
                            row_get(r, "attachment_count", 0),
                        ] + ([r["financial_date"], r["original_amount"]] if self._analysis_scope else []),
                        [
                            "id",
                            "date",
                            "date",
                            "description",
                            "category",
                            "subcategory",
                            "method",
                            "account",
                            "amount",
                            "tags",
                            "merchant",
                            "notes",
                            "attachments",
                        ] + (["date", "amount"] if self._analysis_scope else []),
                        self.app.theme.privacy,
                    ))
                )

    def export_pdf(self, *, run_async: bool = False) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Exportar PDF",
            str(Path.home() / "movimentos_filtrados.pdf"),
            "PDF (*.pdf)",
        )
        if not path:
            return

        try:
            # SEC-EXP-03: Test file writability on Windows before QPrinter rendering
            with open(path, "ab"):
                pass

            if run_async:
                self._start_async_pdf_export(path)
                return

            with busy_cursor():
                export_movements_to_pdf_file(
                    self.rows(),
                    path,
                    privacy=self.app.theme.privacy,
                )
            QMessageBox.information(self, "Sucesso", f"Relatório PDF guardado em:\n{path}")
        except PermissionError as exc:
            log_exception(f"Ficheiro PDF bloqueado ou sem permissão em {path}", exc)
            QMessageBox.critical(
                self,
                "Ficheiro em Uso",
                f"Não foi possível gravar '{Path(path).name}'. O ficheiro está aberto noutro programa (ex.: leitor de PDF). Feche o ficheiro e tente novamente.",
            )
        except Exception as exc:
            log_exception(f"Falha ao exportar PDF para {path}", exc)
            QMessageBox.critical(self, APP_TITLE, f"Erro ao exportar PDF:\n{exc}")

    def _start_async_pdf_export(self, path: str) -> None:
        """Execute PDF rendering in background via AsyncTask to prevent GUI hang (SEC-EXP-04)."""
        if not hasattr(self, "_pdf_task") or self._pdf_task is None:
            from ui.workers import AsyncTask

            self._pdf_task = AsyncTask(
                self,
                registry=self.app.background_task_registry,
                label="Exportação de PDF de movimentos",
            )
            self._pdf_task.result.connect(self._on_pdf_export_success)
            self._pdf_task.error.connect(self._on_pdf_export_error)

        if self._pdf_task.is_running():
            QMessageBox.warning(
                self,
                APP_TITLE,
                "Já existe uma exportação de PDF em curso. Aguarde a sua conclusão.",
            )
            return

        self._pending_pdf_path = path
        op = AsyncPdfExporter(
            self.rows(),
            path,
            privacy=self.app.theme.privacy,
        )
        self._pdf_task.start(op)

    def _on_pdf_export_success(self, target_path: Any) -> None:
        p = target_path or getattr(self, "_pending_pdf_path", "")
        QMessageBox.information(self, "Sucesso", f"Relatório PDF guardado em:\n{p}")

    def _on_pdf_export_error(self, err_msg: str) -> None:
        p = getattr(self, "_pending_pdf_path", "")
        if "PermissionError" in err_msg or "bloqueado" in err_msg.lower() or "permission denied" in err_msg.lower():
            QMessageBox.critical(
                self,
                "Ficheiro em Uso",
                f"Não foi possível gravar '{Path(p).name}'. O ficheiro está aberto noutro programa (ex.: leitor de PDF). Feche o ficheiro e tente novamente.",
            )
        else:
            QMessageBox.critical(self, APP_TITLE, f"Erro ao exportar PDF:\n{err_msg}")

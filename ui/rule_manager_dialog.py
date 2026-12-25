"""Auto-Categorization Rule Manager Dialog with Read-Only Dry-Run Preview & Undoable Apply."""

from __future__ import annotations

from typing import Any, Optional, Sequence

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QVBoxLayout,
    QWidget,
)

from ui.core import theme_for_widget
from ui.core.smart_table import SmartTableWidgetItem as QTableWidgetItem
from ui.core.widgets import LiquidSheetDialog
from utils.helpers import APP_TITLE, GREEN, eur, row_get, safe_float


class CategoryRuleManagerDialog(LiquidSheetDialog):
    CONFIRM_ESCAPE = False  # Each rule is saved on its own.
    """Manage auto-categorization rules with live read-only Dry-Run preview before DB mutation."""

    SHOW_SHEET_TITLE = False

    def __init__(
        self,
        repo: Any,
        parent: Optional[QWidget] = None,
        *,
        scoped_tx_ids: Optional[Sequence[int]] = None,
        change_journal_service: Any = None,
    ) -> None:
        host = parent.window() if parent is not None else None
        super().__init__(
            host,
            theme_provider=lambda: theme_for_widget(host),
        )
        self.repo = repo
        self._scoped_tx_ids = [int(x) for x in (scoped_tx_ids or [])]
        self._change_journal_service = change_journal_service
        self._last_preview: list[dict[str, Any]] = []
        self.applied_count: int = 0
        self.setObjectName("CategoryRuleManagerDialog")
        self.setWindowTitle("Gestor de Regras Automáticas · Dry-Run")
        self.setModal(True)
        if host is not None:
            self.setStyleSheet(host.styleSheet())

        self.sheet.setMinimumSize(820, 620)
        self.sheet.setMaximumSize(1040, 760)

        # AGENTS.md Rule 3: attach to LiquidSheetDialog via set_content_layout, never QVBoxLayout(self)
        self.content_layout = QVBoxLayout()
        self.content_layout.setContentsMargins(0, 0, 0, 0)
        self.content_layout.setSpacing(10)
        self.set_content_layout(self.content_layout)

        heading = QLabel("⚙️ Gestor de Regras Automáticas (Pré-visualização Dry-Run)")
        heading.setObjectName("SectionTitle")
        self.content_layout.addWidget(heading)

        intro = QLabel(
            "Cria, testa e elimina regras de categorização por palavra-chave. "
            "O modo Dry-Run mostra exatamente que movimentos mudam antes de gravar na base de dados."
        )
        intro.setObjectName("Subtle")
        intro.setWordWrap(True)
        self.content_layout.addWidget(intro)

        # Add / Update rule bar
        add_row = QHBoxLayout()
        add_row.setSpacing(8)
        self.keyword_input = QLineEdit()
        self.keyword_input.setPlaceholderText("Palavra-chave (ex.: Pingo Doce, EDP, Netflix…)")
        self.keyword_input.setMinimumHeight(38)
        self.category_combo = QComboBox()
        self.category_combo.setMinimumHeight(38)
        self.category_combo.setMinimumWidth(190)
        try:
            cats = list(self.repo.categories())
        except Exception:
            cats = []
        self.category_combo.addItems(cats or ["Outros"])
        self.add_rule_btn = QPushButton("＋ Guardar regra")
        self.add_rule_btn.setObjectName("Primary")
        self.add_rule_btn.setMinimumHeight(38)
        self.delete_rule_btn = QPushButton("Eliminar regra")
        self.delete_rule_btn.setObjectName("Danger")
        self.delete_rule_btn.setMinimumHeight(38)
        add_row.addWidget(self.keyword_input, 1)
        add_row.addWidget(self.category_combo)
        add_row.addWidget(self.add_rule_btn)
        add_row.addWidget(self.delete_rule_btn)
        self.content_layout.addLayout(add_row)

        # Existing rules table
        self.rules_table = QTableWidget(0, 4)
        self.rules_table.setObjectName("CategoryRulesTable")
        self.rules_table.setHorizontalHeaderLabels(
            ["ID", "Palavra-chave", "Categoria destino", "Impacto (Dry-Run)"]
        )
        self.rules_table.setColumnHidden(0, True)
        r_hdr = self.rules_table.horizontalHeader()
        r_hdr.setMinimumSectionSize(115)
        self.rules_table.setColumnWidth(1, 250)
        self.rules_table.setColumnWidth(2, 220)
        self.rules_table.setColumnWidth(3, 180)
        r_hdr.setStretchLastSection(True)
        self.rules_table.verticalHeader().setVisible(False)
        self.rules_table.setAlternatingRowColors(True)
        self.rules_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.rules_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.rules_table.setMinimumHeight(165)
        self.content_layout.addWidget(self.rules_table)

        # Dry-Run preview toolbar
        preview_bar = QHBoxLayout()
        preview_bar.setSpacing(8)
        self.scope_combo = QComboBox()
        self.scope_combo.setMinimumHeight(36)
        self.scope_combo.addItem("Todos os movimentos da base de dados", "all")
        if self._scoped_tx_ids:
            self.scope_combo.addItem(
                f"Apenas movimentos selecionados/filtrados ({len(self._scoped_tx_ids)})",
                "scoped",
            )
            self.scope_combo.setCurrentIndex(1)
        self.preview_btn = QPushButton("🔍 Simular Dry-Run")
        self.preview_btn.setObjectName("Secondary")
        self.preview_btn.setMinimumHeight(36)
        self.preview_summary = QLabel()
        self.preview_summary.setObjectName("Subtle")
        self.preview_summary.setWordWrap(True)
        preview_bar.addWidget(QLabel("Âmbito:"))
        preview_bar.addWidget(self.scope_combo)
        preview_bar.addWidget(self.preview_btn)
        preview_bar.addStretch(1)
        self.content_layout.addLayout(preview_bar)
        self.content_layout.addWidget(self.preview_summary)

        # Dry-Run diff table
        self.preview_table = QTableWidget(0, 5)
        self.preview_table.setObjectName("CategoryRulesPreviewTable")
        self.preview_table.setHorizontalHeaderLabels(
            ["Data", "Descrição", "Valor", "Categoria atual", "Nova categoria"]
        )
        p_hdr = self.preview_table.horizontalHeader()
        p_hdr.setMinimumSectionSize(105)
        for col, width in enumerate((105, 255, 110, 160, 165)):
            self.preview_table.setColumnWidth(col, width)
        p_hdr.setStretchLastSection(True)
        self.preview_table.verticalHeader().setVisible(False)
        self.preview_table.setAlternatingRowColors(True)
        self.preview_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.preview_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.preview_table.setMinimumHeight(190)
        self.content_layout.addWidget(self.preview_table, 1)

        # Footer action buttons
        footer = QHBoxLayout()
        footer.setSpacing(8)
        self.apply_btn = QPushButton("✅ Aplicar alterações (com Desfazer)")
        self.apply_btn.setObjectName("Primary")
        self.apply_btn.setMinimumHeight(38)
        self.close_btn = QPushButton("Fechar")
        self.close_btn.setObjectName("Secondary")
        self.close_btn.setMinimumHeight(38)
        footer.addStretch(1)
        footer.addWidget(self.apply_btn)
        footer.addWidget(self.close_btn)
        # Outside the scrolling body, so the actions stay visible.
        self.sheet_layout.addLayout(footer)

        self.add_rule_btn.clicked.connect(self._add_rule)
        self.delete_rule_btn.clicked.connect(self._delete_selected_rule)
        self.preview_btn.clicked.connect(self.run_dry_run_preview)
        self.scope_combo.currentIndexChanged.connect(lambda _i: self.run_dry_run_preview())
        self.keyword_input.textChanged.connect(lambda _t: self.run_dry_run_preview())
        self.category_combo.currentIndexChanged.connect(lambda _i: self.run_dry_run_preview())
        self.apply_btn.clicked.connect(self.apply_rules_now)
        self.close_btn.clicked.connect(self.accept)

        self._reload_rules()
        self.run_dry_run_preview()

    def _active_tx_ids(self) -> Optional[list[int]]:
        if self.scope_combo.currentData() == "scoped" and self._scoped_tx_ids:
            return list(self._scoped_tx_ids)
        return None

    def _reload_rules(self) -> None:
        try:
            rules = list(self.repo.category_rules())
        except Exception:
            rules = []
        tx_ids = self._active_tx_ids()
        self.rules_table.setRowCount(len(rules))
        for idx, rule in enumerate(rules):
            rid = int(row_get(rule, "id", 0) or 0)
            kw = str(row_get(rule, "keyword", "") or "")
            cat = str(row_get(rule, "category", "") or "")
            try:
                hits = self.repo.preview_category_rules(
                    tx_ids, keyword=kw, category=cat, limit=250
                )["changed_count"]
            except Exception:
                hits = 0
            vals = [str(rid), kw, cat, f"{hits} movimento(s)"]
            for col, val in enumerate(vals):
                item = QTableWidgetItem(val)
                if col == 3:
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                self.rules_table.setItem(idx, col, item)

    def _add_rule(self) -> None:
        kw = self.keyword_input.text().strip()
        cat = self.category_combo.currentText().strip()
        if not kw:
            QMessageBox.warning(
                self,
                APP_TITLE,
                "Indica uma palavra-chave para criar ou atualizar a regra.",
            )
            self.keyword_input.setFocus()
            return
        self.repo.add_category_rule(kw, cat, [])
        self.keyword_input.clear()
        self._reload_rules()
        self.run_dry_run_preview()

    def _delete_selected_rule(self) -> None:
        row = self.rules_table.currentRow()
        if row < 0:
            return
        id_item = self.rules_table.item(row, 0)
        if id_item is None:
            return
        try:
            rule_id = int(id_item.text())
        except ValueError:
            return
        self.repo.delete_category_rule(rule_id)
        self._reload_rules()
        self.run_dry_run_preview()

    def run_dry_run_preview(self) -> list[dict[str, Any]]:
        """Execute a strictly read-only Dry-Run preview of rule matches."""
        tx_ids = self._active_tx_ids()
        draft_kw = self.keyword_input.text().strip()
        draft_cat = self.category_combo.currentText().strip()
        if draft_kw:
            preview = self.repo.preview_category_rules(
                tx_ids, keyword=draft_kw, category=draft_cat, limit=400, sample_limit=400
            )
            mode_note = f"Simulação rascunho («{draft_kw}» → {draft_cat})"
        else:
            preview = self.repo.preview_category_rules(tx_ids, limit=400, sample_limit=400)
            mode_note = "Todas as regras guardadas"
        # Only the rows actually shown as changes may be applied or journalled.
        matches = [row for row in preview["sample_rows"] if row["will_change"]]
        self._last_preview = list(matches)
        if preview["changed_count"] > len(matches):
            mode_note += f" · {len(matches)} de {preview['changed_count']} alterações"

        theme = theme_for_widget(self)
        privacy = bool(getattr(theme, "privacy", False))
        self.preview_table.setRowCount(len(matches))
        for idx, item in enumerate(matches):
            vals = [
                "•••" if privacy else str(item.get("date") or "")[:10],
                "Dados ocultos" if privacy else str(item.get("description") or ""),
                eur(safe_float(item.get("amount")), privacy),
                str(item.get("old_category") or ""),
                f"→ {item.get('new_category') or ''}",
            ]
            for col, val in enumerate(vals):
                cell = QTableWidgetItem(val)
                if col == 2:
                    cell.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                if col == 4:
                    cell.setForeground(QColor(GREEN))
                    font = cell.font()
                    font.setBold(True)
                    cell.setFont(font)
                self.preview_table.setItem(idx, col, cell)

        if not matches:
            self.preview_summary.setText(
                f"Dry-Run ({mode_note}): 0 movimentos alterados — base de dados intacta."
            )
        else:
            self.preview_summary.setText(
                f"Dry-Run ({mode_note}): {len(matches)} movimento(s) prontos a recategorizar "
                "(nenhuma alteração gravada até clicares em «Aplicar alterações»)."
            )
        # Apply button only enabled when saved rules (no unsaved draft) have pending changes
        self.apply_btn.setEnabled(bool(matches) and not bool(draft_kw))
        if draft_kw:
            self.apply_btn.setToolTip(
                "Guarda primeiro a regra rascunho acima («＋ Guardar regra») para a aplicar."
            )
        else:
            self.apply_btn.setToolTip(
                "Aplica todas as regras guardadas aos movimentos listados (reversível com Ctrl+Z)."
            )
        return self._last_preview

    def apply_rules_now(self) -> int:
        """Apply saved category rules to the previewed transaction IDs with ChangeJournal undo support."""
        if not self._last_preview:
            return 0
        target_ids = [int(item["id"]) for item in self._last_preview]

        def _do_apply() -> int:
            return int(
                self.repo.apply_category_rules_to_transactions(
                    target_ids,
                    commit=(self._change_journal_service is None),
                )
            )

        if self._change_journal_service is not None and hasattr(
            self._change_journal_service, "run_with_snapshot"
        ):
            count = int(
                self._change_journal_service.run_with_snapshot(
                    target_ids,
                    _do_apply,
                    label=lambda value: f"Regras automáticas · {value} movimento(s)",
                    action_type="bulk_edit",
                    journal_when=lambda value: bool(value),
                )
                or 0
            )
        else:
            count = _do_apply()

        self.applied_count += count
        self._reload_rules()
        self.run_dry_run_preview()
        return count


__all__ = ["CategoryRuleManagerDialog"]

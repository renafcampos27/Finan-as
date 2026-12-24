"""An optional, single expanded movement without a synthetic model row."""

from __future__ import annotations

import html
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QGridLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
)

from database.broker_evidence import PREFIX
from utils.helpers import row_get

if TYPE_CHECKING:
    from ui.pages.movements import MovementsPage


class MovementExpansion(QFrame):
    """Reserve space below the selected row and follow its viewport position."""

    def __init__(self, page: MovementsPage) -> None:
        super().__init__(page.table.viewport())
        self.hide()
        self.page = page
        self.table = page.table
        self.model = page.movements_model
        self.setObjectName("ExpandedMovement")
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(12, 8, 12, 8)
        self.grid.setHorizontalSpacing(12)
        self.grid.setVerticalSpacing(5)
        self.fields = [QLabel(self) for _ in range(6)]
        for label in self.fields:
            label.setTextFormat(Qt.PlainText)
            label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.edit = QPushButton("Editar movimento", self)
        self.similar = QPushButton("Próximo semelhante", self)
        for button in (self.edit, self.similar):
            button.setObjectName("Secondary")
        self.edit.clicked.connect(self._edit)
        self.similar.clicked.connect(self._next_similar)
        self.button = QPushButton("Expandir linha", page)
        self.button.setObjectName("Secondary")
        self.button.setToolTip(
            "Expandir ou recolher o movimento selecionado (Alt+Enter)"
        )
        self.button.setEnabled(False)
        self.button.clicked.connect(self.toggle)
        self._base_height = 0
        self._tx_id: int | None = None
        self._columns = 0
        self._values: list[str] = []
        self.table.viewport().installEventFilter(self)
        self.table.installEventFilter(self)
        self.edit.installEventFilter(self)
        self.similar.installEventFilter(self)
        self.table.verticalScrollBar().valueChanged.connect(self._position)
        self.table.horizontalScrollBar().valueChanged.connect(self._position)
        self.model.modelAboutToBeReset.connect(self.collapse)
        self.model.layoutAboutToBeChanged.connect(self.collapse)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if event.type() == QEvent.KeyPress:
            if (
                event.key() in (Qt.Key_Return, Qt.Key_Enter)
                and event.modifiers() & Qt.AltModifier
                and self.button.isEnabled()
            ) or (self._tx_id is not None and event.key() == Qt.Key_Escape):
                self.toggle()
                return True
            if self._tx_id is not None and event.key() == Qt.Key_F2:
                self.toggle()
        if self._tx_id is not None and watched is self.table.viewport():
            if event.type() == QEvent.Resize:
                self._arrange()
            elif event.type() == QEvent.MouseButtonDblClick:
                self.toggle()
        return False

    def sync_selection(self, ids: list[int]) -> bool:
        self.button.setEnabled(len(ids) == 1)
        if self._tx_id is not None and ids != [self._tx_id]:
            self.collapse()
        return self._tx_id is not None

    def collapse(self) -> None:
        row = self.model.expanded_row
        if row is None:
            return
        self._tx_id = None
        self.model.expanded_row = None
        self._values.clear()
        for label in self.fields:
            label.clear()
            label.setToolTip("")
            label.setAccessibleName("")
        self.hide()
        self.table.setRowHeight(row, self._base_height)
        self.button.setText("Expandir linha")
        self.table.viewport().update()

    def toggle(self) -> None:
        if self._tx_id is not None:
            self.collapse()
            self.page.refresh_detail_panel()
            self.table.setFocus()
            return
        indices = self.table.selectionModel().selectedRows()
        if len(indices) != 1:
            return
        row = indices[0].row()
        record = self.model.row_object(row)
        if record is None:
            return
        self._tx_id = int(record["id"])
        self._base_height = self.table.rowHeight(row)
        self.model.expanded_row = row
        self.page._hide_movement_hover()
        self.page.detail_panel.hide()
        self.button.setText("Recolher linha")
        self.sync_content()
        self.show()
        self.raise_()
        self.table.scrollTo(self.model.index(row, 1), QAbstractItemView.EnsureVisible)
        self._position()
        self.table.setFocus()

    def sync_content(self) -> None:
        if self._tx_id is None:
            return
        theme = self.page.app.theme
        self.setStyleSheet(
            f"QFrame#ExpandedMovement {{background:{theme.status_surface}; "
            f"border-left:3px solid {theme.primary_color};}}"
        )
        self.edit.setEnabled(self.page.edit_btn.isEnabled())
        self.similar.setEnabled(not theme.privacy)
        self.similar.setToolTip(
            ""
            if theme.privacy
            else "Percorrer os movimentos carregados com o mesmo comerciante ou, "
            "na sua ausência, a mesma descrição. Mantém os filtros atuais."
        )
        row = self.model.row_object(self.model.expanded_row)
        if theme.privacy:
            self._values = ["Dados ocultos por privacidade"] + [""] * 5
        else:
            files = self.page.repo.transaction_attachment_names(self._tx_id, limit=1)
            count = int(row_get(row, "attachment_count") or 0)
            invoice = files[0] if files else "Sem anexo"
            if count > 1:
                invoice += f" (+{count - 1})"
            evidence = self.page.repo.q(
                "SELECT broker FROM broker_import_evidence WHERE transaction_id=?",
                (self._tx_id,),
            )
            source = "Não registada"
            if evidence:
                source = f"Extrato · {evidence[0]['broker']}"
            elif str(row_get(row, "notes") or "").startswith(PREFIX):
                source = "Extrato indicado nas notas"
            self._values = [
                f"Conta · {row_get(row, 'account') or '—'}",
                f"Método · {row_get(row, 'payment_method') or '—'}",
                f"Pagamento · {row_get(row, 'payment_date') or row_get(row, 'date') or '—'}",
                f"Compra · {row_get(row, 'purchase_date') or '—'}",
                f"Fatura / anexo · {invoice}",
                f"Origem · {source}",
            ]
        self._arrange()

    def _arrange(self) -> None:
        row = self.model.expanded_row
        if row is None or not self._values:
            return
        width = self.table.viewport().width()
        cell = max(235, self.edit.sizeHint().width(), self.similar.sizeHint().width())
        columns = 2 if width >= 2 * cell + 40 else 1
        if columns != self._columns:
            self._columns = columns
            for index, field in enumerate([*self.fields, self.edit, self.similar]):
                self.grid.removeWidget(field)
                self.grid.addWidget(field, index // columns, index % columns)
        available = max(1, (width - 34 - 12 * (columns - 1)) // columns)
        for label, value in zip(self.fields, self._values):
            value = " ".join(value.split())
            text = label.fontMetrics().elidedText(value, Qt.ElideRight, available)
            label.setText(text)
            label.setAccessibleName(value)
            label.setToolTip(html.escape(value) if text != value else "")
            label.setVisible(bool(value))
        height = self.grid.sizeHint().height() + 4
        self.resize(width, height)
        self.table.setRowHeight(row, self._base_height + height)
        self._position()

    def _position(self) -> None:
        row = self.model.expanded_row
        if row is not None:
            self.move(0, self.table.rowViewportPosition(row) + self._base_height)

    def _edit(self) -> None:
        if self.page.selected_ids() == [self._tx_id] and self.page.edit_btn.isEnabled():
            self.page.edit_selected()

    def _next_similar(self) -> None:
        row = self.model.expanded_row
        if row is None or self.page.app.theme.privacy:
            return
        record = self.model.row_object(row)
        field = (
            "merchant"
            if str(row_get(record, "merchant") or "").strip()
            else "description"
        )

        def key(item: Any) -> str:
            return " ".join(str(row_get(item, field) or "").casefold().split())

        target = key(record)
        for offset in range(1, self.model.rowCount()):
            other = (row + offset) % self.model.rowCount()
            if target and key(self.model.row_object(other)) == target:
                self.collapse()
                self.table.selectRow(other)
                self.toggle()
                return
        self.page.table_status.setText(
            "Sem outros movimentos semelhantes nas linhas carregadas."
        )

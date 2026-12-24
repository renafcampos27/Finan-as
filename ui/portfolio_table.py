"""Portfolio layouts with an anchored asset column and one shared selection."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QModelIndex, Qt
from PySide6.QtGui import QFont, QFontMetrics, QResizeEvent
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QTableView, QTableWidget

from ui.core.table_state import TableColumnWidthManager


class HoldingsTable(QTableWidget):
    ASSET = 1
    WEIGHT = 10
    COMPACT = (1, 4, 7, 8, 10)
    SETTING = "portfolio_compact_columns"

    def __init__(self, app: Any) -> None:
        super().__init__(0, 11)
        self.app = app
        self.setAccessibleName("Investimentos da carteira")
        # The pinned first column and the compact view manage their own widths.
        self.setProperty("columnFitDisabled", True)
        self.setHorizontalHeaderLabels(
            [
                "ID",
                "Ativo",
                "Tipo",
                "Conta",
                "Valor atual",
                "Capital investido",
                "Comissões",
                "Ganho líquido",
                "Rentab. líquida",
                "Contribuição",
                "Peso",
            ]
        )
        self.horizontalHeaderItem(4).setToolTip(
            "Consulta a origem e a data da avaliação na ajuda de cada valor."
        )
        self.horizontalHeaderItem(7).setToolTip(
            "Ganho positivo ou perda negativa, após comissões. N/D indica dados insuficientes."
        )
        self.horizontalHeaderItem(8).setToolTip("Rentabilidade líquida em percentagem.")
        self.horizontalHeaderItem(9).setToolTip(
            "Contributo para a rentabilidade da carteira em pontos percentuais."
        )
        self.horizontalHeaderItem(self.WEIGHT).setToolTip(
            "Peso no valor em euros das posições positivas do gráfico de distribuição."
        )
        # Append to the original stable IDs so previously saved layouts still resolve.
        keys = TableColumnWidthManager.COLUMN_IDS_BY_TABLE["portfolio.holdings"]
        self.setProperty("columnPersistenceColumnIds", list(keys))
        self.setProperty("legacyColumnCount", self.WEIGHT)
        self.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setAlternatingRowColors(True)
        self.setWordWrap(False)
        self.setTextElideMode(Qt.ElideMiddle)
        self.verticalHeader().hide()
        self.setMinimumHeight(250)
        self.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        numeric = self.font()
        numeric.setFeature(QFont.Tag.fromString("tnum"), 1)
        self.setFont(numeric)
        self._use_layout(app.repo.setting(self.SETTING, "0") == "1")
        self._init_frozen_column()

    def _use_layout(self, compact: bool) -> None:
        self.compact = compact
        key = "portfolio.holdings.compact" if compact else "portfolio.holdings"
        self.setProperty("columnPersistenceId", key)
        self.setProperty("skipLegacyColumnState", compact)
        header = self.horizontalHeader()
        order = self.COMPACT if compact else tuple(range(1, self.columnCount()))
        for column in range(self.columnCount()):
            self.setColumnHidden(column, column not in order)
        for target, logical in enumerate(order):
            header.moveSection(header.visualIndex(logical), target)
        for column in order:
            self.setColumnWidth(column, self._preferred_width(column))
        self.horizontalScrollBar().setValue(0)

    def switch_layout(self, compact: bool) -> None:
        if compact == self.compact:
            return
        self.app.table_column_manager.switch_layout(
            self, lambda: self._use_layout(compact)
        )
        self.app.repo.set_setting(self.SETTING, "1" if compact else "0")
        self._sync_frozen()

    def _preferred_width(self, column: int) -> int:
        font = self.horizontalHeader().font()
        font.setWeight(QFont.ExtraBold)
        title = self.horizontalHeaderItem(column).text()
        title_width = QFontMetrics(font).horizontalAdvance(title) + 40
        if column == self.ASSET:
            return max(164, self.fontMetrics().horizontalAdvance("M" * 13))
        if column >= 4:
            return max(title_width, 133, self.sizeHintForColumn(column) + 4)
        return max(title_width, 118)

    def fit_content(self, density: str) -> None:
        """Reserve room for formatted amounts while retaining manually adjusted widths."""
        height = max(37, self.fontMetrics().height() + 21)
        self.setProperty("comfortableRowHeight", height)
        self.verticalHeader().setDefaultSectionSize(
            height - 5 if density == "compact" else height
        )
        if not self.property("columnWidthsCustomized"):
            self.setProperty("columnPersistenceRestoring", True)
            try:
                for column in range(1, self.columnCount()):
                    if self.isColumnHidden(column):
                        continue
                    self.setColumnWidth(column, self._preferred_width(column))
            finally:
                self.setProperty("columnPersistenceRestoring", False)
        self._sync_frozen()

    def _init_frozen_column(self) -> None:
        # A second viewport only. Data, sort and selection belong to the main table.
        view = self.frozen = QTableView(self)
        view.setProperty("anchoredAsset", True)
        view.setProperty("disableColumnPersistence", True)
        view.setProperty("disableDensity", True)
        view.setAccessibleName("Ativo fixo")
        view.setFocusPolicy(Qt.NoFocus)
        view.setModel(self.model())
        view.setSelectionModel(self.selectionModel())
        view.setSelectionBehavior(self.selectionBehavior())
        view.setEditTriggers(self.editTriggers())
        view.setAlternatingRowColors(True)
        view.setWordWrap(False)
        view.setTextElideMode(Qt.ElideMiddle)
        view.verticalHeader().hide()
        view.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        view.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        for column in range(self.columnCount()):
            view.setColumnHidden(column, column != self.ASSET)
        view.horizontalHeader().setSectionResizeMode(QHeaderView.Fixed)
        view.horizontalHeader().setSectionsClickable(True)
        view.horizontalHeader().sectionClicked.connect(self._sort_asset)
        view.pressed.connect(lambda *_: self.setFocus(Qt.MouseFocusReason))
        view.doubleClicked.connect(
            lambda index: self.itemDoubleClicked.emit(
                self.item(index.row(), self.ASSET)
            )
        )
        view.setContextMenuPolicy(Qt.ActionsContextMenu)
        self.verticalScrollBar().valueChanged.connect(view.verticalScrollBar().setValue)
        view.verticalScrollBar().valueChanged.connect(self.verticalScrollBar().setValue)
        self.verticalHeader().sectionResized.connect(
            lambda row, _old, size: view.setRowHeight(row, size)
        )
        self.verticalHeader().geometriesChanged.connect(self._sync_frozen)
        self.horizontalScrollBar().valueChanged.connect(self._sync_frozen)
        self.horizontalHeader().sectionResized.connect(self._sync_frozen)
        self.horizontalHeader().sectionMoved.connect(self._sync_frozen)
        self.horizontalHeader().sortIndicatorChanged.connect(self._sync_frozen)
        self._sync_frozen()

    def _sort_asset(self, _column: int) -> None:
        header = self.horizontalHeader()
        descending = (
            header.sortIndicatorSection() == self.ASSET
            and header.sortIndicatorOrder() == Qt.AscendingOrder
        )
        self.sortByColumn(
            self.ASSET, Qt.DescendingOrder if descending else Qt.AscendingOrder
        )

    def _sync_frozen(self) -> None:
        if not hasattr(self, "frozen"):
            return
        view = self.frozen
        if (
            self.isColumnHidden(self.ASSET)
            or self.columnViewportPosition(self.ASSET) >= 0
        ):
            view.hide()
            return
        body = self.viewport().geometry()
        header = self.horizontalHeader()
        width = min(self.columnWidth(self.ASSET), max(1, body.width() // 2))
        color = "#28334a" if self.app.theme.dark else "#f5f8fe"
        style = f"QTableView {{ background-color: {color}; border: none; }}"
        if view.styleSheet() != style:
            view.setStyleSheet(style)
        view.horizontalHeader().setFixedHeight(header.height())
        view.horizontalHeader().setSortIndicatorShown(
            header.sortIndicatorSection() == self.ASSET
        )
        view.horizontalHeader().setSortIndicator(
            self.ASSET, header.sortIndicatorOrder()
        )
        view.verticalHeader().setDefaultSectionSize(
            self.verticalHeader().defaultSectionSize()
        )
        view.setColumnWidth(self.ASSET, width)
        view.setGeometry(
            body.left(), header.y(), width, body.height() + header.height()
        )
        view.show()
        view.raise_()
        view.verticalScrollBar().setValue(self.verticalScrollBar().value())

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._sync_frozen()

    def scrollTo(
        self,
        index: QModelIndex,
        hint: QAbstractItemView.ScrollHint = QAbstractItemView.EnsureVisible,
    ) -> None:
        if (
            index.column() == self.ASSET
            and hasattr(self, "frozen")
            and self.frozen.isVisible()
        ):
            # Selecting the anchored asset must not jump back to the first column.
            self.frozen.scrollTo(index, hint)
            return
        super().scrollTo(index, hint)
        if (
            not hasattr(self, "frozen")
            or self.frozen.isHidden()
            or index.column() == self.ASSET
        ):
            return
        # The main view cannot see the overlay when moving left with the keyboard.
        x = self.visualRect(index).left()
        if x < self.frozen.width():
            bar = self.horizontalScrollBar()
            bar.setValue(bar.value() + x - self.frozen.width())

"""Cards for things that are few and worth seeing: goals, plans, subscriptions.

The page keeps its table: it still sorts, selects and exports, and one click
shows it. A card selects the matching row and calls the page's own action.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMenu,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QTableWidget,
    QVBoxLayout,
    QWidget,
)

from ui.components.category_badge import icon_pixmap
from ui.components.elided_label import ElidedLabel
from ui.core.design_tokens import rgba
from ui.core.theme import apply_menu_theme

Action = tuple[str, Callable[[], Any]]


@dataclass(slots=True)
class ItemSpec:
    item_id: int
    icon: str
    colour: str
    title: str
    value: str
    detail: str = ""
    progress: float | None = None  # 0 to 100
    progress_text: str = ""
    status: str = ""
    status_colour: str = ""
    primary: Action | None = None
    actions: list[Action] = field(default_factory=list)


class ItemCard(QFrame):
    def __init__(self, spec: ItemSpec, run: Callable[[Action], None], theme: Any) -> None:
        super().__init__()
        self.spec = spec
        self.setObjectName("ItemCard")
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 12, 12)
        layout.setSpacing(6)

        head = QHBoxLayout()
        head.setSpacing(10)
        badge = QLabel()
        badge.setPixmap(icon_pixmap(spec.colour, spec.icon, 30, self.devicePixelRatioF()))
        title = ElidedLabel(spec.title)
        title.setObjectName("TodayName")
        title.setToolTip(spec.title)
        head.addWidget(badge)
        head.addWidget(title, 1)
        if spec.status:
            status = QLabel(spec.status)
            status.setObjectName("ItemStatus")
            colour = spec.status_colour or "#64748B"
            status.setStyleSheet(
                f"background: {rgba(colour, 0.16)}; border-radius: 9px; padding: 2px 9px;"
            )
            head.addWidget(status)
        self.menu_btn: QPushButton | None = None
        if spec.actions:
            menu_btn = QPushButton("⋯")
            menu_btn.setObjectName("Secondary")
            menu_btn.setFixedSize(32, 28)
            menu_btn.setStyleSheet("padding: 0px; border-radius: 9px;")
            menu_btn.setCursor(Qt.PointingHandCursor)
            menu_btn.setAccessibleName(f"Opções de {spec.title}")
            menu_btn.clicked.connect(lambda: self._open_menu(run, theme))
            head.addWidget(menu_btn)
            self.menu_btn = menu_btn
        layout.addLayout(head)

        value = QLabel(spec.value)
        value.setObjectName("ItemValue")
        layout.addWidget(value)
        if spec.progress is not None:
            line = QHBoxLayout()
            line.setSpacing(10)
            bar = QProgressBar()
            bar.setTextVisible(False)
            bar.setFixedHeight(8)
            bar.setRange(0, 1000)
            bar.setValue(round(max(0.0, min(100.0, spec.progress)) * 10))
            bar.setAccessibleName(f"Progresso de {spec.title}")
            bar.setStyleSheet(
                "QProgressBar { background: rgba(148,163,184,0.24); border: none;"
                " border-radius: 4px; }"
                f"QProgressBar::chunk {{ background: {spec.colour}; border-radius: 4px; }}"
            )
            percent = QLabel(spec.progress_text)
            percent.setObjectName("TodayWhen")
            line.addWidget(bar, 1)
            line.addWidget(percent)
            layout.addLayout(line)
        foot = QHBoxLayout()
        detail = QLabel(spec.detail)
        detail.setObjectName("TodayDetail")
        detail.setWordWrap(True)
        foot.addWidget(detail, 1)
        self.primary_btn: QPushButton | None = None
        if spec.primary is not None:
            action = spec.primary
            button = QPushButton(action[0])
            button.setObjectName("DecisionAction")
            button.setCursor(Qt.PointingHandCursor)
            button.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
            button.setAccessibleName(f"{action[0]}: {spec.title}")
            button.clicked.connect(lambda: run(action))
            foot.addWidget(button, 0, Qt.AlignBottom)
            self.primary_btn = button
        layout.addLayout(foot)

    def _open_menu(self, run: Callable[[Action], None], theme: Any) -> None:
        menu = QMenu(self)
        apply_menu_theme(menu, theme)
        chosen = {menu.addAction(action[0]): action for action in self.spec.actions}
        action = chosen.get(menu.exec(self.menu_btn.mapToGlobal(self.menu_btn.rect().bottomLeft())))
        menu.deleteLater()
        if action is not None:
            run(action)


class CardView(QWidget):
    """The cards of a table, and the button that swaps one for the other."""

    def __init__(self, page: Any, card: Any, table: QTableWidget, setting: str) -> None:
        super().__init__(card)
        self.page = page
        self.table = table
        self.setting = setting
        self.cards: list[ItemCard] = []
        self.as_table = str(page.repo.setting(setting, "cards") or "cards") == "table"
        self.switch = QPushButton()
        self.switch.setObjectName("DecisionAction")
        self.switch.setCursor(Qt.PointingHandCursor)
        self.switch.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        self.switch.clicked.connect(self._swap)
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(10)
        page.register_responsive_grid(self.grid, max_columns=3, min_column_width=300)
        place = card.v.indexOf(table)
        card.v.insertWidget(place, self)
        card.v.insertWidget(place, self.switch, 0, Qt.AlignRight)
        self._nothing = False

    def set_items(self, specs: list[ItemSpec], *, nothing: bool = False) -> None:
        for card in self.cards:
            self.grid.removeWidget(card)
            card.hide()
            card.deleteLater()
        self._nothing = nothing
        self.cards = [
            ItemCard(spec, lambda action, i=spec.item_id: self._run(i, action), self.page.app.theme)
            for spec in specs
        ]
        for index, card in enumerate(self.cards):
            self.grid.addWidget(card, index // 3, index % 3)
        self.page.reflow_responsive_grid(self.grid)
        self._sync()

    def _sync(self) -> None:
        self.switch.setText("▦  Ver em cartões" if self.as_table else "☰  Ver em lista")
        self.switch.setVisible(not self._nothing)
        self.setVisible(not self._nothing and not self.as_table)
        self.table.setVisible(not self._nothing and self.as_table)

    def _swap(self) -> None:
        self.as_table = not self.as_table
        self.page.repo.set_setting(self.setting, "table" if self.as_table else "cards")
        if not self.as_table:
            self.table.clearSelection()
        self._sync()
        self.page._sync_app_content_size()

    def _run(self, item_id: int, action: Action) -> None:
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 0)
            if item is not None and item.text() == str(item_id):
                self.table.setCurrentCell(row, 1)
                break
        else:
            return
        action[1]()
        if not self.as_table:
            # The page's own buttons act on a selection nobody sees here.
            self.table.clearSelection()
            self.table.setCurrentCell(-1, -1)


__all__ = ["CardView", "ItemCard", "ItemSpec"]

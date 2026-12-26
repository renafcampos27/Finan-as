"""Responsive related-page switcher used by consolidated workspaces."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QLabel,
    QMenu,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ui.components.icon_text import IconButton
from ui.core.layouts import FlowLayout
from ui.core.theme import apply_menu_theme

if TYPE_CHECKING:
    from main import LiquidFinanceApp
    from ui.navigation import WorkspaceSpec


class WorkspaceSwitcher(QWidget):
    """Keep secondary pages discoverable without crowding the sidebar."""

    def __init__(
        self,
        app: "LiquidFinanceApp",
        workspace: "WorkspaceSpec",
        active_key: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.app = app
        self.workspace = workspace
        self.buttons: dict[str, QPushButton] = {}
        self.setObjectName("WorkspaceSwitcher")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 6, 8, 6)
        layout.setSpacing(4)
        self.title_label = QLabel(workspace.title)
        self.title_label.setObjectName("WorkspaceTitle")
        self.title_label.setVisible(False)
        layout.addWidget(self.title_label)

        tabs = FlowLayout(hspacing=7, vspacing=7)
        self._homes = {item.key: item.inside or item.key for item in workspace.items}
        for item in workspace.items:
            if item.inside:
                continue
            button = IconButton(item.label.replace("&", "&&"))
            button.setObjectName("WorkspaceTab")
            button.setCursor(Qt.PointingHandCursor)
            button.setMinimumHeight(32)
            button.setSizePolicy(QSizePolicy.Minimum, QSizePolicy.Fixed)
            button.setToolTip(
                f"Abrir {item.label.replace('  ', ' ')} · botão direito para fixar nos favoritos"
            )
            button.clicked.connect(
                lambda _checked=False, page_key=item.key: self.app.goto(page_key)
            )
            button.setContextMenuPolicy(Qt.CustomContextMenu)

            def _open_tab_menu(position, page_key=item.key, btn=button) -> None:
                toggle_fav = getattr(self.app, "_toggle_nav_favorite", None)
                setting_list = getattr(self.app, "_setting_list", None)
                if not callable(toggle_fav):
                    return
                favorites = (
                    set(setting_list("sidebar_favorites", []))
                    if callable(setting_list)
                    else set()
                )
                menu = QMenu(btn)
                theme = getattr(self.app, "theme", None)
                if theme is not None:
                    apply_menu_theme(menu, theme)
                action = menu.addAction(
                    "★ Remover dos favoritos"
                    if page_key in favorites
                    else "☆ Adicionar aos favoritos"
                )
                if menu.exec(btn.mapToGlobal(position)) == action:
                    toggle_fav(page_key)

            button.customContextMenuRequested.connect(_open_tab_menu)
            tabs.addWidget(button)
            self.buttons[item.key] = button
        layout.addLayout(tabs)
        self.set_active(active_key)

    def set_active(self, active_key: str) -> None:
        active_key = self._homes.get(active_key, active_key)
        for key, button in self.buttons.items():
            button.setProperty("active", "true" if key == active_key else "false")
            button.style().unpolish(button)
            button.style().polish(button)

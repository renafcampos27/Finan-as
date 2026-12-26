"""Follow the light or dark choice made in Windows."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication

SETTING_FOLLOW = "theme_follow_system"
SETTING_DARK = "liquid_dark"


def system_prefers_dark() -> bool | None:
    """``None`` when the system does not say."""
    app = QGuiApplication.instance()
    scheme = app.styleHints().colorScheme() if app is not None else Qt.ColorScheme.Unknown
    if scheme == Qt.ColorScheme.Unknown:
        return None
    return scheme == Qt.ColorScheme.Dark


def follows_system(repo: Any) -> bool:
    """On until the user picks a theme; whoever already picked one keeps it."""
    choice = str(repo.setting(SETTING_FOLLOW, "") or "")
    if choice:
        return choice == "1"
    return not str(repo.setting(SETTING_DARK, "") or "")


def uses_dark(repo: Any) -> bool:
    if follows_system(repo):
        preferred = system_prefers_dark()
        if preferred is not None:
            return preferred
    return str(repo.setting(SETTING_DARK, "0") or "0") == "1"


__all__ = ["SETTING_DARK", "SETTING_FOLLOW", "follows_system", "system_prefers_dark", "uses_dark"]

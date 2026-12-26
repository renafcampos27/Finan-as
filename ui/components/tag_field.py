"""Suggest the tags already in use, one after each comma."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCompleter, QLineEdit


class _TagCompleter(QCompleter):
    def splitPath(self, path: str) -> list[str]:  # type: ignore[override]
        return [path.rsplit(",", 1)[-1].strip()]

    def pathFromIndex(self, index) -> str:  # type: ignore[override]
        chosen = super().pathFromIndex(index)
        written = self.widget().text()
        before = written.rsplit(",", 1)[0] + ", " if "," in written else ""
        return before + chosen


def suggest_tags(field: QLineEdit, repo: Any) -> None:
    known = getattr(repo, "known_tags", None)
    tags = known() if callable(known) else []
    if not isinstance(tags, list) or not tags:
        return
    completer = _TagCompleter(tags, field)
    completer.setCaseSensitivity(Qt.CaseInsensitive)
    completer.setFilterMode(Qt.MatchContains)
    field.setCompleter(completer)


__all__ = ["suggest_tags"]

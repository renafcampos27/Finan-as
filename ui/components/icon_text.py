"""Buttons and titles that show the line icon their label asks for."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon, QPainter
from PySide6.QtWidgets import QLabel, QLineEdit, QPushButton, QWidget

from ui.components.line_icons import icon_name, line_icon, line_pixmap, split_icon


def _theme(widget: QWidget):
    # ``ui.core`` builds pages that use these buttons: importing it here, at
    # load time, would close a circle.
    from ui.core.theme import theme_for_widget

    return theme_for_widget(widget)


def _ink(color: str, dark: bool) -> str:
    from ui.core.theme import readable_ink

    return readable_ink(color, dark)


class IconButton(QPushButton):
    """``"🏠  Início"`` is shown as the home icon and "Início".

    ``text()`` keeps the whole label. The icon is drawn in the colour of the
    theme and follows the active state, so nothing has to refresh it.
    """

    def __init__(self, text: str = "", parent: QWidget | None = None, *, size: int = 18) -> None:
        super().__init__(parent)
        self._label = ""
        self._icon_name = ""
        self._drawn: tuple[object, ...] = ()
        self._size = size
        self.setIconSize(QSize(size, size))
        self.setText(text)

    def setText(self, text: str) -> None:  # type: ignore[override]
        self._label = str(text or "")
        shown = self._label.removeprefix("★ ")
        self._icon_name, rest = split_icon(shown)
        if not self._icon_name and icon_name(shown):  # Only the symbol.
            self._icon_name, rest = icon_name(shown), ""
        super().setText((f" {rest}" if rest else "") if self._icon_name else shown)
        # Any colour will do for measuring; painting puts the right one.
        self.setIcon(
            line_icon(self._icon_name, "#708093", size=self._size)
            if self._icon_name
            else QIcon()
        )
        self._drawn = ()
        self.update()

    def text(self) -> str:  # type: ignore[override]
        return self._label

    def _refresh_icon(self) -> None:
        if not self._icon_name:
            return
        theme = _theme(self)
        chosen = self.isChecked() or self.property("active") == "true"
        color = (
            _ink(theme.primary_color, theme.dark) if chosen else theme.muted
        )
        if not self.isEnabled():
            color = "#94A3B8"
        key = (self._icon_name, color, self.devicePixelRatioF())
        if key != self._drawn:
            self._drawn = key
            self.setIcon(line_icon(key[0], color, size=self._size, ratio=key[2]))

    def paintEvent(self, event) -> None:  # type: ignore[override]
        self._refresh_icon()
        super().paintEvent(event)


class IconTitle(QLabel):
    """The title of a card, with its icon in the accent colour."""

    _SIZE = 18
    _GAP = 8

    def __init__(self, text: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._label = ""
        self._icon_name = ""
        self.setText(text)

    def setText(self, text: str) -> None:  # type: ignore[override]
        self._label = str(text or "")
        self._icon_name, rest = split_icon(self._label)
        self.setContentsMargins(self._SIZE + self._GAP if self._icon_name else 0, 0, 0, 0)
        super().setText(rest)

    def text(self) -> str:  # type: ignore[override]
        return self._label

    def paintEvent(self, event) -> None:  # type: ignore[override]
        super().paintEvent(event)
        if not self._icon_name:
            return
        theme = _theme(self)
        line = self.fontMetrics().height()
        rows = max(1, round(self.contentsRect().height() / max(1, line)))
        top = (
            (self.height() - self._SIZE) // 2
            if rows == 1
            else max(0, (line - self._SIZE) // 2)
        )
        QPainter(self).drawPixmap(
            0,
            top,
            line_pixmap(
                self._icon_name,
                _ink(theme.primary_color, theme.dark),
                self._SIZE,
                self.devicePixelRatioF(),
            ),
        )


class SymbolLabel(QLabel):
    """A badge with one line icon; a symbol without one stays as text."""

    def __init__(
        self, symbol: str, color: str, size: int, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self._symbol = ""
        self._color = str(color).upper()
        self._size = size
        self.setMinimumSize(size, size)
        self.setAlignment(Qt.AlignCenter)
        self.setText(symbol)

    def setText(self, text: str) -> None:  # type: ignore[override]
        self._symbol = str(text or "")
        super().setText("" if icon_name(self._symbol) else self._symbol)
        self.update()

    def text(self) -> str:  # type: ignore[override]
        return self._symbol

    def paintEvent(self, event) -> None:  # type: ignore[override]
        super().paintEvent(event)  # The badge itself.
        name = icon_name(self._symbol)
        if not name:
            return
        color = _ink(self._color, _theme(self).dark)
        QPainter(self).drawPixmap(
            (self.width() - self._size) // 2,
            (self.height() - self._size) // 2,
            line_pixmap(name, color, self._size, self.devicePixelRatioF()),
        )


def show_search_icon(field: QLineEdit) -> None:
    field.addAction(
        QIcon(line_pixmap("search", "#708093", 18, 2.0)), QLineEdit.LeadingPosition
    )


__all__ = ["IconButton", "IconTitle", "SymbolLabel", "show_search_icon"]

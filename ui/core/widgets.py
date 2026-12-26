#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Finanças Pessoais – Liquid Glass
Nova interface PySide6 para a app local de finanças pessoais.
Mantém a base de dados e a app clássica intactas; esta é apenas uma camada visual moderna.
"""

from __future__ import annotations

import re
import sys
from contextlib import contextmanager
from typing import Any, Optional

from utils.app_logging import log_exception
from utils.helpers import APP_TITLE, format_eur_number
from utils.qt_runtime import configure_qt_runtime

configure_qt_runtime()

try:
    from PySide6.QtCore import (
        QDate,
        QEasingCurve,
        QLocale,
        QPoint,
        QPropertyAnimation,
        QRect,
        QSize,
        Qt,
        QTimer,
    )
    from PySide6.QtGui import QKeyEvent, QValidator
    from PySide6.QtWidgets import (
        QAbstractSpinBox,
        QApplication,
        QCalendarWidget,
        QCheckBox,
        QComboBox,
        QDateEdit,
        QDialog,
        QDialogButtonBox,
        QDoubleSpinBox,
        QFormLayout,
        QFrame,
        QLabel,
        QLayout,
        QLineEdit,
        QMessageBox,
        QPushButton,
        QScrollArea,
        QSizePolicy,
        QStyledItemDelegate,
        QTextEdit,
        QVBoxLayout,
        QWidget,
    )

except (
    Exception
) as exc:  # pragma: no cover - only used when PySide6 is missing on the user's PC.
    print("PySide6 não está instalado. Instala com: pip install PySide6")
    print(exc)
    sys.exit(1)

# ---------------------------------------------------------------------------
# Custom message boxes
# ---------------------------------------------------------------------------

from .theme import Theme, apply_calendar_theme, theme_for_widget
from .form_accessibility import prepare_form_fields


def portuguese_number_locale() -> QLocale:
    """Return the app locale without accepting dots as group separators."""

    locale = QLocale(QLocale.Language.Portuguese, QLocale.Country.Portugal)
    locale.setNumberOptions(
        locale.numberOptions() | QLocale.NumberOption.RejectGroupSeparator
    )
    return locale


def configure_portuguese_number_locale() -> None:
    """Use comma decimals for numeric controls created by the application."""

    QLocale.setDefault(portuguese_number_locale())


# BUG-AUD-C134: strict Portuguese thousands notation (``1.250,50``) — dot
# groups of exactly three digits plus a comma-decimal tail.  Anything else
# containing a dot (e.g. ``3.14``) keeps the old rejection behaviour.
_THOUSANDS_DOT_RE = re.compile(r"[-+]?[1-9]\d{0,2}(?:\.\d{3})+(?:,\d{1,2})?")
# Typed ``1.50`` just before a third digit shows that the point meant thousands.
_TYPED_THOUSANDS_RE = re.compile(r"([-+]?[1-9]\d*),(\d{2})")


class PortugueseMoneyLineEdit(QLineEdit):
    """Editor that keeps manual monetary entry in Portuguese notation."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        # Position of a comma that was typed as a point, while the next digits
        # can still show that it separated thousands.
        self._typed_point: int | None = None
        self._grouped = False

    def keyPressEvent(self, event: QKeyEvent) -> None:  # type: ignore[override]
        # Converting a typed decimal key avoids the dangerous ``3.14`` ->
        # ``314`` outcome that would occur if Qt merely ignored the point.
        if event.text() == ".":
            position = self.selectionStart() if self.hasSelectedText() else self.cursorPosition()
            whole = self.text()[:position].lstrip("+-")
            self._grouped = self._grouped and self._typed_point is None
            self.insert(",")
            inserted = self.text()[position : position + 1] == ","
            groups = whole.isdigit() and (len(whole) <= 3 or self._grouped)
            self._typed_point = position if inserted and groups else None
            return
        if event.text().isdigit() and self._complete_thousands(event.text()):
            return
        if event.text() and not event.text().isdigit():
            self._typed_point = None
            self._grouped = False
        super().keyPressEvent(event)

    def _complete_thousands(self, digit: str) -> bool:
        """Turn ``1,50`` typed as ``1.50`` into ``1500`` on its third digit.

        The comma alone would keep 1,50 € and drop the last digit in silence.
        """
        point = self._typed_point
        if point is None or self.hasSelectedText():
            return False
        end = self.cursorPosition()
        typed = _TYPED_THOUSANDS_RE.fullmatch(self.text()[:end])
        if typed is None or end != point + 3 or self.text()[end : end + 1].isdigit():
            return False
        self._typed_point = None
        self.setSelection(point, 3)
        self.insert(typed.group(2) + digit)
        self._grouped = True
        return True

    def insertFromMimeData(self, source) -> None:  # type: ignore[override]
        text = str(source.text() if source is not None and source.hasText() else "")
        # BUG-AUD-C134: Portuguese/European financial notation uses the dot as
        # a thousands separator (``1.250,50``).  That paste used to be rejected
        # outright; normalize it to the comma-decimal form the editor accepts.
        if _THOUSANDS_DOT_RE.fullmatch(text) is not None:
            self.insert(text.strip().replace(".", ""))
            return
        if "." in text:
            QApplication.beep()
            self.setToolTip("Usa vírgula para os cêntimos, por exemplo 3,14.")
            return
        # PySide6 does not expose QLineEdit.insertFromMimeData on the base
        # wrapper; the clipboard already carries the text, so the documented
        # paste() path performs the same default insertion.
        self.paste()


class PortugueseMoneyValidator(QValidator):
    """Strict validator for editable table cells containing euro amounts."""

    def validate(self, text: str, position: int):  # type: ignore[override]
        candidate = str(text or "").strip().replace("€", "").strip()
        candidate = candidate.replace("\u00a0", "").replace("\u202f", "")
        if "." in candidate or " " in candidate:
            return QValidator.State.Invalid, text, position
        if candidate in {"", "+", "-"}:
            return QValidator.State.Intermediate, text, position
        if re.fullmatch(r"[+-]?\d+(?:,\d{0,2})?", candidate) is None:
            return QValidator.State.Invalid, text, position
        return QValidator.State.Acceptable, text, position


class EuroSpinBox(QDoubleSpinBox):
    """Money input with comma-only decimals and compact cent presentation."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setLineEdit(PortugueseMoneyLineEdit(self))
        self.setLocale(portuguese_number_locale())
        self.setDecimals(2)
        self.setProperty("monetaryInput", True)
        self.setAccessibleDescription(
            "Valor em euros. Usa vírgula para os cêntimos, por exemplo 3,14."
        )

    def textFromValue(self, value: float) -> str:  # type: ignore[override]
        # Read as 100 000, type as 100000: no separators under the cursor.
        return format_eur_number(value, grouping=not self.hasFocus())

    def valueFromText(self, text: str) -> float:  # type: ignore[override]
        return super().valueFromText(self._without_groups(text))

    def validate(self, text: str, position: int):  # type: ignore[override]
        plain = self._without_groups(text)
        if plain == text:
            return super().validate(text, position)
        return super().validate(plain, min(position, len(plain)))[0], text, position

    def focusInEvent(self, event) -> None:  # type: ignore[override]
        super().focusInEvent(event)
        selected = self.lineEdit().hasSelectedText()
        self._show_value()
        if selected:
            self.selectAll()

    def focusOutEvent(self, event) -> None:  # type: ignore[override]
        super().focusOutEvent(event)
        self._show_value()

    def _show_value(self) -> None:
        if self.specialValueText() and self.value() == self.minimum():
            return
        text = f"{self.prefix()}{self.textFromValue(self.value())}{self.suffix()}"
        if self.lineEdit().text() != text:
            self.lineEdit().setText(text)

    @staticmethod
    def _without_groups(text: str) -> str:
        return re.sub(r"(?<=\d)[ \u00a0\u202f](?=\d{3}(?!\d))", "", str(text or ""))


class PortugueseMoneyDelegate(QStyledItemDelegate):
    """Comma-decimal editor for monetary columns in item views."""

    def createEditor(self, parent, option, index):  # type: ignore[override]
        editor = PortugueseMoneyLineEdit(parent)
        editor.setValidator(PortugueseMoneyValidator(editor))
        editor.setAccessibleDescription(
            "Valor em euros. Usa vírgula para os cêntimos, por exemplo 3,14."
        )
        return editor

    def setEditorData(self, editor, index) -> None:  # type: ignore[override]
        text = str(index.data(Qt.ItemDataRole.EditRole) or "")
        editor.setText(text.replace("€", "").strip())
        editor.selectAll()

    def setModelData(self, editor, model, index) -> None:  # type: ignore[override]
        model.setData(index, editor.text().strip(), Qt.ItemDataRole.EditRole)


def prepare_date_edit(date_edit: QDateEdit, theme: Optional[Theme] = None) -> None:
    """Attach a fully styled calendar popup to a QDateEdit.

    QDateEdit creates its popup calendar lazily and, on Windows/PySide6, that
    popup may inherit the native dark palette even in the light theme. By
    assigning our own QCalendarWidget and styling it directly, every date field
    across the app uses the same light/dark calendar style.
    """
    try:
        if theme is None:
            theme = theme_for_widget(date_edit)
        date_edit.setCalendarPopup(True)
        cal = date_edit.calendarWidget()
        if cal is None:
            cal = QCalendarWidget(date_edit)
            date_edit.setCalendarWidget(cal)
        cal.setObjectName("FinanceCalendar")
        apply_calendar_theme(cal, theme)
    except Exception as exc:
        log_exception("Failed to prepare date edit calendar", exc)


class OptionalDateEdit(QDateEdit):
    """An unset optional date must not trap Tab in an absent date section."""

    def keyPressEvent(self, event: QKeyEvent) -> None:  # type: ignore[override]
        if (
            self.specialValueText()
            and self.date() == self.minimumDate()
            and event.key() in (Qt.Key_Tab, Qt.Key_Backtab)
            and event.modifiers() in (Qt.NoModifier, Qt.ShiftModifier)
        ):
            QWidget.focusNextPrevChild(self, event.key() == Qt.Key_Tab)
            event.accept()
            return
        super().keyPressEvent(event)

    def mousePressEvent(self, event) -> None:  # type: ignore[override]
        super().mousePressEvent(event)
        calendar = self.calendarWidget() if self.calendarPopup() else None
        if calendar is not None and self.date() == self.minimumDate():
            # An empty date opens on this month, not on the first possible one.
            today = QDate.currentDate()
            calendar.setCurrentPage(today.year(), today.month())


@contextmanager
def busy_cursor():
    """Show the wait cursor while a step keeps the window from answering."""
    QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
    try:
        yield
    finally:
        QApplication.restoreOverrideCursor()


def form_values(form: QWidget) -> tuple:
    """What the fields of a form hold now, to tell whether it was changed."""
    values: list[Any] = []
    for field in form.findChildren(QWidget):
        if isinstance(field, QComboBox):
            values.append(field.currentText())
        elif isinstance(field, QAbstractSpinBox):
            values.append(field.text())
        elif isinstance(field, QTextEdit):
            values.append(field.toPlainText())
        elif isinstance(field, QCheckBox):
            values.append(field.isChecked())
        elif isinstance(field, QLineEdit) and not isinstance(
            field.parent(), (QComboBox, QAbstractSpinBox)
        ):
            values.append(field.text())
    return tuple(values)


class ReleasedAfterExec:
    """Free a dialog once the code that opened it has read its answers.

    Dialogs belong to the main window, so without this every one that was ever
    opened stays in memory and is restyled on each theme change. The deletion
    waits for the event loop that called ``exec``, never a nested one.

    Forms also ask before Esc throws away what was typed.
    """

    CONFIRM_ESCAPE = False
    _opened_with: tuple | None = None

    def exec(self):
        if self.CONFIRM_ESCAPE and self._opened_with is None:
            self._opened_with = form_values(self)
        try:
            return super().exec()
        finally:
            self.deleteLater()

    def keyPressEvent(self, event: QKeyEvent) -> None:  # type: ignore[override]
        if (
            event.key() == Qt.Key.Key_Escape
            and self._opened_with is not None
            and form_values(self) != self._opened_with
        ):
            answer = QMessageBox.question(
                self,
                APP_TITLE,
                "Queres fechar sem guardar o que escreveste?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                event.accept()
                return
        super().keyPressEvent(event)


def more_details_button() -> QPushButton:
    button = QPushButton("Mais detalhes  ▾")
    button.setObjectName("DecisionAction")
    button.setCheckable(True)
    button.setAutoDefault(False)
    button.setCursor(Qt.PointingHandCursor)
    button.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
    button.toggled.connect(
        lambda opened: button.setText("Menos detalhes  ▴" if opened else "Mais detalhes  ▾")
    )
    return button


def focus_first_field(dialog: QDialog, preferred: QWidget | None = None) -> None:
    """Put the cursor where the answer starts, so typing works at once."""
    current = dialog.focusWidget()
    if isinstance(current, (QLineEdit, QAbstractSpinBox)) and current.isVisible():
        return
    fields = [preferred] if preferred is not None else dialog.findChildren(QWidget)
    for field in fields:
        if (
            isinstance(field, (QLineEdit, QAbstractSpinBox))
            and field.isVisible()
            and field.isEnabled()
            and field.focusPolicy() != Qt.NoFocus
            and not isinstance(field.parentWidget(), (QAbstractSpinBox, QComboBox))
        ):
            field.setFocus(Qt.TabFocusReason)
            return


class LiquidSheetDialog(ReleasedAfterExec, QDialog):
    # The sheet is frameless, so the window title is repeated inside it. Forms
    # that build their own heading turn this off.
    SHOW_SHEET_TITLE = True
    CONFIRM_ESCAPE = True

    def __init__(self, parent=None, theme_provider=None):
        super().__init__(parent)
        self.theme_provider = theme_provider
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Dialog)
        self.setAttribute(Qt.WA_TranslucentBackground, True)

        self.main_layout = QVBoxLayout(self)
        self.main_layout.setContentsMargins(0, 0, 0, 0)

        self.overlay = QFrame(self)
        self.overlay.setObjectName("LiquidSheetOverlay")
        self.overlay.setStyleSheet(
            "QFrame#LiquidSheetOverlay { "
            "background: rgba(0, 0, 0, 110); border: none; "
            "}"
        )

        self.sheet = QFrame(self.overlay)
        self.sheet.setObjectName("LiquidSheetSurface")
        dark = False
        if theme_provider:
            theme = theme_provider()
            if theme:
                dark = theme.dark
        elif parent:
            theme = theme_for_widget(parent)
            if theme:
                dark = theme.dark

        bg = "rgba(32, 39, 56, 1.0)" if dark else "rgba(255, 255, 255, 1.0)"
        border = "rgba(255, 255, 255, 0.15)" if dark else "rgba(0, 0, 0, 0.1)"
        self.sheet.setStyleSheet(
            "QFrame#LiquidSheetSurface { "
            f"background: {bg}; border: 1px solid {border}; border-radius: 20px;"
            "}"
        )

        self.sheet_layout = QVBoxLayout(self.sheet)
        self.sheet_layout.setContentsMargins(24, 24, 24, 24)
        self.sheet_layout.setSpacing(12)
        self.sheet_layout.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)

        self.main_layout.addWidget(self.overlay)

    def set_action_buttons(self, buttons: QDialogButtonBox) -> None:
        """Keep the action buttons below the scrolling form, always visible."""
        for button in buttons.buttons():
            if buttons.buttonRole(button) == QDialogButtonBox.AcceptRole:
                button.setObjectName("Primary")
        self.sheet_layout.addWidget(buttons)

    def fold_rows(self, form: QFormLayout, fields: list, *, opened: bool) -> QPushButton:
        """Keep the rows that are rarely needed behind "Mais detalhes"."""
        button = more_details_button()
        first = min(form.getWidgetPosition(field)[0] for field in fields)
        form.insertRow(first, "", button)

        def show(visible: bool) -> None:
            for field in fields:
                form.setRowVisible(field, visible)
            QTimer.singleShot(0, self, self.refit_sheet)

        button.toggled.connect(show)
        button.setChecked(opened)
        show(opened)
        self.details_btn = button
        return button

    def set_content_layout(self, layout):
        if self.SHOW_SHEET_TITLE:
            title = QLabel(self.windowTitle(), self.sheet)
            title.setObjectName("SectionTitle")
            title.setWordWrap(True)
            title.setVisible(bool(self.windowTitle()))
            self.windowTitleChanged.connect(title.setText)
            self.windowTitleChanged.connect(
                lambda text: title.setVisible(bool(text))
            )
            self.sheet_layout.addWidget(title)
            self.sheet_title = title
        # BUG-AUD-C133: wrap the sheet body in a transparent QScrollArea so
        # tall forms keep the action buttons reachable on 768p/HiDPI screens.
        scroll = QScrollArea(self.sheet)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        scroll.setMinimumSize(0, 0)
        scroll.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        scroll.setStyleSheet(
            "QScrollArea { background: transparent; border: none; } "
            "QWidget#LiquidSheetScrollContent { background: transparent; }"
        )
        content = QWidget(scroll)
        content.setObjectName("LiquidSheetScrollContent")
        content.setLayout(layout)
        scroll.setWidget(content)
        scroll.setFocusPolicy(Qt.NoFocus)
        self._content_scroll = scroll
        self.sheet_layout.addWidget(scroll, 1)

    def closeEvent(self, event) -> None:  # type: ignore[override]
        # BUG-AUD-C136: a fast close during the 450ms slide-in must stop the
        # running QPropertyAnimation or it keeps ticking against a sheet that
        # is being torn down (RuntimeError: wrapped C/C++ object deleted).
        anim = getattr(self, "anim", None)
        if anim is not None:
            anim.stop()
        super().closeEvent(event)

    def reject(self) -> None:  # type: ignore[override]
        anim = getattr(self, "anim", None)
        if anim is not None:
            anim.stop()
        super().reject()

    def done(self, r) -> None:  # type: ignore[override]
        anim = getattr(self, "anim", None)
        if anim is not None:
            anim.stop()
        super().done(r)

    MINIMUM_OWNER_HEIGHT = 320

    @classmethod
    def _visible_owner_area(cls, owner: QWidget) -> QRect:
        """Return the part of the owner that is on screen, in global coordinates.

        A page inside the scroll area can be much taller than the window, so
        covering all of it would push the action buttons off-screen.
        """
        window = owner.window()
        area = QRect(owner.mapToGlobal(QPoint(0, 0)), owner.size())
        ancestor = owner
        while ancestor is not window and ancestor.parentWidget() is not None:
            ancestor = ancestor.parentWidget()
            area = area.intersected(
                QRect(ancestor.mapToGlobal(QPoint(0, 0)), ancestor.size())
            )
        owner_height = min(owner.height(), cls.MINIMUM_OWNER_HEIGHT)
        if area.isEmpty() or area.height() < owner_height:
            area = QRect(window.mapToGlobal(QPoint(0, 0)), window.size())
        return QRect(area.topLeft(), area.size().expandedTo(QSize(1, 1)))

    def showEvent(self, event):
        super().showEvent(event)
        prepare_form_fields(self.sheet)
        QTimer.singleShot(0, self, lambda: focus_first_field(self))
        if self.parent():
            # The sheet covers its parent widget.  When the parent is a plain
            # child page (e.g. an inner QStackedWidget page) its geometry() is
            # expressed in the parent widget's own coordinates, so assigning
            # it directly would anchor the dialog to (0, 0) of the window and
            # shift the sheet.  mapToGlobal() yields true top-level
            # coordinates in both cases, including offsets from sticky bars
            # and window frames.
            area = self._visible_owner_area(self.parent())
            self.setMinimumSize(
                min(self.minimumWidth(), area.width()),
                min(self.minimumHeight(), area.height()),
            )
            self.setGeometry(area)

        w, h = self._fit_sheet()
        end_y = max(0, (self.height() - h) // 2)
        end_x = max(0, (self.width() - w) // 2)
        # Keep the complete sheet inside the dialog from the first frame.  A
        # fully off-screen starting point could remain visible under heavy UI
        # load if the animation timer was temporarily starved.
        lowest_visible_y = max(0, self.height() - h)
        start_y = min(lowest_visible_y, end_y + 48)

        self.sheet.setGeometry(end_x, start_y, w, h)

        self.anim = QPropertyAnimation(self.sheet, b"pos")
        self.anim.setDuration(450)
        self.anim.setStartValue(QPoint(end_x, start_y))
        self.anim.setEndValue(QPoint(end_x, end_y))
        self.anim.setEasingCurve(QEasingCurve.OutBack)
        self.anim.start()

    def refit_sheet(self) -> None:
        """Follow rows that were shown or hidden while the form is open."""
        if not self.isVisible():
            return
        anim = getattr(self, "anim", None)
        if anim is not None:
            anim.stop()
        w, h = self._fit_sheet()
        self.sheet.setGeometry(
            max(0, (self.width() - w) // 2), max(0, (self.height() - h) // 2), w, h
        )

    def _fit_sheet(self) -> tuple[int, int]:
        """Size the sheet to its content, inside the window."""
        self.sheet.setMinimumSize(0, 0)
        self.sheet.setMaximumHeight(16_777_215)
        body = getattr(self, "_content_scroll", None)
        if body is not None and body.widget().layout() is not None:
            body.widget().layout().activate()
        # BUG-AUD-C133: cap the sheet height so tall scrollable forms never
        # push the action buttons off-screen on 768p/HiDPI displays.
        self.sheet.adjustSize()
        self.sheet.setMinimumSize(0, 0)
        scroll = getattr(self, "_content_scroll", None)
        preferred_w = max(480, self.sheet.width())
        preferred_h = self.sheet.height()
        margins = self.sheet_layout.contentsMargins()
        # The stylesheet border also takes room inside the sheet.
        border = self.sheet.size() - self.sheet.contentsRect().size()
        horizontal = margins.left() + margins.right() + border.width()
        vertical = margins.top() + margins.bottom() + border.height()
        if scroll is not None:
            scroll.setMinimumHeight(0)
            # Rows that cannot wrap, such as long checkboxes, widen the sheet
            # instead of being cut off behind a horizontal scrollbar.
            preferred_w = max(
                preferred_w,
                scroll.widget().minimumSizeHint().width()
                + scroll.verticalScrollBar().sizeHint().width()
                + horizontal,
            )
        w = min(preferred_w, self.sheet.maximumWidth(), max(1, self.width() - 24))
        if scroll is not None:
            inner_width = max(1, w - horizontal)
            fixed_h = 0
            for index in range(self.sheet_layout.count()):
                item = self.sheet_layout.itemAt(index)
                if item.widget() is scroll:
                    continue
                fixed_h += self.sheet_layout.spacing() + (
                    item.heightForWidth(inner_width)
                    if item.hasHeightForWidth()
                    else item.sizeHint().height()
                )
            content = scroll.widget()
            content_h = max(
                content.sizeHint().height(), content.heightForWidth(inner_width)
            )
            preferred_h = max(preferred_h, content_h + fixed_h + vertical)
        # A minimum of 320 would overflow a short owner; the body already scrolls.
        max_h = max(1, self.height() - 60)
        h = min(preferred_h, max_h)
        self.sheet.setFixedHeight(h)
        return w, h

    def hideEvent(self, event):
        if self.parent() and self.parent().graphicsEffect() is not None:
            self.parent().setGraphicsEffect(None)
        super().hideEvent(event)

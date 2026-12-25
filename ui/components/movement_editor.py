"""Correct the usual fields of a movement beside the list, without a window."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ui.core.widgets import EuroSpinBox
from utils.helpers import row_get, safe_float


class MovementEditor(QWidget):
    save_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.tx_id: int | None = None
        self._loaded: dict[str, Any] = {}
        self._sign = -1
        form = QVBoxLayout(self)
        form.setContentsMargins(0, 0, 0, 0)
        form.setSpacing(3)
        self.description = QLineEdit()
        self.amount = EuroSpinBox()
        self.amount.setRange(0.0, 1_000_000)
        self.amount.setDecimals(2)
        self.amount.setSuffix(" €")
        self.category = QComboBox()
        self.account = QComboBox()
        self.notes = QPlainTextEdit()
        self.notes.setTabChangesFocus(True)
        self.notes.setFixedHeight(64)
        for label, field in (
            ("&Descrição", self.description),
            ("&Valor", self.amount),
            ("&Categoria", self.category),
            ("C&onta", self.account),
            ("No&tas", self.notes),
        ):
            field.setMinimumWidth(0)
            field.setAccessibleName(label.replace("&", ""))
            title = QLabel(label)
            title.setObjectName("TodayWhen")
            title.setBuddy(field)
            form.addWidget(title)
            form.addWidget(field)
            form.addSpacing(5)
        buttons = QHBoxLayout()
        self.undo_btn = QPushButton("Repor")
        self.undo_btn.setObjectName("Secondary")
        self.save_btn = QPushButton("Guardar")
        self.save_btn.setObjectName("Primary")
        self.save_btn.setToolTip("Guardar  [Enter]")
        for button in (self.undo_btn, self.save_btn):
            # The fields must not jump when the buttons appear.
            policy = button.sizePolicy()
            policy.setRetainSizeWhenHidden(True)
            button.setSizePolicy(policy)
        buttons.addStretch(1)
        buttons.addWidget(self.undo_btn)
        buttons.addWidget(self.save_btn)
        form.addLayout(buttons)

        self.undo_btn.clicked.connect(self.restore)
        self.save_btn.clicked.connect(self.save_requested)
        self.description.returnPressed.connect(self._save_if_changed)
        self.amount.lineEdit().returnPressed.connect(self._save_if_changed)
        self.description.textChanged.connect(self._show_state)
        self.amount.valueChanged.connect(self._show_state)
        self.category.currentIndexChanged.connect(self._show_state)
        self.account.currentIndexChanged.connect(self._show_state)
        self.notes.textChanged.connect(self._show_state)
        self._show_state()

    def load(self, row: Any, categories: list[str], accounts: list[str]) -> None:
        """Show a movement; unsaved typing on the same movement is kept."""
        tx_id = int(row_get(row, "id") or 0)
        if tx_id == self.tx_id and self.changes():
            return
        amount = safe_float(row_get(row, "amount"))
        self._sign = 1 if amount > 0 else -1
        self._loaded = {
            "description": str(row_get(row, "description") or ""),
            "amount": round(abs(amount), 2),
            "category": str(row_get(row, "category") or ""),
            "account": str(row_get(row, "account") or ""),
            "notes": str(row_get(row, "notes") or ""),
        }
        self.tx_id = tx_id
        for combo, names, key in (
            (self.category, categories, "category"),
            (self.account, accounts, "account"),
        ):
            current = self._loaded[key]
            combo.blockSignals(True)
            combo.clear()
            combo.addItems(names if current in names else [current, *names])
            combo.blockSignals(False)
        self.restore()

    def restore(self) -> None:
        if not self._loaded:
            return
        self.description.setText(self._loaded["description"])
        self.description.setCursorPosition(0)
        self.amount.setValue(self._loaded["amount"])
        self.category.setCurrentIndex(self.category.findText(self._loaded["category"]))
        self.account.setCurrentIndex(self.account.findText(self._loaded["account"]))
        self.notes.setPlainText(self._loaded["notes"])
        self._show_state()

    def clear(self) -> None:
        """Forget the movement, so nothing private stays in the fields."""
        self.tx_id = None
        self._loaded = {}
        self.description.clear()
        self.amount.setValue(0)
        self.category.clear()
        self.account.clear()
        self.notes.clear()

    def changes(self) -> dict[str, Any]:
        """Only the fields that differ from what is saved."""
        if self.tx_id is None:
            return {}
        now = {
            "description": self.description.text().strip(),
            "amount": round(self.amount.value(), 2),
            "category": self.category.currentText(),
            "account": self.account.currentText(),
            "notes": self.notes.toPlainText(),
        }
        changed = {
            key: value for key, value in now.items() if value != self._loaded.get(key)
        }
        if changed.get("description") == self._loaded["description"].strip():
            changed.pop("description")
        if "amount" in changed:
            changed["amount"] *= self._sign
        return changed

    def _save_if_changed(self) -> None:
        if self.changes():
            self.save_requested.emit()

    def _show_state(self, *_args: Any) -> None:
        changed = bool(self.changes())
        self.save_btn.setVisible(changed)
        self.undo_btn.setVisible(changed)


__all__ = ["MovementEditor"]

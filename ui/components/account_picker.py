"""Choose an account from those that exist, so a typo never creates one."""

from __future__ import annotations

from typing import Any

from PySide6.QtWidgets import QComboBox, QDialog, QDialogButtonBox, QFormLayout, QWidget

from ui.components.category_picker import with_new_button
from utils.helpers import row_get


def account_names(repo: Any) -> list[str]:
    names = [str(row_get(row, "name") or "").strip() for row in repo.financial_accounts()]
    names = [name for name in dict.fromkeys(names) if name]
    return names if "Conta principal" in names else ["Conta principal", *names]


def fill_accounts(combo: QComboBox, repo: Any, chosen: str = "") -> None:
    combo.clear()
    combo.addItems(account_names(repo))
    if chosen:
        select_account(combo, chosen)


def select_account(combo: QComboBox, name: str) -> None:
    """Show an account that is no longer in the list instead of another one."""
    if combo.findText(name) < 0:
        combo.addItem(name)
    combo.setCurrentIndex(combo.findText(name))


def with_new_account(parent: QWidget, combo: QComboBox, repo: Any) -> QWidget:
    """The list with a "+" that opens the form of a new account."""
    host, button = with_new_button(combo)
    button.setToolTip("Nova conta")
    button.setAccessibleName("Nova conta")

    def create() -> None:
        from ui.pages.catalog import new_account

        name = new_account(parent, repo)
        if name:
            select_account(combo, name)

    button.clicked.connect(create)
    return host


def choose_account(parent: QWidget, repo: Any, title: str) -> str:
    dialog = QDialog(parent)
    dialog.setWindowTitle(title)
    dialog.setMinimumWidth(380)
    form = QFormLayout(dialog)
    combo = QComboBox()
    combo.setAccessibleName("Conta")
    fill_accounts(combo, repo)
    form.addRow("Conta", with_new_account(dialog, combo, repo))
    buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
    buttons.button(QDialogButtonBox.Save).setText("Alterar")
    buttons.button(QDialogButtonBox.Cancel).setText("Cancelar")
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    form.addWidget(buttons)
    try:
        return combo.currentText() if dialog.exec() == QDialog.Accepted else ""
    finally:
        dialog.deleteLater()


__all__ = ["account_names", "choose_account", "fill_accounts", "select_account", "with_new_account"]

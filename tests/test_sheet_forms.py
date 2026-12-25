"""Sheet forms show a title and keep Portuguese action buttons on screen."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication,
    QDialogButtonBox,
    QLineEdit,
    QMessageBox,
    QWidget,
)

import ui.dialogs as dialogs
import ui.pages.catalog as catalog
from database.engine import FinanceDB
from database.repo import Repo
from ui.core.standard_text import install_portuguese_standard_text
from ui.core.theme import Theme


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    install_portuguese_standard_text(app)
    return app


@pytest.fixture
def repo(tmp_path):
    value = Repo(FinanceDB(tmp_path / "finance.sqlite3"))
    yield value
    value.close()


@pytest.fixture
def host(qapp, repo):
    window = QWidget()
    window.repo = repo
    window.theme = Theme()
    window.setAttribute(Qt.WA_DontShowOnScreen, True)
    window.setStyleSheet(window.theme.stylesheet())
    window.resize(1100, 640)
    window.show()
    yield window
    window.close()


HOLDING = {
    "id": 1, "name": "Ações", "value": 48512.84, "cost_basis": 41000.0,
    "cost_basis_known": 1, "currency": "EUR", "account": "Manual", "fees": 0,
}
FORMS = {
    "Novo pagamento": lambda r, w: dialogs.ScheduledPaymentDialog(r, w),
    "Nova meta mensal": lambda r, w: dialogs.MonthlyGoalDialog(r, "2026-12", w),
    "Novo objetivo": lambda r, w: dialogs.GoalDialog(r, w),
    "Orçamento · Lazer": lambda r, w: dialogs.BudgetEditDialog("Lazer", 100.0, w),
    "Nova subscrição": lambda r, w: dialogs.SubscriptionDialog(r, w),
    "Novo investimento": lambda r, w: dialogs.HoldingDialog(w),
    "Vender ou fechar posição": lambda r, w: dialogs.ClosePositionDialog(w, HOLDING),
    "Nova conta": lambda r, w: catalog.AccountDialog(w),
    "Nova categoria": lambda r, w: catalog.CategoryDialog(w),
    "Nova dívida": lambda r, w: dialogs.LiabilityDialog(w),
    "Nova compra planeada": lambda r, w: dialogs.PlannedPurchaseDialog(w),
    "Assistente de Orçamento - 2026-12": lambda r, w: dialogs.BudgetAssistantDialog(r, "2026-12", w),
    "Nova transferência": lambda r, w: dialogs.TransferDialog(r, w),
}


@pytest.mark.parametrize("title", FORMS)
def test_form_has_title_and_fixed_portuguese_buttons(qapp, repo, host, title):
    dialog = FORMS[title](repo, host)
    dialog.setAttribute(Qt.WA_DontShowOnScreen, True)
    try:
        dialog.show()
        QTest.qWait(30)
        assert dialog.sheet_title.text() == title
        assert dialog.sheet_title.isVisible()
        scroll = dialog._content_scroll
        assert scroll.horizontalScrollBar().maximum() == 0
        box = dialog.findChild(QDialogButtonBox)
        assert not scroll.isAncestorOf(box)
        labels = [button.text().replace("&", "") for button in box.buttons()]
        assert "Cancelar" in labels
        assert not {"Save", "Cancel", "OK"} & set(labels)
        for button in box.buttons():
            area = QRect(button.mapTo(dialog.sheet, QPoint(0, 0)), button.size())
            assert dialog.sheet.rect().contains(area)
            assert button.visibleRegion().boundingRect().size() == button.size()
        assert dialog.rect().contains(dialog.sheet.geometry())
    finally:
        dialog.reject()
        dialog.deleteLater()


def test_title_follows_a_later_change(qapp, repo, host):
    dialog = dialogs.GoalDialog(repo, host)
    dialog.setWindowTitle("Editar objetivo")
    assert dialog.sheet_title.text() == "Editar objetivo"
    dialog.deleteLater()


def test_sale_form_uses_portuguese_amounts_and_dates(qapp, host):
    dialog = dialogs.ClosePositionDialog(host, HOLDING)
    texts = " ".join(label.text() for label in dialog.findChildren(dialogs.QLabel))
    assert "41000.00" not in texts and "7.512,84" not in texts
    assert dialogs.eur(41000.0) in texts and dialogs.eur(7512.84) in texts
    assert dialog.sale_date.displayFormat() == "dd/MM/yyyy"
    # Storage keeps the ISO date whatever the display format is.
    assert dialog.get_data()["sale_date"] == dialog.sale_date.date().toString("yyyy-MM-dd")
    dialog.deleteLater()


def test_questions_and_edit_menus_are_in_portuguese(qapp):
    box = QMessageBox(QMessageBox.Question, "a", "b", QMessageBox.Yes | QMessageBox.No)
    assert {button.text().replace("&", "") for button in box.buttons()} == {"Sim", "Não"}
    box.deleteLater()
    editor = QLineEdit()
    menu = editor.createStandardContextMenu()
    texts = [action.text().split("\t")[0].replace("&", "") for action in menu.actions()]
    assert "Copiar" in texts and "Copy" not in texts
    assert qapp.translate("Other", "Save") == "Save"
    menu.deleteLater()
    editor.deleteLater()

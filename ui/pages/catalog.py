"""Accounts and categories: see them, create them and keep them tidy."""

from __future__ import annotations

from datetime import date, timedelta
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QDate, QPoint, Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QDateEdit,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from database.repo.catalog import FIXED_CATEGORIES, MAX_NAME_LENGTH
from ui.components.cards import GlassCard, MetricCard
from ui.components.category_badge import category_pixmap
from ui.components.elided_label import ElidedLabel
from ui.core.layouts import FlowLayout
from ui.core.page import BasePage
from ui.core.theme import apply_menu_theme
from ui.core.widgets import EuroSpinBox, LiquidSheetDialog, prepare_date_edit
from utils.app_logging import log_exception
from utils.category_style import ICONS, PALETTE, category_color, category_icon
from utils.account_kinds import DEFAULT_KIND, KINDS
from utils.helpers import APP_TITLE, BLUE, GREEN, RED, eur, parse_date, safe_float, table_date

if TYPE_CHECKING:
    from main import LiquidFinanceApp


class AccountDialog(LiquidSheetDialog):
    """Name an account and say what it holds today."""

    def __init__(
        self,
        parent: QWidget,
        row: Any | None = None,
        balance: float = 0.0,
        kind: str = DEFAULT_KIND,
    ):
        super().__init__(parent)
        self.setWindowTitle("Editar conta" if row is not None else "Nova conta")
        self.setMinimumWidth(440)
        form = QFormLayout()
        self.set_content_layout(form)
        self.name = QLineEdit(str(row["name"]) if row is not None else "")
        self.name.setMaxLength(MAX_NAME_LENGTH)
        self.name.setPlaceholderText("Ex.: Ordenado CGD, Poupança, Dinheiro")
        self.balance = EuroSpinBox()
        self.balance.setRange(-100_000_000, 100_000_000)
        self.balance.setSuffix(" €")
        self.kind = QComboBox()
        for option in KINDS.values():
            self.kind.addItem(f"{option.icon}  {option.label}", option.key)
        self.kind.setCurrentIndex(max(0, self.kind.findData(kind)))
        self._owed = kind == "credit"
        # A card is asked for by what is owed on it, as its statement shows it.
        self.balance.setValue(-balance if self._owed else balance)
        self.day = QDateEdit()
        prepare_date_edit(self.day)
        self.day.setDate(QDate.currentDate())
        self.day.setMaximumDate(QDate.currentDate())
        self.day.setToolTip("A app soma a este saldo os movimentos feitos depois deste dia.")
        form.addRow("Nome", self.name)
        form.addRow("Tipo", self.kind)
        self.balance_label = QLabel()
        form.addRow(self.balance_label, self.balance)
        form.addRow("No fim do dia", self.day)
        self.kind.currentIndexChanged.connect(self._kind_changed)
        self._name_balance()
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Save).setText("Guardar")
        buttons.button(QDialogButtonBox.Cancel).setText("Cancelar")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.set_action_buttons(buttons)

    def _kind_changed(self) -> None:
        owed = self.kind_key() == "credit"
        if owed != self._owed:
            self._owed = owed
            self.balance.setValue(-self.balance.value())
        self._name_balance()

    def _name_balance(self) -> None:
        self.balance_label.setText("Quanto deves" if self._owed else "Saldo")
        self.balance.setAccessibleName(self.balance_label.text())

    def kind_key(self) -> str:
        return str(self.kind.currentData())

    def balance_value(self) -> float:
        value = self.balance.value()
        return -value if self._owed and value else value

    def day_text(self) -> str:
        return self.day.date().toString("yyyy-MM-dd")


class CategoryDialog(LiquidSheetDialog):
    """Name, kind, colour and icon of a category."""

    def __init__(self, parent: QWidget, row: Any | None = None, kind: str = "expense"):
        super().__init__(parent)
        name = str(row["name"]) if row is not None else ""
        self.setWindowTitle("Editar categoria" if row is not None else "Nova categoria")
        self.setMinimumWidth(480)
        layout = QVBoxLayout()
        self.set_content_layout(layout)
        form = QFormLayout()
        self.name = QLineEdit(name)
        self.name.setMaxLength(MAX_NAME_LENGTH)
        self.name.setPlaceholderText("Ex.: Jardim, Presentes, Filhos")
        self.kind = QComboBox()
        self.kind.addItem("Despesa", "expense")
        self.kind.addItem("Receita", "income")
        self.kind.setCurrentIndex(max(0, self.kind.findData(kind)))
        if row is not None:
            self.kind.setCurrentIndex(self.kind.findData(str(row["kind"])))
            self.kind.setEnabled(False)
            self.kind.setToolTip("O tipo não muda depois de criada.")
        if name in FIXED_CATEGORIES:
            self.name.setEnabled(False)
            self.name.setToolTip("A app precisa desta categoria com este nome.")
        form.addRow("Nome", self.name)
        form.addRow("Tipo", self.kind)
        layout.addLayout(form)
        self.colour = category_color(name) if name else PALETTE[0]
        self.icon = category_icon(name) if name else ICONS[0]
        layout.addWidget(self._title("Cor"))
        self.colours = self._choices(layout, PALETTE, self.colour, self._pick_colour, True)
        layout.addWidget(self._title("Ícone"))
        self.icons = self._choices(layout, ICONS, self.icon, self._pick_icon, False)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Save).setText("Guardar")
        buttons.button(QDialogButtonBox.Cancel).setText("Cancelar")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.set_action_buttons(buttons)

    @staticmethod
    def _title(text: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName("TodayWhen")
        return label

    def _choices(
        self, layout: QVBoxLayout, values: tuple[str, ...], chosen: str, pick: Any, colour: bool
    ) -> QButtonGroup:
        host = QWidget()
        row = FlowLayout(host, margin=0, hspacing=6, vspacing=6)
        group = QButtonGroup(self)
        group.setExclusive(True)
        for value in dict.fromkeys((*values, chosen)):
            button = QPushButton("" if colour else value)
            button.setCheckable(True)
            button.setChecked(value.casefold() == chosen.casefold())
            button.setFixedSize(34, 34)
            button.setCursor(Qt.PointingHandCursor)
            button.setAccessibleName(f"{'Cor' if colour else 'Ícone'} {value}")
            button.setStyleSheet(
                "QPushButton { padding: 0; border-radius: 10px; font-size: 16px;"
                + (f" background: {value};" if colour else "")
                + " border: 1px solid rgba(148,163,184,0.45); }"
                "QPushButton:checked, QPushButton:focus { border: 3px solid "
                + ("palette(text)" if colour else "#0A84FF")
                + "; }"
            )
            button.clicked.connect(lambda _checked=False, v=value: pick(v))
            group.addButton(button)
            row.addWidget(button)
        host.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
        layout.addWidget(host)
        return group

    def _pick_colour(self, value: str) -> None:
        self.colour = value

    def _pick_icon(self, value: str) -> None:
        self.icon = value


class _CatalogPage(BasePage):
    entity = ""

    def _open_menu(self, button: QPushButton, entries: list[tuple[str, Any]]) -> None:
        menu = QMenu(button)
        apply_menu_theme(menu, self.app.theme)
        for text, action in entries:
            menu.addAction(text, action)
        menu.exec(button.mapToGlobal(QPoint(0, button.height() + 4)))

    def _try(self, action: Any, done: str) -> bool:
        """Run a change; a refusal is explained and nothing is altered."""
        try:
            action()
        except ValueError as exc:
            QMessageBox.warning(self, APP_TITLE, str(exc))
            return False
        except Exception as exc:
            log_exception(f"{type(self).__name__} change failed", exc)
            QMessageBox.critical(
                self, APP_TITLE, "Não foi possível guardar. Nada foi alterado."
            )
            return False
        self.app.notify_data_changed(done)
        self.refresh()
        return True

    def _remove(self, name: str, others: list[str]) -> None:
        noun = "conta" if self.entity == "account" else "categoria"
        usage = self.repo.entry_usage(self.entity, name)
        if usage < 0 or not others:
            QMessageBox.information(
                self, APP_TITLE, f"Tem de ficar pelo menos uma {noun}."
            )
            return
        target = ""
        if usage:
            dialog = MoveToDialog(self, noun, name, usage, others)
            if dialog.exec() != QDialog.Accepted:
                return
            target = dialog.target.currentText()
        elif (
            QMessageBox.question(
                self, APP_TITLE, f"Apagar a {noun} «{name}»? Não tem nada associado."
            )
            != QMessageBox.Yes
        ):
            return
        self._try(
            lambda: self.repo.remove_entry(self.entity, name, target),
            f"{noun.capitalize()} «{name}» apagada.",
        )

    @staticmethod
    def _clear(layout: Any) -> None:
        while layout.count():
            widget = layout.takeAt(0).widget()
            if widget is not None:
                widget.hide()
                widget.deleteLater()


def new_category(parent: QWidget, repo: Any, kind: str = "expense") -> str:
    """Ask for a category and create it; return its name, or an empty text."""
    dialog = CategoryDialog(parent, kind=kind)
    while dialog.exec() == QDialog.Accepted:
        try:
            name = repo.create_category(dialog.name.text(), str(dialog.kind.currentData()))
            repo.set_category_style(name, colour=dialog.colour, icon=dialog.icon)
        except ValueError as exc:
            QMessageBox.warning(parent, APP_TITLE, str(exc))
            continue
        except Exception as exc:
            log_exception("Failed to create a category", exc)
            QMessageBox.critical(
                parent, APP_TITLE, "Não foi possível guardar. Nada foi alterado."
            )
            continue
        return name
    return ""


def new_account(parent: QWidget, repo: Any) -> str:
    """Ask for an account and create it; return its name, or an empty text."""
    dialog = AccountDialog(parent)
    while dialog.exec() == QDialog.Accepted:
        try:
            name = repo.create_account(dialog.name.text())
            repo.set_account_kind(name, dialog.kind_key())
            repo.set_financial_account_reference(
                name, dialog.balance_value(), dialog.day_text(), balance_known=True
            )
        except ValueError as exc:
            QMessageBox.warning(parent, APP_TITLE, str(exc))
            continue
        except Exception as exc:
            log_exception("Failed to create an account", exc)
            QMessageBox.critical(
                parent, APP_TITLE, "Não foi possível guardar. Nada foi alterado."
            )
            continue
        return name
    return ""


class MoveToDialog(LiquidSheetDialog):
    """Never lose what an account or category holds."""

    def __init__(self, parent: QWidget, noun: str, name: str, usage: int, others: list[str]):
        super().__init__(parent)
        self.setWindowTitle(f"Apagar «{name}»")
        self.setMinimumWidth(440)
        form = QFormLayout()
        self.set_content_layout(form)
        text = QLabel(
            f"Tem {usage} registo{'s' if usage != 1 else ''}. Escolhe a {noun} que "
            f"fica com {'eles' if usage != 1 else 'ele'}."
        )
        text.setWordWrap(True)
        self.target = QComboBox()
        self.target.addItems(others)
        form.addRow(text)
        form.addRow("Passar para", self.target)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Save).setText("Passar e apagar")
        buttons.button(QDialogButtonBox.Cancel).setText("Cancelar")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.set_action_buttons(buttons)


class AccountsPage(_CatalogPage):
    entity = "account"

    def __init__(self, app: "LiquidFinanceApp"):
        super().__init__(app, "Contas", "Onde está o teu dinheiro e quanto tens em cada sítio")
        top = QHBoxLayout()
        self.transfer_btn = QPushButton("Transferir entre contas")
        self.transfer_btn.setObjectName("Secondary")
        self.add_btn = QPushButton("+ Nova conta")
        self.add_btn.setObjectName("Primary")
        top.addStretch()
        top.addWidget(self.transfer_btn)
        top.addWidget(self.add_btn)
        self.add_page_actions(top)
        self.summary = QGridLayout()
        self.summary.setSpacing(14)
        self.register_responsive_grid(self.summary, max_columns=4, min_column_width=190)
        self.body.addLayout(self.summary)
        self.cards = QGridLayout()
        self.cards.setSpacing(14)
        self.register_responsive_grid(self.cards, max_columns=3, min_column_width=290)
        self.body.addLayout(self.cards)
        self.add_btn.clicked.connect(lambda: self.add_account())
        self.transfer_btn.clicked.connect(self._transfer)
        self.refresh()

    def refresh(self) -> None:
        privacy = self.app.theme.privacy
        self._clear(self.summary)
        self._clear(self.cards)
        if not self.repo.financial_accounts():
            self.repo.ensure_financial_account("Conta principal")
        balances = {row["account"]: row for row in self.repo.account_balances()}
        accounts = self.repo.financial_accounts()
        missing = [
            row["name"] for row in accounts if not balances[row["name"]]["balance_known"]
        ]
        kinds = {row["name"]: self.repo.account_kind(row["name"]) for row in accounts}

        def total(*wanted: str) -> float:
            return sum(
                safe_float(balances[name]["balance"])
                for name, kind in kinds.items()
                if kind in wanted
            )

        metrics = [("Tudo junto", eur(total(*KINDS), privacy), "", GREEN, "🏦")]
        if "savings" in kinds.values():
            metrics += [
                (
                    "Para o dia a dia",
                    eur(total("current", "cash", "credit"), privacy),
                    "",
                    BLUE,
                    "👛",
                ),
                ("Em poupança", eur(total("savings"), privacy), "", GREEN, "🐷"),
            ]
        if "credit" in kinds.values():
            debt = max(0.0, -total("credit"))
            metrics.append(
                ("Em dívida nos cartões", eur(debt, privacy), "", RED if debt else GREEN, "💳")
            )
        for index, metric in enumerate(metrics):
            self.summary.addWidget(MetricCard(*metric), 0, index)
        self.transfer_btn.setVisible(len(accounts) > 1)
        last = {
            row["account"]: row["day"]
            for row in self.repo.q(
                "SELECT account, MAX(date) AS day FROM transactions "
                "WHERE date<=? GROUP BY account",
                (date.today().isoformat(),),
            )
        }
        for index, row in enumerate(accounts):
            self.cards.addWidget(
                self._account_card(
                    row,
                    safe_float(balances[row["name"]]["balance"]),
                    row["name"] not in missing,
                    str(last.get(row["name"]) or ""),
                ),
                index // 3,
                index % 3,
            )
        self.reflow_responsive_grid(self.summary)
        self.reflow_responsive_grid(self.cards)

    def _account_card(self, row: Any, balance: float, known: bool, last_day: str) -> GlassCard:
        name = str(row["name"])
        card = GlassCard(parent=self)
        kind = KINDS[self.repo.account_kind(name)]
        head = QHBoxLayout()
        title = ElidedLabel(f"{kind.icon}  {name}")
        title.setObjectName("SectionTitle")
        title.setToolTip(f"{name} · {kind.label}")
        menu = QPushButton("⋯")
        menu.setObjectName("Secondary")
        menu.setFixedSize(34, 30)
        menu.setStyleSheet("padding: 0px; border-radius: 9px;")
        menu.setAccessibleName(f"Opções da conta {name}")
        menu.clicked.connect(
            lambda: self._open_menu(
                menu,
                [
                    ("Ver movimentos", lambda: self._movements(name)),
                    ("Editar…", lambda: self.edit_account(row, balance)),
                    ("Apagar…", lambda: self._remove(name, self._others(name))),
                ],
            )
        )
        head.addWidget(title, 1)
        head.addWidget(menu)
        card.v.addLayout(head)
        owed = kind.key == "credit" and balance < 0
        value = QLabel(eur(-balance if owed else balance, self.app.theme.privacy))
        value.setObjectName("TodayAmount")
        value.setAccessibleName(f"{'Em dívida' if owed else 'Saldo'}: {value.text()}")
        if balance < 0 and known:
            value.setProperty("tone", "negative")
        card.v.addWidget(value)
        note = QLabel(
            ("Em dívida · " if owed else "")
            + (f"Último movimento a {table_date(last_day)}" if last_day else "Sem movimentos")
        )
        note.setObjectName("TodayDetail")
        if known:
            told = parse_date(row["reference_date"])
            if str(row["balance_source"] or "") == "manual_today":
                told += timedelta(days=1)
            note.setToolTip(
                f"Saldo que indicaste em {table_date(told.isoformat())}, "
                "mais os movimentos seguintes."
            )
        card.v.addWidget(note)
        if not known:
            fix = QPushButton("Indicar o saldo")
            fix.setObjectName("Secondary")
            fix.setToolTip("Este valor só soma os movimentos: falta o saldo com que começaste.")
            fix.clicked.connect(lambda: self.edit_account(row, balance, confirm=True))
            card.v.addWidget(fix, 0, Qt.AlignLeft)
        return card

    def _others(self, name: str) -> list[str]:
        return [r["name"] for r in self.repo.financial_accounts() if r["name"] != name]

    def _remember(self, what: str, name: str, before: dict[str, Any] | None) -> None:
        stable_id, _name = self.repo.account_identity(name)
        self.app.change_journal_service.record_settings_change(
            "financial_accounts", {"stable_id": stable_id}, before, label=f"{what} · {name}"
        )

    def add_account(self) -> bool:
        dialog = AccountDialog(self.app)

        def create() -> None:
            name = self.repo.create_account(dialog.name.text())
            self.repo.set_account_kind(name, dialog.kind_key())
            self.repo.set_financial_account_reference(
                name, dialog.balance_value(), dialog.day_text(), balance_known=True
            )
            self._remember("Nova conta", name, None)

        while dialog.exec() == QDialog.Accepted:
            if self._try(create, "Conta criada."):
                return True
        return False

    def give_first_balance(self) -> bool:
        """The first step of a new profile: how much is in the account."""
        rows = self.repo.financial_accounts()
        row = next((r for r in rows if not int(r["balance_known"] or 0)), None)
        if row is None:
            return self.add_account()
        return self.edit_account(row, 0.0, confirm=True)

    def edit_account(self, row: Any, balance: float, *, confirm: bool = False) -> bool:
        """``confirm``: the form was opened to state the balance, even if zero."""
        dialog = AccountDialog(
            self.app, row, balance, self.repo.account_kind(str(row["name"]))
        )
        before = (dialog.balance_value(), dialog.day_text())

        def save() -> None:
            name = self.repo.rename_entry("account", str(row["name"]), dialog.name.text())
            self.repo.set_account_kind(name, dialog.kind_key())
            after = (dialog.balance_value(), dialog.day_text())
            # A new name alone does not say anything about the balance.
            if confirm or after != before:
                told = {
                    key: row[key]
                    for key in (
                        "reference_balance", "reference_date", "balance_known", "balance_source",
                    )
                }
                self.repo.set_financial_account_reference(name, *after, balance_known=True)
                self._remember("Saldo", name, told)

        while dialog.exec() == QDialog.Accepted:
            if self._try(save, "Conta guardada."):
                return True
        return False

    def _transfer(self) -> None:
        self.app.pages["movimentos"].add_transfer()
        self.refresh()

    def _movements(self, name: str) -> None:
        self.app.goto("movimentos")
        page = self.app.pages["movimentos"]
        page._reset_page_filters()
        page.period.setCurrentText("Tudo")
        page.search.setText(name)


class CategoriesPage(_CatalogPage):
    entity = "category"

    def __init__(self, app: "LiquidFinanceApp"):
        super().__init__(app, "Categorias", "Cor e ícone iguais nas listas e nos gráficos")
        top = QHBoxLayout()
        self.add_btn = QPushButton("+ Nova categoria")
        self.add_btn.setObjectName("Primary")
        top.addStretch()
        top.addWidget(self.add_btn)
        self.add_page_actions(top)
        self.grids: dict[str, QGridLayout] = {}
        for kind, title in (("expense", "Despesas"), ("income", "Receitas")):
            card = GlassCard(title, strong=True)
            card.setProperty("pageCardKey", f"categories_{kind}")
            grid = QGridLayout()
            grid.setSpacing(10)
            self.register_responsive_grid(grid, max_columns=3, min_column_width=270)
            card.v.addLayout(grid)
            self.grids[kind] = grid
            self.body.addWidget(card)
        self.add_btn.clicked.connect(lambda: self.add_category())
        self.refresh()

    def refresh(self) -> None:
        first = date.today().replace(day=1).isoformat()
        spent = {
            row[0]: row[1]
            for row in self.repo.top_categories_payment_period(
                first, date.today().isoformat()
            )
        }
        for kind, grid in self.grids.items():
            self._clear(grid)
            for index, row in enumerate(self.repo.category_rows(kind)):
                grid.addWidget(
                    self._category_row(row, safe_float(spent.get(row["name"]))),
                    index // 3,
                    index % 3,
                )
            self.reflow_responsive_grid(grid)

    def _category_row(self, row: Any, spent: float) -> QWidget:
        name = str(row["name"])
        host = QPushButton()
        host.setObjectName("CategoryRow")
        host.setCursor(Qt.PointingHandCursor)
        host.setMinimumHeight(48)
        host.setAccessibleName(f"Editar categoria {name}")
        host.clicked.connect(lambda: self.edit_category(row))
        line = QHBoxLayout(host)
        line.setContentsMargins(10, 6, 6, 6)
        line.setSpacing(10)
        badge = QLabel()
        badge.setPixmap(category_pixmap(name, 30, self.devicePixelRatioF()))
        title = ElidedLabel(name)
        title.setObjectName("TodayName")
        value = QLabel(eur(spent, self.app.theme.privacy) if spent else "")
        value.setObjectName("TodayDetail")
        value.setToolTip("Gasto este mês")
        for label in (badge, title, value):
            label.setAttribute(Qt.WA_TransparentForMouseEvents)
        line.addWidget(badge)
        line.addWidget(title, 1)
        line.addWidget(value)
        if name in FIXED_CATEGORIES:
            line.addSpacing(32 + line.spacing())  # keeps the amounts in one column
        else:
            menu = QPushButton("⋯")
            menu.setObjectName("Secondary")
            menu.setFixedSize(32, 28)
            menu.setStyleSheet("padding: 0px; border-radius: 9px;")
            menu.setAccessibleName(f"Opções da categoria {name}")
            menu.clicked.connect(
                lambda: self._open_menu(
                    menu,
                    [
                        ("Editar…", lambda: self.edit_category(row)),
                        ("Apagar…", lambda: self._remove(name, self._others(row))),
                    ],
                )
            )
            line.addWidget(menu)
        return host

    def _others(self, row: Any) -> list[str]:
        return [
            r["name"]
            for r in self.repo.category_rows(str(row["kind"]))
            if r["name"] != row["name"]
        ]

    def add_category(self) -> str:
        """Return the new category's name, or an empty text."""
        name = new_category(self.app, self.repo)
        if name:
            self.app.notify_data_changed("Categoria criada.")
            self.refresh()
        return name

    def edit_category(self, row: Any) -> bool:
        dialog = CategoryDialog(self.app, row)

        def save() -> None:
            name = self.repo.rename_entry("category", str(row["name"]), dialog.name.text())
            self.repo.set_category_style(name, colour=dialog.colour, icon=dialog.icon)

        while dialog.exec() == QDialog.Accepted:
            if self._try(save, "Categoria guardada."):
                return True
        return False


__all__ = ["AccountsPage", "CategoriesPage", "new_category"]

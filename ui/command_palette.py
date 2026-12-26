"""Command Palette 2.0 (Ctrl+K): actions, all 29 routes with synonyms, and live movement search."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Callable

from PySide6.QtCore import QEvent, QObject, Qt, QTimer
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from services.quick_entry import SpendQuestion, parse_entry, parse_question
from services.spending_allowance import answer_purchase, current_allowance
from ui.named_views import View, palette_views
from ui.navigation import all_navigation_items, navigation_key_for_page
from ui.workers import AsyncTask
from ui.search_routing import SYNONYMS, simplify
from utils.helpers import eur, row_get, safe_float, table_date

if TYPE_CHECKING:
    from main import LiquidFinanceApp


@dataclass(frozen=True, slots=True)
class CommandEntry:
    kind: str  # "action" | "page" | "movement" | "view" | "answer"
    title: str
    badge: str
    search_terms: str
    payload: Any
    route: str = ""
    button: str = ""


def _match_score(query: str, text: str) -> int:
    if not query:
        return 1
    haystack = simplify(text)
    if not haystack:
        return 0
    if query == haystack:
        return 100
    if haystack.startswith(query):
        return 80
    tokens = query.split()
    if all(tok in haystack for tok in tokens):
        if any(word.startswith(tokens[0]) for word in haystack.split()):
            return 60
        return 40
    return 0


def _quick_actions(
    app: "LiquidFinanceApp",
) -> list[tuple[str, str, str, Callable[[], None] | None, str, str]]:
    dark = bool(getattr(getattr(app, "theme", None), "dark", False))
    privacy = bool(getattr(getattr(app, "theme", None), "privacy", False))
    return [
        (
            "＋  Novo movimento",
            "Ação · Ctrl+N",
            "novo movimento adicionar despesa receita lancamento transacao",
            lambda: app.quick_add(),
            "quick_btn",
            "",
        ),
        (
            "🧾  Ler Fatura PT / QR AT…",
            "Ação · Fatura",
            "fatura qr at nif atcud e-fatura pdf recibo irs",
            lambda: app.pages["movimentos"].import_pt_invoice_or_qr(),
            "pt_invoice_btn",
            "movimentos",
        ),
        (
            "☀️  Mudar para Tema Claro" if dark else "🌙  Mudar para Tema Escuro",
            "Ação · Tema",
            "tema escuro claro dark light modo noturno aparencia",
            lambda: app.toggle_dark_mode(),
            "theme_action",
            "",
        ),
        (
            "👁  Mostrar valores (desativar privacidade)"
            if privacy
            else "🙈  Ativar Modo Privacidade",
            "Ação · Privacidade",
            "privacidade esconder ocultar valores mascarar modo privado",
            lambda: app.toggle_privacy(),
            "privacy_btn",
            "",
        ),
        (
            "↶  Desfazer alteração mais recente",
            "Ação · Ctrl+Z",
            "desfazer undo reverter cancelar ultima alteracao",
            lambda: app.undo_latest_change(),
            "undo_btn",
            "",
        ),
        (
            "🔔  Abrir previsão e alertas",
            "Ação · Alertas",
            "alertas notificacoes avisos centro financeiro calendario",
            None,
            "alerts_btn",
            "centro",
        ),
        (
            "🏛️  Abrir Centro Fiscal PT (IRS & Anexo G/J)",
            "Ação · IRS",
            "irs fiscalidade imposto mais-valias anexo g j cripto fifo centro fiscal",
            lambda: app.pages["carteira"].open_tax_dialog(initial_tab=0),
            "tax_btn",
            "carteira",
        ),
        (
            "🧾  e-Fatura 2025/2026 & Deduções IRS",
            "Ação · Fiscal",
            "e-fatura efatura deducoes coleta ppr saude educacao rendas irs 2026",
            lambda: app.pages["carteira"].open_tax_dialog(initial_tab=1),
            "tax_btn",
            "carteira",
        ),
        (
            "⚡  Otimizador de Dívidas (Avalanche vs. Bola de Neve) & Euribor",
            "Ação · Dívidas",
            "dividas avalanche snowball bola de neve euribor credito habitacao amortizacao",
            lambda: app.pages["carteira"]._set_portfolio_section("debt"),
            "open_debt_optimizer_btn",
            "carteira",
        ),
        (
            "⚙️  Regras de categorias",
            "Ação · Regras",
            "regras categorizacao automatica dry-run pre-visualizar movimentos",
            lambda: app.pages["movimentos"].open_rule_manager(),
            "rule_manager_btn",
            "movimentos",
        ),
        (
            "☰  Alternar barra lateral",
            "Ação · Ctrl+B",
            "barra lateral sidebar menu compactar expandir",
            lambda: app.toggle_sidebar(),
            "toggle_btn",
            "",
        ),
        (
            "🔄  Atualizar página atual",
            "Ação · F5",
            "atualizar refresh recarregar dados",
            lambda: app.refresh_all(),
            "refresh_action",
            "",
        ),
        (
            "🛡️  Gestão de dados e backups",
            "Ação · Backup",
            "backup copia seguranca exportar importar base de dados",
            None,
            "",
            "gestao_dados",
        ),
    ]


def _route_enabled(app: "LiquidFinanceApp", route: str) -> bool:
    if not route:
        return True
    buttons = getattr(app, "nav_buttons", {})
    for key in {route, navigation_key_for_page(route)}:
        button = buttons.get(key)
        if button is not None and not button.isEnabled():
            return False
    return True


def _available(app: "LiquidFinanceApp", entry: CommandEntry) -> bool:
    if getattr(app, "_closing", False) or getattr(
        app, "_database_maintenance_active", False
    ):
        return False
    if not _route_enabled(app, entry.route):
        return False
    if entry.kind == "movement" and app.theme.privacy:
        return False
    owner = app
    if entry.route and entry.button and entry.button != "alerts_btn":
        # Never construct a lazy page just to rank commands.
        pages = getattr(app, "pages", {})
        owner = getattr(pages, "existing", pages.get)(entry.route)
    control = getattr(owner, entry.button, None) if entry.button else None
    return control is None or control.isEnabled()


def _movement_entries(rows: list[Any]) -> list[CommandEntry]:
    entries = []
    for row in rows:
        desc = str(row_get(row, "description") or "Movimento")
        cat = str(row_get(row, "category") or "Sem categoria")
        dt = table_date(row_get(row, "payment_date") or row_get(row, "date"))
        amount = eur(safe_float(row_get(row, "amount")), False)
        entries.append(
            CommandEntry(
                "movement",
                f"💳  {desc}  ·  {cat}  ({amount})",
                dt,
                "",
                {"id": int(row["id"])},
                route="movimentos",
            )
        )
    return entries


def _sentence_entry(raw_query: str, app: "LiquidFinanceApp") -> CommandEntry | None:
    """Turn a sentence with an amount into an answer or a movement to record."""
    if getattr(app, "_database_maintenance_active", False) or getattr(
        app, "_closing", False
    ):
        return None
    question = parse_question(raw_query)
    if question is not None:
        return _answer_entry(question, app)
    entry = parse_entry(raw_query)
    if entry is None or not _route_enabled(app, "movimentos"):
        return None
    category = _likely_category(app, entry.description, entry.amount)
    details = [
        entry.description,
        eur(abs(entry.amount), False),
        entry.day.strftime("%d/%m/%Y"),
        category or "sem categoria",
    ]
    if len(app.repo.financial_accounts()) > 1:
        details.append("Conta principal")
    return CommandEntry(
        "action",
        f"➕  {'Receita' if entry.amount > 0 else 'Despesa'}: " + " · ".join(details),
        "Registar",
        "",
        lambda: app.quick_add(
            description=entry.description,
            amount=abs(entry.amount),
            income=entry.amount > 0,
            day=entry.day,
            category=category,
            # Nothing is left to say: it was all read back in this line.
            ask=not (category and entry.certain),
        ),
        button="quick_btn",
    )


def _likely_category(app: "LiquidFinanceApp", description: str, amount: float) -> str:
    """The category of your rules, or of the last movement with the same name."""
    repo = getattr(app, "repo", None)
    by_rule = getattr(repo, "suggested_category_for_description", None)
    found = str(by_rule(description) or "") if callable(by_rule) else ""
    last_used = getattr(repo, "last_category_for_description", None)
    if not found and callable(last_used):
        found = str(last_used(description, income=amount > 0) or "")
    return found


def _answer_entry(
    question: SpendQuestion, app: "LiquidFinanceApp"
) -> CommandEntry | None:
    if app.theme.privacy:
        return CommandEntry(
            "answer", "🙈  Mostra os valores para veres a resposta", "Resposta", "", None
        )
    allowance = current_allowance(app.analytics_service)
    until = allowance.until.strftime("%d/%m")
    route = "orcamentos" if allowance.limited_by == "budget" else "centro"
    if question.amount is None:
        text = (
            f"💶  Podes gastar {eur(allowance.daily, False)} por dia até {until}"
            if allowance.amount > 0
            else "⚠️  Neste momento não há folga para gastar"
        )
        return CommandEntry("answer", text, "Resposta", "", route, route)
    answer = answer_purchase(allowance, question.amount)
    if answer.verdict == "yes":
        text = (
            f"✅  Sim. Ficas com {eur(answer.left, False)} até {until}, "
            f"{eur(answer.daily, False)} por dia"
        )
    elif answer.verdict == "budget":
        text = (
            f"⚠️  Tens saldo, mas passas o orçamento em {eur(-answer.left, False)}"
        )
        route = "orcamentos"
    else:
        text = (
            f"⛔  Não convém. Faltariam {eur(-answer.left, False)} "
            "para as contas dos próximos 30 dias"
        )
        route = "centro"
    return CommandEntry("answer", text, "Resposta", "", route, route)


def _can_search(raw_query: str, app: "LiquidFinanceApp") -> bool:
    return (
        len(raw_query.strip()) >= 2
        and not getattr(getattr(app, "theme", None), "privacy", True)
        and not getattr(app, "_database_maintenance_active", False)
        and not getattr(app, "_closing", False)
        and _route_enabled(app, "movimentos")
    )


def build_command_entries(
    raw_query: str,
    app: "LiquidFinanceApp",
    *,
    max_transactions: int = 6,
    views: list[View] | None = None,
    favorites: tuple[str, ...] | None = None,
) -> list[CommandEntry]:
    """Rank routes and commands without touching the ledger during dialog typing."""
    query = simplify(raw_query)
    scored: list[tuple[int, int, CommandEntry]] = []
    if favorites is None:
        settings = getattr(app, "_setting_list", None)
        favorites = (
            tuple(settings("sidebar_favorites", [])) if callable(settings) else ()
        )
    private = getattr(getattr(app, "theme", None), "privacy", True)
    recent = () if private else getattr(app, "_recent_pages", ())

    # Punctuation alone should never select the first quick action.
    if raw_query.strip() and not query:
        query = raw_query.strip()
    for idx, (title, badge, keywords, callback, button, route) in enumerate(
        _quick_actions(app)
    ):
        score = _match_score(query, f"{title} {keywords}")
        if not score or (not query and idx >= 5):
            continue
        entry = CommandEntry("action", title, badge, keywords, callback, route, button)
        scored.append((score + (15 if query else 10), idx, entry))

    for idx, route in enumerate(all_navigation_items()):
        label = route.label.replace("  ", " ")
        synonyms = " ".join(SYNONYMS.get(route.key, ()))
        terms = (
            f"{label} {route.compact_label} {route.key.replace('_', ' ')} {synonyms}"
        )
        badge, priority, order = "Página", 5, idx
        if route.key in recent:
            badge, priority, order = "Recente", 12, recent.index(route.key)
            terms += " recentes"
        if route.key in favorites:
            badge, priority, order = "★ Favorito", 14, favorites.index(route.key)
            terms += " favoritos"
        score = _match_score(query, terms)
        if score:
            scored.append(
                (
                    score + (5 if query else priority),
                    100 + order,
                    CommandEntry("page", label, badge, terms, route.key, route.key),
                )
            )

    for idx, (title, keywords, callback, route) in enumerate(
        palette_views(app) if views is None else views
    ):
        score = _match_score(query, f"{title} {keywords}")
        if score:
            scored.append(
                (
                    score + 7,
                    200 + idx,
                    CommandEntry(
                        "view", title, "Vista", keywords, callback, route,
                        {"carteira": "tax_btn", "analises": "compare_btn"}.get(route, ""),
                    ),
                )
            )

    scored.sort(key=lambda item: (-item[0], item[1]))
    entries = [entry for _score, _order, entry in scored]
    sentence = _sentence_entry(raw_query, app)
    if sentence is not None:
        # A bare number may belong to a name: then the search itself comes first.
        unsure = sentence.kind == "action" and not parse_entry(raw_query).certain
        entries.insert(len(entries) if unsure else 0, sentence)
    if max_transactions > 0 and _can_search(raw_query, app):
        search = getattr(getattr(app, "repo", None), "transactions_filtered", None)
        if callable(search):
            entries.extend(
                _movement_entries(
                    search(search=raw_query.strip(), limit=max_transactions)
                )
            )
    return entries


class _PaletteKeyFilter(QObject):
    """Forward Up/Down/Page navigation from QLineEdit directly into QListWidget."""

    def __init__(self, results: QListWidget, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._results = results

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # type: ignore[override]
        if event.type() == QEvent.KeyPress:
            key = event.key()  # type: ignore[attr-defined]
            count = self._results.count()
            if count > 0 and key in (
                Qt.Key_Down,
                Qt.Key_Up,
                Qt.Key_PageDown,
                Qt.Key_PageUp,
            ):
                cur = self._results.currentRow()
                if key == Qt.Key_Down:
                    nxt = (cur + 1) % count
                elif key == Qt.Key_Up:
                    nxt = (cur - 1) % count
                elif key == Qt.Key_PageDown:
                    nxt = min(count - 1, cur + 5)
                else:
                    nxt = max(0, cur - 5)
                direction = 1 if key in (Qt.Key_Down, Qt.Key_PageDown) else -1
                for _ in range(count):
                    if self._results.item(nxt).flags() & Qt.ItemIsEnabled:
                        self._results.setCurrentRow(nxt)
                        break
                    nxt = (nxt + direction) % count
                return True
        return super().eventFilter(watched, event)


class CommandPaletteDialog(QDialog):
    """Spotlight-style Command Palette supporting actions, 29 pages, and live movements."""

    def __init__(self, app: "LiquidFinanceApp") -> None:
        super().__init__(app)
        self.app = app
        self.setObjectName("CommandPaletteDialog")
        self.setWindowTitle("Paleta de Comandos (Ctrl+K)")
        bounds = app.screen().availableGeometry()
        self.setMinimumSize(
            min(460, bounds.width() - 48), min(340, bounds.height() - 80)
        )
        self.resize(min(690, bounds.width() - 48), min(560, bounds.height() - 80))
        self.setStyleSheet(app.styleSheet())

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)

        header = QHBoxLayout()
        title_lbl = QLabel("⌘  Paleta de Comandos")
        title_lbl.setObjectName("SectionTitle")
        hint_lbl = QLabel("↑ ↓ navegar · Enter executar · Esc fechar")
        hint_lbl.setObjectName("Subtle")
        hint_lbl.setWordWrap(True)
        header.addWidget(title_lbl, 1)
        header.addWidget(hint_lbl)
        layout.addLayout(header)

        self.search = QLineEdit(self)
        self.search.setObjectName("CommandPaletteInput")
        self.search.setPlaceholderText(
            "Pesquisa, «almoço 12,50 ontem» ou «posso gastar 300»"
        )
        self.search.setAccessibleName("Pesquisar na paleta de comandos")
        self.search.setAccessibleDescription(
            "Escreve vista para encontrar filtros guardados."
        )
        layout.addWidget(self.search)
        self.status = QLabel(self)
        self.status.setObjectName("Subtle")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)

        self.results = QListWidget(self)
        self.results.setObjectName("CommandPaletteList")
        self.results.setAccessibleName("Resultados da paleta de comandos")
        self.results.setWordWrap(True)
        self.results.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        layout.addWidget(self.results, 1)

        tools = QHBoxLayout()
        self.favorite_btn = QPushButton("Adicionar aos favoritos", self)
        self.favorite_btn.clicked.connect(self._toggle_favorite)
        self.clear_btn = QPushButton("Limpar recentes", self)
        self.clear_btn.clicked.connect(self._clear_recent)
        self.clear_btn.setToolTip("Esquecer as páginas visitadas nesta sessão")
        for button in (self.favorite_btn, self.clear_btn):
            button.setObjectName("Secondary")
            button.setAutoDefault(False)
            tools.addWidget(button)
        tools.addStretch(1)
        layout.addLayout(tools)

        self._key_filter = _PaletteKeyFilter(self.results, self)
        self.search.installEventFilter(self._key_filter)

        buttons = QDialogButtonBox(QDialogButtonBox.Open | QDialogButtonBox.Close, self)
        open_btn = self.open_btn = buttons.button(QDialogButtonBox.Open)
        if open_btn is not None:
            open_btn.setText("Executar")
            open_btn.setObjectName("Primary")
        close_btn = buttons.button(QDialogButtonBox.Close)
        if close_btn is not None:
            close_btn.setText("Fechar")
            close_btn.setObjectName("Secondary")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self._closed = False
        self._entries: list[CommandEntry] = []
        self._views = palette_views(app)
        self._favorites = tuple(app._setting_list("sidebar_favorites", []))
        self._private = app.theme.privacy
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(150)
        self._timer.timeout.connect(self._search_movements)
        # Keep the task alive until its thread has released the registry,
        # even if Esc closes the dialog while SQLite is processing the query.
        self._task = AsyncTask(
            app, registry=app.background_task_registry, label="Pesquisa da paleta"
        )
        self._task.result.connect(self._append_matches)
        self._task.error.connect(self._search_error)
        self.finished.connect(self._stop_search)
        self.results.currentItemChanged.connect(self._update_buttons)
        self.results.itemActivated.connect(lambda *_: self.accept())
        self.search.returnPressed.connect(self.accept)
        self.search.textChanged.connect(self.populate)
        self.populate()
        self.search.setFocus()

    def _stop_search(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._timer.stop()
        if self._task.is_running():
            self._task.cancel()
            self._task.finished.connect(self._task.deleteLater)
        else:
            self._task.deleteLater()

    def _selected(self) -> CommandEntry | None:
        item = self.results.currentItem()
        return item.data(Qt.UserRole) if item else None

    def _update_buttons(self) -> None:
        entry = self._selected()
        available = entry is not None and _available(self.app, entry)
        self.open_btn.setEnabled(available)
        self.favorite_btn.setEnabled(available and entry.kind == "page")
        favorite = (
            entry is not None
            and entry.kind == "page"
            and entry.route in self._favorites
        )
        self.favorite_btn.setText(
            "Remover dos favoritos" if favorite else "☆ Adicionar aos favoritos"
        )
        self.clear_btn.setEnabled(
            bool(self.app._recent_pages) and not self.app.theme.privacy
        )

    def _toggle_favorite(self) -> None:
        entry = self._selected()
        if entry is None or entry.kind != "page" or not _available(self.app, entry):
            return
        self.app._toggle_nav_favorite(entry.route)
        self._favorites = tuple(self.app._setting_list("sidebar_favorites", []))
        self.populate()
        for i, other in enumerate(self._entries):
            if other.kind == "page" and other.route == entry.route:
                self.results.setCurrentRow(i)
                break
        self.search.setFocus()

    def _clear_recent(self) -> None:
        self.app._recent_pages.clear()
        self.populate()
        self.search.setFocus()

    def _append(self, entries: list[CommandEntry]) -> None:
        for entry in entries:
            self._entries.append(entry)
            item = QListWidgetItem(f"{entry.title}    [{entry.badge}]")
            item.setData(Qt.UserRole, entry)
            if not _available(self.app, entry):
                item.setFlags(item.flags() & ~Qt.ItemIsEnabled & ~Qt.ItemIsSelectable)
            self.results.addItem(item)
            if self.results.currentRow() < 0 and item.flags() & Qt.ItemIsEnabled:
                self.results.setCurrentItem(item)
        self._update_buttons()

    def populate(self) -> None:
        if self._closed:
            return
        self._timer.stop()
        self._task.cancel()
        query = self.search.text()
        if self._private != self.app.theme.privacy:
            self._views = palette_views(self.app)
            self._private = self.app.theme.privacy
            if self._private and query:
                self.search.clear()
                return
        self._entries.clear()
        self.results.clear()
        self._append(
            build_command_entries(
                query,
                self.app,
                views=self._views,
                favorites=self._favorites,
                max_transactions=0,
            )
        )
        if _can_search(query, self.app):
            self._timer.start()
        self._set_status()

    def _set_status(self) -> None:
        if self.app.theme.privacy:
            message = "Privacidade ativa · pesquisa de movimentos oculta"
        elif not self._entries and self._timer.isActive():
            message = "A procurar movimentos…"
        elif not self._entries:
            message = "Sem resultados"
        else:
            message = ""
        self.status.setText(message)
        self.status.setVisible(bool(message))

    def _search_movements(self) -> None:
        query = self.search.text().strip()
        if not _can_search(query, self.app):
            return
        if self._task.is_running():
            self._timer.start()
            return
        operation = self.app.repo.transactions_filtered_payload_operation(
            search=query, limit=6, include_summary=False, context={"query": query}
        )
        if not self._task.start(operation):
            self._search_error()

    def _search_error(self) -> None:
        self.status.setText("Pesquisa de movimentos indisponível.")
        self.status.show()

    def _append_matches(self, result: dict[str, Any]) -> None:
        query = self.search.text().strip()
        if query != result["query"] or not _can_search(query, self.app):
            return
        self._append(_movement_entries(result["rows"]))
        self._set_status()

    def accept(self) -> None:
        entry = self._selected()
        if not self._closed and entry and _available(self.app, entry):
            super().accept()

    def execute_selected(self) -> bool:
        entry = self._selected()
        if (
            not entry
            or self._private != self.app.theme.privacy
            or not _available(self.app, entry)
        ):
            return False
        if entry.kind == "view":
            entry.payload()
            return True
        if entry.route:
            self.app.goto(entry.route)
            if self.app._current_page_key != entry.route or not _available(
                self.app, entry
            ):
                return False
        if entry.kind == "action" and entry.payload is not None:
            entry.payload()
        elif entry.kind == "movement":
            page = self.app.pages["movimentos"]
            page.saved_filter.setCurrentIndex(0)
            page.apply_filter_state(
                {
                    "period": "Tudo",
                    "category": "Todas",
                    "kind": "Todos",
                    "attachments": "Todos",
                    "search": self.search.text().strip(),
                }
            )
            page._search_timer.stop()
            page.refresh(selected_tx_id=entry.payload["id"])
            page.table.setFocus(Qt.ShortcutFocusReason)
        return True

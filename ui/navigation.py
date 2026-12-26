"""Declarative navigation and related-page workspace registry."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class NavigationItem:
    key: str
    label: str
    compact_label: str = ""
    #: Shown inside this other page's tab instead of having a tab of its own.
    inside: str = ""


@dataclass(frozen=True, slots=True)
class NavigationGroup:
    name: str
    items: tuple[NavigationItem, ...]


@dataclass(frozen=True, slots=True)
class WorkspaceSpec:
    """A compact family of pages exposed through one sidebar destination."""

    key: str
    title: str
    primary_key: str
    items: tuple[NavigationItem, ...]

    @property
    def page_keys(self) -> tuple[str, ...]:
        return tuple(item.key for item in self.items)


MOVEMENTS_WORKSPACE = WorkspaceSpec(
    key="movements_operations",
    title="🔄 Movimentos e operações",
    primary_key="movimentos",
    items=(
        NavigationItem("movimentos", "🔄  Extrato", "Extrato"),
        NavigationItem("importacao", "📥  Importar", "Importar"),
        NavigationItem("divisao", "🧮  Dividir uma despesa", "Dividir", inside="movimentos"),
        NavigationItem("documentos", "🧾  Documentos", "Documentos"),
    ),
)

ACCOUNTS_WORKSPACE = WorkspaceSpec(
    key="accounts",
    title="🏦 Contas e categorias",
    primary_key="contas",
    items=(
        NavigationItem("contas", "🏦  Contas", "Contas"),
        NavigationItem("categorias", "🏷️  Categorias", "Categorias"),
    ),
)

BILLS_WORKSPACE = WorkspaceSpec(
    key="bills",
    title="📅 A pagar e receber",
    primary_key="pagamentos",
    items=(
        NavigationItem("pagamentos", "📅  Calendário", "Calendário"),
        NavigationItem("subscricoes", "🔁  Subscrições", "Subscrições"),
        NavigationItem("centro", "🔔  Previsão e alertas", "Previsão"),
    ),
)

BUDGETS_WORKSPACE = WorkspaceSpec(
    key="budgets_goals",
    title="🎯 Orçamentos e planos",
    primary_key="orcamentos",
    items=(
        NavigationItem("orcamentos", "🎯  Orçamentos", "Orçamentos"),
        NavigationItem("objetivos", "🏆  Objetivos", "Objetivos"),
        NavigationItem("metas_mensais", "🏁  Metas do mês", "Metas", inside="orcamentos"),
        NavigationItem("planeador", "🛒  Compras planeadas", "Compras", inside="objetivos"),
    ),
)

ANALYSIS_WORKSPACE = WorkspaceSpec(
    key="analysis_reports",
    title="📊 Análises",
    primary_key="analises",
    items=(
        NavigationItem("analises", "📊  Visão geral", "Geral"),
        NavigationItem("panorama", "🧭  Mês", "Mês"),
        NavigationItem("dinamica", "🧩  Análise dinâmica", "Dinâmica"),
        NavigationItem("revisao", "✅  Revisão do mês", "Revisão", inside="panorama"),
        NavigationItem("historico", "📝  Notas e fecho do mês", "Notas", inside="panorama"),
        NavigationItem("relatorios_pdf", "📄  Relatórios", "PDF"),
    ),
)

HEALTH_WORKSPACE = WorkspaceSpec(
    key="financial_health",
    title="💚 Saúde financeira",
    primary_key="saude",
    items=(
        NavigationItem("saude", "💚  Visão geral", "Visão"),
        NavigationItem("score", "🩺  Nota financeira", "Nota"),
        NavigationItem("risco", "🛡️  Risco e resiliência", "Risco"),
    ),
)

SIMULATIONS_WORKSPACE = WorkspaceSpec(
    key="simulations",
    title="🧪 Simulações",
    primary_key="simulacoes",
    items=(
        NavigationItem("simulacoes", "🧪  Hábitos e despesas", "Hábitos"),
        NavigationItem("simulador", "🧠  Simulador de decisões", "Decisões"),
        NavigationItem("juros", "📈  Juros compostos", "Juros"),
    ),
)

SETTINGS_WORKSPACE = WorkspaceSpec(
    key="settings",
    title="⚙ Definições",
    primary_key="definicoes",
    items=(
        NavigationItem("definicoes", "⚙  Definições", "Definições"),
        NavigationItem(
            "gestao_dados", "🧬  Manutenção dos dados", "Dados", inside="definicoes"
        ),
    ),
)

#: Pages that were joined to another: old shortcuts and favourites still work.
ROUTE_ALIASES = {"assistente": "ia"}

WORKSPACES = (
    MOVEMENTS_WORKSPACE,
    ACCOUNTS_WORKSPACE,
    BILLS_WORKSPACE,
    BUDGETS_WORKSPACE,
    ANALYSIS_WORKSPACE,
    HEALTH_WORKSPACE,
    SIMULATIONS_WORKSPACE,
    SETTINGS_WORKSPACE,
)

_WORKSPACE_BY_PAGE = {
    page_key: workspace for workspace in WORKSPACES for page_key in workspace.page_keys
}


# One entry per thing people come to do: everyday money first, then the
# questions about it, then the housekeeping.
NAVIGATION_GROUPS = (
    NavigationGroup(
        "Dia a dia",
        (
            NavigationItem("dashboard", "🏠  Início", "Início"),
            NavigationItem("movimentos", "🔄  Movimentos", "Movimentos"),
            NavigationItem("contas", "🏦  Contas e categorias", "Contas"),
            NavigationItem("pagamentos", "📅  A pagar e receber", "A pagar"),
            NavigationItem("orcamentos", "🎯  Orçamentos e planos", "Orçamentos"),
            NavigationItem("carteira", "💼  Investimentos", "Carteira"),
        ),
    ),
    NavigationGroup(
        "Perceber",
        (
            NavigationItem("analises", "📊  Análises", "Análises"),
            NavigationItem("saude", "💚  Saúde financeira", "Saúde"),
            NavigationItem("simulacoes", "🧪  Simulações", "Simulações"),
            NavigationItem("ia", "💡  Assistente", "Assistente"),
        ),
    ),
    NavigationGroup(
        "Sistema",
        (
            NavigationItem("definicoes", "⚙  Definições", "Definições"),
        ),
    ),
)


def workspace_for_page(page_key: str) -> WorkspaceSpec | None:
    return _WORKSPACE_BY_PAGE.get(str(page_key or ""))


def navigation_key_for_page(page_key: str) -> str:
    workspace = workspace_for_page(page_key)
    return workspace.primary_key if workspace is not None else str(page_key or "")


def all_navigation_items() -> tuple[NavigationItem, ...]:
    """Return every route, including pages folded into a workspace."""

    ordered: list[NavigationItem] = []
    seen: set[str] = set()
    for group in NAVIGATION_GROUPS:
        for item in group.items:
            if item.key not in seen:
                ordered.append(item)
                seen.add(item.key)
            workspace = workspace_for_page(item.key)
            if workspace is None:
                continue
            for child in workspace.items:
                if child.key not in seen:
                    ordered.append(child)
                    seen.add(child.key)
    return tuple(ordered)


def navigation_groups() -> list[tuple[str, list[tuple[str, str]]]]:
    """Return the tuple shape expected by the current sidebar builder."""

    return [
        (group.name, [(item.key, item.label) for item in group.items])
        for group in NAVIGATION_GROUPS
    ]


def contextual_navigation_label(page_key: str) -> str:
    """Return an icon plus a short label that fits the 960 px sidebar."""

    key = str(page_key or "")
    item = next(
        (
            candidate
            for group in NAVIGATION_GROUPS
            for candidate in group.items
            if candidate.key == key
        ),
        None,
    )
    if item is None:
        item = next(
            (
                candidate
                for ws in WORKSPACES
                for candidate in ws.items
                if candidate.key == key
            ),
            None,
        )
    if item is None:
        return ""
    icon = item.label.split("  ", 1)[0]
    text = item.compact_label or item.label.replace("  ", " ").strip()
    return f"{icon} {text}".strip()

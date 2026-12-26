"""One contribution per financial allocation, shared by grouping and drill-down."""

from dataclasses import dataclass
from typing import Any

from database.net_flows import flow_factor, flow_table
from database.validation import (
    sql_external_financial_flow,
    sql_finite_number,
    sql_iso_date,
)


@dataclass(frozen=True, slots=True)
class AnalysisScope:
    start: str
    end: str
    basis: str
    kind: str
    group: str
    keys: tuple[str, ...]
    label: str

    def __post_init__(self) -> None:
        if (
            self.group
            not in (
                "Categoria",
                "Subcategoria",
                "Comerciante",
                "Forma de pagamento",
                "Conta",
                "Etiqueta",
                "Mês",
                "Dia",
                "Data",
            )
            or self.kind not in ("Todos", "Saldo", "Despesas", "Receitas")
            or self.basis not in ("Compra", "Pagamento")
            or not self.keys
            or not all(
                isinstance(value, str)
                for value in (self.start, self.end, self.label, *self.keys)
            )
        ):
            raise ValueError("Seleção de análise inválida.")


def contributions(
    repo: Any, group: str, basis: str, kind: str, *, exclusive: bool = False
) -> str:
    """Only SQL constants enter the statement. Bind dates and keys separately."""
    column = "purchase_date" if basis == "Compra" else "payment_date"
    day = f"COALESCE(NULLIF(m.{column},''), t.date)"
    fields = {
        "Categoria": "COALESCE(s.category,t.category)",
        "Subcategoria": "m.subcategory",
        "Comerciante": "m.merchant",
        "Forma de pagamento": "m.payment_method",
        "Conta": "COALESCE(a.name,t.account)",
        "Etiqueta": "TRIM(tg.value)",
        "Mês": f"substr({day},1,7)",
        "Dia": day,
        "Data": day,
    }
    field = fields[group]
    key = f"COALESCE({field},'')"
    joins = ""
    amount = "t.amount"
    split = "0"
    valid = ""
    if group == "Categoria":
        joins = "LEFT JOIN transaction_splits s ON s.transaction_id=t.id"
        valid = (
            f"AND (s.id IS NULL OR {sql_finite_number('s.amount', non_negative=True)})"
        )
        amount = f"""CASE WHEN s.id IS NULL THEN t.amount
                         ELSE (CASE WHEN t.amount < 0 THEN -s.amount ELSE s.amount END)
                              *{flow_factor(repo)} END"""
        split = "s.id IS NOT NULL"
    elif group == "Conta":
        joins = "LEFT JOIN financial_accounts a ON a.stable_id=t.account_id AND t.account_id<>''"
        key = "CASE WHEN COALESCE(t.account_id,'')='' THEN 'name:'||t.account ELSE 'id:'||t.account_id END"
    elif group == "Etiqueta":
        # "lisboa, férias" counts once under each of the two.
        joins = """JOIN json_each('["'||REPLACE(REPLACE(REPLACE(
            IFNULL(m.tags,''),'\\',''),'"',''),',','","')||'"]') tg ON TRIM(tg.value)<>''"""
        key = "LOWER(TRIM(tg.value))"
    sign = {"Despesas": "AND t.amount<0", "Receitas": "AND t.amount>0"}.get(kind, "")
    bound = "<" if exclusive else "<="
    return f"""
        SELECT t.id AS tx, {key} AS group_key, {field} AS display_name,
               {day} AS financial_date, {amount} AS contribution, {split} AS is_split
        FROM {flow_table(repo)} t LEFT JOIN transaction_meta m ON m.transaction_id=t.id
        {joins}
        WHERE {day} >= ? AND {day} {bound} ? {sign}
          AND {sql_external_financial_flow("t.category")}
          AND {sql_finite_number("t.amount", non_zero=True)}
          AND {sql_iso_date(day)} {valid}
    """


def grouped_rows(
    repo: Any, start: str, end: str, group: str, basis: str, kind: str, exclusive: bool
) -> list[dict[str, Any]]:
    source = contributions(repo, group, basis, kind, exclusive=exclusive)
    order = (
        "display_name ASC"
        if group in ("Mês", "Dia", "Data")
        else "total DESC, group_key"
    )
    value = "contribution" if kind == "Saldo" else "ABS(contribution)"
    rows = repo.q(
        f"""
        WITH parts AS ({source})
        SELECT group_key, MAX(display_name) AS display_name, SUM({value}) AS total,
               COUNT(DISTINCT tx) AS movements,
               (SELECT COUNT(DISTINCT tx) FROM parts) AS unique_count
        FROM parts GROUP BY group_key ORDER BY {order}
    """,
        (start, end),
    )
    missing = "Sem subcategoria" if group == "Subcategoria" else "Não definido"
    used: set[str] = set()
    result = []
    for row in rows:
        name = row["display_name"] or missing
        label = name
        if row["display_name"] and name == missing:
            label += " (registado)"
        while label in used:
            label += " ·"
        used.add(label)
        result.append(
            dict(
                label=label,
                key=row["group_key"],
                total=float(row["total"]),
                movements=row["movements"],
                unique_count=row["unique_count"],
            )
        )
    return result

"""Display evidence for positive EUR positions without inferring statement verification."""

from datetime import date
from math import fsum
from typing import Any

from utils.helpers import percent


# Informational attention marker for positions updated about once a month.
VALUATION_AGE_DAYS = 31


def valuation_coverage(
    positions: list[dict[str, Any]],
    valuations: dict[str, tuple[str, str]],
    *,
    today: date,
    privacy: bool,
) -> tuple[str, str]:
    """Describe the allocation chart only. Linked accounts differ in net worth."""
    if privacy:
        return "Avaliações · dados ocultos", ""

    included = [position for position in positions if position["value"] > 0]
    if not included:
        return "— Indisponível · sem posições com valor positivo", ""

    statements = 0
    dated_values = []
    dates = []
    stale = 0
    for position in included:
        source, stamp = valuations.get(position["entity_id"], ("manual", ""))
        statements += int(source == "statement")
        try:
            as_of = date.fromisoformat(stamp)
        except (TypeError, ValueError):
            continue
        if as_of > today:
            continue
        dates.append(as_of)
        dated_values.append(position["value"])
        stale += int((today - as_of).days > VALUATION_AGE_DAYS)

    sources = []
    if statements:
        sources.append(f"▤ Extrato ({statements})")
    if len(included) > statements:
        sources.append(f"✎ Manual ({len(included) - statements})")

    if dates:
        first, last = min(dates), max(dates)
        span = f"{first:%d/%m/%Y}"
        if first != last:
            span += f" a {last:%d/%m/%Y}"
        total = fsum(p["value"] for p in included)
        share = percent(fsum(dated_values) / total * 100)
        partial = len(dates) < len(included)
        if share == "0,0%":
            share = "<0,1%"
        if partial and share == "100,0%":
            share = "<100,0%"
        status = "◐ Parcial" if partial else "Avaliações"
        summary = f"{status} · {share} do valor com data · {span}"
    else:
        summary = "— Indisponível · sem datas de avaliação"
    if stale:
        sources.append(f"◷ Desatualizado ({stale})")
    details = (
        f"{len(dates)} de {len(included)} posições com data. A cobertura usa o valor "
        "em euros das posições positivas do gráfico, incluindo as ligadas a contas. "
        "A origem é declarada pelo utilizador, sem validação externa.\n"
        f"Desatualizado é um aviso informativo para avaliações com mais de {VALUATION_AGE_DAYS} dias. "
        "A data refere-se ao valor da posição, não ao câmbio."
    )
    return summary + "\n" + " · ".join(sources), details

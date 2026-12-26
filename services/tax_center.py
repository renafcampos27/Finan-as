"""Portuguese Fiscal Center services: e-Fatura 2025/2026 deductions, 28% vs Englobamento, Crypto 365d clock.

Statutory references verified for OE 2025 & OE 2026 (CIRS):
- Art. 78.º-B: Despesas Gerais Familiares (35%, cap 250 EUR / 335 EUR monoparental).
- Art. 78.º-C: Saúde (15%, cap 1 000 EUR).
- Art. 78.º-D: Educação (30%, cap 800 EUR / 1 100 EUR estudante deslocado).
- Art. 78.º-E: Encargos com imóveis / rendas (15%, cap 700 EUR em 2025, 900 EUR em 2026).
- Art. 78.º-F: Exigência de fatura IVA (cap 250 EUR).
- Art. 21.º EBF: PPR (20%, cap 400 EUR <35 anos, 350 EUR 35-50 anos, 300 EUR >50 anos).
- Art. 78.º n.º 7: Limite global das deduções à coleta (exclui DGF).
- Art. 68.º: Escalões progressivos de IRS 2026.
- Art. 10.º n.º 1 al. k) & n.º 19: Isenção criptoativos >= 365 dias (exceto offshore/security token).
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any, Iterable

from services.tax import OFFSHORE_JURISDICTIONS, TAXA_AGRAVADA_OFFSHORE, TAXA_LIBERATORIA_PADRAO
from utils.helpers import row_get, safe_float


# Official 2026 Portuguese IRS progressive tax brackets (CIRS Art. 68.º)
# Tuple: (upper_limit_eur or None, marginal_rate_pct, parcela_abater_eur, label)
IRS_BRACKETS_2026: tuple[tuple[float | None, float, float, str], ...] = (
    (8_342.0, 12.20, 0.0, "1.º Escalão (até 8 342 €)"),
    (12_587.0, 15.20, 250.26, "2.º Escalão (8 342 € – 12 587 €)"),
    (17_838.0, 20.70, 942.55, "3.º Escalão (12 587 € – 17 838 €)"),
    (23_089.0, 23.60, 1_459.85, "4.º Escalão (17 838 € – 23 089 €)"),
    (29_397.0, 30.60, 3_076.08, "5.º Escalão (23 089 € – 29 397 €)"),
    (43_090.0, 34.60, 4_251.96, "6.º Escalão (29 397 € – 43 090 €)"),
    (46_566.0, 43.10, 7_914.61, "7.º Escalão (43 090 € – 46 566 €)"),
    (86_634.0, 44.60, 8_613.10, "8.º Escalão (46 566 € – 86 634 €)"),
    (None, 48.00, 11_558.65, "9.º Escalão (> 86 634 €)"),
)


def _norm(value: Any) -> str:
    text = unicodedata.normalize("NFKD", str(value or ""))
    return "".join(ch for ch in text if not unicodedata.combining(ch)).casefold().strip()


@dataclass(slots=True)
class EfaturaBucket:
    key: str
    label: str
    legal_ref: str
    rate_pct: float
    cap_eur: float
    spent_eur: float
    deduction_eur: float
    progress_pct: float
    remaining_deduction_eur: float
    spend_needed_for_cap_eur: float
    subject_to_global_cap: bool


def _progressive_irs_tax(taxable_income: float) -> tuple[float, float, str]:
    """Compute progressive Portuguese IRS liability using 2026 Art. 68.º brackets."""
    income = max(0.0, safe_float(taxable_income))
    if income <= 0.0:
        return 0.0, 0.0, IRS_BRACKETS_2026[0][3]
    for upper, rate_pct, parcela, label in IRS_BRACKETS_2026:
        if upper is None or income <= upper:
            tax = max(0.0, income * (rate_pct / 100.0) - parcela)
            return round(tax, 2), rate_pct, label
    last_rate, last_parcela, last_label = IRS_BRACKETS_2026[-1][1:]
    return round(max(0.0, income * (last_rate / 100.0) - last_parcela), 2), last_rate, last_label


def art78_global_deduction_cap(taxable_income: float) -> float | None:
    """Compute the Art. 78.º n.º 7 CIRS global deduction ceiling (None = unlimited in 1st bracket)."""
    income = max(0.0, safe_float(taxable_income))
    first_limit = 8_342.0
    last_limit = 80_000.0
    if income <= first_limit:
        return None
    if income >= last_limit:
        return 1_000.0
    ratio = (last_limit - income) / (last_limit - first_limit)
    return round(1_000.0 + 1_500.0 * max(0.0, min(1.0, ratio)), 2)


def _has_word(text: str, terms: Iterable[str]) -> bool:
    """Find whole words, so "prendas" is not "renda" nor "netherlands" "eth".

    A term ending in ``*`` is a word stem; the others also accept a plural.
    """
    return any(
        re.search(
            rf"\b{re.escape(term[:-1])}" if term.endswith("*")
            else rf"\b{re.escape(term)}(?:s|es)?\b",
            text,
        )
        for term in terms
    )


def _classify_efatura_expense(category: str, description: str) -> str:
    """Map an expense movement to its Portuguese e-Fatura deduction bucket.

    Investments return an empty bucket: buying an asset is not an expense.
    """
    cat = _norm(category)
    desc = _norm(description)
    combined = f"{cat} {desc}".replace("fibra optica", "fibra")

    if _has_word(combined, ("ppr", "plano poupanca reforma", "poupanca reforma")):
        return "ppr"
    if _has_word(cat, ("investimento",)):
        return ""
    if _has_word(combined, ("saude", "farmacia", "parafarmacia", "medico", "clinica", "hospital", "hospitais", "dentista", "optica", "seguro saude")):
        return "saude"
    if _has_word(combined, ("educacao", "propina", "escola", "universidade", "creche", "explicac*", "manual escolar", "manuais escolares", "formacao", "formacoes")):
        return "educacao"
    if _has_word(combined, ("renda", "arrendamento", "aluguer habitacao", "senhorio")):
        return "habitacao"
    if _has_word(
        combined,
        (
            "restaurante",
            "restauracao",
            "cafe",
            "cafetaria",
            "hotel",
            "hoteis",
            "alojamento",
            "oficina",
            "mecanico",
            "cabeleireiro",
            "barbeiro",
            "ginasio",
            "veterinario",
            "veterinaria",
            "animais",
            "passe",
            "navegante",
            "andante",
            "cp",
            "metro",
            "livraria",
            "museu",
            "livro",
            "teatro",
            "concerto",
            "espetaculo",
            "exposicao",
            "exposicoes",
        ),
    ):
        return "iva_fatura"
    if _has_word(
        combined,
        (
            "levantamento",
            "multibanco atm",
            "comissao",
            "comissoes",
            "imposto",
            "imi",
            "iuc",
            "irs",
            "coima",
            "multa",
            "prestacao",
            "prestacoes",
            "credito habitacao",
            "emprestimo",
            "juro",
            "transferencia",
            "mb way",
            "mbway",
            "donativo",
        ),
    ):
        return ""
    return "gerais"


def build_efatura_deductions_summary(
    transactions: Iterable[Any],
    *,
    fiscal_year: int,
    monoparental: bool = False,
    displaced_student: bool = False,
    ppr_age_band: str = "under_35",
    ppr_manual_contribution_eur: float = 0.0,
    taxable_income_eur: float = 25_000.0,
) -> dict[str, Any]:
    """Compute Portuguese e-Fatura 2025/2026 deduction progress from local expense transactions."""
    year = int(fiscal_year)
    # Art. 78.º-E n.º 10 CIRS: 900 € in 2026 and 1 000 € from 2027 on.
    rent_cap = 1_000.0 if year >= 2027 else 900.0 if year == 2026 else 700.0
    dgf_rate = 45.0 if monoparental else 35.0
    dgf_cap = 335.0 if monoparental else 250.0
    edu_cap = 1_100.0 if displaced_student else 800.0
    ppr_cap = (
        400.0
        if ppr_age_band == "under_35"
        else (350.0 if ppr_age_band == "35_to_50" else 300.0)
    )

    spent_by_bucket: dict[str, float] = {
        "gerais": 0.0,
        "saude": 0.0,
        "educacao": 0.0,
        "habitacao": 0.0,
        "iva_fatura": 0.0,
        "ppr": max(0.0, safe_float(ppr_manual_contribution_eur)),
    }
    tx_count = 0
    for row in transactions or []:
        raw_date = str(row_get(row, "payment_date") or row_get(row, "date") or "")[:10]
        if not raw_date.startswith(f"{year:04d}-"):
            continue
        amount = safe_float(row_get(row, "amount"))
        if amount >= 0.0:
            continue
        cat = str(row_get(row, "category") or "")
        if _norm(cat) in ("transferencia interna", "objetivos e poupanca"):
            continue
        desc = str(row_get(row, "description") or "")
        bucket = _classify_efatura_expense(cat, desc)
        if not bucket:
            continue
        spent_by_bucket[bucket] += abs(amount)
        tx_count += 1

    # IVA por exigência de fatura: conservative effective rate (~3.2% of gross spend ≈ 15% of 23% VAT)
    specs = (
        ("gerais", "Despesas Gerais Familiares", "Art. 78.º-B CIRS", dgf_rate, dgf_cap, False),
        ("saude", "Saúde & Seguros", "Art. 78.º-C CIRS", 15.0, 1_000.0, True),
        ("educacao", "Educação & Formação", "Art. 78.º-D CIRS", 30.0, edu_cap, True),
        ("habitacao", f"Habitação (Rendas {year})", "Art. 78.º-E CIRS", 15.0, rent_cap, True),
        ("iva_fatura", "Exigência de Fatura (IVA)", "Art. 78.º-F CIRS", 3.2, 250.0, True),
        ("ppr", "Benefício Fiscal PPR", "Art. 21.º EBF", 20.0, ppr_cap, True),
    )

    buckets: list[EfaturaBucket] = []
    for key, label, legal_ref, rate_pct, cap_eur, subject_cap in specs:
        spent = round(spent_by_bucket[key], 2)
        raw_ded = spent * (rate_pct / 100.0)
        ded = round(min(cap_eur, raw_ded), 2)
        prog = round((ded / cap_eur * 100.0), 1) if cap_eur > 0 else 0.0
        rem_ded = round(max(0.0, cap_eur - ded), 2)
        spend_needed = round(rem_ded / (rate_pct / 100.0), 2) if rate_pct > 0 else 0.0
        buckets.append(
            EfaturaBucket(
                key=key,
                label=label,
                legal_ref=legal_ref,
                rate_pct=rate_pct,
                cap_eur=cap_eur,
                spent_eur=spent,
                deduction_eur=ded,
                progress_pct=prog,
                remaining_deduction_eur=rem_ded,
                spend_needed_for_cap_eur=spend_needed,
                subject_to_global_cap=subject_cap,
            )
        )

    dgf_deduction = next(b.deduction_eur for b in buckets if b.key == "gerais")
    capped_group_raw = round(
        sum(b.deduction_eur for b in buckets if b.subject_to_global_cap), 2
    )
    global_cap = art78_global_deduction_cap(taxable_income_eur)
    capped_group_effective = (
        min(capped_group_raw, global_cap) if global_cap is not None else capped_group_raw
    )
    total_deduction_raw = round(dgf_deduction + capped_group_raw, 2)
    total_deduction_effective = round(dgf_deduction + capped_group_effective, 2)
    total_potential_cap = round(
        dgf_cap + (global_cap if global_cap is not None else sum(b.cap_eur for b in buckets if b.subject_to_global_cap)),
        2,
    )

    return {
        "fiscal_year": year,
        "transactions_scanned": tx_count,
        "buckets": buckets,
        "dgf_deduction_eur": dgf_deduction,
        "capped_group_raw_eur": capped_group_raw,
        "global_cap_eur": global_cap,
        "capped_group_effective_eur": round(capped_group_effective, 2),
        "total_deduction_raw_eur": total_deduction_raw,
        "total_deduction_effective_eur": total_deduction_effective,
        "remaining_headroom_eur": round(max(0.0, total_potential_cap - total_deduction_effective), 2),
        "taxable_income_eur": max(0.0, safe_float(taxable_income_eur)),
        "note": (
            f"Limites legais de {year} (Rendas até {rent_cap:.0f} € · DGF até {dgf_cap:.0f} € · "
            f"PPR até {ppr_cap:.0f} €). Estimativa local baseada nas despesas registadas — "
            "validar sempre as faturas pendentes no Portal e-Fatura até ao final de fevereiro."
        ),
    }


def compare_28pct_vs_englobamento(
    *,
    taxable_income_eur: float,
    net_capital_gain_eur: float,
    prior_year_losses_eur: float = 0.0,
) -> dict[str, Any]:
    """Compare Portuguese 28% autonomous capital gains tax vs. Englobamento (2026 brackets)."""
    base_income = max(0.0, safe_float(taxable_income_eur))
    gain = safe_float(net_capital_gain_eur)
    prior_losses = max(0.0, safe_float(prior_year_losses_eur))

    # 1. Autonomous 28% (Art. 72.º n.º 1) — prior-year losses are NOT deductible (Art. 55.º n.º 1 d))
    tax_autonomous = round(max(0.0, gain) * (TAXA_LIBERATORIA_PADRAO / 100.0), 2)

    # 2. Englobamento — prior-year losses (5-year window) ARE deductible before progressive brackets!
    losses_used = min(prior_losses, max(0.0, gain))
    englob_gain_base = max(0.0, gain - losses_used)
    base_tax, base_marginal, base_bracket = _progressive_irs_tax(base_income)
    combined_tax, top_marginal, top_bracket = _progressive_irs_tax(base_income + englob_gain_base)
    tax_englobamento = round(max(0.0, combined_tax - base_tax), 2)

    effective_englob_rate = (
        round((tax_englobamento / gain) * 100.0, 2) if gain > 0.0 else 0.0
    )
    savings = round(tax_autonomous - tax_englobamento, 2)
    if gain <= 0.0:
        recommended = "Englobamento (para reportar menos-valias a 5 anos)"
        reason = (
            "Com saldo negativo de mais-valias, optar pelo englobamento permite reportar "
            "as perdas nos 5 anos seguintes (Art. 55.º CIRS)."
        )
    elif tax_englobamento < tax_autonomous:
        recommended = "Englobamento"
        reason = (
            f"O englobamento poupa {savings:,.2f} € (taxa efetiva {effective_englob_rate:.1f}% vs. 28,0%)."
        ).replace(",", " ").replace(".", ",")
    elif tax_englobamento > tax_autonomous:
        recommended = "Taxa Autónoma (28%)"
        reason = (
            f"A taxa autónoma de 28% poupa {abs(savings):,.2f} € face ao escalão marginal ({top_marginal:.1f}%)."
        ).replace(",", " ").replace(".", ",")
    else:
        recommended = "Indiferente (empate)"
        reason = "Ambos os regimes resultam no mesmo imposto estimado."

    return {
        "taxable_income_eur": base_income,
        "net_capital_gain_eur": gain,
        "prior_year_losses_used_eur": round(losses_used, 2),
        "englobamento_taxable_gain_eur": round(englob_gain_base, 2),
        "tax_autonomous_28pct_eur": tax_autonomous,
        "tax_englobamento_eur": tax_englobamento,
        "effective_englobamento_rate_pct": effective_englob_rate,
        "base_bracket_label": base_bracket,
        "top_bracket_label": top_bracket,
        "base_marginal_rate_pct": base_marginal,
        "top_marginal_rate_pct": top_marginal,
        "estimated_savings_eur": abs(savings),
        "recommended_regime": recommended,
        "reason": reason,
    }


def _is_crypto_holding(asset_class: str, name: str) -> bool:
    """Trust the class the user chose; use the name only when it says nothing."""
    kind = _norm(asset_class)
    if "cripto" in kind or "crypto" in kind:
        return True
    if kind and not _has_word(kind, ("outro", "outra", "diverso", "manual")):
        return False
    return _has_word(
        _norm(name),
        ("cripto*", "crypto*", "bitcoin", "btc", "ethereum", "eth", "solana", "sol"),
    )


def build_crypto_365_countdown(
    holdings: Iterable[Any],
    *,
    as_of: date | None = None,
) -> list[dict[str, Any]]:
    """Evaluate every crypto holding against the 365-day Portuguese CIRS Art. 10.º exemption."""
    today = as_of or date.today()
    rows: list[dict[str, Any]] = []
    for row in holdings or []:
        name = str(row_get(row, "name") or "Criptoativo")
        cat = str(row_get(row, "asset_class", row_get(row, "category", "")) or "")
        if not _is_crypto_holding(cat, name):
            continue
        country = str(row_get(row, "jurisdiction", row_get(row, "country_code", "PT")) or "PT").strip().upper()[:2] or "PT"
        is_offshore = country in OFFSHORE_JURISDICTIONS
        rate = safe_float(row_get(row, "exchange_rate", 1.0), 1.0)
        if rate <= 0:
            rate = 1.0
        val_eur = max(0.0, safe_float(row_get(row, "value"))) * rate
        hist_rate = safe_float(row_get(row, "historical_exchange_rate"), 0.0)
        fx_cost = hist_rate if hist_rate > 0 else rate
        cost_eur = max(0.0, safe_float(row_get(row, "cost_basis"))) * fx_cost
        fees_eur = max(0.0, safe_float(row_get(row, "fees"))) * fx_cost
        gain_eur = val_eur - cost_eur - fees_eur

        acq_raw = str(row_get(row, "acquisition_date", "") or "")[:10]
        acq_date: date | None = None
        if acq_raw:
            try:
                acq_date = date.fromisoformat(acq_raw)
            except ValueError:
                acq_date = None

        if is_offshore:
            status = f"Offshore ({country}) · Sem isenção (35%)"
            days_held = (today - acq_date).days if acq_date is not None else None
            days_remaining = None
            exempt_date_str = "N/A (Offshore)"
            tax_if_sold_today = round(max(0.0, gain_eur) * (TAXA_AGRAVADA_OFFSHORE / 100.0), 2)
            tax_saved_if_held = 0.0
        elif acq_date is None:
            status = "Sem data de aquisição · 28%"
            days_held = None
            days_remaining = None
            exempt_date_str = "Indicar data"
            tax_if_sold_today = round(max(0.0, gain_eur) * (TAXA_LIBERATORIA_PADRAO / 100.0), 2)
            tax_saved_if_held = tax_if_sold_today
        else:
            days_held = max(0, (today - acq_date).days)
            exempt_date = acq_date + timedelta(days=365)
            exempt_date_str = exempt_date.isoformat()
            if days_held >= 365:
                days_remaining = 0
                status = f"✅ Isento ({days_held} dias)"
                tax_if_sold_today = 0.0
                tax_saved_if_held = round(max(0.0, gain_eur) * (TAXA_LIBERATORIA_PADRAO / 100.0), 2)
            else:
                days_remaining = 365 - days_held
                status = f"⏳ Faltam {days_remaining} dias"
                tax_if_sold_today = round(max(0.0, gain_eur) * (TAXA_LIBERATORIA_PADRAO / 100.0), 2)
                tax_saved_if_held = tax_if_sold_today

        rows.append(
            {
                "name": name,
                "country_code": country,
                "acquisition_date": acq_date.isoformat() if acq_date else "",
                "days_held": days_held,
                "days_remaining": days_remaining,
                "exempt_date": exempt_date_str,
                "potential_gain_eur": round(gain_eur, 2),
                "tax_if_sold_today_eur": tax_if_sold_today,
                "tax_saved_if_held_eur": tax_saved_if_held,
                "is_offshore": is_offshore,
                "status": status,
            }
        )
    rows.sort(
        key=lambda item: (
            1 if item["days_remaining"] is None else 0,
            item["days_remaining"] if item["days_remaining"] is not None else 99999,
        )
    )
    return rows


__all__ = [
    "EfaturaBucket",
    "IRS_BRACKETS_2026",
    "art78_global_deduction_cap",
    "build_crypto_365_countdown",
    "build_efatura_deductions_summary",
    "compare_28pct_vs_englobamento",
]

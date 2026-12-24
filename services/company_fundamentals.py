"""Published annual statement figures and comparable reporting periods."""

from __future__ import annotations

import json
import math
import re
import unicodedata
from dataclasses import asdict, dataclass
from datetime import date
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from utils.company_identity import normalize_holding_company_identity

if TYPE_CHECKING:
    from database.repo.base import BaseRepo


_REPORT_PREFIX = "company_report:"
_REPORT_PREFIX_END = "company_report;"
_AMOUNT_FIELDS = ("revenue", "prior_revenue", "operating_income", "operating_cash_flow")


def normalize_company_identity(ticker: str, exchange: str) -> tuple[str, str]:
    identity = normalize_holding_company_identity(ticker, exchange)
    if identity is None:
        raise ValueError("Indica o ticker e a bolsa da empresa.")
    return identity


def _label(value: str, field: str, limit: int) -> str:
    if not isinstance(value, str) or len(value) > limit or not value.strip() or not value.isprintable():
        raise ValueError(f"O campo «{field}» precisa de um valor válido.")
    return " ".join(value.split())


def _amount(value: Any) -> float:
    if isinstance(value, bool):
        raise ValueError("Os montantes do relatório têm de ser números finitos.")
    try:
        amount = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("Os montantes do relatório têm de ser números finitos.") from exc
    if not math.isfinite(amount):
        raise ValueError("Os montantes do relatório têm de ser números finitos.")
    return amount


def _source_url(value: str) -> str:
    message = "Indica um endereço HTTPS válido para o relatório publicado."
    if not isinstance(value, str):
        raise ValueError(message)
    value = value.strip()
    if len(value) > 2048 or any(char.isspace() for char in value) or not value.isprintable():
        raise ValueError(message)
    try:
        parsed = urlsplit(value)
        if (
            parsed.scheme != "https"
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or parsed.port not in (None, 443)
            or "\\" in value
        ):
            raise ValueError(message)
    except ValueError as exc:
        raise ValueError(message) from exc
    return value


def _sector_key(value: str) -> str:
    return "".join(
        char for char in unicodedata.normalize("NFKD", value.casefold())
        if not unicodedata.combining(char)
    )


@dataclass(frozen=True, slots=True)
class CompanyAnnualReport:
    """Amounts are in units of the report's currency."""

    ticker: str
    exchange: str
    name: str
    sector: str
    period_start: date
    period_end: date
    currency: str
    revenue: float
    prior_revenue: float
    operating_income: float
    operating_cash_flow: float
    source_url: str

    def __post_init__(self) -> None:
        ticker, exchange = normalize_company_identity(self.ticker, self.exchange)
        if (
            type(self.period_start) is not date
            or type(self.period_end) is not date
            or not 364 <= (self.period_end - self.period_start).days + 1 <= 371
        ):
            raise ValueError("Indica as datas completas de um exercício anual.")
        currency = str(self.currency or "").strip().upper()
        if not re.fullmatch(r"[A-Z]{3}", currency):
            raise ValueError("Indica a moeda do relatório com um código de três letras.")
        amounts = {field: _amount(getattr(self, field)) for field in _AMOUNT_FIELDS}
        if amounts["revenue"] < 0 or amounts["prior_revenue"] < 0:
            raise ValueError("As receitas do exercício atual e anterior devem ser iguais ou superiores a zero.")

        object.__setattr__(self, "ticker", ticker)
        object.__setattr__(self, "exchange", exchange)
        object.__setattr__(self, "name", _label(self.name, "empresa", 100))
        object.__setattr__(self, "sector", _label(self.sector, "setor", 80))
        object.__setattr__(self, "currency", currency)
        object.__setattr__(self, "source_url", _source_url(self.source_url))
        for field, value in amounts.items():
            object.__setattr__(self, field, value)

    @property
    def identity(self) -> tuple[str, str]:
        return self.ticker, self.exchange

    @property
    def revenue_growth_pct(self) -> float | None:
        if self.prior_revenue == 0:
            return None
        growth = (self.revenue / self.prior_revenue - 1) * 100
        return growth if math.isfinite(growth) else None

    @property
    def operating_margin_pct(self) -> float | None:
        if self.revenue == 0:
            return None
        margin = self.operating_income / self.revenue * 100
        return margin if math.isfinite(margin) else None


_MICROSOFT_FY2026 = CompanyAnnualReport(
    ticker="MSFT",
    exchange="NASDAQ",
    name="Microsoft",
    sector="Tecnologia",
    period_start=date(2025, 7, 1),
    period_end=date(2026, 6, 30),
    currency="USD",
    revenue=331_839_000_000,
    prior_revenue=281_724_000_000,
    operating_income=155_237_000_000,
    operating_cash_flow=182_935_000_000,
    source_url="https://www.microsoft.com/investor/reports/ar26/",
)


def _setting_key(report: CompanyAnnualReport) -> str:
    return f"{_REPORT_PREFIX}{report.exchange}:{report.ticker}:{report.period_end.isoformat()}"


def save_company_report(repo: BaseRepo, report: CompanyAnnualReport) -> None:
    """Store one immutable report per listing and fiscal year-end."""
    data = asdict(report)
    data["period_start"] = report.period_start.isoformat()
    data["period_end"] = report.period_end.isoformat()
    repo.set_setting(_setting_key(report), json.dumps(data, ensure_ascii=False, allow_nan=False))


def _read_report(value: str) -> CompanyAnnualReport:
    data = json.loads(value)
    if not isinstance(data, dict):
        raise ValueError("Formato de relatório inválido.")
    for field in ("period_start", "period_end"):
        raw = data[field]
        parsed = date.fromisoformat(raw)
        if parsed.isoformat() != raw:
            raise ValueError("Formato de data inválido.")
        data[field] = parsed
    return CompanyAnnualReport(**data)


def load_company_reports(repo: BaseRepo) -> tuple[CompanyAnnualReport, ...]:
    reports = {_setting_key(_MICROSOFT_FY2026): _MICROSOFT_FY2026}
    for row in repo.q(
        "SELECT key,value FROM settings WHERE key>=? AND key<?",
        (_REPORT_PREFIX, _REPORT_PREFIX_END),
    ):
        try:
            report = _read_report(row["value"])
        except (TypeError, ValueError, KeyError, RecursionError):
            continue
        if _setting_key(report) == row["key"]:
            reports[row["key"]] = report
    return tuple(sorted(reports.values(), key=lambda row: (row.name.casefold(), row.identity, row.period_end)))


def company_report_with_peers(
    repo: BaseRepo, ticker: str, exchange: str
) -> tuple[CompanyAnnualReport | None, tuple[CompanyAnnualReport, ...]]:
    """Resolve both columns from one fresh snapshot, including after a save."""
    identity = normalize_company_identity(ticker, exchange)
    reports = load_company_reports(repo)
    latest = _latest(reports, identity)
    return latest, _comparable(reports, latest) if latest is not None else ()


def latest_company_report(repo: BaseRepo, ticker: str, exchange: str) -> CompanyAnnualReport | None:
    identity = normalize_company_identity(ticker, exchange)
    return _latest(load_company_reports(repo), identity)


def _latest(
    reports: tuple[CompanyAnnualReport, ...], identity: tuple[str, str]
) -> CompanyAnnualReport | None:
    matching = (row for row in reports if row.identity == identity)
    return max(matching, key=lambda report: report.period_end, default=None)


def comparable_company_reports(repo: BaseRepo, report: CompanyAnnualReport) -> tuple[CompanyAnnualReport, ...]:
    return _comparable(load_company_reports(repo), report)


def _comparable(
    reports: tuple[CompanyAnnualReport, ...], report: CompanyAnnualReport
) -> tuple[CompanyAnnualReport, ...]:
    """Use the same sector, currency and fiscal dates for side-by-side analysis."""
    sector = _sector_key(report.sector)
    return tuple(
        peer for peer in reports
        if peer.identity != report.identity
        and _sector_key(peer.sector) == sector
        and peer.currency == report.currency
        and peer.period_start == report.period_start
        and peer.period_end == report.period_end
    )

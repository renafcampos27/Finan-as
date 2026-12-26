"""Understand short sentences typed in the search box.

``almoço 12,50 ontem`` is a movement to record; ``posso gastar 300`` is a
question.  Anything without an amount is an ordinary search.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import date, timedelta

_AMOUNT = re.compile(
    r"(?<![\w/.,-])(?P<sign>[+-])?\s?(?:€\s?)?"
    r"(?P<value>\d{1,3}(?:[ .]\d{3})+(?:,\d{1,2})?|\d+(?:[.,]\d{1,2})?)"
    r"\s?(?P<unit>€|euros?\b|eur\b)?(?![\w/,-]|\.\d)",
    re.IGNORECASE,
)
_ISO_OR_SLASH = re.compile(
    r"(?<!\d)(?P<day>\d{1,2})[/-](?P<month>\d{1,2})(?:[/-](?P<year>\d{4}|\d{2}))?(?!\d)"
)
_DAY_OF_MONTH = re.compile(r"\b(?:no\s+)?dia\s+(?P<day>\d{1,2})\b", re.IGNORECASE)
_QUESTION = re.compile(
    r"^\s*(?:(?:sera\s+que\s+)?(?:eu\s+)?(?:posso|consigo|da\s+para|da\s+pra)\s+"
    r"(?:gastar|comprar|pagar)|quanto\s+posso\s+gastar)\b"
)
_INCOME = re.compile(
    r"\b(?:recebi|receita|salario|ordenado|vencimento|reembolso|venda|vendi)\b"
)
_COMMAND = re.compile(
    r"^\s*(?:gastei|paguei|comprei|recebi|registar|regista|adicionar|adiciona)\b\s*",
    re.IGNORECASE,
)
_WEEKDAYS = ("segunda", "terca", "quarta", "quinta", "sexta", "sabado", "domingo")
_EDGE_WORDS = {"de", "do", "da", "em", "no", "na", "por", "a", "o", "um", "uma", "com"}


@dataclass(frozen=True, slots=True)
class QuickEntry:
    description: str
    amount: float  # signed: negative for an expense
    day: date
    certain: bool  # the wording leaves no doubt that this is a movement


@dataclass(frozen=True, slots=True)
class SpendQuestion:
    amount: float | None  # None for "quanto posso gastar"
    item: str


def _fold(text: str) -> str:
    """Drop accents and case, keeping every character in its place."""
    return "".join(
        next(
            (c for c in unicodedata.normalize("NFD", char) if not unicodedata.combining(c)),
            char,
        ).lower()[:1]
        or char
        for char in text
    )


def _safe_date(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _take_date(text: str, today: date) -> tuple[date | None, str]:
    """Return the day mentioned and the text without it."""
    folded = _fold(text)
    for word, back in (("anteontem", 2), ("ontem", 1), ("hoje", 0), ("amanha", -1)):
        found = re.search(rf"\b{word}\b", folded)
        if found:
            return today - timedelta(days=back), _cut(text, found.span())
    found = _ISO_OR_SLASH.search(text)
    if found:
        year = int(found["year"] or today.year)
        day = _safe_date(
            year + 2000 if year < 100 else year, int(found["month"]), int(found["day"])
        )
        if day is not None:
            if not found["year"] and day > today:
                day = _safe_date(day.year - 1, day.month, day.day) or day
            return day, _cut(text, found.span())
    found = _DAY_OF_MONTH.search(text)
    if found:
        day = _safe_date(today.year, today.month, int(found["day"]))
        if day is None or day > today:
            last_month = today.replace(day=1) - timedelta(days=1)
            day = _safe_date(last_month.year, last_month.month, int(found["day"]))
        if day is not None:
            return day, _cut(text, found.span())
    found = re.search(
        rf"\b(?:na|no|esta|este|ultim[ao])\s+({'|'.join(_WEEKDAYS)})(?:-feira)?\b", folded
    ) or re.search(  # Alone only at the end: "Quinta da Rosa" is a place.
        rf"\b({'|'.join(_WEEKDAYS)})(?:-feira)?\s*$", folded
    )
    if found:
        back = (today.weekday() - _WEEKDAYS.index(found[1])) % 7 or 7
        return today - timedelta(days=back), _cut(text, found.span())
    return None, text


def _cut(text: str, span: tuple[int, int]) -> str:
    return f"{text[: span[0]]} {text[span[1] :]}"


def _take_amount(text: str) -> tuple[re.Match[str], float] | None:
    """Prefer an amount written as money over a bare number."""
    found = list(_AMOUNT.finditer(text))
    if not found:
        return None
    best = next(
        (m for m in found if m["unit"] or "€" in m[0]),
        next((m for m in found if re.search(r"[.,]\d{1,2}$", m["value"])), found[-1]),
    )
    raw = best["value"].replace(" ", "")
    if "," in raw or re.fullmatch(r"\d{1,3}(?:\.\d{3})+", raw):
        raw = raw.replace(".", "").replace(",", ".")
    value = float(raw)
    return (best, value) if value > 0 else None


def _words(text: str) -> str:
    words = " ".join(text.split()).strip(" ,.;:-+?!").split()
    while words and _fold(words[0]) in _EDGE_WORDS:
        words.pop(0)
    while words and _fold(words[-1]) in _EDGE_WORDS:
        words.pop()
    return " ".join(words)


def parse_question(text: str) -> SpendQuestion | None:
    found = _QUESTION.search(_fold(str(text or "")))
    if found is None:
        return None
    rest = text[found.end() :]
    money = _take_amount(rest)
    if money is None:
        return SpendQuestion(None, "") if "quanto" in found[0] else None
    match, amount = money
    return SpendQuestion(amount, _words(_cut(rest, match.span())))


def parse_entry(text: str, today: date | None = None) -> QuickEntry | None:
    raw = str(text or "").strip()
    if not raw or parse_question(raw) is not None:
        return None
    reference = today or date.today()
    folded = _fold(raw)
    day, rest = _take_date(raw, reference)
    money = _take_amount(rest)
    if money is None:
        return None
    match, amount = money
    command = _COMMAND.match(rest)
    leftover = _cut(rest, match.span())
    if command:
        leftover = _COMMAND.sub("", leftover, count=1)
    description = _words(leftover)
    if not re.search(r"[^\W\d_]{2}", description):
        return None
    income = match["sign"] == "+" or (
        match["sign"] != "-" and bool(_INCOME.search(folded))
    )
    return QuickEntry(
        description=description[:1].upper() + description[1:],
        amount=amount if income else -amount,
        day=day or reference,
        certain=bool(
            day
            or command
            or match["sign"]
            or match["unit"]
            or "€" in match[0]
            or re.search(r"[.,]\d{1,2}$", match["value"])
        ),
    )

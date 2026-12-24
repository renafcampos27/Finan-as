"""Aligned euro columns for financial tables, independent of input formatting."""

from math import isfinite

from utils.helpers import eur, format_eur_number


def table_eur(
    value: float | None, privacy: bool = False, *, signed: bool = False
) -> str:
    """Always show cents, preserving the app's rounding and privacy conventions."""
    if value is None or not isfinite(value):
        return "—"
    if privacy:
        return eur(value, True)
    number = format_eur_number(value)
    if "," not in number:
        number += ",00"
    sign = "+" if signed and value > 0 and number != "0,00" else ""
    return f"{sign}{number} €"

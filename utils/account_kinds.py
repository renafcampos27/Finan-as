"""What kind of place an account is, which decides how its balance is read."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

SETTING_KEY = "account_kinds"
DEFAULT_KIND = "current"


@dataclass(frozen=True, slots=True)
class AccountKind:
    key: str
    icon: str
    label: str


KINDS: dict[str, AccountKind] = {
    kind.key: kind
    for kind in (
        AccountKind("current", "🏦", "À ordem"),
        AccountKind("savings", "🐷", "Poupança"),
        AccountKind("credit", "💳", "Cartão de crédito"),
        AccountKind("cash", "💶", "Dinheiro"),
    )
}


def clean_kinds(raw: Any) -> dict[str, str]:
    """The saved choices, without anything that is not one of the kinds."""
    try:
        data = json.loads(str(raw or "{}"))
    except (TypeError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {str(key): str(kind) for key, kind in data.items() if str(kind) in KINDS}


__all__ = ["DEFAULT_KIND", "KINDS", "SETTING_KEY", "AccountKind", "clean_kinds"]

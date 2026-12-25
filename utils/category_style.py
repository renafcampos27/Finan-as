"""One colour and one icon per category, the same in lists and charts."""

from __future__ import annotations

import colorsys
import hashlib
import json
import re
import unicodedata
from typing import Any

SETTING_KEY = "category_styles"
FALLBACK_ICON = "🏷️"

_COLOURS = {
    "alimentacao": "#0072B2",
    "supermercado": "#009E73",
    "restaurantes": "#E69F00",
    "casa e contas": "#6F42C1",
    "transporte": "#56B4E9",
    "saude": "#D55E00",
    "educacao": "#CC79A7",
    "lazer": "#F97316",
    "subscricoes": "#0F766E",
    "desporto": "#84CC16",
    "animais": "#8B5CF6",
    "higiene": "#06B6D4",
    "compras grandes": "#DC2626",
    "investimentos": "#2563EB",
    "rendimentos": "#16803A",
    "reembolsos": "#14B8A6",
    "diversos": "#64748B",
    "outros": "#64748B",
}
_ICONS = {
    "alimentacao": "🍎",
    "supermercado": "🛒",
    "restaurantes": "🍽️",
    "casa e contas": "🏠",
    "transporte": "🚌",
    "saude": "💊",
    "educacao": "🎓",
    "lazer": "🎬",
    "subscricoes": "🔁",
    "desporto": "🏃",
    "animais": "🐾",
    "higiene": "🧴",
    "compras grandes": "🛍️",
    "investimentos": "📈",
    "rendimentos": "💶",
    "reembolsos": "↩️",
    "diversos": "📦",
    "outros": "📦",
}
PALETTE = tuple(dict.fromkeys(_COLOURS.values()))
ICONS = tuple(
    dict.fromkeys(
        (
            *_ICONS.values(),
            *"☕ 🍺 🚗 ⛽ ✈️ 👶 👕 💇 📱 💡 💧 🌐 🎁 🎮 📚 🎵 🧾 🏦 🔧 🌱 ❤️ ⭐".split(),
        )
    )
)

#: What the user chose, by folded name. Loaded once and after every change.
_custom: dict[str, dict[str, str]] = {}


def category_key(name: Any) -> str:
    text = unicodedata.normalize("NFKD", str(name or "Sem categoria"))
    return (
        "".join(char for char in text if not unicodedata.combining(char))
        .casefold()
        .strip()
    )


def clean_styles(raw: Any) -> dict[str, dict[str, str]]:
    """Keep only well formed choices from a stored setting."""
    try:
        data = json.loads(raw) if isinstance(raw, str) else raw
    except (TypeError, ValueError):
        return {}
    result: dict[str, dict[str, str]] = {}
    for name, style in data.items() if isinstance(data, dict) else ():
        if not isinstance(style, dict):
            continue
        kept: dict[str, str] = {}
        if re.fullmatch(r"#[0-9A-Fa-f]{6}", str(style.get("colour") or "")):
            kept["colour"] = str(style["colour"])
        icon = str(style.get("icon") or "").strip()
        if 0 < len(icon) <= 8 and not icon.isascii():
            kept["icon"] = icon
        if kept:
            result[category_key(name)] = kept
    return result


def use_styles(raw: Any) -> None:
    _custom.clear()
    _custom.update(clean_styles(raw))


def category_color(name: Any) -> str:
    """Return the chosen colour, or a stable one for that name."""
    key = category_key(name)
    chosen = _custom.get(key, {}).get("colour") or _COLOURS.get(key)
    if chosen:
        return chosen
    digest = hashlib.sha256(key.encode("utf-8")).digest()
    hue = int.from_bytes(digest[:2], "big") / 65535.0
    saturation = 0.62 + (digest[2] / 255.0) * 0.16
    lightness = 0.42 + (digest[3] / 255.0) * 0.12
    red, green, blue = colorsys.hls_to_rgb(hue, lightness, saturation)
    return f"#{round(red * 255):02x}{round(green * 255):02x}{round(blue * 255):02x}"


def category_icon(name: Any) -> str:
    key = category_key(name)
    return _custom.get(key, {}).get("icon") or _ICONS.get(key, FALLBACK_ICON)

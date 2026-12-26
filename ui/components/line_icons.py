"""One set of line icons for the menu, the tabs, the cards and the top bar.

Labels in the code keep starting with an emoji, which is easy to read there and
in tests. What is drawn is the matching line icon, in the colour of the text.
Categories keep their own coloured emoji: there it tells one from another.
"""

from __future__ import annotations

import re
from functools import lru_cache

from PySide6.QtCore import QByteArray, QRectF, QSize, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

_SHAPES: dict[str, str] = {
    "home": '<path d="M3 10.5 12 3l9 7.5V20a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z"/>',
    "swap": '<path d="M8 3 4 7l4 4M4 7h16M16 21l4-4-4-4M20 17H4"/>',
    "bank": '<path d="M3 21h18M5 21V10M9.5 21V10M14.5 21V10M19 21V10M12 3 3 8v2h18V8z"/>',
    "tag": '<path d="M12.6 2.6H4a1.4 1.4 0 0 0-1.4 1.4v8.6L11.8 21.8a2 2 0 0 0 2.8 0l7.2-7.2a2 2 0 0 0 0-2.8z"/><circle cx="7.5" cy="7.5" r="1.2"/>',
    "calendar": '<rect x="3" y="4.5" width="18" height="16.5" rx="2"/><path d="M3 10h18M8 2.5v4M16 2.5v4"/>',
    "repeat": '<path d="m17 2 4 4-4 4M3 11V9a3 3 0 0 1 3-3h15M7 22l-4-4 4-4M21 13v2a3 3 0 0 1-3 3H3"/>',
    "bell": '<path d="M6 8.5a6 6 0 0 1 12 0c0 6.5 3 8 3 8H3s3-1.500 3-8M10.200 20.500a2 2 0 0 0 3.600 0"/>',
    "target": '<circle cx="12" cy="12" r="9.500"/><circle cx="12" cy="12" r="5.500"/><circle cx="12" cy="12" r="1.500"/>',
    "trophy": '<path d="M7 3h10v6a5 5 0 0 1-10 0zM7 5H3.500v1.500A3.500 3.500 0 0 0 7 10M17 5h3.500v1.500A3.500 3.500 0 0 1 17 10M12 14v4M8 21h8M9.500 18h5v3"/>',
    "flag": '<path d="M5 21V4M5 4s1.500-1 4.500-1 5 2 8 2S20 4 20 4v10s-1 1-3 1-5-2-8-2-4 1-4 1"/>',
    "cart": '<circle cx="9" cy="20" r="1.300"/><circle cx="18" cy="20" r="1.300"/><path d="M2 3h3l2.600 12h11L21 7H6"/>',
    "briefcase": '<rect x="2.500" y="7" width="19" height="13" rx="2"/><path d="M8.500 7V5a2 2 0 0 1 2-2h3a2 2 0 0 1 2 2v2M2.500 13h19"/>',
    "bars": '<path d="M4 20V10M10 20V4M16 20v-7M21.500 20h-20"/>',
    "trend_up": '<path d="m2.500 17 6.500-6.500 4.500 4.500L21.500 7M15.500 7h6v6"/>',
    "trend_down": '<path d="m2.500 7 6.500 6.500 4.500-4.500 8 8M15.500 17h6v-6"/>',
    "donut": '<circle cx="12" cy="12" r="9.500"/><circle cx="12" cy="12" r="4"/><path d="M12 2.500V8M20.500 16l-5-2.200"/>',
    "compass": '<circle cx="12" cy="12" r="9.500"/><path d="m15.800 8.200-2.100 5.500-5.500 2.100 2.100-5.500z"/>',
    "puzzle": '<path d="M10 4.500a2 2 0 1 1 4 0V6h4a1 1 0 0 1 1 1v3.500h-1a2 2 0 1 0 0 4h1V20a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1v-5h1.500a2 2 0 1 0 0-4H4V7a1 1 0 0 1 1-1h5z"/>',
    "check": '<circle cx="12" cy="12" r="9.500"/><path d="m7.800 12.300 2.900 2.900 5.600-6"/>',
    "file": '<path d="M14 2.500H6.500A1.500 1.500 0 0 0 5 4v16a1.500 1.500 0 0 0 1.500 1.500h11A1.500 1.500 0 0 0 19 20V7.500zM14 2.500v5h5M9 13h6M9 17h6"/>',
    "heart": '<path d="M12 20.800 4 12.900a5.200 5.200 0 0 1 7.300-7.400l.7.700.7-.7a5.200 5.200 0 0 1 7.300 7.400z"/>',
    "pulse": '<path d="M2 12h4.500L9.500 4l5 16 3-8H22"/>',
    "shield": '<path d="M12 22s8-3.500 8-10V5l-8-3-8 3v7c0 6.500 8 10 8 10z"/>',
    "flask": '<path d="M9 2.500h6M10 2.500V9L4.300 18.800a1.800 1.800 0 0 0 1.600 2.700h12.200a1.800 1.800 0 0 0 1.600-2.700L14 9V2.500M7.500 14.500h9"/>',
    "brain": '<path d="M12 5a3 3 0 0 0-5.800-.9A3.500 3.500 0 0 0 3.500 9.500 3.700 3.700 0 0 0 5 16a3.500 3.500 0 0 0 7 1.500zM12 5a3 3 0 0 1 5.800-.9 3.500 3.500 0 0 1 2.700 5.400A3.700 3.700 0 0 1 19 16a3.500 3.500 0 0 1-7 1.500"/>',
    "bulb": '<path d="M9 18h6M10 21.500h4M15 14.500c.300-1.200.900-1.900 1.700-2.700A6 6 0 1 0 7.300 11.800c.800.800 1.400 1.500 1.700 2.700"/>',
    "gear": '<circle cx="12" cy="12" r="3"/><path d="M12 2.500v3M12 18.500v3M21.500 12h-3M5.500 12h-3M18.700 5.300l-2.100 2.100M7.400 16.600l-2.100 2.100M18.700 18.700l-2.100-2.100M7.400 7.400 5.300 5.300"/><circle cx="12" cy="12" r="6.500"/>',
    "database": '<ellipse cx="12" cy="5" rx="8.500" ry="3"/><path d="M3.500 5v14c0 1.700 3.800 3 8.500 3s8.500-1.300 8.500-3V5M3.500 12c0 1.700 3.800 3 8.500 3s8.500-1.300 8.500-3"/>',
    "inbox": '<path d="M12 3v11M7.500 9.500 12 14l4.500-4.500M3.500 15v4.500A1.500 1.500 0 0 0 5 21h14a1.500 1.500 0 0 0 1.500-1.500V15"/>',
    "outbox": '<path d="M12 14V3M7.500 7.500 12 3l4.500 4.500M3.500 15v4.500A1.500 1.500 0 0 0 5 21h14a1.500 1.500 0 0 0 1.500-1.500V15"/>',
    "calculator": '<rect x="4.500" y="2.500" width="15" height="19" rx="2"/><path d="M8 7h8M8 12h.01M12 12h.01M16 12h.01M8 16.500h.01M12 16.500h.01M16 16.500h.01"/>',
    "receipt": '<path d="M5 2.500v19l2.300-1.500 2.400 1.500 2.300-1.500 2.300 1.500 2.400-1.500 2.300 1.500v-19l-2.300 1.500-2.400-1.500L12 4 9.700 2.500 7.300 4zM9 9h6M9 13.500h6"/>',
    "clock": '<circle cx="12" cy="12" r="9.500"/><path d="M12 6.500V12l3.500 2"/>',
    "palette": '<path d="M12 2.500a9.500 9.500 0 0 0 0 19c1.300 0 2-.900 2-1.900 0-1.300-1-1.700-1-2.800 0-.900.700-1.600 1.700-1.600H17a4.500 4.500 0 0 0 4.500-4.700c0-4.500-4.300-8-9.500-8z"/><path d="M7 12h.01M9 7.500h.01M14.500 7h.01"/>',
    "warning": '<path d="M10.400 3.700 2 18.500A1.800 1.800 0 0 0 3.600 21.200h16.800a1.800 1.800 0 0 0 1.600-2.700L13.600 3.700a1.800 1.800 0 0 0-3.200 0zM12 9v4.500M12 17.200h.01"/>',
    "lifebuoy": '<circle cx="12" cy="12" r="9.500"/><circle cx="12" cy="12" r="4"/><path d="m5.300 5.300 3.900 3.900M14.800 14.800l3.900 3.900M18.700 5.300l-3.900 3.900M9.200 14.800l-3.900 3.900"/>',
    "lock": '<rect x="4" y="10.500" width="16" height="11" rx="2"/><path d="M7.500 10.500V7a4.500 4.500 0 0 1 9 0v3.500"/>',
    "link": '<path d="M10 13.500a4.800 4.800 0 0 0 7.200.500l2.900-2.900a4.800 4.800 0 0 0-6.800-6.800L11.700 6M14 10.500a4.800 4.800 0 0 0-7.200-.500l-2.900 2.900a4.800 4.800 0 0 0 6.800 6.800l1.600-1.700"/>',
    "sparkles": '<path d="M12 3.500 13.900 9l5.600 2-5.600 2L12 18.500 10.100 13l-5.600-2 5.600-2zM19 16v5M16.500 18.500h5"/>',
    "bolt": '<path d="M13 2.500 4 13.500h7l-1 8 9-11h-7z"/>',
    "gem": '<path d="M6.500 3h11L22 9 12 21.500 2 9zM2 9h20M12 21.500 8.500 9 12 3l3.500 6z"/>',
    "ruler": '<path d="m2.500 16 13.500-13.500 5.500 5.500L8 21.500zM12.500 6l2 2M9 9.500l2 2M5.500 13l2 2"/>',
    "bridge": '<path d="M2 17h20M5 17V7M19 17V7M5 7c2 5 12 5 14 0M12 11v6M8.500 10v7M15.500 10v7"/>',
    "sliders": '<path d="M4 21v-6M4 10V3M12 21v-9M12 7V3M20 21v-4M20 12V3M1.500 15h5M9.500 7h5M17.500 17h5"/>',
    "dice": '<rect x="3" y="3" width="18" height="18" rx="3"/><path d="M8 8h.01M16 8h.01M12 12h.01M8 16h.01M16 16h.01"/>',
    "card": '<rect x="2" y="5" width="20" height="14" rx="2"/><path d="M2 10h20M6 15h4"/>',
    "layers": '<path d="m12 2.500 9.500 5L12 12.500l-9.500-5zM2.500 12.500l9.500 5 9.500-5M2.500 17l9.500 5 9.500-5"/>',
    "search": '<circle cx="11" cy="11" r="7.500"/><path d="m21 21-4.700-4.700"/>',
    "list": '<path d="M8.500 6H21M8.500 12H21M8.500 18H21M3.500 6h.01M3.500 12h.01M3.500 18h.01"/>',
    "rocket": '<path d="M12 15 9 12c1-4 4-8.500 12-9-.500 8-5 11-9 12zM9 12H4.500s.500-3 2-4S11 8 11 8M12 15v4.500s3-.500 4-2 0-4.500 0-4.500M5 16c-1.500 1.300-2 5-2 5s3.700-.500 5-2"/>',
    "arrows_h": '<path d="m17 7 5 5-5 5M7 7l-5 5 5 5M2 12h20"/>',
    "arrows_v": '<path d="m7 17 5 5 5-5M7 7l5-5 5 5M12 2v20"/>',
    "shop": '<path d="M3 9.500 4.500 3h15L21 9.500M3 9.500a3 3 0 0 0 6 0 3 3 0 0 0 6 0 3 3 0 0 0 6 0M4.500 13v8h15v-8M10 21v-5h4v5"/>',
    "broom": '<path d="m19.500 3-7 8M9 9.500l6 5M7.500 11 3 16.500 11.500 21l4.500-5.500zM7 19l2-2.500"/>',
    "folder": '<path d="M3 19V5.500A1.500 1.500 0 0 1 4.500 4h4.700l2.300 3h8A1.500 1.500 0 0 1 21 8.500V19a1.500 1.500 0 0 1-1.500 1.500h-15A1.500 1.500 0 0 1 3 19z"/>',
    "sun": '<circle cx="12" cy="12" r="4.500"/><path d="M12 2v2.500M12 19.500V22M4.900 4.900l1.800 1.800M17.300 17.300l1.800 1.800M2 12h2.500M19.500 12H22M4.900 19.100l1.800-1.800M17.300 6.700l1.800-1.800"/>',
    "ladder": '<path d="M8 2v20M16 2v20M8 6h8M8 11h8M8 16h8"/>',
    "wave": '<path d="M2 7c2.500 0 2.500 2 5 2s2.500-2 5-2 2.500 2 5 2 2.500-2 5-2M2 13c2.500 0 2.500 2 5 2s2.500-2 5-2 2.500 2 5 2 2.500-2 5-2M2 19c2.500 0 2.500 2 5 2s2.500-2 5-2 2.500 2 5 2 2.500-2 5-2"/>',
    "eye": '<path d="M2 12s3.600-7 10-7 10 7 10 7-3.600 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
    "eye_off": '<path d="M9.900 5.200A9.800 9.800 0 0 1 12 5c6.400 0 10 7 10 7a17 17 0 0 1-2.900 3.700M6.500 6.600A16.500 16.500 0 0 0 2 12s3.600 7 10 7a9.700 9.700 0 0 0 5.400-1.600M9.900 9.900a3 3 0 0 0 4.200 4.200M2.500 2.500l19 19"/>',
    "arrow_up": '<path d="M12 20V4M5.500 10.500 12 4l6.500 6.500"/>',
    "arrow_down": '<path d="M12 4v16M5.500 13.500 12 20l6.500-6.500"/>',
    "arrow_right": '<path d="M4 12h16M13.500 5.500 20 12l-6.500 6.500"/>',
    "equal": '<path d="M5 9h14M5 15h14"/>',
    "average": '<path d="M4 9c2.700-3 5.300 3 8 0s5.300-3 8 0M4 16c2.700-3 5.300 3 8 0s5.300-3 8 0"/>',
    "percent": '<path d="M19 5 5 19"/><circle cx="7" cy="7" r="2.500"/><circle cx="17" cy="17" r="2.500"/>',
    "sum": '<path d="M18 7V4H6l7 8-7 8h12v-3"/>',
    "coins": '<circle cx="8.500" cy="8.500" r="6"/><path d="M17.700 10a6 6 0 1 1-7.600 7.900M7.500 6h1.300v5M7.500 11h2.600"/>',
    "scale": '<path d="M12 3v18M7 21h10M5 6.500h14M5 6.500 2 14a3.500 3.500 0 0 0 6 0zM19 6.500 16 14a3.500 3.500 0 0 0 6 0z"/>',
    "wallet": '<path d="M20 7V5a1.500 1.500 0 0 0-1.500-1.500H5A2.500 2.500 0 0 0 5 8.500h14.500A1.500 1.500 0 0 1 21 10v9.500a1.500 1.500 0 0 1-1.500 1.500H5A2.500 2.500 0 0 1 2.500 18.500V6M17 14.700h.01"/>',
    "piggy": '<path d="M4 12.500C4 8.500 7.600 6 12 6c1.300 0 2.500.200 3.500.600C16.300 5.500 18 5 19 5l-.500 3c1 .900 1.700 2 2 3.200H22V15h-2.200a7 7 0 0 1-2.300 2.500V20h-3v-1.300a11 11 0 0 1-5 0V20h-3v-2.700A6 6 0 0 1 4 12.500zM4 12.500S2 12 2 10M16 11h.01M9 9.500c1.300-.500 2.700-.600 4-.300"/>',
    "pin": '<path d="M12 21.500s7-6.500 7-12a7 7 0 0 0-14 0c0 5.500 7 12 7 12z"/><circle cx="12" cy="9.500" r="2.500"/>',
    "pencil": '<path d="M4 20.500l1-4.500L16.500 4.500a2.100 2.100 0 0 1 3 3L8 19zM14.500 6.500l3 3"/>',
    "trash": '<path d="M3.500 6h17M8.500 6V3.500h7V6M5.500 6l1 15h11l1-15M10 10.500v6M14 10.500v6"/>',
    "save": '<path d="M4.500 3h12L21 7.500V19.500a1.500 1.500 0 0 1-1.500 1.500h-15A1.500 1.500 0 0 1 3 19.500v-15A1.500 1.500 0 0 1 4.500 3zM7.500 21v-7h9v7M7.500 3v4.500h7"/>',
    "chat": '<path d="M21 11.500a8 8 0 0 1-8 8c-1.300 0-2.600-.300-3.700-.800L3.500 20.500l1.700-5A8 8 0 1 1 21 11.500z"/>',
    "globe": '<circle cx="12" cy="12" r="9.500"/><path d="M2.500 12h19M12 2.500c3 3 4 6 4 9.500s-1 6.500-4 9.500c-3-3-4-6-4-9.500s1-6.500 4-9.500z"/>',
    "box": '<path d="m12 2.500 9 5v9l-9 5-9-5v-9zM3 7.500l9 5 9-5M12 12.500v9"/>',
    "undo": '<path d="M8.500 14 4 9.500 8.500 5M4 9.500h10a6 6 0 0 1 0 12h-3"/>',
    "menu": '<path d="M4 6.500h16M4 12h16M4 17.500h16"/>',
    "more": '<path d="M5 12h.01M12 12h.01M19 12h.01"/>',
    "filter": '<path d="M3 4.500h18L14 13v6l-4 2v-8z"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "refresh": '<path d="M20.500 12a8.500 8.500 0 1 1-2.500-6L20.500 8.500M20.500 3.500v5h-5"/>',
}

_FOR_EMOJI: dict[str, str] = {
    "🏠": "home", "🔄": "swap", "🏦": "bank", "🏛": "bank", "🏷": "tag", "📅": "calendar",
    "🗓": "calendar", "🔁": "repeat", "🔔": "bell", "🎯": "target", "🏆": "trophy",
    "🏁": "flag", "🛒": "cart", "🛍": "cart", "💼": "briefcase", "📊": "bars", "📈": "trend_up",
    "📉": "trend_down", "🍩": "donut", "🧭": "compass", "🧩": "puzzle", "✅": "check",
    "📄": "file", "💚": "heart", "🩺": "pulse", "🛡": "shield", "🧪": "flask", "🧠": "brain",
    "💡": "bulb", "⚙": "gear", "🗂": "database", "📥": "inbox", "📤": "outbox",
    "🧮": "calculator", "🧾": "receipt", "🕘": "clock", "⏱": "clock", "⏳": "clock",
    "🎨": "palette", "⚠": "warning", "🚨": "warning", "🚦": "warning", "🛟": "lifebuoy",
    "🔒": "lock", "🔐": "lock", "🔗": "link", "✨": "sparkles", "🔮": "sparkles", "⚡": "bolt",
    "🔥": "bolt", "💎": "gem", "📐": "ruler", "🌉": "bridge", "🎚": "sliders", "🎛": "sliders",
    "🎲": "dice", "💳": "card", "📑": "layers", "🔎": "search", "🔍": "search", "📋": "list",
    "🚀": "rocket", "↔": "arrows_h", "↕": "arrows_v", "🏪": "shop", "🧹": "broom",
    "📁": "folder", "🏖": "sun", "🪜": "ladder", "🌊": "wave", "👁": "eye", "🙈": "eye_off",
    "🫧": "donut", "🤝": "coins", "🧬": "database", "↑": "arrow_up", "↓": "arrow_down", "→": "arrow_right",
    "➡": "arrow_right", "↗": "trend_up", "=": "equal", "≈": "average", "%": "percent",
    "Σ": "sum", "💰": "coins", "💶": "coins", "⚖": "scale", "👛": "wallet", "🐷": "piggy",
    "📍": "pin", "📌": "pin", "✏": "pencil", "📝": "pencil", "🗑": "trash", "💾": "save",
    "💬": "chat", "🌍": "globe", "📦": "box", "↶": "undo", "↩": "undo", "☰": "menu",
    "⋯": "more", "◎": "piggy", "◆": "gem", "✓": "check", "◔": "donut", "□": "box",
    "📖": "file", "🔬": "search", "🔺": "trend_up", "➕": "plus", "+": "plus", "↻": "refresh",
    "↺": "refresh", "▥": "bars", "◌": "donut", "⛵": "wave", "🎉": "sparkles",
}
_LEADING = re.compile(r"^\s*([^\w\s«\"'(]\uFE0F?)\s+(?=\S)")


def icon_name(symbol: object) -> str:
    """The line icon that stands for an emoji or sign, or an empty text."""
    return _FOR_EMOJI.get(str(symbol or "").strip().replace("\uFE0F", ""), "")


def split_icon(text: object) -> tuple[str, str]:
    """``("home", "Início")`` for ``"🏠  Início"``; no icon leaves the text whole."""
    value = str(text or "")
    found = _LEADING.match(value)
    name = icon_name(found[1]) if found else ""
    return (name, value[found.end():]) if found and name else ("", value)


@lru_cache(maxsize=512)
def line_pixmap(name: str, color: str, size: int, ratio: float = 1.0) -> QPixmap:
    """Draw an icon; ``size`` is in logical pixels."""
    side = max(1, round(size * max(1.0, ratio)))
    pixmap = QPixmap(QSize(side, side))
    pixmap.fill(Qt.transparent)
    shape = _SHAPES.get(name)
    if shape:
        svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
            f'stroke="{color}" stroke-width="1.9" stroke-linecap="round" '
            f'stroke-linejoin="round">{shape}</svg>'
        )
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.Antialiasing)
        QSvgRenderer(QByteArray(svg.encode())).render(painter, QRectF(0, 0, side, side))
        painter.end()
    pixmap.setDevicePixelRatio(max(1.0, ratio))
    return pixmap


def line_icon(name: str, color: str, chosen: str = "", size: int = 18, ratio: float = 1.0) -> QIcon:
    """An icon that takes the ``chosen`` colour when its button is checked."""
    icon = QIcon(line_pixmap(name, color, size, ratio))
    if chosen:
        icon.addPixmap(line_pixmap(name, chosen, size, ratio), QIcon.Normal, QIcon.On)
    return icon


__all__ = ["icon_name", "line_icon", "line_pixmap", "split_icon"]

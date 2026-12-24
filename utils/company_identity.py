"""Canonical ticker and exchange identifiers for equity holdings and reports."""

from __future__ import annotations

import re
import unicodedata


def is_stock_asset_class(asset_class: str) -> bool:
    folded = unicodedata.normalize("NFKD", asset_class.strip().casefold())
    plain = "".join(char for char in folded if not unicodedata.combining(char))
    return plain in {"acao", "acoes", "accao", "accoes", "stock", "stocks", "equity", "equities"}


def normalize_holding_company_identity(
    ticker: str | None, exchange: str | None
) -> tuple[str, str] | None:
    if (ticker is not None and not isinstance(ticker, str)) or (
        exchange is not None and not isinstance(exchange, str)
    ):
        raise ValueError("Indica o ticker e a bolsa como texto.")
    ticker = (ticker or "").strip().upper()
    exchange = (exchange or "").strip().upper()
    if not ticker and not exchange:
        return None
    if not ticker or not exchange:
        raise ValueError("Indica o ticker e a bolsa, ou deixa ambos em branco.")
    if not re.fullmatch(r"[A-Z0-9](?:[A-Z0-9.-]{0,22}[A-Z0-9])?", ticker):
        raise ValueError("Usa um ticker válido, como MSFT ou BRK.B.")
    if not re.fullmatch(r"[A-Z0-9](?:[A-Z0-9-]{0,18}[A-Z0-9])?", exchange):
        raise ValueError("Usa um código de bolsa válido, como NASDAQ, NYSE ou XLIS.")
    exchange = {"XNAS": "NASDAQ", "XNYS": "NYSE"}.get(exchange, exchange)
    return ticker, exchange

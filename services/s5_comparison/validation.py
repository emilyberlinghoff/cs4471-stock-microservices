"""S5 input checks shared by the HTTP API, CLI, and Python integration."""

from collections.abc import Mapping

from common.errors import InputValidationError
from common.validation import GLOBAL_TICKER, calendar_name, validate_exchange_dates


def validate_inputs(symbols, start_date, end_date, exchange="NYSE", exchanges=None):
    if isinstance(symbols, (str, bytes, Mapping)) or symbols is None:
        raise InputValidationError("Provide 2–5 distinct stock symbols as a list.", "symbols")
    try:
        symbols = list(symbols)
    except TypeError:
        raise InputValidationError("Provide 2–5 distinct stock symbols as a list.", "symbols") from None
    if not 2 <= len(symbols) <= 5:
        raise InputValidationError("Provide 2–5 distinct stock symbols.", "symbols")
    normalized = []
    for symbol in symbols:
        if not isinstance(symbol, str) or not GLOBAL_TICKER.fullmatch(symbol.strip()):
            affected = symbol if isinstance(symbol, str) else None
            raise InputValidationError("Each stock symbol must be a string of 1–64 ASCII ticker characters without spaces or commas.",
                                       "symbols", affected)
        normalized.append(symbol.strip().upper())
    if len(set(normalized)) != len(normalized):
        raise InputValidationError("Stock symbols must be distinct after normalization.", "symbols")
    validate_exchange_dates(start_date, end_date)
    exchange = calendar_name(exchange)
    if exchanges is None:
        exchanges = {}
    if not isinstance(exchanges, Mapping):
        raise InputValidationError("exchanges must be an object mapping requested symbols to calendars.", "exchanges")
    overrides = {}
    for key, value in exchanges.items():
        if not isinstance(key, str) or key.strip().upper() not in normalized:
            raise InputValidationError("Exchange overrides must refer to requested symbols.", "exchanges")
        symbol = key.strip().upper()
        if symbol in overrides:
            raise InputValidationError("Exchange override symbols must be distinct after normalization.", "exchanges", symbol)
        overrides[symbol] = calendar_name(value, "exchanges", symbol)
    return {"symbols": normalized, "start_date": start_date, "end_date": end_date,
            "exchange": exchange, "exchanges": overrides}

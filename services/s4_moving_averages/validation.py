"""Validate moving-average inputs for both HTTP and CLI usage."""

from common.errors import InputValidationError
from common.validation import GLOBAL_TICKER, calendar_name, validate_exchange_dates


def validate_inputs(symbol, start_date, end_date, exchange="NYSE") -> dict:
    if not isinstance(symbol, str) or not GLOBAL_TICKER.fullmatch(symbol.strip().upper()):
        raise InputValidationError("Provide one stock symbol of 1–64 ticker characters.", "symbol")
    symbol = symbol.strip().upper()
    validate_exchange_dates(start_date, end_date, symbol)
    return {"symbol": symbol, "exchange": calendar_name(exchange, symbol=symbol)}

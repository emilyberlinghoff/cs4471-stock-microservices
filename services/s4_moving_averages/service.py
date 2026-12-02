"""Retrieve Alpha Vantage history and feed S4's moving-average core.

Run with python -m services.s4_moving_averages.service SYMBOL START END.
HTTP routes are in app.py.
"""

import argparse
import json
import sys
from datetime import date, timedelta

from common.alpha_vantage import AlphaVantageClient
from common.errors import InputValidationError, ServiceError
from common.exchange_sessions import trading_days
from common.validation import iso_date
from .calculation import calculate_moving_averages
from .validation import validate_inputs


def trading_sessions(start: date, end: date, exchange: str, symbol: str) -> list[str]:
    """Return requested sessions and at most 49 preceding exchange sessions."""
    # One year gives enough lookback for normal exchange schedules.
    lookback = start - timedelta(days=min(366, start.toordinal() - 1))
    try:
        days = trading_days(exchange, lookback, end)
    except (RuntimeError, ValueError, KeyError, OverflowError):
        raise InputValidationError("Unsupported exchange calendar or date range.", "exchange", symbol) from None
    prior = [day for day in days if day < start.isoformat()][-49:]
    return prior + [day for day in days if day >= start.isoformat()]


def fetch_moving_averages(
    symbol: str, start_date: str, end_date: str, *, exchange: str = "NYSE", client=None
) -> dict:
    """Fetch unadjusted closes, retain gaps, and calculate requested SMAs.

    Explicitly select the symbol's exchange calendar. NYSE is the default for
    the project's US-listed examples; no exchange is inferred from a ticker.
    """
    inputs = validate_inputs(symbol, start_date, end_date, exchange)
    symbol, exchange = inputs["symbol"], inputs["exchange"]
    start, end = iso_date(start_date), iso_date(end_date)
    sessions = trading_sessions(start, end, exchange, symbol)
    requested = [day for day in sessions if day >= start_date]
    if not requested:
        raise ServiceError("INSUFFICIENT_DATA", f"No trading sessions in the requested interval for {symbol}.", symbol=symbol)

    client = client if client is not None else AlphaVantageClient()
    prices = client.fetch_daily_closes(symbol)
    # A compact response contains only the newest 100 observations. Refuse to
    # interpret a short response as a complete historical/warm-up dataset.
    if client.outputsize == "compact" and min(prices) > sessions[0]:
        raise ServiceError(
            "INSUFFICIENT_DATA",
            f"Compact Alpha Vantage history does not cover the requested interval and 49-session warm-up for {symbol}. "
            "Use a covered recent range or full history with an entitled key.",
            symbol=symbol,
        )
    selected = {day: prices[day] for day in sessions if day in prices}
    try:
        result = calculate_moving_averages(
            symbol, start_date, end_date, selected, trading_dates=sessions
        )
    except ServiceError as error:
        raise ServiceError(error.code, str(error), symbol=symbol) from None
    result["source"] = "Alpha Vantage"
    result["exchange_calendar"] = exchange
    return result


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Calculate S4 moving averages using Alpha Vantage daily closes.")
    parser.add_argument("symbol")
    parser.add_argument("start_date", help="YYYY-MM-DD")
    parser.add_argument("end_date", help="YYYY-MM-DD")
    parser.add_argument("--exchange", default="NYSE", help="pandas_market_calendars exchange name (default: NYSE)")
    args = parser.parse_args(argv)
    try:
        result = fetch_moving_averages(args.symbol, args.start_date, args.end_date, exchange=args.exchange)
    except ServiceError as error:
        print(json.dumps(error.as_response(), allow_nan=False), file=sys.stderr)
        return 1
    print(json.dumps(result, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

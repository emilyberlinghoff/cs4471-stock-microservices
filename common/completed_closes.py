"""Exchange-session validation used by daily returns and volatility."""

import os
import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation

import exchange_calendars

from common.alpha_vantage import AlphaVantageClient, SERIES_KEY, check_provider_response
from common.errors import ServiceError
from common.validation import US_TICKER, iso_date


def validate_request(symbol, start_date, end_date, today):
    """Check the three request inputs and return cleaned-up values."""
    inputs = {"symbol": symbol, "start_date": start_date, "end_date": end_date}

    for name, value in inputs.items():
        if value is None or (isinstance(value, str) and not value.strip()):
            raise ServiceError("MISSING_INPUT", f"Missing required input: {name}.", 400)

    if not isinstance(symbol, str) or not symbol.strip().isascii():
        raise ServiceError("INVALID_SYMBOL", "Invalid stock symbol.", 400)

    symbol = symbol.strip().upper()
    if not US_TICKER.fullmatch(symbol):
        raise ServiceError("INVALID_SYMBOL", "Invalid stock symbol.", 400)

    dates = []
    for name, value in (("start_date", start_date), ("end_date", end_date)):
        if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            raise ServiceError("INVALID_DATE", f"{name} must use YYYY-MM-DD.", 400)
        try:
            dates.append(iso_date(value))
        except ValueError:
            raise ServiceError("INVALID_DATE", f"{name} is not a valid date.", 400)

    start, end = dates
    if start > end:
        raise ServiceError("INVALID_DATE_RANGE", "start_date cannot be after end_date.", 400)
    if start > today or end > today:
        raise ServiceError("FUTURE_DATE", "Dates cannot be in the future.", 400)

    return symbol, start, end


def read_closing_prices(data, symbol, trading_dates):
    """Read just the closing prices for the expected trading dates."""
    series = data.get(SERIES_KEY)
    if series is None:
        raise ServiceError("DATA_UNAVAILABLE", f"No daily prices available for {symbol}.", 503)
    if not isinstance(series, dict):
        raise ServiceError("UPSTREAM_FAILURE", f"Invalid daily price data for {symbol}.", 502)

    prices = {}
    for day in trading_dates:
        day_text = day.isoformat()
        if day_text not in series:
            continue  # Missing dates are reported when calculating returns.

        row = series[day_text]
        if not isinstance(row, dict) or "4. close" not in row:
            raise ServiceError("INVALID_PRICE", f"Missing closing price for {symbol} on {day_text}.", 422)

        try:
            price = Decimal(str(row["4. close"]))
        except (InvalidOperation, TypeError, ValueError):
            raise ServiceError("INVALID_PRICE", f"Invalid closing price for {symbol} on {day_text}.", 422)

        if not price.is_finite() or price <= 0:
            raise ServiceError("INVALID_PRICE", f"Closing price must be positive for {symbol} on {day_text}.", 422)
        prices[day] = price

    return prices


class CompletedCloses:
    """Load closes for completed exchange sessions, including the publication lag."""

    def __init__(self, client=None, calendar_name=None, now=None, availability_lag_minutes=None):
        self.client = client if client is not None else AlphaVantageClient()
        self.now = now if now is not None else lambda: datetime.now(timezone.utc)
        calendar_name = calendar_name or os.getenv("EXCHANGE_CALENDAR", "XNYS")
        if availability_lag_minutes is None:
            availability_lag_minutes = int(os.getenv("DATA_AVAILABILITY_LAG_MINUTES", "240"))
        if availability_lag_minutes < 0:
            raise ValueError("DATA_AVAILABILITY_LAG_MINUTES cannot be negative")
        self.availability_lag_minutes = availability_lag_minutes

        # Load the calendar once so requests do not need to rebuild it.
        year = self.now().year
        self.calendar = exchange_calendars.get_calendar(
            calendar_name, start="1970-01-01", end=f"{year + 3}-12-31"
        )

    def load_closes(self, symbol, start_date, end_date, minimum_sessions=2):
        now = self.now()
        if now.tzinfo is None:
            raise RuntimeError("Current time must include a time zone")

        today = now.astimezone(self.calendar.tz).date()
        symbol, start, end = validate_request(symbol, start_date, end_date, today)

        if start < self.calendar.first_session.date() or end > self.calendar.last_session.date():
            raise ServiceError("CALENDAR_UNAVAILABLE", "Dates are outside the trading calendar.", 422)

        try:
            sessions = self.calendar.sessions_in_range(start.isoformat(), end.isoformat())
        except (ValueError, OverflowError):
            raise ServiceError("CALENDAR_UNAVAILABLE", "Dates are outside the trading calendar.", 422)

        # The latest market session is only usable after its close plus a delay.
        cutoff = now.astimezone(timezone.utc) - timedelta(minutes=self.availability_lag_minutes)
        trading_dates = [
            day.date() for day in sessions
            if self.calendar.session_close(day).to_pydatetime() <= cutoff
        ]
        if len(trading_dates) < minimum_sessions:
            raise ServiceError("INSUFFICIENT_DATA", f"Not enough completed trading days for {symbol}.", 422)

        data = self.client.get_daily_data(symbol)
        if not isinstance(data, dict):
            raise ServiceError("UPSTREAM_FAILURE", f"Invalid Alpha Vantage response for {symbol}.", 502)
        check_provider_response(data, symbol)
        prices = read_closing_prices(data, symbol, trading_dates)
        return symbol, start, end, trading_dates, prices

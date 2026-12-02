"""Calendar adapter for stock services that accept a calendar per request."""

from datetime import date

import pandas_market_calendars


def trading_days(exchange: str, start: date, end: date) -> list[str]:
    calendar = pandas_market_calendars.get_calendar(exchange)
    return [day.date().isoformat() for day in calendar.valid_days(start_date=start, end_date=end)]

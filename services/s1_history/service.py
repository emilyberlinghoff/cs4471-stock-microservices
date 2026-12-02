"""Unadjusted closing prices over the requested date interval."""

import math
from datetime import datetime, timezone
from decimal import Decimal, DecimalException, ROUND_HALF_UP

from common.errors import InputValidationError, ServiceError
from common.validation import US_TICKER, iso_date


def validate_dates(symbol, start_date, end_date, today=None):
    if not isinstance(symbol, str) or not symbol.strip().isascii() or not US_TICKER.fullmatch(symbol.strip().upper()):
        raise InputValidationError("Provide a valid symbol.", "symbol")
    dates = []
    for field, value in (("start_date", start_date), ("end_date", end_date)):
        try:
            dates.append(iso_date(value))
        except (TypeError, ValueError):
            raise InputValidationError("Use a valid YYYY-MM-DD date.", field) from None
    start, end = dates
    if start > end:
        raise InputValidationError("start_date must not follow end_date.", "start_date")
    if end > (today or datetime.now(timezone.utc).date()):
        raise InputValidationError("Dates must not be in the future.", "end_date")
    return symbol.strip().upper(), start, end


def history(symbol, start_date, end_date, client, today=None):
    symbol, start, end = validate_dates(symbol, start_date, end_date, today)
    series = client.fetch_daily_series(symbol)
    if not isinstance(series, dict):
        raise ServiceError("INVALID_DATA", "Invalid price series.", 502, symbol=symbol)
    observations = []
    for day, record in series.items():
        try:
            parsed = iso_date(day)
        except (ValueError, TypeError):
            raise ServiceError("INVALID_DATA", "Invalid trading date.", 502, symbol=symbol) from None
        if not start <= parsed <= end:
            continue
        try:
            raw = record["4. close"]
            if isinstance(raw, bool):
                raise ValueError()
            price = Decimal(str(raw))
            if not price.is_finite() or price <= 0:
                raise ValueError()
            rounded = float(price.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP))
            if not math.isfinite(rounded):
                raise ValueError()
        except (KeyError, TypeError, ValueError, DecimalException):
            raise ServiceError("INVALID_DATA", f"Invalid closing price on {day}.", 502, symbol=symbol) from None
        observations.append({"date": day, "close": rounded})
    observations.sort(key=lambda item: item["date"])
    if not observations:
        raise ServiceError("UNAVAILABLE_DATA", "No trading observations in the requested interval.", 404, symbol=symbol)
    if getattr(client, "outputsize", None) == "compact" and start.isoformat() < min(series):
        raise ServiceError("INSUFFICIENT_DATA", "Compact history does not cover the requested start date.", 422, symbol=symbol)
    return {"service_id": "S1", "symbol": symbol, "requested_start_date": start.isoformat(),
            "requested_end_date": end.isoformat(), "effective_start_date": observations[0]["date"],
            "effective_end_date": observations[-1]["date"], "price_basis": "daily_close_unadjusted",
            "price_currency": "source_currency", "observations": observations}

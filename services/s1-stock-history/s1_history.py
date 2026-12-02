import math
import os
from datetime import date
from decimal import Decimal, DecimalException, ROUND_HALF_UP
from urllib.parse import urlencode

from shared.api import ServiceError, validate_dates
from shared.http import TransportError, request_json


class AlphaVantageClient:
    def __init__(self, api_key=None, outputsize=None, transport=request_json):
        self.api_key = api_key if api_key is not None else os.getenv("ALPHA_VANTAGE_API_KEY", "")
        self.outputsize = outputsize or os.getenv("ALPHA_VANTAGE_OUTPUTSIZE", "full")
        self.transport = transport

    def fetch(self, symbol):
        if not self.api_key or self.outputsize not in ("compact", "full"):
            raise ServiceError("CONFIGURATION_ERROR", "Configure Alpha Vantage access.", 503)
        query = urlencode({"function": "TIME_SERIES_DAILY", "symbol": symbol,
                           "apikey": self.api_key, "outputsize": self.outputsize})
        try:
            payload = self.transport("https://www.alphavantage.co/query?" + query, timeout=10)
        except TransportError as error:
            code = {429: "RATE_LIMITED", 504: "UPSTREAM_TIMEOUT",
                    503: "SERVICE_BUSY"}.get(error.status, "UPSTREAM_ERROR")
            status = error.status if error.status in (429, 503, 504) else 502
            raise ServiceError(code, f"Stock data request failed for {symbol}.", status, symbol=symbol) from None
        if not isinstance(payload, dict):
            raise ServiceError("UPSTREAM_ERROR", "Invalid stock data response.", 502, symbol=symbol)
        if "Note" in payload:
            raise ServiceError("RATE_LIMITED", "Alpha Vantage request limit reached.", 429, symbol=symbol)
        if "Information" in payload:
            text = str(payload["Information"]).lower()
            if "rate" in text or "limit" in text:
                raise ServiceError("RATE_LIMITED", "Alpha Vantage request limit reached.", 429, symbol=symbol)
            raise ServiceError("UPSTREAM_ERROR", "Alpha Vantage could not supply this dataset. Check API access.", 502, symbol=symbol)
        if "Error Message" in payload:
            raise ServiceError("UNKNOWN_SYMBOL", "No daily data found for this symbol.", 404, symbol=symbol)
        series = payload.get("Time Series (Daily)")
        if not isinstance(series, dict) or not series:
            raise ServiceError("UNAVAILABLE_DATA", "No daily prices available.", 404, symbol=symbol)
        return series


def history(symbol, start_date, end_date, client, today=None):
    symbol, start, end = validate_dates(symbol, start_date, end_date, today)
    series = client.fetch(symbol)
    if not isinstance(series, dict):
        raise ServiceError("INVALID_DATA", "Invalid price series.", 502, symbol=symbol)
    observations = []
    for day, record in series.items():
        try:
            parsed = date.fromisoformat(day)
            if parsed.isoformat() != day:
                raise ValueError()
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


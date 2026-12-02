"""Daily-price transport, shared provider errors, and history adapters."""

import json
import os
import threading
import time
from concurrent.futures import Future
from concurrent.futures import TimeoutError as LookupTimeout

import requests
from urllib3.exceptions import ReadTimeoutError

from common.config import http_url
from common.errors import ServiceError
from common.validation import iso_date

DEFAULT_URL = "https://www.alphavantage.co/query"
SERIES_KEY = "Time Series (Daily)"
LOOKUP_SECONDS = 11
MAX_RESPONSE_BYTES = 4_000_000
_LOOKUP_SLOTS = threading.BoundedSemaphore(16)
_PACING_LOCK = threading.Lock()
_NEXT_COMPACT_REQUEST = 0.0
COMPACT_REQUEST_INTERVAL = 1.1


def pace_compact_request(deadline, clock, symbol):
    global _NEXT_COMPACT_REQUEST

    remaining = deadline - clock()
    if not _PACING_LOCK.acquire(timeout=max(0, remaining - 0.4)):
        raise ServiceError(
            "UPSTREAM_TIMEOUT",
            f"Stock-data lookup deadline exceeded for {symbol}.",
            symbol=symbol,
        )

    try:
        delay = max(0.0, _NEXT_COMPACT_REQUEST - time.monotonic())

        if delay + 0.4 >= deadline - clock():
            raise ServiceError(
                "UPSTREAM_TIMEOUT",
                f"Stock-data lookup deadline exceeded for {symbol}.",
                symbol=symbol,
            )

        if delay:
            time.sleep(delay)

        _NEXT_COMPACT_REQUEST = (
            time.monotonic() + COMPACT_REQUEST_INTERVAL
        )
    finally:
        _PACING_LOCK.release()



def check_provider_response(data: dict, symbol: str) -> None:
    for field in ("Note", "Information", "Error Message"):
        if field not in data:
            continue
        message = str(data[field]).lower()
        rate_terms = ("rate limit", "frequency", "requests per", "calls per", "request limit", "request per second")
        if field == "Note" or any(term in message for term in rate_terms):
            raise ServiceError("UPSTREAM_RATE_LIMIT", f"Alpha Vantage request limit reached for {symbol}.", symbol=symbol)
        if field != "Note" and any(word in message for word in ("premium", "subscription", "outputsize=full")):
            raise ServiceError("HISTORY_UNAVAILABLE", f"Full price history is unavailable for {symbol}.", symbol=symbol)
        if field == "Error Message":
            raise ServiceError("UNKNOWN_SYMBOL", f"Alpha Vantage rejected symbol {symbol}.", symbol=symbol)
        if any(word in message for word in ("apikey", "api key", "demo")):
            raise ServiceError("CONFIGURATION_ERROR", "Check the Alpha Vantage API key.", symbol=symbol)
        raise ServiceError("UPSTREAM_FAILURE", f"Alpha Vantage rejected the request for {symbol}.", symbol=symbol)

    metadata = data.get("Meta Data")
    if isinstance(metadata, dict) and "2. Symbol" in metadata:
        if str(metadata["2. Symbol"]).upper() != symbol.upper():
            raise ServiceError("UPSTREAM_FAILURE", f"Alpha Vantage returned a different symbol for {symbol}.", symbol=symbol)


class AlphaVantageClient:
    """Bound daily lookups, retry transient failures once, and keep keys out of errors."""

    def __init__(self, api_key=None, outputsize=None, session=None, clock=time.monotonic):
        self.api_key = api_key if api_key is not None else os.getenv("ALPHA_VANTAGE_API_KEY", "")
        self.outputsize = (outputsize or os.getenv("ALPHA_VANTAGE_OUTPUTSIZE", "full")).lower()
        self.url = http_url(os.getenv("ALPHA_VANTAGE_URL") or DEFAULT_URL)
        self.session = session if session is not None else requests
        self.clock = clock

    def _request(self, symbol: str, deadline: float) -> dict:
        params = {"function": "TIME_SERIES_DAILY", "symbol": symbol,
                  "outputsize": self.outputsize, "apikey": self.api_key.strip()}
        for attempt in range(2):
            if self.outputsize == "compact":
                pace_compact_request(deadline, self.clock, symbol)
            remaining = deadline - self.clock()
            if remaining <= 0.4:
                raise ServiceError("UPSTREAM_TIMEOUT", f"Alpha Vantage timed out for {symbol}.", symbol=symbol)
            try:
                response = self.session.get(self.url, params=params, stream=True,
                                            timeout=(min(2, remaining), min(4, remaining)),
                                            allow_redirects=False)
                try:
                    if response.status_code == 429:
                        raise ServiceError("UPSTREAM_RATE_LIMIT", f"Alpha Vantage request limit reached for {symbol}.", symbol=symbol)
                    if response.status_code >= 500 and attempt == 0:
                        continue
                    if response.status_code != 200:
                        raise ServiceError("UPSTREAM_FAILURE", f"Alpha Vantage returned HTTP {response.status_code} for {symbol}.", symbol=symbol)
                    body = bytearray()
                    for chunk in response.iter_content(chunk_size=16_384):
                        if self.clock() >= deadline:
                            raise requests.Timeout()
                        body.extend(chunk)
                        if len(body) > MAX_RESPONSE_BYTES:
                            raise ServiceError("UPSTREAM_FAILURE", "Alpha Vantage response exceeded the size limit.", symbol=symbol)
                    try:
                        data = json.loads(body)
                    except ValueError:
                        raise ServiceError("UPSTREAM_FAILURE", f"Alpha Vantage returned invalid JSON for {symbol}.", symbol=symbol) from None
                finally:
                    response.close()
            except requests.RequestException as error:
                if attempt == 0:
                    continue
                timed_out = isinstance(error, requests.Timeout) or isinstance(error.__context__, ReadTimeoutError)
                if timed_out:
                    raise ServiceError("UPSTREAM_TIMEOUT", f"Alpha Vantage timed out for {symbol}.", symbol=symbol) from None
                raise ServiceError("UPSTREAM_FAILURE", f"Could not connect to Alpha Vantage for {symbol}.", symbol=symbol) from None

            if not isinstance(data, dict):
                raise ServiceError("UPSTREAM_FAILURE", f"Invalid Alpha Vantage response for {symbol}.", symbol=symbol)
            check_provider_response(data, symbol)
            return data

    def get_daily_data(self, symbol: str) -> dict:
        if not self.api_key.strip() or self.api_key.strip() == "your_key_here":
            raise ServiceError("CONFIGURATION_ERROR", "Alpha Vantage API key is not configured.", symbol=symbol)
        if self.outputsize not in ("compact", "full"):
            raise ServiceError("CONFIGURATION_ERROR", "ALPHA_VANTAGE_OUTPUTSIZE must be compact or full.", symbol=symbol)
        if not _LOOKUP_SLOTS.acquire(blocking=False):
            raise ServiceError("SERVICE_BUSY", "Too many simultaneous stock-data lookups. Try again shortly.")
        result = Future()
        deadline = self.clock() + LOOKUP_SECONDS

        def load():
            try:
                result.set_result(self._request(symbol, deadline))
            except Exception as error:
                result.set_exception(error)
            finally:
                _LOOKUP_SLOTS.release()

        try:
            threading.Thread(target=load, name="alpha-vantage", daemon=True).start()
        except RuntimeError:
            _LOOKUP_SLOTS.release()
            raise ServiceError("SERVICE_BUSY", "Could not start a stock-data lookup. Try again shortly.") from None
        try:
            return result.result(timeout=LOOKUP_SECONDS)
        except LookupTimeout:
            raise ServiceError("UPSTREAM_TIMEOUT", f"Alpha Vantage timed out for {symbol}.", symbol=symbol) from None

    def fetch_daily_series(self, symbol: str) -> dict:
        series = self.get_daily_data(symbol).get(SERIES_KEY)
        if not isinstance(series, dict) or not series:
            raise ServiceError("UNAVAILABLE_DATA", f"No daily closing prices available for {symbol}.", symbol=symbol)
        return series

    def fetch_daily_closes(self, symbol: str) -> dict[str, object]:
        closes = {}
        for day, observation in self.fetch_daily_series(symbol).items():
            try:
                iso_date(day)
            except (TypeError, ValueError):
                raise ServiceError("UPSTREAM_FAILURE", f"Invalid daily observation date for {symbol}.", symbol=symbol) from None
            closes[day] = observation.get("4. close") if isinstance(observation, dict) else None
        return closes

"""In-memory histories and assertions shared by stock service tests."""

from datetime import datetime, timezone

from common.alpha_vantage import SERIES_KEY

NOW = datetime(2026, 1, 1, 23, tzinfo=timezone.utc)
DATES = {"start_date": "2025-01-06", "end_date": "2025-01-08"}
PRICES = {"2025-01-06": "100", "2025-01-07": "110", "2025-01-08": "99"}


class MemoryHistory:
    def __init__(self, closes, *, outputsize="full"):
        self.closes = closes
        self.outputsize = outputsize
        self.calls = []

    def fetch_daily_closes(self, symbol):
        self.calls.append(symbol)
        return self.closes[symbol]

    def fetch_daily_series(self, symbol):
        return {day: {"4. close": price} for day, price in self.fetch_daily_closes(symbol).items()}

    def get_daily_data(self, symbol):
        return {SERIES_KEY: self.fetch_daily_series(symbol)}


def assert_error(response, status, code, **details):
    assert response.status_code == status, response.get_data(as_text=True)
    assert response.is_json
    assert set(response.json) == {"error"}
    error = response.json["error"]
    assert error["code"] == code
    assert error["message"]
    for key, value in details.items():
        assert error[key] == value

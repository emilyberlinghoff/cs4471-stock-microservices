from datetime import date

import pytest

from common.errors import ServiceError
from services.s4_moving_averages.app import create_app
from services.s4_moving_averages.calculation import calculate_moving_averages
from services.s4_moving_averages.service import trading_sessions
from tests.stock_fixtures import MemoryHistory, assert_error

PATH = "/api/v1/moving-averages"


@pytest.fixture
def price_history():
    days = trading_sessions(date(2025, 1, 6), date(2025, 1, 8), "NYSE", "IBM")
    assert len(days) == 52
    return days, {day: str(index) for index, day in enumerate(days, 1)}


def test_http_retains_49_warmup_sessions_and_filters_requested_dates(price_history):
    days, prices = price_history
    client = create_app(stock_client=MemoryHistory({"IBM": prices})).test_client()
    result = client.post("/moving-averages", json={"symbol": "ibm", "exchange": "NYSE",
                                                  "start_date": "2025-01-06", "end_date": "2025-01-07"})
    assert result.status_code == 200
    # Means of the arithmetic progressions 31..50 and 1..50, then shift one day.
    assert result.json == {
        "service_id": "S4", "symbol": "IBM", "start_date": "2025-01-06", "end_date": "2025-01-07",
        "price_basis": "unadjusted_daily_close", "source": "Alpha Vantage", "exchange_calendar": "NYSE",
        "moving_averages": [
            {"date": days[49], "sma_20": 40.5, "sma_50": 25.5, "sma_20_reason": None, "sma_50_reason": None},
            {"date": days[50], "sma_20": 41.5, "sma_50": 26.5, "sma_20_reason": None, "sma_50_reason": None},
        ],
    }


@pytest.mark.parametrize("bad_price", [None, "0", "NaN"])
def test_a_gap_breaks_only_affected_windows_until_it_rolls_out(price_history, bad_price):
    days, prices = price_history
    if bad_price is None:
        del prices[days[30]]
    else:
        prices[days[30]] = bad_price
    result = calculate_moving_averages("IBM", days[49], days[51], prices, trading_dates=reversed(days))
    rows = result["moving_averages"]
    assert [row["date"] for row in rows] == days[49:]
    assert [row["sma_20"] for row in rows] == [None, 41.5, 42.5]
    assert rows[0]["sma_20_reason"]["code"] == "INSUFFICIENT_DATA"
    assert all(row["sma_50"] is None and row["sma_50_reason"]["code"] == "INSUFFICIENT_DATA" for row in rows)


def test_exact_window_boundaries_and_rounding(price_history):
    days, _ = price_history
    # 19 at 1.00004 and one at 1.00054 average 1.000065, rounding to 1.0001.
    prices = dict.fromkeys(days[:20], "1.00004")
    prices[days[19]] = "1.00054"
    with pytest.raises(ServiceError) as error:
        calculate_moving_averages("IBM", days[18], days[18], prices, trading_dates=days[:19])
    assert error.value.code == "INSUFFICIENT_DATA"
    result = calculate_moving_averages("IBM", days[19], days[19], prices, trading_dates=days[:20])
    [row] = result["moving_averages"]
    assert row["sma_20"] == 1.0001
    assert row["sma_50"] is None
    assert row["sma_50_reason"]["code"] == "INSUFFICIENT_DATA"


def test_calendar_omits_thanksgiving_and_weekend():
    days = trading_sessions(date(2024, 11, 27), date(2024, 12, 2), "NYSE", "IBM")
    client = create_app(stock_client=MemoryHistory({"IBM": dict.fromkeys(days, "100")})).test_client()
    response = client.get(PATH, query_string={"symbol": "IBM", "start_date": "2024-11-27",
                                               "end_date": "2024-12-02"})
    assert response.status_code == 200
    rows = response.json["moving_averages"]
    assert [row["date"] for row in rows] == ["2024-11-27", "2024-11-29", "2024-12-02"]
    assert all(row["sma_20"] == row["sma_50"] == 100 for row in rows)


def test_compact_cannot_drop_required_warmup(price_history):
    days, prices = price_history
    del prices[days[0]]
    provider = MemoryHistory({"IBM": prices}, outputsize="compact")
    client = create_app(stock_client=provider).test_client()
    assert_error(client.get(PATH, query_string={"symbol": "IBM", "start_date": days[49], "end_date": days[51]}),
                 422, "INSUFFICIENT_DATA", symbol="IBM")


def test_unsupported_exchange_is_rejected_before_provider_call():
    provider = MemoryHistory({})
    client = create_app(stock_client=provider).test_client()
    assert_error(client.get(PATH, query_string={"symbol": "IBM", "start_date": "2025-01-06",
                                               "end_date": "2025-01-08", "exchange": "Invalid-Exchange"}),
                 400, "INVALID_INPUT", field="exchange", symbol="IBM")
    assert not provider.calls

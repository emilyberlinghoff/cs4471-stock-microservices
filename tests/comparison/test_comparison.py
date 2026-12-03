import pytest

from services.s5_comparison.app import create_app
from services.s5_comparison.calculation import compare_stocks
from tests.stock_fixtures import DATES, PRICES, MemoryHistory, assert_error

PATH = "/api/v1/comparison"


def test_exact_ties_and_changes_that_round_to_the_same_percentage():
    start, end = "2025-01-06", "2025-01-07"
    end_prices = {"IBM": "120.00001", "MSFT": "120.00002", "ORCL": "120.00001", "AAPL": "80", "AMD": "100"}
    prices = {symbol: {start: "100", end: price} for symbol, price in end_prices.items()}
    result = compare_stocks(end_prices, start, end, prices, trading_dates=dict.fromkeys(prices, [end, start]))
    assert result == {
        "service_id": "S5", "start_date": start, "end_date": end, "effective_start_date": start,
        "effective_end_date": end, "price_basis": "unadjusted_daily_close",
        "ranking": [{"symbol": symbol, "percentage_change": change}
                    for symbol, change in [("MSFT", 20), ("IBM", 20), ("ORCL", 20), ("AMD", 0), ("AAPL", -20)]],
    }


@pytest.mark.parametrize("count", [2, 3, 4, 5])
def test_api_supports_each_documented_symbol_count(count):
    symbols = ["IBM", "MSFT", "ORCL", "AAPL", "AMD"][:count]
    provider = MemoryHistory({symbol: PRICES for symbol in symbols})
    client = create_app(stock_client=provider).test_client()
    response = client.get(PATH, query_string={"symbols": ",".join(symbols), **DATES})
    assert response.status_code == 200
    assert response.json["ranking"] == [{"symbol": symbol, "percentage_change": -1} for symbol in sorted(symbols)]
    assert sorted(provider.calls) == sorted(symbols)


def test_mixed_exchanges_use_common_endpoints_and_keep_requested_range():
    # TSX is closed on July 1 and NYSE on July 4. July 2 and 3 are common.
    price_history = {
        "IBM": {"2025-07-01": "5", "2025-07-02": "100", "2025-07-03": "110"},
        "SHOP.TRT": {"2025-07-02": "200", "2025-07-03": "150", "2025-07-04": "500"},
    }
    client = create_app(stock_client=MemoryHistory(price_history)).test_client()
    inputs = {"symbols": ["IBM", "SHOP.TRT"], "start_date": "2025-07-01",
              "end_date": "2025-07-04", "exchanges": {"shop.trt": "TSX"}}
    response = client.post("/comparison", json=inputs)
    assert response.status_code == 200
    assert response.json == {
        "service_id": "S5", "source": "Alpha Vantage", "price_basis": "unadjusted_daily_close",
        "start_date": "2025-07-01", "end_date": "2025-07-04",
        "effective_start_date": "2025-07-02", "effective_end_date": "2025-07-03",
        "exchange_calendars": {"IBM": "NYSE", "SHOP.TRT": "TSX"},
        "ranking": [{"symbol": "IBM", "percentage_change": 10}, {"symbol": "SHOP.TRT", "percentage_change": -25}],
    }
    assert_error(client.post(PATH, json=dict(inputs, end_date="2025-07-02")), 422, "INSUFFICIENT_DATA")


@pytest.mark.parametrize("bad_price,status,code", [(None, 422, "INSUFFICIENT_DATA"), ("0", 502, "INVALID_DATA")])
def test_missing_or_invalid_symbol_history_prevents_any_ranking(bad_price, status, code):
    prices = dict(PRICES)
    if bad_price is None:
        del prices["2025-01-07"]
    else:
        prices["2025-01-07"] = bad_price
    client = create_app(stock_client=MemoryHistory({"IBM": PRICES, "MSFT": prices})).test_client()
    assert_error(client.get(PATH, query_string={"symbols": "IBM,MSFT", **DATES}), status, code, symbol="MSFT")


@pytest.mark.parametrize("inputs,field", [
    ({"symbols": ["IBM", " ibm "]}, "symbols"),
    ({"symbols": ["IBM"]}, "symbols"),
    ({"symbols": ["A", "B", "C", "D", "E", "F"]}, "symbols"),
    ({"symbols": "IBM,MSFT"}, "symbols"),
    ({"exchanges": {"ORCL": "NYSE"}}, "exchanges"),
])
def test_rejects_invalid_count_type_duplicates_and_exchange_overrides(inputs, field):
    provider = MemoryHistory({})
    client = create_app(stock_client=provider).test_client()
    assert_error(client.post(PATH, json={"symbols": ["IBM", "MSFT"], **DATES, **inputs}),
                 400, "INVALID_INPUT", field=field)
    assert not provider.calls

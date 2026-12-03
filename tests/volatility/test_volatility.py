from datetime import datetime, timezone

import pytest

from common.completed_closes import CompletedCloses
from services.s3_volatility.app import create_app
from services.s3_volatility.service import volatility
from tests.stock_fixtures import DATES, NOW, PRICES, MemoryHistory, assert_error

PATH = "/api/v1/volatility"


def service_for(prices, now=NOW):
    return CompletedCloses(MemoryHistory({"IBM": prices}), calendar_name="XNYS",
                           now=lambda: now, availability_lag_minutes=240)


def test_sample_volatility_and_annualization_use_unrounded_returns():
    # +10% and -10% have sample variance 0.02. Annual variance is 252 * 0.02.
    result = volatility(service_for(dict(reversed(list(PRICES.items())))), {"symbol": "ibm", **DATES})
    assert result == {
        "service_id": "S3", "symbol": "IBM", "ticker": "IBM", "data_points": 3,
        "requested_start_date": "2025-01-06", "requested_end_date": "2025-01-08",
        "effective_start_date": "2025-01-06", "effective_end_date": "2025-01-08",
        "number_of_returns": 2, "price_basis": "raw_close",
        "daily_volatility_percent": 14.1421, "annualized_volatility_percent": 224.4994,
        "daily_volatility": pytest.approx(0.1414213562373095),
        "annualized_volatility": pytest.approx(2.244994432064365),
    }


def test_constant_closes_across_holiday_and_weekend_are_valid_zero():
    prices = {"2024-11-27": "100", "2024-11-29": "100", "2024-12-02": "100"}
    client = create_app(service_for(prices)).test_client()
    response = client.post("/volatility", json={"ticker": "IBM", "start_date": "2024-11-27",
                                                "end_date": "2024-12-02"})
    assert response.status_code == 200
    assert response.json["daily_volatility_percent"] == response.json["annualized_volatility_percent"] == 0
    assert response.json["number_of_returns"] == 2


def test_incomplete_current_session_is_excluded():
    now = datetime(2025, 1, 9, 20, tzinfo=timezone.utc)
    client = create_app(service_for(PRICES, now)).test_client()
    response = client.get(PATH, query_string={"symbol": "IBM", **dict(DATES, end_date="2025-01-09")})
    assert response.status_code == 200
    assert response.json["requested_end_date"] == "2025-01-09"
    assert response.json["effective_end_date"] == "2025-01-08"


def test_fewer_than_three_sessions_does_not_fetch():
    service = service_for(PRICES)
    client = create_app(service).test_client()
    assert_error(client.get(PATH, query_string={"symbol": "IBM", **dict(DATES, end_date="2025-01-07")}),
                 422, "INSUFFICIENT_DATA")
    assert not service.client.calls


@pytest.mark.parametrize("bad_price,code", [(None, "INCOMPLETE_DATA"), ("Infinity", "INVALID_PRICE"), ("-1", "INVALID_PRICE")])
def test_missing_or_invalid_prices_prevent_volatility(bad_price, code):
    prices = dict(PRICES)
    if bad_price is None:
        del prices["2025-01-07"]
    else:
        prices["2025-01-07"] = bad_price
    client = create_app(service_for(prices)).test_client()
    assert_error(client.get(PATH, query_string={"symbol": "IBM", **DATES}), 422, code)

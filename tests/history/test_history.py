from datetime import date

import pytest

from common.errors import ServiceError
from services.s1_history.app import create_app
from services.s1_history.service import history
from tests.stock_fixtures import DATES, PRICES, MemoryHistory, assert_error

PATH = "/api/v1/stock-history"


def test_history_filters_inclusively_and_rounds_only_for_output():
    prices = {"2025-01-08": "99.06255", "2025-01-09": "1", "2025-01-06": "100.12344",
              "2025-01-03": "1"}
    provider = MemoryHistory({"IBM": prices})
    result = history(" ibm ", **DATES, client=provider, today=date(2025, 1, 9))
    assert result == {
        "service_id": "S1", "symbol": "IBM", "requested_start_date": "2025-01-06",
        "requested_end_date": "2025-01-08", "effective_start_date": "2025-01-06",
        "effective_end_date": "2025-01-08", "price_basis": "daily_close_unadjusted",
        "price_currency": "source_currency", "observations": [
            {"date": "2025-01-06", "close": 100.1234},
            {"date": "2025-01-08", "close": 99.0626},
        ],
    }
    assert provider.calls == ["IBM"]


def test_weekends_and_exchange_holidays_do_not_create_observations():
    provider = MemoryHistory({"IBM": {"2024-11-27": "101", "2024-11-29": "102", "2024-12-02": "103"}})
    client = create_app(provider).test_client()
    response = client.post(PATH, json={"symbol": "IBM", "start_date": "2024-11-27", "end_date": "2024-12-02"})
    assert response.status_code == 200
    assert [item["date"] for item in response.json["observations"]] == ["2024-11-27", "2024-11-29", "2024-12-02"]
    assert_error(client.get(PATH, query_string={"symbol": "IBM", "start_date": "2024-11-28",
                                               "end_date": "2024-11-28"}), 404, "UNAVAILABLE_DATA", symbol="IBM")


@pytest.mark.parametrize("bad_price", ["0", "-1", "NaN", True, None])
def test_invalid_close_returns_error_without_substitute(bad_price):
    client = create_app(MemoryHistory({"IBM": dict(PRICES, **{"2025-01-07": bad_price})})).test_client()
    assert_error(client.get(PATH, query_string={"symbol": "IBM", **DATES}), 502, "INVALID_DATA", symbol="IBM")


def test_compact_history_does_not_claim_coverage_before_earliest_close():
    provider = MemoryHistory({"IBM": PRICES}, outputsize="compact")
    client = create_app(provider).test_client()
    query = {"symbol": "IBM", **DATES}
    assert client.get(PATH, query_string=query).status_code == 200
    assert_error(client.get(PATH, query_string=dict(query, start_date="2025-01-03")),
                 422, "INSUFFICIENT_DATA", symbol="IBM")


def test_invalid_provider_observation_date():
    provider = MemoryHistory({"IBM": {"2025-02-30": "42", **PRICES}})
    with pytest.raises(ServiceError) as error:
        history("IBM", **DATES, client=provider)
    assert error.value.code == "INVALID_DATA"

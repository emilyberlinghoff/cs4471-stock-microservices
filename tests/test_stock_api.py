"""Exercise the real calculation routes with a scripted provider transport."""

import pytest

from common.alpha_vantage import AlphaVantageClient
from common.completed_closes import CompletedCloses
from services.s1_history.app import create_app as history_app
from services.s2_returns.app import create_app as returns_app
from services.s2_returns.service import StockReturnsService
from services.s3_volatility.app import create_app as volatility_app
from services.s4_moving_averages.app import create_app as averages_app
from services.s5_comparison.app import create_app as comparison_app
from tests.market_fixture import histories_for_test
from tests.provider_fixture import Reply, ScriptedTransport, provider_payload
from tests.stock_fixtures import NOW, assert_error

APPS = {
    "S1": history_app,
    "S2": lambda provider: returns_app(StockReturnsService(provider, calendar_name="XNYS", now=lambda: NOW)),
    "S3": lambda provider: volatility_app(CompletedCloses(provider, calendar_name="XNYS", now=lambda: NOW)),
    "S4": lambda provider: averages_app(stock_client=provider),
    "S5": lambda provider: comparison_app(stock_client=provider),
}


def inputs_for(service_id):
    return {"start_date": "2025-01-06", "end_date": "2025-01-08",
            **({"symbols": ["IBM", "MSFT"]} if service_id == "S5" else {"symbol": "IBM"})}


def open_route(service_id, transport):
    provider = AlphaVantageClient(api_key="fixture-only", session=transport, outputsize="full")
    app = APPS[service_id](provider)
    endpoint = app.extensions["stock_service"]["metadata"]["api_url"].split("/api/", 1)[1]
    return app.test_client(), "/api/" + endpoint


@pytest.mark.parametrize("service_id", APPS)
def test_stock_api_rejects_invalid_inputs_without_provider_access(service_id):
    transport = ScriptedTransport()
    client, path = open_route(service_id, transport)
    valid = inputs_for(service_id)
    missing = {key: value for key, value in valid.items() if key != "start_date"}
    for date_case in (missing, dict(valid, start_date="2025/01/06"), dict(valid, end_date="2025-02-30"),
                      dict(valid, start_date="2025-01-09"), dict(valid, end_date="2999-01-01")):
        response = client.post(path, json=date_case)
        assert response.status_code == 400 and response.json["error"]["message"]
    symbol = {"symbols": ["IBM", "ß"]} if service_id == "S5" else {"symbol": "ß"}
    code = "INVALID_SYMBOL" if service_id in ("S2", "S3") else "INVALID_INPUT"
    detail = {"symbol": "ß"} if service_id == "S5" else {}
    assert_error(client.post(path, json={**valid, **symbol}), 400, code, **detail)
    assert_error(client.post(path, data="{}"), 415, "UNSUPPORTED_MEDIA_TYPE")
    assert_error(client.get(path + "?start_date=2025-01-06&start_date=2025-01-07"), 400, "INVALID_INPUT")
    assert not transport.calls


@pytest.fixture(scope="module")
def prices():
    return histories_for_test()


@pytest.mark.parametrize("service_id", APPS)
def test_api_provider_errors_identify_lookup_and_service_recovers(service_id, prices):
    symbol = "MSFT" if service_id == "S5" else "IBM"

    def good(ticker):
        return Reply(provider_payload(ticker, {day: row["4. close"] for day, row in prices[ticker].items()}))

    affected = ScriptedTransport(Reply({"Error Message": "Unknown ticker"}), Reply({}),
                                 Reply({}, 429), Reply(status=503), Reply(status=503), good(symbol))

    class Transport:
        def get(self, url, *, params, **options):
            return affected.get(url, params=params, **options) if params["symbol"] == symbol else good("IBM")

    client, path = open_route(service_id, Transport())
    unavailable = (503, "DATA_UNAVAILABLE") if service_id in ("S2", "S3") else (404, "UNAVAILABLE_DATA")
    for status, code in [(404, "UNKNOWN_SYMBOL"), unavailable, (429, "UPSTREAM_RATE_LIMIT"), (502, "UPSTREAM_FAILURE")]:
        response = client.post(path, json=inputs_for(service_id))
        details = {} if code == "DATA_UNAVAILABLE" else {"symbol": symbol}
        assert_error(response, status, code, **details)
        assert symbol in response.json["error"]["message"]
    assert client.get("/health").json == {"status": "ok", "service_id": service_id}
    result = client.post(path, json=inputs_for(service_id))
    assert result.status_code == 200
    assert result.json["service_id"] == service_id
    assert len(affected.calls) == 6

from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
import requests

from common import alpha_vantage as upstream
from common.errors import ServiceError
from tests.provider_fixture import Reply, ScriptedTransport, provider_payload
from tests.stock_fixtures import PRICES


class Clock:
    def __init__(self):
        self.value = 10.0
        self.sleeps = []

    def monotonic(self):
        return self.value

    def sleep(self, duration):
        self.sleeps.append(duration)
        self.value += duration


@pytest.fixture
def clock(monkeypatch):
    clock = Clock()
    monkeypatch.setattr(upstream, "time", clock)
    monkeypatch.setattr(upstream, "_NEXT_COMPACT_REQUEST", 0.0)
    return clock


def make_client(session, clock, outputsize="full"):
    return upstream.AlphaVantageClient(api_key=" fixture-key ", session=session,
                                       outputsize=outputsize, clock=clock.monotonic)


@pytest.mark.parametrize("outputsize", ["compact", "full"])
def test_request_parameters_and_pacing(monkeypatch, clock, outputsize):
    monkeypatch.setenv("ALPHA_VANTAGE_API_KEY", " fixture-key ")
    monkeypatch.setenv("ALPHA_VANTAGE_OUTPUTSIZE", outputsize)
    monkeypatch.setenv("ALPHA_VANTAGE_URL", "http://127.0.0.1:9876/query")
    replies = [Reply(provider_payload("IBM", PRICES)) for _ in range(2)]
    session = ScriptedTransport(*replies)
    client = upstream.AlphaVantageClient(session=session, clock=clock.monotonic)
    assert client.fetch_daily_closes("IBM") == client.fetch_daily_closes("IBM") == PRICES
    for url, options in session.calls:
        assert url == "http://127.0.0.1:9876/query"
        assert options == {"params": {"function": "TIME_SERIES_DAILY", "symbol": "IBM", "outputsize": outputsize,
                                      "apikey": "fixture-key"}, "stream": True, "timeout": (2, 4),
                           "allow_redirects": False}
    assert clock.sleeps == pytest.approx([upstream.COMPACT_REQUEST_INTERVAL] if outputsize == "compact" else [])
    assert all(reply.closed for reply in replies)


def test_concurrent_compact_lookups_pace_request_starts_across_client_instances(clock):
    entered, second_started = Event(), Event()
    starts = {}

    class Transport:
        def get(self, url, *, params, **options):
            symbol = params["symbol"]
            starts[symbol] = clock.monotonic()
            if symbol == "IBM":
                entered.set()
                assert second_started.wait(3)
            else:
                second_started.set()
            return Reply(provider_payload(symbol, PRICES))

    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(make_client(Transport(), clock, "compact").fetch_daily_closes, "IBM")
        assert entered.wait(3)
        second = pool.submit(make_client(Transport(), clock, "compact").fetch_daily_closes, "MSFT")
        assert first.result() == second.result() == PRICES
    assert starts["MSFT"] - starts["IBM"] == pytest.approx(upstream.COMPACT_REQUEST_INTERVAL)


@pytest.mark.parametrize("reply,method,code", [
    (Reply({"Information": "Our standard API rate limit is 25 requests per day. "
                           "Please subscribe to a premium plan to remove daily limits."}),
     "get_daily_data", "UPSTREAM_RATE_LIMIT"),
    (Reply({"Note": "API quota exceeded"}), "get_daily_data", "UPSTREAM_RATE_LIMIT"),
    (Reply({}, 429), "get_daily_data", "UPSTREAM_RATE_LIMIT"),
    (Reply({"Information": "The outputsize=full parameter is a premium subscription feature."}),
     "get_daily_data", "HISTORY_UNAVAILABLE"),
    (Reply({"Error Message": "Invalid API call. Please retry."}), "get_daily_data", "UNKNOWN_SYMBOL"),
    (Reply({"Information": "The demo API key is for demonstration only."}), "get_daily_data", "CONFIGURATION_ERROR"),
    (Reply({"Information": "Service temporarily unavailable."}), "get_daily_data", "UPSTREAM_FAILURE"),
    (Reply(provider_payload("MSFT", PRICES)), "get_daily_data", "UPSTREAM_FAILURE"),
    (Reply(body=b"<html>not JSON</html>"), "get_daily_data", "UPSTREAM_FAILURE"),
    (Reply([]), "get_daily_data", "UPSTREAM_FAILURE"),
    (Reply({upstream.SERIES_KEY: []}), "fetch_daily_series", "UNAVAILABLE_DATA"),
    (Reply(provider_payload("IBM", {"2025-02-30": "100"})), "fetch_daily_closes", "UPSTREAM_FAILURE"),
])
def test_classifies_provider_rejections_and_invalid_payloads_without_retry(clock, reply, method, code):
    transport = ScriptedTransport(reply)
    client = make_client(transport, clock)
    with pytest.raises(ServiceError) as error:
        getattr(client, method)("IBM")
    assert (error.value.code, error.value.details.get("symbol")) == (code, "IBM")
    assert "fixture-key" not in error.value.message
    assert len(transport.calls) == 1 and reply.closed


@pytest.mark.parametrize("key,mode", [(" ", "full"), ("your_key_here", "compact"), ("fixture-key", "invalid")])
def test_invalid_configuration_is_rejected_before_sending(clock, key, mode):
    session = ScriptedTransport()
    client = upstream.AlphaVantageClient(api_key=key, outputsize=mode, session=session, clock=clock.monotonic)
    with pytest.raises(ServiceError) as error:
        client.get_daily_data("IBM")
    assert error.value.code == "CONFIGURATION_ERROR"
    assert not session.calls


@pytest.mark.parametrize("failure,code", [
    (requests.Timeout, "UPSTREAM_TIMEOUT"),
    (requests.ConnectionError, "UPSTREAM_FAILURE"),
    (lambda: Reply(status=503), "UPSTREAM_FAILURE"),
])
def test_exactly_one_retry_then_next_lookup_recovers(clock, failure, code):
    session = ScriptedTransport(failure(), failure(), Reply(provider_payload("IBM", PRICES)))
    client = make_client(session, clock, "compact")
    with pytest.raises(ServiceError) as error:
        client.fetch_daily_closes("IBM")
    assert error.value.code == code
    assert len(session.calls) == 2
    assert client.fetch_daily_closes("IBM") == PRICES
    assert len(session.calls) == 3
    assert clock.sleeps == pytest.approx([upstream.COMPACT_REQUEST_INTERVAL] * 2)


def test_pacing_will_not_send_after_lookup_deadline(monkeypatch, clock):
    monkeypatch.setattr(upstream, "_NEXT_COMPACT_REQUEST", clock.value + upstream.LOOKUP_SECONDS)
    session = ScriptedTransport()
    with pytest.raises(ServiceError) as error:
        make_client(session, clock, "compact").get_daily_data("IBM")
    assert error.value.code == "UPSTREAM_TIMEOUT"
    assert not session.calls and not clock.sleeps

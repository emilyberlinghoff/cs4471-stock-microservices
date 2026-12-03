"""Run independent localhost application processes against a simulated provider."""

import os
import socket
import statistics
import subprocess
import sys
import threading
import time
from contextlib import ExitStack, contextmanager
from http.server import ThreadingHTTPServer
from pathlib import Path

import requests

from tests.market_fixture import histories_for_test, provider_handler, reference_return_percent

ROOT = Path(__file__).resolve().parents[1]
SERVICES = {
    "S1": "services.s1_history.app",
    "S2": "services.s2_returns.app",
    "S3": "services.s3_volatility.app",
    "S4": "services.s4_moving_averages.app",
    "S5": "services.s5_comparison.app",
}
DIRECTORY = {"primary": "registry.app", "backup": "registry.app", "consumer": "consumer.app"}
ANNUAL_RANGE = {"start_date": "2025-01-01", "end_date": "2025-12-31"}


def free_port():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


def until(condition, label, timeout=45):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            if condition():
                return
        except requests.ConnectionError:
            pass
        time.sleep(0.3)
    raise AssertionError(label)


def stop(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=10)


def inputs_for(service_id, dates=ANNUAL_RANGE, symbols=("IBM", "MSFT")):
    return {**dates, **({"symbols": ",".join(symbols)} if service_id == "S5" else {"symbol": symbols[0]})}


def assert_fixture_calculation(result, name, histories, params):
    start, end = params["start_date"], params["end_date"]
    symbols = params["symbols"].split(",") if name == "S5" else [params["symbol"]]
    series = histories[symbols[0]]
    days = [day for day in sorted(series) if start <= day <= end]
    prices = [int(series[day]["4. close"]) for day in days]
    assert result["service_id"] == name
    if name == "S1":
        assert result["observations"] == [{"date": day, "close": price} for day, price in zip(days, prices)]
    elif name in ("S2", "S3"):
        changes = [100 * (current - prior) / prior for prior, current in zip(prices, prices[1:])]
        assert result["number_of_returns"] == len(changes)
        if name == "S2":
            assert result["returns"] == [
                {"date": day, "return_percent": reference_return_percent(prior, current)}
                for day, prior, current in zip(days[1:], prices, prices[1:])
            ]
        else:
            daily_volatility = statistics.stdev(changes)
            assert result["daily_volatility_percent"] == round(daily_volatility, 4)
            assert result["annualized_volatility_percent"] == round(daily_volatility * 252 ** 0.5, 4)
    elif name == "S4":
        all_days = sorted(series)
        all_prices = [int(series[day]["4. close"]) for day in all_days]
        actual = result["moving_averages"]
        assert [row["date"] for row in actual] == days
        for index, row in enumerate(actual, start=all_days.index(days[0])):
            assert row["sma_20"] == statistics.mean(all_prices[index - 19:index + 1])
            assert row["sma_50"] == statistics.mean(all_prices[index - 49:index + 1])
    else:
        assert (result["effective_start_date"], result["effective_end_date"]) == (days[0], days[-1])
        reference = []
        for symbol in symbols:
            first = int(histories[symbol][days[0]]["4. close"])
            last = int(histories[symbol][days[-1]]["4. close"])
            reference.append((symbol, 100 * (last - first) / first))
        assert result["ranking"] == [{"symbol": symbol, "percentage_change": round(change, 4)}
                                     for symbol, change in sorted(reference, key=lambda item: (-item[1], item[0]))]


@contextmanager
def running_system(*, outputsize="full", directory=True):
    histories = histories_for_test()
    handler = provider_handler(histories)
    with ExitStack() as stack:
        provider = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        stack.callback(provider.server_close)
        threading.Thread(target=provider.serve_forever, daemon=True).start()
        stack.callback(provider.shutdown)
        sources = {**DIRECTORY, **SERVICES} if directory else SERVICES
        ports = {}
        for name in sources:
            port = free_port()
            while port in ports.values():
                port = free_port()
            ports[name] = port
        bases = {key: f"http://127.0.0.1:{port}" for key, port in ports.items()}

        def launch(name):
            env = dict(os.environ, PORT=str(ports[name]), BIND_HOST="127.0.0.1", SERVICE_PUBLIC_URL=bases[name],
                       REGISTRY_URLS=f'{bases["primary"]},{bases["backup"]}' if directory else "",
                       CONSUMER_PUBLIC_URL=bases.get("consumer", "http://127.0.0.1:8080"),
                       EXCHANGE_CALENDAR="XNYS", DATA_AVAILABILITY_LAG_MINUTES="240",
                       ALPHA_VANTAGE_API_KEY="fixture-only", ALPHA_VANTAGE_OUTPUTSIZE=outputsize,
                       ALPHA_VANTAGE_URL=f"http://127.0.0.1:{provider.server_port}/query",
                       NO_PROXY="127.0.0.1,localhost")
            process = subprocess.Popen([sys.executable, "-m", sources[name]], env=env, cwd=ROOT,
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            stack.callback(stop, process)
            return process

        processes = {name: launch(name) for name in sources}
        for name, base in bases.items():
            until(lambda: requests.get(base + "/health", timeout=2).ok, f"{name} did not start")
        yield bases, processes, launch, handler, histories

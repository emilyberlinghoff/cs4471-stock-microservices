import os
import socket
import statistics
import subprocess
import sys
import threading
import time
from contextlib import ExitStack
from html.parser import HTMLParser
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urljoin

import requests

from tests.market_fixture import histories_for_test, provider_handler


ROOT = Path(__file__).resolve().parents[1]
SERVICES = {
    "S1": "services.s1_history.app",
    "S2": "services.s2_returns.app",
    "S3": "services.s3_volatility.app",
    "S4": "services.s4_moving_averages.app",
    "S5": "services.s5_comparison.app",
}
LEGACY_ENDPOINTS = {"S3": "/volatility", "S4": "/moving-averages", "S5": "/comparison"}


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


class FormParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.actions = []
        self.links = []

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == "form":
            self.actions.append(values.get("action"))
        elif tag == "a":
            self.links.append(values.get("href"))


def stop(process):
    if process.poll() is None:
        process.terminate()
        process.wait(timeout=10)


def test_system_over_http():
    histories = histories_for_test()
    provider_class = provider_handler(histories)

    with ExitStack() as stack:
        provider = ThreadingHTTPServer(("127.0.0.1", 0), provider_class)
        stack.callback(provider.server_close)
        threading.Thread(target=provider.serve_forever, daemon=True).start()
        stack.callback(provider.shutdown)
        ports = {}
        for name in ["primary", "backup", "consumer", *SERVICES]:
            port = free_port()
            while port in ports.values():
                port = free_port()
            ports[name] = port
        bases = {key: f"http://127.0.0.1:{port}" for key, port in ports.items()}

        def launch(name, source):
            env = dict(os.environ, PORT=str(ports[name]), BIND_HOST="127.0.0.1", SERVICE_PUBLIC_URL=bases[name],
                       REGISTRY_URLS=bases["primary"] + "," + bases["backup"],
                       CONSUMER_PUBLIC_URL=bases["consumer"], EXCHANGE_CALENDAR="XNYS",
                       DATA_AVAILABILITY_LAG_MINUTES="240",
                       ALPHA_VANTAGE_API_KEY="fixture-only", ALPHA_VANTAGE_OUTPUTSIZE="full",
                       ALPHA_VANTAGE_URL=f"http://127.0.0.1:{provider.server_port}/query")
            process = subprocess.Popen([sys.executable, "-m", source], env=env, cwd=ROOT,
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            stack.callback(stop, process)
            return process

        master = launch("primary", "registry.app")
        launch("backup", "registry.app")
        launch("consumer", "consumer.app")
        processes = {name: launch(name, source) for name, source in SERVICES.items()}

        def get(url, *, follow=True, **params):
            return requests.get(url, params=params, timeout=15, allow_redirects=follow)

        def listed(base):
            response = get(base + "/services")
            return set(response.json()) if response.ok else set()

        until(lambda: all(listed(bases[key]) == set(SERVICES) for key in ["primary", "backup"]),
              "five services did not register with both registries")
        directory = bases["consumer"]
        for base in bases.values():
            until(lambda: get(base + "/health").ok, f"{base} did not start")
        all_results = get(directory + "/api/services").json()
        assert all_results["registry"] == "Primary"
        assert len(all_results["services"]) == 5
        assert all(item["description"] for item in all_results["services"])
        assert [item["service_id"] for item in get(directory + "/api/services", q="annualized").json()["services"]] == ["S3"]
        directory_html = FormParser()
        directory_html.feed(get(directory + "/").text)
        actions = {}
        for item in all_results["services"]:
            name = item["service_id"]
            assert item["page"] in directory_html.links
            link = get(directory + item["page"], follow=False)
            assert link.status_code == 302 and link.headers["Location"] == item["url"]
            page = get(item["url"])
            assert page.ok and 'name="start_date"' in page.text
            assert get(urljoin(item["url"], "/static/style.css")).ok
            assert get(urljoin(item["url"], "/static/stock.js")).ok
            info = get(urljoin(item["url"], "/service-info")).json()
            assert info == {field: item[field] for field in info}
            parser = FormParser()
            parser.feed(page.text)
            assert directory in parser.links
            assert len(parser.actions) == 1
            actions[name] = urljoin(item["url"], parser.actions[0])
            assert actions[name] == item["api_url"]
        params = dict(start_date="2025-01-01", end_date="2025-12-31")

        def run_service(name):
            inputs = {"symbols": "IBM,MSFT"} if name == "S5" else {"symbol": "IBM"}
            response = get(actions[name], **inputs, **params)
            assert response.ok and response.json()["service_id"] == name, (name, response.text[:400])
            return response.json()

        results = {name: run_service(name) for name in SERVICES}
        expected = [day for day in histories["IBM"] if day.startswith("2025")]
        assert len(results["S1"]["observations"]) == len(expected)
        assert results["S2"]["number_of_returns"] == len(expected) - 1
        prices = [float(histories["IBM"][day]["4. close"]) for day in expected]
        daily = statistics.stdev(100 * (current / previous - 1) for previous, current in zip(prices, prices[1:]))
        assert results["S3"]["daily_volatility_percent"] == round(daily, 4)
        assert results["S3"]["annualized_volatility_percent"] == round(daily * 252 ** 0.5, 4)
        assert results["S4"]["moving_averages"][-1]["sma_50"] == sum(prices[-50:]) / 50
        assert results["S5"]["ranking"][0]["symbol"] == "MSFT"
        for name, action in actions.items():
            inputs = {"symbols": "IBM,MSFT"} if name == "S5" else {"symbol": "IBM"}
            assert requests.head(action, params=dict(params, **inputs), timeout=15).ok
            if name in LEGACY_ENDPOINTS:
                legacy = urljoin(action, LEGACY_ENDPOINTS[name])
                inputs = {"symbols": ["IBM", "MSFT"], "exchanges": {"IBM": "NYSE"}} if name == "S5" else {"symbol": "IBM"}
                assert requests.post(legacy, json=dict(params, **inputs), timeout=15).json()["service_id"] == name
        print("PASS all eight processes, discovery, forms and one-year calculations (fixture data)", flush=True)

        for start, end, status in [("2025-01-07", "2025-01-06", 400), ("2025-01-06", "2025-01-07", 422)]:
            assert get(actions["S3"], ticker="IBM", start_date=start, end_date=end).status_code == status
        removed_price = histories["IBM"].pop("2025-05-06")
        assert get(actions["S3"], symbol="IBM", **params).json()["error"]["code"] == "INCOMPLETE_DATA"
        histories["IBM"]["2025-05-06"] = removed_price
        provider_class.limited = True
        for name in SERVICES:
            inputs = {"symbols": "IBM,MSFT"} if name == "S5" else {"symbol": "IBM"}
            response = get(actions[name], **inputs, **params)
            assert response.status_code == 429 and response.json()["error"]["code"] == "UPSTREAM_RATE_LIMIT", (name, response.text)
            invalid = get(actions[name], **dict(params, **inputs, end_date="not-a-date"))
            assert invalid.status_code == 400 and invalid.json()["error"]["code"]
        provider_class.limited = False
        for name in SERVICES:
            run_service(name)
        print("PASS invalid volatility ranges, missing closes, provider limit and next-request recovery", flush=True)

        started = time.monotonic()
        slow = get(actions["S2"], symbol="STALL", **params)
        assert slow.status_code == 504 and slow.json()["error"]["code"] == "UPSTREAM_TIMEOUT"
        assert time.monotonic() - started < 15
        run_service("S2")
        print("PASS stalled upstream returns within 15 seconds and service recovers", flush=True)

        stop(master)
        assert get(directory + "/api/services").json()["registry"] == "Backup"
        assert len(get(directory + "/api/services").json()["services"]) == 5
        for name in SERVICES:
            stop(processes[name])
            for peer in SERVICES.keys() - {name}:
                run_service(peer)
            until(lambda: name not in listed(bases["backup"]), f"{name} did not expire", timeout=20)
            assert get(directory + "/services/" + name).status_code == 404
            assert name not in {item["service_id"] for item in get(directory + "/api/services").json()["services"]}
            processes[name] = launch(name, SERVICES[name])
            until(lambda: name in listed(bases["backup"]), f"{name} did not re-register")
            until(lambda: get(bases[name] + "/health").ok, f"{name} did not restart")
            run_service(name)
            print(f"PASS backup discovery, {name} removal, live peers and {name} return", flush=True)
        launch("primary", "registry.app")
        until(lambda: get(bases["primary"] + "/health").ok, "primary did not restart")
        assert get(directory + "/api/services").json()["registry"] == "Backup"
        until(lambda: listed(bases["primary"]) == set(SERVICES), "restored primary inventory incomplete")
        assert get(directory + "/api/services").json()["registry"] == "Primary"
        print("PASS primary recovery", flush=True)


if __name__ == "__main__":
    test_system_over_http()

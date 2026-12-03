import statistics
import time
from html.parser import HTMLParser
from urllib.parse import urljoin

import requests

from tests.http_fixture import ANNUAL_RANGE, SERVICES, inputs_for, running_system, stop, until
from tests.metrics import report

LEGACY_ENDPOINTS = {"S3": "/volatility", "S4": "/moving-averages", "S5": "/comparison"}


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


def test_system_over_http():
    with running_system() as (bases, processes, launch, provider_class, histories):
        def get(url, *, follow=True, **params):
            return requests.get(url, params=params, timeout=15, allow_redirects=follow)

        def listed(base):
            response = get(base + "/services")
            return set(response.json()) if response.ok else set()

        until(lambda: all(listed(bases[key]) == set(SERVICES) for key in ["primary", "backup"]),
              "five services did not register with both registries")
        directory = bases["consumer"]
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
        def run_service(name):
            response = get(actions[name], **inputs_for(name))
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
            assert requests.head(action, params=inputs_for(name), timeout=15).ok
            if name in LEGACY_ENDPOINTS:
                legacy = urljoin(action, LEGACY_ENDPOINTS[name])
                inputs = {"symbols": ["IBM", "MSFT"], "exchanges": {"IBM": "NYSE"}} if name == "S5" else {"symbol": "IBM"}
                assert requests.post(legacy, json=dict(ANNUAL_RANGE, **inputs), timeout=15).json()["service_id"] == name
        print("PASS all eight processes, discovery, forms and one-year calculations (fixture data)", flush=True)

        for start, end, status in [("2025-01-07", "2025-01-06", 400), ("2025-01-06", "2025-01-07", 422)]:
            assert get(actions["S3"], ticker="IBM", start_date=start, end_date=end).status_code == status
        removed_price = histories["IBM"].pop("2025-05-06")
        assert get(actions["S3"], symbol="IBM", **ANNUAL_RANGE).json()["error"]["code"] == "INCOMPLETE_DATA"
        histories["IBM"]["2025-05-06"] = removed_price
        provider_class.limited = True
        for name in SERVICES:
            inputs = inputs_for(name)
            response = get(actions[name], **inputs)
            assert response.status_code == 429 and response.json()["error"]["code"] == "UPSTREAM_RATE_LIMIT", (name, response.text)
            invalid = get(actions[name], **dict(inputs, end_date="not-a-date"))
            assert invalid.status_code == 400 and invalid.json()["error"]["code"]
        provider_class.limited = False
        for name in SERVICES:
            run_service(name)
        print("PASS invalid volatility ranges, missing closes, provider limit and next-request recovery", flush=True)

        started = time.monotonic()
        slow = get(actions["S2"], symbol="STALL", **ANNUAL_RANGE)
        assert slow.status_code == 504 and slow.json()["error"]["code"] == "UPSTREAM_TIMEOUT"
        assert time.monotonic() - started < 15
        run_service("S2")
        print("PASS stalled upstream returns within 15 seconds and service recovers", flush=True)

        stop(processes["primary"])
        assert get(directory + "/api/services").json()["registry"] == "Backup"
        assert len(get(directory + "/api/services").json()["services"]) == 5
        for name in SERVICES:
            stop(processes[name])
            peers = SERVICES.keys() - {name}
            samples = []
            wall = time.perf_counter()

            def verify_peers():
                for peer in sorted(peers):
                    started = time.perf_counter()
                    observed = run_service(peer)
                    duration = time.perf_counter() - started
                    assert observed == results[peer]
                    assert duration <= 15 and processes[peer].poll() is None
                    samples.append((duration, True))

            verify_peers()
            until(lambda: name not in listed(bases["backup"]), f"{name} did not expire", timeout=20)
            assert get(directory + "/services/" + name).status_code == 404
            assert name not in {item["service_id"] for item in get(directory + "/api/services").json()["services"]}
            verify_peers()
            report("QR5 process isolation", samples, time.perf_counter() - wall, deadline=15,
                   removed=name, provider="loopback HTTP, full", concurrency=1)
            processes[name] = launch(name)
            until(lambda: name in listed(bases["backup"]), f"{name} did not re-register")
            until(lambda: get(bases[name] + "/health").ok, f"{name} did not restart")
            run_service(name)
            print(f"PASS backup discovery, {name} removal, live peers and {name} return", flush=True)
        launch("primary")
        until(lambda: get(bases["primary"] + "/health").ok, "primary did not restart")
        assert get(directory + "/api/services").json()["registry"] == "Backup"
        until(lambda: listed(bases["primary"]) == set(SERVICES), "restored primary inventory incomplete")
        assert get(directory + "/api/services").json()["registry"] == "Primary"
        print("PASS primary recovery", flush=True)


if __name__ == "__main__":
    test_system_over_http()

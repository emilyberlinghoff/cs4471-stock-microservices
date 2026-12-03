"""Run QR2/QR3 and ASR3 with a controlled provider over real HTTP."""

import json
import time

import requests

from tests.http_fixture import SERVICES, assert_fixture_calculation, inputs_for, running_system
from tests.metrics import environment, report

COMPACT_RANGE = {"start_date": "2025-11-17", "end_date": "2025-11-21"}
SYMBOLS = ("IBM", "MSFT", "AAPL", "AMD", "ORCL")
SCENARIOS = [
    ("success", 200, None),
    ("delayed", 200, None),
    ("retry", 200, None),
    ("error", 502, "UPSTREAM_FAILURE"),
    ("unresponsive", 504, "UPSTREAM_TIMEOUT"),
    ("recovery", 200, None),
]


def main():
    print(json.dumps(environment()))
    with running_system(outputsize="compact", directory=False) as (bases, processes, _, provider, histories):
        for name in SERVICES:
            endpoint = requests.get(bases[name] + "/service-info", timeout=2).json()["api_url"]
            params = inputs_for(name, dates=COMPACT_RANGE, symbols=SYMBOLS)
            symbols = SYMBOLS if name == "S5" else SYMBOLS[:1]
            scenarios = []
            wall = time.perf_counter()

            for scenario, expected_status, code in SCENARIOS:
                with provider.lock:
                    provider.mode = "success" if scenario == "recovery" else scenario
                    provider.attempts.clear()
                    provider.starts.clear()
                started = time.perf_counter()
                response = requests.get(endpoint, params=params, timeout=18, allow_redirects=False)
                duration = time.perf_counter() - started
                with provider.lock:
                    counts = dict(provider.attempts)
                    starts = [value for _, value in provider.starts]
                body = response.json()
                report("QR2/QR3", [(duration, response.ok)], duration, deadline=15, service=name,
                       scenario=scenario, symbols=len(symbols), prices_per_symbol=100, concurrency=1,
                       provider="loopback HTTP, compact", status=response.status_code, expected_status=expected_status,
                       upstream_attempts=counts, upstream_start_offsets_ms=[round(1000 * (value - starts[0]), 1)
                                                                            for value in starts])
                scenarios.append((duration, response.ok))
                assert duration <= 15, f"{name} exceeded the QR2 deadline in {scenario}"
                assert processes[name].poll() is None, f"{name} exited in {scenario}"
                assert response.status_code == expected_status, f"{name}/{scenario}: {body}"
                if code is None:
                    assert_fixture_calculation(body, name, histories, params)
                else:
                    assert set(body) == {"error"} and body["error"]["code"] == code
                    assert body["error"]["message"] and body["error"]["symbol"] in symbols
                if scenario in ("success", "delayed", "retry"):
                    assert counts == dict.fromkeys(symbols, 2 if scenario == "retry" else 1), counts
                if scenario in ("error", "unresponsive"):
                    assert counts and max(counts.values()) <= 2, counts
                    assert requests.get(bases[name] + "/health", timeout=2).ok

            report("QR2/QR3 service total", scenarios, time.perf_counter() - wall, deadline=15,
                   service=name, symbols=len(symbols), prices_per_symbol=100, concurrency=1,
                   provider="loopback HTTP, compact", expected_error_responses=2, verified_scenarios=len(SCENARIOS))


if __name__ == "__main__":
    main()

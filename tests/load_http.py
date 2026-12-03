"""Run supplementary HTTP load against a newly started local fixture stack."""

import argparse
import json
import time
from concurrent.futures import ThreadPoolExecutor

import requests

from tests.http_fixture import SERVICES, assert_fixture_calculation, inputs_for, running_system, stop, until
from tests.metrics import environment, report

WORKLOADS = ("discovery", "backup-discovery", "calculation", "mixed")
SYMBOLS = ("IBM", "MSFT", "AAPL", "AMD", "ORCL")


def exercise(workload, tasks, workers, validate, *, deadline=None, **details):
    def request(task):
        url, params, expected = task
        started = time.perf_counter()
        try:
            response = requests.get(url, params=params, timeout=20, allow_redirects=False)
            duration = time.perf_counter() - started
            assert response.ok, f"HTTP {response.status_code}"
            validate(response.json(), expected)
            return duration, True, None
        except (requests.RequestException, ValueError, KeyError, AssertionError) as error:
            return time.perf_counter() - started, False, str(error) or type(error).__name__

    wall = time.perf_counter()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        outcomes = list(pool.map(request, tasks))
    failures = [message for _, success, message in outcomes if not success]
    metrics = report(workload, [(duration, success) for duration, success, _ in outcomes],
                     time.perf_counter() - wall, deadline=deadline, concurrency=workers,
                     sample_errors=failures[:3], **details)
    return metrics["failed"] == 0


def check_discovery(body, expected):
    assert body["registry"] == expected and len(body["services"]) == len(SERVICES)
    assert {item["service_id"] for item in body["services"]} == set(SERVICES)


def check_result(body, expected):
    assert body == expected, "Calculation response differed from the verified reference."


def positive_count(value):
    count = int(value)
    if count < 1:
        raise argparse.ArgumentTypeError("Value must be positive.")
    return count


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workload", choices=("all", *WORKLOADS), default="all")
    parser.add_argument("--requests", type=positive_count, default=100)
    parser.add_argument("--workers", type=positive_count, default=10)
    parser.add_argument("--service", choices=SERVICES, default="S5", help="Service used for the calculation workload.")
    args = parser.parse_args()
    chosen = WORKLOADS if args.workload == "all" else (args.workload,)
    print(json.dumps(environment()))
    passed = True
    with running_system() as (bases, processes, launch, _, histories):
        for registry in ("primary", "backup"):
            until(lambda: set(requests.get(bases[registry] + "/services", timeout=5).json()) == set(SERVICES),
                  f"{registry} inventory incomplete")
        for workload in chosen:
            if workload in ("discovery", "backup-discovery"):
                registry = "Primary"
                if workload == "backup-discovery":
                    stop(processes["primary"])
                    registry = "Backup"
                tasks = [(bases["consumer"] + "/api/services", {}, registry)] * args.requests
                passed &= exercise(workload, tasks, args.workers, check_discovery, provider="registry inventory",
                                   services=len(SERVICES))
                if workload == "backup-discovery" and len(chosen) > 1:
                    launch("primary")
                    until(lambda: set(requests.get(bases["primary"] + "/services", timeout=5).json()) == set(SERVICES),
                          "primary inventory did not recover before the calculation workloads")
                continue

            names = tuple(SERVICES) if workload == "mixed" else (args.service,)
            targets = {}
            for name in names:
                url = requests.get(bases[name] + "/service-info", timeout=5).json()["api_url"]
                params = inputs_for(name, symbols=SYMBOLS)
                reference = requests.get(url, params=params, timeout=15)
                reference.raise_for_status()
                body = reference.json()
                assert_fixture_calculation(body, name, histories, params)
                targets[name] = (url, params, body)
            tasks = [targets[names[index % len(names)]] for index in range(args.requests)]
            passed &= exercise(workload, tasks, args.workers, check_result, deadline=15,
                               provider="loopback HTTP, full", services=names,
                               fetched_prices_per_symbol=len(histories["IBM"]),
                               symbols_per_request={name: len(SYMBOLS) if name == "S5" else 1 for name in names})
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())

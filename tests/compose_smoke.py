"""Run and tear down a dedicated Docker Compose stack with deterministic market data."""

import json
import os
import subprocess

import requests

from tests.test_system_http import ROOT, SERVICES, until

DIRECTORY = "http://localhost:8080"
STOCK_CONTAINERS = ("s1-stock-history", "s2-stock-returns", "s3-volatility",
                    "s4-moving-averages", "s5-stock-comparison")
REGISTRIES = ("registry-primary", "registry-backup")
ENV = {
    **os.environ, "PUBLIC_HOST": "localhost", "PUBLIC_SCHEME": "http",
    "CONSUMER_PUBLIC_URL": "", **{f"S{i}_PUBLIC_URL": "" for i in range(1, 6)},
    "ALPHA_VANTAGE_URL": "http://market-fixture:8090/query",
    "ALPHA_VANTAGE_API_KEY": "fixture-only", "ALPHA_VANTAGE_OUTPUTSIZE": "full",
    "EXCHANGE_CALENDAR": "XNYS", "DATA_AVAILABILITY_LAG_MINUTES": "240",
}
COMMAND = ["docker", "compose", "--project-name", f"cs4471-smoke-{os.getpid()}",
           "--env-file", ".env.example", "-f", "docker-compose.yml", "-f", "tests/compose-smoke.yml"]


def compose(*args, capture=False):
    return subprocess.run([*COMMAND, *args], check=True, cwd=ROOT, env=ENV,
                          text=True, capture_output=capture).stdout


def discovery(query=""):
    response = requests.get(DIRECTORY + "/api/services", params={"q": query}, timeout=8)
    return response.json() if response.ok else {"services": []}


def registry_inventory_ready():
    for component, port in zip(REGISTRIES, (5000, 5006)):
        try:
            value = compose("exec", "-T", component, "python", "-c",
                            f"import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:{port}/services').read().decode())",
                            capture=True)
        except subprocess.CalledProcessError:
            return False
        if set(json.loads(value)) != set(SERVICES):
            return False
    return True


def verify_calculation(item):
    inputs = {"symbols": "IBM,MSFT"} if item["service_id"] == "S5" else {"symbol": "IBM"}
    response = requests.get(item["api_url"], params=dict(inputs, start_date="2025-01-01", end_date="2025-12-31"),
                            timeout=15)
    assert response.ok and response.json()["service_id"] == item["service_id"], response.text[:300]


def main():
    compose("config", "--quiet")
    try:
        compose("up", "-d", "--build", "--wait", "--wait-timeout", "120")
        running = set(compose("ps", "--status", "running", "--services", capture=True).splitlines())
        assert set((*REGISTRIES, *STOCK_CONTAINERS, "consumer")) <= running
        until(lambda: len(discovery()["services"]) == 5, "registry inventory incomplete")
        until(registry_inventory_ready, "both registries did not receive all five leases")
        assert [item["service_id"] for item in discovery("annualized")["services"]] == ["S3"]
        items = {item["service_id"]: item for item in discovery()["services"]}
        for item in items.values():
            assert requests.get(DIRECTORY + item["page"], timeout=8).url == item["url"]
            verify_calculation(item)
        compose("stop", "registry-primary")
        assert discovery().get("registry") == "Backup"
        compose("stop", "s3-volatility")
        verify_calculation(items["S2"])
        until(lambda: not discovery("annualized")["services"], "S3 lease did not expire", timeout=20)
        assert requests.get(DIRECTORY + items["S3"]["page"], timeout=8).status_code == 404
        compose("start", "s3-volatility")
        until(lambda: len(discovery("annualized")["services"]) == 1, "S3 did not re-register")
        verify_calculation(items["S3"])
        compose("start", "registry-primary")
        until(lambda: discovery().get("registry") == "Primary" and len(discovery()["services"]) == 5,
              "primary inventory did not recover")
        print("PASS Compose startup, discovery, five calculations, lease expiry and registry failover/recovery")
    finally:
        compose("down", "--remove-orphans")


if __name__ == "__main__":
    main()

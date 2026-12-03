"""Run and tear down a dedicated Docker Compose stack with deterministic market data."""

import json
import os
import subprocess
import time

import requests

from tests.http_fixture import ROOT, SERVICES, assert_fixture_calculation, free_port, inputs_for, until
from tests.market_fixture import histories_for_test
from tests.metrics import environment, report

STOCK_CONTAINERS = ("s1-stock-history", "s2-stock-returns", "s3-volatility",
                    "s4-moving-averages", "s5-stock-comparison")
REGISTRIES = ("registry-primary", "registry-backup")
PORTS = {}
for component in ("consumer", *SERVICES):
    port = free_port()
    while port in PORTS.values():
        port = free_port()
    PORTS[component] = port
DIRECTORY = f'http://127.0.0.1:{PORTS["consumer"]}'
ENV = {
    **os.environ, "PUBLIC_HOST": "127.0.0.1", "PUBLIC_SCHEME": "http",
    "SMOKE_CONSUMER_PORT": str(PORTS["consumer"]), "CONSUMER_PUBLIC_URL": DIRECTORY,
    **{f"SMOKE_{name}_PORT": str(PORTS[name]) for name in SERVICES},
    **{f"{name}_PUBLIC_URL": f"http://127.0.0.1:{PORTS[name]}" for name in SERVICES},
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


def registry_inventory_ready(expected):
    for component, port in zip(REGISTRIES, (5000, 5006)):
        try:
            value = compose("exec", "-T", component, "python", "-c",
                            f"import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:{port}/services').read().decode())",
                            capture=True)
        except subprocess.CalledProcessError:
            return False
        if set(json.loads(value)) != expected:
            return False
    return True


def verify_calculation(item, histories):
    name = item["service_id"]
    inputs = inputs_for(name)
    started = time.perf_counter()
    response = requests.get(item["api_url"], params=inputs, timeout=18)
    duration = time.perf_counter() - started
    assert response.ok and duration <= 15, (name, duration, response.status_code)
    assert_fixture_calculation(response.json(), name, histories, inputs)
    return duration, True


def identity(component):
    container = compose("ps", "--all", "--quiet", component, capture=True).strip()
    assert container
    state = subprocess.check_output(
        ["docker", "inspect", "--format", "{{.State.StartedAt}}", container], text=True
    ).strip()
    return container, state


def verify_port_bindings():
    public = dict(zip(("consumer", *STOCK_CONTAINERS), zip((8080, 5001, 5002, 5003, 5004, 5005), PORTS.values())))
    for component in (*REGISTRIES, *public):
        container, _ = identity(component)
        output = subprocess.check_output(
            ["docker", "inspect", "--format", "{{json .HostConfig.PortBindings}}", container], text=True
        )
        bindings = json.loads(output)
        if component in REGISTRIES:
            assert not bindings, bindings
        else:
            target, host = public[component]
            assert bindings == {f"{target}/tcp": [{"HostIp": "127.0.0.1", "HostPort": str(host)}]}, bindings


def verify_image(component, module):
    compose("exec", "-T", component, "python", "-c",
            "import sys; from pathlib import Path; import common; "
            "assert Path(common.__file__).resolve().is_relative_to('/app/common'); "
            "assert {p.name for p in Path('/app/services').iterdir() "
            "if p.is_dir() and p.name != '__pycache__'} == {sys.argv[1]}", module.rsplit(".", 2)[1])


def main():
    compose("config", "--quiet")
    print(json.dumps(environment()), flush=True)
    histories = histories_for_test()
    try:
        compose("up", "-d", "--build", "--wait", "--wait-timeout", "120")
        running = set(compose("ps", "--status", "running", "--services", capture=True).splitlines())
        assert set((*REGISTRIES, *STOCK_CONTAINERS, "consumer")) <= running
        verify_port_bindings()
        until(lambda: len(discovery()["services"]) == 5, "registry inventory incomplete")
        until(lambda: registry_inventory_ready(set(SERVICES)), "both registries did not receive all five leases")
        assert [item["service_id"] for item in discovery("annualized")["services"]] == ["S3"]
        items = {item["service_id"]: item for item in discovery()["services"]}
        for item in items.values():
            assert requests.get(DIRECTORY + item["page"], timeout=8).url == item["url"]
            verify_calculation(item, histories)

        for removed, component in zip(SERVICES, STOCK_CONTAINERS):
            others = set((*REGISTRIES, *STOCK_CONTAINERS, "consumer")) - {component}
            identities = {peer: identity(peer) for peer in sorted(others)}
            old_id, old_start = identity(component)
            verify_image(component, SERVICES[removed])
            wall = time.perf_counter()
            compose("stop", component)
            compose("rm", "--force", component)
            peers = sorted(set(SERVICES) - {removed})
            samples = [verify_calculation(items[name], histories) for name in peers]
            until(lambda: registry_inventory_ready(set(peers)), f"{removed} did not expire in both registries")
            assert requests.get(DIRECTORY + items[removed]["page"], timeout=8).status_code == 404
            assert discovery()["registry"] == "Primary"
            assert {item["service_id"] for item in discovery()["services"]} == set(peers)
            samples.extend(verify_calculation(items[name], histories) for name in peers)
            report("QR5 Compose isolation", samples, time.perf_counter() - wall, deadline=15, removed=removed,
                   provider="Compose fixture HTTP, full", concurrency=1)
            compose("up", "-d", "--no-deps", "--force-recreate", "--wait", "--wait-timeout", "60", component)
            until(lambda: registry_inventory_ready(set(SERVICES)), f"{removed} did not re-register in both registries")
            assert {item["service_id"] for item in discovery()["services"]} == set(SERVICES)
            verify_calculation(items[removed], histories)
            new_id, new_start = identity(component)
            assert new_id != old_id
            assert identities == {peer: identity(peer) for peer in identities}
            print(json.dumps({"qr4": removed, "old_id": old_id, "old_start": old_start,
                              "new_id": new_id, "new_start": new_start, "unchanged_peers": identities}), flush=True)

        compose("stop", "registry-primary")
        assert discovery().get("registry") == "Backup"
        compose("stop", "s3-volatility")
        verify_calculation(items["S2"], histories)
        until(lambda: not discovery("annualized")["services"], "S3 lease did not expire", timeout=20)
        assert requests.get(DIRECTORY + items["S3"]["page"], timeout=8).status_code == 404
        compose("start", "s3-volatility")
        until(lambda: len(discovery("annualized")["services"]) == 1, "S3 did not re-register")
        verify_calculation(items["S3"], histories)
        compose("start", "registry-primary")
        until(lambda: discovery().get("registry") == "Primary" and len(discovery()["services"]) == 5,
              "primary inventory did not recover")
        until(lambda: registry_inventory_ready(set(SERVICES)), "primary inventory did not rebuild")
        print("PASS Compose startup, packaging, five independent replacements and registry failover/recovery")
    finally:
        compose("down", "--remove-orphans")


if __name__ == "__main__":
    main()

"""Verify the Compose port contract and runtime build inputs."""

from pathlib import Path

import yaml

from consumer.app import create_app as consumer_app
from services.s1_history.app import create_app as history_app
from services.s2_returns.app import create_app as returns_app
from services.s3_volatility.app import create_app as volatility_app
from services.s4_moving_averages.app import create_app as averages_app
from services.s5_comparison.app import create_app as comparison_app

ROOT = Path(__file__).resolve().parents[1]
STOCK = (
    ("s1-stock-history", "s1_history", history_app),
    ("s2-stock-returns", "s2_returns", returns_app),
    ("s3-volatility", "s3_volatility", volatility_app),
    ("s4-moving-averages", "s4_moving_averages", averages_app),
    ("s5-stock-comparison", "s5_comparison", comparison_app),
)


def test_compose_build_inputs_and_port_contract(monkeypatch):
    for name in ("PORT", "SERVICE_PUBLIC_URL", "CONSUMER_PUBLIC_URL", "ALPHA_VANTAGE_URL"):
        monkeypatch.delenv(name, raising=False)
    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text())["services"]
    assert len(compose) == 8
    for component, port in (("registry-primary", 5000), ("registry-backup", 5006)):
        config = compose[component]
        assert "ports" not in config
        assert config["expose"] == [str(port)]
        assert config["environment"]["PORT"] == str(port)
    for port, (component, module, factory) in enumerate(STOCK, start=5001):
        config = compose[component]
        assert config["ports"] == [f"{port}:{port}"]
        assert config["environment"]["PORT"] == str(port)
        assert config["build"]["args"] == {"SERVICE": module, "PORT": str(port)}
        assert (ROOT / "services" / module / "requirements.txt").is_file()
        settings = factory().extensions["stock_service"]
        assert settings["port"] == port
        assert settings["metadata"]["url"] == f"http://localhost:{port}/"
    assert compose["consumer"]["ports"] == ["8080:8080"]
    for config in compose.values():
        assert config["healthcheck"]["test"][0] == "CMD"
        assert config["restart"] == "unless-stopped"
        assert (ROOT / config["build"]["dockerfile"]).is_file()
    assert consumer_app().test_client().get("/health").status_code == 200


def test_cloud_public_url_configuration(monkeypatch):
    monkeypatch.setenv("SERVICE_PUBLIC_URL", "https://volatility.example.test")
    monkeypatch.setenv("CONSUMER_PUBLIC_URL", "https://directory.example.test")
    client = volatility_app().test_client()
    info = client.get("/service-info").json
    assert info["url"] == "https://volatility.example.test/"
    assert info["api_url"] == "https://volatility.example.test/api/v1/volatility"
    assert b'href="https://directory.example.test"' in client.get("/").data


def test_openapi_calculation_paths_match_application_routes(monkeypatch):
    for name in ("PORT", "SERVICE_PUBLIC_URL", "CONSUMER_PUBLIC_URL"):
        monkeypatch.delenv(name, raising=False)
    paths = yaml.safe_load((ROOT / "docs" / "openapi.yaml").read_text(encoding="utf-8"))["paths"]
    for port, (_, _, factory) in enumerate(STOCK, start=5001):
        app = factory()
        spec_paths = {path for path, item in paths.items()
                      if [server["url"] for server in item.get("servers", [])] == [f"http://localhost:{port}"]}
        rules = {rule.rule for rule in app.url_map.iter_rules() if rule.endpoint == "calculate"}
        assert spec_paths == rules
        for rule in rules:
            assert "200" in paths[rule]["get"]["responses"]
            assert "200" in paths[rule]["post"]["responses"]

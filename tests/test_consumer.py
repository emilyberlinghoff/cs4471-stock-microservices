"""Exercise consumer discovery against registry applications without sockets."""

import pytest
import requests

from common.registry import RECOVERY_SECONDS
from consumer.app import create_app as consumer_app
from registry.app import create_app as registry_app

PRIMARY = "http://primary.test"
BACKUP = "http://backup.test"
SERVICE = {"service_id": "S3", "name": "Stock Volatility", "description": "Annualized session returns",
           "url": "http://localhost:5003/", "api_url": "http://localhost:5003/api/v1/volatility"}


@pytest.fixture
def system(monkeypatch):
    now = [0]
    registries = {url: registry_app(clock=lambda: now[0]).test_client() for url in (PRIMARY, BACKUP)}
    for registry in registries.values():
        assert registry.post("/register", json=SERVICE).status_code == 200
    now[0] += RECOVERY_SECONDS

    def get(url, *, params, **options):
        base = url.removesuffix("/services")
        assert options["allow_redirects"] is False and options["timeout"] > 0
        if base not in registries:
            raise requests.ConnectionError()
        local = registries[base].get("/services", query_string=params)
        reply = requests.Response()
        reply.status_code = local.status_code
        reply._content = local.data
        return reply

    monkeypatch.setenv("REGISTRY_URLS", ",".join(registries))
    monkeypatch.setattr("common.registry.requests.get", get)
    return consumer_app().test_client(), registries, now


def test_search_by_id_name_description_empty_and_unmatched_and_service_navigation(system):
    consumer, _, _ = system
    for query in ("s3", " vOLaTility ", "annualized", ""):
        response = consumer.get("/api/services", query_string={"q": query})
        assert response.json == {"registry": "Primary", "services": [
            {**SERVICE, "title": SERVICE["name"], "page": "/services/S3",
             "last_seen": response.json["services"][0]["last_seen"]},
        ]}
    assert consumer.get("/api/services?q=missing").json == {"registry": "Primary", "services": []}
    assert b'href="/services/S3"' in consumer.get("/consumer?q=volatility").data
    redirect = consumer.get("/services/S3")
    assert redirect.status_code == 302 and redirect.location == SERVICE["url"]
    assert consumer.get("/services/missing").status_code == 404


def test_registry_selection_during_failure_recovery_and_both_unavailable(system):
    consumer, registries, now = system
    registries.pop(PRIMARY)
    assert consumer.get("/api/services").json["registry"] == "Backup"
    registries[PRIMARY] = registry_app(clock=lambda: now[0]).test_client()
    assert consumer.get("/api/services").json["registry"] == "Backup"
    assert registries[PRIMARY].post("/register", json=SERVICE).status_code == 200
    now[0] += RECOVERY_SECONDS
    assert consumer.get("/api/services").json["registry"] == "Primary"
    registries.clear()
    response = consumer.get("/api/services")
    assert response.status_code == 503 and response.json["error"]["code"] == "REGISTRY_UNAVAILABLE"

"""Check registry lease expiry, validation, and recovery boundaries."""

from common.registry import LEASE_SECONDS, RECOVERY_SECONDS
from registry.app import create_app


def test_register_search_expire_and_re_register():
    now = 0
    client = create_app(clock=lambda: now).test_client()
    service = {"service_id": "EXTRA", "name": "Stock Scanner", "description": "Company lookup",
               "url": "https://stock.example.test/"}
    identity = {"service_id": service["service_id"]}

    assert client.get("/services").status_code == 503
    assert client.post("/heartbeat", json=identity).status_code == 404
    assert client.post("/register", json=service).status_code == 200
    now = RECOVERY_SECONDS
    assert list(client.get("/services?q=company").json) == ["EXTRA"]
    assert client.get("/services?q=absent").json == {}
    assert client.post("/heartbeat", json=identity).status_code == 200
    now += LEASE_SECONDS
    assert client.post("/heartbeat", json=identity).status_code == 404
    assert client.get("/services").json == {}
    assert client.get("/health").json["active_nodes"] == 0
    assert client.post("/register", json=service).status_code == 200
    assert list(client.get("/services?q=extra").json) == ["EXTRA"]


def test_invalid_registry_payloads_return_400():
    client = create_app().test_client()
    for invalid in ([], {"service_id": []}, {"service_id": "S1", "url": "javascript:alert(1)"}):
        response = client.post("/register", json=invalid)
        assert response.status_code == 400
        assert response.json["error"]["code"] == "INVALID_INPUT"
    assert client.post("/heartbeat", json={"service_id": []}).status_code == 400


def test_heartbeat_extends_lease_without_changing_metadata():
    now = 0
    client = create_app(clock=lambda: now).test_client()
    record = {"service_id": "S1", "name": "Prices", "description": "Daily closes", "url": "http://localhost:5001/"}
    assert client.post("/register", json=record).status_code == 200
    now = LEASE_SECONDS - 1
    assert client.post("/heartbeat", json={"service_id": "S1", "description": "Ignored"}).status_code == 200
    now += LEASE_SECONDS - 1
    assert {key: client.get("/services").json["S1"][key] for key in record} == record
    now += 1
    assert client.get("/services").json == {}


def test_registration_rejects_invalid_metadata_and_reports_affected_field():
    client = create_app().test_client()
    record = {"service_id": "S1", "url": "http://localhost:5001/"}
    for field, invalid in [("name", False), ("description", []), ("api_url", "http://user:pass@example.test")]:
        response = client.post("/register", json={**record, field: invalid})
        assert response.status_code == 400
        assert response.json["error"]["field"] == field
    assert client.get("/health").json["active_nodes"] == 0

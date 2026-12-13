import pytest
from fastapi.testclient import TestClient

pytestmark = pytest.mark.integration


def _device(client: TestClient, admin: dict[str, str], name: str = "gh-1") -> dict:
    resp = client.post("/api/v1/devices", json={"name": name}, headers=admin)
    assert resp.status_code == 201, resp.text
    return resp.json()


def _target(client: TestClient, admin: dict[str, str], name: str = "t1") -> dict:
    resp = client.post(
        "/api/v1/targets", json={"name": name, "url": "http://example.test/hook"}, headers=admin
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


# ---------------------------------------------------------------- ops endpoints


def test_health_and_readiness(client: TestClient) -> None:
    body = client.get("/healthz").json()
    assert body["status"] == "ok"
    assert body["version"]
    assert client.get("/readyz").status_code == 200


def test_metrics_exposed(client: TestClient) -> None:
    client.get("/healthz")
    body = client.get("/metrics").text
    assert "sensorhub_http_requests_total" in body
    assert "sensorhub_http_request_duration_seconds_bucket" in body


def test_request_id_is_propagated(client: TestClient) -> None:
    resp = client.get("/healthz", headers={"x-request-id": "abc123"})
    assert resp.headers["x-request-id"] == "abc123"


# ---------------------------------------------------------------- auth


@pytest.mark.parametrize(
    "path", ["/api/v1/devices", "/api/v1/targets", "/api/v1/rules", "/api/v1/deliveries"]
)
def test_management_requires_admin_token(client: TestClient, path: str) -> None:
    assert client.get(path).status_code == 401
    assert client.get(path, headers={"authorization": "Bearer wrong"}).status_code == 401


# ---------------------------------------------------------------- devices & ingest


def test_device_key_is_returned_once_and_not_stored(client: TestClient, admin: dict) -> None:
    created = _device(client, admin)
    assert created["api_key"].startswith("shd_")
    listed = client.get("/api/v1/devices", headers=admin).json()
    assert "api_key" not in listed[0]
    assert "api_key_hash" not in listed[0]


def test_duplicate_device_name_conflicts(client: TestClient, admin: dict) -> None:
    _device(client, admin)
    assert client.post("/api/v1/devices", json={"name": "gh-1"}, headers=admin).status_code == 409


def test_ingest_event(client: TestClient, admin: dict) -> None:
    device = _device(client, admin)
    resp = client.post(
        "/api/v1/events", json={"temperature": 25}, headers={"x-device-key": device["api_key"]}
    )
    assert resp.status_code == 202, resp.text
    events = client.get(f"/api/v1/devices/{device['id']}/events", headers=admin).json()
    assert len(events) == 1
    assert events[0]["payload"] == {"temperature": 25}
    assert events[0]["processed_at"] is None
    assert client.get(f"/api/v1/devices/{device['id']}", headers=admin).json()["last_seen_at"]


@pytest.mark.parametrize(
    ("headers", "body", "status"),
    [
        ({}, b'{"t": 1}', 401),
        ({"x-device-key": "shd_wrong"}, b'{"t": 1}', 401),
        (None, b"not json", 400),
        (None, b"[1, 2, 3]", 400),
        (None, b'{"blob": "' + b"x" * 20_000 + b'"}', 413),
    ],
)
def test_ingest_rejects_bad_requests(
    client: TestClient, admin: dict, headers: dict | None, body: bytes, status: int
) -> None:
    device = _device(client, admin)
    if headers is None:
        headers = {"x-device-key": device["api_key"]}
    headers["content-type"] = "application/json"
    assert client.post("/api/v1/events", content=body, headers=headers).status_code == status


def test_rotated_key_invalidates_old_key(client: TestClient, admin: dict) -> None:
    device = _device(client, admin)
    rotated = client.post(f"/api/v1/devices/{device['id']}/rotate-key", headers=admin).json()
    old = client.post("/api/v1/events", json={}, headers={"x-device-key": device["api_key"]})
    new = client.post("/api/v1/events", json={}, headers={"x-device-key": rotated["api_key"]})
    assert (old.status_code, new.status_code) == (401, 202)


# ---------------------------------------------------------------- rules


def test_rule_with_invalid_condition_is_rejected(client: TestClient, admin: dict) -> None:
    target = _target(client, admin)
    resp = client.post(
        "/api/v1/rules",
        json={
            "name": "bad",
            "condition": "temperature >",
            "message_template": "x",
            "target_id": target["id"],
        },
        headers=admin,
    )
    assert resp.status_code == 422
    assert "invalid condition" in resp.text


def test_rule_with_unknown_target_is_rejected(client: TestClient, admin: dict) -> None:
    resp = client.post(
        "/api/v1/rules",
        json={
            "name": "r",
            "condition": "a > 1",
            "message_template": "x",
            "target_id": "00000000-0000-0000-0000-000000000000",
        },
        headers=admin,
    )
    assert resp.status_code == 422


def test_rule_dry_run(client: TestClient, admin: dict) -> None:
    resp = client.post(
        "/api/v1/rules/test",
        json={
            "condition": "temperature > 30",
            "message_template": "hot: {{ temperature }}",
            "payload": {"temperature": 35},
        },
        headers=admin,
    )
    assert resp.json() == {"matched": True, "message": "hot: 35"}


def test_rule_update_and_delete(client: TestClient, admin: dict) -> None:
    target = _target(client, admin)
    rule = client.post(
        "/api/v1/rules",
        json={
            "name": "r",
            "condition": "a > 1",
            "message_template": "x",
            "target_id": target["id"],
        },
        headers=admin,
    ).json()
    patched = client.patch(
        f"/api/v1/rules/{rule['id']}", json={"enabled": False, "condition": "a > 2"}, headers=admin
    ).json()
    assert (patched["enabled"], patched["condition"]) == (False, "a > 2")
    assert client.delete(f"/api/v1/rules/{rule['id']}", headers=admin).status_code == 204
    assert client.get(f"/api/v1/rules/{rule['id']}", headers=admin).status_code == 404


def test_target_in_use_cannot_be_deleted(client: TestClient, admin: dict) -> None:
    target = _target(client, admin)
    client.post(
        "/api/v1/rules",
        json={"name": "r", "condition": "a", "message_template": "x", "target_id": target["id"]},
        headers=admin,
    )
    assert client.delete(f"/api/v1/targets/{target['id']}", headers=admin).status_code == 409


def test_target_secret_shown_once(client: TestClient, admin: dict) -> None:
    target = _target(client, admin)
    assert target["signing_secret"].startswith("shs_")
    fetched = client.get(f"/api/v1/targets/{target['id']}", headers=admin).json()
    assert "signing_secret" not in fetched

"""End-to-end user flows: API → database → worker → real HTTP → mock receiver.

These are the automated proof for the documented user flows (docs/user-flows.md).
The worker is driven step by step (run_once) so the tests are deterministic.
"""

import hashlib
import hmac
from collections.abc import Iterator
from datetime import timedelta

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update

from sensorhub import db
from sensorhub.config import Settings
from sensorhub.models import Delivery
from sensorhub.worker.delivery import claim_due, record_result, send
from sensorhub.worker.evaluation import process_pending_events
from sensorhub.worker.main import Worker

pytestmark = [pytest.mark.integration, pytest.mark.e2e]

SECRET = "test-signing-secret-0123456789"


@pytest.fixture
def settings() -> Settings:
    return Settings(
        admin_token="test-admin-token",  # type: ignore[arg-type]
        delivery_backoff_base_seconds=0,  # retry immediately in tests
        delivery_max_attempts=3,
        delivery_timeout_seconds=2,
    )


@pytest.fixture
def worker(settings: Settings) -> Iterator[Worker]:
    with httpx.Client() as http:
        yield Worker(settings, http, worker_id="test-worker")


def setup_pipeline(
    client: TestClient, admin: dict, receiver: str, *, cooldown: int = 0, secret: str = SECRET
) -> dict:
    device = client.post("/api/v1/devices", json={"name": "greenhouse-1"}, headers=admin).json()
    target = client.post(
        "/api/v1/targets",
        json={"name": "receiver", "url": f"{receiver}/hook", "signing_secret": secret},
        headers=admin,
    ).json()
    rule = client.post(
        "/api/v1/rules",
        json={
            "name": "too-hot",
            "condition": "temperature > 30",
            "message_template": "{{ device.name }} is at {{ temperature }}°C",
            "target_id": target["id"],
            "cooldown_seconds": cooldown,
        },
        headers=admin,
    ).json()
    return {"device": device, "target": target, "rule": rule}


def send_event(client: TestClient, device: dict, payload: dict) -> str:
    resp = client.post("/api/v1/events", json=payload, headers={"x-device-key": device["api_key"]})
    assert resp.status_code == 202, resp.text
    return str(resp.json()["id"])


def received(receiver: str) -> dict:
    return httpx.get(f"{receiver}/received").json()


def deliveries(client: TestClient, admin: dict, **params: str) -> list[dict]:
    return client.get("/api/v1/deliveries", params=params, headers=admin).json()


# ------------------------------------------------------------------ flow 1


def test_flow_1_event_matches_rule_and_is_delivered(
    client: TestClient, admin: dict, receiver: str, worker: Worker
) -> None:
    """Device sends a reading → rule matches → signed webhook reaches the receiver."""
    p = setup_pipeline(client, admin, receiver)
    send_event(client, p["device"], {"temperature": 22})  # does not match
    event_id = send_event(client, p["device"], {"temperature": 35.5})

    worker.run_once()  # evaluates both events, delivers the one match

    got = received(receiver)
    assert got["count"] == 1, got
    assert got["invalid_signatures"] == 0
    body = got["items"][0]["body"]
    assert body["message"] == "greenhouse-1 is at 35.5°C"
    assert body["event_id"] == event_id
    assert body["payload"] == {"temperature": 35.5}

    [delivery] = deliveries(client, admin)
    assert delivery["status"] == "succeeded"
    assert delivery["attempts"] == 1


# ------------------------------------------------------------------ flow 2


def test_flow_2_operator_inspects_history(
    client: TestClient, admin: dict, receiver: str, worker: Worker
) -> None:
    """The operator can trace an event: processed?, which rules matched, every attempt."""
    p = setup_pipeline(client, admin, receiver)
    event_id = send_event(client, p["device"], {"temperature": 40})
    worker.run_once()

    events = client.get(f"/api/v1/devices/{p['device']['id']}/events", headers=admin).json()
    assert events[0]["processed_at"] is not None
    assert events[0]["matched_rules"] == 1

    [d] = deliveries(client, admin, event_id=event_id)
    assert d["rule_id"] == p["rule"]["id"]
    detail = client.get(f"/api/v1/deliveries/{d['id']}", headers=admin).json()
    assert detail["request_body"]["message"] == "greenhouse-1 is at 40°C"
    assert [a["status_code"] for a in detail["attempt_log"]] == [204]
    assert detail["attempt_log"][0]["worker_id"] == "test-worker"


# ------------------------------------------------------------------ flow 3


def test_flow_3_target_outage_dead_letter_and_replay(
    client: TestClient, admin: dict, receiver: str, worker: Worker
) -> None:
    """Target is down → retries → dead letter → target fixed → replay → delivered once."""
    p = setup_pipeline(client, admin, receiver)
    httpx.post(f"{receiver}/control", json={"mode": "fail"})
    send_event(client, p["device"], {"temperature": 33})

    for _ in range(5):  # max_attempts=3, backoff=0
        worker.run_once()

    [d] = deliveries(client, admin)
    assert d["status"] == "dead"
    assert d["attempts"] == 3
    assert d["last_status_code"] == 503
    assert received(receiver)["rejected"] == 3

    # Nothing is replayable except dead deliveries.
    httpx.post(f"{receiver}/control", json={"mode": "ok"})
    replay = client.post("/api/v1/deliveries/replay", headers=admin).json()
    assert replay == {"replayed": 1}
    worker.run_once()

    [d] = deliveries(client, admin)
    assert d["status"] == "succeeded"
    assert received(receiver)["count"] == 1
    detail = client.get(f"/api/v1/deliveries/{d['id']}", headers=admin).json()
    assert [a["status_code"] for a in detail["attempt_log"]] == [503, 503, 503, 204]

    # A succeeded delivery cannot be replayed (no accidental duplicates).
    assert client.post(f"/api/v1/deliveries/{d['id']}/replay", headers=admin).status_code == 409


def test_events_accepted_while_worker_is_down_are_processed_later(
    client: TestClient, admin: dict, receiver: str, worker: Worker
) -> None:
    p = setup_pipeline(client, admin, receiver)
    for t in (31, 32, 33):
        send_event(client, p["device"], {"temperature": t})  # no worker running
    assert received(receiver)["count"] == 0
    worker.run_once()  # worker "comes back"
    assert received(receiver)["count"] == 3


def test_crashed_worker_lease_is_taken_over(
    client: TestClient, admin: dict, receiver: str, worker: Worker, settings: Settings
) -> None:
    """Worker A claims a delivery and dies; after the lease expires worker B delivers it."""
    p = setup_pipeline(client, admin, receiver)
    send_event(client, p["device"], {"temperature": 35})
    with db.new_session() as s:
        process_pending_events(s, 10)
    with db.new_session() as s:
        [claimed] = claim_due(s, "worker-a", settings)  # ...and worker A crashes here
    assert received(receiver)["count"] == 0

    worker.run_once()  # lease still valid: B must not touch it
    assert received(receiver)["count"] == 0

    with db.get_engine().begin() as conn:  # fast-forward past the lease
        conn.execute(
            update(Delivery).values(locked_until=Delivery.locked_until - timedelta(hours=1))
        )
    worker.run_once()
    assert received(receiver)["count"] == 1
    [d] = deliveries(client, admin)
    assert d["status"] == "succeeded"
    assert d["attempts"] == 2  # the crashed attempt counts

    # Worker A "wakes up" and tries to record its result: it must not overwrite B's.
    with httpx.Client() as http:
        late = send(http, claimed, settings)
    with db.new_session() as s:
        assert record_result(s, claimed, late, "worker-a", settings) is None
    assert received(receiver)["duplicates"] == 1  # idempotent receiver absorbed it
    assert deliveries(client, admin)[0]["status"] == "succeeded"


def test_permanent_error_goes_straight_to_dead(
    client: TestClient, admin: dict, receiver: str, worker: Worker
) -> None:
    """Wrong signing secret → receiver answers 401 → no pointless retries."""
    p = setup_pipeline(client, admin, receiver, secret="a-different-secret-xyz")
    send_event(client, p["device"], {"temperature": 35})
    worker.run_once()
    [d] = deliveries(client, admin)
    assert (d["status"], d["attempts"], d["last_status_code"]) == ("dead", 1, 401)
    assert received(receiver)["invalid_signatures"] == 1


def test_unreachable_target_is_retried(
    client: TestClient, admin: dict, receiver: str, worker: Worker
) -> None:
    p = setup_pipeline(client, admin, receiver)
    client.patch(
        f"/api/v1/targets/{p['target']['id']}",
        json={"url": "http://127.0.0.1:9/hook"},  # discard port: connection refused
        headers=admin,
    )
    send_event(client, p["device"], {"temperature": 35})
    worker.run_once()
    [d] = deliveries(client, admin)
    assert d["status"] == "retrying"
    assert d["last_status_code"] is None
    assert "ConnectError" in d["last_error"]


def test_cooldown_suppresses_repeated_alerts(
    client: TestClient, admin: dict, receiver: str, worker: Worker
) -> None:
    p = setup_pipeline(client, admin, receiver, cooldown=600)
    for t in (31, 35, 39):
        send_event(client, p["device"], {"temperature": t})
    worker.run_once()
    assert received(receiver)["count"] == 1
    events = client.get(f"/api/v1/devices/{p['device']['id']}/events", headers=admin).json()
    assert all(e["matched_rules"] == 1 for e in events)  # matched, but only one fired


def test_disabled_target_pauses_deliveries_without_losing_them(
    client: TestClient, admin: dict, receiver: str, worker: Worker
) -> None:
    p = setup_pipeline(client, admin, receiver)
    target_url = f"/api/v1/targets/{p['target']['id']}"
    client.patch(target_url, json={"enabled": False}, headers=admin)
    send_event(client, p["device"], {"temperature": 35})
    worker.run_once()
    assert received(receiver)["count"] == 0
    assert deliveries(client, admin)[0]["status"] == "pending"

    client.patch(target_url, json={"enabled": True}, headers=admin)
    worker.run_once()
    assert received(receiver)["count"] == 1


def test_signature_can_be_verified_by_receiver(
    client: TestClient, admin: dict, receiver: str, worker: Worker
) -> None:
    """Documented verification recipe for receivers (see README) actually works."""
    p = setup_pipeline(client, admin, receiver)
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(204)

    worker.client = httpx.Client(transport=httpx.MockTransport(handler))
    send_event(client, p["device"], {"temperature": 35})
    worker.run_once()

    [req] = captured
    ts = req.headers["x-sensorhub-timestamp"]
    expected = hmac.new(SECRET.encode(), ts.encode() + b"." + req.content, hashlib.sha256)
    assert req.headers["x-sensorhub-signature"] == "sha256=" + expected.hexdigest()


def test_cooldown_is_per_device(
    client: TestClient, admin: dict, receiver: str, worker: Worker
) -> None:
    """One device firing a rule must not silence the same rule for another device."""
    p = setup_pipeline(client, admin, receiver, cooldown=600)
    other = client.post("/api/v1/devices", json={"name": "greenhouse-2"}, headers=admin).json()
    send_event(client, p["device"], {"temperature": 35})
    send_event(client, other, {"temperature": 36})
    send_event(client, other, {"temperature": 37})  # suppressed: same device, in cooldown
    worker.run_once()
    messages = sorted(i["body"]["message"] for i in received(receiver)["items"])
    assert messages == ["greenhouse-1 is at 35°C", "greenhouse-2 is at 36°C"]

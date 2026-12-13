import hashlib
import hmac
import random
import uuid
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from sensorhub.config import Settings
from sensorhub.models import TargetKind
from sensorhub.worker.delivery import AttemptResult, _parse_retry_after, backoff_seconds, sign
from sensorhub.worker.evaluation import build_request_body

NOW = datetime(2026, 1, 1, tzinfo=UTC)


def _settings(**overrides: object) -> Settings:
    return Settings(admin_token="x", **overrides)  # type: ignore[arg-type]


def _result(status: int | None) -> AttemptResult:
    return AttemptResult(NOW, 0.1, status, None if status == 200 else "err")


def test_signature_matches_reference_implementation() -> None:
    body = b'{"a":1}'
    expected = hmac.new(b"secret", b"1700000000." + body, hashlib.sha256).hexdigest()
    assert sign("secret", "1700000000", body) == f"sha256={expected}"


def test_signature_depends_on_timestamp() -> None:
    assert sign("s", "1", b"{}") != sign("s", "2", b"{}")


@pytest.mark.parametrize(
    ("status", "ok", "retryable"),
    [
        (200, True, False),
        (204, True, False),
        (None, False, True),  # timeout / connection refused
        (500, False, True),
        (502, False, True),
        (503, False, True),
        (599, False, True),
        (408, False, True),
        (429, False, True),
        (400, False, False),  # the receiver rejects the payload: retrying will not help
        (401, False, False),
        (404, False, False),
        (410, False, False),
        (301, False, False),  # redirects are not followed
    ],
)
def test_result_classification(status: int | None, ok: bool, retryable: bool) -> None:
    result = _result(status)
    assert result.ok is ok
    if not ok:
        assert result.retryable is retryable


def test_backoff_grows_exponentially_and_is_capped() -> None:
    settings = _settings(delivery_backoff_base_seconds=2, delivery_backoff_max_seconds=60)
    rng = random.Random(42)
    delays = [backoff_seconds(n, settings, rng) for n in range(1, 10)]
    for attempt, delay in enumerate(delays[:4], start=1):
        nominal = 2 * 2 ** (attempt - 1)
        assert nominal * 0.8 <= delay <= nominal * 1.2
    assert all(d <= 60 for d in delays)
    assert delays[-1] >= 60 * 0.8


def test_backoff_zero_base_means_immediate_retry() -> None:
    assert backoff_seconds(5, _settings(delivery_backoff_base_seconds=0)) == 0


@pytest.mark.parametrize(
    ("header", "expected"),
    [(None, None), ("5", 5.0), ("0", 0.0), ("-3", 0.0), ("Wed, 21 Oct 2015 07:28:00 GMT", None)],
)
def test_retry_after_parsing(header: str | None, expected: float | None) -> None:
    assert _parse_retry_after(header) == expected


def _fixtures() -> tuple[SimpleNamespace, SimpleNamespace, SimpleNamespace]:
    event = SimpleNamespace(id=uuid.uuid4(), received_at=NOW, payload={"temperature": 33})
    device = SimpleNamespace(id=uuid.uuid4(), name="gh-1")
    rule = SimpleNamespace(id=uuid.uuid4(), name="hot")
    return event, device, rule


def test_webhook_body_contains_context() -> None:
    event, device, rule = _fixtures()
    body = build_request_body(TargetKind.webhook, event, device, rule, "msg")  # type: ignore[arg-type]
    assert body["message"] == "msg"
    assert body["payload"] == {"temperature": 33}
    assert body["device"]["name"] == "gh-1"
    assert body["rule"]["name"] == "hot"
    assert body["event_id"] == str(event.id)


def test_discord_body_is_truncated_to_limit() -> None:
    event, device, rule = _fixtures()
    body = build_request_body(TargetKind.discord, event, device, rule, "x" * 5000)  # type: ignore[arg-type]
    assert body == {"content": "x" * 2000}

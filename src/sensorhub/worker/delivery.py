"""Stage 2: deliver queued notifications to their targets.

Lifecycle of a delivery::

    pending ──claim──▶ in_progress ──2xx──────────────▶ succeeded
                          │  │
                          │  └─retryable error──▶ retrying ──(backoff)──▶ claim again
                          │      (5xx, 408, 429, timeout, connection error)
                          └─permanent error / attempts exhausted──▶ dead ──replay──▶ pending

A claim is a *lease* (``locked_by`` + ``locked_until``). The HTTP call is made
outside any DB transaction; if the worker dies mid-call, the lease expires and
another worker takes the delivery over. Receivers must therefore be idempotent
on ``X-Sensorhub-Delivery`` (at-least-once delivery).
"""

import hashlib
import hmac
import json
import logging
import random
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from sensorhub import __version__
from sensorhub.config import Settings
from sensorhub.metrics import (
    DELIVERY_ATTEMPT_DURATION,
    DELIVERY_ATTEMPTS,
    DELIVERY_E2E_LATENCY,
    DELIVERY_LEASES_RECLAIMED,
)
from sensorhub.models import Delivery, DeliveryAttempt, DeliveryStatus, Target

log = logging.getLogger(__name__)

RETRYABLE_STATUS = {408, 425, 429, 500, 502, 503, 504}
MAX_ERROR_LENGTH = 500


@dataclass(frozen=True)
class ClaimedDelivery:
    id: uuid.UUID
    attempt_no: int
    url: str
    signing_secret: str
    body: dict[str, Any]
    event_received_at: datetime


@dataclass(frozen=True)
class AttemptResult:
    started_at: datetime
    duration_s: float
    status_code: int | None
    error: str | None
    retry_after_s: float | None = None

    @property
    def ok(self) -> bool:
        return self.status_code is not None and 200 <= self.status_code < 300

    @property
    def retryable(self) -> bool:
        if self.status_code is None:  # network error / timeout
            return True
        return self.status_code in RETRYABLE_STATUS or self.status_code >= 500


def sign(secret: str, timestamp: str, body: bytes) -> str:
    """HMAC-SHA256 over ``"<timestamp>.<body>"`` (timestamp guards against replays)."""
    mac = hmac.new(secret.encode(), timestamp.encode() + b"." + body, hashlib.sha256)
    return "sha256=" + mac.hexdigest()


def backoff_seconds(attempt_no: int, settings: Settings, rng: random.Random | None = None) -> float:
    """Exponential backoff with ±20% jitter: base, 2·base, 4·base, ... capped."""
    raw = settings.delivery_backoff_base_seconds * (2 ** (attempt_no - 1))
    capped = min(raw, settings.delivery_backoff_max_seconds)
    jitter = (rng or random).uniform(0.8, 1.2)
    return min(capped * jitter, settings.delivery_backoff_max_seconds)


def claim_due(session: Session, worker_id: str, settings: Settings) -> list[ClaimedDelivery]:
    with session.begin():
        now = session.scalar(select(func.now()))
        assert now is not None
        due = or_(
            and_(
                Delivery.status.in_([DeliveryStatus.pending, DeliveryStatus.retrying]),
                Delivery.next_attempt_at <= now,
            ),
            # Lease expired: the worker that held it most likely crashed.
            and_(Delivery.status == DeliveryStatus.in_progress, Delivery.locked_until < now),
        )
        rows = session.execute(
            select(Delivery, Target)
            .join(Target, Delivery.target_id == Target.id)
            # A disabled target pauses its deliveries; nothing is lost or dropped.
            .where(due, Target.enabled.is_(True))
            .order_by(Delivery.next_attempt_at)
            .limit(settings.worker_batch_size)
            .with_for_update(skip_locked=True, of=Delivery)
        ).all()

        claimed = []
        for delivery, target in rows:
            if delivery.status == DeliveryStatus.in_progress:
                DELIVERY_LEASES_RECLAIMED.inc()
                log.warning(
                    "reclaiming delivery with expired lease",
                    extra={"delivery_id": str(delivery.id), "previous_worker": delivery.locked_by},
                )
            delivery.status = DeliveryStatus.in_progress
            delivery.locked_by = worker_id
            delivery.locked_until = now + timedelta(seconds=settings.delivery_lease_seconds)
            delivery.attempts += 1
            claimed.append(
                ClaimedDelivery(
                    id=delivery.id,
                    attempt_no=delivery.attempts,
                    url=target.url,
                    signing_secret=target.signing_secret,
                    body=delivery.request_body,
                    event_received_at=delivery.event_received_at,
                )
            )
    return claimed


def send(client: httpx.Client, item: ClaimedDelivery, settings: Settings) -> AttemptResult:
    body = json.dumps(item.body, separators=(",", ":"), sort_keys=True).encode()
    timestamp = str(int(time.time()))
    headers = {
        "content-type": "application/json",
        "user-agent": f"sensorhub/{__version__}",
        "x-sensorhub-delivery": str(item.id),
        "x-sensorhub-attempt": str(item.attempt_no),
        "x-sensorhub-timestamp": timestamp,
        "x-sensorhub-signature": sign(item.signing_secret, timestamp, body),
    }
    started_at = datetime.now(UTC)
    start = time.perf_counter()
    try:
        response = client.post(
            item.url, content=body, headers=headers, timeout=settings.delivery_timeout_seconds
        )
    except httpx.HTTPError as exc:
        return AttemptResult(
            started_at,
            time.perf_counter() - start,
            None,
            f"{type(exc).__name__}: {exc}"[:MAX_ERROR_LENGTH],
        )
    duration = time.perf_counter() - start
    error = None
    if not 200 <= response.status_code < 300:
        error = f"HTTP {response.status_code}: {response.text[:200]}"
    return AttemptResult(
        started_at,
        duration,
        response.status_code,
        error,
        _parse_retry_after(response.headers.get("retry-after")),
    )


def _parse_retry_after(value: str | None) -> float | None:
    if value is None:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        return None  # HTTP-date form is not worth supporting here


def record_result(
    session: Session,
    item: ClaimedDelivery,
    result: AttemptResult,
    worker_id: str,
    settings: Settings,
) -> DeliveryStatus | None:
    """Persist the outcome. Returns the new status, or None if we lost the lease."""
    with session.begin():
        delivery = session.get(Delivery, item.id, with_for_update=True)
        session.add(
            DeliveryAttempt(
                delivery_id=item.id,
                attempt_no=item.attempt_no,
                worker_id=worker_id,
                started_at=result.started_at,
                duration_ms=round(result.duration_s * 1000, 2),
                status_code=result.status_code,
                error=result.error,
            )
        )
        if (
            delivery is None
            or delivery.status != DeliveryStatus.in_progress
            or delivery.locked_by != worker_id
        ):
            log.warning(
                "lease lost before result was recorded", extra={"delivery_id": str(item.id)}
            )
            return None

        delivery.last_status_code = result.status_code
        delivery.last_error = result.error
        delivery.locked_by = None
        delivery.locked_until = None

        if result.ok:
            delivery.status = DeliveryStatus.succeeded
            delivery.delivered_at = func.now()
            outcome = "success"
        elif result.retryable and item.attempt_no < settings.delivery_max_attempts:
            delay = backoff_seconds(item.attempt_no, settings)
            if result.retry_after_s is not None:
                delay = min(max(delay, result.retry_after_s), settings.delivery_backoff_max_seconds)
            delivery.status = DeliveryStatus.retrying
            delivery.next_attempt_at = func.now() + timedelta(seconds=delay)
            outcome = "retry"
        else:
            delivery.status = DeliveryStatus.dead
            outcome = "dead"
        new_status = delivery.status

    DELIVERY_ATTEMPTS.labels(outcome).inc()
    DELIVERY_ATTEMPT_DURATION.observe(result.duration_s)
    log_extra = {
        "delivery_id": str(item.id),
        "attempt": item.attempt_no,
        "status_code": result.status_code,
        "outcome": outcome,
        "duration_ms": round(result.duration_s * 1000, 2),
    }
    if result.ok:
        DELIVERY_E2E_LATENCY.observe((datetime.now(UTC) - item.event_received_at).total_seconds())
        log.info("delivery succeeded", extra=log_extra)
    elif outcome == "retry":
        log.warning("delivery failed, will retry", extra={**log_extra, "error": result.error})
    else:
        log.error("delivery dead", extra={**log_extra, "error": result.error})
    return new_status

import json
import logging
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import func
from sqlalchemy.orm import Session

from sensorhub.api.schemas import EventAccepted
from sensorhub.api.security import require_device
from sensorhub.config import get_settings
from sensorhub.db import session_dependency
from sensorhub.metrics import EVENTS_INGESTED, EVENTS_REJECTED
from sensorhub.models import Device, Event

router = APIRouter(prefix="/api/v1/events", tags=["ingest"])
log = logging.getLogger(__name__)


def _store_event(session: Session, device: Device, payload: dict[str, Any]) -> Event:
    event = Event(device_id=device.id, payload=payload)
    session.add(event)
    device.last_seen_at = func.now()
    session.commit()
    return event


@router.post("", status_code=status.HTTP_202_ACCEPTED, response_model=EventAccepted)
async def ingest_event(
    request: Request,
    device: Annotated[Device, Depends(require_device)],
    session: Annotated[Session, Depends(session_dependency)],
) -> EventAccepted:
    """Accept a sensor reading. Rule evaluation happens asynchronously in the worker.

    The event row is committed before 202 is returned, so an accepted event is
    never lost even if the worker is down; it will be processed when it recovers.
    """
    raw = await request.body()
    if len(raw) > get_settings().max_event_bytes:
        EVENTS_REJECTED.labels(reason="too_large").inc()
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "event payload too large")
    try:
        payload = json.loads(raw)
    except ValueError as exc:
        EVENTS_REJECTED.labels(reason="invalid_json").inc()
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "body is not valid JSON") from exc
    if not isinstance(payload, dict):
        EVENTS_REJECTED.labels(reason="not_object").inc()
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "body must be a JSON object")

    # Blocking DB I/O must not run on the event loop.
    event = await run_in_threadpool(_store_event, session, device, payload)
    EVENTS_INGESTED.inc()
    log.info("event accepted", extra={"event_id": str(event.id), "device": device.name})
    return EventAccepted(id=event.id, received_at=event.received_at)

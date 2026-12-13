import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from sensorhub.api.schemas import DeviceCreate, DeviceCreated, DeviceOut, EventOut
from sensorhub.api.security import generate_device_key, hash_key, require_admin
from sensorhub.db import session_dependency
from sensorhub.models import Device, Event

router = APIRouter(
    prefix="/api/v1/devices", tags=["devices"], dependencies=[Depends(require_admin)]
)
DB = Annotated[Session, Depends(session_dependency)]


@router.post("", status_code=status.HTTP_201_CREATED, response_model=DeviceCreated)
def create_device(body: DeviceCreate, session: DB) -> DeviceCreated:
    api_key = generate_device_key()
    device = Device(name=body.name, api_key_hash=hash_key(api_key))
    session.add(device)
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "device name already exists") from exc
    return DeviceCreated(**DeviceOut.model_validate(device).model_dump(), api_key=api_key)


@router.get("", response_model=list[DeviceOut])
def list_devices(session: DB) -> list[Device]:
    return list(session.scalars(select(Device).order_by(Device.name)))


@router.get("/{device_id}", response_model=DeviceOut)
def get_device(device_id: uuid.UUID, session: DB) -> Device:
    device = session.get(Device, device_id)
    if device is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "device not found")
    return device


@router.post("/{device_id}/rotate-key", response_model=DeviceCreated)
def rotate_key(device_id: uuid.UUID, session: DB) -> DeviceCreated:
    """Issue a new device key; the old one stops working immediately."""
    device = get_device(device_id, session)
    api_key = generate_device_key()
    device.api_key_hash = hash_key(api_key)
    session.commit()
    return DeviceCreated(**DeviceOut.model_validate(device).model_dump(), api_key=api_key)


@router.get("/{device_id}/events", response_model=list[EventOut])
def list_device_events(
    device_id: uuid.UUID,
    session: DB,
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
) -> list[Event]:
    get_device(device_id, session)
    stmt = (
        select(Event)
        .where(Event.device_id == device_id)
        .order_by(Event.received_at.desc())
        .limit(limit)
    )
    return list(session.scalars(stmt))

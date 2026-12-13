"""Authentication.

* Management endpoints: ``Authorization: Bearer <admin token>`` (single operator).
* Ingest endpoint: ``X-Device-Key: <device key>``; only its SHA-256 is stored.
"""

import hashlib
import hmac
import secrets
from typing import Annotated

from fastapi import Depends, Header, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from sensorhub.config import get_settings
from sensorhub.db import session_dependency
from sensorhub.metrics import EVENTS_REJECTED
from sensorhub.models import Device

_bearer = HTTPBearer(auto_error=False)


def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def generate_device_key() -> str:
    return "shd_" + secrets.token_urlsafe(32)


def generate_signing_secret() -> str:
    return "shs_" + secrets.token_urlsafe(32)


def require_admin(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> None:
    expected = get_settings().admin_token.get_secret_value()
    if credentials is None or not hmac.compare_digest(
        credentials.credentials.encode(), expected.encode()
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="invalid or missing admin token",
            headers={"WWW-Authenticate": "Bearer"},
        )


def require_device(
    session: Annotated[Session, Depends(session_dependency)],
    x_device_key: Annotated[str | None, Header()] = None,
) -> Device:
    if not x_device_key:
        EVENTS_REJECTED.labels(reason="unauthenticated").inc()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "missing X-Device-Key header")
    device = session.scalar(select(Device).where(Device.api_key_hash == hash_key(x_device_key)))
    if device is None:
        EVENTS_REJECTED.labels(reason="unauthenticated").inc()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "unknown device key")
    return device

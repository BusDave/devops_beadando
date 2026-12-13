import logging
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, selectinload

from sensorhub.api.schemas import DeliveryDetail, DeliveryOut, ReplayResult
from sensorhub.api.security import require_admin
from sensorhub.db import session_dependency
from sensorhub.models import Delivery, DeliveryStatus

router = APIRouter(
    prefix="/api/v1/deliveries", tags=["deliveries"], dependencies=[Depends(require_admin)]
)
DB = Annotated[Session, Depends(session_dependency)]
log = logging.getLogger(__name__)

# Only finished-but-failed deliveries can be replayed; succeeded ones are kept as-is
# so a replay can never cause an unintended duplicate notification.
_REPLAYABLE = (DeliveryStatus.dead,)


@router.get("", response_model=list[DeliveryOut])
def list_deliveries(
    session: DB,
    status_: Annotated[DeliveryStatus | None, Query(alias="status")] = None,
    rule_id: uuid.UUID | None = None,
    target_id: uuid.UUID | None = None,
    event_id: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
) -> list[Delivery]:
    stmt = select(Delivery).order_by(Delivery.created_at.desc()).limit(limit)
    if status_ is not None:
        stmt = stmt.where(Delivery.status == status_)
    if rule_id is not None:
        stmt = stmt.where(Delivery.rule_id == rule_id)
    if target_id is not None:
        stmt = stmt.where(Delivery.target_id == target_id)
    if event_id is not None:
        stmt = stmt.where(Delivery.event_id == event_id)
    return list(session.scalars(stmt))


@router.get("/{delivery_id}", response_model=DeliveryDetail)
def get_delivery(delivery_id: uuid.UUID, session: DB) -> Delivery:
    delivery = session.scalar(
        select(Delivery)
        .where(Delivery.id == delivery_id)
        .options(selectinload(Delivery.attempt_log))
    )
    if delivery is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "delivery not found")
    return delivery


def _reset_values() -> dict[str, object]:
    return {
        "status": DeliveryStatus.pending,
        "attempts": 0,
        "next_attempt_at": func.now(),
        "locked_by": None,
        "locked_until": None,
    }


@router.post("/{delivery_id}/replay", response_model=DeliveryOut)
def replay_delivery(delivery_id: uuid.UUID, session: DB) -> Delivery:
    """Re-queue a dead delivery (e.g. after the target has been fixed)."""
    delivery = session.get(Delivery, delivery_id, with_for_update=True)
    if delivery is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "delivery not found")
    if delivery.status not in _REPLAYABLE:
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"only dead deliveries can be replayed (is {delivery.status})"
        )
    for key, value in _reset_values().items():
        setattr(delivery, key, value)
    session.commit()
    session.refresh(delivery)
    log.info("delivery replayed", extra={"delivery_id": str(delivery.id)})
    return delivery


@router.post("/replay", response_model=ReplayResult)
def replay_dead_deliveries(session: DB, target_id: uuid.UUID | None = None) -> ReplayResult:
    """Bulk re-queue every dead delivery, optionally only for one target."""
    stmt = update(Delivery).where(Delivery.status.in_(_REPLAYABLE)).values(**_reset_values())
    if target_id is not None:
        stmt = stmt.where(Delivery.target_id == target_id)
    result = session.execute(stmt)
    session.commit()
    count = result.rowcount  # type: ignore[attr-defined]
    log.info("bulk replay", extra={"replayed": count, "target_id": str(target_id)})
    return ReplayResult(replayed=count)

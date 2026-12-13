import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from sensorhub.api.schemas import TargetCreate, TargetCreated, TargetOut, TargetUpdate
from sensorhub.api.security import generate_signing_secret, require_admin
from sensorhub.db import session_dependency
from sensorhub.models import Target

router = APIRouter(
    prefix="/api/v1/targets", tags=["targets"], dependencies=[Depends(require_admin)]
)
DB = Annotated[Session, Depends(session_dependency)]


@router.post("", status_code=status.HTTP_201_CREATED, response_model=TargetCreated)
def create_target(body: TargetCreate, session: DB) -> TargetCreated:
    secret = body.signing_secret or generate_signing_secret()
    target = Target(name=body.name, kind=body.kind, url=str(body.url), signing_secret=secret)
    session.add(target)
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "target name already exists") from exc
    return TargetCreated(**TargetOut.model_validate(target).model_dump(), signing_secret=secret)


@router.get("", response_model=list[TargetOut])
def list_targets(session: DB) -> list[Target]:
    return list(session.scalars(select(Target).order_by(Target.name)))


@router.get("/{target_id}", response_model=TargetOut)
def get_target(target_id: uuid.UUID, session: DB) -> Target:
    target = session.get(Target, target_id)
    if target is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "target not found")
    return target


@router.patch("/{target_id}", response_model=TargetOut)
def update_target(target_id: uuid.UUID, body: TargetUpdate, session: DB) -> Target:
    target = get_target(target_id, session)
    if body.url is not None:
        target.url = str(body.url)
    if body.enabled is not None:
        target.enabled = body.enabled
    session.commit()
    return target


@router.delete("/{target_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_target(target_id: uuid.UUID, session: DB) -> None:
    target = get_target(target_id, session)
    session.delete(target)
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "target is still used by a rule") from exc

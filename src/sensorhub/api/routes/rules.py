import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from sensorhub.api.schemas import RuleCreate, RuleOut, RuleTestRequest, RuleTestResult, RuleUpdate
from sensorhub.api.security import require_admin
from sensorhub.db import session_dependency
from sensorhub.models import Device, Rule, Target
from sensorhub.rules import evaluate, render_template

router = APIRouter(prefix="/api/v1/rules", tags=["rules"], dependencies=[Depends(require_admin)])
DB = Annotated[Session, Depends(session_dependency)]


def _check_refs(session: Session, target_id: uuid.UUID | None, device_id: uuid.UUID | None) -> None:
    if target_id is not None and session.get(Target, target_id) is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "target_id does not exist")
    if device_id is not None and session.get(Device, device_id) is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "device_id does not exist")


@router.post("", status_code=status.HTTP_201_CREATED, response_model=RuleOut)
def create_rule(body: RuleCreate, session: DB) -> Rule:
    _check_refs(session, body.target_id, body.device_id)
    rule = Rule(**body.model_dump())
    session.add(rule)
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "rule name already exists") from exc
    return rule


@router.post("/test", response_model=RuleTestResult)
def test_rule(body: RuleTestRequest) -> RuleTestResult:
    """Dry-run a condition (and optional template) against a sample payload."""
    matched = evaluate(body.condition, body.payload)
    message = (
        render_template(body.message_template, body.payload) if body.message_template else None
    )
    return RuleTestResult(matched=matched, message=message)


@router.get("", response_model=list[RuleOut])
def list_rules(session: DB) -> list[Rule]:
    return list(session.scalars(select(Rule).order_by(Rule.name)))


@router.get("/{rule_id}", response_model=RuleOut)
def get_rule(rule_id: uuid.UUID, session: DB) -> Rule:
    rule = session.get(Rule, rule_id)
    if rule is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "rule not found")
    return rule


@router.patch("/{rule_id}", response_model=RuleOut)
def update_rule(rule_id: uuid.UUID, body: RuleUpdate, session: DB) -> Rule:
    rule = get_rule(rule_id, session)
    changes = body.model_dump(exclude_unset=True, exclude_none=True)
    _check_refs(session, changes.get("target_id"), None)
    for field, value in changes.items():
        setattr(rule, field, value)
    session.commit()
    return rule


@router.delete("/{rule_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_rule(rule_id: uuid.UUID, session: DB) -> None:
    session.delete(get_rule(rule_id, session))
    session.commit()

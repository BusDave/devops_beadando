import uuid
from datetime import datetime
from typing import Annotated, Any

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, HttpUrl

from sensorhub.models import DeliveryStatus, TargetKind
from sensorhub.rules import RuleSyntaxError, compile_condition

Name = Annotated[str, Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_.\- ]+$")]


def _valid_condition(value: str) -> str:
    try:
        compile_condition(value)
    except RuleSyntaxError as exc:
        raise ValueError(f"invalid condition: {exc}") from exc
    return value


Condition = Annotated[str, Field(min_length=1, max_length=500), AfterValidator(_valid_condition)]
Template = Annotated[str, Field(min_length=1, max_length=2000)]


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ---- devices ------------------------------------------------------------------


class DeviceCreate(BaseModel):
    name: Name


class DeviceOut(ORMModel):
    id: uuid.UUID
    name: str
    last_seen_at: datetime | None
    created_at: datetime


class DeviceCreated(DeviceOut):
    api_key: str = Field(description="Shown only once. Send it in the X-Device-Key header.")


# ---- events -------------------------------------------------------------------


class EventAccepted(BaseModel):
    id: uuid.UUID
    received_at: datetime


class EventOut(ORMModel):
    id: uuid.UUID
    device_id: uuid.UUID
    payload: dict[str, Any]
    received_at: datetime
    processed_at: datetime | None
    matched_rules: int


# ---- targets ------------------------------------------------------------------


class TargetCreate(BaseModel):
    name: Name
    kind: TargetKind = TargetKind.webhook
    url: HttpUrl
    signing_secret: str | None = Field(
        default=None, min_length=16, max_length=128, description="Generated when omitted."
    )


class TargetUpdate(BaseModel):
    url: HttpUrl | None = None
    enabled: bool | None = None


class TargetOut(ORMModel):
    id: uuid.UUID
    name: str
    kind: TargetKind
    url: str
    enabled: bool
    created_at: datetime


class TargetCreated(TargetOut):
    signing_secret: str = Field(description="Shown only once. Used for X-Sensorhub-Signature.")


# ---- rules --------------------------------------------------------------------


class RuleCreate(BaseModel):
    name: Name
    condition: Condition
    message_template: Template
    target_id: uuid.UUID
    device_id: uuid.UUID | None = None
    cooldown_seconds: int = Field(default=0, ge=0, le=86_400)
    enabled: bool = True


class RuleUpdate(BaseModel):
    condition: Condition | None = None
    message_template: Template | None = None
    target_id: uuid.UUID | None = None
    cooldown_seconds: int | None = Field(default=None, ge=0, le=86_400)
    enabled: bool | None = None


class RuleOut(ORMModel):
    id: uuid.UUID
    name: str
    condition: str
    message_template: str
    target_id: uuid.UUID
    device_id: uuid.UUID | None
    cooldown_seconds: int
    enabled: bool
    last_fired_at: datetime | None
    created_at: datetime


class RuleTestRequest(BaseModel):
    condition: Condition
    message_template: Template | None = None
    payload: dict[str, Any]


class RuleTestResult(BaseModel):
    matched: bool
    message: str | None = None


# ---- deliveries ---------------------------------------------------------------


class DeliveryOut(ORMModel):
    id: uuid.UUID
    event_id: uuid.UUID
    rule_id: uuid.UUID
    target_id: uuid.UUID
    status: DeliveryStatus
    attempts: int
    next_attempt_at: datetime
    last_status_code: int | None
    last_error: str | None
    delivered_at: datetime | None
    created_at: datetime


class DeliveryAttemptOut(ORMModel):
    attempt_no: int
    worker_id: str
    started_at: datetime
    duration_ms: float
    status_code: int | None
    error: str | None


class DeliveryDetail(DeliveryOut):
    request_body: dict[str, Any]
    attempt_log: list[DeliveryAttemptOut]


class ReplayResult(BaseModel):
    replayed: int

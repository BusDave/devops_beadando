"""Stage 1: evaluate new events against the rules and enqueue deliveries.

Everything for a batch of events happens in ONE transaction: reading the events,
creating the deliveries and marking the events processed. If the worker crashes
half-way, the transaction rolls back and the events are simply picked up again,
so an event is never "half processed".
"""

import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session, selectinload

from sensorhub.metrics import EVENTS_PROCESSED, RULE_ERRORS, RULE_MATCHES
from sensorhub.models import Delivery, Device, Event, Rule, RuleCooldown, TargetKind
from sensorhub.rules import RuleSyntaxError, evaluate, render_template

log = logging.getLogger(__name__)

DISCORD_MAX_CONTENT = 2000


@dataclass
class EvaluationStats:
    events: int = 0
    fired: int = 0
    suppressed: int = 0
    errors: int = 0
    rule_ids_fired: list[str] = field(default_factory=list)


def build_request_body(
    kind: TargetKind, event: Event, device: Device, rule: Rule, message: str
) -> dict[str, Any]:
    if kind is TargetKind.discord:
        return {"content": message[:DISCORD_MAX_CONTENT]}
    return {
        "event_id": str(event.id),
        "received_at": event.received_at.isoformat(),
        "device": {"id": str(device.id), "name": device.name},
        "rule": {"id": str(rule.id), "name": rule.name},
        "message": message,
        "payload": event.payload,
    }


def template_context(event: Event, device: Device, rule: Rule) -> dict[str, Any]:
    # Payload fields are available directly ({{ temperature }}); the reserved
    # names below always win over payload keys with the same name.
    return {
        **event.payload,
        "device": {"id": str(device.id), "name": device.name},
        "rule": {"id": str(rule.id), "name": rule.name},
        "event": {"id": str(event.id), "received_at": event.received_at.isoformat()},
    }


def process_pending_events(session: Session, batch_size: int) -> EvaluationStats:
    stats = EvaluationStats()
    with session.begin():
        events = list(
            session.scalars(
                select(Event)
                .where(Event.processed_at.is_(None))
                .order_by(Event.received_at)
                .limit(batch_size)
                .with_for_update(skip_locked=True)
            )
        )
        if not events:
            return stats

        # Locking the enabled rules (in a stable order, so no deadlocks) serialises
        # cooldown bookkeeping between workers. Evaluation is cheap; the slow part
        # (HTTP delivery) still runs in parallel.
        rules = list(
            session.scalars(
                select(Rule)
                .where(Rule.enabled.is_(True))
                .order_by(Rule.id)
                .options(selectinload(Rule.target))
                .with_for_update(of=Rule)
            )
        )
        device_ids = {e.device_id for e in events}
        devices = {
            d.id: d for d in session.scalars(select(Device).where(Device.id.in_(device_ids)))
        }
        # Cooldown is tracked per (rule, device): one hot greenhouse must not
        # silence the alert of another one.
        last_fired: dict[tuple[uuid.UUID, uuid.UUID], datetime] = {
            (c.rule_id, c.device_id): c.last_fired_at
            for c in session.scalars(
                select(RuleCooldown).where(RuleCooldown.device_id.in_(device_ids))
            )
        }
        changed: set[tuple[uuid.UUID, uuid.UUID]] = set()

        for event in events:
            device = devices[event.device_id]
            matched = 0
            for rule in rules:
                if rule.device_id is not None and rule.device_id != event.device_id:
                    continue
                try:
                    if not evaluate(rule.condition, event.payload):
                        continue
                except RuleSyntaxError:
                    # Conditions are validated on write, so this means bad data in the DB.
                    stats.errors += 1
                    log.error("rule condition invalid", extra={"rule_id": str(rule.id)})
                    continue
                matched += 1
                key = (rule.id, event.device_id)
                previous = last_fired.get(key)
                if previous is not None and rule.cooldown_seconds > 0:
                    since = (event.received_at - previous).total_seconds()
                    if since < rule.cooldown_seconds:
                        stats.suppressed += 1
                        continue
                if previous is None or event.received_at > previous:
                    last_fired[key] = event.received_at
                    changed.add(key)
                if rule.last_fired_at is None or event.received_at > rule.last_fired_at:
                    rule.last_fired_at = event.received_at
                message = render_template(
                    rule.message_template, template_context(event, device, rule)
                )
                session.add(
                    Delivery(
                        event_id=event.id,
                        rule_id=rule.id,
                        target_id=rule.target_id,
                        request_body=build_request_body(
                            rule.target.kind, event, device, rule, message
                        ),
                        event_received_at=event.received_at,
                    )
                )
                stats.fired += 1
                stats.rule_ids_fired.append(str(rule.id))
            event.matched_rules = matched
            event.processed_at = func.now()
        if changed:
            stmt = pg_insert(RuleCooldown).values(
                [
                    {"rule_id": r, "device_id": d, "last_fired_at": last_fired[(r, d)]}
                    for r, d in sorted(changed)
                ]
            )
            session.execute(
                stmt.on_conflict_do_update(
                    index_elements=["rule_id", "device_id"],
                    set_={"last_fired_at": stmt.excluded.last_fired_at},
                )
            )
        stats.events = len(events)

    # Count only after a successful commit.
    EVENTS_PROCESSED.inc(stats.events)
    RULE_MATCHES.labels("fired").inc(stats.fired)
    RULE_MATCHES.labels("suppressed").inc(stats.suppressed)
    RULE_ERRORS.inc(stats.errors)
    if stats.fired or stats.suppressed:
        log.info(
            "events evaluated",
            extra={"events": stats.events, "fired": stats.fired, "suppressed": stats.suppressed},
        )
    return stats

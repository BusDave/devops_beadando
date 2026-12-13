"""A controllable webhook receiver for demos, tests and failure injection.

Run: ``uvicorn sensorhub.tools.mock_receiver:app --port 8080``

* ``POST /hook``        receives deliveries (verifies the HMAC signature when
                        ``MOCK_SIGNING_SECRET`` is set, de-duplicates by delivery id)
* ``POST /control``     ``{"mode": "ok"|"fail"|"slow"|"flaky",
                          "fail_rate": 0.5, "delay_seconds": 10}``
* ``GET  /received``    what has been received so far
* ``DELETE /received``  reset
"""

import asyncio
import hashlib
import hmac
import json
import os
import random
import threading
from collections import deque
from typing import Any, Literal

from fastapi import FastAPI, Request, Response
from pydantic import BaseModel, Field

Mode = Literal["ok", "fail", "slow", "flaky"]


class Control(BaseModel):
    mode: Mode = "ok"
    fail_rate: float = Field(default=0.5, ge=0, le=1)
    delay_seconds: float = Field(default=10.0, ge=0, le=120)


class _State:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.control = Control(mode=os.environ.get("MOCK_MODE", "ok"))  # type: ignore[arg-type]
        self.received: deque[dict[str, Any]] = deque(maxlen=500)
        self.seen_ids: set[str] = set()
        self.duplicates = 0
        self.invalid_signatures = 0
        self.rejected = 0


state = _State()
app = FastAPI(title="SensorHub mock receiver")


def _verify(secret: str, request: Request, body: bytes) -> bool:
    timestamp = request.headers.get("x-sensorhub-timestamp", "")
    signature = request.headers.get("x-sensorhub-signature", "")
    expected = hmac.new(secret.encode(), timestamp.encode() + b"." + body, hashlib.sha256)
    return hmac.compare_digest(signature, "sha256=" + expected.hexdigest())


@app.post("/hook")
async def hook(request: Request) -> Response:
    body = await request.body()
    control = state.control
    if control.mode == "slow":
        await asyncio.sleep(control.delay_seconds)
    if control.mode == "fail" or (
        control.mode == "flaky" and random.random() < control.fail_rate  # noqa: S311
    ):
        with state.lock:
            state.rejected += 1
        return Response("simulated failure", status_code=503)

    secret = os.environ.get("MOCK_SIGNING_SECRET")
    if secret and not _verify(secret, request, body):
        with state.lock:
            state.invalid_signatures += 1
        return Response("invalid signature", status_code=401)

    delivery_id = request.headers.get("x-sensorhub-delivery", "")
    try:
        parsed: Any = json.loads(body)
    except ValueError:
        parsed = None
    with state.lock:
        if delivery_id in state.seen_ids:
            # At-least-once delivery: a duplicate is acknowledged but not re-processed.
            state.duplicates += 1
            return Response(status_code=200)
        state.seen_ids.add(delivery_id)
        state.received.append(
            {
                "delivery_id": delivery_id,
                "attempt": request.headers.get("x-sensorhub-attempt"),
                "body": parsed,
            }
        )
    return Response(status_code=204)


@app.post("/control")
def set_control(control: Control) -> Control:
    state.control = control
    return control


@app.get("/received")
def received() -> dict[str, Any]:
    with state.lock:
        return {
            "count": len(state.received),
            "duplicates": state.duplicates,
            "invalid_signatures": state.invalid_signatures,
            "rejected": state.rejected,
            "mode": state.control.mode,
            "items": list(state.received),
        }


@app.delete("/received", status_code=204)
def reset() -> None:
    with state.lock:
        state.received.clear()
        state.seen_ids.clear()
        state.duplicates = state.invalid_signatures = state.rejected = 0


@app.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok"}

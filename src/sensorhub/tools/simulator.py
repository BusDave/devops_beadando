"""Greenhouse sensor simulator: bootstraps demo config and streams readings.

Environment:
  SENSORHUB_API_URL       default http://localhost:8000
  SENSORHUB_ADMIN_TOKEN   needed for bootstrapping devices / targets / rules
  SIM_DEVICES             number of simulated devices (default 3)
  SIM_INTERVAL_SECONDS    seconds between readings per device (default 2)
  SIM_TARGET_URL          where the demo rules deliver (default mock receiver)
  SIM_TARGET_SECRET       signing secret for that target (must match the receiver)
  SIM_MAX_EVENTS          stop after this many events (0 = run forever)
"""

import logging
import os
import random
import signal
import threading
import time
from dataclasses import dataclass
from typing import Any

import httpx

from sensorhub.logs import setup_logging

log = logging.getLogger("sensorhub.simulator")

DEMO_RULES = [
    {
        "name": "greenhouse-too-hot",
        "condition": "temperature > 32",
        "message_template": "🔥 {{ device.name }}: {{ temperature }} °C (humidity {{ humidity }}%)",
        "cooldown_seconds": 30,
    },
    {
        "name": "greenhouse-too-dry",
        "condition": "humidity < 25 and not irrigation_on",
        "message_template": "💧 {{ device.name }} is dry: {{ humidity }}%",
        "cooldown_seconds": 60,
    },
    {
        "name": "door-left-open",
        "condition": 'door == "open"',
        "message_template": "🚪 Door open at {{ device.name }}",
        "cooldown_seconds": 120,
    },
]


@dataclass
class SimDevice:
    name: str
    key: str
    temperature: float = 24.0
    humidity: float = 50.0

    def reading(self, rng: random.Random) -> dict[str, Any]:
        self.temperature = min(40.0, max(10.0, self.temperature + rng.uniform(-1.2, 1.4)))
        self.humidity = min(90.0, max(10.0, self.humidity + rng.uniform(-3, 3)))
        return {
            "temperature": round(self.temperature, 1),
            "humidity": round(self.humidity, 1),
            "irrigation_on": self.humidity < 30 and rng.random() < 0.5,
            "door": "open" if rng.random() < 0.02 else "closed",
        }


class Bootstrapper:
    def __init__(self, client: httpx.Client, admin_token: str) -> None:
        self.client = client
        self.headers = {"authorization": f"Bearer {admin_token}"}

    def _find(self, path: str, name: str) -> dict[str, Any]:
        items = self.client.get(path, headers=self.headers).raise_for_status().json()
        return next(i for i in items if i["name"] == name)

    def device(self, name: str) -> SimDevice:
        resp = self.client.post("/api/v1/devices", json={"name": name}, headers=self.headers)
        if resp.status_code == 409:
            # Keys are only shown once, so an existing device gets a fresh key.
            existing = self._find("/api/v1/devices", name)
            resp = self.client.post(
                f"/api/v1/devices/{existing['id']}/rotate-key", headers=self.headers
            )
        data = resp.raise_for_status().json()
        return SimDevice(name=name, key=data["api_key"])

    def target(self, url: str, secret: str | None) -> str:
        body: dict[str, Any] = {"name": "demo-receiver", "url": url}
        if secret:
            body["signing_secret"] = secret
        resp = self.client.post("/api/v1/targets", json=body, headers=self.headers)
        if resp.status_code == 409:
            return str(self._find("/api/v1/targets", "demo-receiver")["id"])
        return str(resp.raise_for_status().json()["id"])

    def rules(self, target_id: str) -> None:
        for rule in DEMO_RULES:
            resp = self.client.post(
                "/api/v1/rules", json={**rule, "target_id": target_id}, headers=self.headers
            )
            if resp.status_code != 409:
                resp.raise_for_status()


def wait_for_api(client: httpx.Client, timeout: float = 120) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if client.get("/readyz").status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(2)
    raise SystemExit("API did not become ready in time")


def main() -> None:
    setup_logging("simulator", os.environ.get("LOG_LEVEL", "INFO"))
    api_url = os.environ.get("SENSORHUB_API_URL", "http://localhost:8000")
    admin_token = os.environ.get("SENSORHUB_ADMIN_TOKEN")
    n_devices = int(os.environ.get("SIM_DEVICES", "3"))
    interval = float(os.environ.get("SIM_INTERVAL_SECONDS", "2"))
    max_events = int(os.environ.get("SIM_MAX_EVENTS", "0"))
    target_url = os.environ.get("SIM_TARGET_URL", "http://mock-receiver:8080/hook")
    target_secret = os.environ.get("SIM_TARGET_SECRET")
    if not admin_token:
        raise SystemExit("SENSORHUB_ADMIN_TOKEN is required")

    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    rng = random.Random()

    with httpx.Client(base_url=api_url, timeout=10) as client:
        wait_for_api(client)
        boot = Bootstrapper(client, admin_token)
        devices = [boot.device(f"greenhouse-{i + 1}") for i in range(n_devices)]
        boot.rules(boot.target(target_url, target_secret))
        log.info("bootstrap done", extra={"devices": [d.name for d in devices]})

        sent = 0
        while not stop.is_set() and (max_events == 0 or sent < max_events):
            for device in devices:
                reading = device.reading(rng)
                try:
                    resp = client.post(
                        "/api/v1/events", json=reading, headers={"x-device-key": device.key}
                    )
                    log.info(
                        "reading sent",
                        extra={"device": device.name, "status": resp.status_code, **reading},
                    )
                except httpx.HTTPError as exc:
                    # The API being down is part of the failure demos: keep going.
                    log.warning("send failed", extra={"device": device.name, "error": str(exc)})
                sent += 1
            stop.wait(interval)


if __name__ == "__main__":
    main()

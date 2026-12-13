"""Shared fixtures.

Integration tests need PostgreSQL. By default a throw-away container is started
with testcontainers; set SENSORHUB_TEST_DATABASE_URL to use an existing database
instead (CI service container, docker compose).
"""

import os
import socket
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

# Settings are read from the environment, so set test values before any import.
os.environ.setdefault("SENSORHUB_ADMIN_TOKEN", "test-admin-token")
os.environ.setdefault("SENSORHUB_LOG_LEVEL", "WARNING")

ROOT = Path(__file__).resolve().parents[1]
ADMIN = {"authorization": "Bearer test-admin-token"}


@pytest.fixture(scope="session")
def database_url() -> Iterator[str]:
    url = os.environ.get("SENSORHUB_TEST_DATABASE_URL")
    if url:
        yield url
        return
    from testcontainers.postgres import PostgresContainer

    with PostgresContainer("postgres:17-alpine", driver="psycopg") as pg:
        yield pg.get_connection_url()


@pytest.fixture(scope="session")
def migrated_db(database_url: str) -> str:
    from alembic import command
    from alembic.config import Config

    from sensorhub import db

    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", database_url)
    command.upgrade(cfg, "head")
    db.init_engine(database_url)
    return database_url


@pytest.fixture
def clean_db(migrated_db: str) -> Iterator[None]:
    from sqlalchemy import text

    from sensorhub import db

    yield
    with db.get_engine().begin() as conn:
        conn.execute(
            text(
                "TRUNCATE delivery_attempts, deliveries, events, rule_cooldowns, rules, "
                "targets, devices RESTART IDENTITY CASCADE"
            )
        )


@pytest.fixture
def client(clean_db: None) -> Iterator["TestClient"]:  # noqa: F821
    from fastapi.testclient import TestClient

    from sensorhub.api.main import create_app

    with TestClient(create_app(init_db=False)) as test_client:
        yield test_client


@pytest.fixture
def admin() -> dict[str, str]:
    return dict(ADMIN)


# ---------------------------------------------------------------- mock receiver


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@pytest.fixture(scope="session")
def receiver_server() -> Iterator[str]:
    """The real mock receiver served over real HTTP in a background thread."""
    import uvicorn

    from sensorhub.tools.mock_receiver import app

    port = _free_port()
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", lifespan="off")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.time() + 10
    while not server.started:
        if time.time() > deadline:
            raise RuntimeError("mock receiver did not start")
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=5)


@pytest.fixture
def receiver(receiver_server: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    import httpx

    monkeypatch.setenv("MOCK_SIGNING_SECRET", "test-signing-secret-0123456789")
    httpx.delete(f"{receiver_server}/received")
    httpx.post(f"{receiver_server}/control", json={"mode": "ok"})
    yield receiver_server
    httpx.post(f"{receiver_server}/control", json={"mode": "ok"})

"""Migrations must be reversible (rollback strategy) and match the ORM models."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url

pytestmark = pytest.mark.integration

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def scratch_db(database_url: str) -> Iterator[str]:
    """A separate, empty database so the shared test schema is not touched."""
    admin_engine = create_engine(database_url, isolation_level="AUTOCOMMIT")
    with admin_engine.connect() as conn:
        conn.execute(text("DROP DATABASE IF EXISTS migration_check"))
        conn.execute(text("CREATE DATABASE migration_check"))
    url = make_url(database_url).set(database="migration_check")
    yield url.render_as_string(hide_password=False)
    with admin_engine.connect() as conn:
        conn.execute(text("DROP DATABASE IF EXISTS migration_check WITH (FORCE)"))
    admin_engine.dispose()


def _config(url: str) -> Config:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", url)
    return cfg


def test_upgrade_downgrade_upgrade(scratch_db: str) -> None:
    cfg = _config(scratch_db)
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "base")
    engine = create_engine(scratch_db)
    assert set(inspect(engine).get_table_names()) == {"alembic_version"}
    command.upgrade(cfg, "head")
    assert "deliveries" in inspect(engine).get_table_names()
    engine.dispose()


def test_models_match_migrations(scratch_db: str) -> None:
    cfg = _config(scratch_db)
    command.upgrade(cfg, "head")
    command.check(cfg)  # raises if autogenerate would produce a new migration


def test_migrate_entrypoint_upgrades_then_is_idempotent(scratch_db: str) -> None:
    from sensorhub.migrate import run

    config = ROOT / "alembic.ini"
    assert run(scratch_db, config) == "upgraded"
    assert run(scratch_db, config) == "up_to_date"


def test_migrate_entrypoint_tolerates_newer_database(scratch_db: str) -> None:
    """Rollback scenario: a newer release already migrated the DB further."""
    from sensorhub.migrate import run

    config = ROOT / "alembic.ini"
    run(scratch_db, config)
    engine = create_engine(scratch_db)
    with engine.begin() as conn:
        conn.execute(text("UPDATE alembic_version SET version_num = '9999_from_the_future'"))
    assert run(scratch_db, config) == "skipped_db_ahead"
    with engine.connect() as conn:  # nothing was downgraded or touched
        assert conn.scalar(text("SELECT version_num FROM alembic_version")) == (
            "9999_from_the_future"
        )
    engine.dispose()

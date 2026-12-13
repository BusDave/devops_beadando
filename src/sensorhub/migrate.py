"""Database migration entrypoint used by deployments: ``python -m sensorhub.migrate``.

Rollback-safe: if the database is already at a revision this release does not
know (i.e. a NEWER release migrated it and we are now rolling back), it does
not fail and does not downgrade. Migrations follow expand/contract
(docs/adr/0006-migrations-and-rollback.md), so an older release keeps working
on a newer schema; destructive "contract" steps ship only in a later release.
"""

import logging
import os
import sys
import time
from pathlib import Path
from typing import Literal

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError

from sensorhub.db import CONNECT_ARGS
from sensorhub.logs import setup_logging

log = logging.getLogger("sensorhub.migrate")

Outcome = Literal["upgraded", "up_to_date", "skipped_db_ahead"]


def _config(url: str, config_path: str | Path) -> Config:
    cfg = Config(str(config_path))
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    return cfg


def run(url: str, config_path: str | Path = "alembic.ini", wait_seconds: float = 60) -> Outcome:
    cfg = _config(url, config_path)
    script = ScriptDirectory.from_config(cfg)
    known = {rev.revision for rev in script.walk_revisions()}
    head = script.get_current_head()

    engine = create_engine(url, connect_args=CONNECT_ARGS)
    deadline = time.monotonic() + wait_seconds
    while True:
        try:
            with engine.connect() as conn:
                current = set(MigrationContext.configure(conn).get_current_heads())
            break
        except OperationalError:
            if time.monotonic() > deadline:
                raise
            log.warning("database not reachable yet, retrying")
            time.sleep(2)
    engine.dispose()

    unknown = current - known
    if unknown:
        log.warning(
            "database is ahead of this release; skipping migrations (rollback scenario)",
            extra={"db_revisions": sorted(current), "release_head": head},
        )
        return "skipped_db_ahead"
    if current == {head}:
        log.info("database schema up to date", extra={"revision": head})
        return "up_to_date"
    log.info("upgrading database", extra={"from": sorted(current), "to": head})
    command.upgrade(cfg, "head")
    log.info("database upgraded", extra={"revision": head})
    return "upgraded"


def main() -> None:
    setup_logging("migrate", os.environ.get("SENSORHUB_LOG_LEVEL", "INFO"))
    url = os.environ.get("SENSORHUB_DATABASE_URL")
    if not url:
        sys.exit("SENSORHUB_DATABASE_URL is not set")
    run(url, os.environ.get("ALEMBIC_CONFIG", "alembic.ini"))


if __name__ == "__main__":
    main()

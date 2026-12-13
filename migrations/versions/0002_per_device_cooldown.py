"""per-device rule cooldown

Expand-only change: adds a table, touches no existing column. The previous
application version keeps working on this schema, so the release can be rolled
back without rolling back the database (see docs/adr/0006-migrations-and-rollback.md).

Revision ID: 0002_per_device_cooldown
Revises: ee3854f0cd24
Create Date: 2026-12-13
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002_per_device_cooldown"
down_revision: str | None = "ee3854f0cd24"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "rule_cooldowns",
        sa.Column("rule_id", sa.UUID(), nullable=False),
        sa.Column("device_id", sa.UUID(), nullable=False),
        sa.Column("last_fired_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["device_id"], ["devices.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["rule_id"], ["rules.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("rule_id", "device_id"),
    )
    # Data migration: device-scoped rules keep their cooldown state.
    op.execute(
        """
        INSERT INTO rule_cooldowns (rule_id, device_id, last_fired_at)
        SELECT id, device_id, last_fired_at FROM rules
        WHERE device_id IS NOT NULL AND last_fired_at IS NOT NULL
        """
    )


def downgrade() -> None:
    op.drop_table("rule_cooldowns")

"""add stream_gaps table

Revision ID: b4e8d1f6a237
Revises: a9d3f5b7c126
Create Date: 2026-10-28 00:00:00.000000

Adds ``stream_gaps``: one row per period a live stream was disconnected
(written on reconnect). Used today for the liquidation stream, whose data
Binance never replays, so a gap means unknown rather than quiet.

No foreign keys, plain low-volume table.
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b4e8d1f6a237"
down_revision: str | Sequence[str] | None = "a9d3f5b7c126"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS stream_gaps (
            stream      VARCHAR(32)  NOT NULL,
            started_ms  BIGINT       NOT NULL,
            ended_ms    BIGINT       NOT NULL,
            reason      VARCHAR(200) NOT NULL DEFAULT '',
            PRIMARY KEY (stream, started_ms)
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS stream_gaps")
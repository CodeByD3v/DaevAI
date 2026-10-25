"""add collection_runs table

Revision ID: e7a4c9d2b581
Revises: d5f2b7a9c314
Create Date: 2026-10-25 00:00:00.000000

Adds ``collection_runs``: one row per process run of the collector, with
network (mainnet/testnet), code version, start/end and a heartbeat. Lets
research tell an app outage (gap between runs) from a real data hole
(gap inside a run) and keeps testnet data identifiable.

Plain table, no foreign keys. Written by storage/run_log.py. Existing
data needs no backfill -- runs before this migration simply have no row.
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e7a4c9d2b581"
down_revision: str | Sequence[str] | None = "d5f2b7a9c314"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS collection_runs (
            run_id             VARCHAR(36)   NOT NULL,
            network            VARCHAR(16)   NOT NULL,
            environment        VARCHAR(16)   NOT NULL DEFAULT '',
            code_version       VARCHAR(64)   NOT NULL DEFAULT '',
            host               VARCHAR(128)  NOT NULL DEFAULT '',
            started_ms         BIGINT        NOT NULL,
            last_heartbeat_ms  BIGINT        NOT NULL,
            ended_ms           BIGINT,
            end_reason         VARCHAR(16)   NOT NULL DEFAULT '',
            PRIMARY KEY (run_id)
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_collection_runs_started_ms "
        "ON collection_runs (started_ms)"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS collection_runs")
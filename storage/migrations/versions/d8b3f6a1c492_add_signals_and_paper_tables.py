"""add signals, signal_outcomes and paper_state tables

Revision ID: d8b3f6a1c492
Revises: c7a2e9f4b158
Create Date: 2026-11-15 00:00:00.000000

Phase 4 (paper trading):

* ``signals``         one row per strategy proposal (entry reference, stop, target, expiry, status)
* ``signal_outcomes`` what later happened to a signal, with where the verdict came from
* ``paper_state``     the paper ledger as one JSON document, so open paper positions survive a restart

Nothing here is touched by the collector, so applying it is safe on a running server (it only creates
tables). No foreign keys, same convention as the other tables.
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d8b3f6a1c492"
down_revision: str | Sequence[str] | None = "c7a2e9f4b158"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS signals (
            signal_id      VARCHAR(64)      PRIMARY KEY,
            symbol         VARCHAR(32)      NOT NULL,
            timeframe      VARCHAR(8)       NOT NULL,
            strategy_name  VARCHAR(64)      NOT NULL,
            direction      VARCHAR(8)       NOT NULL,
            created_ms     BIGINT           NOT NULL,
            ref_price      NUMERIC(38, 10)  NOT NULL,
            stop_loss      NUMERIC(38, 10)  NOT NULL,
            take_profit    NUMERIC(38, 10),
            max_bars       INTEGER,
            expiry_ms      BIGINT,
            confidence     DOUBLE PRECISION NOT NULL DEFAULT 1.0,
            rationale      VARCHAR(400)     NOT NULL DEFAULT '',
            status         VARCHAR(16)      NOT NULL DEFAULT 'NEW',
            reason         VARCHAR(64)      NOT NULL DEFAULT ''
        )
        """
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_signals_symbol ON signals (symbol)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_signals_created_ms ON signals (created_ms)")
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS signal_outcomes (
            signal_id            VARCHAR(64)      PRIMARY KEY,
            outcome              VARCHAR(16)      NOT NULL,
            entry_price          NUMERIC(38, 10),
            entry_ms             BIGINT,
            exit_price           NUMERIC(38, 10),
            exit_ms              BIGINT,
            net_pnl              NUMERIC(38, 10),
            r_multiple           DOUBLE PRECISION,
            fees                 NUMERIC(38, 10),
            funding              NUMERIC(38, 10),
            verification_source  VARCHAR(24)      NOT NULL,
            resolved_ms          BIGINT           NOT NULL
        )
        """
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS paper_state (
            key         VARCHAR(32) PRIMARY KEY,
            value       TEXT        NOT NULL,
            updated_ms  BIGINT      NOT NULL
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS paper_state")
    op.execute("DROP TABLE IF EXISTS signal_outcomes")
    op.execute("DROP INDEX IF EXISTS ix_signals_created_ms")
    op.execute("DROP INDEX IF EXISTS ix_signals_symbol")
    op.execute("DROP TABLE IF EXISTS signals")
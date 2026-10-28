"""add liquidations table

Revision ID: a9d3f5b7c126
Revises: f2c6e8b1d493
Create Date: 2026-10-28 00:00:00.000000

Adds ``liquidations``: forced-liquidation orders from Binance's
``!forceOrder@arr`` stream (a snapshot feed -- at most one per symbol per
1000 ms -- so counts are a lower bound).

No foreign key to ``symbols`` on purpose: a brand-new listing can
liquidate before the next symbols refresh, and a foreign-key violation
must never reject a batch during a volatile market. Plain table (low
volume). Price/quantity columns are NUMERIC(38, 10) like the rest.
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a9d3f5b7c126"
down_revision: str | Sequence[str] | None = "f2c6e8b1d493"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS liquidations (
            symbol           VARCHAR(32)     NOT NULL,
            trade_time_ms    BIGINT          NOT NULL,
            side             VARCHAR(4)      NOT NULL,
            order_type       VARCHAR(16)     NOT NULL DEFAULT '',
            time_in_force    VARCHAR(8)      NOT NULL DEFAULT '',
            quantity         NUMERIC(38, 10) NOT NULL,
            price            NUMERIC(38, 10) NOT NULL,
            avg_price        NUMERIC(38, 10) NOT NULL,
            status           VARCHAR(16)     NOT NULL DEFAULT '',
            last_filled_qty  NUMERIC(38, 10) NOT NULL,
            filled_qty       NUMERIC(38, 10) NOT NULL,
            PRIMARY KEY (symbol, trade_time_ms, side)
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_liquidations_trade_time_ms "
        "ON liquidations (trade_time_ms)"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS liquidations")
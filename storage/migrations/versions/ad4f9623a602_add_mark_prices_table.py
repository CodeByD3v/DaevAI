"""add mark_prices and mark_price_klines tables

Revision ID: ad4f9623a602
Revises: 9b6a9467dc07
Create Date: 2026-10-20 00:00:00.000000

Adds ``mark_prices``: Binance Mark Price / Index Price snapshots, kept
as its own series separate from ``candles``/``trades`` (both of which
carry Last/traded price). Mark Price is what Binance's margin and
liquidation engine uses, so Risk/Portfolio/backtest phases need it
independently -- see docs/DESIGN.md §9.

Plain (non-partitioned) table, same tier as ``funding_rates`` /
``open_interest``. Revisit partitioning if the ~3s WebSocket array
stream across ~400 symbols (~11M rows/day) proves too heavy -- the
partition helpers in storage/partitions.py already support adding it.
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "ad4f9623a602"
down_revision: str | Sequence[str] | None = "9b6a9467dc07"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS mark_prices (
            symbol                  VARCHAR(32)      NOT NULL,
            timestamp_ms            BIGINT           NOT NULL,
            mark_price              NUMERIC(24, 10)  NOT NULL,
            index_price             NUMERIC(24, 10)  NOT NULL DEFAULT 0,
            estimated_settle_price  NUMERIC(24, 10)  NOT NULL DEFAULT 0,
            PRIMARY KEY (symbol, timestamp_ms)
        )
        """
    )


    op.execute(
        """
        CREATE TABLE IF NOT EXISTS mark_price_klines (
            symbol          VARCHAR(32)      NOT NULL,
            timeframe       VARCHAR(8)       NOT NULL,
            open_time_ms    BIGINT           NOT NULL,
            open            NUMERIC(24, 10)  NOT NULL,
            high            NUMERIC(24, 10)  NOT NULL,
            low             NUMERIC(24, 10)  NOT NULL,
            close           NUMERIC(24, 10)  NOT NULL,
            PRIMARY KEY (symbol, timeframe, open_time_ms)
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS mark_price_klines")
    op.execute("DROP TABLE IF EXISTS mark_prices")
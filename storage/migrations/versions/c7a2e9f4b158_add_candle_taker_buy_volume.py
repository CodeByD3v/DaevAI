"""add taker-buy volume columns to candles

Revision ID: c7a2e9f4b158
Revises: b4e8d1f6a237
Create Date: 2026-11-12 00:00:00.000000

Adds ``taker_buy_volume`` and ``taker_buy_quote_volume`` to ``candles``
(buy-side = aggressive buyers; sell-side = volume - taker_buy_volume).
Binance returns both in every kline, so history can be backfilled.

The columns are NULLABLE with no default: NULL means "unknown" (rows
stored before this migration, or a bar built from a partly unknown set of
1m candles), never 0. Adding a nullable column without a default is a
metadata-only change in Postgres, so it is instant even on a large
partitioned table, and it applies to every existing partition. Old rows
are filled with ``tools/backfill_history.py --overwrite --start ...``.
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c7a2e9f4b158"
down_revision: str | Sequence[str] | None = "b4e8d1f6a237"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NEW_COLUMNS = ("taker_buy_volume", "taker_buy_quote_volume")


def upgrade() -> None:
    for name in NEW_COLUMNS:
        op.execute(f"ALTER TABLE candles ADD COLUMN IF NOT EXISTS {name} NUMERIC(38, 10)")


def downgrade() -> None:
    for name in NEW_COLUMNS:
        op.execute(f"ALTER TABLE candles DROP COLUMN IF EXISTS {name}")
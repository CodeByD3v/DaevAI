"""widen numeric columns to NUMERIC(38, 10)

Revision ID: c3e8a1f5d927
Revises: ad4f9623a602
Create Date: 2026-10-22 00:00:00.000000

Widens all price and quantity columns from NUMERIC(24, 10) to NUMERIC(38, 10)
to prevent numeric field overflow on high-supply tokens (e.g. DOGE, PEPE, SHIB)
whose open interest and trade volumes exceed 10^14 units.
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "c3e8a1f5d927"
down_revision: str | Sequence[str] | None = "ad4f9623a602"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

WIDENED_COLUMNS: dict[str, list[str]] = {
    "candles": ["open", "high", "low", "close", "volume", "quote_volume"],
    "trades": ["price", "quantity"],
    "open_interest": ["open_interest", "open_interest_value"],
    "mark_prices": ["mark_price", "index_price", "estimated_settle_price"],
    "mark_price_klines": ["open", "high", "low", "close"],
}


def upgrade() -> None:
    for table, columns in WIDENED_COLUMNS.items():
        clauses = ", ".join(f"ALTER COLUMN {col} TYPE NUMERIC(38, 10)" for col in columns)
        op.execute(f"ALTER TABLE {table} {clauses}")


def downgrade() -> None:
    for table, columns in WIDENED_COLUMNS.items():
        clauses = ", ".join(f"ALTER COLUMN {col} TYPE NUMERIC(24, 10)" for col in columns)
        op.execute(f"ALTER TABLE {table} {clauses}")

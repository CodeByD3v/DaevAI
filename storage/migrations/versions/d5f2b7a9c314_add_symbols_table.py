"""add symbols reference table

Revision ID: d5f2b7a9c314
Revises: c3e8a1f5d927
Create Date: 2026-10-24 00:00:00.000000

Adds ``symbols``: one row per symbol ever seen in Binance's exchangeInfo,
with quote asset, contract type, status and listing/delivery dates. It is
the reference table for every other table's ``symbol`` column -- lets
research filter "USDT perpetuals only" without guessing from names like
``BTCUSDT_261225``, and keeps delisted symbols identifiable (frozen
``last_seen_ms``) so training/backtests can avoid survivorship bias.

Plain table, no foreign keys (same convention as the other tables).
Populated by StorageService from SymbolsRefreshedEvent on every
symbol-registry refresh (~15 min). Existing data needs no backfill: the
first refresh after upgrading fills the table.
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d5f2b7a9c314"
down_revision: str | Sequence[str] | None = "c3e8a1f5d927"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS symbols (
            symbol               VARCHAR(32)   NOT NULL,
            base_asset           VARCHAR(32)   NOT NULL,
            quote_asset          VARCHAR(32)   NOT NULL,
            margin_asset         VARCHAR(32)   NOT NULL DEFAULT '',
            contract_type        VARCHAR(32)   NOT NULL DEFAULT '',
            status               VARCHAR(32)   NOT NULL DEFAULT '',
            underlying_type      VARCHAR(32)   NOT NULL DEFAULT '',
            underlying_sub_type  VARCHAR(128)  NOT NULL DEFAULT '',
            onboard_date_ms      BIGINT,
            delivery_date_ms     BIGINT,
            first_seen_ms        BIGINT        NOT NULL,
            last_seen_ms         BIGINT        NOT NULL,
            PRIMARY KEY (symbol)
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS symbols")
"""add funding_settlements table

Revision ID: c5d9a3e7f128
Revises: f4a1c9d2e730
Create Date: 2026-12-03 00:00:00.000000

Adds ``funding_settlements``: one exact settled funding rate per symbol per
settlement time and source (mainnet/testnet are separate keys), loaded from ``/fapi/v1/fundingRate`` by tools/backfill_funding.py.
The existing ``funding_rates`` snapshot table is untouched. Plain table, no
foreign keys, additive only. The downgrade refuses to drop a non-empty table so
no history is deleted automatically.
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c5d9a3e7f128"
down_revision: str | Sequence[str] | None = "f4a1c9d2e730"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS funding_settlements (
            symbol        VARCHAR(32)    NOT NULL,
            settlement_ms BIGINT         NOT NULL,
            source        VARCHAR(32)    NOT NULL,
            rate          NUMERIC(12,10) NOT NULL,
            mark_price    NUMERIC(38,10),
            observed_ms   BIGINT         NOT NULL,
            PRIMARY KEY (symbol, settlement_ms, source)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS funding_settlement_issues (
            symbol        VARCHAR(32)  NOT NULL,
            settlement_ms BIGINT       NOT NULL,
            source        VARCHAR(32)  NOT NULL,
            kind          VARCHAR(16)  NOT NULL,
            detail        VARCHAR(200) NOT NULL,
            observed_ms   BIGINT       NOT NULL,
            PRIMARY KEY (symbol, settlement_ms, source, kind)
        )
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DO $$
        DECLARE n bigint;
        BEGIN
            IF to_regclass('funding_settlements') IS NOT NULL THEN
                SELECT count(*) INTO n FROM funding_settlements;
                IF n > 0 THEN
                    RAISE EXCEPTION
                        'cannot downgrade: funding_settlements holds % rows; export them first '
                        '(no data is deleted automatically)', n;
                END IF;
            END IF;
            IF to_regclass('funding_settlement_issues') IS NOT NULL THEN
                SELECT count(*) INTO n FROM funding_settlement_issues;
                IF n > 0 THEN
                    RAISE EXCEPTION
                        'cannot downgrade: funding_settlement_issues holds % rows; export them first '
                        '(no data is deleted automatically)', n;
                END IF;
            END IF;
        END $$;
        """
    )
    op.execute("DROP TABLE IF EXISTS funding_settlement_issues")
    op.execute("DROP TABLE IF EXISTS funding_settlements")

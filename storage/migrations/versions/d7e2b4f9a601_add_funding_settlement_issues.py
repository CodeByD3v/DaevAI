"""add funding_settlement_issues table

Revision ID: d7e2b4f9a601
Revises: c5d9a3e7f128
Create Date: 2026-12-06 00:00:00.000000

Adds ``funding_settlement_issues``: unresolved funding evidence that could not be stored as a regular
settlement (an offered row that conflicts with a stored row or with another row in the same API page, or a
``Special`` rate). Strict research treats a symbol with an issue in its exposure window as unsupported.
Additive only: ``funding_settlements`` (revision c5d9a3e7f128, already merged) and every other table are
untouched. The downgrade refuses to drop a non-empty table so no evidence is deleted automatically.
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d7e2b4f9a601"
down_revision: str | Sequence[str] | None = "c5d9a3e7f128"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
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

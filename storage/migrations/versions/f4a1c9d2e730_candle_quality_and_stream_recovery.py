"""add explicit candle quality and stream recovery metadata

Revision ID: f4a1c9d2e730
Revises: d8b3f6a1c492
Create Date: 2026-11-26

Existing candles are UNKNOWN until refetched from Binance. New stream-gap
columns are additive and retain all prior rows.
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "f4a1c9d2e730"
down_revision: str | Sequence[str] | None = "d8b3f6a1c492"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("ALTER TABLE candles ADD COLUMN IF NOT EXISTS quality VARCHAR(12) NOT NULL DEFAULT 'UNKNOWN'")
    op.execute("ALTER TABLE candles ADD COLUMN IF NOT EXISTS expected_count INTEGER")
    op.execute("ALTER TABLE candles ADD COLUMN IF NOT EXISTS received_count INTEGER")
    op.execute("ALTER TABLE candles ADD COLUMN IF NOT EXISTS provenance VARCHAR(24) NOT NULL DEFAULT 'UNKNOWN'")
    op.execute("ALTER TABLE candles ADD COLUMN IF NOT EXISTS recovered BOOLEAN NOT NULL DEFAULT FALSE")

    op.execute("ALTER TABLE stream_gaps ADD COLUMN IF NOT EXISTS connection_id VARCHAR(64) NOT NULL DEFAULT ''")
    op.execute("ALTER TABLE stream_gaps ADD COLUMN IF NOT EXISTS recoverable BOOLEAN NOT NULL DEFAULT FALSE")
    op.execute(
        "ALTER TABLE stream_gaps ADD COLUMN IF NOT EXISTS recovery_status VARCHAR(24) "
        "NOT NULL DEFAULT 'NOT_RECOVERABLE'"
    )
    op.execute("ALTER TABLE stream_gaps DROP CONSTRAINT IF EXISTS stream_gaps_pkey")
    op.execute(
        "ALTER TABLE stream_gaps ADD CONSTRAINT stream_gaps_pkey "
        "PRIMARY KEY (stream, connection_id, started_ms)"
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_stream_gaps_started_ms ON stream_gaps (started_ms)")


def downgrade() -> None:
    # The old (stream, started_ms) key cannot represent two connection groups
    # disconnecting in the same millisecond. Never delete telemetry to make
    # the rollback fit: refuse, and let an operator decide what to keep.
    op.execute(
        """
        DO $$
        DECLARE n bigint;
        BEGIN
            SELECT count(*) INTO n FROM (
                SELECT 1 FROM stream_gaps GROUP BY stream, started_ms HAVING count(*) > 1
            ) d;
            IF n > 0 THEN
                RAISE EXCEPTION
                    'cannot downgrade: % stream_gaps key(s) differ only by connection_id; '
                    'export or merge those rows first (no data is deleted automatically)', n;
            END IF;
        END $$;
        """
    )
    op.execute("ALTER TABLE stream_gaps DROP CONSTRAINT IF EXISTS stream_gaps_pkey")
    op.execute(
        "ALTER TABLE stream_gaps ADD CONSTRAINT stream_gaps_pkey PRIMARY KEY (stream, started_ms)"
    )
    op.execute("DROP INDEX IF EXISTS ix_stream_gaps_started_ms")
    op.execute("ALTER TABLE stream_gaps DROP COLUMN IF EXISTS recovery_status")
    op.execute("ALTER TABLE stream_gaps DROP COLUMN IF EXISTS recoverable")
    op.execute("ALTER TABLE stream_gaps DROP COLUMN IF EXISTS connection_id")
    op.execute("ALTER TABLE candles DROP COLUMN IF EXISTS provenance")
    op.execute("ALTER TABLE candles DROP COLUMN IF EXISTS recovered")
    op.execute("ALTER TABLE candles DROP COLUMN IF EXISTS received_count")
    op.execute("ALTER TABLE candles DROP COLUMN IF EXISTS expected_count")
    op.execute("ALTER TABLE candles DROP COLUMN IF EXISTS quality")
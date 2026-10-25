"""trades: daily partitions (for exact retention)

Revision ID: f2c6e8b1d493
Revises: e7a4c9d2b581
Create Date: 2026-10-25 00:00:00.000000

``trades`` was partitioned by month. A retention policy ("keep N days")
can only free disk by dropping whole partitions, so a month-wide
partition would keep up to a month of expired data on disk. From now on
``trades`` gets one partition per UTC day.

What this migration does, safely on a populated table:
  * the partition that holds *today* is shrunk to end at the next UTC
    midnight (detach, add a matching CHECK so Postgres can skip the
    re-scan on attach, re-attach with the narrower bounds, drop the
    CHECK) -- its rows stay where they are;
  * month partitions that lie entirely in the future are dropped if
    they are empty (left alone, and skipped over, if they somehow hold
    rows);
  * daily partitions are created from the next UTC midnight for a week.
Older month partitions are untouched and simply expire as a whole once
their upper bound passes the retention cutoff. ``StorageService`` keeps
creating the daily partitions ahead of time (6-hourly job).

Downgrade is a no-op: the daily partitions are still valid ``trades``
partitions, and recreating month-wide ones over them would overlap.
Older code that tries to create a month partition over daily ones will
error, so do not run pre-daily-partition code against this database.
"""
from __future__ import annotations

import time
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from storage.partitions import (
    DAY_MS,
    day_bounds_between_ms,
    ddl_create_partition,
    parse_partition_bound,
)

# revision identifiers, used by Alembic.
revision: str = "f2c6e8b1d493"
down_revision: str | Sequence[str] | None = "e7a4c9d2b581"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_DAYS_AHEAD = 7


def upgrade() -> None:
    conn = op.get_bind()
    now_ms = int(time.time() * 1000)
    boundary = (now_ms // DAY_MS) * DAY_MS + DAY_MS  # next UTC midnight

    rows = conn.execute(
        sa.text(
            "SELECT c.relname, pg_get_expr(c.relpartbound, c.oid) FROM pg_inherits i "
            "JOIN pg_class c ON c.oid = i.inhrelid "
            "WHERE i.inhparent = to_regclass('public.trades')"
        )
    ).all()
    for name, bound in rows:
        parsed = parse_partition_bound(bound or "")
        if parsed is None:
            continue
        lower, upper = parsed
        if upper <= boundary:
            continue  # already ends by tomorrow midnight: leave it
        if lower >= boundary:
            # Entirely in the future. Drop only if empty.
            has_rows = conn.execute(sa.text(f'SELECT EXISTS (SELECT 1 FROM public."{name}")')).scalar()
            if not has_rows:
                op.execute(f'DROP TABLE public."{name}"')
            continue
        # Holds today and extends past tomorrow midnight: shrink it.
        chk = f"{name}_bound_chk"
        op.execute(f'ALTER TABLE public.trades DETACH PARTITION public."{name}"')
        op.execute(
            f'ALTER TABLE public."{name}" ADD CONSTRAINT "{chk}" '
            f"CHECK (timestamp_ms >= {lower} AND timestamp_ms < {boundary})"
        )
        op.execute(
            f'ALTER TABLE public.trades ATTACH PARTITION public."{name}" '
            f"FOR VALUES FROM ({lower}) TO ({boundary})"
        )
        op.execute(f'ALTER TABLE public."{name}" DROP CONSTRAINT "{chk}"')

    # Create the next week of daily partitions (skipping anything that
    # overlaps a partition that is still there).
    remaining = [
        parsed
        for _, bound in conn.execute(
            sa.text(
                "SELECT c.relname, pg_get_expr(c.relpartbound, c.oid) FROM pg_inherits i "
                "JOIN pg_class c ON c.oid = i.inhrelid "
                "WHERE i.inhparent = to_regclass('public.trades')"
            )
        ).all()
        if (parsed := parse_partition_bound(bound or "")) is not None
    ]
    for start_ms, end_ms, suffix in day_bounds_between_ms(boundary, boundary + _DAYS_AHEAD * DAY_MS):
        if any(start_ms < up and lo < end_ms for lo, up in remaining):
            continue
        op.execute(ddl_create_partition("trades", suffix, start_ms, end_ms))


def downgrade() -> None:
    # Intentionally a no-op -- see the module docstring.
    pass
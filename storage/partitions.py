"""
Monthly RANGE partition management for the high-volume ``candles`` and
``trades`` tables. See docs/ARCHITECTURE.md §7 ("Partition high-volume
tables ... from day one so a future migration to a time-series store is
a data-movement problem, not a schema rewrite").

Why partitioned in Postgres natively, and only these two tables:
``candles`` (every symbol × every timeframe × every bar, forever) and
``trades`` (every aggTrade tick, forever) are the two tables whose row
count scales with market activity over time without bound.
``funding_rates`` and ``open_interest`` are poll-driven (one row per
symbol per poll cycle) and stay orders of magnitude smaller -- they
don't need this yet.

Why the partition key is ``open_time_ms`` / ``timestamp_ms`` (bigint
epoch-millis) rather than a derived ``TIMESTAMPTZ`` column: Postgres
RANGE partitioning works on any orderable column, and the source data
already carries a bigint ms timestamp (Binance's native format, and
what ``shared.models.Candle``/``Trade`` and the market events use
throughout the codebase). Adding a second derived timestamp column
just to partition on would duplicate data and be one more thing that
can drift out of sync with the ms value -- partitioning on the bigint
directly avoids that for no real loss (bounds are still computed from
real calendar months here, just expressed as ms).

Why this isn't driven through SQLAlchemy's declarative
``postgresql_partition_by`` table arg: that would make
``storage/models.py`` Postgres-only (breaking the SQLite dev/test path
documented in ``core/database.py``), and Alembic's autogenerate does
not diff partition DDL cleanly -- mixing the two invites autogenerate
proposing to "fix" a partitioned table back to a plain one. Simpler and
more explicit to keep ORM models portable (plain tables, used for
SQLite dev/tests and for building queries/inserts) and manage the
*production* partitioned DDL by hand here and in the migration that
calls it. See storage/models.py's module docstring for the same note
from the other side.

Usage (migration)::

    from storage.partitions import ddl_create_partitioned_parent, ddl_create_partition, month_bounds_ms

    op.execute(ddl_create_partitioned_parent("candles", ...))
    for start_ms, end_ms, suffix in month_bounds_ms(window_months=3):
        op.execute(ddl_create_partition("candles", suffix, start_ms, end_ms))

Usage (maintenance job, keeps future partitions created ahead of time)::

    from storage.partitions import ensure_future_partitions

    await ensure_future_partitions(session, table="candles", months_ahead=2)
"""

from __future__ import annotations

from calendar import monthrange
from datetime import datetime, timedelta, timezone

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from core.logging import get_logger

log = get_logger(__name__)

# Tables managed by this module. Kept as an explicit tuple (rather than
# inferring from storage.models) so it's obvious at a glance which
# tables are partitioned without having to cross-reference the ORM file.
PARTITIONED_TABLES: tuple[str, ...] = ("candles", "trades")


def _month_start_ms(dt: datetime) -> int:
    start = dt.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return int(start.timestamp() * 1000)


def _add_month(dt: datetime) -> datetime:
    if dt.month == 12:
        return dt.replace(year=dt.year + 1, month=1)
    return dt.replace(month=dt.month + 1)


def month_bounds_ms(
    *, months_back: int = 0, months_ahead: int = 2, anchor: datetime | None = None,
) -> list[tuple[int, int, str]]:
    """Return ``[(start_ms, end_ms, partition_suffix), ...]`` for a window
    of calendar months centered on *anchor* (default: now, UTC).

    ``partition_suffix`` is a ``YYYY_MM`` string used to name each child
    partition (e.g. ``candles_2026_08``). Bounds are ``[start_ms, end_ms)``
    -- half-open, matching Postgres RANGE partitioning's ``FOR VALUES
    FROM (...) TO (...)`` semantics.
    """
    now = anchor or datetime.now(timezone.utc)
    cursor = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    for _ in range(months_back):
        cursor = (cursor - timedelta(days=1)).replace(day=1)

    bounds: list[tuple[int, int, str]] = []
    for _ in range(months_back + months_ahead + 1):
        start_ms = _month_start_ms(cursor)
        next_month = _add_month(cursor)
        end_ms = _month_start_ms(next_month)
        suffix = f"{cursor.year:04d}_{cursor.month:02d}"
        bounds.append((start_ms, end_ms, suffix))
        cursor = next_month
    return bounds


def month_bounds_between_ms(start_ms: int, end_ms: int) -> list[tuple[int, int, str]]:
    """Monthly ``(start_ms, end_ms, suffix)`` bounds covering every
    calendar month that overlaps ``[start_ms, end_ms]`` (UTC). Used to
    pre-create partitions for a *historical* range -- month_bounds_ms()
    only windows around "now", which is not enough for a backfill."""
    if end_ms < start_ms:
        raise ValueError("end_ms must be >= start_ms")
    cursor = datetime.fromtimestamp(start_ms / 1000, tz=timezone.utc).replace(
        day=1, hour=0, minute=0, second=0, microsecond=0,
    )
    bounds: list[tuple[int, int, str]] = []
    while _month_start_ms(cursor) <= end_ms:
        nxt = _add_month(cursor)
        bounds.append((_month_start_ms(cursor), _month_start_ms(nxt), f"{cursor.year:04d}_{cursor.month:02d}"))
        cursor = nxt
    return bounds


def ddl_create_partitioned_parent(table: str, column_defs: str, partition_key: str) -> str:
    """DDL for the parent (partitioned) table. *column_defs* is the raw
    ``col type constraints, ...`` body (including the PRIMARY KEY
    clause, which must include *partition_key* -- Postgres requires
    every unique/primary key on a partitioned table to include the full
    partition key)."""
    return (
        f"CREATE TABLE IF NOT EXISTS {table} (\n{column_defs}\n) "
        f"PARTITION BY RANGE ({partition_key});"
    )


def ddl_create_partition(table: str, suffix: str, start_ms: int, end_ms: int) -> str:
    """DDL for a single monthly child partition of *table*."""
    return (
        f"CREATE TABLE IF NOT EXISTS {table}_{suffix} "
        f"PARTITION OF {table} FOR VALUES FROM ({start_ms}) TO ({end_ms});"
    )


async def ensure_future_partitions(
    session: AsyncSession, *, table: str, months_ahead: int = 2,
) -> int:
    """Idempotently create any missing partitions for *table* covering
    the current month plus *months_ahead* months into the future.

    Meant to be called periodically (see storage/persistence_service.py)
    so a partition for next month always exists *before* it's needed --
    inserting into a partitioned table with no matching partition raises
    immediately, which would otherwise turn "the calendar rolled over"
    into a live-data-loss incident. Safe to call repeatedly: every
    statement is ``IF NOT EXISTS``.
    """
    if table not in PARTITIONED_TABLES:
        raise ValueError(f"{table!r} is not a partitioned table (expected one of {PARTITIONED_TABLES})")

    created = 0
    for start_ms, end_ms, suffix in month_bounds_ms(months_ahead=months_ahead):
        ddl = ddl_create_partition(table, suffix, start_ms, end_ms)
        result = await session.execute(text(ddl))
        # asyncpg/SQLAlchemy don't give us a clean "did CREATE TABLE IF
        # NOT EXISTS actually create anything" signal without parsing
        # server notices, so this counts attempts, not actual creations.
        # Harmless either way since the operation itself is idempotent.
        created += 1
        del result
    log.debug("partitions.ensured", table=table, months_ahead=months_ahead, checked=created)
    return created


async def ensure_partitions_covering(
    session: AsyncSession, *, table: str, start_ms: int, end_ms: int,
) -> int:
    """Idempotently create every monthly partition of *table* needed to
    hold rows with partition key in ``[start_ms, end_ms]``.

    Required before a historical backfill: the Phase 2 migration only
    pre-creates a window around "now", and inserting a row that falls
    in no partition raises immediately -- so without this, backfilling
    anything older than that window fails on its first row. Returns the
    number of partitions checked (all statements are IF NOT EXISTS).
    """
    if table not in PARTITIONED_TABLES:
        raise ValueError(f"{table!r} is not a partitioned table (expected one of {PARTITIONED_TABLES})")
    bounds = month_bounds_between_ms(start_ms, end_ms)
    for b_start, b_end, suffix in bounds:
        await session.execute(text(ddl_create_partition(table, suffix, b_start, b_end)))
    log.info("partitions.ensured_range", table=table, partitions=len(bounds))
    return len(bounds)


# Sanity check used by tests: every month in a generated window is
# contiguous and each has the correct number of days implied by its
# bounds (guards against DST/timezone arithmetic mistakes creeping in).
def _days_in_bound(start_ms: int, end_ms: int) -> int:
    return round((end_ms - start_ms) / (1000 * 60 * 60 * 24))


def _expected_days(year: int, month: int) -> int:
    return monthrange(year, month)[1]
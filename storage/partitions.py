"""
RANGE partition management for the high-volume ``candles`` (monthly) and
``trades`` (daily) tables.

``trades`` is partitioned by UTC *day* so a retention policy can free
disk exactly: dropping a whole partition is instant and returns its
space to the OS, whereas deleting old rows from a big partition frees
nothing until the partition is dropped. ``candles`` stays monthly (it is
small and kept forever). Partitions of different widths can coexist in
one table as long as they do not overlap -- a legacy monthly ``trades``
partition simply lives alongside the daily ones until it expires.
See ``drop_expired_partitions`` and ``TRADES_RETENTION_DAYS``.

(Original note follows.) See docs/ARCHITECTURE.md §7 ("Partition high-volume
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

import re
import time
from calendar import monthrange
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from core.logging import get_logger

log = get_logger(__name__)

# Tables managed by this module. Kept as an explicit tuple (rather than
# inferring from storage.models) so it's obvious at a glance which
# tables are partitioned without having to cross-reference the ORM file.
PARTITIONED_TABLES: tuple[str, ...] = ("candles", "trades")
# Tables whose partitions are one UTC day wide (the rest are monthly).
DAILY_TABLES: tuple[str, ...] = ("trades",)
DAY_MS = 86_400_000
DEFAULT_DAYS_AHEAD = 7  # daily partitions kept created ahead of "today"
_PARTITION_NAME_RE = re.compile(r"^[a-z0-9_]+$")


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
    now = anchor or datetime.now(UTC)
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
    cursor = datetime.fromtimestamp(start_ms / 1000, tz=UTC).replace(
        day=1, hour=0, minute=0, second=0, microsecond=0,
    )
    bounds: list[tuple[int, int, str]] = []
    while _month_start_ms(cursor) <= end_ms:
        nxt = _add_month(cursor)
        bounds.append((_month_start_ms(cursor), _month_start_ms(nxt), f"{cursor.year:04d}_{cursor.month:02d}"))
        cursor = nxt
    return bounds


def day_bounds_between_ms(start_ms: int, end_ms: int) -> list[tuple[int, int, str]]:
    """Daily ``(start_ms, end_ms, suffix)`` bounds (UTC, suffix
    ``YYYY_MM_DD``) for every day overlapping ``[start_ms, end_ms]``."""
    if end_ms < start_ms:
        raise ValueError("end_ms must be >= start_ms")
    bounds: list[tuple[int, int, str]] = []
    day_start = (start_ms // DAY_MS) * DAY_MS
    while day_start <= end_ms:
        d = datetime.fromtimestamp(day_start / 1000, tz=UTC)
        bounds.append((day_start, day_start + DAY_MS, f"{d.year:04d}_{d.month:02d}_{d.day:02d}"))
        day_start += DAY_MS
    return bounds


def day_bounds_ms(
    *, days_ahead: int = DEFAULT_DAYS_AHEAD, anchor: datetime | None = None,
) -> list[tuple[int, int, str]]:
    """Daily bounds for today (UTC) through ``days_ahead`` days from now."""
    now = anchor or datetime.now(UTC)
    today_ms = (int(now.timestamp() * 1000) // DAY_MS) * DAY_MS
    return day_bounds_between_ms(today_ms, today_ms + days_ahead * DAY_MS)


@dataclass(frozen=True)
class PartitionInfo:
    name: str
    lower_ms: int
    upper_ms: int


def parse_partition_bound(bound: str) -> tuple[int, int] | None:
    """``FOR VALUES FROM ('1') TO ('2')`` -> ``(1, 2)``; None if it is
    not a plain two-number range (e.g. a DEFAULT partition)."""
    nums = [int(x) for x in re.findall(r"-?\d+", bound)]
    return (nums[0], nums[1]) if len(nums) >= 2 else None


def expired_partitions(partitions: list[PartitionInfo], cutoff_ms: int) -> list[PartitionInfo]:
    """Partitions that lie entirely before ``cutoff_ms`` (upper bound <=
    cutoff). A partition that still holds data newer than the cutoff is
    never returned, however old its lower bound."""
    return sorted((p for p in partitions if p.upper_ms <= cutoff_ms), key=lambda p: p.lower_ms)


def _overlaps(start_ms: int, end_ms: int, existing: list[PartitionInfo]) -> bool:
    return any(start_ms < p.upper_ms and p.lower_ms < end_ms for p in existing)


async def list_partitions(session: AsyncSession, table: str) -> list[PartitionInfo]:
    """Child partitions of *table* with their bounds, oldest first."""
    if table not in PARTITIONED_TABLES:
        raise ValueError(f"{table!r} is not a partitioned table (expected one of {PARTITIONED_TABLES})")
    rows = await session.execute(
        text(
            "SELECT c.relname, pg_get_expr(c.relpartbound, c.oid) FROM pg_inherits i "
            "JOIN pg_class c ON c.oid = i.inhrelid "
            "WHERE i.inhparent = to_regclass(:t)"
        ),
        {"t": f"public.{table}"},
    )
    found: list[PartitionInfo] = []
    for name, bound in rows:
        parsed = parse_partition_bound(bound or "")
        if parsed is not None:
            found.append(PartitionInfo(name, parsed[0], parsed[1]))
    return sorted(found, key=lambda p: p.lower_ms)


async def drop_expired_partitions(
    session: AsyncSession, *, table: str, cutoff_ms: int, now_ms: int | None = None,
) -> list[tuple[str, int]]:
    """Drop every partition of *table* that lies entirely before
    ``cutoff_ms``. Returns ``[(partition_name, bytes_freed), ...]``.

    Safety: refuses a cutoff in the future, so the partition receiving
    live inserts can never be dropped; only names that came from the
    Postgres catalog (and match ``[a-z0-9_]+``) are interpolated.
    """
    now = int(time.time() * 1000) if now_ms is None else now_ms
    if cutoff_ms > now:
        raise ValueError("cutoff_ms is in the future; refusing to drop partitions")
    dropped: list[tuple[str, int]] = []
    for part in expired_partitions(await list_partitions(session, table), cutoff_ms):
        if not _PARTITION_NAME_RE.match(part.name):
            log.warning("partitions.skip_unexpected_name", name=part.name)
            continue
        size = (
            await session.execute(
                text("SELECT pg_total_relation_size(to_regclass(:n))"), {"n": f"public.{part.name}"},
            )
        ).scalar_one()
        await session.execute(text(f'DROP TABLE IF EXISTS public."{part.name}"'))
        dropped.append((part.name, int(size or 0)))
    return dropped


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


async def _create_missing(
    session: AsyncSession, table: str, bounds: list[tuple[int, int, str]],
) -> int:
    """CREATE every bound that does not overlap an existing partition
    (so a legacy monthly partition and new daily ones can coexist).
    Returns the number of bounds checked."""
    existing = await list_partitions(session, table)
    for start_ms, end_ms, suffix in bounds:
        if _overlaps(start_ms, end_ms, existing):
            continue
        await session.execute(text(ddl_create_partition(table, suffix, start_ms, end_ms)))
    return len(bounds)


async def ensure_future_partitions(
    session: AsyncSession, *, table: str, months_ahead: int = 2,
    days_ahead: int = DEFAULT_DAYS_AHEAD,
) -> int:
    """Idempotently create any missing partitions for *table*: the
    current month plus *months_ahead* for monthly tables (``candles``),
    today plus *days_ahead* days for daily tables (``trades``).

    Meant to be called periodically (see storage/persistence_service.py)
    so the partition for the next period always exists *before* it's
    needed -- inserting into a partitioned table with no matching
    partition raises immediately, which would otherwise turn "the
    calendar rolled over" into a live-data-loss incident. Safe to call
    repeatedly; bounds that overlap an existing partition are skipped.
    """
    if table not in PARTITIONED_TABLES:
        raise ValueError(f"{table!r} is not a partitioned table (expected one of {PARTITIONED_TABLES})")
    if table in DAILY_TABLES:
        bounds = day_bounds_ms(days_ahead=days_ahead)
    else:
        bounds = month_bounds_ms(months_ahead=months_ahead)
    checked = await _create_missing(session, table, bounds)
    log.debug("partitions.ensured", table=table, checked=checked)
    return checked


async def ensure_partitions_covering(
    session: AsyncSession, *, table: str, start_ms: int, end_ms: int,
) -> int:
    """Idempotently create every partition of *table* needed to hold
    rows with partition key in ``[start_ms, end_ms]`` (monthly for
    ``candles``, daily for ``trades``).

    Required before a historical backfill: only a window around "now" is
    pre-created, and inserting a row that falls in no partition raises
    immediately. Returns the number of bounds checked.
    """
    if table not in PARTITIONED_TABLES:
        raise ValueError(f"{table!r} is not a partitioned table (expected one of {PARTITIONED_TABLES})")
    if table in DAILY_TABLES:
        bounds = day_bounds_between_ms(start_ms, end_ms)
    else:
        bounds = month_bounds_between_ms(start_ms, end_ms)
    checked = await _create_missing(session, table, bounds)
    log.info("partitions.ensured_range", table=table, partitions=checked)
    return checked


# Sanity check used by tests: every month in a generated window is
# contiguous and each has the correct number of days implied by its
# bounds (guards against DST/timezone arithmetic mistakes creeping in).
def _days_in_bound(start_ms: int, end_ms: int) -> int:
    return round((end_ms - start_ms) / (1000 * 60 * 60 * 24))


def _expected_days(year: int, month: int) -> int:
    return monthrange(year, month)[1]
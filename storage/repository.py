"""
Repository layer: idempotent writes and read-back queries for the
Phase 2 tables (candles, trades, funding_rates, open_interest).

Every write here is an UPSERT (``INSERT ... ON CONFLICT DO NOTHING``),
not a plain INSERT. Two independent things replay the exact same data
by design: the live persistence path (storage/persistence_service.py)
can redeliver an event after a retry, and the backfill job
(tools/backfill_history.py) can be re-run over an overlapping date
range on purpose (e.g. to patch a gap) without the caller needing to
compute an exact non-overlapping window first. ``DO NOTHING`` rather
than ``DO UPDATE`` because every row here is immutable, append-only
market data -- a duplicate write should be silently absorbed, not
overwrite a real row with what should be identical data anyway.

Uses ``postgresql.insert(...).on_conflict_do_nothing()``, which is
Postgres-specific. That's fine: production always runs Postgres (see
core/database.py, docs/ARCHITECTURE.md §7); SQLite is dev/test-only
convenience for everything *except* the conflict-handling behavior
itself, which is exercised in tests marked to skip without Postgres.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from core.logging import get_logger
from market.events import (
    CandleClosedEvent,
    FundingRateEvent,
    MarketTickEvent,
    MarkPriceKlineEvent,
    MarkPriceUpdateEvent,
    OpenInterestEvent,
)
from storage.models import (
    CandleRecord,
    FundingRateRecord,
    MarkPriceKlineRecord,
    MarkPriceRecord,
    OpenInterestRecord,
    TradeRecord,
)

log = get_logger(__name__)


async def upsert_candles(session: AsyncSession, events: Sequence[CandleClosedEvent]) -> int:
    """Idempotently persist a batch of closed candles. Returns the
    number of rows *attempted* (Postgres doesn't cheaply report how
    many of an ``ON CONFLICT DO NOTHING`` batch were actually new)."""
    if not events:
        return 0
    rows = [
        {
            "symbol": e.symbol,
            "timeframe": e.timeframe,
            "open_time_ms": e.open_time_ms,
            "open": e.open,
            "high": e.high,
            "low": e.low,
            "close": e.close,
            "volume": e.volume,
            "quote_volume": e.quote_volume,
            "trade_count": e.trade_count,
        }
        for e in events
    ]
    stmt = pg_insert(CandleRecord).values(rows)
    stmt = stmt.on_conflict_do_nothing(index_elements=["symbol", "timeframe", "open_time_ms"])
    await session.execute(stmt)
    return len(rows)


async def upsert_trades(session: AsyncSession, events: Sequence[MarketTickEvent]) -> int:
    """Idempotently persist a batch of executed-trade ticks."""
    if not events:
        return 0
    rows = [
        {
            "symbol": e.symbol,
            "trade_id": e.trade_id,
            "timestamp_ms": e.timestamp_ms,
            "price": e.price,
            "quantity": e.quantity,
            "is_buyer_maker": e.is_buyer_maker,
        }
        for e in events
    ]
    stmt = pg_insert(TradeRecord).values(rows)
    stmt = stmt.on_conflict_do_nothing(index_elements=["symbol", "trade_id", "timestamp_ms"])
    await session.execute(stmt)
    return len(rows)


async def upsert_funding_rates(session: AsyncSession, events: Sequence[FundingRateEvent]) -> int:
    """Idempotently persist a batch of funding-rate snapshots. Keyed on
    (symbol, funding_time_ms) so repeated 60s polls of the same
    still-current funding period collapse to one row, not one row per
    poll -- funding_time_ms only advances once per actual funding
    period (typically every 8h), unlike the poll interval."""
    if not events:
        return 0
    rows = [
        {
            "symbol": e.symbol,
            "funding_time_ms": e.funding_time_ms,
            "funding_rate": e.funding_rate,
            "next_funding_time_ms": e.next_funding_time_ms,
        }
        for e in events
    ]
    stmt = pg_insert(FundingRateRecord).values(rows)
    stmt = stmt.on_conflict_do_nothing(index_elements=["symbol", "funding_time_ms"])
    await session.execute(stmt)
    return len(rows)


async def upsert_open_interest(session: AsyncSession, events: Sequence[OpenInterestEvent]) -> int:
    """Idempotently persist a batch of open-interest snapshots. Keyed on
    (symbol, timestamp_ms) -- unlike funding rate, every poll IS a
    distinct real observation, so no collapsing here."""
    if not events:
        return 0
    rows = [
        {
            "symbol": e.symbol,
            "timestamp_ms": e.timestamp_ms,
            "open_interest": e.open_interest,
            "open_interest_value": e.open_interest_value,
        }
        for e in events
    ]
    stmt = pg_insert(OpenInterestRecord).values(rows)
    stmt = stmt.on_conflict_do_nothing(index_elements=["symbol", "timestamp_ms"])
    await session.execute(stmt)
    return len(rows)


async def upsert_mark_prices(session: AsyncSession, events: Sequence[MarkPriceUpdateEvent]) -> int:
    """Idempotently persist a batch of mark-price snapshots. Keyed on
    (symbol, timestamp_ms) -- same reasoning as open interest, every
    observation is distinct, including both the REST-poll source
    (~60s cadence, see market_service.py's _poll_premium_index) and
    the live WebSocket array-stream source (~3s cadence, see
    market/websocket.py's _MarkPriceStream) that both write here."""
    if not events:
        return 0
    rows = [
        {
            "symbol": e.symbol,
            "timestamp_ms": e.timestamp_ms,
            "mark_price": e.mark_price,
            "index_price": e.index_price,
            "estimated_settle_price": e.estimated_settle_price,
        }
        for e in events
    ]
    stmt = pg_insert(MarkPriceRecord).values(rows)
    stmt = stmt.on_conflict_do_nothing(index_elements=["symbol", "timestamp_ms"])
    await session.execute(stmt)
    return len(rows)


async def upsert_mark_price_klines(session: AsyncSession, events: Sequence[MarkPriceKlineEvent]) -> int:
    """Idempotently persist backfilled Mark Price OHLC bars."""
    if not events:
        return 0
    rows = [
        {
            "symbol": e.symbol, "timeframe": e.timeframe, "open_time_ms": e.open_time_ms,
            "open": e.open, "high": e.high, "low": e.low, "close": e.close,
        }
        for e in events
    ]
    stmt = pg_insert(MarkPriceKlineRecord).values(rows)
    stmt = stmt.on_conflict_do_nothing(index_elements=["symbol", "timeframe", "open_time_ms"])
    await session.execute(stmt)
    return len(rows)


# ── Reads ────────────────────────────────────────────────────────────────────
# Exists so "reconstruct the full market state for any symbol at any past
# timestamp from the DB alone" (Phase 2 exit criteria, docs/ROADMAP.md) is
# something this module can actually do, not just write data nobody reads back.

async def get_candles(
    session: AsyncSession,
    *,
    symbol: str,
    timeframe: str,
    start_ms: int,
    end_ms: int,
) -> list[CandleRecord]:
    """All candles for *symbol*/*timeframe* with ``open_time_ms`` in
    ``[start_ms, end_ms)``, ordered oldest to newest."""
    stmt = (
        select(CandleRecord)
        .where(
            CandleRecord.symbol == symbol,
            CandleRecord.timeframe == timeframe,
            CandleRecord.open_time_ms >= start_ms,
            CandleRecord.open_time_ms < end_ms,
        )
        .order_by(CandleRecord.open_time_ms.asc())
    )
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def get_latest_candle_time(session: AsyncSession, *, symbol: str, timeframe: str) -> int | None:
    """The ``open_time_ms`` of the most recent stored candle for
    *symbol*/*timeframe*, or ``None`` if nothing is stored yet. Used by
    the backfill job to resume from where it left off instead of
    re-fetching a whole history it already has (see
    tools/backfill_history.py)."""
    stmt = (
        select(CandleRecord.open_time_ms)
        .where(CandleRecord.symbol == symbol, CandleRecord.timeframe == timeframe)
        .order_by(CandleRecord.open_time_ms.desc())
        .limit(1)
    )
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def get_mark_prices(
    session: AsyncSession, *, symbol: str, start_ms: int, end_ms: int,
) -> list[MarkPriceRecord]:
    """All mark-price snapshots for *symbol* with ``timestamp_ms`` in
    ``[start_ms, end_ms)``, ordered oldest to newest. Mirrors
    get_candles() for the same reason: Phase 2's exit criteria is
    reconstructing full market state from the DB alone, and that
    includes Mark Price -- see MarkPriceRecord's docstring on why it's
    tracked as its own independent series, not merged into candles."""
    stmt = (
        select(MarkPriceRecord)
        .where(
            MarkPriceRecord.symbol == symbol,
            MarkPriceRecord.timestamp_ms >= start_ms,
            MarkPriceRecord.timestamp_ms < end_ms,
        )
        .order_by(MarkPriceRecord.timestamp_ms.asc())
    )
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def get_latest_mark_price_kline_time(session: AsyncSession, *, symbol: str, timeframe: str) -> int | None:
    """Resume point for the mark-price-kline backfill; see
    get_latest_candle_time()."""
    stmt = (
        select(MarkPriceKlineRecord.open_time_ms)
        .where(MarkPriceKlineRecord.symbol == symbol, MarkPriceKlineRecord.timeframe == timeframe)
        .order_by(MarkPriceKlineRecord.open_time_ms.desc())
        .limit(1)
    )
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


def chunk(items: Sequence, size: int) -> Iterable[Sequence]:
    """Small shared helper -- split *items* into batches of at most
    *size* for both the persistence service's flush and the backfill
    job's writes, so both go through the DB in bounded-size statements
    rather than one unbounded multi-row INSERT."""
    for i in range(0, len(items), size):
        yield items[i : i + size]
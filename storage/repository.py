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
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, cast

from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from core.logging import get_logger
from market.events import (
    CANDLE_PROVENANCE_PRECEDENCE,
    CANDLE_QUALITY_PRECEDENCE,
    CandleClosedEvent,
    FundingRateEvent,
    LiquidationEvent,
    MarketTickEvent,
    MarkPriceKlineEvent,
    MarkPriceUpdateEvent,
    OpenInterestEvent,
    StreamGapEvent,
    SymbolsRefreshedEvent,
)
from storage.models import (
    FUNDING_ISSUE_CONFLICT,
    CandleRecord,
    FundingRateRecord,
    FundingSettlementIssueRecord,
    FundingSettlementRecord,
    LiquidationRecord,
    MarkPriceKlineRecord,
    MarkPriceRecord,
    OpenInterestRecord,
    StreamGapRecord,
    SymbolRecord,
    TradeRecord,
)

log = get_logger(__name__)

_CANDLE_VALUE_COLUMNS = (
    "open", "high", "low", "close", "volume", "quote_volume", "trade_count",
    "taker_buy_volume", "taker_buy_quote_volume", "quality", "expected_count",
    "received_count", "provenance", "recovered",
)
_GAP_STATUS_PRECEDENCE = {
    "PENDING": 0,
    "UNRESOLVED": 1,
    "PARTIAL": 2,
    "RECOVERED": 3,
    "MANUALLY_VERIFIED": 4,
    "NOT_RECOVERABLE": 99,
}


def _candle_row_precedence(row: dict[str, Any]) -> tuple[int, int, tuple[str, ...]]:
    """Stable within-batch conflict choice: quality, source, then payload."""
    quality = CANDLE_QUALITY_PRECEDENCE.get(str(row["quality"]), 0)
    provenance = CANDLE_PROVENANCE_PRECEDENCE.get(str(row["provenance"]), 0)
    payload = tuple("" if row[name] is None else str(row[name]) for name in _CANDLE_VALUE_COLUMNS)
    return quality, provenance, payload


def _deduplicate_candle_rows(rows: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """Remove duplicate candle PKs before emitting a PostgreSQL multi-row upsert."""
    selected: dict[tuple[str, str, int], dict[str, Any]] = {}
    for row in rows:
        key = (str(row["symbol"]), str(row["timeframe"]), int(row["open_time_ms"]))
        previous = selected.get(key)
        if previous is None or _candle_row_precedence(row) > _candle_row_precedence(previous):
            selected[key] = row
    return [selected[key] for key in sorted(selected)]


async def upsert_candles(
    session: AsyncSession, events: Sequence[CandleClosedEvent], *, overwrite: bool = False
) -> int:
    """Idempotently persist a batch of closed candles. Returns the
    number of rows *attempted* (Postgres doesn't cheaply report how
    many of an ``ON CONFLICT DO NOTHING`` batch were actually new).

    Quality precedence is COMPLETE > INCOMPLETE > UNKNOWN. At equal
    quality, REST_BACKFILL/RECOVERED > WEBSOCKET > AGGREGATED > UNKNOWN;
    equal-quality/equal-source conflicts preserve the stored row. The
    batch is deduplicated by primary key using the same ordering plus a
    stable payload tie-break. ``overwrite=True`` is the explicit operator
    repair path and may replace equal-quality/equal-source rows, but never
    downgrades quality or source precedence."""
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
            "taker_buy_volume": e.taker_buy_volume,
            "taker_buy_quote_volume": e.taker_buy_quote_volume,
            "quality": e.quality.value,
            "expected_count": e.expected_count,
            "received_count": e.received_count,
            "provenance": e.provenance.value,
            "recovered": e.recovered,
        }
        for e in events
    ]
    rows = _deduplicate_candle_rows(rows)

    if not rows:
        return 0
    stmt = pg_insert(CandleRecord).values(rows)
    incoming_quality = case(CANDLE_QUALITY_PRECEDENCE, value=stmt.excluded.quality, else_=0)
    stored_quality = case(CANDLE_QUALITY_PRECEDENCE, value=CandleRecord.quality, else_=0)
    incoming_source = case(CANDLE_PROVENANCE_PRECEDENCE, value=stmt.excluded.provenance, else_=0)
    stored_source = case(CANDLE_PROVENANCE_PRECEDENCE, value=CandleRecord.provenance, else_=0)
    source_can_replace = incoming_source > stored_source
    if overwrite:
        source_can_replace = or_(source_can_replace, incoming_source == stored_source)
    may_replace = or_(
        incoming_quality > stored_quality,
        and_(incoming_quality == stored_quality, source_can_replace),
    )
    stmt = stmt.on_conflict_do_update(
        index_elements=["symbol", "timeframe", "open_time_ms"],
        set_={name: getattr(stmt.excluded, name) for name in _CANDLE_VALUE_COLUMNS},
        where=may_replace,
    )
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


@dataclass(frozen=True, slots=True)
class FundingStoreResult:
    inserted: int
    identical: int                                   # stored already with the same rate AND mark price
    # (settlement_ms, stored "rate/mark", offered "rate/mark"): the stored row is left alone
    conflicting: tuple[tuple[int, str, str], ...]


def _describe(rate: Decimal, mark: Decimal | None) -> str:
    return f"rate={rate} mark={'-' if mark is None else mark}"


def _same_mark(a: Decimal | None, b: Decimal | None) -> bool:
    return a is None and b is None or (a is not None and b is not None and a == b)


async def store_funding_settlements(session: AsyncSession, rows: Sequence[dict[str, Any]]) -> FundingStoreResult:
    """Persist settled funding rates for ONE symbol and source. History is never rewritten: a row that
    already exists is left alone. An offered row is identical only if its rate AND mark price match; any
    difference is a conflict, reported and recorded in ``funding_settlement_issues``."""
    if not rows:
        return FundingStoreResult(0, 0, ())
    symbol, source = rows[0]["symbol"], rows[0]["source"]
    if any(r["symbol"] != symbol or r["source"] != source for r in rows):
        raise ValueError("store_funding_settlements takes one symbol and one source per call")
    times = [int(r["settlement_ms"]) for r in rows]
    existing = {
        int(t): (Decimal(rate), None if mark is None else Decimal(mark))
        for t, rate, mark in (await session.execute(
            select(
                FundingSettlementRecord.settlement_ms, FundingSettlementRecord.rate,
                FundingSettlementRecord.mark_price,
            ).where(
                FundingSettlementRecord.symbol == symbol, FundingSettlementRecord.source == source,
                FundingSettlementRecord.settlement_ms.in_(times),
            )
        )).all()
    }
    fresh: list[dict[str, Any]] = []
    identical = 0
    conflicts: list[tuple[int, str, str]] = []
    for row in rows:
        t = int(row["settlement_ms"])
        offered = (Decimal(row["rate"]), None if row.get("mark_price") is None else Decimal(row["mark_price"]))
        if t not in existing:
            fresh.append(row)
        elif existing[t][0] == offered[0] and _same_mark(existing[t][1], offered[1]):
            identical += 1
        else:
            conflicts.append((t, _describe(*existing[t]), _describe(*offered)))
    if fresh:
        stmt = pg_insert(FundingSettlementRecord).values(fresh)
        await session.execute(stmt.on_conflict_do_nothing(index_elements=["symbol", "settlement_ms", "source"]))
    if conflicts:
        observed = int(rows[0].get("observed_ms", 0))
        await record_funding_issues(session, symbol, source, FUNDING_ISSUE_CONFLICT, [
            (t, f"stored {a}; offered {b}"[:200]) for t, a, b in conflicts
        ], observed)
    return FundingStoreResult(len(fresh), identical, tuple(conflicts))


async def record_funding_issues(
    session: AsyncSession, symbol: str, source: str, kind: str, items: Sequence[tuple[int, str]], observed_ms: int,
) -> None:
    """Record unresolved funding evidence (idempotent; existing issue rows are kept as they are)."""
    if not items:
        return
    stmt = pg_insert(FundingSettlementIssueRecord).values([
        {"symbol": symbol, "settlement_ms": int(t), "source": source, "kind": kind, "detail": detail[:200],
         "observed_ms": observed_ms}
        for t, detail in items
    ])
    await session.execute(stmt.on_conflict_do_nothing(index_elements=["symbol", "settlement_ms", "source", "kind"]))


async def funding_settlement_times(
    session: AsyncSession, symbol: str, source: str, start_ms: int, end_ms: int,
) -> list[int]:
    """Stored settlement times for ``symbol``/``source`` in ``[start_ms, end_ms]``, ascending."""
    result = await session.execute(
        select(FundingSettlementRecord.settlement_ms).where(
            FundingSettlementRecord.symbol == symbol, FundingSettlementRecord.source == source,
            FundingSettlementRecord.settlement_ms >= start_ms, FundingSettlementRecord.settlement_ms <= end_ms,
        ).order_by(FundingSettlementRecord.settlement_ms)
    )
    return [int(t) for t in result.scalars().all()]


async def latest_funding_settlement_ms(session: AsyncSession, symbol: str, source: str) -> int | None:
    """Newest stored settlement time for ``symbol``/``source`` (None when nothing is stored)."""
    result = await session.execute(
        select(func.max(FundingSettlementRecord.settlement_ms)).where(
            FundingSettlementRecord.symbol == symbol, FundingSettlementRecord.source == source,
        )
    )
    value = result.scalar_one_or_none()
    return None if value is None else int(value)


async def upsert_funding_rates(session: AsyncSession, events: Sequence[FundingRateEvent]) -> int:
    """Idempotently persist a batch of funding-rate snapshots. Keyed on
    (symbol, funding_time_ms), where funding_time_ms identifies the
    funding PERIOD the snapshot was observed in -- it is the period's
    upcoming settlement time (Binance's ``nextFundingTime``), which stays
    constant for the whole period (typically 8h, 4h or 1h per symbol). So
    the repeated 60s polls inside one period collapse to a single row, not
    one row per poll. ``funding_rate`` is Binance's ``lastFundingRate``,
    i.e. the rate that was SETTLED at the end of the previous period --
    so a row is "the rate in force during the period ending at
    funding_time_ms", not the rate that settles at funding_time_ms. For
    exact per-settlement history use a ``/fapi/v1/fundingRate`` backfill."""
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

async def upsert_symbols(session: AsyncSession, events: Sequence[SymbolsRefreshedEvent]) -> int:
    """Persist the LATEST symbol-universe snapshot (only ``events[-1]`` is
    used -- an older snapshot in the same batch is superseded).

    Unlike every other writer here this is a real upsert, not
    ``DO NOTHING``: a symbol's attributes (status, contract type...) can
    change and the table must reflect the latest. ``first_seen_ms`` is
    deliberately left out of the ``DO UPDATE`` set so it keeps the original
    value; ``last_seen_ms`` advances every time."""
    if not events:
        return 0
    snapshot = events[-1]
    now_ms = snapshot.timestamp_ms
    rows = [
        {
            "symbol": s.name,
            "base_asset": s.base_asset,
            "quote_asset": s.quote_asset,
            "margin_asset": s.margin_asset,
            "contract_type": s.contract_type,
            "status": s.status,
            "underlying_type": s.underlying_type,
            "underlying_sub_type": s.underlying_sub_type,
            "onboard_date_ms": s.onboard_date_ms,
            "delivery_date_ms": s.delivery_date_ms,
            "first_seen_ms": now_ms,
            "last_seen_ms": now_ms,
        }
        for s in snapshot.symbols
    ]
    for batch in chunk(rows, 500):
        stmt = pg_insert(SymbolRecord).values(list(batch))
        stmt = stmt.on_conflict_do_update(
            index_elements=["symbol"],
            set_={
                "base_asset": stmt.excluded.base_asset,
                "quote_asset": stmt.excluded.quote_asset,
                "margin_asset": stmt.excluded.margin_asset,
                "contract_type": stmt.excluded.contract_type,
                "status": stmt.excluded.status,
                "underlying_type": stmt.excluded.underlying_type,
                "underlying_sub_type": stmt.excluded.underlying_sub_type,
                "onboard_date_ms": stmt.excluded.onboard_date_ms,
                "delivery_date_ms": stmt.excluded.delivery_date_ms,
                "last_seen_ms": stmt.excluded.last_seen_ms,
            },
        )
        await session.execute(stmt)
    return len(rows)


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


async def upsert_liquidations(session: AsyncSession, events: Sequence[LiquidationEvent]) -> int:
    """Idempotently persist forced-liquidation orders. Keyed on
    (symbol, trade_time_ms, side). No foreign key to ``symbols`` -- a
    just-listed symbol can liquidate before the next symbols refresh and
    that must never reject the batch."""
    if not events:
        return 0
    rows = [
        {
            "symbol": e.symbol,
            "trade_time_ms": e.trade_time_ms,
            "side": e.side,
            "order_type": e.order_type,
            "time_in_force": e.time_in_force,
            "quantity": e.quantity,
            "price": e.price,
            "avg_price": e.avg_price,
            "status": e.status,
            "last_filled_qty": e.last_filled_qty,
            "filled_qty": e.filled_qty,
        }
        for e in events
    ]
    stmt = pg_insert(LiquidationRecord).values(rows)
    stmt = stmt.on_conflict_do_nothing(index_elements=["symbol", "trade_time_ms", "side"])
    result = await session.execute(stmt)
    # Rows actually inserted (duplicates are skipped), so the caller can
    # tell received from stored. Falls back to the attempted count when
    # the driver gives no rowcount.
    inserted = getattr(result, "rowcount", None)
    return inserted if isinstance(inserted, int) and inserted >= 0 else len(rows)


async def upsert_stream_gaps(session: AsyncSession, events: Sequence[StreamGapEvent]) -> int:
    """Persist stream-gap lifecycle updates by stable connection identity.

    A later reconciliation state advances the existing row; a duplicate or
    older event cannot roll it back to PENDING/UNRESOLVED.
    """
    if not events:
        return 0
    source_rows = [
        {
            "stream": e.stream,
            "connection_id": e.connection_id,
            "started_ms": e.started_ms,
            "ended_ms": e.ended_ms if e.ended_ms is not None else e.timestamp_ms,
            "reason": e.reason[:200],
            "recoverable": e.recoverable,
            "recovery_status": e.recovery_status[:24],
        }
        for e in events
    ]
    by_key: dict[tuple[str, str, int], dict[str, Any]] = {}
    for row in source_rows:
        key = (str(row["stream"]), str(row["connection_id"]), cast(int, row["started_ms"]))
        previous = by_key.get(key)
        rank = _GAP_STATUS_PRECEDENCE.get(str(row["recovery_status"]), 0)
        old_rank = -1 if previous is None else _GAP_STATUS_PRECEDENCE.get(str(previous["recovery_status"]), 0)
        if previous is None or (rank, cast(int, row["ended_ms"]), str(row["reason"])) > (
            old_rank, cast(int, previous["ended_ms"]), str(previous["reason"]),
        ):
            by_key[key] = row
    rows = [by_key[key] for key in sorted(by_key)]
    stmt = pg_insert(StreamGapRecord).values(rows)
    incoming_status = case(
        _GAP_STATUS_PRECEDENCE, value=stmt.excluded.recovery_status, else_=0,
    )
    stored_status = case(
        _GAP_STATUS_PRECEDENCE, value=StreamGapRecord.recovery_status, else_=0,
    )
    stmt = stmt.on_conflict_do_update(
        index_elements=["stream", "connection_id", "started_ms"],
        set_={
            "ended_ms": func.greatest(StreamGapRecord.ended_ms, stmt.excluded.ended_ms),
            "reason": case(
                (stmt.excluded.ended_ms >= StreamGapRecord.ended_ms, stmt.excluded.reason),
                else_=StreamGapRecord.reason,
            ),
            "recoverable": StreamGapRecord.recoverable | stmt.excluded.recoverable,
            "recovery_status": case(
                (incoming_status > stored_status, stmt.excluded.recovery_status),
                else_=StreamGapRecord.recovery_status,
            ),
        },
        where=or_(
            incoming_status > stored_status,
            stmt.excluded.ended_ms > StreamGapRecord.ended_ms,
        ),
    )
    result = await session.execute(stmt)
    inserted = getattr(result, "rowcount", None)
    return inserted if isinstance(inserted, int) and inserted >= 0 else len(rows)


async def _time_range(session: AsyncSession, model, *, symbol: str, timeframe: str) -> tuple[int, int] | None:
    stmt = select(func.min(model.open_time_ms), func.max(model.open_time_ms)).where(
        model.symbol == symbol, model.timeframe == timeframe,
    )
    first, last = (await session.execute(stmt)).one()
    return None if first is None else (int(first), int(last))


async def _count_between(
    session: AsyncSession, model, *, symbol: str, timeframe: str, start_ms: int, end_ms: int,
) -> int:
    stmt = select(func.count()).where(
        model.symbol == symbol, model.timeframe == timeframe,
        model.open_time_ms >= start_ms, model.open_time_ms <= end_ms,
    )
    return int((await session.execute(stmt)).scalar_one())


async def get_candle_time_range(session: AsyncSession, *, symbol: str, timeframe: str) -> tuple[int, int] | None:
    """``(earliest, latest)`` stored ``open_time_ms`` for *symbol*/*timeframe*,
    or ``None`` if nothing is stored. The backfill uses it to find what is
    missing before the earliest and after the latest stored bar."""
    return await _time_range(session, CandleRecord, symbol=symbol, timeframe=timeframe)


async def get_mark_price_kline_time_range(
    session: AsyncSession, *, symbol: str, timeframe: str,
) -> tuple[int, int] | None:
    """Same as get_candle_time_range() for mark price klines."""
    return await _time_range(session, MarkPriceKlineRecord, symbol=symbol, timeframe=timeframe)


async def count_candles_between(
    session: AsyncSession, *, symbol: str, timeframe: str, start_ms: int, end_ms: int,
) -> int:
    """Stored candles with ``open_time_ms`` in ``[start_ms, end_ms]``
    (inclusive). Used to verify backfill coverage."""
    return await _count_between(
        session, CandleRecord, symbol=symbol, timeframe=timeframe, start_ms=start_ms, end_ms=end_ms,
    )


async def count_complete_candles_between(
    session: AsyncSession, *, symbol: str, timeframe: str, start_ms: int, end_ms: int,
) -> int:
    """Verified candle coverage; legacy UNKNOWN rows do not count as repaired."""
    stmt = select(func.count()).where(
        CandleRecord.symbol == symbol, CandleRecord.timeframe == timeframe,
        CandleRecord.open_time_ms >= start_ms, CandleRecord.open_time_ms <= end_ms,
        CandleRecord.quality == "COMPLETE",
    )
    return int((await session.execute(stmt)).scalar_one())


async def count_mark_price_klines_between(
    session: AsyncSession, *, symbol: str, timeframe: str, start_ms: int, end_ms: int,
) -> int:
    return await _count_between(
        session, MarkPriceKlineRecord, symbol=symbol, timeframe=timeframe, start_ms=start_ms, end_ms=end_ms,
    )


def chunk(items: Sequence, size: int) -> Iterable[Sequence]:
    """Small shared helper -- split *items* into batches of at most
    *size* for both the persistence service's flush and the backfill
    job's writes, so both go through the DB in bounded-size statements
    rather than one unbounded multi-row INSERT."""
    for i in range(0, len(items), size):
        yield items[i : i + size]


async def funding_issue_times(
    session: AsyncSession, symbols: Sequence[str], source: str, start_ms: int, end_ms: int,
) -> dict[str, list[int]]:
    """Settlement times with unresolved conflicting or Special evidence, per symbol, in ``[start_ms, end_ms]``."""
    result = await session.execute(
        select(FundingSettlementIssueRecord.symbol, FundingSettlementIssueRecord.settlement_ms)
        .where(
            FundingSettlementIssueRecord.symbol.in_(list(symbols)), FundingSettlementIssueRecord.source == source,
            FundingSettlementIssueRecord.settlement_ms >= start_ms, FundingSettlementIssueRecord.settlement_ms <= end_ms,
        ).distinct()
    )
    out: dict[str, list[int]] = {}
    for symbol, t in result.all():
        out.setdefault(symbol, []).append(int(t))
    return {k: sorted(v) for k, v in out.items()}

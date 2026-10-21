"""
Historical kline backfill (Phase 2, docs/ROADMAP.md).

Fetches historical OHLCV candles directly from Binance's REST klines
endpoint (``/fapi/v1/klines``) and persists them via
storage/repository.py, so the historical store doesn't have to wait on
weeks of live aggregation to have useful depth. Standalone script, not
wired into main.py's continuous runtime -- this is a one-shot/periodic
bulk job you run deliberately, not part of the always-on service set
(see docs/ARCHITECTURE.md §10 on deliberately not over-building).

Requests directly for whichever timeframe you ask for (1m, 5m, 15m,
1h, 4h, ...) rather than backfilling only 1m and re-aggregating
locally -- Binance serves every one of those intervals natively via
this same endpoint, so there's no reason to redo CandleAggregator's
work for historical data that's already timeframe-complete on
Binance's side.

Resumable by default: for each symbol, if --start isn't given, backfill
starts from the most recent candle already stored (via
repository.get_latest_candle_time), not from scratch -- so re-running
this after a gap (or on a schedule) only fetches what's missing. Pass
--start explicitly to force a specific window regardless of what's
already stored (upserts make this safe to overlap).

Usage:
    python tools/backfill_history.py --symbols BTCUSDT,ETHUSDT --timeframe 1h \\
        --start 2026-01-01 --end 2026-08-01
    python tools/backfill_history.py --symbols all --timeframe 1m --days-back 7
    python tools/backfill_history.py --symbols BTCUSDT,ETHUSDT --timeframe 1h \\
        --data-type mark_price --start 2026-01-01
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import time
from datetime import datetime, timezone
from decimal import Decimal

from core.config import get_config
from core.database import Database
from core.logging import configure_logging, get_logger
from market.events import CandleClosedEvent, MarkPriceKlineEvent
from market.rest_client import BinanceRestClient
from market.symbols import SymbolRegistry
from storage import repository
from storage.partitions import ensure_partitions_covering

log = get_logger(__name__)

_KLINES_PATH = "/fapi/v1/klines"
# Mark Price OHLC history -- same paging/limit semantics as /klines, but
# the price series Binance actually uses for margin and liquidation
# (not Last/traded price). Unlike funding rate and open interest, Binance
# DOES serve this retroactively, so there is no reason to let it start
# accumulating only from the first live run. See docs/DESIGN.md §9.
_MARK_PRICE_KLINES_PATH = "/fapi/v1/markPriceKlines"
_DATA_TYPES = ("candles", "mark_price")
_KLINES_WEIGHT = 10  # weight for limit=1500, the max page size we request
_PAGE_LIMIT = 1500

# Binance interval string -> bar duration in ms. Only the timeframes
# this project actually stores (see market/candles.py) are supported;
# extend this if a future phase needs a different one.
_TIMEFRAME_MS = {
    "1m": 60_000,
    "5m": 5 * 60_000,
    "15m": 15 * 60_000,
    "1h": 60 * 60_000,
    "4h": 4 * 60 * 60_000,
}


def _parse_date(s: str) -> int:
    """Parse a ``YYYY-MM-DD`` (or full ISO) date string into epoch ms, UTC."""
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return int(dt.timestamp() * 1000)


def _parse_klines(symbol: str, timeframe: str, raw: list) -> list[CandleClosedEvent]:
    """Convert Binance's raw kline arrays into CandleClosedEvent instances
    so they can go through the exact same repository.upsert_candles()
    path the live persistence service uses -- one write path, not two."""
    now_ms = int(time.time() * 1000)
    events = []
    for row in raw:
        try:
            events.append(
                CandleClosedEvent(
                    symbol=symbol,
                    timeframe=timeframe,
                    open_time_ms=int(row[0]),
                    open=Decimal(str(row[1])),
                    high=Decimal(str(row[2])),
                    low=Decimal(str(row[3])),
                    close=Decimal(str(row[4])),
                    volume=Decimal(str(row[5])),
                    quote_volume=Decimal(str(row[7])),
                    trade_count=int(row[8]),
                    timestamp_ms=now_ms,
                )
            )
        except (IndexError, TypeError, ValueError, ArithmeticError) as exc:
            log.warning("backfill.skip_malformed_row", symbol=symbol, error=str(exc))
    return events


def _parse_mark_price_klines(symbol: str, timeframe: str, raw: list) -> list[MarkPriceKlineEvent]:
    """Convert raw ``/fapi/v1/markPriceKlines`` rows into
    MarkPriceKlineEvent carriers. Row layout matches /klines for the
    first five fields (open_time, o, h, l, c); the volume-related
    fields Binance returns here are placeholders and are ignored."""
    now_ms = int(time.time() * 1000)
    events = []
    for row in raw:
        try:
            events.append(
                MarkPriceKlineEvent(
                    symbol=symbol,
                    timeframe=timeframe,
                    open_time_ms=int(row[0]),
                    open=Decimal(str(row[1])),
                    high=Decimal(str(row[2])),
                    low=Decimal(str(row[3])),
                    close=Decimal(str(row[4])),
                    timestamp_ms=now_ms,
                )
            )
        except (IndexError, TypeError, ValueError, ArithmeticError) as exc:
            log.warning("backfill.skip_malformed_mark_price_row", symbol=symbol, error=str(exc))
    return events


async def _backfill_symbol(
    rest_client: BinanceRestClient,
    database: Database,
    *,
    symbol: str,
    timeframe: str,
    start_ms: int,
    end_ms: int,
    data_type: str = "candles",
) -> int:
    path = _MARK_PRICE_KLINES_PATH if data_type == "mark_price" else _KLINES_PATH
    bar_ms = _TIMEFRAME_MS[timeframe]
    cursor = start_ms
    total_written = 0

    while cursor < end_ms:
        try:
            raw = await rest_client.get(
                path,
                params={
                    "symbol": symbol,
                    "interval": timeframe,
                    "startTime": cursor,
                    "endTime": end_ms,
                    "limit": _PAGE_LIMIT,
                },
                weight=_KLINES_WEIGHT,
            )
        except Exception:
            log.exception("backfill.page_fetch_failed", symbol=symbol, timeframe=timeframe, cursor=cursor)
            break

        if not raw:
            break

        # Separate variables per branch: the two parsers return different
        # event types, and reusing one name makes older mypy versions
        # reject the second assignment (and the upsert calls).
        if data_type == "mark_price":
            mark_events = _parse_mark_price_klines(symbol, timeframe, raw)
            if mark_events:
                async with database.session() as session:
                    await repository.upsert_mark_price_klines(session, mark_events)
                total_written += len(mark_events)
        else:
            candle_events = _parse_klines(symbol, timeframe, raw)
            if candle_events:
                async with database.session() as session:
                    await repository.upsert_candles(session, candle_events)
                total_written += len(candle_events)

        last_open_time = int(raw[-1][0])
        next_cursor = last_open_time + bar_ms
        if next_cursor <= cursor:
            # Defensive: guarantee forward progress even if Binance ever
            # returns a page that doesn't advance the cursor, so this
            # can't spin forever on a malformed/empty response.
            break
        cursor = next_cursor

        if len(raw) < _PAGE_LIMIT:
            break  # short page -- we've reached the end of available data

    log.info(
        "backfill.symbol_complete", symbol=symbol, timeframe=timeframe,
        data_type=data_type, rows_written=total_written,
    )
    return total_written


async def run(args: argparse.Namespace) -> None:
    config = get_config()
    configure_logging(config)

    data_type = getattr(args, "data_type", "candles")
    if data_type not in _DATA_TYPES:
        print(f"Unsupported --data-type {data_type!r}. Choose from: {list(_DATA_TYPES)}", file=sys.stderr)
        sys.exit(2)

    if args.timeframe not in _TIMEFRAME_MS:
        print(f"Unsupported --timeframe {args.timeframe!r}. Choose from: {sorted(_TIMEFRAME_MS)}", file=sys.stderr)
        sys.exit(2)

    end_ms = _parse_date(args.end) if args.end else int(time.time() * 1000)
    if args.start:
        start_ms = _parse_date(args.start)
    else:
        days_back = args.days_back or 30
        start_ms = end_ms - days_back * 24 * 60 * 60 * 1000

    database = Database(config.resolved_database_url)
    rest_client = BinanceRestClient(
        api_key=config.binance_api_key.get_secret_value(), testnet=config.binance_testnet,
    )

    await database.start()
    await rest_client.start()
    try:
        if args.symbols.strip().lower() == "all":
            registry = SymbolRegistry(rest_client)
            await registry.start()
            symbols = [s.name for s in registry.active()]
            await registry.stop()
        else:
            symbols = [s.strip().upper() for s in args.symbols.split(",") if s.strip()]

        if not symbols:
            print("No symbols resolved -- nothing to backfill.", file=sys.stderr)
            sys.exit(1)

        log.info(
            "backfill.starting",
            symbol_count=len(symbols),
            timeframe=args.timeframe,
            data_type=data_type,
            start=datetime.fromtimestamp(start_ms / 1000, tz=timezone.utc).isoformat(),
            end=datetime.fromtimestamp(end_ms / 1000, tz=timezone.utc).isoformat(),
        )

        if data_type == "candles":
            # `candles` is partitioned by month and the migration only
            # pre-creates a window around "now" -- a historical backfill
            # would otherwise fail on its first row outside that window.
            # (mark_price_klines is a plain table; nothing to ensure.)
            async with database.session() as session:
                await ensure_partitions_covering(session, table="candles", start_ms=start_ms, end_ms=end_ms)

        grand_total = 0
        for symbol in symbols:
            symbol_start = start_ms
            if not args.start:
                # Resume from where this symbol left off, if anything is
                # already stored -- see module docstring.
                async with database.session() as session:
                    if data_type == "mark_price":
                        latest = await repository.get_latest_mark_price_kline_time(
                            session, symbol=symbol, timeframe=args.timeframe,
                        )
                    else:
                        latest = await repository.get_latest_candle_time(
                            session, symbol=symbol, timeframe=args.timeframe,
                        )
                if latest is not None:
                    symbol_start = max(start_ms, latest + bar_ms_for(args.timeframe))

            written = await _backfill_symbol(
                rest_client, database,
                symbol=symbol, timeframe=args.timeframe,
                start_ms=symbol_start, end_ms=end_ms, data_type=data_type,
            )
            grand_total += written

        log.info("backfill.complete", symbols=len(symbols), data_type=data_type, total_rows_written=grand_total)
        print(f"Backfill complete: {grand_total} {data_type} rows written across {len(symbols)} symbol(s).")
    finally:
        await rest_client.stop()
        await database.stop()


def bar_ms_for(timeframe: str) -> int:
    return _TIMEFRAME_MS[timeframe]


def main() -> None:
    parser = argparse.ArgumentParser(description="Backfill historical klines from Binance into the DaevAI store.")
    parser.add_argument("--symbols", required=True, help="Comma-separated symbol list, or 'all' for every active symbol.")
    parser.add_argument(
        "--data-type", default="candles", choices=list(_DATA_TYPES),
        help="'candles' (Last-price OHLCV, default) or 'mark_price' (Mark Price OHLC, what Binance liquidates against).",
    )
    parser.add_argument("--timeframe", default="1h", help=f"One of {sorted(_TIMEFRAME_MS)}. Default: 1h.")
    parser.add_argument("--start", default=None, help="ISO date (YYYY-MM-DD). Default: resume from last stored candle, or --days-back.")
    parser.add_argument("--end", default=None, help="ISO date (YYYY-MM-DD). Default: now.")
    parser.add_argument("--days-back", type=int, default=None, help="Used when --start is omitted and nothing is stored yet. Default: 30.")
    args = parser.parse_args()
    asyncio.run(run(args))


if __name__ == "__main__":
    main()
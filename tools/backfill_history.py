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

Database-first by default: for each symbol, if --start isn't given, the
tool asks the database what it already has (earliest and latest stored
bar), works out which parts of the requested window are missing -- the
stretch BEFORE the earliest stored bar (typical: you started the live
collector first and now want history) and the stretch AFTER the latest --
fetches only those, upserts, then re-counts the stored bars in the window
and reports coverage. Holes strictly inside the stored range are not
refetched here; the coverage report shows them (tools/audit_gaps.py is
the planned repair tool). Pass --start explicitly to force the whole
window regardless of what's stored (upserts make overlap safe).

Only CLOSED bars are stored: the bar still in progress when you run is
skipped, because a partial bar written here would never be corrected
(the upsert keeps the first row written for a bar).

Exit status is 1 if any symbol had a failed page fetch.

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
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

# Make the project root importable when run as `python tools/backfill_history.py`
# (the other tools in this folder do the same).
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.config import get_config
from core.database import Database
from core.logging import configure_logging, get_logger
from market.events import (
    CandleClosedEvent,
    CandleProvenance,
    CandleQuality,
    MarkPriceKlineEvent,
)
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
        dt = dt.replace(tzinfo=UTC)
    return int(dt.timestamp() * 1000)


def _is_closed(row: list, now_ms: int) -> bool:
    """A kline row is final once its close time (index 6) is in the past."""
    return int(row[6]) < now_ms


def plan_missing_ranges(
    stored: tuple[int, int] | None, start_ms: int, end_ms: int, bar_ms: int,
) -> list[tuple[int, int]]:
    """Fetch windows ``[(from_ms, to_ms), ...]`` (``to_ms`` is the
    inclusive endTime to request) that cover the part of
    ``[start_ms, end_ms]`` not already stored, given the stored
    ``(earliest, latest)`` open times (``None`` = nothing stored).

    Only the stretch before the earliest and after the latest stored bar
    is planned; holes inside the stored range are left to the coverage
    report / audit tool.
    """
    if end_ms < start_ms:
        return []
    if stored is None:
        return [(start_ms, end_ms)]
    first, last = stored
    windows: list[tuple[int, int]] = []
    front_end = min(end_ms, first - 1)
    if front_end - start_ms >= bar_ms - 1:  # room for at least one whole bar
        windows.append((start_ms, front_end))
    tail_start = max(start_ms, last + bar_ms)
    if tail_start <= end_ms:
        windows.append((tail_start, end_ms))
    return windows


def expected_bar_count(start_ms: int, end_ms: int, bar_ms: int) -> tuple[int, int, int]:
    """``(first_bar_open, last_bar_open, expected_count)`` of whole bars
    in the window: the first bar opening at or after ``start_ms`` through
    the last bar that has fully closed by ``end_ms``."""
    first_bar = -(-start_ms // bar_ms) * bar_ms  # ceil to a bar boundary
    last_bar = ((end_ms - bar_ms) // bar_ms) * bar_ms
    if last_bar < first_bar:
        return first_bar, last_bar, 0
    return first_bar, last_bar, (last_bar - first_bar) // bar_ms + 1


def _parse_klines(symbol: str, timeframe: str, raw: list) -> list[CandleClosedEvent]:
    """Convert Binance's raw kline arrays into CandleClosedEvent instances
    so they can go through the exact same repository.upsert_candles()
    path the live persistence service uses -- one write path, not two."""
    now_ms = int(time.time() * 1000)
    events = []
    for row in raw:
        try:
            if not _is_closed(row, now_ms):
                continue  # still forming -- never store a partial bar
            open_time_ms = int(row[0])
            interval_ms = bar_ms_for(timeframe)
            if open_time_ms % interval_ms:
                log.warning("backfill.invalid_candle_boundary", symbol=symbol, timeframe=timeframe,
                            open_time_ms=open_time_ms)
                continue
            events.append(
                CandleClosedEvent(
                    symbol=symbol,
                    timeframe=timeframe,
                    open_time_ms=open_time_ms,
                    open=Decimal(str(row[1])),
                    high=Decimal(str(row[2])),
                    low=Decimal(str(row[3])),
                    close=Decimal(str(row[4])),
                    volume=Decimal(str(row[5])),
                    quote_volume=Decimal(str(row[7])),
                    trade_count=int(row[8]),
                    # Kline rows: [9] taker buy base volume, [10] taker buy quote volume.
                    taker_buy_volume=Decimal(str(row[9])),
                    taker_buy_quote_volume=Decimal(str(row[10])),
                    quality=CandleQuality.COMPLETE,
                    expected_count=1 if timeframe == "1m" else None,
                    received_count=1 if timeframe == "1m" else None,
                    provenance=CandleProvenance.REST_BACKFILL,
                    recovered=False,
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
            if not _is_closed(row, now_ms):
                continue  # still forming -- never store a partial bar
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
    failures: list[str] | None = None,
    overwrite: bool = False,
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
            if failures is not None:
                failures.append(symbol)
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
                    await repository.upsert_candles(session, candle_events, overwrite=overwrite)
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
    data_type = getattr(args, "data_type", "candles")
    overwrite = bool(getattr(args, "overwrite", False))
    if overwrite and (data_type != "candles" or not args.start):
        print("--overwrite needs --data-type candles and an explicit --start (it replaces stored rows "
              "in that window with Binance's closed bars).", file=sys.stderr)
        sys.exit(2)

    config = get_config()
    configure_logging(config)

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
            start=datetime.fromtimestamp(start_ms / 1000, tz=UTC).isoformat(),
            end=datetime.fromtimestamp(end_ms / 1000, tz=UTC).isoformat(),
        )

        if data_type == "candles":
            # `candles` is partitioned by month and the migration only
            # pre-creates a window around "now" -- a historical backfill
            # would otherwise fail on its first row outside that window.
            # (mark_price_klines is a plain table; nothing to ensure.)
            async with database.session() as session:
                await ensure_partitions_covering(session, table="candles", start_ms=start_ms, end_ms=end_ms)

        bar_ms = bar_ms_for(args.timeframe)
        first_bar, last_bar, expected = expected_bar_count(start_ms, end_ms, bar_ms)
        failures: list[str] = []
        incomplete: list[tuple[str, int]] = []
        grand_total = 0
        for symbol in symbols:
            if args.start:
                # Forced window: fetch all of it, whatever is stored.
                windows = [(start_ms, end_ms)]
            else:
                # Database-first: ask what is stored, fetch only what's
                # missing before the earliest / after the latest bar.
                async with database.session() as session:
                    if data_type == "mark_price":
                        stored = await repository.get_mark_price_kline_time_range(
                            session, symbol=symbol, timeframe=args.timeframe,
                        )
                    else:
                        stored = await repository.get_candle_time_range(
                            session, symbol=symbol, timeframe=args.timeframe,
                        )
                windows = plan_missing_ranges(stored, start_ms, end_ms, bar_ms)

            for win_start, win_end in windows:
                grand_total += await _backfill_symbol(
                    rest_client, database,
                    symbol=symbol, timeframe=args.timeframe,
                    start_ms=win_start, end_ms=win_end, data_type=data_type, failures=failures,
                    overwrite=overwrite,
                )

            # Re-read: how many whole bars of the window are now stored?
            if expected > 0:
                async with database.session() as session:
                    count_fn = (
                        repository.count_mark_price_klines_between
                        if data_type == "mark_price" else repository.count_candles_between
                    )
                    have = await count_fn(
                        session, symbol=symbol, timeframe=args.timeframe,
                        start_ms=first_bar, end_ms=last_bar,
                    )
                if have < expected:
                    incomplete.append((symbol, expected - have))
                    log.info("backfill.coverage_gap", symbol=symbol, stored=have, expected=expected,
                             missing=expected - have)

        log.info("backfill.complete", symbols=len(symbols), data_type=data_type, total_rows_written=grand_total)
        print(f"Backfill complete: {grand_total} {data_type} rows written across {len(symbols)} symbol(s).")
        if expected > 0:
            print(
                f"Coverage of the window ({expected} bars each): "
                f"{len(symbols) - len(incomplete)} symbol(s) complete, {len(incomplete)} with missing bars."
            )
            if incomplete:
                worst = sorted(incomplete, key=lambda t: -t[1])[:10]
                print("  Most missing: " + ", ".join(f"{sym} ({n})" for sym, n in worst))
                print("  Missing bars can be genuine (a symbol listed inside the window) or holes inside the "
                      "stored range; re-run with --start to force a refetch of the whole window.")
        if failures:
            bad = sorted(set(failures))
            print(f"FAILED page fetches for {len(bad)} symbol(s): {', '.join(bad[:20])}", file=sys.stderr)
            sys.exit(1)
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
    parser.add_argument(
        "--overwrite", action="store_true",
        help="Candles only; needs --start. Replace rows already stored in the window with Binance's closed bars "
             "(repairs partial bars and fills taker-buy volume on older rows). Without it existing rows are kept.",
    )
    parser.add_argument("--days-back", type=int, default=None, help="Used when --start is omitted and nothing is stored yet. Default: 30.")
    args = parser.parse_args()
    asyncio.run(run(args))


if __name__ == "__main__":
    main()

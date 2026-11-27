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
    python tools/backfill_history.py --symbols all --profile paper-warmup --end 2026-11-26 --estimate
    python tools/backfill_history.py --symbols all --profile research-4h --end 2026-11-26 --estimate
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from collections.abc import Iterable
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
from strategy.ema_cross import EmaCrossStrategy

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

# This deliberately matches main._build_paper_service's startup loader: it
# reads the prior 120 closed bars at PAPER_TIMEFRAME. The strategy itself can
# operate after fewer bars, but a 120-bar repair gives its EMA/ATR state a
# substantially longer verified run and makes the repair profile useful for a
# restart rather than merely enough to pass the first eligibility check.
_PAPER_WARMUP_BARS = 120
_PAPER_MIN_STRATEGY_BARS = EmaCrossStrategy().warmup_bars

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


class RequestBudget:
    """Per-run hard cap for Binance request weight; persisted pages remain resumable."""

    def __init__(self, maximum: int | None) -> None:
        if maximum is not None and maximum < _KLINES_WEIGHT:
            raise ValueError(f"--max-request-weight must be at least {_KLINES_WEIGHT}")
        self.maximum = maximum
        self.used = 0
        self.exhausted = False

    def reserve(self, weight: int) -> bool:
        if self.maximum is not None and self.used + weight > self.maximum:
            self.exhausted = True
            return False
        self.used += weight
        return True


class ResumeCheckpoint:
    """Small atomic page cursor file for a fixed, explicit repair window."""

    def __init__(self, path: Path, signature: dict[str, object]) -> None:
        self.path = path
        self.signature = signature
        self.cursors: dict[str, int] = {}
        if path.exists():
            saved = json.loads(path.read_text(encoding="utf-8"))
            if saved.get("signature") != signature:
                raise ValueError("checkpoint arguments differ; use the original window or a new --checkpoint path")
            self.cursors = {str(k): int(v) for k, v in saved.get("cursors", {}).items()}

    @staticmethod
    def key(symbol: str, window_start_ms: int) -> str:
        return f"{symbol}:{window_start_ms}"

    def cursor(self, symbol: str, window_start_ms: int) -> int:
        return self.cursors.get(self.key(symbol, window_start_ms), window_start_ms)

    def advance(self, symbol: str, window_start_ms: int, next_open_ms: int) -> None:
        self.cursors[self.key(symbol, window_start_ms)] = next_open_ms
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(self.path.suffix + ".tmp")
        temporary.write_text(json.dumps({"signature": self.signature, "cursors": self.cursors}, indent=2),
                             encoding="utf-8")
        temporary.replace(self.path)


def estimate_request_weight(bar_count: int) -> int:
    """Upper bound for full Binance pages at the current 1,500-row page size."""
    if bar_count <= 0:
        return 0
    return -(-bar_count // _PAGE_LIMIT) * _KLINES_WEIGHT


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


def paper_warmup_window(end_ms: int, timeframe: str) -> tuple[int, int]:
    """The 120 completed configured-paper-timeframe bars before ``end_ms``.

    ``end_ms`` is rounded down to the next strategy-bar boundary, making it
    an exclusive boundary. The currently forming bar is never requested or
    counted as warmup coverage.
    """
    bar_ms = bar_ms_for(timeframe)
    closed_end_ms = end_ms // bar_ms * bar_ms
    return closed_end_ms - _PAPER_WARMUP_BARS * bar_ms, closed_end_ms


def profile_timeframe(
    profile: str | None, requested_timeframe: str | None, paper_timeframe: str,
) -> str:
    """Resolve profile timeframes without silently diverging from paper."""
    if profile == "paper-warmup":
        if requested_timeframe is not None and requested_timeframe != paper_timeframe:
            raise ValueError(
                f"--profile paper-warmup follows configured PAPER_TIMEFRAME={paper_timeframe!r}; "
                "omit --timeframe or make it match."
            )
        return paper_timeframe
    if profile == "research-4h":
        return requested_timeframe or "4h"
    return requested_timeframe or "1h"


def trailing_complete_bars(open_times: Iterable[int], *, last_open_ms: int, bar_ms: int) -> int:
    """Count the consecutive verified bars ending at an expected close.

    This intentionally measures a trailing run, not just a total count:
    a complete bar before a later gap cannot warm the incremental strategy
    state safely.
    """
    available = set(open_times)
    count = 0
    cursor = last_open_ms
    while cursor in available:
        count += 1
        cursor -= bar_ms
    return count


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
    request_budget: RequestBudget | None = None,
    checkpoint: ResumeCheckpoint | None = None,
    checkpoint_start_ms: int | None = None,
) -> int:
    path = _MARK_PRICE_KLINES_PATH if data_type == "mark_price" else _KLINES_PATH
    bar_ms = _TIMEFRAME_MS[timeframe]
    cursor = start_ms
    original_start_ms = start_ms if checkpoint_start_ms is None else checkpoint_start_ms
    total_written = 0

    while cursor < end_ms:
        if request_budget is not None and not request_budget.reserve(_KLINES_WEIGHT):
            break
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
            if checkpoint is not None:
                checkpoint.advance(symbol, original_start_ms, end_ms)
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
        if checkpoint is not None:
            # Each page is committed before the checkpoint moves. A short
            # page means the venue has no more history in this window.
            checkpoint.advance(
                symbol, original_start_ms,
                next_cursor if len(raw) >= _PAGE_LIMIT and next_cursor < end_ms else end_ms,
            )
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
    profile = getattr(args, "profile", None)
    profile_key = profile if isinstance(profile, str) else ""
    # Pure argument guards run before configuration is loaded, so a refused
    # destructive request fails fast and never depends on database/API settings.
    if overwrite and (data_type != "candles" or not args.start):
        print("--overwrite needs --data-type candles and an explicit --start (it replaces stored rows "
              "in that window with Binance's closed bars).", file=sys.stderr)
        sys.exit(2)

    config = get_config()
    try:
        timeframe = profile_timeframe(profile_key or None, getattr(args, "timeframe", None), config.paper_timeframe)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(2)

    configure_logging(config)

    if data_type not in _DATA_TYPES:
        print(f"Unsupported --data-type {data_type!r}. Choose from: {list(_DATA_TYPES)}", file=sys.stderr)
        sys.exit(2)

    if profile not in (None, "paper-warmup", "research-4h"):
        print("--profile must be paper-warmup or research-4h", file=sys.stderr)
        sys.exit(2)
    if profile == "paper-warmup" and data_type != "candles":
        print("--profile paper-warmup requires --data-type candles (the paper strategy uses candle bars).",
              file=sys.stderr)
        sys.exit(2)
    if timeframe not in _TIMEFRAME_MS:
        print(f"Unsupported --timeframe {timeframe!r}. Choose from: {sorted(_TIMEFRAME_MS)}", file=sys.stderr)
        sys.exit(2)

    requested_end_ms = _parse_date(args.end) if args.end else int(time.time() * 1000)
    if profile == "paper-warmup":
        if args.start:
            print("--profile paper-warmup chooses its 120-bar window; do not combine it with --start.",
                  file=sys.stderr)
            sys.exit(2)
        start_ms, end_ms = paper_warmup_window(requested_end_ms, timeframe)
    elif args.start:
        end_ms = requested_end_ms
        start_ms = _parse_date(args.start)
    elif profile == "research-4h":
        end_ms = requested_end_ms
        start_ms = end_ms - 365 * 24 * 60 * 60 * 1000
    else:
        end_ms = requested_end_ms
        days_back = args.days_back or 30
        start_ms = end_ms - days_back * 24 * 60 * 60 * 1000

    checkpoint_path = getattr(args, "checkpoint", None)
    if checkpoint_path and not args.end:
        print("--checkpoint requires a fixed --end so the same run can resume safely.", file=sys.stderr)
        sys.exit(2)
    max_request_weight = getattr(args, "max_request_weight", None)
    try:
        request_budget = RequestBudget(max_request_weight)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(2)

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

        signature = {
            "symbols": sorted(symbols), "timeframe": timeframe, "data_type": data_type,
            "start_ms": start_ms, "end_ms": end_ms, "overwrite": overwrite,
        }
        checkpoint = ResumeCheckpoint(Path(checkpoint_path), signature) if checkpoint_path else None

        log.info(
            "backfill.starting",
            symbol_count=len(symbols),
            timeframe=timeframe,
            data_type=data_type,
            start=datetime.fromtimestamp(start_ms / 1000, tz=UTC).isoformat(),
            end=datetime.fromtimestamp(end_ms / 1000, tz=UTC).isoformat(),
        )

        if data_type == "candles" and not getattr(args, "estimate", False):
            # `candles` is partitioned by month and the migration only
            # pre-creates a window around "now" -- a historical backfill
            # would otherwise fail on its first row outside that window.
            # (mark_price_klines is a plain table; nothing to ensure.)
            async with database.session() as session:
                await ensure_partitions_covering(session, table="candles", start_ms=start_ms, end_ms=end_ms)

        bar_ms = bar_ms_for(timeframe)
        first_bar, last_bar, expected = expected_bar_count(start_ms, end_ms, bar_ms)
        failures: list[str] = []
        incomplete: list[tuple[str, int]] = []
        insufficient_paper_warmup: list[tuple[str, int]] = []
        grand_total = 0
        estimated_rows = 0
        estimated_weight = 0
        force_window = bool(args.start or profile)
        for index, symbol in enumerate(symbols):
            if force_window:
                # Explicit/profile windows are verification windows, including
                # UNKNOWN/INCOMPLETE rows within the stored range.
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
                            session, symbol=symbol, timeframe=timeframe,
                        )
                windows = plan_missing_ranges(stored, start_ms, end_ms, bar_ms)

            estimated_rows += sum(expected_bar_count(lo, hi, bar_ms)[2] for lo, hi in windows)
            estimated_weight += sum(
                estimate_request_weight(expected_bar_count(lo, hi, bar_ms)[2]) for lo, hi in windows
            )

            if getattr(args, "estimate", False):
                continue

            for win_start, win_end in windows:
                resume_start = checkpoint.cursor(symbol, win_start) if checkpoint is not None else win_start
                if resume_start >= win_end:
                    continue
                grand_total += await _backfill_symbol(
                    rest_client, database,
                    symbol=symbol, timeframe=timeframe,
                    start_ms=resume_start, end_ms=win_end, data_type=data_type, failures=failures,
                    overwrite=overwrite, request_budget=request_budget, checkpoint=checkpoint,
                    checkpoint_start_ms=win_start,
                )
                if request_budget.exhausted:
                    break

            # Re-read: how many whole bars of the window are now stored?
            if expected > 0:
                async with database.session() as session:
                    count_fn = (
                        repository.count_mark_price_klines_between
                        if data_type == "mark_price" else repository.count_complete_candles_between
                    )
                    have = await count_fn(
                        session, symbol=symbol, timeframe=timeframe,
                        start_ms=first_bar, end_ms=last_bar,
                    )
                if have < expected:
                    incomplete.append((symbol, expected - have))
                    log.info("backfill.coverage_gap", symbol=symbol, stored=have, expected=expected,
                             missing=expected - have)
                if profile == "paper-warmup":
                    async with database.session() as session:
                        rows = await repository.get_candles(
                            session, symbol=symbol, timeframe=timeframe,
                            start_ms=first_bar, end_ms=last_bar + bar_ms,
                        )
                    contiguous = trailing_complete_bars(
                        (row.open_time_ms for row in rows if row.quality == CandleQuality.COMPLETE.value),
                        last_open_ms=last_bar, bar_ms=bar_ms,
                    )
                    if contiguous < _PAPER_MIN_STRATEGY_BARS:
                        insufficient_paper_warmup.append((symbol, contiguous))
                        log.info(
                            "backfill.paper_warmup_insufficient", symbol=symbol,
                            verified_trailing_bars=contiguous,
                            required_bars=_PAPER_MIN_STRATEGY_BARS,
                            timeframe=timeframe,
                        )

            if request_budget.exhausted:
                # Keep the report honest about symbols not visited in this
                # invocation. A subsequent run with the same checkpoint resumes.
                later_symbols = symbols[index + 1:]
                incomplete.extend((later, expected) for later in later_symbols if expected > 0)
                if profile == "paper-warmup":
                    insufficient_paper_warmup.extend((later, 0) for later in later_symbols)
                break

        if getattr(args, "estimate", False):
            print("Estimate only; no partitions or candle rows were changed.")
            print(f"Planned window: {timeframe}, {len(symbols)} symbol(s), up to {estimated_rows:,} bars.")
            if profile == "paper-warmup":
                print(
                    f"Paper warmup target: {_PAPER_WARMUP_BARS} closed {timeframe} bars per symbol; "
                    f"the current strategy requires {_PAPER_MIN_STRATEGY_BARS} trailing verified bars."
                )
            print(f"Upper-bound request weight at {_PAGE_LIMIT} rows/page: {estimated_weight:,}.")
            print("Use --max-request-weight to cap each run; use a fixed --end and --checkpoint to resume.")
            return

        log.info("backfill.complete", symbols=len(symbols), data_type=data_type,
                 total_rows_written=grand_total, request_weight=request_budget.used)
        print(f"Backfill complete: {grand_total} {data_type} rows written across {len(symbols)} symbol(s).")
        if max_request_weight is not None:
            print(f"Binance request weight used: {request_budget.used} / {max_request_weight}.")
        if checkpoint is not None:
            print(f"Resume checkpoint: {checkpoint.path}")
        if expected > 0:
            print(
                f"Coverage of the window ({expected} bars each): "
                f"{len(symbols) - len(incomplete)} symbol(s) complete, {len(incomplete)} with missing bars."
            )
            if incomplete:
                worst = sorted(incomplete, key=lambda t: -t[1])[:10]
                print("  Most missing: " + ", ".join(f"{sym} ({n})" for sym, n in worst))
                print("  Missing bars can be genuine (a symbol listed inside the window) or holes in stored data. "
                      "Re-run with the same fixed window and checkpoint to resume; use a new checkpoint to restart.")
        if profile == "paper-warmup":
            ready = len(symbols) - len(insufficient_paper_warmup)
            print(
                f"Paper strategy warmup: {ready}/{len(symbols)} symbol(s) have at least "
                f"{_PAPER_MIN_STRATEGY_BARS} trailing verified {timeframe} bars."
            )
            if insufficient_paper_warmup:
                worst_warmups = sorted(insufficient_paper_warmup, key=lambda item: (item[1], item[0]))[:10]
                print(
                    "  Insufficient contiguous verified warmup: "
                    + ", ".join(
                        f"{symbol} ({have}/{_PAPER_MIN_STRATEGY_BARS})" for symbol, have in worst_warmups
                    )
                )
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
    parser.add_argument("--timeframe", default=None, help=f"One of {sorted(_TIMEFRAME_MS)}. Default: 1h, or the profile timeframe.")
    parser.add_argument(
        "--profile", choices=("paper-warmup", "research-4h"),
        help="Prioritized verification window: prior 120 closed PAPER_TIMEFRAME bars, or prior 365d of 4h bars.",
    )
    parser.add_argument("--start", default=None, help="ISO date (YYYY-MM-DD). Default: resume from last stored candle, or --days-back.")
    parser.add_argument("--end", default=None, help="ISO date (YYYY-MM-DD). Default: now.")
    parser.add_argument("--estimate", action="store_true", help="Report planned bars and an upper-bound kline request weight; do not alter candle data.")
    parser.add_argument("--max-request-weight", type=int, default=None, help="Hard per-run Binance kline request-weight cap; pages already committed remain available for resume.")
    parser.add_argument("--checkpoint", default=None, help="Atomic JSON page cursor for a fixed --end window; reuse the same arguments to resume.")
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
"""
Settled funding-rate history backfill (P0-C, DAI-02).

Fetches exact historical funding settlements from Binance's
``/fapi/v1/fundingRate`` and stores them in ``funding_settlements`` (migration
c5d9a3e7f128). The live ``funding_rates`` snapshot table is not touched. The
backtester then charges real settled rates instead of an assumed 0.01 % per 8 h.

Rate limits (per the Binance docs): with ``limit`` <= 200 this endpoint shares a
500 requests / 5 min / IP budget with ``/fapi/v1/fundingInfo``; with ``limit`` >
200 the budget drops to 100 / 5 min. This tool therefore pages with ``limit`` 200
(the default and the maximum it accepts) and stays under its own, lower cap
(``--requests-per-5min``, default 300) because the live collector shares the
server's IP. A 429/418 reply stops the whole run; nothing is retried in a loop.

Resumable and idempotent: unless ``--start`` is given, each symbol resumes after
its newest stored settlement, every page is committed before the next request,
and an existing (symbol, settlement) row is never rewritten.

Only ``Regular`` rates are stored. ``Special`` rates (extra funding from stock
dividends) are counted and reported, never silently stored or dropped.

Do not assume the endpoint returns a full year for every symbol: run
``--dry-run`` first on three symbols and read the earliest/latest/count it
reports. ``--dry-run`` fetches but writes nothing. ``--estimate`` makes no
funding requests and writes nothing (``--symbols all`` still reads exchange info once).

Usage:
    python tools/backfill_funding.py --symbols BTCUSDT,ETHUSDT,CYBERUSDT --dry-run
    python tools/backfill_funding.py --symbols all --estimate
    python tools/backfill_funding.py --symbols all --days-back 400
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import time
from collections import deque
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from math import ceil, isfinite
from pathlib import Path
from typing import Any

# Make the project root importable when run as `python tools/backfill_funding.py`.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.config import get_config
from core.database import Database
from core.exceptions import MarketDataError, RateLimitError
from core.logging import configure_logging, get_logger
from market.rest_client import BinanceRestClient
from market.symbols import SymbolRegistry
from storage import repository

log = get_logger(__name__)

FUNDING_PATH = "/fapi/v1/fundingRate"
SOURCE = "binance_fundingRate"
PAGE_LIMIT = 200  # <= 200 uses the 500/5min bucket; > 200 only 100/5min
WINDOW_S = 300.0
DEFAULT_REQUESTS_PER_WINDOW = 300
_HOUR_MS = 3_600_000


class RequestWindow:
    """Sliding-window cap on requests; ``acquire`` waits instead of exceeding it."""

    def __init__(
        self, maximum: int, window_s: float = WINDOW_S, *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        if maximum < 1:
            raise ValueError("requests per window must be at least 1")
        if maximum > 500:
            raise ValueError("requests per window must not exceed Binance's 500 per 5 minutes")
        self.maximum = maximum
        self._window_s = window_s
        self._clock = clock
        self._sleep = sleep
        self._stamps: deque[float] = deque()
        self.used = 0

    async def acquire(self) -> None:
        while True:
            now = self._clock()
            while self._stamps and now - self._stamps[0] >= self._window_s:
                self._stamps.popleft()
            if len(self._stamps) < self.maximum:
                self._stamps.append(now)
                self.used += 1
                return
            await self._sleep(max(0.0, self._window_s - (now - self._stamps[0])) + 0.01)


@dataclass(slots=True)
class SymbolReport:
    symbol: str
    requests: int = 0
    rows: int = 0
    special_skipped: int = 0
    first_ms: int | None = None
    last_ms: int | None = None
    error: str = ""
    rejected_rows: int = 0


@dataclass(slots=True)
class RunReport:
    symbols: list[SymbolReport] = field(default_factory=list)
    stopped_by_rate_limit: bool = False

    @property
    def failures(self) -> list[SymbolReport]:
        return [r for r in self.symbols if r.error]


def parse_rows(symbol: str, raw: object, observed_ms: int) -> tuple[list[dict[str, Any]], int, int]:
    """Return (rows to store, Special rows skipped, malformed rows rejected)."""
    if not isinstance(raw, list):
        raise MarketDataError(f"{symbol}: fundingRate reply is not a list")
    rows: list[dict[str, Any]] = []
    special = rejected = 0
    for item in raw:
        try:
            if not isinstance(item, dict) or str(item["symbol"]).upper() != symbol:
                raise ValueError("wrong symbol")
            settlement_ms = int(item["fundingTime"])
            rate = Decimal(str(item["fundingRate"]))
            if settlement_ms <= 0 or not rate.is_finite() or not isfinite(float(rate)):
                raise ValueError("bad value")
            if abs(rate) >= Decimal(1):  # column is NUMERIC(12,10); a rate of 100 % is not real
                raise ValueError("rate out of range")
            mark_raw = item.get("markPrice")
            mark = Decimal(str(mark_raw)) if mark_raw not in (None, "") else None
            if mark is not None and (not mark.is_finite() or mark <= 0):
                mark = None
        except (KeyError, ValueError, TypeError, InvalidOperation):
            rejected += 1
            continue
        if str(item.get("rateType", "Regular")) != "Regular":
            special += 1
            continue
        rows.append({
            "symbol": symbol, "settlement_ms": settlement_ms, "rate": rate, "mark_price": mark,
            "source": SOURCE, "observed_ms": observed_ms,
        })
    return rows, special, rejected


Getter = Callable[..., Awaitable[Any]]
Writer = Callable[[list[dict[str, Any]]], Awaitable[None]]


async def backfill_symbol(
    get: Getter, symbol: str, start_ms: int, end_ms: int, window: RequestWindow, *,
    write: Writer | None, now_ms: Callable[[], int], limit: int = PAGE_LIMIT,
    max_requests: int | None = None, request_counter: list[int] | None = None,
) -> SymbolReport:
    """Page forward from ``start_ms`` (inclusive) to ``end_ms`` (inclusive). Commits each page
    through ``write`` before the next request. Raises RateLimitError to the caller."""
    if not 1 <= limit <= PAGE_LIMIT:
        raise ValueError(f"limit must be 1..{PAGE_LIMIT}")
    report = SymbolReport(symbol)
    cursor = start_ms
    while cursor <= end_ms:
        if max_requests is not None and request_counter is not None and request_counter[0] >= max_requests:
            report.error = "request cap reached"
            return report
        await window.acquire()
        if request_counter is not None:
            request_counter[0] += 1
        raw = await get(FUNDING_PATH, {"symbol": symbol, "startTime": cursor, "endTime": end_ms, "limit": limit})
        report.requests += 1
        rows, special, rejected = parse_rows(symbol, raw, now_ms())
        report.special_skipped += special
        report.rejected_rows += rejected
        times = [int(item["fundingTime"]) for item in raw if isinstance(item, dict) and "fundingTime" in item]
        if rows and write is not None:
            await write(rows)
        report.rows += len(rows)
        for row in rows:
            t = int(row["settlement_ms"])
            report.first_ms = t if report.first_ms is None else min(report.first_ms, t)
            report.last_ms = t if report.last_ms is None else max(report.last_ms, t)
        if len(raw) < limit or not times:
            return report
        next_cursor = max(times) + 1
        if next_cursor <= cursor:  # a page that does not advance would loop forever
            report.error = "page did not advance"
            return report
        cursor = next_cursor
    return report


def estimate_requests(symbols: int, days: float) -> tuple[int, int]:
    """(lowest, highest) request count. Lowest assumes 8 h funding, highest 1 h funding."""
    low = ceil(days * 3 / PAGE_LIMIT) + 1
    high = ceil(days * 24 / PAGE_LIMIT) + 1
    return symbols * low, symbols * high


def _iso(ms: int | None) -> str:
    return "-" if ms is None else datetime.fromtimestamp(ms / 1000, tz=UTC).strftime("%Y-%m-%d %H:%M")


def _parse_date(value: str) -> int:
    return int(datetime.fromisoformat(value).replace(tzinfo=UTC).timestamp() * 1000)


async def _resolve_symbols(rest: BinanceRestClient, spec: str) -> list[str]:
    if spec.strip().lower() != "all":
        return [s.strip().upper() for s in spec.split(",") if s.strip()]
    registry = SymbolRegistry(rest)
    await registry.start()
    try:
        return sorted(s.name for s in registry.active())
    finally:
        await registry.stop()


async def run(args: argparse.Namespace) -> int:
    now_ms = int(time.time() * 1000)
    end_ms = _parse_date(args.end) if args.end else now_ms
    start_arg = _parse_date(args.start) if args.start else None
    days = (end_ms - (start_arg if start_arg is not None else end_ms - args.days_back * 86_400_000)) / 86_400_000
    window = RequestWindow(args.requests_per_5min)

    config = get_config()
    configure_logging(config)
    rest = BinanceRestClient(api_key=config.binance_api_key.get_secret_value(), testnet=config.binance_testnet)
    database = Database(config.resolved_database_url)
    report = RunReport()
    counter = [0]
    await rest.start()
    try:
        symbols = await _resolve_symbols(rest, args.symbols)
        if not symbols:
            print("No symbols resolved -- nothing to do.", file=sys.stderr)
            return 1
        low, high = estimate_requests(len(symbols), days)
        print(f"{len(symbols)} symbols, {days:.0f} days: about {low:,}-{high:,} requests "
              f"(~{low / args.requests_per_5min * 5:,.0f}-{high / args.requests_per_5min * 5:,.0f} min at "
              f"{args.requests_per_5min} per 5 min)")
        if args.estimate:
            return 0
        await database.start()
        try:
            for symbol in symbols:
                start_ms = start_arg if start_arg is not None else end_ms - args.days_back * 86_400_000
                if start_arg is None and not args.dry_run:
                    async with database.session() as session:
                        latest = await repository.latest_funding_settlement_ms(session, symbol)
                    if latest is not None:
                        start_ms = max(start_ms, latest + 1)

                async def write(rows: list[dict[str, Any]]) -> None:
                    async with database.session() as session:
                        await repository.upsert_funding_settlements(session, rows)

                try:
                    sym = await backfill_symbol(
                        rest.get, symbol, start_ms, end_ms, window,
                        write=None if args.dry_run else write, now_ms=lambda: int(time.time() * 1000),
                        max_requests=args.max_requests, request_counter=counter,
                    )
                except RateLimitError as exc:
                    report.stopped_by_rate_limit = True
                    report.symbols.append(SymbolReport(symbol, error=f"rate limited: {exc}"))
                    break
                except MarketDataError as exc:
                    sym = SymbolReport(symbol, error=str(exc)[:200])
                report.symbols.append(sym)
                print(f"{symbol:<16} requests {sym.requests:>3} rows {sym.rows:>6} "
                      f"{_iso(sym.first_ms)} .. {_iso(sym.last_ms)}"
                      + (f"  special {sym.special_skipped}" if sym.special_skipped else "")
                      + (f"  rejected {sym.rejected_rows}" if sym.rejected_rows else "")
                      + (f"  ERROR {sym.error}" if sym.error else ""))
                if sym.error == "request cap reached":
                    break
                if args.pause:
                    await asyncio.sleep(args.pause)
        finally:
            await database.stop()
    finally:
        await rest.stop()

    total = sum(r.rows for r in report.symbols)
    mode = "DRY RUN (nothing written)" if args.dry_run else "stored"
    print(f"\n{mode}: {total:,} settlements, {counter[0]} requests, {len(report.failures)} symbol(s) with errors"
          + ("; STOPPED: Binance rate limit" if report.stopped_by_rate_limit else ""))
    return 1 if report.failures else 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Backfill settled funding rates from Binance into funding_settlements.")
    p.add_argument("--symbols", required=True, help="Comma-separated symbols, or 'all' for every active symbol.")
    p.add_argument("--start", default=None, help="ISO date. Default: resume after the newest stored settlement.")
    p.add_argument("--end", default=None, help="ISO date. Default: now.")
    p.add_argument("--days-back", type=int, default=365, help="Window when no --start and nothing stored. Default 365.")
    p.add_argument("--dry-run", action="store_true", help="Fetch and report, but write nothing.")
    p.add_argument("--estimate", action="store_true", help="Print the request estimate only; no network or database.")
    p.add_argument("--requests-per-5min", type=int, default=DEFAULT_REQUESTS_PER_WINDOW,
                   help="Own cap, below Binance's 500 per 5 min, because the collector shares the IP.")
    p.add_argument("--max-requests", type=int, default=None, help="Stop after this many requests (resumable).")
    p.add_argument("--pause", type=float, default=0.5, help="Seconds to wait between symbols.")
    return p


def main(argv: Sequence[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    try:
        sys.exit(asyncio.run(run(args)))
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()

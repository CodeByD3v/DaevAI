"""
Settled funding-rate history backfill (P0-C, DAI-02).

Fetches exact historical funding settlements from Binance's ``/fapi/v1/fundingRate`` and stores them in
``funding_settlements`` (migration c5d9a3e7f128). The live ``funding_rates`` snapshot table is not touched.

Documented vs local limits
    Documented (Binance USD-M futures docs, checked 2026-12-03): with ``limit`` <= 200 this endpoint
    shares a 500 requests / 5 min / IP budget with ``/fapi/v1/fundingInfo``; above 200 the budget is
    smaller. The docs page is not consistent about the default limit, so this tool always sends an
    explicit ``limit`` and time range. Local policy (not Binance's): page size 200, at most
    ``--requests-per-5min`` (default 300) requests in any 5 minutes because the live collector shares the
    server's IP, an overall ``--max-requests`` cap, and a pause between symbols.

Rate-limit safety
    The tool uses its own ``BinanceRestClient(max_retries=0)``: every physical request is one logical
    request, so the sliding-window budget and the overall cap count what Binance sees, and the first HTTP
    429/418 stops the whole run. The collector's client and its retry behaviour are not changed.

Validation and resumability
    A page is validated completely before any of it is used: wrong symbol, malformed or non-finite
    numbers, a timestamp outside the requested range or in the future, out-of-order rows, conflicting
    duplicates, an oversized page. Rows before the first rejected row are stored; nothing at or after it
    is, the cursor never moves past unverified data, and the symbol is reported INCOMPLETE. Pages are
    committed one by one and inserts are idempotent; an existing row is never rewritten and an existing
    row with a different rate or mark price is reported as a conflict and recorded as an issue. Only ``Regular`` rates are stored: ``Special``
    rates (stock-dividend funding) are counted, recorded as issues and never stored as settlements.

Completeness
    A finished pagination run is NOT proof that the stored history is complete: the endpoint may serve
    less history than requested, skip settlements, or return fewer rows than the venue produced. Coverage
    is judged afterwards from the stored exact settlements (backtest strict mode), never from "the run
    finished". Conflicting rows (different rate or mark price from a stored one) and ``Special`` rates are
    recorded in ``funding_settlement_issues``; strict research treats a symbol with such a record in its
    exposure window as unsupported until the evidence is reviewed.

Networks
    Rows carry ``source`` = ``binance_fundingRate:mainnet`` or ``:testnet`` (part of the primary key).
    The backtest loader reads mainnet only. The tool refuses testnet without ``--allow-testnet``.

Modes
    ``--estimate``  prints the request estimate only (``--symbols all`` still reads exchange info once).
    ``--dry-run``   fetches and validates, writes nothing, needs no database.
    default         resumes each symbol after its newest stored settlement (or ``--start``).
    ``--repair``    needs ``--start`` and ``--end``: fetches only the leading, trailing and internal gaps
                    that the stored evidence shows in that bounded window.

Exit status: 0 clean; 1 an error, rate limit or INCOMPLETE symbol; 2 invalid arguments; 3 finished but
with unsupported Special rates, rejected rows or conflicts to review.

Do not assume the endpoint returns a full year for every symbol: run ``--dry-run`` first on three symbols.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
import time
from collections import deque
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from math import ceil
from pathlib import Path
from typing import Any

# Make the project root importable when run as `python tools/backfill_funding.py`.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backtest.funding import analyse_gaps
from core.config import get_config
from core.database import Database
from core.exceptions import MarketDataError, RateLimitError
from core.logging import configure_logging, get_logger
from market.rest_client import BinanceRestClient
from market.symbols import SymbolRegistry
from storage import repository
from storage.models import (
    FUNDING_ISSUE_CONFLICT,
    FUNDING_ISSUE_SPECIAL,
    FUNDING_SETTLEMENT_SOURCE_MAINNET,
    FUNDING_SETTLEMENT_SOURCE_TESTNET,
)

log = get_logger(__name__)

FUNDING_PATH = "/fapi/v1/fundingRate"
PAGE_LIMIT = 200  # <= 200 uses the larger (500 / 5 min) bucket
WINDOW_S = 300.0
DEFAULT_REQUESTS_PER_WINDOW = 300
DEFAULT_MAX_REQUESTS = 2_500
MAX_DAYS_BACK = 2_000
EARLIEST_MS = int(datetime(2019, 9, 1, tzinfo=UTC).timestamp() * 1000)  # USD-M futures launch
FUTURE_TOLERANCE_MS = 60_000
_HOUR_MS = 3_600_000
_SYMBOL_RE = re.compile(r"^[A-Z0-9]{2,30}$")
MAX_REJECT_DETAILS = 5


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
class PageCheck:
    rows: list[dict[str, Any]] = field(default_factory=list)   # verified Regular rows, ascending
    special: int = 0
    special_times: list[int] = field(default_factory=list)
    conflict_times: list[tuple[int, str]] = field(default_factory=list)   # in-page conflicting duplicates
    identical_duplicates: int = 0
    rejected: list[str] = field(default_factory=list)          # reasons; the first one stops the page
    verified_through_ms: int | None = None                      # last timestamp verified in order
    full_page: bool = False


def _reject(symbol: str, index: int, why: str) -> str:
    return f"{symbol} row {index}: {why}"


def check_page(
    symbol: str, raw: object, *, request_start_ms: int, request_end_ms: int, now_ms: int,
    observed_ms: int, source: str, limit: int = PAGE_LIMIT,
) -> PageCheck:
    """Validate a whole response. Rows are accepted in order up to the first problem; the problem and
    everything after it are not used (no row, no timestamp, no cursor)."""
    check = PageCheck()
    if not isinstance(raw, list):
        check.rejected.append(f"{symbol}: reply is not a list")
        return check
    if len(raw) > limit:
        check.rejected.append(f"{symbol}: reply has {len(raw)} rows, more than the requested limit {limit}")
        return check
    check.full_page = len(raw) == limit
    last_t: int | None = None
    last_row: tuple[Decimal, Decimal | None, str] | None = None
    prev_verified: int | None = None
    for i, item in enumerate(raw):
        try:
            if not isinstance(item, dict):
                raise TypeError("not an object")
            if str(item.get("symbol", "")).upper() != symbol:
                raise ValueError("wrong symbol")
            raw_time = item["fundingTime"]
            if isinstance(raw_time, bool) or not isinstance(raw_time, int):
                raise TypeError("fundingTime is not an integer")
            if not request_start_ms <= raw_time <= request_end_ms:
                raise ValueError("fundingTime outside the requested range")
            if raw_time > now_ms + FUTURE_TOLERANCE_MS:
                raise ValueError("fundingTime is in the future")
            rate = Decimal(str(item["fundingRate"]))
            if not rate.is_finite() or abs(rate) >= Decimal(1):
                raise ValueError("fundingRate is not a plausible finite rate")
            mark_raw = item.get("markPrice")
            mark: Decimal | None = None
            if mark_raw not in (None, ""):
                mark = Decimal(str(mark_raw))
                if not mark.is_finite() or mark <= 0:
                    raise ValueError("markPrice is not a positive finite number")
            rate_type = str(item.get("rateType", "Regular"))
        except (KeyError, ValueError, TypeError, InvalidOperation) as exc:
            check.rejected.append(_reject(symbol, i, str(exc) or "malformed"))
            return check
        if last_t is not None:
            if raw_time < last_t:
                check.rejected.append(_reject(symbol, i, "rows are not in ascending order"))
                return check
            if raw_time == last_t:
                if last_row == (rate, mark, rate_type):
                    check.rejected.append(_reject(symbol, i, "duplicate fundingTime"))
                    return check
                # Two different observations of the same settlement: neither is verified. Withdraw the
                # earlier one from this page's results, keep the evidence as an issue, stop the page.
                check.rows = [r for r in check.rows if r["settlement_ms"] != raw_time]
                if check.special_times and check.special_times[-1] == raw_time:
                    check.special_times.pop()
                    check.special -= 1
                check.verified_through_ms = prev_verified
                check.conflict_times.append((raw_time, f"conflicting duplicate in one page: {last_row} vs {(rate, mark, rate_type)}"[:200]))
                check.rejected.append(_reject(symbol, i, "conflicting duplicate fundingTime"))
                return check
        prev_verified = check.verified_through_ms
        last_t, last_row = raw_time, (rate, mark, rate_type)
        check.verified_through_ms = raw_time
        if rate_type != "Regular":
            check.special += 1
            check.special_times.append(raw_time)
            continue
        check.rows.append({
            "symbol": symbol, "settlement_ms": raw_time, "source": source, "rate": rate, "mark_price": mark,
            "observed_ms": observed_ms,
        })
    return check


@dataclass(slots=True)
class SymbolReport:
    symbol: str
    requests: int = 0
    rows: int = 0
    stored: int = 0
    identical: int = 0
    conflicts: list[tuple[int, str, str]] = field(default_factory=list)
    special_skipped: int = 0
    rejected: list[str] = field(default_factory=list)
    first_ms: int | None = None
    last_ms: int | None = None
    complete: bool = True               # every requested range was verified end to end
    error: str = ""

    @property
    def needs_review(self) -> bool:
        return bool(self.special_skipped or self.rejected or self.conflicts)


@dataclass(slots=True)
class RunReport:
    symbols: list[SymbolReport] = field(default_factory=list)
    stopped_by_rate_limit: bool = False
    request_cap_reached: bool = False

    @property
    def incomplete(self) -> list[SymbolReport]:
        return [r for r in self.symbols if r.error or not r.complete]


Getter = Callable[..., Awaitable[Any]]
Writer = Callable[[list[dict[str, Any]]], Awaitable[repository.FundingStoreResult]]
IssueNote = Callable[[str, list[tuple[int, str]]], Awaitable[None]]


async def backfill_range(
    get: Getter, report: SymbolReport, start_ms: int, end_ms: int, window: RequestWindow, *,
    source: str, write: Writer | None, now_ms: Callable[[], int], limit: int = PAGE_LIMIT,
    request_counter: list[int] | None = None, max_requests: int | None = None, note: IssueNote | None = None,
) -> None:
    """Page ``[start_ms, end_ms]`` (inclusive) forward for ``report.symbol``. Each page is validated in
    full, its verified prefix committed, and the cursor advanced only over verified data. Rate-limit
    errors propagate; every other stop sets ``report.complete = False`` and ``report.error``."""
    if not 1 <= limit <= PAGE_LIMIT:
        raise ValueError(f"limit must be 1..{PAGE_LIMIT}")
    cursor = start_ms
    while cursor <= end_ms:
        if max_requests is not None and request_counter is not None and request_counter[0] >= max_requests:
            report.complete, report.error = False, "request cap reached"
            return
        await window.acquire()
        if request_counter is not None:
            request_counter[0] += 1
        raw = await get(FUNDING_PATH, {"symbol": report.symbol, "startTime": cursor, "endTime": end_ms, "limit": limit})
        report.requests += 1
        check = check_page(
            report.symbol, raw, request_start_ms=cursor, request_end_ms=end_ms, now_ms=now_ms(),
            observed_ms=now_ms(), source=source, limit=limit,
        )
        report.special_skipped += check.special
        if check.special_times and note is not None:
            await note(FUNDING_ISSUE_SPECIAL, [(t, "Special funding rate not stored") for t in check.special_times])
        if check.conflict_times and note is not None:
            await note(FUNDING_ISSUE_CONFLICT, check.conflict_times)
        report.identical += check.identical_duplicates
        if check.rows:
            if write is not None:
                result = await write(check.rows)
                report.stored += result.inserted
                report.identical += result.identical
                report.conflicts.extend((t, str(a), str(b)) for t, a, b in result.conflicting)
            report.rows += len(check.rows)
            times = [int(r["settlement_ms"]) for r in check.rows]
            report.first_ms = min(times) if report.first_ms is None else min(report.first_ms, *times)
            report.last_ms = max(times) if report.last_ms is None else max(report.last_ms, *times)
        if check.rejected:
            report.rejected.extend(check.rejected[:MAX_REJECT_DETAILS])
            report.complete, report.error = False, "page rejected; coverage after the last verified row is unverified"
            return
        if not check.full_page:
            return                                  # a short page ends the range: verified through end_ms
        if check.verified_through_ms is None:
            report.complete, report.error = False, "full page without a verified timestamp"
            return
        next_cursor = check.verified_through_ms + 1
        if next_cursor <= cursor:
            report.complete, report.error = False, "page did not advance"
            return
        cursor = next_cursor


def plan_repair_ranges(stored_ms: Sequence[int], start_ms: int, end_ms: int) -> list[tuple[int, int]]:
    """Bounded ``[from, to]`` fetch ranges inside ``[start_ms, end_ms]`` that the stored settlement
    evidence shows to be leading, trailing or internal gaps. With fewer than two stored settlements there
    is no evidence, so the whole window is returned. Ranges are merged and never exceed the window."""
    times = sorted(t for t in stored_ms if start_ms - 12 * _HOUR_MS <= t <= end_ms + 12 * _HOUR_MS)
    if len(times) < 2:
        return [(start_ms, end_ms)]
    ranges: list[tuple[int, int]] = []
    first_interval, last_interval = times[1] - times[0], times[-1] - times[-2]
    if times[0] - start_ms > first_interval:
        ranges.append((start_ms, times[0] - 1))
    if end_ms - times[-1] >= last_interval:
        ranges.append((times[-1] + 1, end_ms))
    missing, ambiguous = analyse_gaps(times)
    gaps = {(a, b) for _, a, b in missing} | set(ambiguous)
    ranges += [(a + 1, b - 1) for a, b in gaps if b - a > 1]
    clipped = sorted((max(a, start_ms), min(b, end_ms)) for a, b in ranges if b >= start_ms and a <= end_ms)
    merged: list[tuple[int, int]] = []
    for a, b in clipped:
        if a > b:
            continue
        if merged and a <= merged[-1][1] + 1:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))
    return merged


def estimate_requests(symbols: int, days: float) -> tuple[int, int]:
    """(lowest, highest) request count. Lowest assumes 8 h funding, highest 1 h funding."""
    low = ceil(days * 3 / PAGE_LIMIT) + 1
    high = ceil(days * 24 / PAGE_LIMIT) + 1
    return symbols * low, symbols * high


def _iso(ms: int | None) -> str:
    return "-" if ms is None else datetime.fromtimestamp(ms / 1000, tz=UTC).strftime("%Y-%m-%d %H:%M")


def parse_utc(value: str) -> int:
    """ISO date or datetime to UTC milliseconds. A timezone-aware value is converted (never relabelled);
    a naive one is taken as UTC."""
    try:
        parsed = datetime.fromisoformat(value.strip())
    except ValueError as exc:
        raise ValueError(f"not an ISO date/time: {value!r}") from exc
    parsed = parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)
    return int(parsed.timestamp() * 1000)


def parse_symbols(spec: str) -> list[str] | None:
    """``None`` means every active symbol; otherwise a validated, de-duplicated list."""
    if spec.strip().lower() == "all":
        return None
    out: list[str] = []
    for part in spec.split(","):
        name = part.strip().upper()
        if not name:
            continue
        if not _SYMBOL_RE.match(name):
            raise ValueError(f"invalid symbol {part!r}")
        if name not in out:
            out.append(name)
    if not out:
        raise ValueError("no symbols given")
    return out


def resolve_window(args: argparse.Namespace, now_ms: int) -> tuple[int | None, int]:
    """(explicit start or None, end) with every boundary validated."""
    end_ms = parse_utc(args.end) if args.end else now_ms
    start_ms = parse_utc(args.start) if args.start else None
    if end_ms > now_ms + FUTURE_TOLERANCE_MS:
        raise ValueError("--end is in the future")
    if end_ms <= EARLIEST_MS:
        raise ValueError("--end is before the USD-M futures launch (2019-09)")
    if start_ms is not None:
        if start_ms < EARLIEST_MS:
            raise ValueError("--start is before the USD-M futures launch (2019-09)")
        if start_ms >= end_ms:
            raise ValueError("--start must be before --end")
    if not 1 <= args.days_back <= MAX_DAYS_BACK:
        raise ValueError(f"--days-back must be 1..{MAX_DAYS_BACK}")
    if not 1 <= args.requests_per_5min <= 500:
        raise ValueError("--requests-per-5min must be 1..500")
    if args.max_requests is not None and args.max_requests < 1:
        raise ValueError("--max-requests must be at least 1")
    if args.pause < 0:
        raise ValueError("--pause must not be negative")
    if args.repair and (start_ms is None or not args.end):
        raise ValueError("--repair needs an explicit --start and --end (a bounded window)")
    if args.repair and args.dry_run:
        raise ValueError("--repair reads stored settlements; it cannot be combined with --dry-run")
    return start_ms, end_ms


def make_client(config: Any) -> BinanceRestClient:
    """A dedicated client with no retries: one logical request is one physical request, and the first
    429/418 raises RateLimitError. The collector's client is not touched."""
    return BinanceRestClient(api_key=config.binance_api_key.get_secret_value(), testnet=config.binance_testnet, max_retries=0)


async def _resolve_symbols(rest: BinanceRestClient, spec: list[str] | None) -> list[str]:
    if spec is not None:
        return spec
    registry = SymbolRegistry(rest)
    await registry.start()
    try:
        return sorted(s.name for s in registry.active())
    finally:
        await registry.stop()


def _report_dict(report: RunReport, requests: int, mode: str, source: str) -> dict[str, Any]:
    return {
        "mode": mode, "source": source, "requests": requests,
        "stopped_by_rate_limit": report.stopped_by_rate_limit, "request_cap_reached": report.request_cap_reached,
        "symbols": [
            {
                "symbol": r.symbol, "requests": r.requests, "rows": r.rows, "stored": r.stored,
                "identical": r.identical, "conflicts": r.conflicts, "special_skipped": r.special_skipped,
                "rejected": r.rejected, "first": _iso(r.first_ms), "last": _iso(r.last_ms),
                "complete": r.complete, "error": r.error,
            }
            for r in report.symbols
        ],
    }


async def run(args: argparse.Namespace) -> int:
    now_ms = int(time.time() * 1000)
    start_arg, end_ms = resolve_window(args, now_ms)
    spec = parse_symbols(args.symbols)
    config = get_config()
    configure_logging(config)
    if config.binance_testnet and not args.allow_testnet:
        print("Refusing to run against testnet without --allow-testnet (testnet history is stored separately and "
              "never read by the backtester).", file=sys.stderr)
        return 2
    source = FUNDING_SETTLEMENT_SOURCE_TESTNET if config.binance_testnet else FUNDING_SETTLEMENT_SOURCE_MAINNET
    window = RequestWindow(args.requests_per_5min)
    max_requests = args.max_requests if args.max_requests is not None else DEFAULT_MAX_REQUESTS
    rest = make_client(config)
    database = Database(config.resolved_database_url)
    report = RunReport()
    counter = [0]
    mode = "repair" if args.repair else "dry-run" if args.dry_run else "resume"
    await rest.start()
    try:
        symbols = await _resolve_symbols(rest, spec)
        if not symbols:
            print("No symbols resolved -- nothing to do.", file=sys.stderr)
            return 1
        span_ms = end_ms - (start_arg if start_arg is not None else end_ms - args.days_back * 86_400_000)
        low, high = estimate_requests(len(symbols), span_ms / 86_400_000)
        print(f"{len(symbols)} symbols, {span_ms / 86_400_000:.0f} days: about {low:,}-{high:,} requests "
              f"(~{low / args.requests_per_5min * 5:,.0f}-{high / args.requests_per_5min * 5:,.0f} min at "
              f"{args.requests_per_5min} per 5 min); run cap {max_requests:,}; source {source}")
        if args.estimate:
            return 0
        use_db = not args.dry_run
        if use_db:
            await database.start()
        try:
            for symbol in symbols:
                sym = SymbolReport(symbol)
                report.symbols.append(sym)

                async def write(rows: list[dict[str, Any]]) -> repository.FundingStoreResult:
                    async with database.session() as session:
                        return await repository.store_funding_settlements(session, rows)

                async def note(kind: str, items: list[tuple[int, str]], symbol: str = symbol) -> None:
                    async with database.session() as session:
                        await repository.record_funding_issues(
                            session, symbol, source, kind, items, int(time.time() * 1000),
                        )

                try:
                    if args.repair:
                        assert start_arg is not None
                        async with database.session() as session:
                            stored = await repository.funding_settlement_times(
                                session, symbol, source, start_arg - 12 * _HOUR_MS, end_ms + 12 * _HOUR_MS,
                            )
                        ranges = plan_repair_ranges(stored, start_arg, end_ms)
                    else:
                        start_ms = start_arg if start_arg is not None else end_ms - args.days_back * 86_400_000
                        if start_arg is None and use_db:
                            async with database.session() as session:
                                latest = await repository.latest_funding_settlement_ms(session, symbol, source)
                            if latest is not None:
                                start_ms = max(start_ms, latest + 1)
                        ranges = [(start_ms, end_ms)] if start_ms <= end_ms else []
                    for a, b in ranges:
                        await backfill_range(
                            rest.get, sym, a, b, window, source=source, write=write if use_db else None,
                            now_ms=lambda: int(time.time() * 1000), request_counter=counter, max_requests=max_requests,
                            note=note if use_db else None,
                        )
                        if sym.error:
                            break
                except RateLimitError as exc:
                    report.stopped_by_rate_limit = True
                    sym.complete, sym.error = False, f"rate limited: {exc}"
                except MarketDataError as exc:
                    sym.complete, sym.error = False, str(exc)[:200]
                print(f"{symbol:<16} requests {sym.requests:>3} rows {sym.rows:>6} stored {sym.stored:>6} "
                      f"{_iso(sym.first_ms)} .. {_iso(sym.last_ms)}"
                      + (f"  special {sym.special_skipped}" if sym.special_skipped else "")
                      + (f"  rejected {len(sym.rejected)}" if sym.rejected else "")
                      + (f"  CONFLICTS {len(sym.conflicts)}" if sym.conflicts else "")
                      + ("" if sym.complete else "  INCOMPLETE")
                      + (f"  ERROR {sym.error}" if sym.error else ""))
                if report.stopped_by_rate_limit:
                    break
                if sym.error == "request cap reached":
                    report.request_cap_reached = True
                    break
                if args.pause:
                    await asyncio.sleep(args.pause)
        finally:
            if use_db:
                await database.stop()
    finally:
        await rest.stop()

    if args.report:
        Path(args.report).write_text(json.dumps(_report_dict(report, counter[0], mode, source), indent=2), encoding="utf-8")
    total = sum(r.rows for r in report.symbols)
    label = "DRY RUN (nothing written)" if args.dry_run else "stored"
    print(f"\n{label}: {total:,} settlements verified, {counter[0]} requests, "
          f"{len(report.incomplete)} incomplete symbol(s), "
          f"{sum(1 for r in report.symbols if r.needs_review)} needing review"
          + ("; STOPPED: Binance rate limit" if report.stopped_by_rate_limit else "")
          + ("; STOPPED: request cap reached (re-run to resume)" if report.request_cap_reached else ""))
    for r in report.symbols:
        for reason in r.rejected[:MAX_REJECT_DETAILS]:
            print(f"  rejected: {reason}")
        for t, old, new in r.conflicts[:MAX_REJECT_DETAILS]:
            print(f"  conflict {r.symbol} {_iso(t)}: stored {old}, offered {new} (stored row kept)")
    if report.incomplete:
        return 1
    return 3 if any(r.needs_review for r in report.symbols) else 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Backfill settled funding rates from Binance into funding_settlements.")
    p.add_argument("--symbols", required=True, help="Comma-separated symbols, or 'all' for every active symbol.")
    p.add_argument("--start", default=None, help="ISO date/time (timezone-aware values are converted to UTC; "
                                                  "naive = UTC). Default: resume after the newest stored settlement.")
    p.add_argument("--end", default=None, help="ISO date/time. Default: now. Must not be in the future.")
    p.add_argument("--days-back", type=int, default=365, help="Window when no --start and nothing stored. Default 365.")
    p.add_argument("--dry-run", action="store_true", help="Fetch and validate, but write nothing (no database).")
    p.add_argument("--estimate", action="store_true", help="Print the request estimate only.")
    p.add_argument("--repair", action="store_true",
                   help="With --start and --end: fetch only the gaps the stored evidence shows in that window.")
    p.add_argument("--requests-per-5min", type=int, default=DEFAULT_REQUESTS_PER_WINDOW,
                   help="Local cap, below Binance's 500 per 5 min, because the collector shares the IP.")
    p.add_argument("--max-requests", type=int, default=None,
                   help=f"Stop after this many requests (resumable). Default {DEFAULT_MAX_REQUESTS}.")
    p.add_argument("--pause", type=float, default=0.5, help="Seconds to wait between symbols.")
    p.add_argument("--allow-testnet", action="store_true", help="Allow a testnet run (stored as separate history).")
    p.add_argument("--report", default=None, help="Write a JSON report to this path.")
    return p


def main(argv: Sequence[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    try:
        sys.exit(asyncio.run(run(args)))
    except ValueError as exc:
        print(f"Invalid arguments: {exc}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()

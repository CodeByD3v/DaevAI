"""
Candle gap audit -- answers "is the candle data complete, and if not, what do I run to fix it?"

Read-only: it only runs SELECT queries. Run from the project root:

    python tools/audit_gaps.py                       # last 7 days, every timeframe, every symbol
    python tools/audit_gaps.py --days 30 --timeframe 1m
    python tools/audit_gaps.py --start 2026-11-05 --end 2026-11-12
    python tools/audit_gaps.py --symbols BTCUSDT,ETHUSDT

It looks for **holes inside the stored range**: a bar is missing although the
bars before and after it are stored. (Before the first stored bar and after the
last one is the normal backfill's job, and a symbol listed late is not a hole.)

For each timeframe it prints:
  * incidents -- holes that start and end at the same time across several symbols
    are one incident, e.g. "218 symbols missing the 06:44 bar";
  * what each incident looks like (market-wide, partial, or isolated to a few
    symbols) and whether it falls between two collector runs (an outage recorded
    in ``collection_runs``) or inside a run (a real write failure);
  * how many bars have no taker-buy volume yet (NULL = stored before that column
    existed; ``backfill_history.py --overwrite --start ...`` fills them);
  * the repair command to run.

Exit code is 0 unless ``--strict`` is given and holes were found (then 1), so it
can gate a script.

On a full year of 1m data one timeframe can take a minute or two; use
``--days`` or ``--timeframe`` to narrow it.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from itertools import pairwise
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sqlalchemy import bindparam, text

from core.config import get_config
from core.database import Database

BAR_MS = {
    "1m": 60_000,
    "5m": 5 * 60_000,
    "15m": 15 * 60_000,
    "1h": 60 * 60_000,
    "4h": 4 * 60 * 60_000,
}
DAY_MS = 24 * 60 * 60 * 1000

# The heartbeat is written about once a minute, so a run's recorded end can be up
# to a minute older than its real end; allow that much slack when matching an
# incident to an outage.
_OUTAGE_SLACK_MS = 2 * 60_000
_MAX_INCIDENTS_SHOWN = 15
_ISOLATED_MAX_SYMBOLS = 3
_MARKET_WIDE_FRACTION = 0.5


@dataclass(frozen=True)
class Hole:
    """Missing bars for one symbol: ``first_ms``..``last_ms`` (bar open times)."""

    symbol: str
    first_ms: int
    last_ms: int
    missing: int


@dataclass(frozen=True)
class Incident:
    """The same missing window seen on one or more symbols."""

    first_ms: int
    last_ms: int
    symbols: tuple[str, ...]
    bars_each: int

    @property
    def total_missing(self) -> int:
        return self.bars_each * len(self.symbols)


_HOLES_SQL = (
    """
    SELECT symbol,
           prev_ms + :bar                       AS first_missing_ms,
           open_time_ms - :bar                  AS last_missing_ms,
           (open_time_ms - prev_ms) / :bar - 1  AS missing
    FROM (
        SELECT symbol, open_time_ms,
               lag(open_time_ms) OVER (PARTITION BY symbol ORDER BY open_time_ms) AS prev_ms
        FROM candles
        WHERE timeframe = :tf AND open_time_ms >= :start AND open_time_ms < :end
              {symbol_filter}
    ) t
    WHERE prev_ms IS NOT NULL AND open_time_ms - prev_ms > :bar
    ORDER BY first_missing_ms, symbol
    """
)

_SYMBOL_FILTER = "AND symbol IN :symbols"


# ── pure logic (unit-tested without a database) ──────────────────────────────


def group_incidents(holes: list[Hole]) -> list[Incident]:
    """Group holes that cover exactly the same window into one incident,
    ordered by time."""
    by_window: dict[tuple[int, int, int], list[str]] = {}
    for h in holes:
        by_window.setdefault((h.first_ms, h.last_ms, h.missing), []).append(h.symbol)
    return [
        Incident(first_ms=f, last_ms=l_, symbols=tuple(sorted(syms)), bars_each=m)
        for (f, l_, m), syms in sorted(by_window.items())
    ]


def find_outages(runs: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """``runs`` = (started_ms, ended_or_last_heartbeat_ms). The outages are the
    stretches between one run's end and the next run's start."""
    ordered = sorted(runs)
    outages: list[tuple[int, int]] = []
    for (_, prev_end), (next_start, _) in pairwise(ordered):
        if next_start > prev_end:
            outages.append((prev_end, next_start))
    return outages


def overlaps_outage(incident: Incident, bar_ms: int, outages: list[tuple[int, int]]) -> bool:
    start, end = incident.first_ms, incident.last_ms + bar_ms
    return any(
        start < o_end + _OUTAGE_SLACK_MS and end > o_start - _OUTAGE_SLACK_MS for o_start, o_end in outages
    )


def classify(incident: Incident, symbols_in_window: int, bar_ms: int, outages: list[tuple[int, int]]) -> str:
    n = len(incident.symbols)
    if overlaps_outage(incident, bar_ms, outages):
        where = "the collector was not running (recorded outage)"
    else:
        where = "the collector was running (a write failed or a stream dropped bars)"
    if symbols_in_window and n / symbols_in_window >= _MARKET_WIDE_FRACTION:
        kind = "market-wide"
    elif n <= _ISOLATED_MAX_SYMBOLS:
        kind = "isolated to a few symbols (possibly a trading halt)"
    else:
        kind = "partial"
    return f"{kind}; {where}"


def repair_command(timeframe: str, incidents: list[Incident]) -> str | None:
    """One command that refetches everything from the day of the earliest
    incident. Inserts only the missing bars (no ``--overwrite``)."""
    if not incidents:
        return None
    earliest = min(i.first_ms for i in incidents)
    start_day = datetime.fromtimestamp(earliest / 1000, tz=timezone.utc).strftime("%Y-%m-%d")
    symbols = sorted({s for i in incidents for s in i.symbols})
    sym_arg = ",".join(symbols) if len(symbols) <= 20 else "all"
    return f"python tools/backfill_history.py --symbols {sym_arg} --timeframe {timeframe} --start {start_day}"


def fmt_ms(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime("%Y-%m-%d %H:%M")


def _parse_day(value: str) -> int:
    return int(datetime.strptime(value, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp() * 1000)


# ── database access ──────────────────────────────────────────────────────────


async def _load_holes(db: Database, tf: str, start_ms: int, end_ms: int, symbols: list[str] | None) -> list[Hole]:
    sql = text(_HOLES_SQL.format(symbol_filter=_SYMBOL_FILTER if symbols else ""))
    if symbols:
        sql = sql.bindparams(bindparam("symbols", expanding=True))
    params: dict[str, object] = {"bar": BAR_MS[tf], "tf": tf, "start": start_ms, "end": end_ms}
    if symbols:
        params["symbols"] = symbols
    async with db.session() as session:
        rows = (await session.execute(sql, params)).all()
    return [Hole(symbol=r[0], first_ms=int(r[1]), last_ms=int(r[2]), missing=int(r[3])) for r in rows]


async def _count_symbols(db: Database, tf: str, start_ms: int, end_ms: int) -> int:
    async with db.session() as session:
        return int(
            (
                await session.execute(
                    text(
                        "SELECT count(DISTINCT symbol) FROM candles "
                        "WHERE timeframe = :tf AND open_time_ms >= :start AND open_time_ms < :end"
                    ),
                    {"tf": tf, "start": start_ms, "end": end_ms},
                )
            ).scalar_one()
        )


async def _load_runs(db: Database) -> list[tuple[int, int]]:
    async with db.session() as session:
        rows = (
            await session.execute(
                text("SELECT started_ms, COALESCE(ended_ms, last_heartbeat_ms) FROM collection_runs ORDER BY started_ms")
            )
        ).all()
    return [(int(a), int(b)) for a, b in rows]


async def _null_buy_counts(db: Database, tf: str, start_ms: int, end_ms: int) -> tuple[int, int] | None:
    """(rows without taker-buy volume, total rows) or None when the columns do not exist yet."""
    async with db.session() as session:
        has = (
            await session.execute(
                text(
                    "SELECT count(*) FROM information_schema.columns "
                    "WHERE table_schema = 'public' AND table_name = 'candles' AND column_name = 'taker_buy_volume'"
                )
            )
        ).scalar_one()
        if not has:
            return None
        row = (
            await session.execute(
                text(
                    "SELECT count(*) FILTER (WHERE taker_buy_volume IS NULL), count(*) FROM candles "
                    "WHERE timeframe = :tf AND open_time_ms >= :start AND open_time_ms < :end"
                ),
                {"tf": tf, "start": start_ms, "end": end_ms},
            )
        ).one()
    return int(row[0]), int(row[1])


async def _liquidation_gap_count(db: Database, start_ms: int, end_ms: int) -> int:
    async with db.session() as session:
        return int(
            (
                await session.execute(
                    text(
                        "SELECT count(*) FROM stream_gaps "
                        "WHERE stream = 'liquidations' AND started_ms >= :start AND started_ms < :end"
                    ),
                    {"start": start_ms, "end": end_ms},
                )
            ).scalar_one()
        )


# ── report ───────────────────────────────────────────────────────────────────


async def audit(args: argparse.Namespace) -> int:
    now_ms = int(time.time() * 1000)
    end_ms = _parse_day(args.end) if args.end else now_ms
    start_ms = _parse_day(args.start) if args.start else end_ms - args.days * DAY_MS
    timeframes = [args.timeframe] if args.timeframe else list(BAR_MS)
    symbols = [s.strip().upper() for s in args.symbols.split(",") if s.strip()] if args.symbols else None

    db = Database(get_config().resolved_database_url)
    await db.start()
    total_holes = 0
    try:
        print(f"Candle gap audit: {fmt_ms(start_ms)} -> {fmt_ms(end_ms)} UTC"
              + (f", {len(symbols)} symbol(s)" if symbols else ", all symbols"))
        runs = await _load_runs(db)
        outages = find_outages(runs)
        print(f"Collector runs recorded: {len(runs)}; outages between runs: {len(outages)}")
        for o_start, o_end in outages:
            if o_end > start_ms and o_start < end_ms:
                print(f"  outage {fmt_ms(o_start)} -> {fmt_ms(o_end)} UTC")
        liq_gaps = await _liquidation_gap_count(db, start_ms, end_ms)
        print(f"Liquidation-stream disconnects in the window (stream_gaps): {liq_gaps}")
        print()

        for tf in timeframes:
            bar_ms = BAR_MS[tf]
            holes = await _load_holes(db, tf, start_ms, end_ms, symbols)
            n_symbols = await _count_symbols(db, tf, start_ms, end_ms)
            incidents = group_incidents(holes)
            missing = sum(h.missing for h in holes)
            total_holes += len(holes)
            print(f"== {tf}: {n_symbols} symbols with data, {len(incidents)} incident(s), "
                  f"{len(holes)} hole(s), {missing} bar(s) missing")
            ranked = sorted(incidents, key=lambda i: -i.total_missing)
            for inc in ranked[:_MAX_INCIDENTS_SHOWN]:
                span = (fmt_ms(inc.first_ms) if inc.first_ms == inc.last_ms
                        else f"{fmt_ms(inc.first_ms)} -> {fmt_ms(inc.last_ms)}")
                print(f"   {span} UTC   {len(inc.symbols)} symbol(s) x {inc.bars_each} bar(s): "
                      f"{classify(inc, n_symbols, bar_ms, outages)}")
                if len(inc.symbols) <= 5:
                    print(f"      symbols: {', '.join(inc.symbols)}")
            if len(ranked) > _MAX_INCIDENTS_SHOWN:
                print(f"   ... and {len(ranked) - _MAX_INCIDENTS_SHOWN} smaller incident(s)")
            nulls = await _null_buy_counts(db, tf, start_ms, end_ms)
            if nulls is None:
                print("   taker-buy columns: not present (run `alembic upgrade head`)")
            elif nulls[0]:
                print(f"   bars without taker-buy volume: {nulls[0]} of {nulls[1]} "
                      f"(fill with: python tools/backfill_history.py --symbols all --timeframe {tf} "
                      f"--start <YYYY-MM-DD> --overwrite)")
            else:
                print(f"   bars without taker-buy volume: 0 of {nulls[1]}")
            cmd = repair_command(tf, incidents)
            if cmd:
                print(f"   repair holes: {cmd}")
            print()
    finally:
        await db.stop()

    if total_holes:
        print("Holes found. Run the repair commands above one at a time (not alongside the backfill queue); "
              "then run this audit again.")
        return 1 if args.strict else 0
    print("No holes inside the stored range.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Audit stored candles for holes (read-only).")
    parser.add_argument("--timeframe", choices=list(BAR_MS), default=None, help="One timeframe. Default: all.")
    parser.add_argument("--days", type=int, default=7, help="Look back this many days from --end. Default: 7.")
    parser.add_argument("--start", default=None, help="ISO date YYYY-MM-DD (UTC). Overrides --days.")
    parser.add_argument("--end", default=None, help="ISO date YYYY-MM-DD (UTC, exclusive). Default: now.")
    parser.add_argument("--symbols", default=None, help="Comma-separated symbols. Default: all.")
    parser.add_argument("--strict", action="store_true", help="Exit 1 if any hole is found.")
    return asyncio.run(audit(parser.parse_args()))


if __name__ == "__main__":
    sys.exit(main())
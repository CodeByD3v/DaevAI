"""
Judge signals that never traded, from stored candles.

    python tools/resolve_signals.py              # write outcomes (verification_source = candles)
    python tools/resolve_signals.py --dry-run    # only print what it would write

Scores eligible signals with no outcome row (rejected by risk, skipped, no symbol
spec, or lost in a restart). ORDERED and structurally INVALID signals are excluded.
The candle resolver uses entry at the next bar's
open, stop first, target only when price trades past it, expiry at the close of the last bar. Only
the R multiple is meaningful (no sizing, fees or funding). Signals that cannot be decided yet are
left alone, so it is safe to run repeatedly (e.g. once a day). See docs/PAPER_TRADING.md.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backtest.data import load_bars
from core.config import get_config
from core.database import Database
from paper.resolver import resolve_signal
from storage.paper_store import PostgresSignalStore

_BAR_MS = {"1m": 60_000, "5m": 300_000, "15m": 900_000, "1h": 3_600_000, "4h": 14_400_000}


async def run(dry_run: bool, limit: int) -> int:
    db = Database(get_config().resolved_database_url)
    await db.start()
    try:
        store = PostgresSignalStore(db)
        pending = await store.unresolved_signals(limit)
        if not pending:
            print("Nothing to resolve.")
            return 0
        now_ms = int(time.time() * 1000)
        by_tf: dict[str, list] = defaultdict(list)
        for s in pending:
            if s.timeframe in _BAR_MS:
                by_tf[s.timeframe].append(s)
        tally: Counter[str] = Counter()
        undecided = 0
        for tf, sigs in by_tf.items():
            bar_ms = _BAR_MS[tf]
            end = now_ms // bar_ms * bar_ms                   # closed bars only
            start = min(s.created_ms for s in sigs)
            bars = await load_bars(
                db, tf, start, end, sorted({s.symbol for s in sigs}), require_contiguous=False,
            )
            for s in sigs:
                out = resolve_signal(s, bars.get(s.symbol, []), bar_ms, now_ms)
                if out is None:
                    undecided += 1
                    continue
                tally[out.outcome] += 1
                if not dry_run:
                    await store.upsert_outcome(out)
        print(f"{'Would write' if dry_run else 'Wrote'} {sum(tally.values())} outcomes: {dict(tally)}; "
              f"{undecided} not decidable yet.")
        return 0
    finally:
        await db.stop()


def main() -> int:
    p = argparse.ArgumentParser(description="Score never-traded signals from stored candles.")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--limit", type=int, default=5000)
    args = p.parse_args()
    return asyncio.run(run(args.dry_run, args.limit))


if __name__ == "__main__":
    raise SystemExit(main())

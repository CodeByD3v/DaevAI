"""Repeat the 519-symbol sparse mark loader probe on the seeded benchmark database.

Run with python -m tests.p1a_probes.sparse_mark_benchmark. A session-local view
introduces fixture defects without changing the stored mark history.
"""

import asyncio
import json
import os
from collections import Counter
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from time import perf_counter
from typing import cast

from sqlalchemy import event, text
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.ext.asyncio import AsyncSession

from backtest.data import load_research_bars, load_research_marks
from core.database import Database
from strategy.ema_cross import EmaCrossStrategy
from tools.benchmark_p1a import HOUR_MS, SHAPES, START, _symbols


async def run() -> dict[str, object]:
    address = os.environ["DATABASE_URL"]
    url = make_url(address)
    if (url.host, url.username, url.database) != ("127.0.0.1", "p1a_test", "p1a_perf"):
        raise ValueError("Use the seeded disposable p1a_perf database on loopback")

    count, bars, timeframe, hours = SHAPES["representative"]
    step = hours * HOUR_MS
    end = START + bars * step
    names = _symbols(count)
    warmup = EmaCrossStrategy().warmup_bars + 1
    queries: Counter[str] = Counter()

    def count_queries(_conn, _cursor, statement, _parameters, _context, _executemany):
        if "SELECT open_time_ms, open, high, low, close FROM mark_price_klines" in statement:
            queries["mark"] += 1

    db = Database(address)
    await db.start()
    try:
        start = perf_counter()
        trade = await load_research_bars(
            db, timeframe, requested_start_ms=START, requested_end_ms=end,
            data_start_ms=START - warmup * step, symbols=names, required_warmup_bars=warmup,
        )
        trade_seconds = perf_counter() - start
        assert sorted(trade.bars) == names

        async with db.session() as session:
            await session.execute(text(f"""
                CREATE TEMP VIEW mark_price_klines AS
                SELECT symbol, timeframe, open_time_ms, open, high, low, close
                FROM public.mark_price_klines
                WHERE NOT (timeframe = '4h' AND open_time_ms = {START}
                           AND symbol BETWEEN 'P1AB0001' AND 'P1AB0011')
                UNION ALL
                SELECT symbol, timeframe, open_time_ms + 1, open, high, low, close
                FROM public.mark_price_klines
                WHERE timeframe = '4h' AND open_time_ms = {START} AND symbol = 'P1AB0012'
            """))

            class Session:
                @asynccontextmanager
                async def session(self) -> AsyncIterator[AsyncSession]:
                    yield session

            event.listen(Engine, "before_cursor_execute", count_queries)
            try:
                start = perf_counter()
                marks = await load_research_marks(Session(), timeframe, trade, START, end, end)
                mark_seconds = perf_counter() - start
            finally:
                event.remove(Engine, "before_cursor_execute", count_queries)
            # Roll back creation of the session-local view before returning the connection.
            await session.rollback()

        assert sorted(marks.bars) == names[12:] and sorted(marks.excluded) == names[:12]
        assert all(marks.coverage[name]["reasons"] == ["missing_leading"] for name in names[:11])
        assert marks.coverage[names[11]]["reasons"] == ["misaligned_timestamp", "missing_trailing", "row_overflow"]
        assert marks.coverage[names[11]]["rows_read_is_lower_bound"] is True
        assert queries["mark"] == 13
        raw_rows = sum(cast(int, report["rows_read"]) for report in marks.coverage.values())
        assert raw_rows == count * bars - 10
        return {
            "fixture": "representative sparse temporary view",
            "trade_qualified_symbols": count,
            "warmup_bars": warmup,
            "trade_qualified_rows": sum(map(len, trade.bars.values())),
            "mark_qualified_symbols": len(marks.bars),
            "mark_excluded_symbols": len(marks.excluded),
            "raw_mark_rows": raw_rows,
            "mark_selects": queries["mark"],
            "overflow_coverage": marks.coverage[names[11]],
            "trade_load_seconds": trade_seconds,
            "mark_load_and_qualification_seconds": mark_seconds,
        }
    finally:
        await db.stop()


if __name__ == "__main__":
    print(json.dumps(asyncio.run(run()), indent=2))

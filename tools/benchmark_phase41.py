"""Local synthetic benchmark for Phase 4.1 candle handling.

No Binance, production database, or AWS connection is opened. The default
workload models 817 symbols with the recent 479 closed 1m observations used
to rebuild aggregate state at startup.
"""

from __future__ import annotations

import argparse
import asyncio
import gc
import os
import sys
import time
from contextlib import asynccontextmanager
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import psutil  # type: ignore[import-untyped]

from core.config import Settings
from core.events import EventBus
from market import candles as candles_module
from market import market_service as market_module
from market.candles import CandleAggregator
from market.events import CandleClosedEvent, CandleProvenance, CandleQuality
from market.market_service import MarketService
from market.symbols import Symbol
from storage import persistence_service as persistence_module
from storage import repository
from storage.persistence_service import StorageService

MINUTE_MS = 60_000


class _NullBus:
    def subscribe(self, event_type, handler) -> None:
        pass

    async def publish(self, event) -> None:
        pass


class _MemoryDb:
    def __init__(self, rows: list[SimpleNamespace] | None = None) -> None:
        self.rows = rows or []
        self.sessions = 0

    @asynccontextmanager
    async def session(self):
        self.sessions += 1
        yield object()


class _QuietLog:
    def debug(self, *args, **kwargs) -> None:
        pass

    def info(self, *args, **kwargs) -> None:
        pass

    def warning(self, *args, **kwargs) -> None:
        pass

    def exception(self, *args, **kwargs) -> None:
        pass


def _symbol(name: str) -> Symbol:
    return Symbol(
        name=name, base_asset=name.removesuffix("USDT"), quote_asset="USDT",
        tick_size=Decimal("0.1"), lot_size=Decimal("0.001"), max_leverage=20, is_active=True,
    )


def _candle(symbol: str, open_ms: int) -> CandleClosedEvent:
    return CandleClosedEvent(
        symbol=symbol, timeframe="1m", open_time_ms=open_ms,
        open=Decimal(100), high=Decimal(101), low=Decimal(99), close=Decimal(100),
        volume=Decimal(10), quote_volume=Decimal(1000), trade_count=10,
        taker_buy_volume=Decimal(5), taker_buy_quote_volume=Decimal(500),
        quality=CandleQuality.COMPLETE, expected_count=1, received_count=1,
        provenance=CandleProvenance.WEBSOCKET, timestamp_ms=open_ms + MINUTE_MS,
    )


async def _run(symbol_count: int, minutes: int) -> dict[str, object]:
    process = psutil.Process()
    loop = asyncio.get_running_loop()
    monitoring = True
    max_lag_s = 0.0
    peak_rss = process.memory_info().rss

    async def sample_loop() -> None:
        nonlocal max_lag_s, peak_rss
        due = loop.time() + 0.01
        while monitoring:
            await asyncio.sleep(max(0.0, due - loop.time()))
            now = loop.time()
            max_lag_s = max(max_lag_s, now - due)
            peak_rss = max(peak_rss, process.memory_info().rss)
            due = now + 0.01

    sampler = asyncio.create_task(sample_loop())
    names = [f"S{index:04d}USDT" for index in range(symbol_count)]
    now_ms = int(time.time() * 1000)
    latest_open = now_ms // MINUTE_MS * MINUTE_MS - MINUTE_MS
    first_open = latest_open - (minutes - 1) * MINUTE_MS

    bus = _NullBus()
    quiet_log = _QuietLog()
    cast(Any, candles_module).log = quiet_log
    cast(Any, market_module).log = quiet_log
    cast(Any, persistence_module).log = quiet_log
    aggregator = CandleAggregator(bus)  # type: ignore[arg-type]
    aggregate_started = time.perf_counter()
    input_count = 0
    for symbol in names:
        for minute in range(minutes):
            await aggregator.on_candle_closed(_candle(symbol, first_open + minute * MINUTE_MS))
            input_count += 1
            if input_count % 1000 == 0:
                await asyncio.sleep(0)
    aggregation_seconds = time.perf_counter() - aggregate_started
    forming_bars = aggregator.forming_bar_count
    throughput = input_count / max(aggregation_seconds, 1e-9)
    del aggregator
    gc.collect()

    # Simulate indexed reads returning the same bounded recent window for
    # each active symbol. This measures startup replay/aggregation work, not
    # database or venue latency. Pin the service clock too: aggregation may
    # run across a minute boundary, which would otherwise create an artificial
    # missing row in this in-memory fixture.
    recovery_now_ms = (int(time.time() * 1000) // MINUTE_MS) * MINUTE_MS + 135_000
    recovery_latest_open = recovery_now_ms // MINUTE_MS * MINUTE_MS - MINUTE_MS
    recovery_start = (
        (recovery_now_ms // (4 * 60 * MINUTE_MS)) * (4 * 60 * MINUTE_MS) - 4 * 60 * MINUTE_MS
    )
    recovery_rows = [
        SimpleNamespace(
            open_time_ms=recovery_start + minute * MINUTE_MS,
            quality=CandleQuality.COMPLETE.value,
            provenance=CandleProvenance.REST_BACKFILL.value,
            expected_count=1, received_count=1,
            open=Decimal(100), high=Decimal(101), low=Decimal(99), close=Decimal(100),
            volume=Decimal(10), quote_volume=Decimal(1000), trade_count=10,
            taker_buy_volume=Decimal(5), taker_buy_quote_volume=Decimal(500),
        )
        for minute in range((recovery_latest_open - recovery_start) // MINUTE_MS + 1)
    ]
    memory_db = _MemoryDb(recovery_rows)
    for variable, value in {
        "BINANCE_API_KEY": "benchmark", "BINANCE_API_SECRET": "benchmark",
        "POSTGRES_USER": "benchmark", "POSTGRES_PASSWORD": "benchmark",
    }.items():
        os.environ[variable] = value
    market = MarketService(bus, Settings(_env_file=None), database=memory_db)  # type: ignore[arg-type, call-arg]
    market_symbols = [_symbol(name) for name in names]
    original_latest = repository.get_latest_candle_time
    original_candles = repository.get_candles
    original_time = time.time

    async def latest(session, *, symbol: str, timeframe: str) -> int:
        return recovery_latest_open

    async def candles(session, *, symbol: str, timeframe: str, start_ms: int, end_ms: int) -> list[SimpleNamespace]:
        return [row for row in recovery_rows if start_ms <= row.open_time_ms < end_ms]

    cast(Any, repository).get_latest_candle_time = latest
    cast(Any, repository).get_candles = candles
    cast(Any, time).time = lambda: recovery_now_ms / 1000
    try:
        recovery_started = time.perf_counter()
        await market._recover_recent_candles(market_symbols)
        recovery_seconds = time.perf_counter() - recovery_started
    finally:
        cast(Any, repository).get_latest_candle_time = original_latest
        cast(Any, repository).get_candles = original_candles
        cast(Any, time).time = original_time
    recovery_weight = market._recovery_stats.get("request_weight", 0)
    recovery_forming = market._candle_aggregator.forming_bar_count

    # Exercise the real buffer/flush thresholds with a fake DB writer.
    # The fake counts repository chunks and transaction-sized flushes.
    persistence_db = _MemoryDb()
    storage = StorageService(EventBus(), persistence_db, retry_delays_s=())  # type: ignore[arg-type]
    chunk_sizes: list[int] = []
    original_upsert = repository.upsert_candles

    async def record_batch(session, batch) -> int:
        chunk_sizes.append(len(batch))
        return len(batch)

    cast(Any, repository).upsert_candles = record_batch
    try:
        for i in range(2500):
            await storage._on_candle_closed(_candle(names[i % len(names)], first_open + i * MINUTE_MS))
        await storage.flush()
    finally:
        cast(Any, repository).upsert_candles = original_upsert

    monitoring = False
    await sampler
    peak_rss = max(peak_rss, process.memory_info().rss)
    return {
        "symbols": symbol_count,
        "closed_1m_inputs_per_symbol": minutes,
        "input_candles": input_count,
        "aggregation_seconds": round(aggregation_seconds, 3),
        "aggregation_candles_per_second": round(throughput, 1),
        "forming_bars_after_workload": forming_bars,
        "recovery_seconds_mocked_db_no_rest": round(recovery_seconds, 3),
        "recovery_db_sessions": memory_db.sessions,
        "recovery_rest_request_weight": recovery_weight,
        "recovery_forming_bars": recovery_forming,
        "storage_batch_rows": 2500,
        "storage_flush_transactions": persistence_db.sessions,
        "storage_repository_chunk_sizes": chunk_sizes,
        "event_loop_max_lag_ms": round(max_lag_s * 1000, 2),
        "peak_rss_mb": round(peak_rss / (1024 * 1024), 1),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--symbols", type=int, default=817)
    parser.add_argument("--minutes", type=int, default=479)
    args = parser.parse_args()
    if args.symbols < 1 or args.minutes < 1 or args.minutes > 479:
        parser.error("--symbols must be positive and --minutes must be between 1 and 479")
    import json

    print(json.dumps(asyncio.run(_run(args.symbols, args.minutes)), indent=2))


if __name__ == "__main__":
    main()

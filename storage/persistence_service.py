"""
StorageService -- the Phase 2 component that actually makes market
data durable. Subscribes to the event bus (CandleClosedEvent,
MarketTickEvent, FundingRateEvent, OpenInterestEvent,
MarkPriceUpdateEvent, SymbolsRefreshedEvent) and persists each into the corresponding
Postgres table via storage/repository.py.

Implements the Service lifecycle protocol so the Runtime can boot/stop
it alongside every other component (see core/lifecycle.py). Must be
registered with the Runtime BEFORE MarketService, so its subscriptions
exist before MarketService starts publishing anything -- see main.py.

Design: write-behind buffering, not one INSERT per event
----------------------------------------------------------------------
A busy testnet run can produce many aggTrade ticks per second across
hundreds of symbols. Writing one row per event as it arrives would
mean one DB round-trip per tick -- needlessly expensive, and it would
serialize storage latency into the event bus's handler-call path
(EventBus.publish() awaits every subscriber). Instead, each event
handler just appends to an in-memory buffer (cheap, non-blocking) and
a periodic scheduled job flushes all buffers to the DB in batched
upserts. This is the same "buffer, don't block the hot path" shape as
CandleAggregator's forming-bar dict, just applied to persistence
instead of aggregation.

Failure handling (documented, not silently swallowed): a flush that
fails because the database is briefly unreachable (a restart, "the
database system is starting up", a dropped connection) is retried a few
times with a short backoff (about 15 s in total, ``_RETRY_DELAYS_S``) --
the batch is still in memory and the upserts are idempotent, so a retry
cannot duplicate rows. A real outage longer than that, or any
non-connection error (a bad row, a missing partition), is NOT retried:
the batch is logged and dropped. An unbounded retry queue risks
unbounded memory growth during a real outage, which is worse than losing
a few seconds of one flush interval's data -- and normal recovery paths
(a live WebSocket, or a backfill re-run) can refill any resulting gap.
This was added after a nightly OS update restarted Postgres for 3 seconds
and one 2000-row batch was lost.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable

from core.database import Database
from core.events import EventBus
from core.health import HealthStatus
from core.logging import get_logger
from core.scheduler import Scheduler
from market.events import (
    CandleClosedEvent,
    FundingRateEvent,
    LiquidationEvent,
    MarketTickEvent,
    MarkPriceUpdateEvent,
    OpenInterestEvent,
    StreamGapEvent,
    SymbolsRefreshedEvent,
)
from storage import repository
from storage.partitions import DAY_MS, drop_expired_partitions, ensure_future_partitions

log = get_logger(__name__)

_FLUSH_INTERVAL_S = 10.0
_PARTITION_CHECK_INTERVAL_S = 6 * 60 * 60  # 6 hours -- cheap, idempotent, no need to run often
_RETENTION_CHECK_INTERVAL_S = 60 * 60  # hourly; dropping a partition is instant
_STATS_LOG_INTERVAL_S = 5 * 60  # liquidation received-vs-stored line
_MAX_BUFFER_SIZE = 2000  # per event type; triggers an out-of-cycle flush if exceeded
_WRITE_CHUNK_SIZE = 500  # rows per INSERT statement, see repository.chunk()
# Waits between retries of a flush that failed on a connection-level error:
# 1 + 2 + 4 + 8 = 15 s, long enough for a Postgres restart, short enough
# that the event bus is not stalled for long (a threshold flush runs inside
# the event handler).
_RETRY_DELAYS_S: tuple[float, ...] = (1.0, 2.0, 4.0, 8.0)

_TRANSIENT_TYPE_NAMES = frozenset({
    "CannotConnectNowError", "ConnectionDoesNotExistError", "ConnectionFailureError",
    "PostgresConnectionError", "AdminShutdownError", "CrashShutdownError", "InterfaceError",
})
_TRANSIENT_MESSAGES = (
    "starting up", "shutting down", "terminating connection", "connection is closed",
    "connection was closed", "connection refused", "connection reset", "connection does not exist",
    "cannot connect now", "server closed the connection", "in recovery mode",
)


def _is_transient_db_error(exc: BaseException) -> bool:
    """True for a connection-level failure that a short wait can cure (the
    server restarting, a dropped connection). False for anything about the
    data itself (numeric overflow, a missing partition): retrying those only
    delays the same failure."""
    seen: set[int] = set()
    cur: BaseException | None = exc
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        if isinstance(cur, (ConnectionError, TimeoutError)):
            return True
        if type(cur).__name__ in _TRANSIENT_TYPE_NAMES or getattr(cur, "connection_invalidated", False):
            return True
        message = str(cur).lower()
        if any(marker in message for marker in _TRANSIENT_MESSAGES):
            return True
        nxt = getattr(cur, "orig", None)
        cur = nxt if isinstance(nxt, BaseException) else (cur.__cause__ or cur.__context__)
    return False


class StorageService:
    """Persists market events to Postgres. See module docstring."""

    def __init__(
        self,
        event_bus: EventBus,
        database: Database,
        *,
        flush_interval_seconds: float = _FLUSH_INTERVAL_S,
        max_buffer_size: int = _MAX_BUFFER_SIZE,
        trades_retention_days: int = 0,
        mark_price_sample_seconds: int = 0,
        clock_ms: Callable[[], int] = lambda: int(time.time() * 1000),
        retry_delays_s: tuple[float, ...] = _RETRY_DELAYS_S,
    ) -> None:
        self._event_bus = event_bus
        self._database = database
        self._flush_interval_seconds = flush_interval_seconds
        self._max_buffer_size = max_buffer_size
        # 0 = keep every trade. See core/config.py trades_retention_days.
        self._trades_retention_days = trades_retention_days
        # 0 = store every mark price update. See core/config.py.
        self._mark_sample_ms = max(0, mark_price_sample_seconds) * 1000
        self._mark_last_bucket: dict[str, int] = {}
        self._mark_prices_skipped = 0
        self._clock_ms = clock_ms
        self._retry_delays_s = retry_delays_s

        self._candles: list[CandleClosedEvent] = []
        self._trades: list[MarketTickEvent] = []
        self._funding: list[FundingRateEvent] = []
        self._open_interest: list[OpenInterestEvent] = []
        self._mark_prices: list[MarkPriceUpdateEvent] = []
        self._liquidations: list[LiquidationEvent] = []
        self._stream_gaps: list[StreamGapEvent] = []
        self._gap_received = 0
        self._gap_stored = 0
        self._gap_dropped = 0
        self._gap_inflight = 0
        # Liquidation counters (cumulative since start). received - stored
        # - dropped - waiting in the buffer = duplicates absorbed by the
        # primary key, so every received row is accounted for.
        self._liq_received = 0
        self._liq_stored = 0
        self._liq_dropped = 0
        self._liq_inflight = 0  # drained from the buffer, write not finished
        # Holds at most ONE event: only the newest symbol-universe snapshot
        # matters, so a newer one replaces an unflushed older one.
        self._symbols: list[SymbolsRefreshedEvent] = []
        self._buffer_lock = asyncio.Lock()

        self._scheduler = Scheduler()
        self._started = False
        # Per-table last-flush error. A table's entry is set when its
        # write fails and cleared the next time that table writes
        # successfully -- see flush() for why tables are isolated.
        self._table_errors: dict[str, str] = {}
        self._last_flush_counts: dict[str, int] = {}

    # ── Service lifecycle protocol ──────────────────────────────────────

    async def start(self) -> None:
        self._event_bus.subscribe(CandleClosedEvent, self._on_candle_closed)
        self._event_bus.subscribe(MarketTickEvent, self._on_market_tick)
        self._event_bus.subscribe(FundingRateEvent, self._on_funding_rate)
        self._event_bus.subscribe(OpenInterestEvent, self._on_open_interest)
        self._event_bus.subscribe(MarkPriceUpdateEvent, self._on_mark_price_update)
        self._event_bus.subscribe(LiquidationEvent, self._on_liquidation)
        self._event_bus.subscribe(StreamGapEvent, self._on_stream_gap)
        self._event_bus.subscribe(SymbolsRefreshedEvent, self._on_symbols_refreshed)

        self._scheduler.add_job(
            name="storage_flush",
            coro_factory=self.flush,
            interval_seconds=self._flush_interval_seconds,
        )
        self._scheduler.add_job(
            name="partition_maintenance",
            coro_factory=self._ensure_partitions,
            interval_seconds=_PARTITION_CHECK_INTERVAL_S,
        )
        self._scheduler.add_job(
            name="liquidation_stats",
            coro_factory=self._log_liquidation_stats,
            interval_seconds=_STATS_LOG_INTERVAL_S,
        )
        self._scheduler.add_job(
            name="stream_gap_stats",
            coro_factory=self._log_stream_gap_stats,
            interval_seconds=_STATS_LOG_INTERVAL_S,
        )
        if self._trades_retention_days > 0:
            self._scheduler.add_job(
                name="trades_retention",
                coro_factory=self._apply_trades_retention,
                interval_seconds=_RETENTION_CHECK_INTERVAL_S,
            )
        await self._scheduler.start()
        self._started = True
        log.info(
            "storage_service.started",
            flush_interval_s=self._flush_interval_seconds,
            trades_retention_days=self._trades_retention_days or "keep forever",
            mark_price_sample_seconds=self._mark_sample_ms // 1000 or "every update",
        )

    async def stop(self) -> None:
        await self._scheduler.stop()
        # Best-effort final flush so a clean shutdown doesn't discard
        # whatever's sitting in the buffers at the moment stop() is called.
        try:
            await self.flush()
        except Exception:
            log.exception("storage_service.final_flush_failed")
        self._started = False
        await self._log_liquidation_stats()
        log.info("storage_service.stopped", mark_prices_skipped=self._mark_prices_skipped)

    @property
    def _last_flush_error(self) -> str | None:
        """Combined view of any table currently failing to flush
        (``"open_interest: numeric field overflow; ..."``), or None."""
        if not self._table_errors:
            return None
        return "; ".join(f"{t}: {e}" for t, e in sorted(self._table_errors.items()))

    async def health(self) -> HealthStatus:
        if not self._started:
            return HealthStatus(name="storage_service", healthy=False, detail="not started")
        if self._last_flush_error:
            return HealthStatus(
                name="storage_service", healthy=False, detail=f"last flush error: {self._last_flush_error}",
            )
        return HealthStatus(name="storage_service", healthy=True, detail=str(self._last_flush_counts))

    async def ready(self) -> bool:
        status = await self.health()
        return status.healthy

    # ── event handlers (hot path: append only, no I/O) ──────────────────

    async def _on_candle_closed(self, event: CandleClosedEvent) -> None:
        await self._append(self._candles, event)

    async def _on_market_tick(self, event: MarketTickEvent) -> None:
        await self._append(self._trades, event)

    async def _on_funding_rate(self, event: FundingRateEvent) -> None:
        await self._append(self._funding, event)

    async def _on_open_interest(self, event: OpenInterestEvent) -> None:
        await self._append(self._open_interest, event)

    async def _on_mark_price_update(self, event: MarkPriceUpdateEvent) -> None:
        if self._mark_sample_ms:
            # Keep the first update each symbol sends in every wall-clock
            # window of N seconds; drop the rest. Decided per symbol, so
            # nothing is buffered and nothing is lost on shutdown.
            bucket = event.timestamp_ms // self._mark_sample_ms
            if self._mark_last_bucket.get(event.symbol) == bucket:
                self._mark_prices_skipped += 1
                return
            self._mark_last_bucket[event.symbol] = bucket
        await self._append(self._mark_prices, event)

    async def _on_liquidation(self, event: LiquidationEvent) -> None:
        self._liq_received += 1
        await self._append(self._liquidations, event)

    async def _on_stream_gap(self, event: StreamGapEvent) -> None:
        self._gap_received += 1
        await self._append(self._stream_gaps, event)

    async def _on_symbols_refreshed(self, event: SymbolsRefreshedEvent) -> None:
        async with self._buffer_lock:
            self._symbols = [event]  # latest snapshot wins; no size-triggered flush needed

    async def _append(self, buffer: list, event: object) -> None:
        trigger_flush = False
        async with self._buffer_lock:
            buffer.append(event)
            if len(buffer) >= self._max_buffer_size:
                trigger_flush = True
        if trigger_flush:
            # A single buffer hit its cap between scheduled flushes (a
            # genuine burst, e.g. many symbols closing a 1m candle at
            # once). Flush immediately rather than waiting out the rest
            # of the interval and risking unbounded buffer growth.
            log.debug("storage_service.buffer_threshold_flush")
            await self.flush()

    # ── flush ────────────────────────────────────────────────────────────

    async def flush(self) -> None:
        """Drain all seven buffers and persist them. Safe to call
        concurrently (scheduled job + threshold trigger can race) --
        the lock ensures each event is drained into exactly one flush."""
        async with self._buffer_lock:
            candles, self._candles = self._candles, []
            trades, self._trades = self._trades, []
            funding, self._funding = self._funding, []
            open_interest, self._open_interest = self._open_interest, []
            mark_prices, self._mark_prices = self._mark_prices, []
            liquidations, self._liquidations = self._liquidations, []
            stream_gaps, self._stream_gaps = self._stream_gaps, []
            self._gap_inflight += len(stream_gaps)
            self._liq_inflight += len(liquidations)
            symbols, self._symbols = self._symbols, []

        if not (
            candles or trades or funding or open_interest or mark_prices
            or liquidations or stream_gaps or symbols
        ):
            return

        # One session (= one transaction) PER TABLE, not one for all five.
        # With a shared transaction, a single bad row in any table (a real
        # run hit a numeric overflow on open_interest) made Postgres abort
        # the whole transaction, silently discarding that window's trades,
        # candles and mark prices too. Isolated, a failing table loses only
        # its own batch. Connection-level failures are retried, other failures
        # dropped, per the module docstring.
        writes = (
            ("candles", candles, repository.upsert_candles),
            ("trades", trades, repository.upsert_trades),
            ("funding_rates", funding, repository.upsert_funding_rates),
            ("open_interest", open_interest, repository.upsert_open_interest),
            ("mark_prices", mark_prices, repository.upsert_mark_prices),
            ("liquidations", liquidations, repository.upsert_liquidations),
            ("stream_gaps", stream_gaps, repository.upsert_stream_gaps),
            ("symbols", symbols, repository.upsert_symbols),
        )
        counts: dict[str, int] = {}
        # Once one table has used up its retries in this flush, the database is
        # still down: the remaining tables get one attempt each instead of the
        # same 15 s wait, so a flush never stalls for 8 x 15 s.
        retries_exhausted = False
        for table, events, upsert in writes:
            if not events:
                continue
            attempt = 0
            while True:
                written = 0
                try:
                    async with self._database.session() as session:
                        for batch in repository.chunk(events, _WRITE_CHUNK_SIZE):
                            result = await upsert(session, batch)
                            if isinstance(result, int):
                                written += result
                except Exception as exc:
                    transient = _is_transient_db_error(exc)
                    delays = () if retries_exhausted else self._retry_delays_s
                    if transient and attempt < len(delays):
                        delay = delays[attempt]
                        attempt += 1
                        log.warning(
                            "storage_service.flush_retry", table=table, attempt=attempt,
                            retry_in_s=delay, rows=len(events), error=str(exc)[:200],
                        )
                        await asyncio.sleep(delay)
                        continue
                    if transient:
                        retries_exhausted = True
                    # Logged loudly: this is real data loss, unlike most other
                    # "log and continue" spots in this codebase.
                    self._table_errors[table] = str(exc)
                    log.exception("storage_service.flush_failed", table=table, rows_dropped=len(events))
                    if table == "liquidations":
                        self._liq_dropped += len(events)
                        self._liq_inflight -= len(events)
                    if table == "stream_gaps":
                        self._gap_dropped += len(events)
                        self._gap_inflight -= len(events)
                    break
                else:
                    self._table_errors.pop(table, None)
                    counts[table] = len(events)
                    if attempt:
                        log.info("storage_service.flush_recovered", table=table, attempts=attempt, rows=len(events))
                    if table == "liquidations":
                        self._liq_stored += written
                        self._liq_inflight -= len(events)
                    if table == "stream_gaps":
                        self._gap_stored += written
                        self._gap_inflight -= len(events)
                    break

        self._last_flush_counts = counts
        if counts:
            log.debug("storage_service.flushed", **counts)

    def liquidation_stats(self) -> dict[str, int]:
        """Cumulative liquidation counters since start. ``duplicates`` is
        what the primary key absorbed (same symbol, side and millisecond),
        derived so the four numbers always add up to ``received``."""
        waiting = len(self._liquidations) + self._liq_inflight
        duplicates = max(
            0, self._liq_received - self._liq_stored - self._liq_dropped - waiting,
        )
        return {
            "received": self._liq_received,
            "stored": self._liq_stored,
            "dropped": self._liq_dropped,
            "waiting": waiting,
            "duplicates": duplicates,
        }

    async def _log_liquidation_stats(self) -> None:
        stats = self.liquidation_stats()
        # warning when rows were lost, so it stands out in the log
        emit = log.warning if stats["dropped"] else log.info
        emit("storage_service.liquidation_stats", **stats)

    def stream_gap_stats(self) -> dict[str, int]:
        waiting = len(self._stream_gaps) + self._gap_inflight
        duplicates = max(0, self._gap_received - self._gap_stored - self._gap_dropped - waiting)
        return {
            "received": self._gap_received,
            "stored": self._gap_stored,
            "dropped": self._gap_dropped,
            "waiting": waiting,
            "duplicates": duplicates,
        }

    async def _log_stream_gap_stats(self) -> None:
        stats = self.stream_gap_stats()
        emit = log.warning if stats["dropped"] else log.info
        emit("storage_service.stream_gap_stats", **stats)

    async def _ensure_partitions(self) -> None:
        try:
            async with self._database.session() as session:
                for table in ("candles", "trades"):
                    await ensure_future_partitions(session, table=table, months_ahead=2)
        except Exception:
            log.exception("storage_service.partition_maintenance_failed")

    async def _apply_trades_retention(self) -> None:
        """Drop daily ``trades`` partitions that lie entirely older than
        the retention window. Instant, and returns the disk to the OS
        (unlike deleting rows). Never raises: a failure is logged and
        retried at the next hourly run."""
        if self._trades_retention_days <= 0:
            return
        now_ms = self._clock_ms()
        cutoff_ms = now_ms - self._trades_retention_days * DAY_MS
        try:
            async with self._database.session() as session:
                dropped = await drop_expired_partitions(
                    session, table="trades", cutoff_ms=cutoff_ms, now_ms=now_ms,
                )
        except Exception:
            log.exception("storage_service.retention_failed")
            return
        if dropped:
            log.info(
                "storage_service.retention_dropped",
                retention_days=self._trades_retention_days,
                partitions=[name for name, _ in dropped],
                bytes_freed=sum(size for _, size in dropped),
            )

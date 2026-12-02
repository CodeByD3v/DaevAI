"""
Market Service orchestrator -- the single entry-point registered with
the Runtime that owns every market-data sub-component.

Responsibilities:
  * Binance REST client (rate-limited HTTP)
  * Symbol registry (exchange-info cache, periodic refresh)
  * WebSocket manager (real-time aggTrade + kline streams)
  * Candle aggregator (1m → 5m/15m/1h/4h OHLCV aggregation)
  * Scheduler (periodic jobs: symbol refresh, funding rate poll,
    open-interest poll, stale candle-bar eviction)

Boot order (see start()):
  independent mark-price stream → REST client → symbol registry → candle aggregator (subscribe) →
  WebSocket subscribe+start → scheduler (periodic jobs) → ready

Shutdown (see stop()): strict reverse of boot.

See docs/ARCHITECTURE.md §5.1 for placement in the platform layer.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING

from pydantic import JsonValue

from core.config import Settings
from core.database import Database
from core.events import EventBus, Publisher
from core.health import HealthStatus
from core.logging import get_logger
from market.candles import CandleAggregator, rebuild_closed_aggregates
from market.events import (
    CandleClosedEvent,
    CandleHistoryRepairedEvent,
    CandleProvenance,
    CandleQuality,
    FundingRateEvent,
    MarkPriceUpdateEvent,
    OpenInterestEvent,
    StreamGapEvent,
    SymbolEntryReadinessEvent,
    SymbolsRefreshedEvent,
)
from market.rest_client import BinanceRestClient
from market.symbols import SymbolRegistry
from shared.models import Symbol

if TYPE_CHECKING:
    from core.scheduler import Scheduler
    from market.websocket import WebSocketManager

log = get_logger(__name__)

# ── Binance REST endpoints ───────────────────────────────────────────────────
_PREMIUM_INDEX_PATH = "/fapi/v1/premiumIndex"
_PREMIUM_INDEX_WEIGHT = 10  # weight for all-symbol query

_OPEN_INTEREST_PATH = "/fapi/v1/openInterest"
_OPEN_INTEREST_WEIGHT = 1  # per-symbol call

# ── Scheduler intervals (seconds) ───────────────────────────────────────────
_SYMBOL_REFRESH_INTERVAL_S = 15 * 60  # 15 minutes
_FUNDING_RATE_POLL_INTERVAL_S = 60  # 1 minute
_OI_POLL_INTERVAL_S = 60  # 1 minute
_CANDLE_EVICTION_INTERVAL_S = 5 * 60  # 5 minutes -- see CandleAggregator.evict_stale()
_WS_STALE_RECONNECT_INTERVAL_S = 3 * 60  # 3 minutes -- see WebSocketManager.reconnect_stale_groups()

# Single source of truth for which streams every active symbol gets
# subscribed to -- used both at boot (MarketService.start()) and by
# _refresh_symbols() when a symbol newly becomes active. Extracted as a
# constant specifically so those two call sites can't silently drift
# apart (e.g. one gets updated to add a stream type, the other doesn't).
_WS_STREAM_SUFFIXES = ["aggTrade", "kline_1m"]

# ── Open-interest polling budget ─────────────────────────────────────────────
# Querying OI is one REST call per symbol (weight=1 each). To stay well
# within Binance's per-minute weight budget we cap the number of symbols
# we poll per cycle.  50 symbols × 1 weight = 50 out of ~1200 budget.
_MAX_OI_SYMBOLS = 50

# Startup recovery is intentionally bounded to 1,000 Binance request-weight
# units, leaving at least 200 units for normal collector activity.
_MAX_STARTUP_RECOVERY_WEIGHT = 1_000
_STARTUP_HANDOFF_RESERVE_WEIGHT = 250
# Symbols the paper service needs (held positions first, then its eligible
# universe) are recovered before everything else and may spend up to this
# cumulative weight across both phases. The REST client's token bucket still
# paces the requests, so the larger ceiling lengthens recovery rather than
# risking an IP ban. Every other symbol stays inside the smaller budget above.
_PRIORITY_RECOVERY_WEIGHT_CEILING = 2_500
# A runtime kline reconnect loses the minutes closed while the socket was down, and
# nothing replays them. Settle after the latest reconnect, with a cap for busy batches.
_RUNTIME_RECONCILE_SETTLE_S = 150.0
_RUNTIME_RECONCILE_MAX_DEBOUNCE_S = 300.0
_RUNTIME_CLOSED_MINUTE_SETTLE_MS = 60_000
# The newest closed minutes may still be waiting in the storage batch; treating them as
# missing would re-publish minutes the live stream already delivered.
_RUNTIME_RECONCILE_FLUSH_LAG_MINUTES = 2
_CANDLE_INTERVAL_MS = 60_000
_FOUR_HOURS_MS = 4 * 60 * 60_000
_RUNTIME_MAX_PAGES = 6
_RUNTIME_PAGE_TIMEOUT_S = 90
_RUNTIME_MAX_PENDING_GAPS = 128
_RUNTIME_MAX_PASSES = 4
_RUNTIME_CONTINUATION_COOLDOWN_S = 60.0
# Known older gaps are split here: the recent part is operational (it drives health), the part
# before it stays recorded as unresolved historical evidence and never blocks operation. The horizon
# is a fixed operational policy; historical tracking is process-local (lost on restart); unknown-boundary
# deficiencies stay conservative. None of this certifies historical integrity.
_OPERATIONAL_HORIZON_MS = 48 * 60 * 60_000
_STARTUP_RECHECK_INTERVAL_S = 60
_STARTUP_RECHECK_SYMBOLS = 20
_STARTUP_RECHECK_HISTORICAL_RESERVE = 4
_KLINES_PATH = "/fapi/v1/klines"


@dataclass(slots=True)
class _RuntimeRecoveryBatch:
    gaps: list[StreamGapEvent]
    cursor: int | None = None
    scope: tuple[str, ...] = ()
    passes: int = 0
    ready_at: float = 0.0


def _kline_request_weight(limit: int) -> int:
    """USDⓈ-M `/klines` IP weight for the requested limit bands."""
    if limit < 1:
        raise ValueError("kline limit must be positive")
    if limit < 100:
        return 1
    if limit < 500:
        return 2
    if limit <= 1_000:
        return 5
    return 10


class MarketService:
    """Top-level market-data orchestrator implementing the Service protocol.

    The Runtime treats this as a single opaque service.  Internally it
    composes *BinanceRestClient*, *SymbolRegistry*, *WebSocketManager*,
    and *Scheduler* — none of which appear in main.py or the Runtime's
    service list.

    Lifecycle contract
    ------------------
    * ``start()`` is called exactly once by the Runtime after the EventBus
      and Database are already started.
    * ``stop()`` is called once, in reverse registration order, during
      graceful shutdown.
    * ``health()`` / ``ready()`` are polled freely after start.
    """

    # ── construction ─────────────────────────────────────────────────────

    def __init__(self, event_bus: EventBus, config: Settings, database: Database | None = None) -> None:
        self._event_bus = event_bus
        self._config = config
        self._database = database
        self._recovery_stats: dict[str, int | str] = {}
        self._recovery_cutoff_open_ms: int | None = None
        self._recovery_weight_used = 0
        # Optional, set by main.py when paper trading is enabled: returns the
        # symbols recovery must serve first (held positions, then the eligible
        # universe), or None when no subset is defined.
        self._priority_symbols_provider: Callable[[], Sequence[str] | None] | None = None
        self._priority_health_provider: Callable[[], Sequence[str] | None] | None = None
        self._priority_scope_active = False
        self._recovery_priority_unrecovered: set[str] = set()
        self._current_recovery_windows: dict[str, list[tuple[int, int]]] = {}
        self._older_recovery_deficiencies: set[str] = set()
        self._historical_recovery_windows: dict[str, list[tuple[int, int]]] = {}
        self._startup_deficiencies_recorded = False
        self._pending_runtime_gaps: list[StreamGapEvent] = []
        self._runtime_reconcile_task: asyncio.Task[None] | None = None
        self._runtime_pending_since: float | None = None
        self._runtime_latest_reconnect = 0.0
        self._runtime_reconnect_arrived = asyncio.Event()
        self._startup_recheck_offset = 0
        self._startup_recheck_next: dict[str, int] = {}
        self._startup_recheck_rest_offset = 0
        self._startup_recheck_historical_offset = 0
        self._historical_recheck_next: dict[str, int] = {}
        self._runtime_inflight: set[tuple[str, int]] = set()
        self._runtime_finished: dict[tuple[str, int], bool] = {}
        self._runtime_terminal_count = 0
        # New paper entries have a per-symbol startup gate. It is distinct
        # from market health: a partial recovery for one symbol cannot stop
        # another symbol once that other symbol has verified live coverage and
        # the paper service has rebuilt its strategy state.
        self._entry_gate_symbols: set[str] = set()
        self._entry_gate_live_symbols: set[str] = set()
        self._entry_gate_limited_symbols: set[str] = set()
        self._entry_gate_announced: dict[str, tuple[bool, str]] = {}
        self._entry_handoff_started = False
        self._entry_handoff_complete = False

        # Sub-components -- created eagerly so health() works even before
        # start(), but none of them hold network resources until started.
        self._rest_client = BinanceRestClient(
            api_key=config.binance_api_key.get_secret_value(),
            testnet=config.binance_testnet,
        )
        self._symbol_registry = SymbolRegistry(self._rest_client)
        self._candle_aggregator = CandleAggregator(event_bus)

        # WebSocketManager and Scheduler use lazy imports so this file
        # stays importable even if those modules haven't been installed yet.
        self._ws_manager: WebSocketManager = self._create_ws_manager(
            event_bus, config.binance_testnet, config.collect_liquidations,
        )
        self._scheduler: Scheduler = self._create_scheduler()

        self._started = False

        # Rotating cursor for _poll_open_interest -- see that method's
        # docstring. Without this, active[:_MAX_OI_SYMBOLS] would poll the
        # exact same first 50 symbols every cycle, forever, since
        # SymbolRegistry.active() returns symbols in stable dict-insertion
        # order. Any symbol beyond index 50 would never receive an OI
        # update for the life of the process.
        self._oi_poll_cursor = 0

    # ── lazy sub-component factories ─────────────────────────────────────

    @staticmethod
    def _create_ws_manager(
        event_bus: Publisher, testnet: bool, collect_liquidations: bool = True,
    ) -> WebSocketManager:
        from market.websocket import WebSocketManager  # noqa: WPS433

        return WebSocketManager(
            event_bus=event_bus, testnet=testnet, collect_liquidations=collect_liquidations,
        )

    @staticmethod
    def _create_scheduler() -> Scheduler:
        from core.scheduler import Scheduler  # noqa: WPS433

        return Scheduler()

    def set_priority_symbols_provider(
        self, provider: Callable[[], Sequence[str] | None] | None, *,
        health_scope: Callable[[], Sequence[str] | None] | None = None,
    ) -> None:
        """Register the ordered symbols startup recovery must serve first."""
        self._priority_symbols_provider = provider
        self._priority_health_provider = health_scope or provider

    def _priority_recovery_order(self) -> tuple[str, ...]:
        return self._read_priority_scope(self._priority_symbols_provider) or ()

    @staticmethod
    def _read_priority_scope(provider: Callable[[], Sequence[str] | None] | None) -> tuple[str, ...] | None:
        if provider is None:
            return None
        try:
            names = provider()
        except Exception as exc:  # noqa: BLE001  # a provider bug must not stop collection
            log.warning("market_service.priority_symbols_failed", error=str(exc)[:200])
            return None
        if names is None:
            return None
        return tuple(dict.fromkeys(str(name).strip().upper() for name in names if str(name).strip()))

    # ── Service lifecycle protocol ───────────────────────────────────────

    async def start(self) -> None:
        # Paper has already restored and attached its protection handlers.
        # The array stream needs neither symbols nor candle reconciliation.
        self._ws_manager.start_mark_price_stream()
        try:
            await self._start()
        except BaseException:
            # Runtime only unwinds services whose start() returned. Own the
            # early stream even if startup fails or is cancelled mid-recovery.
            await self.stop()
            raise

    async def _start(self) -> None:
        """Boot every sub-component in dependency order.

        1. REST client   — open aiohttp session
        2. Symbol registry — fetch exchangeInfo (needs REST)
        3. WebSocket      — subscribe + connect (needs symbols)
        4. Scheduler      — register & start periodic jobs
        """
        log.info("market_service.starting")

        # 1. REST client
        await self._rest_client.start()
        log.info("market_service.rest_client_started")

        # 2. Symbol registry (first fetch of exchange info)
        await self._symbol_registry.start()
        await self._publish_symbol_universe()
        active_symbols = self._symbol_registry.active()
        log.info(
            "market_service.symbol_registry_started",
            active_count=len(active_symbols),
        )

        # 3. Candle aggregator -- subscribe to 1m candle events so it can
        #    build higher-timeframe bars (5m, 15m, 1h, 4h).  Purely
        #    event-driven, no start/stop needed.
        # Subscribe the entry-readiness observer first. EventBus dispatches
        # handlers concurrently, so this gives the gate a chance to record a
        # live 1m observation before the aggregator emits a derived bar.
        self._event_bus.subscribe(CandleClosedEvent, self._on_candle_for_entry_readiness)
        self._event_bus.subscribe(CandleClosedEvent, self._candle_aggregator.on_candle_closed)
        self._event_bus.subscribe(StreamGapEvent, self._on_stream_gap)
        log.info("market_service.candle_aggregator_subscribed")

        await self._register_entry_gate_symbols(active_symbols)

        # Reconcile before opening candle sockets; the independent mark-price
        # stream is already protecting restored positions.
        await self._recover_recent_candles(active_symbols)

        # 4. WebSocket -- subscribe to aggTrade + kline_1m for every
        #    active symbol, then connect.
        if active_symbols:
            symbol_names = [s.name for s in active_symbols]
            await self._ws_manager.subscribe(
                symbols=symbol_names,
                streams=_WS_STREAM_SUFFIXES,
            )
        await self._ws_manager.start()
        log.info("market_service.ws_manager_started")

        # The first REST cutoff was captured before any socket was open. Do a
        # final bounded catch-up after subscriptions are established so bars
        # that closed during that pass are either published as recovered or
        # leave an explicit PARTIAL/degraded state. Recovered events update
        # aggregation/indicator state but never authorize retroactive entries.
        if self._recovery_cutoff_open_ms is not None:
            self._entry_handoff_started = True
            await self._recover_recent_candles(
                active_symbols, window_start_ms=self._recovery_cutoff_open_ms, phase="handoff",
            )
            await self._complete_entry_handoff()

        # 4. Scheduler -- periodic maintenance jobs.
        self._scheduler.add_job(
            name="symbol_refresh",
            coro_factory=self._refresh_symbols,
            interval_seconds=_SYMBOL_REFRESH_INTERVAL_S,
        )
        self._scheduler.add_job(
            name="premium_index_poll",  # funding rate + mark/index price, one call -- see _poll_premium_index
            coro_factory=self._poll_premium_index,
            interval_seconds=_FUNDING_RATE_POLL_INTERVAL_S,
        )
        self._scheduler.add_job(
            name="open_interest_poll",
            coro_factory=self._poll_open_interest,
            interval_seconds=_OI_POLL_INTERVAL_S,
        )
        self._scheduler.add_job(
            name="candle_bar_eviction",
            coro_factory=self._evict_stale_candle_bars,
            interval_seconds=_CANDLE_EVICTION_INTERVAL_S,
        )
        self._scheduler.add_job(
            name="ws_stale_reconnect_check",
            coro_factory=self._reconnect_stale_websocket_groups,
            interval_seconds=_WS_STALE_RECONNECT_INTERVAL_S,
        )
        self._scheduler.add_job(
            name="startup_coverage_recheck", coro_factory=self._recheck_startup_coverage,
            interval_seconds=_STARTUP_RECHECK_INTERVAL_S,
        )
        await self._scheduler.start()
        log.info("market_service.scheduler_started")

        self._started = True
        log.info("market_service.started")

    async def stop(self) -> None:
        """Shutdown in strict reverse of start() order."""
        log.info("market_service.stopping")

        # 0. Runtime gap reconciliation must not touch REST/DB while they shut down.
        self._entry_handoff_complete = False
        task = self._runtime_reconcile_task
        if task is not None and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        self._runtime_reconcile_task = None
        self._pending_runtime_gaps.clear()
        self._runtime_pending_since = None
        self._runtime_reconnect_arrived.clear()
        self._runtime_inflight.clear()
        self._runtime_finished.clear()
        self._runtime_terminal_count = 0

        # 1. Scheduler first -- stops firing new jobs while the rest shuts down.
        await self._stop_component(self._scheduler, "scheduler")

        # 2. WebSocket
        await self._stop_component(self._ws_manager, "ws_manager")

        # 3. Symbol registry
        await self._stop_component(self._symbol_registry, "symbol_registry")

        # 4. REST client last -- sub-components may have in-flight requests.
        await self._stop_component(self._rest_client, "rest_client")

        self._started = False
        log.info("market_service.stopped")

    async def health(self) -> HealthStatus:
        """Aggregate health of all sub-components.

        The MarketService is healthy only when *every* sub-component reports
        healthy.  The ``detail`` field lists which, if any, are unhealthy so
        operators can pinpoint the problem without grepping for four separate
        health keys.
        """
        sub_healths: list[HealthStatus | BaseException] = list(
            await asyncio.gather(
                self._rest_client.health(),
                self._symbol_registry.health(),
                self._ws_manager.health(),
                return_exceptions=True,
            )
        )

        # mark_price_stream_health() is synchronous (see
        # WebSocketManager.mark_price_stream_health()'s docstring for
        # why it's kept separate from the three async calls above
        # rather than folded into ws_manager.health()'s existing,
        # tested rollup) -- called directly rather than through
        # gather(), and wrapped in try/except so a bug in it can never
        # take down the rest of this aggregate the way an unhandled
        # exception from an async call would otherwise be caught by
        # return_exceptions=True above.
        try:
            sub_healths.append(self._ws_manager.mark_price_stream_health())
        except Exception as exc:  # noqa: BLE001  # pragma: no cover - defensive
            sub_healths.append(exc)

        # Liquidation stream: None when COLLECT_LIQUIDATIONS=false.
        try:
            liq_health = self._ws_manager.liquidation_stream_health()
            if liq_health is not None:
                sub_healths.append(liq_health)
        except Exception as exc:  # noqa: BLE001  # pragma: no cover - defensive
            sub_healths.append(exc)

        unhealthy: list[str] = []
        details: list[str] = []

        for result in sub_healths:
            if isinstance(result, BaseException):
                unhealthy.append(f"<exception: {result!r}>")
            elif not result.healthy:
                unhealthy.append(result.name)
                if result.detail:
                    details.append(f"{result.name}: {result.detail}")

        # With a priority scope (paper trading enabled), only gaps left in the
        # symbols paper depends on make the service unhealthy. Gaps in other
        # symbols stay recorded in stream_gaps and the recovery log.
        current = set(self._current_recovery_windows) | self._older_recovery_deficiencies
        scope = self._read_priority_scope(self._priority_health_provider)
        priority = current & set(scope) if scope is not None else current
        if not self._startup_deficiencies_recorded:
            priority = self._recovery_priority_unrecovered if self._priority_scope_active else current
        if self._recovery_stats.get("status") == "PARTIAL" and (
            priority or (not self._startup_deficiencies_recorded and not self._priority_scope_active)
        ):
            unhealthy.append("startup_candle_recovery")
            details.append(f"startup_candle_recovery: {self._recovery_stats}")

        sample: list[JsonValue] = list(sorted(current)[:5])
        priority_sample: list[JsonValue] = list(sorted(priority)[:5])
        terminal_sample: list[JsonValue] = []
        for (connection_id, started_ms), terminal in reversed(self._runtime_finished.items()):
            if terminal:
                terminal_sample.append({"connection_id": connection_id, "started_ms": started_ms})
                if len(terminal_sample) == 5:
                    break
        historical: list[JsonValue] = list(sorted(self._historical_recovery_windows)[:5])
        diagnostics: dict[str, JsonValue] = {
            "historical_recovery_unresolved": {
                "count": len(self._historical_recovery_windows), "symbols": historical,
            },
            "startup_recovery_current": {"count": len(current), "symbols": sample},
            "startup_recovery_priority": {"count": len(priority), "symbols": priority_sample},
            "runtime_recovery_terminal": {"count": self._runtime_terminal_count, "gaps": terminal_sample},
        }
        if unhealthy:
            detail = "; ".join(details) if details else ", ".join(unhealthy)
            return HealthStatus(
                name="market_service",
                healthy=False,
                detail=f"unhealthy sub-components: {detail}",
                diagnostics=diagnostics,
            )
        return HealthStatus(name="market_service", healthy=True, diagnostics=diagnostics)

    async def ready(self) -> bool:
        """Ready when the service has been started and all sub-components
        report healthy."""
        if not self._started:
            return False
        health = await self.health()
        return health.healthy

    # ── paper-entry startup readiness ───────────────────────────────────────

    async def _register_entry_gate_symbols(self, symbols: Sequence[Symbol]) -> None:
        """Start a new-entry gate for symbols that need live startup proof.

        The gate is announced per symbol. This preserves collection and
        position protection while a slow REST pass or socket group is still
        catching up, and avoids making healthy symbols wait for an unrelated
        symbol with an older history problem.
        """
        for market_symbol in symbols:
            name = market_symbol.name.strip().upper()
            if not name or name in self._entry_gate_symbols:
                continue
            self._entry_gate_symbols.add(name)
            await self._publish_entry_readiness(name)

    def _entry_readiness(self, symbol: str) -> tuple[bool, str]:
        if not self._entry_handoff_complete:
            return False, "startup_reconciliation_in_progress"
        if symbol in self._entry_gate_limited_symbols:
            return False, "startup_recovery_limited"
        if symbol not in self._entry_gate_live_symbols:
            return False, "awaiting_verified_live_kline"
        return True, "verified_live_coverage"

    async def _publish_entry_readiness(self, symbol: str) -> None:
        ready, reason = self._entry_readiness(symbol)
        state = (ready, reason)
        if self._entry_gate_announced.get(symbol) == state:
            return
        self._entry_gate_announced[symbol] = state
        await self._event_bus.publish(SymbolEntryReadinessEvent(
            symbol=symbol,
            ready=ready,
            reason=reason,
            recovery_status=str(self._recovery_stats.get("status", "STARTING")),
            timestamp_ms=int(time.time() * 1000),
        ))
        log.info(
            "market_service.paper_entry_readiness",
            symbol=symbol,
            ready=ready,
            reason=reason,
            recovery_status=self._recovery_stats.get("status", "STARTING"),
        )

    async def _on_candle_for_entry_readiness(self, event: CandleClosedEvent) -> None:
        """Accept only a complete WebSocket 1m close as live startup proof."""
        if (
            event.timeframe != "1m"
            or event.quality is not CandleQuality.COMPLETE
            or event.provenance is not CandleProvenance.WEBSOCKET
            or event.recovered
        ):
            return
        symbol = event.symbol.strip().upper()
        if symbol not in self._entry_gate_symbols or not self._entry_handoff_started:
            return
        self._entry_gate_live_symbols.add(symbol)
        if self._entry_handoff_complete:
            await self.reassess_entry_readiness([symbol], reason="verified_live_coverage")

    async def _complete_entry_handoff(self) -> None:
        """Finish the REST/socket handoff and publish the symbol-specific state."""
        self._entry_handoff_complete = True
        # A complete live 1m close observed while the handoff was running is
        # evidence of a connected data path. It does not alter stored
        # stream-gap rows or claim that old history was repaired.
        if self._entry_gate_live_symbols:
            await self.reassess_entry_readiness(
                sorted(self._entry_gate_live_symbols), reason="verified_live_coverage",
            )
        for symbol in sorted(self._entry_gate_symbols):
            await self._publish_entry_readiness(symbol)

    async def reassess_entry_readiness(self, symbols: Sequence[str], *, reason: str) -> None:
        """Reassess entry limitations after verified repair or live coverage.

        Callers must only pass symbols with independently verified coverage.
        This affects the current startup-readiness assessment only; it never
        upgrades historical candles or changes a persisted stream-gap status.
        """
        reviewed = {symbol.strip().upper() for symbol in symbols if symbol.strip()}
        if not reviewed:
            return
        cleared = self._entry_gate_limited_symbols & reviewed
        self._entry_gate_limited_symbols.difference_update(reviewed)
        if cleared:
            log.info(
                "market_service.entry_readiness_reassessed",
                symbols=sorted(cleared), reason=reason,
            )
        # Operational readiness is not evidence that missing history was
        # repaired. Preserve the original status, counts and handoff report.
        if self._entry_handoff_complete:
            for symbol in reviewed & self._entry_gate_symbols:
                await self._publish_entry_readiness(symbol)

    # ── periodic job callbacks ───────────────────────────────────────────

    async def _recheck_startup_coverage(self) -> None:
        """Reconcile bounded startup deficiencies from committed data, including operator repairs.

        Workload bound per cycle: at most ``_STARTUP_RECHECK_SYMBOLS`` reads of at most eight hours
        each. Current operational deficiencies are served first (paper-eligible symbols before
        others); up to ``_STARTUP_RECHECK_HISTORICAL_RESERVE`` of those reads are reserved for
        historical windows so a large historical gap neither delays operational recovery nor starves.
        The 48-hour horizon is a fixed operational policy and historical tracking is process-local:
        this is not a certification of historical integrity.
        """
        db = self._database
        operational = sorted(self._current_recovery_windows)
        historical = sorted(self._historical_recovery_windows)
        if db is None or not (operational or historical):
            return
        reserve = min(len(historical), _STARTUP_RECHECK_HISTORICAL_RESERVE)
        operational_slots = min(len(operational), _STARTUP_RECHECK_SYMBOLS - reserve)
        historical_slots = min(len(historical), _STARTUP_RECHECK_SYMBOLS - operational_slots)
        scope = self._read_priority_scope(self._priority_health_provider)
        eligible = set(scope) if scope is not None else set(operational)
        first = [name for name in operational if name in eligible]
        rest = [name for name in operational if name not in eligible]
        selected_operational = self._rotate(first, "_startup_recheck_offset", operational_slots)
        selected_operational += self._rotate(rest, "_startup_recheck_rest_offset", operational_slots - len(selected_operational))
        selected_historical = self._rotate(historical, "_startup_recheck_historical_offset", historical_slots)
        for symbol in selected_operational:
            await self._recheck_symbol(
                symbol, self._current_recovery_windows.get(symbol, ()), self._startup_recheck_next,
            )
        for symbol in selected_historical:
            await self._recheck_symbol(
                symbol, self._historical_recovery_windows.get(symbol, ()), self._historical_recheck_next,
            )

    def _rotate(self, names: list[str], offset_attr: str, count: int) -> list[str]:
        if count <= 0 or not names:
            return []
        offset = getattr(self, offset_attr) % len(names)
        picked = (names[offset:] + names[:offset])[:count]
        setattr(self, offset_attr, offset + len(picked))
        return picked

    async def _recheck_symbol(
        self, symbol: str, windows: Sequence[tuple[int, int]], cursors: dict[str, int],
    ) -> None:
        from storage import repository

        db = self._database
        ranges = sorted(windows)
        if db is None or not ranges:
            cursors.pop(symbol, None)
            return
        cursor = cursors.get(symbol, ranges[0][0])
        left, right = next(((a, b) for a, b in ranges if b > cursor), ranges[0])
        start = max(left, cursor) if cursor < right else left
        end = min(right, start + 2 * _FOUR_HOURS_MS)
        cursors[symbol] = end
        try:
            async with db.session() as session:
                records = await repository.get_candles(
                    session, symbol=symbol, timeframe="1m", start_ms=start, end_ms=end,
                )
        except Exception as exc:  # noqa: BLE001  # keep unverified deficiencies for the next pass
            log.warning("market_service.startup_coverage_recheck_failed", symbol=symbol, error=str(exc)[:200])
            return
        verified = sorted({
            row.open_time_ms for row in records
            if row.quality == CandleQuality.COMPLETE.value and start <= row.open_time_ms < end
            and row.open_time_ms % _CANDLE_INTERVAL_MS == 0
        })
        if verified:
            run_start = previous = verified[0]
            for minute in verified[1:]:
                if minute != previous + _CANDLE_INTERVAL_MS:
                    self._record_verified_page(symbol, run_start, previous + _CANDLE_INTERVAL_MS)
                    run_start = minute
                previous = minute
            self._record_verified_page(symbol, run_start, previous + _CANDLE_INTERVAL_MS)
        if symbol not in self._current_recovery_windows:
            self._startup_recheck_next.pop(symbol, None)
        if symbol not in self._historical_recovery_windows:
            self._historical_recheck_next.pop(symbol, None)

    async def _publish_symbol_universe(self) -> None:
        """Publish the full symbol list (all statuses, not just active) so
        StorageService can persist it. Never allowed to break startup or
        the refresh job: the reference table is valuable but not critical."""
        try:
            await self._event_bus.publish(
                SymbolsRefreshedEvent(
                    symbols=self._symbol_registry.all(),
                    timestamp_ms=int(time.time() * 1000),
                )
            )
        except Exception:
            log.exception("market_service.symbol_universe_publish_failed")

    async def _refresh_symbols(self) -> None:
        """Re-fetch exchange info, log the new active count, and sync
        WebSocket subscriptions for any symbol that newly became active
        or newly stopped being active.

        Called by the Scheduler every ``_SYMBOL_REFRESH_INTERVAL_S``
        seconds. A failure here is logged but not propagated -- the old
        symbol set remains valid until the next successful refresh.

        Why the subscription sync matters: without it, a symbol listed
        after boot would never receive a WebSocket subscription at all
        (silently missing real-time data indefinitely, not just until
        the next restart), and a delisted symbol's subscription would
        keep consuming a connection slot forever. This was a real,
        confirmed gap in the original Phase 1 implementation -- the
        registry's active() list updated correctly, but nothing told
        the WebSocket layer about the change. See docs/ROADMAP.md.
        """
        before = {s.name: s for s in self._symbol_registry.active()}
        active_before = set(before)

        try:
            await self._symbol_registry.refresh()
        except Exception:
            log.exception("market_service.symbol_refresh_failed")
            return

        await self._publish_symbol_universe()  # persist every refresh, even when nothing changed

        active_after = {s.name for s in self._symbol_registry.active()}
        newly_active_names = active_after - active_before
        if newly_active_names:
            await self._register_entry_gate_symbols(
                [symbol for symbol in self._symbol_registry.active() if symbol.name in newly_active_names]
            )
        log.info(
            "market_service.symbols_refreshed",
            active_count=len(active_after),
        )

        newly_active = active_after - active_before
        newly_inactive = active_before - active_after
        for name in newly_inactive:
            self._entry_gate_symbols.discard(name)
            self._entry_gate_live_symbols.discard(name)
            self._entry_gate_announced.pop(name, None)
        for symbol in self._symbol_registry.active():
            if symbol.name in before and symbol != before[symbol.name]:
                self._entry_gate_announced.pop(symbol.name, None)
                await self._publish_entry_readiness(symbol.name)

        if not newly_active and not newly_inactive:
            return  # common case -- nothing changed, no need to touch the WS layer at all

        if newly_active:
            try:
                await self._ws_manager.subscribe(
                    symbols=sorted(newly_active),
                    streams=_WS_STREAM_SUFFIXES,
                )
                log.info(
                    "market_service.symbols_newly_subscribed",
                    count=len(newly_active),
                    symbols=sorted(newly_active),
                )
            except Exception:
                # A subscribe failure here shouldn't take down the
                # refresh job -- the next refresh cycle will see these
                # symbols as still "newly active" (since active_before
                # for that cycle is computed from active(), which
                # doesn't know the subscribe failed) and retry naturally.
                log.exception(
                    "market_service.symbol_subscribe_failed",
                    symbols=sorted(newly_active),
                )

        if newly_inactive:
            try:
                await self._ws_manager.unsubscribe(
                    symbols=sorted(newly_inactive),
                    streams=_WS_STREAM_SUFFIXES,
                )
                log.info(
                    "market_service.symbols_newly_unsubscribed",
                    count=len(newly_inactive),
                    symbols=sorted(newly_inactive),
                )
            except Exception:
                # Unlike a failed subscribe, a failed unsubscribe won't
                # naturally retry -- the symbol is already gone from
                # active_before/active_after by the next cycle's diff,
                # so it wouldn't be recomputed as "newly inactive"
                # again. Logged loudly since this is the one case that
                # can silently leak a connection slot indefinitely if
                # not noticed.
                log.exception(
                    "market_service.symbol_unsubscribe_failed",
                    symbols=sorted(newly_inactive),
                )

    async def _poll_premium_index(self) -> None:
        """Fetch premium-index data for all symbols and publish both a
        :class:`FundingRateEvent` AND a :class:`MarkPriceUpdateEvent`
        for each -- one REST call, two events, zero extra API weight.

        Uses the ``/fapi/v1/premiumIndex`` endpoint (weight=10 for the
        all-symbols variant). Each entry in the response array contains
        ``markPrice``, ``indexPrice``, ``estimatedSettlePrice``,
        ``lastFundingRate``, ``nextFundingTime``, and ``time``.

        Historically this method (then named ``_poll_funding_rates``)
        extracted only ``lastFundingRate`` and silently discarded
        ``markPrice``/``indexPrice`` -- a real gap, since Binance's own
        liquidation engine and margin-ratio calculations are driven by
        Mark Price, not the Last (traded) Price this service already
        captures via ``aggTrade``/``kline_1m`` (see
        :class:`market.events.MarkPriceUpdateEvent` and
        docs/DESIGN.md §9). Fixed here by publishing both events from
        the one response instead of adding a second REST call.
        """
        try:
            records: list[dict] = await self._rest_client.get(
                _PREMIUM_INDEX_PATH, weight=_PREMIUM_INDEX_WEIGHT,
            )
        except Exception:
            log.exception("market_service.premium_index_poll_failed")
            return

        if not isinstance(records, list):
            # Binance returns a plain error object (e.g. {"code": -1121,
            # "msg": "..."}) on some failure modes instead of raising an
            # HTTP error status -- treat that the same as a failed poll
            # rather than iterating over its keys as if they were records.
            log.warning("market_service.premium_index_poll_unexpected_shape", response=str(records)[:200])
            return

        now_ms = int(time.time() * 1000)
        funding_published = 0
        mark_price_published = 0

        for record in records:
            try:
                symbol = record["symbol"]
                funding_rate = Decimal(record.get("lastFundingRate", "0"))
                next_funding_time = int(record.get("nextFundingTime", 0))
                # IMPORTANT: a premiumIndex record's "time" is the server
                # timestamp of THIS response, so it differs on every poll.
                # Used as the funding_rates key it created one row per
                # symbol per poll (97k rows in ~2h on a real run, instead
                # of ~1 per symbol per funding period). nextFundingTime
                # is constant for the whole funding period, so it
                # identifies the period: repeated polls collapse to one
                # row. "time" is only a fallback if it is absent.
                funding_time = next_funding_time or int(record.get("time", now_ms))

                funding_event = FundingRateEvent(
                    symbol=symbol,
                    funding_rate=funding_rate,
                    funding_time_ms=funding_time,
                    next_funding_time_ms=next_funding_time,
                    timestamp_ms=now_ms,
                )
                await self._event_bus.publish(funding_event)
                funding_published += 1
            except (KeyError, InvalidOperation, TypeError, ValueError) as exc:
                # `record` is exactly the thing that just failed to behave
                # like a dict -- don't assume it still is one here. If
                # Binance ever returns an error object instead of the
                # expected array (e.g. {"code": -1121, "msg": "..."}),
                # `records` becomes iterable-over-string-keys and this
                # fallback log line itself must not crash on that.
                symbol_hint = record.get("symbol", "<unknown>") if isinstance(record, dict) else "<malformed_record>"
                log.debug(
                    "market_service.funding_rate_skip",
                    symbol=symbol_hint,
                    error=str(exc),
                )
                continue  # mark price extraction below needs `symbol` too -- skip this record entirely

            try:
                # estimatedSettlePrice only has real meaning for
                # delivery/quarterly contracts; Binance includes it for
                # perpetuals too (typically equal to markPrice there),
                # and we carry it through at no extra cost rather than
                # dropping another field this response already gives us.
                mark_price = Decimal(record.get("markPrice", "0"))
                index_price = Decimal(record.get("indexPrice", "0"))
                estimated_settle_price = Decimal(record.get("estimatedSettlePrice", "0"))

                mark_price_event = MarkPriceUpdateEvent(
                    symbol=symbol,
                    mark_price=mark_price,
                    index_price=index_price,
                    estimated_settle_price=estimated_settle_price,
                    timestamp_ms=now_ms,
                )
                await self._event_bus.publish(mark_price_event)
                mark_price_published += 1
            except (InvalidOperation, TypeError, ValueError) as exc:
                log.debug(
                    "market_service.mark_price_skip",
                    symbol=symbol,
                    error=str(exc),
                )

        log.debug(
            "market_service.premium_index_published",
            funding_rates=funding_published,
            mark_prices=mark_price_published,
            total=len(records),
        )

    async def _poll_open_interest(self) -> None:
        """Fetch open interest for a rotating window of active symbols.

        Uses ``/fapi/v1/openInterest?symbol=<sym>`` (weight=1 per call).
        To conserve rate-limit budget we cap the number of symbols polled
        per cycle to ``_MAX_OI_SYMBOLS``, and rotate through the full
        active list across successive cycles using ``self._oi_poll_cursor``
        rather than always taking the same fixed slice.

        Why this matters: ``SymbolRegistry.active()`` returns symbols in
        stable dict-insertion order every call. A fixed ``active[:50]``
        slice would poll the exact same 50 symbols forever -- anything
        beyond index 50 would never receive a single OI update for the
        entire life of the process. With ~600 active testnet symbols and
        a 60s poll interval, rotating through in batches of 50 gives full
        coverage roughly every 12 minutes (600/50 cycles × 60s) --
        frequent enough to be useful, without exceeding the weight budget
        in any single cycle.

        Each successful response publishes an :class:`OpenInterestEvent`
        on the event bus.
        """
        active = self._symbol_registry.active()

        if not active:
            log.debug("market_service.oi_poll_no_symbols")
            return

        # Rotate the window. The active list's length can change between
        # cycles (symbols delisted/added via periodic refresh), so the
        # cursor is taken modulo the CURRENT length each time rather than
        # assuming it stays valid -- this also self-corrects if the list
        # shrinks below the old cursor position.
        n = len(active)
        # Never wider than the list itself: with fewer than _MAX_OI_SYMBOLS
        # symbols the wrap-around below would otherwise poll the same
        # symbols more than once per cycle.
        window = min(_MAX_OI_SYMBOLS, n)
        start = self._oi_poll_cursor % n
        if start + window <= n:
            targets = active[start : start + window]
        else:
            # Window wraps around the end of the list back to the start.
            targets = active[start:] + active[: (start + window) - n]
        self._oi_poll_cursor = (start + window) % n

        now_ms = int(time.time() * 1000)
        published = 0
        errors = 0
        first_error = ""

        for sym in targets:
            try:
                data: dict = await self._rest_client.get(
                    _OPEN_INTEREST_PATH,
                    params={"symbol": sym.name},
                    weight=_OPEN_INTEREST_WEIGHT,
                )
                oi = Decimal(data.get("openInterest", "0"))

                # Binance's response includes only quantity, not notional.
                # A rough notional estimate requires a price, which we may
                # not have from this endpoint.  We default to 0 and let
                # downstream consumers enrich if they have a price feed.
                oi_value = Decimal(0)

                event = OpenInterestEvent(
                    symbol=sym.name,
                    open_interest=oi,
                    open_interest_value=oi_value,
                    timestamp_ms=now_ms,
                )
                await self._event_bus.publish(event)
                published += 1
            except Exception as exc:
                errors += 1
                first_error = first_error or f"{sym.name}: {type(exc).__name__}: {exc}"
                log.debug(
                    "market_service.oi_poll_error",
                    symbol=sym.name,
                    exc_info=True,
                )

        if errors:
            # Visible at the default INFO level on purpose: a real run got
            # only ~2/3 of the expected open-interest rows and nothing in
            # the log said why, because failures were debug-only.
            log.warning(
                "market_service.oi_poll_errors",
                errors=errors,
                total=len(targets),
                first_error=first_error,
            )
        log.debug(
            "market_service.oi_published",
            published=published,
            errors=errors,
            total=len(targets),
        )

    async def _evict_stale_candle_bars(self) -> None:
        """Periodic sweep for CandleAggregator bars that never completed
        (the stream went silent for that symbol/timeframe entirely -- the
        far more common case of a single missed candle is now handled
        immediately by time-driven closing in on_candle_closed itself,
        not by this sweep). Without this, fully-silent bars would
        accumulate in memory indefinitely over a long-running process.
        See CandleAggregator.evict_stale() for the actual staleness
        logic and why it's async (it may publish a partial bar).
        """
        evicted = await self._candle_aggregator.evict_stale()
        if evicted:
            log.info(
                "market_service.stale_candle_bars_evicted",
                count=evicted,
                remaining=self._candle_aggregator.forming_bar_count,
            )

    async def _on_stream_gap(self, event: StreamGapEvent) -> None:
        """Queue a runtime kline reconnect gap for REST reconciliation.

        Startup recovery handles restarts. After a runtime reconnect Binance does not
        replay the minutes closed while the socket was down, so without this the missing
        minutes make every affected 1h bar INCOMPLETE and the paper service resets those
        symbols' continuity.
        """
        if (
            event.stream != "kline_1m" or not event.connection_id.startswith("group-")
            or event.recovery_status != "UNRESOLVED" or not self._entry_handoff_complete
        ):
            return
        key = (event.connection_id, event.started_ms)
        if key in self._runtime_inflight or key in self._runtime_finished or any(
            (gap.connection_id, gap.started_ms) == key for gap in self._pending_runtime_gaps
        ):
            return
        if len(self._pending_runtime_gaps) + len(self._runtime_inflight) >= _RUNTIME_MAX_PENDING_GAPS:
            self._finish_runtime_gap(key, terminal=True)
            log.warning("market_service.runtime_gap_queue_full", connection_id=event.connection_id,
                        started_ms=event.started_ms)
            return  # StorageService retains the original UNRESOLVED record.
        now = asyncio.get_running_loop().time()
        if not self._pending_runtime_gaps:
            self._runtime_pending_since = now
        self._runtime_latest_reconnect = now
        self._pending_runtime_gaps.append(event)
        self._runtime_reconnect_arrived.set()
        task = self._runtime_reconcile_task
        if task is None or task.done():
            self._runtime_reconcile_task = asyncio.create_task(
                self._run_runtime_reconcile(), name="market-runtime-gap-reconcile",
            )

    def _finish_runtime_gap(self, key: tuple[str, int], *, terminal: bool) -> None:
        self._runtime_inflight.discard(key)
        if len(self._runtime_finished) >= _RUNTIME_MAX_PENDING_GAPS:
            del self._runtime_finished[next(iter(self._runtime_finished))]
        self._runtime_finished[key] = terminal
        self._runtime_terminal_count += int(terminal)

    async def _run_runtime_reconcile(self) -> None:
        deferred: list[_RuntimeRecoveryBatch] = []
        loop = asyncio.get_running_loop()
        while self._pending_runtime_gaps or deferred:
            now = loop.time()
            if deferred and deferred[0].ready_at <= now:
                batch = deferred.pop(0)
            else:
                pending_ready = float("inf")
                if self._pending_runtime_gaps:
                    if self._runtime_pending_since is None:
                        self._runtime_pending_since = self._runtime_latest_reconnect = now
                    pending_ready = min(
                        self._runtime_latest_reconnect + _RUNTIME_RECONCILE_SETTLE_S,
                        self._runtime_pending_since + _RUNTIME_RECONCILE_MAX_DEBOUNCE_S,
                    )
                ready = min(pending_ready, deferred[0].ready_at if deferred else float("inf"))
                if ready > now:
                    # Wake on a newly accepted reconnect and recompute the deadline.
                    self._runtime_reconnect_arrived.clear()
                    try:
                        await asyncio.wait_for(self._runtime_reconnect_arrived.wait(), timeout=ready - now)
                    except TimeoutError:
                        pass
                    continue
                batch = _RuntimeRecoveryBatch(self._pending_runtime_gaps)
                self._pending_runtime_gaps = []
                self._runtime_pending_since = None
                self._runtime_inflight.update((gap.connection_id, gap.started_ms) for gap in batch.gaps)
            batch.passes += 1
            gaps = batch.gaps
            window_start = min(gap.started_ms for gap in gaps) // _CANDLE_INTERVAL_MS * _CANDLE_INTERVAL_MS
            window_start = max(0, window_start - _CANDLE_INTERVAL_MS)
            reconnect_ms = max(gap.ended_ms if gap.ended_ms is not None else gap.timestamp_ms for gap in gaps)
            # The minute containing the reconnect is required even at an exact minute boundary.
            end_ms = (reconnect_ms // _CANDLE_INTERVAL_MS + 1) * _CANDLE_INTERVAL_MS
            end_ms = max(window_start + _CANDLE_INTERVAL_MS, end_ms)
            known_names = {name for gap in gaps for name in gap.affected_symbols}
            known_symbols = {symbol.name: symbol for symbol in self._symbol_registry.all()}
            fallback = any(not gap.affected_symbols for gap in gaps)
            selected = known_names | ({s.name for s in self._symbol_registry.active()} if fallback else set())
            symbols = [known_symbols[name] for name in sorted(selected & known_symbols.keys())]
            scope_known = bool(symbols) and not (known_names - known_symbols.keys())
            clean = scope_known
            scope = tuple(symbol.name for symbol in symbols)
            result: dict[str, int] | None = None
            remaining_weight = max(_PRIORITY_RECOVERY_WEIGHT_CEILING, _MAX_STARTUP_RECOVERY_WEIGHT)
            cursor = batch.cursor if batch.cursor is not None and batch.scope == scope and scope_known else window_start
            for _ in range(_RUNTIME_MAX_PAGES):
                if cursor >= end_ms:
                    break
                page_end = min(cursor + _FOUR_HOURS_MS, end_ms)
                for attempt in range(2):
                    try:
                        result = await asyncio.wait_for(
                            self._recover_recent_candles(
                                symbols, window_start_ms=cursor, window_end_ms=page_end,
                                phase="runtime", runtime_budget=remaining_weight,
                            ), timeout=_RUNTIME_PAGE_TIMEOUT_S,
                        )
                    except Exception as exc:  # noqa: BLE001  # recovery must not stop collection
                        result = None
                        log.warning("market_service.runtime_gap_reconcile_failed", error=str(exc)[:200])
                        # On an unexpected timeout the weight already spent is unknown.
                        remaining_weight = 0
                    if result is None:
                        break
                    remaining_weight -= result["request_weight"]
                    if not (result["failures"] or result["missing_rows"]) or result["skipped_symbols"] or attempt:
                        break
                    await asyncio.sleep(1)
                if result is None or result["skipped_symbols"] or result["failures"] or result["missing_rows"]:
                    clean = False
                    break
                verified_end = result.get("verified_end_ms", cursor)
                if cursor < verified_end <= page_end and verified_end % _CANDLE_INTERVAL_MS == 0:
                    cursor = verified_end
                if cursor < page_end:
                    clean = False
                    break  # The remaining minutes still need to close or settle in storage.
            clean = clean and cursor == end_ms
            terminal = not clean and batch.passes >= _RUNTIME_MAX_PASSES
            if not clean and not terminal:
                batch.cursor = cursor if scope_known else None
                batch.scope = scope
                batch.ready_at = loop.time() + _RUNTIME_CONTINUATION_COOLDOWN_S
                deferred.append(batch)
            else:
                for gap in gaps:
                    self._finish_runtime_gap((gap.connection_id, gap.started_ms), terminal=terminal)
            status = "RECOVERED" if clean else "PARTIAL"
            now_ms = int(time.time() * 1000)
            for gap in gaps:
                try:
                    await self._event_bus.publish(StreamGapEvent(
                        stream=gap.stream, connection_id=gap.connection_id, started_ms=gap.started_ms,
                        ended_ms=gap.ended_ms, reason=gap.reason, recoverable=True,
                        recovery_status=status, timestamp_ms=now_ms, affected_symbols=gap.affected_symbols,
                    ))
                except Exception as exc:  # noqa: BLE001
                    log.warning("market_service.runtime_gap_status_failed", error=str(exc)[:200])
            log.info(
                "market_service.runtime_gap_reconciled", gaps=len(gaps), status=status,
                window_start_ms=window_start, verified_prefix_end_ms=cursor, window_end_ms=end_ms,
                pass_number=batch.passes, terminal=terminal, coverage_timeframe="1m",
                **(result or {}),
            )

    async def _recover_recent_candles(
        self,
        active_symbols: Sequence[Symbol],
        *,
        window_start_ms: int | None = None,
        phase: str = "initial",
        window_end_ms: int | None = None,
        runtime_budget: int = 0,
    ) -> dict[str, int] | None:
        """Fetch authoritative closed 1m klines after a restart (or, with phase "runtime", a reconnect).

        ``phase="runtime"`` fills minutes lost to a socket reconnect while the process keeps
        running. It uses its own weight budget, does not re-seed or flush the aggregator (the
        live stream already fed it), ignores the newest closed minutes that may still be in the
        storage batch, and touches no startup recovery state; it returns a summary instead.

        Recovery publishes events tagged REST_BACKFILL and recovered=True. Paper trading may use
        them to warm indicators and advance held-bar accounting, but the
        paper service discards any resulting entry intent. All requests go
        through the shared rate limiter and only returned venue observations
        are published.
        """
        runtime = phase == "runtime"
        if runtime and window_start_ms is not None and window_end_ms is not None:
            return await self._recover_committed_page(active_symbols, window_start_ms, window_end_ms, runtime_budget)
        if self._database is None:
            if not runtime:
                self._recovery_stats = {"status": "skipped_no_database"}
            log.info("market_service.candle_recovery_skipped", reason="database_not_injected")
            return None

        from storage import repository

        symbols_by_name = {symbol.name.strip().upper(): symbol for symbol in active_symbols if symbol.name.strip()}
        names = sorted(symbols_by_name)
        if not names:
            if not runtime:
                self._recovery_stats = {"status": "no_active_symbols"}
            return None
        now_ms = int(time.time() * 1000)
        latest_closed_open = now_ms // _CANDLE_INTERVAL_MS * _CANDLE_INTERVAL_MS - _CANDLE_INTERVAL_MS
        if runtime:
            latest_closed_open -= _RUNTIME_RECONCILE_FLUSH_LAG_MINUTES * _CANDLE_INTERVAL_MS
            self._recovery_weight_used = 0
        # Two consecutive 4h windows reconstruct any current 4h/1h/15m/5m
        # bucket and the just-completed prior 4h interval.
        start_ms = (
            (now_ms // _FOUR_HOURS_MS) * _FOUR_HOURS_MS - _FOUR_HOURS_MS
            if window_start_ms is None else window_start_ms
        )
        end_ms = latest_closed_open + _CANDLE_INTERVAL_MS
        if window_start_ms is None:
            self._recovery_cutoff_open_ms = end_ms
            self._recovery_weight_used = 0
        recovered_rows = 0
        missing_rows = 0
        failures = 0
        skipped_symbols = 0
        stale_symbols = 0
        older_gap_symbols = 0
        recovery_weight = 0
        earliest_gap_ms: int | None = None
        limited_symbols: set[str] = set()
        offset = (now_ms // 60_000) % len(names)
        rotated = names[offset:] + names[:offset]
        priority_order = tuple(name for name in self._priority_recovery_order() if name in symbols_by_name)
        priority_set = frozenset(priority_order)
        if priority_set:
            self._priority_scope_active = True
            ordered = [*priority_order, *(name for name in rotated if name not in priority_set)]
        else:
            ordered = rotated

        for name in ordered:
            market_symbol = symbols_by_name[name]
            first_expected = start_ms
            if market_symbol.onboard_date_ms is not None and market_symbol.onboard_date_ms > first_expected:
                first_expected = (
                    (market_symbol.onboard_date_ms + _CANDLE_INTERVAL_MS - 1) // _CANDLE_INTERVAL_MS
                ) * _CANDLE_INTERVAL_MS
            if first_expected > latest_closed_open:
                continue
            try:
                async with self._database.session() as session:
                    latest = await repository.get_latest_candle_time(session, symbol=name, timeframe="1m")
                    records = await repository.get_candles(
                        session, symbol=name, timeframe="1m", start_ms=start_ms, end_ms=end_ms,
                    )
            except Exception as exc:  # noqa: BLE001  # recovery must not stop market collection
                failures += 1
                limited_symbols.add(name)
                if not runtime:
                    self._current_recovery_windows.setdefault(name, []).append((first_expected, end_ms))
                earliest_gap_ms = start_ms if earliest_gap_ms is None else min(earliest_gap_ms, start_ms)
                log.warning("market_service.candle_recovery_read_failed", symbol=name, error=str(exc)[:200])
                await asyncio.sleep(0)
                continue

            observed: dict[int, CandleClosedEvent] = {}
            for record in records:
                if record.quality != CandleQuality.COMPLETE.value:
                    continue
                try:
                    provenance = CandleProvenance(record.provenance)
                except ValueError:
                    provenance = CandleProvenance.UNKNOWN
                event = CandleClosedEvent(
                    symbol=name, timeframe="1m", open_time_ms=record.open_time_ms,
                    open=record.open, high=record.high, low=record.low, close=record.close,
                    volume=record.volume, quote_volume=record.quote_volume, trade_count=record.trade_count,
                    taker_buy_volume=record.taker_buy_volume,
                    taker_buy_quote_volume=record.taker_buy_quote_volume,
                    quality=CandleQuality.COMPLETE, expected_count=record.expected_count,
                    received_count=record.received_count, provenance=provenance, timestamp_ms=now_ms,
                )
                observed[event.open_time_ms] = event
                if not runtime:
                    self._candle_aggregator.seed(event)

            expected_opens = list(range(first_expected, latest_closed_open + 1, _CANDLE_INTERVAL_MS))
            missing = [open_ms for open_ms in expected_opens if open_ms not in observed]
            has_older_expected_gap = phase == "initial" and ((
                latest is not None and latest < start_ms - _CANDLE_INTERVAL_MS
            ) or (
                latest is None and market_symbol.onboard_date_ms is not None
                and market_symbol.onboard_date_ms < start_ms
            ))
            if has_older_expected_gap:
                older_gap_symbols += 1
                if latest is not None:
                    self._record_older_gap(name, latest, start_ms)
                else:
                    self._older_recovery_deficiencies.add(name)  # boundaries unknown: never auto-cleared
                limited_symbols.add(name)
                earliest_gap_ms = start_ms if earliest_gap_ms is None else min(earliest_gap_ms, start_ms)
            if not missing:
                if not runtime:
                    await self._candle_aggregator.flush_recovered(now_ms, symbol=name)
                await asyncio.sleep(0)
                continue

            stale_symbols += 1
            request_start = missing[0]
            earliest_gap_ms = request_start if earliest_gap_ms is None else min(earliest_gap_ms, request_start)
            request_limit = (latest_closed_open - request_start) // _CANDLE_INTERVAL_MS + 1
            request_weight = _kline_request_weight(request_limit)
            if name in priority_set:
                phase_limit = max(_PRIORITY_RECOVERY_WEIGHT_CEILING, _MAX_STARTUP_RECOVERY_WEIGHT)
                if phase == "initial":
                    phase_limit = max(0, phase_limit - _STARTUP_HANDOFF_RESERVE_WEIGHT)
            else:
                phase_limit = (
                    _MAX_STARTUP_RECOVERY_WEIGHT - _STARTUP_HANDOFF_RESERVE_WEIGHT
                    if phase == "initial" else _MAX_STARTUP_RECOVERY_WEIGHT
                )
            if self._recovery_weight_used + request_weight > phase_limit:
                skipped_symbols += 1
                missing_rows += len(missing)
                limited_symbols.add(name)
                if not runtime:
                    self._record_missing_opens(name, missing)
                    await self._candle_aggregator.flush_recovered(now_ms, symbol=name)
                await asyncio.sleep(0)
                continue

            recovery_weight += request_weight  # count attempts, including failures
            self._recovery_weight_used += request_weight
            try:
                raw = await self._rest_client.get(
                    _KLINES_PATH,
                    params={
                        "symbol": name,
                        "interval": "1m",
                        "startTime": request_start,
                        "endTime": latest_closed_open,
                        "limit": max(1, min(500, request_limit)),
                    },
                    weight=request_weight,
                )
                events = self._parse_recovered_klines(name, raw, now_ms)
                if runtime:
                    # The request spans from the first missing minute, so it also returns minutes the
                    # live stream already delivered. Publish only the ones that were actually missing.
                    missing_set = set(missing)
                    events = [event for event in events if event.open_time_ms in missing_set]
                returned = {event.open_time_ms for event in events}
                unrecovered = set(missing) - returned
                missing_rows += len(unrecovered)
                if unrecovered:
                    limited_symbols.add(name)
                    if not runtime:
                        self._record_missing_opens(name, sorted(unrecovered))
                for event in events:
                    await self._event_bus.publish(event)
                recovered_rows += len(events)
            except Exception as exc:  # noqa: BLE001  # REST failure leaves the gap explicit
                failures += 1
                missing_rows += len(missing)
                limited_symbols.add(name)
                if not runtime:
                    self._record_missing_opens(name, missing)
                log.warning("market_service.candle_recovery_failed", symbol=name, error=str(exc)[:200])
            if not runtime:
                await self._candle_aggregator.flush_recovered(now_ms, symbol=name)
            # A symbol's bounded seed window can still contain hundreds of
            # events. Yield between symbols so heartbeats and stream tasks do
            # not wait for the full-universe pass to finish.
            await asyncio.sleep(0)

        if runtime:
            return {
                "stale_symbols": stale_symbols, "skipped_symbols": skipped_symbols,
                "recovered_rows": recovered_rows, "missing_rows": missing_rows, "failures": failures,
                "request_weight": recovery_weight,
                "priority_limited": len(limited_symbols & priority_set),
            }
        has_gap = bool(stale_symbols or older_gap_symbols or skipped_symbols or failures)
        status = "RECOVERED" if not (skipped_symbols or failures or missing_rows or older_gap_symbols) else "PARTIAL"
        if has_gap and earliest_gap_ms is not None:
            await self._event_bus.publish(StreamGapEvent(
                stream="kline_1m", connection_id=f"startup-recovery-{phase}", started_ms=earliest_gap_ms,
                ended_ms=now_ms, reason=f"startup candle reconciliation ({phase})", recoverable=True,
                recovery_status=status, timestamp_ms=now_ms,
            ))
        phase_stats: dict[str, int | str] = {
            "status": status,
            "phase": phase,
            "symbols": len(names),
            "stale_symbols": stale_symbols,
            "skipped_symbols": skipped_symbols,
            "phase_request_weight": recovery_weight,
            "request_weight": self._recovery_weight_used,
            "recovered_rows": recovered_rows,
            "missing_rows": missing_rows,
            "failures": failures,
            "older_gap_symbols": older_gap_symbols,
            "limited_symbols": len(limited_symbols),
            "priority_symbols": len(priority_set),
            "priority_limited": len(limited_symbols & priority_set),
        }
        self._recovery_priority_unrecovered.update(limited_symbols & priority_set)
        self._startup_deficiencies_recorded = True
        # Keep this per-symbol limitation separate from aggregate recovery
        # health. It is cleared only by reassess_entry_readiness() after a
        # verified repair or a verified live post-handoff observation.
        self._entry_gate_limited_symbols.update(limited_symbols)
        if phase == "initial" or not self._recovery_stats:
            self._recovery_stats = {**phase_stats, "initial_status": status}
        else:
            previous_status = self._recovery_stats.get("status")
            self._recovery_stats = {
                **self._recovery_stats,
                **{f"handoff_{key}": value for key, value in phase_stats.items() if key != "status"},
                "handoff_status": status,
                "status": "RECOVERED" if previous_status == "RECOVERED" and status == "RECOVERED" else "PARTIAL",
                "request_weight": self._recovery_weight_used,
            }
        if status == "RECOVERED":
            log.info("market_service.candle_recovery_complete", **phase_stats)
        else:
            log.warning("market_service.candle_recovery_partial", **phase_stats)
            if priority_set and not (limited_symbols & priority_set):
                log.info(
                    "market_service.candle_recovery_gaps_outside_priority_scope",
                    phase=phase, limited_symbols=len(limited_symbols), priority_symbols=len(priority_set),
                )
        return None

    def _record_missing_opens(self, symbol: str, opens: Sequence[int]) -> None:
        ranges: list[tuple[int, int]] = []
        for open_ms in opens:
            end = open_ms + _CANDLE_INTERVAL_MS
            if ranges and ranges[-1][1] == open_ms:
                ranges[-1] = (ranges[-1][0], end)
            else:
                ranges.append((open_ms, end))
            if len(ranges) > 16:
                # A fragmented window remains conservative without keeping
                # an interval object for every missing minute in the universe.
                ranges = [(opens[0], opens[-1] + _CANDLE_INTERVAL_MS)]
                break
        self._current_recovery_windows.setdefault(symbol, []).extend(ranges)

    def _record_older_gap(self, symbol: str, latest_ms: int, start_ms: int) -> None:
        """Keep the whole known gap. Only the recent part is operational; the rest is historical evidence."""
        gap_start = self._minute_ceil(latest_ms + _CANDLE_INTERVAL_MS)
        if gap_start >= start_ms:
            return
        horizon = start_ms - _OPERATIONAL_HORIZON_MS
        if gap_start < horizon:
            self._historical_recovery_windows.setdefault(symbol, []).append((gap_start, horizon))
        self._current_recovery_windows.setdefault(symbol, []).append((max(gap_start, horizon), start_ms))

    @staticmethod
    def _subtract_verified(ranges: Sequence[tuple[int, int]], start_ms: int, end_ms: int) -> list[tuple[int, int]]:
        remaining: list[tuple[int, int]] = []
        for left, right in ranges:
            if end_ms <= left or start_ms >= right:
                remaining.append((left, right))
            else:
                if left < start_ms:
                    remaining.append((left, start_ms))
                if end_ms < right:
                    remaining.append((end_ms, right))
        return remaining

    def _record_verified_page(self, symbol: str, start_ms: int, end_ms: int) -> None:
        for windows in (self._current_recovery_windows, self._historical_recovery_windows):
            remaining = self._subtract_verified(windows.get(symbol, ()), start_ms, end_ms)
            if remaining:
                windows[symbol] = remaining
            else:
                windows.pop(symbol, None)
        if symbol not in self._current_recovery_windows and symbol not in self._older_recovery_deficiencies:
            self._recovery_priority_unrecovered.discard(symbol)

    async def _recover_committed_page(
        self, symbols: Sequence[Symbol], start_ms: int, end_ms: int, budget: int,
    ) -> dict[str, int] | None:
        """Repair a bounded page. Success requires a fresh read after the write committed."""
        from storage import repository

        db = self._database
        if db is None or not symbols:
            return None
        counts = dict.fromkeys(
            ("skipped_symbols", "failures", "missing_rows", "stale_symbols", "recovered_rows", "request_weight",
             "aggregate_rows_rebuilt"), 0,
        )
        now_ms = int(time.time() * 1000)
        latest_boundary = now_ms // _CANDLE_INTERVAL_MS * _CANDLE_INTERVAL_MS
        if end_ms - start_ms > _FOUR_HOURS_MS:
            return None
        # At the debounce cap a late reconnect's final candle may still be
        # forming or buffered. Verify the settled prefix and let the same
        # batch's continuation check the rest later.
        settled_boundary = (now_ms - _RUNTIME_CLOSED_MINUTE_SETTLE_MS) // _CANDLE_INTERVAL_MS * _CANDLE_INTERVAL_MS
        end_ms = min(end_ms, settled_boundary)
        if end_ms <= start_ms:
            return None
        by_name = {symbol.name: symbol for symbol in symbols}
        priority = [name for name in self._priority_recovery_order() if name in by_name]
        ordered = dict.fromkeys([*priority, *by_name])
        for name in ordered:
            symbol = by_name[name]
            first = max(start_ms, self._minute_ceil(symbol.onboard_date_ms or 0))
            # Delivery timestamps are authoritative only after the contract stops trading.
            delivery = symbol.delivery_date_ms if not symbol.is_active else None
            last = min(end_ms, self._minute_ceil(delivery)) if delivery else end_ms
            if first >= last:
                continue
            expected = set(range(first, last, _CANDLE_INTERVAL_MS))
            # Whole 4h boundaries also cover the constituent range for smaller aggregates.
            read_start = first // _FOUR_HOURS_MS * _FOUR_HOURS_MS
            read_end = min(latest_boundary, (last + _FOUR_HOURS_MS - 1) // _FOUR_HOURS_MS * _FOUR_HOURS_MS)
            try:
                async with db.session() as session:
                    rows = await repository.get_candles(
                        session, symbol=name, timeframe="1m", start_ms=read_start, end_ms=read_end,
                    )
                missing = expected - {row.open_time_ms for row in rows if row.quality == CandleQuality.COMPLETE.value}
                fetched: list[CandleClosedEvent] = []
                if missing:
                    counts["stale_symbols"] += 1
                    request_start = min(missing)
                    request_limit = (last - request_start) // _CANDLE_INTERVAL_MS
                    weight = _kline_request_weight(request_limit)
                    if counts["request_weight"] + weight > budget:
                        counts["skipped_symbols"] += 1
                        counts["missing_rows"] += len(missing)
                        continue
                    counts["request_weight"] += weight
                    raw = await self._rest_client.get(_KLINES_PATH, params={
                        "symbol": name, "interval": "1m", "startTime": request_start,
                        "endTime": last - _CANDLE_INTERVAL_MS, "limit": request_limit,
                    }, weight=weight)
                    fetched = [e for e in self._parse_recovered_klines(name, raw, now_ms) if e.open_time_ms in missing]
                async with db.session() as session:
                    if fetched:
                        await repository.upsert_candles(session, fetched)
                    rows = await repository.get_candles(
                        session, symbol=name, timeframe="1m", start_ms=read_start, end_ms=read_end,
                    )
                    complete = {
                        row.open_time_ms: CandleClosedEvent(
                            symbol=name, timeframe="1m", open_time_ms=row.open_time_ms,
                            open=row.open, high=row.high, low=row.low, close=row.close, volume=row.volume,
                            quote_volume=row.quote_volume, trade_count=row.trade_count,
                            taker_buy_volume=row.taker_buy_volume, taker_buy_quote_volume=row.taker_buy_quote_volume,
                            quality=CandleQuality.COMPLETE, timestamp_ms=now_ms,
                        ) for row in rows if row.quality == CandleQuality.COMPLETE.value
                    }
                    rebuilt = rebuild_closed_aggregates(name, complete, first, last, latest_boundary)
                    if rebuilt:
                        await repository.upsert_candles(session, rebuilt)
                async with db.session() as session:
                    verified = await repository.get_candles(
                        session, symbol=name, timeframe="1m", start_ms=first, end_ms=last,
                    )
                unverified = expected - {row.open_time_ms for row in verified
                                         if row.quality == CandleQuality.COMPLETE.value}
                counts["missing_rows"] += len(unverified)
                if not unverified:
                    self._record_verified_page(name, first, last)
                counts["recovered_rows"] += len(fetched)
                counts["aggregate_rows_rebuilt"] += len(rebuilt)
                # Forming aggregates can still consume these minutes. Finalized
                # aggregates were repaired in storage without a second live close.
                for event in fetched:
                    await self._event_bus.publish(event)
                for timeframe in sorted({e.timeframe for e in rebuilt} | ({"1m"} if fetched else set())):
                    await self._event_bus.publish(CandleHistoryRepairedEvent(
                        symbol=name, timeframe=timeframe, timestamp_ms=now_ms,
                    ))
            except Exception as exc:  # noqa: BLE001  # retain an explicit partial result
                counts["failures"] += 1
                log.warning("market_service.runtime_recovery_symbol_failed", symbol=name, error=str(exc)[:200])
            await asyncio.sleep(0)
        if not (counts["skipped_symbols"] or counts["failures"] or counts["missing_rows"]):
            counts["verified_end_ms"] = end_ms
        return counts

    @staticmethod
    def _minute_ceil(timestamp_ms: int) -> int:
        return (timestamp_ms + _CANDLE_INTERVAL_MS - 1) // _CANDLE_INTERVAL_MS * _CANDLE_INTERVAL_MS

    @staticmethod
    def _parse_recovered_klines(symbol: str, raw: object, now_ms: int) -> list[CandleClosedEvent]:
        if not isinstance(raw, list):
            return []
        by_open: dict[int, CandleClosedEvent] = {}
        for row in raw:
            try:
                if not isinstance(row, list) or len(row) < 11:
                    continue
                open_ms = int(row[0])
                close_ms = int(row[6])
                if (open_ms < 0 or open_ms % _CANDLE_INTERVAL_MS
                        or close_ms != open_ms + _CANDLE_INTERVAL_MS - 1 or close_ms >= now_ms):
                    continue
                candle = CandleClosedEvent(
                    symbol=symbol,
                    timeframe="1m",
                    open_time_ms=open_ms,
                    open=Decimal(str(row[1])),
                    high=Decimal(str(row[2])),
                    low=Decimal(str(row[3])),
                    close=Decimal(str(row[4])),
                    volume=Decimal(str(row[5])),
                    quote_volume=Decimal(str(row[7])),
                    trade_count=int(row[8]),
                    taker_buy_volume=Decimal(str(row[9])),
                    taker_buy_quote_volume=Decimal(str(row[10])),
                    quality=CandleQuality.COMPLETE,
                    expected_count=1,
                    received_count=1,
                    provenance=CandleProvenance.REST_BACKFILL,
                    recovered=True,
                    timestamp_ms=now_ms,
                )
                if candle.low > min(candle.open, candle.close) or candle.high < max(candle.open, candle.close):
                    continue
                by_open[open_ms] = candle
            except (IndexError, InvalidOperation, ValueError, TypeError):
                continue
        return [by_open[timestamp] for timestamp in sorted(by_open)]

    async def _reconnect_stale_websocket_groups(self) -> None:
        """Periodic watchdog: force-reconnect any WebSocket connection
        group that's connected but has gone silent (see
        WebSocketManager.reconnect_stale_groups()). Complements
        health()'s detection of this state with actual remediation --
        without this, a stale group would just sit there reporting
        unhealthy forever, since a socket that's open but silent never
        raises anything for the existing reconnect-on-error logic to
        react to.
        """
        reconnected = await self._ws_manager.reconnect_stale_groups()
        if reconnected:
            log.warning(
                "market_service.stale_websocket_groups_reconnected",
                count=reconnected,
            )

    # ── internal helpers ─────────────────────────────────────────────────

    @staticmethod
    async def _stop_component(component: object, label: str) -> None:
        """Call ``stop()`` on *component*, swallowing exceptions so one
        failing sub-component doesn't prevent the rest from shutting down.
        """
        try:
            stop = getattr(component, "stop", None)
            if stop is not None:
                await stop()
            log.info("market_service.component_stopped", component=label)
        except Exception:
            log.exception(
                "market_service.component_stop_failed", component=label,
            )

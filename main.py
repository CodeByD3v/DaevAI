"""
Composition root (Phase 1). Wires the platform layer and the
Market Service explicitly -- no dependency-injection container,
see docs/ARCHITECTURE.md §2.1.

Boot sequence: config -> logging -> database -> event bus ->
market service -> clean shutdown in reverse.

Run:
    python main.py

For an unattended long-running check (e.g. the Phase 1 24h exit
criterion, see docs/ROADMAP.md), pair this with tools/monitor_run.py,
which tails this process's log output and periodically samples memory
into a CSV -- see that script's docstring for usage.
"""

from __future__ import annotations

import asyncio
import signal
import time
from decimal import Decimal

from core.config import get_config
from core.database import Database
from core.events import EventBus
from core.lifecycle import Runtime
from core.logging import configure_logging, get_logger
from market.market_service import MarketService
from storage.persistence_service import StorageService
from storage.run_log import RunLog

log = get_logger(__name__)

# How often to log a health snapshot while running. This is the signal
# tools/monitor_run.py greps for during a long unattended run -- without
# it, health() is only ever logged once, at boot, which isn't useful for
# verifying "was this actually healthy most of the 24 hours."
_HEALTH_LOG_INTERVAL_S = 5 * 60  # 5 minutes


async def _periodic_health_logger(runtime: Runtime) -> None:
    while True:
        await asyncio.sleep(_HEALTH_LOG_INTERVAL_S)
        try:
            health = await runtime.health()
            log.info(
                "daevai.health_check",
                healthy=health.healthy,
                summary=health.summary(),
                services={status.name: status.model_dump(mode="json") for status in health.statuses},
            )
        except Exception:
            # A failure to even *check* health shouldn't take the process
            # down -- log it and keep trying on the next interval.
            log.exception("daevai.health_check_failed")


def _build_paper_service(config, database, event_bus):  # type: ignore[no-untyped-def]
    """Assemble the paper trading chain. Imports are local so a collector-only run loads none of it."""
    from backtest.data import load_bars
    from backtest.universe import partition_symbols
    from core.config import Environment
    from paper.exchange import PaperConfig, PaperExchange
    from paper.service import PaperTradingService
    from risk.engine import RiskEngine, RiskLimits
    from storage.paper_store import PostgresSignalStore, PostgresStateStore
    from strategy.ema_cross import EmaCrossStrategy

    if config.environment == Environment.LIVE:
        raise SystemExit("PAPER_TRADING_ENABLED is refused when ENVIRONMENT=live")
    exchange = PaperExchange(
        event_bus,
        PaperConfig(
            initial_balance=Decimal(str(config.paper_initial_balance)), latency_ms=config.paper_latency_ms,
        ),
        state_store=PostgresStateStore(
            database, f"ledger:{'testnet' if config.binance_testnet else 'mainnet'}:{config.paper_timeframe}",
        ),
    )
    limits = RiskLimits(
        risk_per_trade=config.paper_risk_per_trade, leverage=config.paper_leverage,
        max_positions=config.paper_max_positions,
    )
    symbols = [x.strip().upper() for x in config.paper_symbols.split(",") if x.strip()] or None
    bar_ms = {"1m": 60_000, "5m": 300_000, "15m": 900_000, "1h": 3_600_000, "4h": 14_400_000}[
        config.paper_timeframe
    ]

    async def warmup_loader(members):  # type: ignore[no-untyped-def]
        end = int(time.time() * 1000) // bar_ms * bar_ms
        return await load_bars(
            database, config.paper_timeframe, end - 120 * bar_ms, end, members, require_contiguous=False,
        )

    def active_universe(snapshot):  # type: ignore[no-untyped-def]
        rows = [(s.name, s.contract_type, s.quote_asset, s.underlying_type) for s in snapshot if s.is_active]
        return partition_symbols((row[0] for row in rows), rows, config.paper_universe).selected

    service = PaperTradingService(
        event_bus, exchange, EmaCrossStrategy(), RiskEngine(limits), PostgresSignalStore(database),
        timeframe=config.paper_timeframe, symbols=symbols, active_universe=active_universe,
        warmup_reload=warmup_loader,
        max_entry_age_ms=config.paper_entry_max_age_seconds * 1000,
        expiry_mark_max_age_ms=config.paper_expiry_mark_max_age_seconds * 1000,
        require_market_entry_readiness=True,
    )
    return service


async def run() -> None:
    config = get_config()
    configure_logging(config)
    log.info("daevai.boot", environment=config.environment.value)
    log.info("daevai.config_loaded", **config.loaded_summary())

    database = Database(config.resolved_database_url)
    event_bus = EventBus()
    run_log = RunLog(
        database,
        network="testnet" if config.binance_testnet else "mainnet",
        environment=config.environment.value,
    )
    storage_service = StorageService(
        event_bus, database,
        trades_retention_days=config.trades_retention_days,
        mark_price_sample_seconds=config.mark_price_sample_seconds,
    )
    market_service = MarketService(event_bus, config, database)

    paper_service = None
    if config.paper_trading_enabled:
        paper_service = _build_paper_service(config, database, event_bus)
        # Startup candle recovery serves held positions and the paper universe first.
        market_service.set_priority_symbols_provider(paper_service.priority_symbols, health_scope=paper_service.entry_symbols)

    runtime = Runtime()
    runtime.register(database)
    runtime.register(event_bus)
    # run_log goes right after the platform layer so the run row exists
    # before any data is written, and (stopping in reverse) is closed
    # after the last flush. It never raises into the app.
    runtime.register(run_log)
    # storage_service must be registered (and therefore started) before
    # market_service: it subscribes to CandleClosedEvent/MarketTickEvent/
    # FundingRateEvent/OpenInterestEvent, and those subscriptions need to
    # exist before market_service starts publishing anything. See
    # storage/persistence_service.py's module docstring.
    runtime.register(storage_service)
    if paper_service is not None:
        # Before market_service, for the same reason as storage_service: its subscriptions must
        # exist before anything is published.
        runtime.register(paper_service)
    runtime.register(market_service)

    await runtime.start_all()
    log.info("daevai.ready", health=(await runtime.health()).summary())

    health_logger_task = asyncio.create_task(_periodic_health_logger(runtime))

    stop_event = asyncio.Event()

    def _request_shutdown(*_: object) -> None:
        log.info("daevai.shutdown_requested")
        stop_event.set()

    loop = asyncio.get_running_loop()
    try:
        # Unix: proper asyncio-integrated signal handling.
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, _request_shutdown)
    except NotImplementedError:
        # Windows: ProactorEventLoop doesn't support add_signal_handler.
        # signal.signal() still works for SIGINT (Ctrl+C), but its handler
        # runs outside the event loop's context -- calling stop_event.set()
        # (an asyncio.Event) directly from there isn't thread-safe and can
        # corrupt the loop's internal state. call_soon_threadsafe() schedules
        # the actual state change back onto the loop correctly.
        signal.signal(signal.SIGINT, lambda *_: loop.call_soon_threadsafe(_request_shutdown))

    await stop_event.wait()

    health_logger_task.cancel()
    try:
        await health_logger_task
    except asyncio.CancelledError:
        pass

    await runtime.stop_all()
    log.info("daevai.shutdown_complete")


if __name__ == "__main__":
    asyncio.run(run())

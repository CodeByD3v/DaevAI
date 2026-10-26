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
            )
        except Exception:
            # A failure to even *check* health shouldn't take the process
            # down -- log it and keep trying on the next interval.
            log.exception("daevai.health_check_failed")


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
    market_service = MarketService(event_bus, config)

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
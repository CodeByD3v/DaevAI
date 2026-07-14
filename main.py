"""
Composition root (Phase 1). Wires the platform layer and the
Market Service explicitly -- no dependency-injection container,
see docs/ARCHITECTURE.md §2.1.

Boot sequence: config -> logging -> database -> event bus ->
market service -> clean shutdown in reverse.

Run:
    python main.py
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

log = get_logger(__name__)


async def run() -> None:
    config = get_config()
    configure_logging(config)
    log.info("daevai.boot", environment=config.environment.value)
    log.info("daevai.config_loaded", **config.loaded_summary())

    database = Database(config.resolved_database_url)
    event_bus = EventBus()
    market_service = MarketService(event_bus, config)

    runtime = Runtime()
    runtime.register(database)
    runtime.register(event_bus)
    runtime.register(market_service)

    await runtime.start_all()
    log.info("daevai.ready", health=(await runtime.health()).summary())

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

    await runtime.stop_all()
    log.info("daevai.shutdown_complete")


if __name__ == "__main__":
    asyncio.run(run())
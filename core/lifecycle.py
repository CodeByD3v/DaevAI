"""
The Service lifecycle protocol every application service implements,
plus the runtime boot/shutdown sequencer. See docs/ARCHITECTURE.md §2.2.

Usage:
    runtime = Runtime()
    runtime.register(database)
    runtime.register(event_bus)
    runtime.register(market_service)
    await runtime.start_all()
    ...
    await runtime.stop_all()
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from core.health import HealthStatus, SystemHealth
from core.logging import get_logger

log = get_logger(__name__)


@runtime_checkable
class Service(Protocol):
    """Every platform and application component that the runtime manages
    implements this. Duck-typed via Protocol -- a class doesn't need to
    inherit from anything, it just needs these four methods."""

    async def start(self) -> None: ...
    async def stop(self) -> None: ...
    async def health(self) -> HealthStatus: ...
    async def ready(self) -> bool: ...


class Runtime:
    """Boots services in registration order, shuts them down in reverse.
    Registration order matters: register platform components (database,
    event bus) before application services that depend on them.
    """

    def __init__(self) -> None:
        self._services: list[Service] = []
        self._started: list[Service] = []

    def register(self, service: Service) -> None:
        self._services.append(service)

    async def start_all(self) -> None:
        for service in self._services:
            name = type(service).__name__
            log.info("service.starting", service=name)
            try:
                await service.start()
            except Exception:
                log.error("service.start_failed", service=name)
                # Unwind anything already started, in reverse, before propagating.
                await self._stop(reversed(self._started))
                raise
            self._started.append(service)
            log.info("service.started", service=name)

    async def stop_all(self) -> None:
        await self._stop(reversed(self._started))
        self._started.clear()

    async def _stop(self, services) -> None:
        for service in services:
            name = type(service).__name__
            try:
                await service.stop()
                log.info("service.stopped", service=name)
            except Exception:  # noqa: BLE001
                # A failure to stop one service must not prevent the others
                # from being given a chance to shut down cleanly too.
                log.error("service.stop_failed", service=name)

    async def health(self) -> SystemHealth:
        statuses = [await service.health() for service in self._started]
        return SystemHealth(statuses=tuple(statuses))

    async def ready(self) -> bool:
        return all([await service.ready() for service in self._started])

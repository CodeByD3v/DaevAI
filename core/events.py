"""
The event bus: typed, async, in-process pub/sub for v1.
No middleware, replay, or dead-letter queue yet -- those are designed
once a real event is actually flowing end-to-end, not before.
See docs/ARCHITECTURE.md §2.3.
"""

from __future__ import annotations

import asyncio
import logging
from collections import defaultdict
from collections.abc import Awaitable, Callable
from typing import Protocol, TypeVar, runtime_checkable
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from core.health import HealthStatus

logger = logging.getLogger(__name__)


class Event(BaseModel):
    """Base class every event type extends. Carries a correlation_id so a
    single decision chain (tick -> feature -> signal -> order -> fill) can
    be traced across every service's logs and stored events."""

    model_config = ConfigDict(frozen=True)

    event_id: str = Field(default_factory=lambda: str(uuid4()))
    correlation_id: str = Field(default_factory=lambda: str(uuid4()))
    timestamp_ms: int


E = TypeVar("E", bound=Event)
Handler = Callable[[E], Awaitable[None]]


@runtime_checkable
class Publisher(Protocol):
    """Structural type for 'anything that can publish an Event' --
    the real EventBus satisfies this automatically, and so does any
    minimal test double with a matching publish() method, without
    needing to inherit from the concrete EventBus class. Consumers
    that only ever call .publish() (CandleAggregator, WebSocketManager,
    MarketService, ...) should type their event_bus parameter as
    Publisher, not EventBus, so tests can pass a lightweight mock
    without a nominal-inheritance mismatch mypy would otherwise flag."""

    async def publish(self, event: Event) -> None: ...


class EventBus:
    """Minimal async pub/sub. Subscribers are matched by event *type*.

    Handlers that raise are logged and isolated -- one broken subscriber
    must not prevent other subscribers, or the publisher, from proceeding.
    """

    def __init__(self) -> None:
        self._subscribers: dict[type[Event], list[Handler]] = defaultdict(list)
        self._started = False

    def subscribe(self, event_type: type[E], handler: Handler) -> None:
        self._subscribers[event_type].append(handler)
        logger.debug("subscribed %s to %s", getattr(handler, "__qualname__", handler), event_type.__name__)

    async def publish(self, event: Event) -> None:
        handlers = self._subscribers.get(type(event), [])
        if not handlers:
            logger.debug("no subscribers for %s (event_id=%s)", type(event).__name__, event.event_id)
            return

        results = await asyncio.gather(
            *(self._safe_call(handler, event) for handler in handlers),
            return_exceptions=True,
        )
        for result in results:
            if isinstance(result, Exception):
                logger.error(
                    "event handler failed for %s (event_id=%s): %r",
                    type(event).__name__, event.event_id, result,
                )

    async def _safe_call(self, handler: Handler, event: Event) -> None:
        await handler(event)

    async def start(self) -> None:
        self._started = True

    async def stop(self) -> None:
        self._started = False

    async def health(self) -> HealthStatus:
        return HealthStatus(name="event_bus", healthy=self._started)

    async def ready(self) -> bool:
        return self._started
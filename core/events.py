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
from typing import Awaitable, Callable, TypeVar
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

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


class EventBus:
    """Minimal async pub/sub. Subscribers are matched by event *type*.

    Handlers that raise are logged and isolated -- one broken subscriber
    must not prevent other subscribers, or the publisher, from proceeding.
    """

    def __init__(self) -> None:
        self._subscribers: dict[type[Event], list[Handler]] = defaultdict(list)
        self._started = False

    def subscribe(self, event_type: type[E], handler: Handler) -> None:
        self._subscribers[event_type].append(handler)  # type: ignore[arg-type]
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

    async def health(self) -> "HealthStatus":
        from core.health import HealthStatus
        return HealthStatus(name="event_bus", healthy=self._started)

    async def ready(self) -> bool:
        return self._started

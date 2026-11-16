"""The exchange interface the Strategy -> Risk -> Execution chain is written against.

``PaperExchange`` (``paper/exchange.py``) implements it today; the real Binance execution service
(Phase 6) must implement the same methods and publish the same events (``execution/events.py``), so
the code above this line never learns which one it is talking to. Orders and results reuse the shared
domain models (``shared/models.py``).

Orders are asynchronous, as on a real exchange: ``place_order`` returns an acknowledgement
(``NEW``, or ``REJECTED``, whose reason is published as an ``OrderFailedEvent``), and fills arrive later as
``OrderFilledEvent`` / ``PositionClosedEvent`` on the event bus.
"""

from __future__ import annotations

from typing import Protocol

from shared.models import Execution, Order, Portfolio, Position

# Exit reasons carried by PositionClosedEvent / the signal outcome rows.
TARGET = "TARGET"
STOP = "STOP"
EXPIRED = "EXPIRED"
LIQUIDATED = "LIQUIDATED"
MANUAL = "MANUAL"
KILL_SWITCH = "KILL_SWITCH"

# Execution.status values.
NEW = "NEW"
PARTIALLY_FILLED = "PARTIALLY_FILLED"
FILLED = "FILLED"
REJECTED = "REJECTED"
CANCELED = "CANCELED"


class Exchange(Protocol):
    async def place_order(self, order: Order) -> Execution:
        """Submit a market order with optional protective stop/target. Idempotent on ``order.order_id``."""
        ...

    async def close_position(self, symbol: str, order_id: str, reason: str = MANUAL) -> Execution:
        """Market-close the whole position in ``symbol``."""
        ...

    async def flatten_all(self, reason: str = KILL_SWITCH) -> int:
        """Kill switch: cancel pending orders and close every position now. Returns positions closed."""
        ...

    async def get_portfolio(self) -> Portfolio: ...

    async def get_position(self, symbol: str) -> Position | None: ...
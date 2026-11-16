"""Events the execution side publishes (docs/ARCHITECTURE.md §5.7). The paper exchange and the future
live exchange publish exactly these, so everything downstream (portfolio, analytics, the paper service)
is written once."""

from __future__ import annotations

from decimal import Decimal

from core.events import Event
from shared.models import Direction


class OrderPlacedEvent(Event):
    order_id: str
    symbol: str
    direction: Direction
    quantity: Decimal
    reduce_only: bool = False


class OrderFilledEvent(Event):
    """One fill (an order can fill in several pieces)."""

    order_id: str
    symbol: str
    direction: Direction           # of the position, not the trade side
    quantity: Decimal              # this fill
    price: Decimal
    fee: Decimal
    cumulative_quantity: Decimal
    order_quantity: Decimal
    reduce_only: bool = False

    @property
    def partial(self) -> bool:
        return self.cumulative_quantity < self.order_quantity


class OrderFailedEvent(Event):
    order_id: str
    symbol: str
    reason: str


class PositionClosedEvent(Event):
    symbol: str
    direction: Direction
    quantity: Decimal
    entry_price: Decimal
    exit_price: Decimal
    opened_at_ms: int
    gross_pnl: Decimal
    fees: Decimal
    funding: Decimal
    net_pnl: Decimal
    reason: str                    # TARGET, STOP, EXPIRED, LIQUIDATED, MANUAL, KILL_SWITCH
    tag: str = ""                  # the entry order's tag (the signal id for the paper service)
    stop_loss: Decimal | None = None
    take_profit: Decimal | None = None
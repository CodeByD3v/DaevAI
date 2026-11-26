"""
The strategy contract used by the backtester (Phase 3), paper trading (Phase 4)
and, later, the AI-driven strategies (Phase 7).

A strategy is **stateful and bar-driven**: the engine feeds it one closed bar at
a time, per symbol, in time order, and the strategy may answer with a
:class:`TradeIntent`. Because a strategy only ever receives bars that have
already closed, it cannot look ahead; the engine fills the intent at the NEXT
bar's open, never at the bar that produced it.

Every intent must carry a stop loss (``stop_loss`` is required by the type). A
take profit and a maximum holding time are optional but recommended: a
position with neither a target nor an expiry stays open until the stop or the
end of the data.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from shared.models import Direction


@dataclass(frozen=True, slots=True)
class Bar:
    """One CLOSED candle. Floats on purpose: the engine replays millions of bars."""

    open_time_ms: int
    open: float
    high: float
    low: float
    close: float
    volume: float
    # Aggressive-buyer volume (base asset); None = unknown. Sell volume = volume - taker_buy_volume.
    taker_buy_volume: float | None = None


@dataclass(frozen=True, slots=True)
class TradeIntent:
    """A request to open a position at the next bar's open."""

    direction: Direction
    stop_loss: float                  # absolute price; must be on the losing side of the entry
    take_profit: float | None = None  # absolute price; must be on the winning side
    max_bars: int | None = None       # close at the close of the Nth bar held (expiry)
    confidence: float = 1.0           # used only to rank intents when slots or margin run out
    rationale: str = ""


class BarContinuityError(ValueError):
    """Raised when verified strategy input contains a duplicate or time gap."""


def validate_contiguous_bars(bars: Sequence[Bar], bar_ms: int, *, symbol: str = "") -> None:
    """Require strictly adjacent, ordered opens before research consumes a series."""
    if bar_ms <= 0:
        raise ValueError("bar_ms must be positive")
    previous: int | None = None
    for bar in bars:
        if previous is not None and bar.open_time_ms - previous != bar_ms:
            delta = bar.open_time_ms - previous
            who = f" for {symbol}" if symbol else ""
            raise BarContinuityError(
                f"non-contiguous bars{who}: previous open {previous}, next open {bar.open_time_ms}, "
                f"expected {bar_ms}ms step, observed {delta}ms"
            )
        previous = bar.open_time_ms


class Strategy(Protocol):
    """Implement this to plug a strategy into the backtester."""

    name: str

    def on_bar(self, symbol: str, bar: Bar) -> TradeIntent | None:
        """Called once per closed bar, in time order for each symbol."""
        ...

"""Market-service domain events.

Every event published by the Market Service extends the base
:class:`core.events.Event` and is therefore frozen / immutable.
"""
from __future__ import annotations

from decimal import Decimal

from pydantic import Field

from core.events import Event


# ── Tick / Trade ─────────────────────────────────────────────────────────────

class MarketTickEvent(Event):
    """A single aggTrade received from the Binance WebSocket."""

    symbol: str
    price: Decimal
    quantity: Decimal
    is_buyer_maker: bool
    trade_id: int


# ── Candle ───────────────────────────────────────────────────────────────────

class CandleClosedEvent(Event):
    """Emitted when a kline bar closes (``closed == True``)."""

    symbol: str
    timeframe: str
    open_time_ms: int
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal
    quote_volume: Decimal
    trade_count: int


class CandleUpdateEvent(Event):
    """Emitted for live / forming candles that have **not** closed yet.

    Carries the same fields as :class:`CandleClosedEvent` so that
    real-time UI consumers can render partial bars.
    """

    symbol: str
    timeframe: str
    open_time_ms: int
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal
    quote_volume: Decimal
    trade_count: int


# ── Funding & OI ─────────────────────────────────────────────────────────────

class FundingRateEvent(Event):
    """Funding-rate snapshot obtained via REST polling."""

    symbol: str
    funding_rate: Decimal
    funding_time_ms: int
    next_funding_time_ms: int


class OpenInterestEvent(Event):
    """Open-interest snapshot obtained via REST polling."""

    symbol: str
    open_interest: Decimal
    open_interest_value: Decimal  # notional value in USDT


# ── Order Book ───────────────────────────────────────────────────────────────

class OrderBookUpdateEvent(Event):
    """Depth snapshot or incremental update."""

    symbol: str
    bids: tuple[tuple[Decimal, Decimal], ...]  # (price, qty) pairs
    asks: tuple[tuple[Decimal, Decimal], ...]  # (price, qty) pairs
    last_update_id: int

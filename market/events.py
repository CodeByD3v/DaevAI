"""Market-service domain events.

Every event published by the Market Service extends the base
:class:`core.events.Event` and is therefore frozen / immutable.
"""
from __future__ import annotations

from decimal import Decimal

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


# ── Mark Price ───────────────────────────────────────────────────────────────

class MarkPriceUpdateEvent(Event):
    """Mark-price snapshot -- the price Binance actually uses for margin
    ratio, unrealized PnL, and liquidation decisions. Deliberately
    distinct from MarketTickEvent/CandleClosedEvent, both of which carry
    Last (traded) Price -- the two are NOT interchangeable. See
    docs/DESIGN.md §9 and docs/ARCHITECTURE.md §7 for why both are
    stored, and market/market_service.py's module docstring for where
    this is sourced from (REST poll today; the live WebSocket array
    stream is tracked as a follow-up, not yet wired -- see that
    docstring for the reasoning).

    ``index_price`` is the underlying spot index Mark Price is derived
    from; ``estimated_settle_price`` only applies to delivery/quarterly
    contracts and is typically equal to mark_price for USDT-M perpetuals
    (the vast majority of what this project trades) -- carried through
    anyway since Binance's own payload always includes it, at zero
    extra cost.
    """

    symbol: str
    mark_price: Decimal
    index_price: Decimal
    estimated_settle_price: Decimal


class MarkPriceKlineEvent(Event):
    """One historical Mark Price OHLC bar from ``/fapi/v1/markPriceKlines``.
    Used only as a typed carrier by tools/backfill_history.py (same
    pattern as backfilled candles reusing CandleClosedEvent) -- never
    published on the live bus. No volume fields: mark price is an
    index-derived value, not a traded instrument."""

    symbol: str
    timeframe: str
    open_time_ms: int
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal


# ── Order Book ───────────────────────────────────────────────────────────────

class OrderBookUpdateEvent(Event):
    """Depth snapshot or incremental update."""

    symbol: str
    bids: tuple[tuple[Decimal, Decimal], ...]  # (price, qty) pairs
    asks: tuple[tuple[Decimal, Decimal], ...]  # (price, qty) pairs
    last_update_id: int
"""Market-service domain events.

Every event published by the Market Service extends the base
:class:`core.events.Event` and is therefore frozen / immutable.
"""
from __future__ import annotations

from decimal import Decimal
from enum import StrEnum

from core.events import Event
from shared.models import Symbol

# ── Tick / Trade ─────────────────────────────────────────────────────────────

class MarketTickEvent(Event):
    """A single aggTrade received from the Binance WebSocket."""

    symbol: str
    price: Decimal
    quantity: Decimal
    is_buyer_maker: bool
    trade_id: int


# ── Candle ───────────────────────────────────────────────────────────────────

class CandleQuality(StrEnum):
    """How much evidence supports the candle's OHLCV window."""

    COMPLETE = "COMPLETE"
    INCOMPLETE = "INCOMPLETE"
    UNKNOWN = "UNKNOWN"


class CandleProvenance(StrEnum):
    """Where a candle came from; recovered observations stay identifiable."""

    UNKNOWN = "UNKNOWN"
    WEBSOCKET = "WEBSOCKET"
    AGGREGATED = "AGGREGATED"
    REST_BACKFILL = "REST_BACKFILL"
    RECOVERED = "RECOVERED"


# A stored COMPLETE candle can be replaced only by an equally or more
# authoritative observation. Same-quality/same-source conflicts use
# first-writer-wins unless an operator explicitly requests repair.
CANDLE_QUALITY_PRECEDENCE = {
    CandleQuality.UNKNOWN.value: 0,
    CandleQuality.INCOMPLETE.value: 1,
    CandleQuality.COMPLETE.value: 2,
}
CANDLE_PROVENANCE_PRECEDENCE = {
    CandleProvenance.UNKNOWN.value: 0,
    CandleProvenance.AGGREGATED.value: 1,
    CandleProvenance.WEBSOCKET.value: 2,
    CandleProvenance.REST_BACKFILL.value: 3,
    CandleProvenance.RECOVERED.value: 3,
}

class CandleClosedEvent(Event):
    """Emitted for a closed venue kline or an aggregated timeframe bar.

    Missing quality metadata is UNKNOWN. Only COMPLETE bars are eligible
    for new paper decisions or verified historical warmup.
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
    # Taker-buy (aggressive buyer) volume: base and quote. ``None`` means
    # unknown (an older row, or a bar built from a partly unknown set of
    # 1m candles) -- never 0, because 0 would claim "no buying happened".
    # Sell-side volume = volume - taker_buy_volume.
    taker_buy_volume: Decimal | None = None
    taker_buy_quote_volume: Decimal | None = None
    quality: CandleQuality = CandleQuality.UNKNOWN
    expected_count: int | None = None
    received_count: int | None = None
    provenance: CandleProvenance = CandleProvenance.UNKNOWN
    recovered: bool = False

    @property
    def complete(self) -> bool:
        """Compatibility convenience; absent metadata never implies true."""
        return self.quality is CandleQuality.COMPLETE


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
    taker_buy_volume: Decimal | None = None
    taker_buy_quote_volume: Decimal | None = None


# ── Funding & OI ─────────────────────────────────────────────────────────────

class FundingRateEvent(Event):
    """Funding-rate snapshot obtained via REST polling.

    ``funding_time_ms`` identifies the funding period (its upcoming
    settlement time, ``nextFundingTime``); ``funding_rate`` is the last
    settled rate. See storage/repository.py::upsert_funding_rates."""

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


class LiquidationEvent(Event):
    """A forced-liquidation order from Binance's ``!forceOrder@arr``
    stream. NOTE this stream is a snapshot feed: Binance pushes only the
    latest liquidation per symbol within each 1000 ms window, so counts
    taken from it understate heavy cascades (a lower bound).

    ``timestamp_ms`` is the stream's event time; ``trade_time_ms`` is the
    order's own trade time (the stored key). ``price`` is the order's
    bankruptcy price, ``avg_price`` the average fill price.
    """

    symbol: str
    side: str  # BUY = a short was liquidated, SELL = a long was liquidated
    order_type: str
    time_in_force: str
    quantity: Decimal
    price: Decimal
    avg_price: Decimal
    status: str
    last_filled_qty: Decimal
    filled_qty: Decimal
    trade_time_ms: int


class StreamGapEvent(Event):
    """A period during which a live stream was disconnected, published
    when the stream is connected again, or at shutdown if it remains
    unresolved. ``started_ms`` is when we noticed the disconnect (a
    silently dead socket may have stopped a few seconds earlier);
    ``ended_ms`` is when the stream reconnected or was shut down.
    """

    stream: str  # e.g. "aggTrade", "kline_1m", "mark_price", "liquidations"
    started_ms: int
    ended_ms: int | None
    reason: str
    connection_id: str = ""
    recoverable: bool = False
    recovery_status: str = "NOT_RECOVERABLE"
    affected_symbols: tuple[str, ...] = ()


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


# ── Symbol universe ──────────────────────────────────────────────────────────

class SymbolsRefreshedEvent(Event):
    """A fresh snapshot of Binance's whole symbol list (exchangeInfo),
    published after every successful registry refresh. Persisted to the
    ``symbols`` table so every collected row can later be labeled with its
    quote asset / contract type / listing date, and so delisted symbols
    stay identifiable (a symbol that stops appearing here has a frozen
    ``last_seen_ms`` in the table)."""

    symbols: tuple[Symbol, ...]


class SymbolEntryReadinessEvent(Event):
    """Whether paper trading may create a *new* entry for one symbol.

    This is deliberately narrower than overall collector health. A symbol
    stays blocked during startup reconciliation until a post-socket, verified
    live 1m candle has been observed; other symbols can become eligible
    independently. Existing positions are never affected by this event.
    """

    symbol: str
    ready: bool
    reason: str
    recovery_status: str = ""


class CandleHistoryRepairedEvent(Event):
    """A committed historical aggregate repair is available for indicator reload."""

    symbol: str
    timeframe: str

"""
Immutable domain models shared by every service -- the vocabulary
services communicate with instead of raw Binance payloads or dicts.
See docs/ARCHITECTURE.md §3.

All models are frozen (immutable) Pydantic models. Once created, a
Candle or a Signal never changes -- if something needs to change, a
new event/model instance is published, which is what makes event
replay deterministic.
"""

from __future__ import annotations

from decimal import Decimal
from enum import Enum
from typing import Optional

from pydantic import BaseModel, ConfigDict


class _Frozen(BaseModel):
    """Base class: immutable, validated on assignment disabled (frozen implies it)."""
    model_config = ConfigDict(frozen=True)


class Direction(str, Enum):
    LONG = "LONG"
    SHORT = "SHORT"


class Symbol(_Frozen):
    """A single Binance USDT-M Futures trading pair and its contract spec."""
    name: str                      # e.g. "BTCUSDT"
    base_asset: str                # e.g. "BTC"
    quote_asset: str                # e.g. "USDT"
    tick_size: Decimal
    lot_size: Decimal
    max_leverage: int
    is_active: bool = True


class Candle(_Frozen):
    """One OHLCV bar for a symbol/timeframe."""
    symbol: str
    timeframe: str                  # e.g. "1m", "5m", "1h"
    open_time_ms: int
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal
    closed: bool                    # False if this is a live/forming candle


class OrderBookLevel(_Frozen):
    price: Decimal
    quantity: Decimal


class OrderBook(_Frozen):
    symbol: str
    timestamp_ms: int
    bids: tuple[OrderBookLevel, ...]
    asks: tuple[OrderBookLevel, ...]


class Trade(_Frozen):
    """A single executed trade tick on the exchange (not our own order)."""
    symbol: str
    price: Decimal
    quantity: Decimal
    timestamp_ms: int
    is_buyer_maker: bool


class FeatureVector(_Frozen):
    """Computed features for one symbol at one point in time."""
    symbol: str
    timeframe: str
    timestamp_ms: int
    features: dict[str, float]      # e.g. {"trend_score": 0.82, "funding_rate": 0.0012}


class Prediction(_Frozen):
    """Output of the AI Service for a single symbol."""
    symbol: str
    timestamp_ms: int
    direction: Direction
    confidence: float               # 0.0 - 1.0
    model_name: str
    model_version: str


class Signal(_Frozen):
    """A candidate trade produced by the Strategy Service, pre-risk-check."""
    symbol: str
    timestamp_ms: int
    direction: Direction
    confidence: float
    strategy_name: str
    rationale: str


class RiskDecision(_Frozen):
    """Output of the Risk Service for a given Signal."""
    symbol: str
    approved: bool
    reason: str
    position_size_pct: Optional[Decimal] = None
    leverage: Optional[int] = None
    stop_loss: Optional[Decimal] = None
    take_profit: Optional[Decimal] = None


class Order(_Frozen):
    """An order we intend to place or have placed."""
    order_id: str                   # our idempotency key, not exchange order id
    symbol: str
    direction: Direction
    quantity: Decimal
    order_type: str                 # "MARKET", "LIMIT", ...
    leverage: int
    stop_loss: Optional[Decimal] = None
    take_profit: Optional[Decimal] = None


class Execution(_Frozen):
    """Result of an order being processed by the exchange."""
    order_id: str
    exchange_order_id: str
    symbol: str
    status: str                     # "FILLED", "PARTIALLY_FILLED", "REJECTED", ...
    filled_quantity: Decimal
    avg_fill_price: Optional[Decimal] = None
    timestamp_ms: int


class Position(_Frozen):
    symbol: str
    direction: Direction
    quantity: Decimal
    entry_price: Decimal
    leverage: int
    unrealized_pnl: Decimal
    opened_at_ms: int


class Portfolio(_Frozen):
    """Snapshot of account-wide state."""
    timestamp_ms: int
    balance: Decimal
    equity: Decimal
    margin_used: Decimal
    open_positions: tuple[Position, ...]

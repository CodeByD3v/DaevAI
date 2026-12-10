"""Unit tests for market/events.py — Phase 1 event model validation."""

from __future__ import annotations

from decimal import Decimal

import pytest
from pydantic import ValidationError

from market.events import (
    CandleClosedEvent,
    CandleUpdateEvent,
    FundingRateEvent,
    MarketTickEvent,
    OpenInterestEvent,
    OrderBookUpdateEvent,
)

# ── MarketTickEvent ──────────────────────────────────────────────────────────


def test_market_tick_event_creation() -> None:
    """All fields are stored with the correct values and types."""
    event = MarketTickEvent(
        symbol="BTCUSDT",
        price=Decimal("50000.50"),
        quantity=Decimal("0.100"),
        is_buyer_maker=True,
        trade_id=5933014,
        timestamp_ms=123456789,
    )
    assert event.symbol == "BTCUSDT"
    assert event.price == Decimal("50000.50")
    assert event.quantity == Decimal("0.100")
    assert event.is_buyer_maker is True
    assert event.trade_id == 5933014
    assert event.timestamp_ms == 123456789


def test_market_tick_event_is_frozen() -> None:
    """Events are frozen (immutable); mutating a field must raise."""
    event = MarketTickEvent(
        symbol="BTCUSDT",
        price=Decimal("50000.50"),
        quantity=Decimal("0.100"),
        is_buyer_maker=True,
        trade_id=1,
        timestamp_ms=1,
    )
    with pytest.raises(ValidationError):
        event.price = Decimal(99999)  # type: ignore[misc]


def test_market_tick_event_has_event_id_and_correlation_id() -> None:
    """event_id and correlation_id are auto-generated UUIDs."""
    event = MarketTickEvent(
        symbol="ETHUSDT",
        price=Decimal(3000),
        quantity=Decimal(1),
        is_buyer_maker=False,
        trade_id=42,
        timestamp_ms=100,
    )
    assert event.event_id  # non-empty string
    assert event.correlation_id
    # Basic UUID4 format check: 36 chars with hyphens
    assert len(event.event_id) == 36
    assert len(event.correlation_id) == 36


# ── CandleClosedEvent ───────────────────────────────────────────────────────


def _candle_kwargs() -> dict:
    """Shared kwargs for candle event tests."""
    return {
        "symbol": "BTCUSDT",
        "timeframe": "1m",
        "open_time_ms": 123400000,
        "open": Decimal("50000.00"),
        "high": Decimal("50200.00"),
        "low": Decimal("49900.00"),
        "close": Decimal("50100.00"),
        "volume": Decimal("1000.50"),
        "quote_volume": Decimal("50050000.00"),
        "trade_count": 150,
        "timestamp_ms": 123456789,
    }


def test_candle_closed_event_creation() -> None:
    """CandleClosedEvent stores all OHLCV fields correctly."""
    event = CandleClosedEvent(**_candle_kwargs())
    assert event.symbol == "BTCUSDT"
    assert event.timeframe == "1m"
    assert event.open_time_ms == 123400000
    assert event.open == Decimal("50000.00")
    assert event.high == Decimal("50200.00")
    assert event.low == Decimal("49900.00")
    assert event.close == Decimal("50100.00")
    assert event.volume == Decimal("1000.50")
    assert event.quote_volume == Decimal("50050000.00")
    assert event.trade_count == 150
    assert event.timestamp_ms == 123456789


# ── CandleUpdateEvent ───────────────────────────────────────────────────────


def test_candle_update_event_creation() -> None:
    """CandleUpdateEvent has the same schema as CandleClosedEvent."""
    event = CandleUpdateEvent(**_candle_kwargs())
    assert event.symbol == "BTCUSDT"
    assert event.timeframe == "1m"
    assert event.close == Decimal("50100.00")
    assert event.volume == Decimal("1000.50")
    assert event.trade_count == 150


# ── FundingRateEvent ─────────────────────────────────────────────────────────


def test_funding_rate_event_creation() -> None:
    """FundingRateEvent stores rate and timing fields."""
    event = FundingRateEvent(
        symbol="BTCUSDT",
        funding_rate=Decimal("0.0001"),
        funding_time_ms=1_700_000_000_000,
        next_funding_time_ms=1_700_028_800_000,
        timestamp_ms=1_700_000_000_000,
    )
    assert event.symbol == "BTCUSDT"
    assert event.funding_rate == Decimal("0.0001")
    assert event.funding_time_ms == 1_700_000_000_000
    assert event.next_funding_time_ms == 1_700_028_800_000


# ── OpenInterestEvent ────────────────────────────────────────────────────────


def test_open_interest_event_creation() -> None:
    """OpenInterestEvent stores OI and notional value."""
    event = OpenInterestEvent(
        symbol="ETHUSDT",
        open_interest=Decimal("123456.789"),
        open_interest_value=Decimal("370370367.00"),
        timestamp_ms=999,
    )
    assert event.symbol == "ETHUSDT"
    assert event.open_interest == Decimal("123456.789")
    assert event.open_interest_value == Decimal("370370367.00")


# ── OrderBookUpdateEvent ────────────────────────────────────────────────────


def test_order_book_update_event_creation() -> None:
    """OrderBookUpdateEvent stores bids/asks as nested tuples."""
    bids = (
        (Decimal(50000), Decimal("1.5")),
        (Decimal(49999), Decimal("2.0")),
    )
    asks = (
        (Decimal(50001), Decimal("0.8")),
        (Decimal(50002), Decimal("1.2")),
    )
    event = OrderBookUpdateEvent(
        symbol="BTCUSDT",
        bids=bids,
        asks=asks,
        last_update_id=42,
        timestamp_ms=500,
    )
    assert event.symbol == "BTCUSDT"
    assert len(event.bids) == 2
    assert event.bids[0] == (Decimal(50000), Decimal("1.5"))
    assert len(event.asks) == 2
    assert event.asks[1] == (Decimal(50002), Decimal("1.2"))
    assert event.last_update_id == 42


# ── Cross-event checks ──────────────────────────────────────────────────────


def test_events_have_unique_event_ids() -> None:
    """Two independently created events must have distinct event_ids."""
    e1 = MarketTickEvent(
        symbol="BTCUSDT",
        price=Decimal(1),
        quantity=Decimal(1),
        is_buyer_maker=False,
        trade_id=1,
        timestamp_ms=1,
    )
    e2 = MarketTickEvent(
        symbol="BTCUSDT",
        price=Decimal(1),
        quantity=Decimal(1),
        is_buyer_maker=False,
        trade_id=2,
        timestamp_ms=2,
    )
    assert e1.event_id != e2.event_id

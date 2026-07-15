"""Unit tests for market/websocket.py — Phase 1 WebSocket parsing & manager."""

from __future__ import annotations

from decimal import Decimal

import pytest
import pytest_asyncio

from core.events import EventBus
from market.events import CandleClosedEvent, CandleUpdateEvent, MarketTickEvent
from market.websocket import WebSocketManager, _ConnectionGroup


# ── Mock EventBus ────────────────────────────────────────────────────────────


class MockEventBus:
    """Spy that records every published event for assertion."""

    def __init__(self) -> None:
        self.events: list = []

    async def publish(self, event) -> None:  # noqa: ANN001
        self.events.append(event)


# ── Fixtures ─────────────────────────────────────────────────────────────────


@pytest.fixture()
def mock_bus() -> MockEventBus:
    return MockEventBus()


@pytest.fixture()
def real_bus() -> EventBus:
    return EventBus()


@pytest.fixture()
def manager(real_bus: EventBus) -> WebSocketManager:
    return WebSocketManager(event_bus=real_bus, testnet=True)


@pytest.fixture()
def group(mock_bus: MockEventBus) -> _ConnectionGroup:
    return _ConnectionGroup(
        group_id=0,
        base_url="wss://test",
        streams=[],
        event_bus=mock_bus,  # type: ignore[arg-type]
    )


# ── Binance payload helpers ──────────────────────────────────────────────────


def _agg_trade_payload() -> dict:
    return {
        "e": "aggTrade",
        "E": 123456789,
        "s": "BTCUSDT",
        "a": 5933014,
        "p": "50000.50",
        "q": "0.100",
        "f": 100,
        "l": 105,
        "T": 123456785,
        "m": True,
    }


def _kline_payload(*, closed: bool = False) -> dict:
    return {
        "e": "kline",
        "E": 123456789,
        "s": "BTCUSDT",
        "k": {
            "t": 123400000,
            "T": 123459999,
            "s": "BTCUSDT",
            "i": "1m",
            "o": "50000.00",
            "c": "50100.00",
            "h": "50200.00",
            "l": "49900.00",
            "v": "1000.50",
            "q": "50050000.00",
            "n": 150,
            "x": closed,
        },
    }


# ── WebSocketManager tests ──────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_subscribe_registers_streams(manager: WebSocketManager) -> None:
    """Subscribing symbols+streams adds them to the pending set."""
    await manager.subscribe(["BTCUSDT", "ETHUSDT"], ["aggTrade", "kline_1m"])
    # 2 symbols × 2 streams = 4 unique pending streams
    assert len(manager._pending_streams) == 4


@pytest.mark.asyncio
async def test_subscribe_deduplicates(manager: WebSocketManager) -> None:
    """Subscribing the same symbol twice does not double-count."""
    await manager.subscribe(["BTCUSDT"], ["aggTrade"])
    await manager.subscribe(["BTCUSDT"], ["aggTrade"])
    assert len(manager._pending_streams) == 1


def test_build_url_includes_mandatory_market_path(group: _ConnectionGroup) -> None:
    """Regression test: Binance decommissioned the old unrouted
    `/stream?streams=...` format on 2026-04-23 -- aggTrade and kline
    streams (the only ones this manager subscribes to) require the
    `/market` routed path, or the connection silently receives nothing.
    See market/websocket.py's module docstring."""
    group._streams = ["btcusdt@aggTrade", "btcusdt@kline_1m"]
    url = group._build_url()
    assert url == "wss://test/market/stream?streams=btcusdt@aggTrade/btcusdt@kline_1m"
    assert "/market/stream" in url


def test_testnet_base_url_uses_correct_domain() -> None:
    """Regression test: the testnet base URL previously had a typo
    (`stream.binancefuture.com` instead of `fstream.binancefuture.com`)
    that would have made every testnet connection fail outright."""
    from market.websocket import _BASE_URL_MAINNET, _BASE_URL_TESTNET

    assert _BASE_URL_TESTNET == "wss://fstream.binancefuture.com"
    assert _BASE_URL_MAINNET == "wss://fstream.binance.com"
    # Both must use the "fstream" subdomain -- "stream." without the
    # leading "f" is the exact typo this test guards against.
    assert "fstream" in _BASE_URL_TESTNET
    assert "fstream" in _BASE_URL_MAINNET


@pytest.mark.asyncio
async def test_connection_details_before_start(manager: WebSocketManager) -> None:
    """connection_details() returns 0 groups before start() is called."""
    h = await manager.connection_details()
    assert isinstance(h, dict)
    assert h["total_groups"] == 0
    assert h["connected_groups"] == 0
    assert h["status"] == "healthy"  # not running, no groups → healthy


@pytest.mark.asyncio
async def test_health_returns_health_status_before_start(manager: WebSocketManager) -> None:
    """health() must satisfy the Service lifecycle protocol -- HealthStatus,
    not the rich diagnostic dict -- so it composes with core.lifecycle.Runtime
    and MarketService's aggregation the same way every other component does."""
    from core.health import HealthStatus

    h = await manager.health()
    assert isinstance(h, HealthStatus)
    assert h.name == "websocket_manager"
    assert h.healthy is True  # no groups yet, not running -> healthy per connection_details()


# ── _ConnectionGroup parsing tests ───────────────────────────────────────────


@pytest.mark.asyncio
async def test_parse_agg_trade_publishes_market_tick_event(
    group: _ConnectionGroup,
    mock_bus: MockEventBus,
) -> None:
    """_parse_agg_trade converts a valid aggTrade dict into a MarketTickEvent."""
    await group._parse_agg_trade(_agg_trade_payload())

    assert len(mock_bus.events) == 1
    event = mock_bus.events[0]
    assert isinstance(event, MarketTickEvent)
    assert event.symbol == "BTCUSDT"
    assert event.price == Decimal("50000.50")
    assert event.quantity == Decimal("0.100")
    assert event.is_buyer_maker is True
    assert event.trade_id == 5933014
    assert event.timestamp_ms == 123456785


@pytest.mark.asyncio
async def test_parse_kline_open_publishes_candle_update_event(
    group: _ConnectionGroup,
    mock_bus: MockEventBus,
) -> None:
    """A kline with x=false produces a CandleUpdateEvent."""
    data = _kline_payload(closed=False)
    await group._parse_kline(data, stream_name="btcusdt@kline_1m")

    assert len(mock_bus.events) == 1
    event = mock_bus.events[0]
    assert isinstance(event, CandleUpdateEvent)
    assert event.symbol == "BTCUSDT"
    assert event.timeframe == "1m"
    assert event.open == Decimal("50000.00")
    assert event.close == Decimal("50100.00")
    assert event.high == Decimal("50200.00")
    assert event.low == Decimal("49900.00")
    assert event.volume == Decimal("1000.50")
    assert event.quote_volume == Decimal("50050000.00")
    assert event.trade_count == 150


@pytest.mark.asyncio
async def test_parse_kline_closed_publishes_candle_closed_event(
    group: _ConnectionGroup,
    mock_bus: MockEventBus,
) -> None:
    """A kline with x=true produces a CandleClosedEvent."""
    data = _kline_payload(closed=True)
    await group._parse_kline(data, stream_name="btcusdt@kline_1m")

    assert len(mock_bus.events) == 1
    event = mock_bus.events[0]
    assert isinstance(event, CandleClosedEvent)
    assert event.symbol == "BTCUSDT"
    assert event.close == Decimal("50100.00")


@pytest.mark.asyncio
async def test_parse_agg_trade_bad_data_does_not_crash(
    group: _ConnectionGroup,
    mock_bus: MockEventBus,
) -> None:
    """Malformed aggTrade payload is silently skipped, no event published."""
    bad_payloads = [
        {},
        {"s": "BTCUSDT"},  # missing price/qty/etc.
        {"s": "BTCUSDT", "p": "not_a_number", "q": "1", "m": True, "a": 1, "T": 1},
    ]
    for bad in bad_payloads:
        await group._parse_agg_trade(bad)

    assert len(mock_bus.events) == 0


@pytest.mark.asyncio
async def test_parse_kline_bad_data_does_not_crash(
    group: _ConnectionGroup,
    mock_bus: MockEventBus,
) -> None:
    """Malformed kline payload is silently skipped, no event published."""
    bad_payloads = [
        {},
        {"s": "BTCUSDT"},  # no "k" key
        {"s": "BTCUSDT", "E": 1, "k": {}},  # "k" present but missing fields
    ]
    for bad in bad_payloads:
        await group._parse_kline(bad, stream_name="btcusdt@kline_1m")

    assert len(mock_bus.events) == 0
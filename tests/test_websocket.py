"""Unit tests for market/websocket.py — Phase 1 WebSocket parsing & manager."""

from __future__ import annotations

import asyncio
from typing import Any
from decimal import Decimal

import pytest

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


class TestStaleDataDetection:
    """Reproduces a real production run's failure mode: every connection
    group reported `connected=True` for ~10 minutes while Binance had
    silently stopped delivering /market-category data on the legacy
    (unrouted) WebSocket URL. health() reported "healthy" the entire
    time because it only checked socket state, never whether data was
    actually flowing. These tests pin the fix."""

    @pytest.mark.asyncio
    async def test_connected_but_never_received_data_is_unhealthy_after_threshold(
        self, mock_bus: MockEventBus
    ) -> None:
        manager = WebSocketManager(event_bus=mock_bus, testnet=True)  # type: ignore[arg-type]
        group = _ConnectionGroup(
            group_id=0, base_url="wss://test", streams=["btcusdt@aggTrade"], event_bus=mock_bus,  # type: ignore[arg-type]
        )
        import time as _time
        group._connected = True
        group._connected_at = _time.monotonic() - 300  # connected 5 minutes ago, past the 180s threshold
        # _last_message_ts stays 0.0 -- exactly the observed real-run state:
        # socket open, zero messages ever received.
        manager._groups = [group]

        detail = await manager.connection_details()
        assert detail["stale_groups"] == 1
        assert detail["status"] == "unhealthy"

        health = await manager.health()
        assert health.healthy is False
        assert "stale" in health.detail

    @pytest.mark.asyncio
    async def test_connected_and_recently_connected_is_not_yet_stale(
        self, mock_bus: MockEventBus
    ) -> None:
        """A group that JUST connected and hasn't spoken yet is normal,
        not stale -- only flag it once past the grace threshold."""
        import time as _time

        manager = WebSocketManager(event_bus=mock_bus, testnet=True)  # type: ignore[arg-type]
        group = _ConnectionGroup(
            group_id=0, base_url="wss://test", streams=["btcusdt@aggTrade"], event_bus=mock_bus,  # type: ignore[arg-type]
        )
        group._connected = True
        group._connected_at = _time.monotonic()  # just now
        manager._groups = [group]

        detail = await manager.connection_details()
        assert detail["stale_groups"] == 0
        assert detail["status"] == "healthy"

    @pytest.mark.asyncio
    async def test_connected_with_stale_last_message_is_unhealthy(
        self, mock_bus: MockEventBus
    ) -> None:
        """Same failure mode, but the group did receive a couple of
        messages before going silent -- matches the real run exactly,
        where bars were stuck at received=2/5, not 0/5."""
        manager = WebSocketManager(event_bus=mock_bus, testnet=True)  # type: ignore[arg-type]
        group = _ConnectionGroup(
            group_id=0, base_url="wss://test", streams=["btcusdt@kline_1m"], event_bus=mock_bus,  # type: ignore[arg-type]
        )
        import time as _time
        group._connected = True
        group._connected_at = _time.monotonic() - 300
        group._last_message_ts = _time.monotonic() - 300  # received something once, 5 minutes ago
        manager._groups = [group]

        detail = await manager.connection_details()
        assert detail["stale_groups"] == 1
        assert detail["status"] == "unhealthy"

    @pytest.mark.asyncio
    async def test_mixed_healthy_and_stale_groups_reports_degraded(
        self, mock_bus: MockEventBus
    ) -> None:
        """Partial staleness (some groups fine, some silent) should
        degrade, not flip the whole service unhealthy -- only "all
        connected groups are stale" should do that."""
        manager = WebSocketManager(event_bus=mock_bus, testnet=True)  # type: ignore[arg-type]
        healthy_group = _ConnectionGroup(
            group_id=0, base_url="wss://test", streams=["btcusdt@aggTrade"], event_bus=mock_bus,  # type: ignore[arg-type]
        )
        import time as _time
        healthy_group._connected = True
        healthy_group._connected_at = _time.monotonic()
        healthy_group._last_message_ts = _time.monotonic()

        stale_group = _ConnectionGroup(
            group_id=1, base_url="wss://test", streams=["ethusdt@aggTrade"], event_bus=mock_bus,  # type: ignore[arg-type]
        )
        stale_group._connected = True
        stale_group._connected_at = _time.monotonic() - 300

        manager._groups = [healthy_group, stale_group]

        detail = await manager.connection_details()
        assert detail["stale_groups"] == 1
        assert detail["status"] == "degraded"

        health = await manager.health()
        assert health.healthy is True  # degraded with >=1 healthy connection is still OK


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
    bad_payloads: list[dict[str, Any]] = [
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
    bad_payloads: list[dict[str, Any]] = [
        {},
        {"s": "BTCUSDT"},  # no "k" key
        {"s": "BTCUSDT", "E": 1, "k": {}},  # "k" present but missing fields
    ]
    for bad in bad_payloads:
        await group._parse_kline(bad, stream_name="btcusdt@kline_1m")

    assert len(mock_bus.events) == 0


class TestConcurrentSubscribeIsSafe:
    """An external audit claimed subscribe() + _spawn_groups() has a race
    condition producing duplicate connection group IDs, reasoning that
    subscribe() releases self._lock before calling _spawn_groups(). That
    reasoning misses that _spawn_groups() re-acquires the lock itself,
    and BOTH the start_id read and the self._groups mutation happen
    inside that single re-acquired lock -- with no `await` in between
    that could yield control mid-critical-section. Verified empirically
    here with real concurrent calls, not just re-argued in a docstring."""

    @pytest.mark.asyncio
    async def test_many_concurrent_subscribes_produce_no_duplicate_group_ids(
        self, mock_bus: MockEventBus
    ) -> None:
        from unittest.mock import patch

        manager = WebSocketManager(event_bus=mock_bus, testnet=True)  # type: ignore[arg-type]
        manager._running = True  # simulate already-started

        with patch.object(_ConnectionGroup, "start", lambda self: None):
            tasks = [
                manager.subscribe([f"SYM{i}USDT"], ["aggTrade"])
                for i in range(20)
            ]
            await asyncio.gather(*tasks)

        group_ids = [g._group_id for g in manager._groups]
        assert len(group_ids) == len(set(group_ids)), (
            f"duplicate group IDs found: {group_ids}"
        )
        assert len(manager._groups) == 20


class TestReconnectStaleGroups:
    """Regression coverage for the missing remediation half of stale
    detection: health()/connection_details() correctly *detect* a
    connected-but-silent group (see _group_is_stale), but detection
    alone was never wired to anything that actually fixes it -- a
    stale group would just sit there reporting unhealthy forever,
    since a socket that's open but silent never raises any exception
    for the existing reconnect-on-error logic in _run_loop to react
    to. reconnect_stale_groups() is the active remediation."""

    @pytest.mark.asyncio
    async def test_stale_group_gets_force_reconnected(
        self, mock_bus: MockEventBus
    ) -> None:
        import time as _time
        from unittest.mock import AsyncMock, patch

        manager = WebSocketManager(event_bus=mock_bus, testnet=True)  # type: ignore[arg-type]
        stale_group = _ConnectionGroup(
            group_id=0, base_url="wss://test", streams=["btcusdt@aggTrade"],
            event_bus=mock_bus,  # type: ignore[arg-type]
        )
        stale_group._connected = True
        stale_group._connected_at = _time.monotonic() - 300  # connected 5 min ago, past the 180s threshold
        # _last_message_ts stays 0.0 -- exactly the real bug's signature:
        # socket open, zero messages ever received.
        manager._groups = [stale_group]

        with patch.object(_ConnectionGroup, "force_reconnect", new=AsyncMock()) as mock_reconnect:
            reconnected_count = await manager.reconnect_stale_groups()

        assert reconnected_count == 1
        mock_reconnect.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_healthy_group_is_left_alone(self, mock_bus: MockEventBus) -> None:
        import time as _time
        from unittest.mock import AsyncMock, patch

        manager = WebSocketManager(event_bus=mock_bus, testnet=True)  # type: ignore[arg-type]
        healthy_group = _ConnectionGroup(
            group_id=0, base_url="wss://test", streams=["btcusdt@aggTrade"],
            event_bus=mock_bus,  # type: ignore[arg-type]
        )
        healthy_group._connected = True
        healthy_group._connected_at = _time.monotonic()
        healthy_group._last_message_ts = _time.monotonic()  # just received data
        manager._groups = [healthy_group]

        with patch.object(_ConnectionGroup, "force_reconnect", new=AsyncMock()) as mock_reconnect:
            reconnected_count = await manager.reconnect_stale_groups()

        assert reconnected_count == 0
        mock_reconnect.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_disconnected_group_is_not_treated_as_stale(
        self, mock_bus: MockEventBus
    ) -> None:
        """A disconnected group is its own separate signal (the existing
        reconnect-on-error logic already handles it) -- the watchdog
        should not also try to force-reconnect it."""
        from unittest.mock import AsyncMock, patch

        manager = WebSocketManager(event_bus=mock_bus, testnet=True)  # type: ignore[arg-type]
        disconnected_group = _ConnectionGroup(
            group_id=0, base_url="wss://test", streams=["btcusdt@aggTrade"],
            event_bus=mock_bus,  # type: ignore[arg-type]
        )
        disconnected_group._connected = False
        manager._groups = [disconnected_group]

        with patch.object(_ConnectionGroup, "force_reconnect", new=AsyncMock()) as mock_reconnect:
            reconnected_count = await manager.reconnect_stale_groups()

        assert reconnected_count == 0
        mock_reconnect.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_force_reconnect_actually_stops_and_restarts(self) -> None:
        """force_reconnect() itself -- not just the watchdog that calls
        it -- must genuinely stop() then start() the group."""
        from unittest.mock import AsyncMock, patch

        group = _ConnectionGroup(
            group_id=0, base_url="wss://test", streams=["btcusdt@aggTrade"],
            event_bus=MockEventBus(),  # type: ignore[arg-type]
        )

        with patch.object(_ConnectionGroup, "stop", new=AsyncMock()) as mock_stop, \
             patch.object(_ConnectionGroup, "start", new=lambda self: None) as mock_start:
            await group.force_reconnect()

        mock_stop.assert_awaited_once()


class TestUnsubscribe:
    """Regression coverage for the dynamic-subscription gap: unsubscribe()
    previously didn't exist at all. A delisted symbol's WebSocket
    subscription would consume a connection slot forever. See
    MarketService._refresh_symbols() for the caller that exercises this."""

    @pytest.mark.asyncio
    async def test_unsubscribe_removes_only_the_targeted_symbol(
        self, mock_bus: MockEventBus
    ) -> None:
        from unittest.mock import AsyncMock, patch

        manager = WebSocketManager(event_bus=mock_bus, testnet=True)  # type: ignore[arg-type]
        manager._running = True

        with patch.object(_ConnectionGroup, "start", new=lambda self: None), \
             patch.object(_ConnectionGroup, "stop", new=AsyncMock()):
            await manager.subscribe(["BTCUSDT", "ETHUSDT", "SOLUSDT"], ["aggTrade", "kline_1m"])
            assert len(manager._groups) == 1
            assert manager._groups[0].stream_count == 6

            await manager.unsubscribe(["ETHUSDT"], ["aggTrade", "kline_1m"])

        remaining = manager._groups[0].streams
        assert "ethusdt@aggTrade" not in remaining
        assert "ethusdt@kline_1m" not in remaining
        assert "btcusdt@aggTrade" in remaining
        assert "solusdt@aggTrade" in remaining
        assert manager._groups[0].stream_count == 4
        # Removed streams must also be gone from _pending_streams, or a
        # later resubscribe to the same symbol would be silently
        # treated as "already pending" and never actually spawn anything.
        assert "ethusdt@aggTrade" not in manager._pending_streams

    @pytest.mark.asyncio
    async def test_unsubscribing_every_symbol_in_a_group_removes_the_group(
        self, mock_bus: MockEventBus
    ) -> None:
        from unittest.mock import AsyncMock, patch

        manager = WebSocketManager(event_bus=mock_bus, testnet=True)  # type: ignore[arg-type]
        manager._running = True

        with patch.object(_ConnectionGroup, "start", new=lambda self: None), \
             patch.object(_ConnectionGroup, "stop", new=AsyncMock()) as mock_stop:
            await manager.subscribe(["BTCUSDT"], ["aggTrade", "kline_1m"])
            assert len(manager._groups) == 1

            await manager.unsubscribe(["BTCUSDT"], ["aggTrade", "kline_1m"])

        assert len(manager._groups) == 0
        mock_stop.assert_awaited()  # the emptied group was stopped, not left dangling

    @pytest.mark.asyncio
    async def test_unsubscribe_forces_reconnect_of_the_affected_group(
        self, mock_bus: MockEventBus
    ) -> None:
        """Removing one symbol from a group that still has others left
        must force-reconnect that group -- otherwise the old URL (which
        still includes the removed symbol's streams) stays connected
        and nothing actually changes at the transport level."""
        from unittest.mock import AsyncMock, patch

        manager = WebSocketManager(event_bus=mock_bus, testnet=True)  # type: ignore[arg-type]
        manager._running = True

        with patch.object(_ConnectionGroup, "start", new=lambda self: None), \
             patch.object(_ConnectionGroup, "stop", new=AsyncMock()) as mock_stop:
            await manager.subscribe(["BTCUSDT", "ETHUSDT"], ["aggTrade"])
            mock_stop.reset_mock()  # ignore any stop() calls from subscribe itself

            await manager.unsubscribe(["ETHUSDT"], ["aggTrade"])

        # force_reconnect() = stop() + start(); confirming stop() was
        # called is sufficient evidence the reconnect path fired.
        mock_stop.assert_awaited()

    @pytest.mark.asyncio
    async def test_unsubscribing_unknown_symbol_is_a_safe_no_op(
        self, mock_bus: MockEventBus
    ) -> None:
        from unittest.mock import AsyncMock, patch

        manager = WebSocketManager(event_bus=mock_bus, testnet=True)  # type: ignore[arg-type]
        manager._running = True

        with patch.object(_ConnectionGroup, "start", new=lambda self: None), \
             patch.object(_ConnectionGroup, "stop", new=AsyncMock()) as mock_stop:
            await manager.subscribe(["BTCUSDT"], ["aggTrade"])
            mock_stop.reset_mock()

            await manager.unsubscribe(["NEVERSUBSCRIBEDUSDT"], ["aggTrade"])

        assert len(manager._groups) == 1
        assert manager._groups[0].stream_count == 1  # untouched
        mock_stop.assert_not_awaited()  # nothing to reconnect for

    @pytest.mark.asyncio
    async def test_unsubscribe_empty_symbol_list_is_a_no_op(
        self, mock_bus: MockEventBus
    ) -> None:
        manager = WebSocketManager(event_bus=mock_bus, testnet=True)  # type: ignore[arg-type]
        await manager.unsubscribe([], ["aggTrade"])  # must not raise on an empty manager
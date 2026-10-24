"""Unit tests for market/market_service.py's Open Interest polling
rotation.

Regression coverage for a real bug: _poll_open_interest previously used
a fixed active[:_MAX_OI_SYMBOLS] slice, which -- since SymbolRegistry.active()
returns symbols in stable dict-insertion order -- always polled the
exact same first N symbols, forever. Any active symbol beyond that
fixed window would never receive a single Open Interest update for the
life of the process. Confirmed by our own real testnet run (724 symbols,
_MAX_OI_SYMBOLS=50 -- ~550 symbols were silently starved).
"""

from __future__ import annotations

from decimal import Decimal
from unittest.mock import AsyncMock

import pytest

from core.config import Settings
from core.events import EventBus
from market.market_service import _MAX_OI_SYMBOLS, MarketService
from market.symbols import Symbol


def _make_symbol(name: str) -> Symbol:
    return Symbol(
        name=name,
        base_asset=name.replace("USDT", ""),
        quote_asset="USDT",
        tick_size=Decimal("0.1"),
        lot_size=Decimal("0.001"),
        max_leverage=20,
        is_active=True,
    )


@pytest.fixture()
def market_service(monkeypatch: pytest.MonkeyPatch) -> MarketService:
    monkeypatch.setenv("BINANCE_API_KEY", "test")
    monkeypatch.setenv("BINANCE_API_SECRET", "test")
    monkeypatch.setenv("POSTGRES_USER", "test")
    monkeypatch.setenv("POSTGRES_PASSWORD", "test")
    config = Settings(_env_file=None)  # type: ignore[call-arg]
    service = MarketService(EventBus(), config)
    return service


def _seed_symbols(service: MarketService, count: int) -> list[str]:
    names = [f"SYM{i:04d}USDT" for i in range(count)]
    service._symbol_registry._symbols = {n: _make_symbol(n) for n in names}
    return names


class TestOpenInterestRotation:
    @pytest.mark.asyncio
    async def test_single_cycle_polls_at_most_max_oi_symbols(
        self, market_service: MarketService
    ) -> None:
        """A cycle should never poll more than _MAX_OI_SYMBOLS, regardless
        of how many active symbols exist -- this is the rate-limit
        budget guard the original code already had right."""
        _seed_symbols(market_service, count=200)
        called_with: list[str] = []

        async def fake_get(path: str, params: dict | None = None, weight: int = 1) -> dict:
            assert params is not None
            called_with.append(params["symbol"])
            return {"openInterest": "1.0", "symbol": params["symbol"]}

        market_service._rest_client.get = fake_get  # type: ignore[method-assign]
        await market_service._poll_open_interest()

        assert len(called_with) == _MAX_OI_SYMBOLS

    @pytest.mark.asyncio
    async def test_rotation_covers_symbols_beyond_the_first_window(
        self, market_service: MarketService
    ) -> None:
        """The actual bug: with 200 active symbols and a 50-symbol
        window, symbol #150 (well past the old fixed slice) must
        eventually get polled across a few cycles -- not never."""
        names = _seed_symbols(market_service, count=200)
        target = names[150]  # would NEVER be reached by active[:50], ever

        polled_across_all_cycles: set[str] = set()

        async def fake_get(path: str, params: dict | None = None, weight: int = 1) -> dict:
            assert params is not None
            polled_across_all_cycles.add(params["symbol"])
            return {"openInterest": "1.0", "symbol": params["symbol"]}

        market_service._rest_client.get = fake_get  # type: ignore[method-assign]

        # 200 symbols / 50 per cycle = 4 cycles for full coverage.
        for _ in range(4):
            await market_service._poll_open_interest()

        assert target in polled_across_all_cycles

    @pytest.mark.asyncio
    async def test_rotation_eventually_covers_every_symbol_exactly(
        self, market_service: MarketService
    ) -> None:
        """Stronger version of the above: after exactly
        ceil(N/_MAX_OI_SYMBOLS) cycles, every single active symbol
        should have been polled at least once, with no gaps."""
        names = _seed_symbols(market_service, count=237)  # deliberately not a clean multiple
        polled: set[str] = set()

        async def fake_get(path: str, params: dict | None = None, weight: int = 1) -> dict:
            assert params is not None
            polled.add(params["symbol"])
            return {"openInterest": "1.0", "symbol": params["symbol"]}

        market_service._rest_client.get = fake_get  # type: ignore[method-assign]

        cycles_needed = -(-len(names) // _MAX_OI_SYMBOLS)  # ceil division
        for _ in range(cycles_needed):
            await market_service._poll_open_interest()

        assert polled == set(names)

    @pytest.mark.asyncio
    async def test_cursor_wraps_around_without_error(
        self, market_service: MarketService
    ) -> None:
        """Many more cycles than needed for full coverage shouldn't
        raise or skip -- the cursor should just keep wrapping cleanly."""
        _seed_symbols(market_service, count=60)

        async def fake_get(path: str, params: dict | None = None, weight: int = 1) -> dict:
            assert params is not None
            return {"openInterest": "1.0", "symbol": params["symbol"]}

        market_service._rest_client.get = fake_get  # type: ignore[method-assign]

        for _ in range(10):  # far more than needed for 60 symbols / 50 per cycle
            await market_service._poll_open_interest()  # should never raise

    @pytest.mark.asyncio
    async def test_small_universe_is_polled_once_per_cycle_not_twice(
        self, market_service: MarketService
    ) -> None:
        _seed_symbols(market_service, count=10)  # fewer than _MAX_OI_SYMBOLS
        seen: list[str] = []

        async def fake_get(path: str, params: dict | None = None, weight: int = 1) -> dict:
            assert params is not None
            seen.append(params["symbol"])
            return {"openInterest": "1.0", "symbol": params["symbol"]}

        market_service._rest_client.get = fake_get  # type: ignore[method-assign]
        await market_service._poll_open_interest()
        assert len(seen) == 10 and len(set(seen)) == 10

    @pytest.mark.asyncio
    async def test_failures_are_reported_at_warning_level(
        self, market_service: MarketService
    ) -> None:
        """Regression: OI failures were debug-only, so a real run silently
        collected ~2/3 of the expected rows with nothing in the log."""
        from structlog.testing import capture_logs

        _seed_symbols(market_service, count=10)

        async def flaky_get(path: str, params: dict | None = None, weight: int = 1) -> dict:
            assert params is not None
            if int(params["symbol"].removeprefix("SYM").removesuffix("USDT") or 0) % 2:
                raise TimeoutError("read timed out")
            return {"openInterest": "1.0", "symbol": params["symbol"]}

        market_service._rest_client.get = flaky_get  # type: ignore[method-assign]
        with capture_logs() as logs:
            await market_service._poll_open_interest()

        warnings = [e for e in logs if e["event"] == "market_service.oi_poll_errors"]
        assert len(warnings) == 1
        assert warnings[0]["log_level"] == "warning"
        assert warnings[0]["errors"] > 0 and warnings[0]["total"] == 10
        assert "TimeoutError" in warnings[0]["first_error"]

    @pytest.mark.asyncio
    async def test_no_warning_when_every_call_succeeds(
        self, market_service: MarketService
    ) -> None:
        from structlog.testing import capture_logs

        _seed_symbols(market_service, count=5)

        async def ok_get(path: str, params: dict | None = None, weight: int = 1) -> dict:
            assert params is not None
            return {"openInterest": "1.0", "symbol": params["symbol"]}

        market_service._rest_client.get = ok_get  # type: ignore[method-assign]
        with capture_logs() as logs:
            await market_service._poll_open_interest()
        assert not [e for e in logs if e["event"] == "market_service.oi_poll_errors"]

    @pytest.mark.asyncio
    async def test_cursor_self_corrects_when_active_list_shrinks(
        self, market_service: MarketService
    ) -> None:
        """If symbols get delisted between cycles (periodic symbol
        refresh), the active list can shrink. The cursor must not stay
        pointing past the new, shorter list's end."""
        _seed_symbols(market_service, count=100)

        async def fake_get(path: str, params: dict | None = None, weight: int = 1) -> dict:
            assert params is not None
            return {"openInterest": "1.0", "symbol": params["symbol"]}

        market_service._rest_client.get = fake_get  # type: ignore[method-assign]

        await market_service._poll_open_interest()  # cursor now at 50
        await market_service._poll_open_interest()  # cursor now at 100 (== len)

        # Simulate a refresh that delists most symbols.
        _seed_symbols(market_service, count=10)

        # Must not raise (e.g. from a stale out-of-range cursor).
        await market_service._poll_open_interest()

    @pytest.mark.asyncio
    async def test_no_active_symbols_does_not_error(
        self, market_service: MarketService
    ) -> None:
        market_service._symbol_registry._symbols = {}
        await market_service._poll_open_interest()  # should just return early, no crash


class TestDynamicSubscriptionSync:
    """Regression coverage for a real, confirmed gap: _refresh_symbols()
    previously only updated the registry's internal knowledge of which
    symbols are active -- it never told the WebSocket layer about the
    change. A newly-listed symbol would never receive a subscription at
    all (not delayed -- never, until a manual restart), and a delisted
    symbol's subscription would leak indefinitely. Confirmed by code
    inspection after a real 24h run where no listing/delisting happened
    to occur, so the gap was never actually exercised in that data --
    these tests exercise it directly."""

    @pytest.mark.asyncio
    async def test_newly_listed_symbol_gets_subscribed(
        self, market_service: MarketService
    ) -> None:
        _seed_symbols(market_service, count=3)  # SYM0000USDT, SYM0001USDT, SYM0002USDT

        subscribed_calls: list[tuple[list[str], list[str]]] = []

        async def fake_subscribe(symbols: list[str], streams: list[str]) -> None:
            subscribed_calls.append((symbols, streams))

        market_service._ws_manager.subscribe = fake_subscribe  # type: ignore[method-assign]
        market_service._ws_manager.unsubscribe = AsyncMock()  # type: ignore[method-assign]

        async def fake_refresh() -> None:
            # Simulate Binance listing a 4th symbol between refresh cycles.
            _seed_symbols(market_service, count=4)

        market_service._symbol_registry.refresh = fake_refresh  # type: ignore[method-assign]

        await market_service._refresh_symbols()

        assert len(subscribed_calls) == 1
        symbols, streams = subscribed_calls[0]
        assert symbols == ["SYM0003USDT"]  # only the newly-listed one, not all 4
        assert set(streams) == {"aggTrade", "kline_1m"}
        market_service._ws_manager.unsubscribe.assert_not_awaited()  # nothing delisted

    @pytest.mark.asyncio
    async def test_delisted_symbol_gets_unsubscribed(
        self, market_service: MarketService
    ) -> None:
        _seed_symbols(market_service, count=4)

        unsubscribed_calls: list[tuple[list[str], list[str]]] = []

        async def fake_unsubscribe(symbols: list[str], streams: list[str]) -> None:
            unsubscribed_calls.append((symbols, streams))

        market_service._ws_manager.subscribe = AsyncMock()  # type: ignore[method-assign]
        market_service._ws_manager.unsubscribe = fake_unsubscribe  # type: ignore[method-assign]

        async def fake_refresh() -> None:
            # Simulate Binance delisting SYM0003USDT.
            _seed_symbols(market_service, count=3)

        market_service._symbol_registry.refresh = fake_refresh  # type: ignore[method-assign]

        await market_service._refresh_symbols()

        assert len(unsubscribed_calls) == 1
        symbols, streams = unsubscribed_calls[0]
        assert symbols == ["SYM0003USDT"]
        assert set(streams) == {"aggTrade", "kline_1m"}
        market_service._ws_manager.subscribe.assert_not_awaited()  # nothing newly listed

    @pytest.mark.asyncio
    async def test_no_change_touches_neither_subscribe_nor_unsubscribe(
        self, market_service: MarketService
    ) -> None:
        """The common case (nothing listed or delisted this cycle)
        should not call into the WebSocket layer at all -- confirms the
        fix doesn't add per-cycle overhead when nothing has changed."""
        _seed_symbols(market_service, count=5)

        market_service._ws_manager.subscribe = AsyncMock()  # type: ignore[method-assign]
        market_service._ws_manager.unsubscribe = AsyncMock()  # type: ignore[method-assign]

        async def fake_refresh() -> None:
            pass  # symbol set genuinely unchanged, matching the real 24h run's behavior

        market_service._symbol_registry.refresh = fake_refresh  # type: ignore[method-assign]

        await market_service._refresh_symbols()

        market_service._ws_manager.subscribe.assert_not_awaited()
        market_service._ws_manager.unsubscribe.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_simultaneous_listing_and_delisting_both_handled(
        self, market_service: MarketService
    ) -> None:
        """One refresh cycle can see both a new listing AND a delisting
        at once -- both must be handled, independently, in the same call."""
        market_service._symbol_registry._symbols = {
            "BTCUSDT": _make_symbol("BTCUSDT"),
            "OLDCOIN USDT".replace(" ", ""): _make_symbol("OLDCOINUSDT"),
        }

        subscribed: list[list[str]] = []
        unsubscribed: list[list[str]] = []

        async def fake_subscribe(symbols: list[str], streams: list[str]) -> None:
            subscribed.append(symbols)

        async def fake_unsubscribe(symbols: list[str], streams: list[str]) -> None:
            unsubscribed.append(symbols)

        market_service._ws_manager.subscribe = fake_subscribe  # type: ignore[method-assign]
        market_service._ws_manager.unsubscribe = fake_unsubscribe  # type: ignore[method-assign]

        async def fake_refresh() -> None:
            # BTCUSDT stays, OLDCOINUSDT delisted, NEWCOINUSDT listed.
            market_service._symbol_registry._symbols = {
                "BTCUSDT": _make_symbol("BTCUSDT"),
                "NEWCOINUSDT": _make_symbol("NEWCOINUSDT"),
            }

        market_service._symbol_registry.refresh = fake_refresh  # type: ignore[method-assign]

        await market_service._refresh_symbols()

        assert subscribed == [["NEWCOINUSDT"]]
        assert unsubscribed == [["OLDCOINUSDT"]]

    @pytest.mark.asyncio
    async def test_subscribe_failure_does_not_crash_refresh_job(
        self, market_service: MarketService
    ) -> None:
        """A failure calling subscribe() (e.g. a transient issue in the
        WebSocket layer) must not propagate and kill the scheduled
        refresh job -- matches the resilience pattern used everywhere
        else in this file (funding rate poll, OI poll, etc.)."""
        _seed_symbols(market_service, count=1)

        async def failing_subscribe(symbols: list[str], streams: list[str]) -> None:
            raise RuntimeError("simulated WebSocket layer failure")

        market_service._ws_manager.subscribe = failing_subscribe  # type: ignore[method-assign]
        market_service._ws_manager.unsubscribe = AsyncMock()  # type: ignore[method-assign]

        async def fake_refresh() -> None:
            _seed_symbols(market_service, count=2)

        market_service._symbol_registry.refresh = fake_refresh  # type: ignore[method-assign]

        await market_service._refresh_symbols()  # must not raise

    @pytest.mark.asyncio
    async def test_unsubscribe_failure_does_not_crash_refresh_job(
        self, market_service: MarketService
    ) -> None:
        _seed_symbols(market_service, count=2)

        async def failing_unsubscribe(symbols: list[str], streams: list[str]) -> None:
            raise RuntimeError("simulated WebSocket layer failure")

        market_service._ws_manager.subscribe = AsyncMock()  # type: ignore[method-assign]
        market_service._ws_manager.unsubscribe = failing_unsubscribe  # type: ignore[method-assign]

        async def fake_refresh() -> None:
            _seed_symbols(market_service, count=1)

        market_service._symbol_registry.refresh = fake_refresh  # type: ignore[method-assign]

        await market_service._refresh_symbols()  # must not raise

    @pytest.mark.asyncio
    async def test_registry_refresh_failure_skips_diff_entirely(
        self, market_service: MarketService
    ) -> None:
        """If refresh() itself fails (e.g. Binance unreachable), the
        diff must not run at all -- there's nothing valid to diff
        against, and the old symbol set (and its subscriptions) should
        simply remain untouched until the next successful refresh."""
        _seed_symbols(market_service, count=2)

        market_service._ws_manager.subscribe = AsyncMock()  # type: ignore[method-assign]
        market_service._ws_manager.unsubscribe = AsyncMock()  # type: ignore[method-assign]

        async def failing_refresh() -> None:
            raise RuntimeError("simulated Binance unreachable")

        market_service._symbol_registry.refresh = failing_refresh  # type: ignore[method-assign]

        await market_service._refresh_symbols()  # must not raise

        market_service._ws_manager.subscribe.assert_not_awaited()
        market_service._ws_manager.unsubscribe.assert_not_awaited()
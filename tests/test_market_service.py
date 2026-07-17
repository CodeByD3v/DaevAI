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

import pytest

from core.config import Settings
from core.events import EventBus
from market.market_service import MarketService, _MAX_OI_SYMBOLS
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
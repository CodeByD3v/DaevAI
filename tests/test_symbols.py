"""
Unit tests for market.symbols — parse_symbols() pure function
and SymbolRegistry async service.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from core.health import HealthStatus
from market.rest_client import BinanceRestClient
from market.symbols import parse_symbols, SymbolRegistry, _PLACEHOLDER_MAX_LEVERAGE
from shared.models import Symbol


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

def _make_symbol_entry(
    symbol: str = "BTCUSDT",
    base: str = "BTC",
    quote: str = "USDT",
    status: str = "TRADING",
    tick_size: str = "0.10",
    lot_step: str = "0.001",
    *,
    include_price_filter: bool = True,
    include_lot_filter: bool = True,
) -> dict:
    """Build a realistic Binance exchangeInfo symbol entry."""
    filters: list[dict] = []
    if include_price_filter:
        filters.append({"filterType": "PRICE_FILTER", "tickSize": tick_size})
    if include_lot_filter:
        filters.append({"filterType": "LOT_SIZE", "stepSize": lot_step})
    filters.append({"filterType": "MARKET_LOT_SIZE", "stepSize": lot_step})
    return {
        "symbol": symbol,
        "baseAsset": base,
        "quoteAsset": quote,
        "status": status,
        "filters": filters,
    }


def _wrap_exchange_info(*entries: dict) -> dict:
    """Wrap symbol entries in the top-level exchangeInfo structure."""
    return {"symbols": list(entries)}


class MockRestClient(BinanceRestClient):
    """Mock that matches BinanceRestClient.get()'s real signature exactly
    -- not just its return type. The previous version omitted `params`,
    which passed at runtime only because nothing calling this mock
    happens to pass params= today (see market/symbols.py). That's a
    latent trap: anything that starts passing params= in the future
    would hit a confusing TypeError from this mock, not a clear
    assertion failure. Matching the real signature removes that risk
    entirely rather than relying on current callers staying that way."""

    def __init__(self, response: dict) -> None:
        self._response = response

    async def get(self, path: str, params: dict | None = None, weight: int = 1) -> dict:
        return self._response


# ---------------------------------------------------------------------------
# parse_symbols() — pure function tests
# ---------------------------------------------------------------------------


class TestParseSymbols:
    """Tests for the parse_symbols() pure function."""

    def test_parse_valid_symbol(self) -> None:
        entry = _make_symbol_entry()
        raw = _wrap_exchange_info(entry)
        result = parse_symbols(raw)

        assert len(result) == 1
        sym = result[0]
        assert isinstance(sym, Symbol)
        assert sym.name == "BTCUSDT"
        assert sym.base_asset == "BTC"
        assert sym.quote_asset == "USDT"
        assert sym.tick_size == Decimal("0.10")
        assert sym.lot_size == Decimal("0.001")
        assert sym.max_leverage == _PLACEHOLDER_MAX_LEVERAGE
        assert sym.is_active is True

    def test_parse_multiple_symbols(self) -> None:
        entries = [
            _make_symbol_entry("BTCUSDT", "BTC", "USDT"),
            _make_symbol_entry("ETHUSDT", "ETH", "USDT"),
            _make_symbol_entry("SOLUSDT", "SOL", "USDT"),
        ]
        raw = _wrap_exchange_info(*entries)
        result = parse_symbols(raw)

        assert len(result) == 3

    def test_parse_skips_missing_price_filter(self) -> None:
        entry = _make_symbol_entry(include_price_filter=False)
        raw = _wrap_exchange_info(entry)
        result = parse_symbols(raw)

        assert len(result) == 0

    def test_parse_skips_missing_lot_filter(self) -> None:
        entry = _make_symbol_entry(include_lot_filter=False)
        raw = _wrap_exchange_info(entry)
        result = parse_symbols(raw)

        assert len(result) == 0

    def test_parse_skips_malformed_entry(self) -> None:
        entry = _make_symbol_entry(tick_size="NOT_A_NUMBER")
        raw = _wrap_exchange_info(entry)
        result = parse_symbols(raw)

        assert len(result) == 0

    def test_parse_inactive_symbol(self) -> None:
        entry = _make_symbol_entry(status="BREAK")
        raw = _wrap_exchange_info(entry)
        result = parse_symbols(raw)

        assert len(result) == 1
        assert result[0].is_active is False

    def test_parse_empty_exchange_info(self) -> None:
        raw = _wrap_exchange_info()  # no entries
        result = parse_symbols(raw)

        assert result == []


# ---------------------------------------------------------------------------
# SymbolRegistry — async tests
# ---------------------------------------------------------------------------


class TestSymbolRegistry:
    """Tests for the SymbolRegistry async service."""

    @pytest.mark.asyncio
    async def test_registry_refresh_populates_symbols(self) -> None:
        fixture = _wrap_exchange_info(
            _make_symbol_entry("BTCUSDT", "BTC", "USDT"),
            _make_symbol_entry("ETHUSDT", "ETH", "USDT"),
        )
        registry = SymbolRegistry(MockRestClient(fixture))
        await registry.refresh()

        assert len(registry.all()) == 2
        btc = registry.get("BTCUSDT")
        assert btc is not None
        assert btc.name == "BTCUSDT"
        assert registry.get("ETHUSDT") is not None

    @pytest.mark.asyncio
    async def test_registry_get_returns_none_for_unknown(self) -> None:
        fixture = _wrap_exchange_info(_make_symbol_entry("BTCUSDT"))
        registry = SymbolRegistry(MockRestClient(fixture))
        await registry.refresh()

        assert registry.get("XYZUSDT") is None

    @pytest.mark.asyncio
    async def test_registry_active_filters_inactive(self) -> None:
        fixture = _wrap_exchange_info(
            _make_symbol_entry("BTCUSDT", status="TRADING"),
            _make_symbol_entry("OLDUSDT", "OLD", "USDT", status="BREAK"),
        )
        registry = SymbolRegistry(MockRestClient(fixture))
        await registry.refresh()

        assert len(registry.all()) == 2
        active = registry.active()
        assert len(active) == 1
        assert active[0].name == "BTCUSDT"

    @pytest.mark.asyncio
    async def test_registry_health_healthy_when_loaded(self) -> None:
        fixture = _wrap_exchange_info(_make_symbol_entry("BTCUSDT"))
        registry = SymbolRegistry(MockRestClient(fixture))
        await registry.refresh()

        status = await registry.health()
        assert isinstance(status, HealthStatus)
        assert status.healthy is True

    @pytest.mark.asyncio
    async def test_registry_health_unhealthy_when_empty(self) -> None:
        fixture = _wrap_exchange_info()  # no symbols
        registry = SymbolRegistry(MockRestClient(fixture))
        await registry.refresh()

        status = await registry.health()
        assert isinstance(status, HealthStatus)
        assert status.healthy is False

    @pytest.mark.asyncio
    async def test_registry_ready_when_loaded(self) -> None:
        fixture = _wrap_exchange_info(_make_symbol_entry("BTCUSDT"))
        registry = SymbolRegistry(MockRestClient(fixture))
        await registry.refresh()

        assert await registry.ready() is True
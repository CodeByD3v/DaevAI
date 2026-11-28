"""Startup candle recovery serves the symbols paper trading depends on first.

Regression coverage for the live P0-A restarts on 2026-11-28 (04:20 and 16:05 UTC): with 819
registry symbols and a 750/250 weight budget, recovery visited symbols in rotated order, left
about 569 symbols with missing minutes, and every skipped symbol's next 1h bar was INCOMPLETE,
so the paper service rejected it and reset that symbol's strategy continuity.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

import market.market_service as market_module
from paper.service import PaperTradingService
from tests.test_market_service import (  # noqa: F401
    _make_symbol,
    _RecoveryDb,
    _seed_symbols,
    market_service,
)

NOW_MS = 1_800_000_000_000


def _install(service, monkeypatch, *, names, total, reserve, ceiling):  # type: ignore[no-untyped-def]
    from storage import repository

    service._database = _RecoveryDb()
    monkeypatch.setattr(market_module.time, "time", lambda: NOW_MS / 1000)
    monkeypatch.setattr(market_module, "_MAX_STARTUP_RECOVERY_WEIGHT", total)
    monkeypatch.setattr(market_module, "_STARTUP_HANDOFF_RESERVE_WEIGHT", reserve)
    monkeypatch.setattr(market_module, "_PRIORITY_RECOVERY_WEIGHT_CEILING", ceiling)
    monkeypatch.setattr(repository, "get_latest_candle_time", AsyncMock(return_value=None))
    monkeypatch.setattr(repository, "get_candles", AsyncMock(return_value=[]))
    requested: list[str] = []

    async def complete_window(path: str, params: dict | None = None, weight: int = 1) -> list[list]:
        assert params is not None
        requested.append(params["symbol"])
        start, end = int(params["startTime"]), int(params["endTime"])
        return [
            [open_ms, "1", "2", "1", "2", "3", open_ms + 59_999, "6", 4, "1", "2", "0"]
            for open_ms in range(start, end + 1, 60_000)
        ]

    service._rest_client.get = complete_window
    return requested, [service._symbol_registry._symbols[n] for n in names]


@pytest.mark.asyncio
async def test_priority_symbols_are_recovered_first_and_health_scopes_to_them(market_service, monkeypatch):  # noqa: F811
    service = market_service
    names = _seed_symbols(service, count=10)
    # Budget fits only a few symbols at the cheapest weight; the priority ceiling fits all four.
    requested, symbols = _install(service, monkeypatch, names=names, total=3, reserve=0, ceiling=40)
    priority = [names[7], names[2], names[9], names[4]]  # held first, then eligible
    service.set_priority_symbols_provider(lambda: priority)

    await service._recover_recent_candles(symbols)

    assert requested[:4] == priority
    assert set(priority) <= set(requested)
    assert service._recovery_stats["priority_symbols"] == 4
    assert service._recovery_stats["priority_limited"] == 0
    assert service._recovery_stats["status"] == "PARTIAL"  # other symbols were skipped, and that stays visible
    assert service._recovery_stats["skipped_symbols"] > 0
    assert service._priority_scope_active is True
    assert service._recovery_priority_unrecovered == set()


@pytest.mark.asyncio
async def test_unrecovered_priority_symbol_keeps_recovery_partial_in_health(market_service, monkeypatch):  # noqa: F811
    service = market_service
    names = _seed_symbols(service, count=4)
    requested, symbols = _install(service, monkeypatch, names=names, total=2, reserve=0, ceiling=2)
    service.set_priority_symbols_provider(lambda: [names[1], names[3]])

    await service._recover_recent_candles(symbols)

    assert requested == [names[1]]
    assert service._recovery_stats["priority_limited"] == 1
    assert service._recovery_priority_unrecovered == {names[3]}


@pytest.mark.asyncio
async def test_without_a_priority_provider_behaviour_is_unchanged(market_service, monkeypatch):  # noqa: F811
    service = market_service
    names = _seed_symbols(service, count=4)
    requested, symbols = _install(service, monkeypatch, names=names, total=2, reserve=0, ceiling=100)

    await service._recover_recent_candles(symbols)

    assert len(requested) == 1  # weight 2 per symbol, budget 2
    assert service._recovery_stats["skipped_symbols"] == 3
    assert service._recovery_stats["priority_symbols"] == 0
    assert service._priority_scope_active is False


@pytest.mark.asyncio
async def test_provider_failure_falls_back_to_unprioritised_recovery(market_service, monkeypatch):  # noqa: F811
    service = market_service
    names = _seed_symbols(service, count=3)
    requested, symbols = _install(service, monkeypatch, names=names, total=100, reserve=0, ceiling=100)

    def broken() -> list[str]:
        raise RuntimeError("provider bug")

    service.set_priority_symbols_provider(broken)
    await service._recover_recent_candles(symbols)

    assert sorted(requested) == sorted(names)
    assert service._priority_scope_active is False


@pytest.mark.asyncio
async def test_handoff_phase_also_serves_priority_symbols_first(market_service, monkeypatch):  # noqa: F811
    service = market_service
    names = _seed_symbols(service, count=6)
    requested, symbols = _install(service, monkeypatch, names=names, total=100, reserve=0, ceiling=100)
    priority = [names[5], names[1]]
    service.set_priority_symbols_provider(lambda: priority)

    await service._recover_recent_candles(symbols, phase="initial")
    cutoff = service._recovery_cutoff_open_ms
    assert cutoff is not None
    requested.clear()
    monkeypatch.setattr(market_module.time, "time", lambda: (NOW_MS + 3 * 60_000) / 1000)
    await service._recover_recent_candles(symbols, window_start_ms=cutoff, phase="handoff")

    assert requested[:2] == priority


async def _health(service, monkeypatch):  # type: ignore[no-untyped-def]
    from core.health import HealthStatus

    async def ok(name):  # type: ignore[no-untyped-def]
        return HealthStatus(name=name, healthy=True, detail="")

    monkeypatch.setattr(service._rest_client, "health", lambda: ok("rest"))
    monkeypatch.setattr(service._symbol_registry, "health", lambda: ok("symbols"))
    monkeypatch.setattr(service._ws_manager, "health", lambda: ok("ws"))
    monkeypatch.setattr(service._ws_manager, "mark_price_stream_health", lambda: HealthStatus(name="mark", healthy=True))
    monkeypatch.setattr(service._ws_manager, "liquidation_stream_health", lambda: None)
    return await service.health()


@pytest.mark.asyncio
async def test_partial_recovery_outside_the_priority_scope_is_healthy(market_service, monkeypatch):  # noqa: F811
    service = market_service
    service._recovery_stats = {"status": "PARTIAL"}
    service._priority_scope_active = True
    service._recovery_priority_unrecovered = set()

    assert (await _health(service, monkeypatch)).healthy is True


@pytest.mark.asyncio
async def test_partial_recovery_inside_the_priority_scope_is_unhealthy(market_service, monkeypatch):  # noqa: F811
    service = market_service
    service._recovery_stats = {"status": "PARTIAL"}
    service._priority_scope_active = True
    service._recovery_priority_unrecovered = {"ETHUSDT"}

    assert (await _health(service, monkeypatch)).healthy is False


@pytest.mark.asyncio
async def test_partial_recovery_without_a_priority_scope_is_unhealthy(market_service, monkeypatch):  # noqa: F811
    service = market_service
    service._recovery_stats = {"status": "PARTIAL"}

    assert (await _health(service, monkeypatch)).healthy is False


class _Ledger:
    def __init__(self, positions: dict[str, object]) -> None:
        self.positions = positions


def test_paper_priority_symbols_list_held_first_then_the_eligible_universe() -> None:
    fake = SimpleNamespace(
        _allowed=frozenset({"BBBUSDT", "AAAUSDT", "CCCUSDT"}),
        _exchange=SimpleNamespace(ledger=_Ledger({"ZZZUSDT": object(), "AAAUSDT": object()})),
    )

    assert PaperTradingService.priority_symbols(fake) == (  # type: ignore[arg-type]
        "AAAUSDT", "ZZZUSDT", "BBBUSDT", "CCCUSDT",
    )


def test_paper_priority_symbols_is_none_without_a_universe_restriction() -> None:
    fake = SimpleNamespace(_allowed=None, _exchange=SimpleNamespace(ledger=_Ledger({})))

    assert PaperTradingService.priority_symbols(fake) is None  # type: ignore[arg-type]


def test_make_symbol_helper_is_importable() -> None:
    assert _make_symbol("BTCUSDT").name == "BTCUSDT"

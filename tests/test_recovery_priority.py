# ruff: noqa: F811  (pytest fixtures imported from test_market_service are redefined as arguments)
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
async def test_priority_symbols_are_recovered_first_and_health_scopes_to_them(market_service, monkeypatch):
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
async def test_unrecovered_priority_symbol_keeps_recovery_partial_in_health(market_service, monkeypatch):
    service = market_service
    names = _seed_symbols(service, count=4)
    requested, symbols = _install(service, monkeypatch, names=names, total=2, reserve=0, ceiling=2)
    service.set_priority_symbols_provider(lambda: [names[1], names[3]])

    await service._recover_recent_candles(symbols)

    assert requested == [names[1]]
    assert service._recovery_stats["priority_limited"] == 1
    assert service._recovery_priority_unrecovered == {names[3]}


@pytest.mark.asyncio
async def test_without_a_priority_provider_behaviour_is_unchanged(market_service, monkeypatch):
    service = market_service
    names = _seed_symbols(service, count=4)
    requested, symbols = _install(service, monkeypatch, names=names, total=2, reserve=0, ceiling=100)

    await service._recover_recent_candles(symbols)

    assert len(requested) == 1  # weight 2 per symbol, budget 2
    assert service._recovery_stats["skipped_symbols"] == 3
    assert service._recovery_stats["priority_symbols"] == 0
    assert service._priority_scope_active is False


@pytest.mark.asyncio
async def test_provider_failure_falls_back_to_unprioritised_recovery(market_service, monkeypatch):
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
async def test_handoff_phase_also_serves_priority_symbols_first(market_service, monkeypatch):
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


async def test_initial_priority_recovery_preserves_handoff_budget(market_service, monkeypatch):
    service = market_service
    names = _seed_symbols(service, count=4)
    requested, symbols = _install(service, monkeypatch, names=names, total=2, reserve=2, ceiling=4)
    service.set_priority_symbols_provider(lambda: names)
    await service._recover_recent_candles(symbols)
    assert requested == names[:1]  # one two-weight request leaves two weight for handoff
    cutoff = service._recovery_cutoff_open_ms
    assert cutoff is not None
    requested.clear()
    monkeypatch.setattr(market_module.time, "time", lambda: (NOW_MS + 3 * MIN) / 1000)
    await service._recover_recent_candles(symbols, window_start_ms=cutoff, phase="handoff")
    assert requested == names[:2]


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
async def test_partial_recovery_outside_the_priority_scope_is_healthy(market_service, monkeypatch):
    service = market_service
    service._recovery_stats = {"status": "PARTIAL"}
    service._priority_scope_active = True
    service._recovery_priority_unrecovered = set()

    assert (await _health(service, monkeypatch)).healthy is True


@pytest.mark.asyncio
async def test_partial_recovery_inside_the_priority_scope_is_unhealthy(market_service, monkeypatch):
    service = market_service
    service._recovery_stats = {"status": "PARTIAL"}
    service._priority_scope_active = True
    service._recovery_priority_unrecovered = {"ETHUSDT"}

    assert (await _health(service, monkeypatch)).healthy is False


@pytest.mark.asyncio
async def test_partial_recovery_without_a_priority_scope_is_unhealthy(market_service, monkeypatch):
    service = market_service
    service._recovery_stats = {"status": "PARTIAL"}

    assert (await _health(service, monkeypatch)).healthy is False


async def test_priority_health_follows_current_eligibility_without_erasing_deficiencies(market_service, monkeypatch):
    service = market_service
    first, second = _seed_symbols(service, count=2)
    eligible = [first]
    service.set_priority_symbols_provider(lambda: [first, *eligible], health_scope=lambda: eligible)
    service._recovery_stats = {"status": "PARTIAL", "missing_rows": 1}
    service._startup_deficiencies_recorded = True
    service._priority_scope_active = True
    service._current_recovery_windows = {first: [(H, H + MIN)]}
    service._recovery_priority_unrecovered = {first}
    assert not (await _health(service, monkeypatch)).healthy
    eligible[:] = [second]
    assert (await _health(service, monkeypatch)).healthy
    eligible[:] = [first]
    assert not (await _health(service, monkeypatch)).healthy
    assert service._current_recovery_windows == {first: [(H, H + MIN)]}
    assert service._recovery_stats == {"status": "PARTIAL", "missing_rows": 1}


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


# ── runtime reconnect reconciliation ────────────────────────────────────────

H = 1_800_000_000_000 // 3_600_000 * 3_600_000 - 3_600_000  # an hour boundary in the past
MIN = 60_000


def _gap(connection_id="group-8", stream="kline_1m", status="UNRESOLVED", started=None):  # type: ignore[no-untyped-def]
    from market.events import StreamGapEvent

    started_ms = H + 23 * MIN + 20_000 if started is None else started
    return StreamGapEvent(
        stream=stream, connection_id=connection_id, started_ms=started_ms, ended_ms=started_ms + 30_000,
        reason="keepalive ping timeout", recoverable=stream == "kline_1m", recovery_status=status,
        timestamp_ms=started_ms + 30_000,
    )


def _db_row(open_ms: int):  # type: ignore[no-untyped-def]
    from decimal import Decimal

    return SimpleNamespace(
        open_time_ms=open_ms, quality="COMPLETE", provenance="WEBSOCKET", open=Decimal(1), high=Decimal(2),
        low=Decimal(1), close=Decimal(2), volume=Decimal(3), quote_volume=Decimal(6), trade_count=4,
        taker_buy_volume=Decimal(1), taker_buy_quote_volume=Decimal(2), expected_count=1, received_count=1,
    )


@pytest.mark.asyncio
async def test_gap_handler_only_queues_runtime_kline_group_gaps_after_startup(market_service, monkeypatch):
    service = market_service
    started: list[bool] = []

    async def fake_run() -> None:
        started.append(True)

    monkeypatch.setattr(service, "_run_runtime_reconcile", fake_run)

    await service._on_stream_gap(_gap())  # startup handoff not complete yet
    assert service._pending_runtime_gaps == []

    service._entry_handoff_complete = True
    await service._on_stream_gap(_gap(connection_id="startup-recovery-initial"))
    await service._on_stream_gap(_gap(stream="aggTrade"))
    await service._on_stream_gap(_gap(status="RECOVERED"))
    assert service._pending_runtime_gaps == []

    await service._on_stream_gap(_gap())
    await service._on_stream_gap(_gap())  # duplicate delivery must reuse the first queued gap
    await service._on_stream_gap(_gap(connection_id="group-9"))
    assert len(service._pending_runtime_gaps) == 2
    task = service._runtime_reconcile_task
    assert task is not None
    await task
    assert started == [True]  # the second gap reused the running task


@pytest.mark.asyncio
async def test_runtime_recovery_publishes_only_missing_minutes_and_leaves_startup_state_alone(
    market_service, monkeypatch,
):
    from storage import repository

    service = market_service
    names = _seed_symbols(service, count=2)
    service._database = _RecoveryDb()
    now_ms = H + 3_600_000 + 3 * MIN
    monkeypatch.setattr(market_module.time, "time", lambda: now_ms / 1000)
    live = [H + i * MIN for i in range(61) if i != 23]  # minute 60 belongs to the next hour
    monkeypatch.setattr(repository, "get_latest_candle_time", AsyncMock(return_value=H + 59 * MIN))
    monkeypatch.setattr(repository, "get_candles", AsyncMock(return_value=[_db_row(m) for m in live]))
    requested: list[dict] = []

    async def fake_get(path: str, params: dict | None = None, weight: int = 1) -> list[list]:
        assert params is not None
        requested.append({**params, "weight": weight})
        return [
            [o, "1", "2", "1", "2", "3", o + 59_999, "6", 4, "1", "2", "0"]
            for o in range(int(params["startTime"]), int(params["endTime"]) + 1, MIN)
        ]

    service._rest_client.get = fake_get
    published: list = []

    async def collect(event):  # type: ignore[no-untyped-def]
        published.append(event)

    from market.events import CandleClosedEvent

    service._event_bus.subscribe(CandleClosedEvent, collect)
    service._recovery_stats = {"status": "RECOVERED"}
    service._entry_gate_limited_symbols.clear()

    result = await service._recover_recent_candles(
        [service._symbol_registry._symbols[n] for n in names], window_start_ms=H + 22 * MIN, phase="runtime",
    )

    assert result is not None and result["missing_rows"] == 0 and result["skipped_symbols"] == 0
    assert {e.open_time_ms for e in published} == {H + 23 * MIN}
    assert all(e.recovered for e in published)
    # the newest two closed minutes are excluded, so no request reaches past them
    assert all(int(r["endTime"]) <= now_ms // MIN * MIN - 3 * MIN for r in requested)
    assert service._recovery_stats == {"status": "RECOVERED"}
    assert service._entry_gate_limited_symbols == set()


@pytest.mark.asyncio
async def test_runtime_reconcile_completes_the_one_hour_bar_that_a_dropped_minute_would_spoil(
    market_service, monkeypatch,
):
    """The regression: one lost minute used to make the whole 1h bar INCOMPLETE."""
    from core.events import EventBus
    from market.candles import CandleAggregator
    from market.events import CandleClosedEvent, CandleProvenance, CandleQuality
    from storage import repository

    service = market_service
    bus = EventBus()
    service._event_bus = bus
    service._candle_aggregator = CandleAggregator(bus)
    bus.subscribe(CandleClosedEvent, service._candle_aggregator.on_candle_closed)
    one_hour: list = []

    async def collect(event):  # type: ignore[no-untyped-def]
        if event.timeframe == "1h":
            one_hour.append(event)

    bus.subscribe(CandleClosedEvent, collect)
    symbol = _make_symbol("BTCUSDT")
    service._symbol_registry._symbols = {"BTCUSDT": symbol}
    service._database = _RecoveryDb()

    from decimal import Decimal

    for i in range(60):
        if i == 23:
            continue  # the minute lost while the socket was reconnecting
        await bus.publish(CandleClosedEvent(
            symbol="BTCUSDT", timeframe="1m", open_time_ms=H + i * MIN, open=Decimal(1), high=Decimal(2),
            low=Decimal(1), close=Decimal(2), volume=Decimal(3), quote_volume=Decimal(6), trade_count=4,
            quality=CandleQuality.COMPLETE, expected_count=1, received_count=1,
            provenance=CandleProvenance.WEBSOCKET, timestamp_ms=H + (i + 1) * MIN,
        ))
    assert one_hour == []  # still forming: 59 of 60

    now_ms = H + 3_600_000 + 3 * MIN
    monkeypatch.setattr(market_module.time, "time", lambda: now_ms / 1000)
    live = [H + i * MIN for i in range(61) if i != 23]  # minute 60 belongs to the next hour
    monkeypatch.setattr(repository, "get_latest_candle_time", AsyncMock(return_value=H + 59 * MIN))
    monkeypatch.setattr(repository, "get_candles", AsyncMock(return_value=[_db_row(m) for m in live]))

    async def fake_get(path: str, params: dict | None = None, weight: int = 1) -> list[list]:
        assert params is not None
        return [
            [o, "1", "2", "1", "2", "3", o + 59_999, "6", 4, "1", "2", "0"]
            for o in range(int(params["startTime"]), int(params["endTime"]) + 1, MIN)
        ]

    service._rest_client.get = fake_get
    await service._recover_recent_candles([symbol], window_start_ms=H + 22 * MIN, phase="runtime")

    assert len(one_hour) == 1
    assert one_hour[0].open_time_ms == H
    assert one_hour[0].quality is CandleQuality.COMPLETE
    assert one_hour[0].received_count == 60


@pytest.mark.asyncio
async def test_runtime_reconcile_marks_gap_rows_recovered_or_partial(market_service, monkeypatch):
    from market.events import StreamGapEvent

    service = market_service
    _seed_symbols(service, count=1)
    monkeypatch.setattr(market_module, "_RUNTIME_RECONCILE_SETTLE_S", 0.0)
    monkeypatch.setattr(market_module, "_RUNTIME_MAX_PASSES", 1)
    published: list[StreamGapEvent] = []

    async def collect(event: StreamGapEvent) -> None:
        published.append(event)

    service._event_bus.subscribe(StreamGapEvent, collect)
    results = iter([
        {"skipped_symbols": 0, "failures": 0, "missing_rows": 0, "stale_symbols": 1, "recovered_rows": 1,
         "request_weight": 1, "priority_limited": 0},
        {"skipped_symbols": 4, "failures": 0, "missing_rows": 9, "stale_symbols": 4, "recovered_rows": 0,
         "request_weight": 0, "priority_limited": 1},
    ])
    windows: list[int | None] = []

    async def fake_recover(*args, **kwargs):  # type: ignore[no-untyped-def]
        windows.append(kwargs.get("window_start_ms"))
        return {**next(results), "verified_end_ms": kwargs["window_end_ms"]}

    monkeypatch.setattr(service, "_recover_recent_candles", fake_recover)

    service._pending_runtime_gaps = [_gap("group-1"), _gap("group-2", started=H + 10 * MIN + 5_000)]
    await service._run_runtime_reconcile()
    assert windows == [H + 9 * MIN]  # earliest gap, minus one minute
    assert [(e.connection_id, e.recovery_status) for e in published if e.recovery_status != "UNRESOLVED"] == [
        ("group-1", "RECOVERED"), ("group-2", "RECOVERED"),
    ]

    published.clear()
    service._pending_runtime_gaps = [_gap("group-3")]
    await service._run_runtime_reconcile()
    assert [e.recovery_status for e in published] == ["PARTIAL"]


async def test_runtime_reconcile_paginates_group_members_and_caps_long_outage(market_service, monkeypatch):
    from market.events import StreamGapEvent

    service = market_service
    names = _seed_symbols(service, count=4)
    monkeypatch.setattr(market_module, "_RUNTIME_RECONCILE_SETTLE_S", 0)
    monkeypatch.setattr(market_module, "_RUNTIME_MAX_PAGES", 2)
    monkeypatch.setattr(market_module, "_RUNTIME_CONTINUATION_COOLDOWN_S", 0, raising=False)
    gap = _gap(started=H + MIN).model_copy(update={
        "affected_symbols": (names[1],), "ended_ms": H + 10 * 3_600_000,
    })
    states: list[str] = []

    async def collect(event: StreamGapEvent) -> None:
        states.append(event.recovery_status)

    async def page(symbols, **kwargs):
        assert [s.name for s in symbols] == [names[1]]
        pages.append((kwargs["window_start_ms"], kwargs["window_end_ms"], kwargs["runtime_budget"]))
        return {"skipped_symbols": 0, "failures": 0, "missing_rows": 0, "request_weight": 1,
                "verified_end_ms": kwargs["window_end_ms"]}

    service._event_bus.subscribe(StreamGapEvent, collect)
    pages = []
    monkeypatch.setattr(service, "_recover_recent_candles", page)
    service._entry_handoff_complete = True
    await service._on_stream_gap(gap)
    assert service._runtime_reconcile_task is not None
    await service._runtime_reconcile_task
    assert [(a, b) for a, b, _ in pages] == [
        (H, H + 240 * MIN), (H + 240 * MIN, H + 480 * MIN), (H + 480 * MIN, H + 601 * MIN),
    ]
    assert pages[1][2] == pages[0][2] - 1
    assert states == ["PARTIAL", "RECOVERED"]


@pytest.mark.parametrize("first_pass", ["budget", "temporary", "terminal"])
async def test_runtime_continuation_retries_deduplicates_and_reports_terminal_gaps(
    market_service, monkeypatch, first_pass,
):
    import asyncio

    from market.events import StreamGapEvent

    service = market_service
    _seed_symbols(service, count=1)
    service._entry_handoff_complete = True
    monkeypatch.setattr(market_module, "_RUNTIME_RECONCILE_SETTLE_S", 0)
    monkeypatch.setattr(market_module, "_RUNTIME_CONTINUATION_COOLDOWN_S", 0.02)
    monkeypatch.setattr(market_module, "_RUNTIME_MAX_PASSES", 2)
    gap = _gap()
    calls = 0
    statuses = []
    partial = asyncio.Event()
    page_started_at = []

    async def collect(event: StreamGapEvent) -> None:
        statuses.append(event.recovery_status)
        if event.recovery_status == "PARTIAL":
            partial.set()
            await service._on_stream_gap(gap)  # duplicate during continuation must not extend its limit

    async def page(*args, **kwargs):
        nonlocal calls
        calls += 1
        page_started_at.append(asyncio.get_running_loop().time())
        return {
            "skipped_symbols": int(first_pass == "terminal" or (first_pass == "budget" and calls == 1)),
            "failures": int(first_pass == "temporary" and calls <= 2),
            "missing_rows": 0, "request_weight": 1, "verified_end_ms": kwargs["window_end_ms"],
        }

    service._event_bus.subscribe(StreamGapEvent, collect)
    monkeypatch.setattr(service, "_recover_recent_candles", page)
    await service._on_stream_gap(gap)
    assert service._runtime_reconcile_task is not None
    await asyncio.wait_for(service._runtime_reconcile_task, 4)
    assert partial.is_set() and page_started_at[-1] - page_started_at[-2] >= 0.019
    assert calls == (3 if first_pass == "temporary" else 2)
    assert statuses == ["PARTIAL", "PARTIAL" if first_pass == "terminal" else "RECOVERED"]
    await service._on_stream_gap(gap)
    assert not service._pending_runtime_gaps
    diagnostic = (await _health(service, monkeypatch)).diagnostics["runtime_recovery_terminal"]
    assert diagnostic == {
        "count": int(first_pass == "terminal"),
        "gaps": [{"connection_id": gap.connection_id, "started_ms": gap.started_ms}] if first_pass == "terminal" else [],
    }


@pytest.mark.parametrize("terminal", [False, True])
async def test_runtime_requires_verified_coverage_of_reconnect_minute(market_service, monkeypatch, terminal):
    from market.events import StreamGapEvent

    service = market_service
    _seed_symbols(service, count=1)
    service._entry_handoff_complete = True
    monkeypatch.setattr(market_module, "_RUNTIME_RECONCILE_SETTLE_S", 0)
    monkeypatch.setattr(market_module, "_RUNTIME_CONTINUATION_COOLDOWN_S", 0)
    gap = _gap(started=H + 31 * MIN + 40_000)
    reconnect_minute = H + 32 * MIN
    calls = []
    states = []

    async def collect(event: StreamGapEvent) -> None:
        states.append(event.recovery_status)

    async def page(*args, **kwargs):
        calls.append((kwargs["window_start_ms"], kwargs["window_end_ms"]))
        verified_end = reconnect_minute if terminal or len(calls) == 1 else reconnect_minute + MIN
        return {"skipped_symbols": 0, "failures": 0, "missing_rows": 0, "request_weight": 0,
                "verified_end_ms": verified_end}

    service._event_bus.subscribe(StreamGapEvent, collect)
    monkeypatch.setattr(service, "_recover_recent_candles", page)
    await service._on_stream_gap(gap)
    assert service._runtime_reconcile_task is not None
    await service._runtime_reconcile_task
    assert states == (["PARTIAL"] * 4 if terminal else ["PARTIAL", "RECOVERED"])
    assert calls == [(H + 30 * MIN, reconnect_minute + MIN)] + [
        (reconnect_minute, reconnect_minute + MIN)
    ] * (3 if terminal else 1)


@pytest.mark.parametrize("capped", [False, True])
async def test_later_reconnect_slides_same_batch_with_bounded_wait(market_service, monkeypatch, capped):
    import asyncio

    from market.events import StreamGapEvent

    service = market_service
    _seed_symbols(service, count=1)
    service._entry_handoff_complete = True
    loop = asyncio.get_running_loop()
    monkeypatch.setattr(market_module, "_RUNTIME_RECONCILE_SETTLE_S", 0.30)
    monkeypatch.setattr(market_module, "_RUNTIME_RECONCILE_MAX_DEBOUNCE_S", 0.35 if capped else 1, raising=False)
    calls = []
    states = []

    async def collect(event: StreamGapEvent) -> None:
        states.append(event.recovery_status)

    async def page(*args, **kwargs):
        calls.append(loop.time())
        return {"skipped_symbols": 0, "failures": 0, "missing_rows": 0, "request_weight": 0,
                "verified_end_ms": kwargs["window_end_ms"]}

    service._event_bus.subscribe(StreamGapEvent, collect)
    monkeypatch.setattr(service, "_recover_recent_candles", page)
    first = loop.time()
    await service._on_stream_gap(_gap("group-1"))
    await asyncio.sleep(0.18)
    later = loop.time()
    await service._on_stream_gap(_gap("group-2", started=H + 25 * MIN))
    assert service._runtime_reconcile_task is not None
    await asyncio.wait_for(service._runtime_reconcile_task, 2)
    assert len(calls) == 1 and states == ["RECOVERED", "RECOVERED"]
    if capped:
        assert calls[0] - first >= 0.34
        assert calls[0] - later < 0.29
    else:
        assert calls[0] - later >= 0.29


@pytest.mark.parametrize("during_cooldown", [False, True])
async def test_market_shutdown_cancels_inflight_runtime_repair(market_service, monkeypatch, during_cooldown):
    import asyncio

    from market.events import StreamGapEvent

    service = market_service
    _seed_symbols(service, count=1)
    service._entry_handoff_complete = True
    monkeypatch.setattr(market_module, "_RUNTIME_RECONCILE_SETTLE_S", 0)
    monkeypatch.setattr(market_module, "_RUNTIME_CONTINUATION_COOLDOWN_S", 60)
    started, canceled = asyncio.Event(), asyncio.Event()
    partial = asyncio.Event()
    calls = 0

    async def hung_page(*args, **kwargs):
        nonlocal calls
        calls += 1
        started.set()
        if during_cooldown:
            return {"skipped_symbols": 1, "failures": 0, "missing_rows": 1, "request_weight": 1}
        try:
            await asyncio.Future()
        finally:
            canceled.set()

    async def collect(event: StreamGapEvent) -> None:
        if event.recovery_status == "PARTIAL":
            partial.set()

    service._event_bus.subscribe(StreamGapEvent, collect)
    monkeypatch.setattr(service, "_recover_recent_candles", hung_page)
    await service._on_stream_gap(_gap())
    await asyncio.wait_for((partial if during_cooldown else started).wait(), 2)
    await asyncio.wait_for(service.stop(), 2)
    assert calls == 1 and canceled.is_set() is not during_cooldown
    assert service._runtime_reconcile_task is None and not service._runtime_inflight
    await service._on_stream_gap(_gap())
    assert not service._pending_runtime_gaps


@pytest.mark.parametrize("mode", ["verified", "write_failure", "exhausted", "incomplete_aggregate", "settlement"])
async def test_postgres_runtime_repair_requires_commit_and_repairs_finalized_aggregate(
    market_service, monkeypatch, mode,
):
    import os
    from decimal import Decimal
    from uuid import uuid4

    from sqlalchemy import delete

    from core.config import get_config
    from core.database import Database
    from market.events import (
        CandleClosedEvent,
        CandleHistoryRepairedEvent,
        CandleProvenance,
        CandleQuality,
        StreamGapEvent,
        SymbolEntryReadinessEvent,
    )
    from storage import repository
    from storage.models import CandleRecord
    from storage.partitions import ensure_partitions_covering
    from tests.test_paper_service import World, candle_event, long_intent

    if os.getenv("DAEVAI_RUN_DB_TESTS") != "1":
        pytest.skip("opt-in PostgreSQL integration")
    service = market_service
    name = "RUNTIME" + uuid4().hex[:12].upper()
    symbol = _make_symbol(name)
    db = Database(get_config().resolved_database_url)
    await db.start()
    service._database = db
    service._symbol_registry._symbols = {name: symbol}
    now = H + 65 * MIN
    missing = H + 23 * MIN
    monkeypatch.setattr(market_module.time, "time", lambda: now / 1000)
    monkeypatch.setattr(market_module, "_RUNTIME_RECONCILE_SETTLE_S", 0)
    monkeypatch.setattr(market_module, "_RUNTIME_MAX_PASSES", 2 if mode == "settlement" else 1)
    monkeypatch.setattr(market_module, "_RUNTIME_CONTINUATION_COOLDOWN_S", 0)
    monkeypatch.setattr(market_module, "_PRIORITY_RECOVERY_WEIGHT_CEILING", 0 if mode == "exhausted" else 3)
    monkeypatch.setattr(market_module, "_MAX_STARTUP_RECOVERY_WEIGHT", 0 if mode == "exhausted" else 3)
    service._recovery_stats = {"status": "PARTIAL", "missing_rows": 1}
    service._current_recovery_windows = {name: [(missing, missing + MIN)]}
    service._recovery_priority_unrecovered = {name}
    published = []
    statuses = []
    repaired = []
    requests = []

    async def candle(event: CandleClosedEvent) -> None:
        published.append(event)

    async def proof(event: CandleHistoryRepairedEvent) -> None:
        repaired.append(event.timeframe)

    async def status(event: StreamGapEvent) -> None:
        nonlocal now
        statuses.append(event.recovery_status)
        if mode == "settlement" and event.recovery_status == "PARTIAL":
            assert not requests  # the reconnect-ending minute was not yet settled
            now = H + 65 * MIN

    service._event_bus.subscribe(CandleClosedEvent, candle)
    service._event_bus.subscribe(CandleHistoryRepairedEvent, proof)
    service._event_bus.subscribe(StreamGapEvent, status)
    service._event_bus.subscribe(CandleClosedEvent, service._candle_aggregator.on_candle_closed)
    outside_gap = H + 35 * MIN
    omitted = {missing, outside_gap} if mode == "incomplete_aggregate" else {missing}
    minutes = [
        CandleClosedEvent(
            symbol=name, timeframe="1m", open_time_ms=t, open=Decimal(1), high=Decimal(2), low=Decimal(1),
            close=Decimal(2), volume=Decimal(3), quote_volume=Decimal(6), trade_count=4,
            quality=CandleQuality.COMPLETE, provenance=CandleProvenance.WEBSOCKET, timestamp_ms=t + MIN,
        )
        for t in range(H, H + 60 * MIN, MIN) if t not in omitted
    ]
    upsert = repository.upsert_candles

    async def rest_get(path, params=None, weight=1):
        requests.append(weight)
        assert params["startTime"] == missing
        assert params["endTime"] == (missing if mode == "settlement" else missing + MIN)
        if mode == "verified":
            # The live socket can commit this minute after the gap read but
            # before REST returns. Authoritative precedence still applies.
            live = minutes[0].model_copy(update={"open_time_ms": missing, "close": Decimal(1)})
            async with db.session() as session:
                await upsert(session, [live])
        return [[missing, "1", "2", "1", "2", "3", missing + 59_999, "6", 4, "1", "2", "0"]]

    async def fail_write(session, events):
        # Raise after the statement to prove a rolled-back row cannot certify recovery.
        await upsert(session, events)
        raise RuntimeError("forced rollback")

    monkeypatch.setattr(service._rest_client, "get", rest_get)
    try:
        if mode == "incomplete_aggregate":
            world = World({(name, 0): long_intent(), (name, 1): long_intent()}, symbols=(name,))
            world.strategy.warmup_bars = 2
            world.service = PaperTradingService(
                world.bus, world.exchange, world.strategy, world.service._risk, world.signals,
                clock_ms=lambda: world.t, require_market_entry_readiness=True,
            )
            await world.start()
            service._event_bus.subscribe(CandleClosedEvent, world.service.on_candle)
            await world.bus.publish(SymbolEntryReadinessEvent(
                symbol=name, ready=True, reason="verified_live_coverage", timestamp_ms=now,
            ))
        for minute in minutes:
            service._candle_aggregator.seed(minute)
        await service._candle_aggregator.evict_stale(now)
        initial = [e for e in published if e.timeframe == "1h"]
        assert len(initial) == 1 and initial[0].quality is CandleQuality.INCOMPLETE
        async with db.session() as session:
            await ensure_partitions_covering(session, table="candles", start_ms=H, end_ms=H + 60 * MIN)
            await upsert(session, [*minutes, *initial])
        if mode == "write_failure":
            monkeypatch.setattr(repository, "upsert_candles", fail_write)
        if mode == "settlement":
            now = missing + MIN + 30_000  # closed only 30 seconds ago
        ended = missing + 30_000 if mode == "settlement" else missing + MIN
        service._pending_runtime_gaps = [_gap().model_copy(update={
            "affected_symbols": (name,), "ended_ms": ended,
        })]
        await service._run_runtime_reconcile()
        async with db.session() as session:
            rows = await repository.get_candles(session, symbol=name, timeframe="1h", start_ms=H, end_ms=H + MIN)
            stored = await repository.get_candles(
                session, symbol=name, timeframe="1m", start_ms=missing, end_ms=missing + MIN,
            )
        assert len([e for e in published if e.timeframe == "1h"]) == 1
        assert service._recovery_stats == {"status": "PARTIAL", "missing_rows": 1}
        if mode in {"verified", "settlement"}:
            assert statuses == (["PARTIAL", "RECOVERED"] if mode == "settlement" else ["RECOVERED"])
            assert len(stored) == 1 and "1h" in repaired
            assert stored[0].provenance == "REST_BACKFILL" and stored[0].close == Decimal(2)
            assert rows[0].quality == "COMPLETE" and rows[0].received_count == 60 and rows[0].recovered
            assert service._recovery_priority_unrecovered == set()
            # Simulate committed operator repair independently of the runtime worker.
            extra = H + 70 * MIN
            service._current_recovery_windows[name] = [(extra, extra + 2 * MIN)]
            service._older_recovery_deficiencies.add(name)
            complete = minutes[0].model_copy(update={"open_time_ms": extra})
            unknown = complete.model_copy(update={"open_time_ms": extra + MIN, "quality": CandleQuality.UNKNOWN})
            async with db.session() as session:
                await upsert(session, [complete, unknown])
            await service._recheck_startup_coverage()
            assert service._current_recovery_windows[name] == [(extra + MIN, extra + 2 * MIN)]
            async with db.session() as session:
                await upsert(session, [unknown.model_copy(update={"quality": CandleQuality.COMPLETE})])
            await service._recheck_startup_coverage()
            assert name not in service._current_recovery_windows and name in service._older_recovery_deficiencies
            assert service._recovery_stats == {"status": "PARTIAL", "missing_rows": 1}
        elif mode == "incomplete_aggregate":
            assert statuses == ["RECOVERED"] and len(stored) == 1 and "1h" not in repaired
            assert rows[0].quality == "INCOMPLETE"
            # Ready at the market gate, but one subsequent COMPLETE strategy
            # candle is below the strategy's required contiguous run.
            world.t = H + 2 * 3_600_000
            await world.price(name, 100, dt_ms=0)
            await world.bus.publish(candle_event(name, H + 3_600_000, 100))
            assert name in world.service._entry_ready_symbols
            assert name in world.service._strategy_degraded
            assert world.service.counts["strategy_warmup_intents_discarded"] == 1
            assert not world.signals.signals and not world.exchange.pending_entry_count()
            world.t = H + 3 * 3_600_000
            await world.price(name, 100, dt_ms=0)
            await world.bus.publish(candle_event(name, H + 2 * 3_600_000, 100))
            assert world.exchange.pending_entry_count() == 1
        else:
            assert statuses == ["PARTIAL"] and not stored and not repaired
            assert rows[0].quality == "INCOMPLETE"
            assert service._recovery_priority_unrecovered == {name}
        assert len(requests) == {
            "verified": 1, "write_failure": 2, "exhausted": 0, "incomplete_aggregate": 1, "settlement": 1,
        }[mode]
    finally:
        async with db.session() as session:
            await session.execute(delete(CandleRecord).where(CandleRecord.symbol == name))
        await db.stop()



@pytest.mark.asyncio
async def test_known_older_gap_keeps_full_bounds_and_only_the_recent_part_is_operational(market_service, monkeypatch):
    from storage import repository

    service = market_service
    names = _seed_symbols(service, count=2)
    _requested, symbols = _install(service, monkeypatch, names=names, total=1_000, reserve=250, ceiling=2_500)
    service.set_priority_symbols_provider(lambda: names)
    start = NOW_MS // 3_600_000 * 3_600_000 - 2 * 3_600_000
    horizon = start - market_module._OPERATIONAL_HORIZON_MS
    seven_days = start - 7 * 24 * 3_600_000 - 10 * MIN
    latest = {names[0]: seven_days, names[1]: start - 40 * MIN}

    async def latest_time(session, *, symbol, timeframe):  # type: ignore[no-untyped-def]
        return latest[symbol]

    monkeypatch.setattr(repository, "get_latest_candle_time", latest_time)
    service._current_recovery_windows.clear()
    service._older_recovery_deficiencies.clear()
    service._historical_recovery_windows.clear()

    await service._recover_recent_candles(symbols, window_start_ms=start)

    long_gap, short_gap = names
    assert service._historical_recovery_windows[long_gap] == [(seven_days + MIN, horizon)]
    assert (horizon, start) in service._current_recovery_windows[long_gap]
    assert short_gap not in service._historical_recovery_windows
    assert (latest[short_gap] + MIN, start) in service._current_recovery_windows[short_gap]
    assert not service._older_recovery_deficiencies


@pytest.mark.asyncio
async def test_unknown_older_gap_boundaries_are_never_cleared_by_recent_data(market_service, monkeypatch):
    from storage import repository

    service = market_service
    names = _seed_symbols(service, count=1)
    _requested, symbols = _install(service, monkeypatch, names=names, total=1_000, reserve=250, ceiling=2_500)
    service.set_priority_symbols_provider(lambda: names)
    symbols = [symbol.model_copy(update={"onboard_date_ms": 1}) for symbol in symbols]
    monkeypatch.setattr(repository, "get_latest_candle_time", AsyncMock(return_value=None))
    service._current_recovery_windows.clear()
    service._older_recovery_deficiencies.clear()
    service._historical_recovery_windows.clear()
    start = NOW_MS // 3_600_000 * 3_600_000 - 2 * 3_600_000

    await service._recover_recent_candles(symbols, window_start_ms=start)
    assert names[0] in service._older_recovery_deficiencies
    assert not service._historical_recovery_windows
    # Verified recent coverage and rechecks cannot erase a deficiency whose bounds are unknown.
    service._record_verified_page(names[0], start, start + 3_600_000)
    await service._recheck_startup_coverage()
    assert names[0] in service._older_recovery_deficiencies


@pytest.mark.asyncio
async def test_postgres_recheck_reconciles_known_gaps_by_committed_coverage(market_service, monkeypatch):
    import os
    from decimal import Decimal
    from uuid import uuid4

    from sqlalchemy import delete

    from core.config import get_config
    from core.database import Database
    from market.events import CandleClosedEvent, CandleProvenance, CandleQuality
    from storage import repository
    from storage.models import CandleRecord
    from storage.partitions import ensure_partitions_covering

    if os.getenv("DAEVAI_RUN_DB_TESTS") != "1":
        pytest.skip("opt-in PostgreSQL integration")
    service = market_service
    long_name = "OLDGAPL" + uuid4().hex[:10].upper()
    short_name = "OLDGAPS" + uuid4().hex[:10].upper()
    service._symbol_registry._symbols = {n: _make_symbol(n) for n in (long_name, short_name)}
    db = Database(get_config().resolved_database_url)
    await db.start()
    service._database = db
    day = 24 * 3_600_000
    start = H
    horizon = start - market_module._OPERATIONAL_HORIZON_MS
    long_latest = start - 7 * day - MIN  # a seven-day gap
    short_latest = start - 31 * MIN       # a thirty-minute gap

    def minute(name, t, quality=CandleQuality.COMPLETE):  # type: ignore[no-untyped-def]
        return CandleClosedEvent(
            symbol=name, timeframe="1m", open_time_ms=t, open=Decimal(1), high=Decimal(2), low=Decimal(1),
            close=Decimal(2), volume=Decimal(3), quote_volume=Decimal(6), trade_count=4, quality=quality,
            provenance=CandleProvenance.REST_BACKFILL, timestamp_ms=t + MIN,
        )

    async def commit(name, first, last, *, skip=(), quality=None):  # type: ignore[no-untyped-def]
        events = [
            minute(name, t, quality or CandleQuality.COMPLETE) for t in range(first, last, MIN) if t not in skip
        ]
        async with db.session() as session:
            for i in range(0, len(events), 1000):
                await repository.upsert_candles(session, events[i:i + 1000])

    async def drain(passes):  # type: ignore[no-untyped-def]
        for _ in range(passes):
            await service._recheck_startup_coverage()

    try:
        async with db.session() as session:
            await ensure_partitions_covering(session, table="candles", start_ms=long_latest, end_ms=start)
        service._current_recovery_windows.clear()
        service._historical_recovery_windows.clear()
        service._older_recovery_deficiencies.clear()
        service._record_older_gap(long_name, long_latest, start)
        service._record_older_gap(short_name, short_latest, start)
        old_end = horizon
        old_start = long_latest + MIN
        assert service._historical_recovery_windows[long_name] == [(old_start, old_end)]

        # Short gap, partial repair: one UNKNOWN and one absent minute stay unresolved.
        unknown_t, absent_t = short_latest + 5 * MIN, short_latest + 9 * MIN
        await commit(short_name, short_latest + MIN, start, skip={unknown_t, absent_t})
        await commit(short_name, unknown_t, unknown_t + MIN, quality=CandleQuality.UNKNOWN)
        await drain(2)
        assert sorted(service._current_recovery_windows[short_name]) == [
            (unknown_t, unknown_t + MIN), (absent_t, absent_t + MIN),
        ]
        await commit(short_name, unknown_t, unknown_t + MIN)
        await commit(short_name, absent_t, absent_t + MIN)
        await drain(2)
        assert short_name not in service._current_recovery_windows

        # Long gap: committing only the operational 48 hours must not certify the older five days.
        await commit(long_name, horizon, start)
        await drain(25)
        assert long_name not in service._current_recovery_windows
        assert service._historical_recovery_windows[long_name] == [(old_start, old_end)]
        diagnostics = (await _health(service, monkeypatch)).diagnostics
        assert diagnostics["historical_recovery_unresolved"]["count"] == 1  # type: ignore[index]

        # Partial historical repair retains the exact unresolved remainder (a prefix and a UNKNOWN minute).
        repaired_end = old_start + day
        bad = old_start + 3 * MIN
        await commit(long_name, old_start, repaired_end, skip={bad})
        await commit(long_name, bad, bad + MIN, quality=CandleQuality.UNKNOWN)
        await drain(60)
        assert sorted(service._historical_recovery_windows[long_name]) == [
            (bad, bad + MIN), (repaired_end, old_end),
        ]
        # Complete repair clears everything, and only then.
        await commit(long_name, bad, bad + MIN)
        await commit(long_name, repaired_end, old_end)
        await drain(60)
        assert long_name not in service._historical_recovery_windows
        assert not service._current_recovery_windows
    finally:
        async with db.session() as session:
            await session.execute(delete(CandleRecord).where(CandleRecord.symbol.in_([long_name, short_name])))
        await db.stop()


@pytest.mark.asyncio
async def test_recheck_serves_paper_eligible_operational_symbols_first_and_reserves_historical_capacity(
    market_service, monkeypatch,
):
    service = market_service
    service._database = object()  # type: ignore[assignment]
    names = [f"SYM{i:03d}USDT" for i in range(30)]
    eligible = ["SYM027USDT", "SYM028USDT"]
    historical = ["SYM001USDT", "SYM002USDT", "SYM003USDT", "SYM004USDT", "SYM005USDT", "SYM006USDT"]
    service.set_priority_symbols_provider(lambda: eligible, health_scope=lambda: eligible)
    service._current_recovery_windows = {name: [(H, H + MIN)] for name in names}
    service._historical_recovery_windows = {name: [(H - 9 * MIN, H - 8 * MIN)] for name in historical}
    reads: list[tuple[str, str]] = []

    async def spy(symbol, windows, cursors):  # type: ignore[no-untyped-def]
        reads.append((symbol, "historical" if cursors is service._historical_recheck_next else "operational"))

    monkeypatch.setattr(service, "_recheck_symbol", spy)
    await service._recheck_startup_coverage()

    assert len(reads) <= market_module._STARTUP_RECHECK_SYMBOLS
    operational = [symbol for symbol, kind in reads if kind == "operational"]
    assert operational[:2] == eligible  # paper-eligible symbols are read first
    historical_reads = [symbol for symbol, kind in reads if kind == "historical"]
    assert len(historical_reads) == market_module._STARTUP_RECHECK_HISTORICAL_RESERVE  # reserved, not starved
    assert len(operational) == market_module._STARTUP_RECHECK_SYMBOLS - len(historical_reads)


@pytest.mark.asyncio
async def test_postgres_large_historical_gap_does_not_delay_operational_recovery(market_service, monkeypatch):
    import os
    from decimal import Decimal
    from uuid import uuid4

    from sqlalchemy import delete

    from core.config import get_config
    from core.database import Database
    from market.events import CandleClosedEvent, CandleProvenance, CandleQuality
    from storage import repository
    from storage.models import CandleRecord
    from storage.partitions import ensure_partitions_covering

    if os.getenv("DAEVAI_RUN_DB_TESTS") != "1":
        pytest.skip("opt-in PostgreSQL integration")
    service = market_service
    name = "HISTBIG" + uuid4().hex[:10].upper()
    service._symbol_registry._symbols = {name: _make_symbol(name)}
    service.set_priority_symbols_provider(lambda: [name], health_scope=lambda: [name])
    db = Database(get_config().resolved_database_url)
    await db.start()
    service._database = db
    day = 24 * 3_600_000
    start = H
    horizon = start - market_module._OPERATIONAL_HORIZON_MS
    latest = start - 30 * day - MIN  # a 30-day gap: 28 days historical (84 eight-hour reads to scan)

    reads: list[int] = []
    real_get = repository.get_candles

    async def counting_get(session, **kwargs):  # type: ignore[no-untyped-def]
        reads.append(kwargs["end_ms"] - kwargs["start_ms"])
        return await real_get(session, **kwargs)

    monkeypatch.setattr(repository, "get_candles", counting_get)
    events = [
        CandleClosedEvent(
            symbol=name, timeframe="1m", open_time_ms=t, open=Decimal(1), high=Decimal(2), low=Decimal(1),
            close=Decimal(2), volume=Decimal(3), quote_volume=Decimal(6), trade_count=4,
            quality=CandleQuality.COMPLETE, provenance=CandleProvenance.REST_BACKFILL, timestamp_ms=t + MIN,
        )
        for t in range(horizon, start, MIN)
    ]
    try:
        async with db.session() as session:
            await ensure_partitions_covering(session, table="candles", start_ms=horizon, end_ms=start)
            for i in range(0, len(events), 1000):
                await repository.upsert_candles(session, events[i:i + 1000])
        service._current_recovery_windows.clear()
        service._historical_recovery_windows.clear()
        service._older_recovery_deficiencies.clear()
        service._record_older_gap(name, latest, start)
        historical_before = list(service._historical_recovery_windows[name])
        assert historical_before[0][1] - historical_before[0][0] > 27 * day

        # 48 operational hours need 6 eight-hour reads; allow one cycle per read plus slack.
        cycles = 0
        while name in service._current_recovery_windows and cycles < 8:
            await service._recheck_startup_coverage()
            cycles += 1

        assert name not in service._current_recovery_windows and cycles <= 7
        assert name not in service._recovery_priority_unrecovered
        assert (await _health(service, monkeypatch)).healthy is True
        # The historical interval is still unresolved, scanned only on its reserved share of the work.
        assert service._historical_recovery_windows[name] == historical_before
        assert max(reads) <= 2 * market_module._FOUR_HOURS_MS
        assert len(reads) <= 2 * cycles
    finally:
        async with db.session() as session:
            await session.execute(delete(CandleRecord).where(CandleRecord.symbol == name))
        await db.stop()

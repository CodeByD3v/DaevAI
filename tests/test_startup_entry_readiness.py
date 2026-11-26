"""Integrated startup recovery -> paper-entry gate regression coverage."""

from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from core.config import Settings
from core.events import EventBus
from execution.base import CANCELED, EXPIRED, FILLED, LIQUIDATED, STOP, TARGET
from execution.events import PositionClosedEvent
from market.events import (
    CandleClosedEvent,
    CandleProvenance,
    CandleQuality,
    MarkPriceUpdateEvent,
    SymbolsRefreshedEvent,
)
from market.market_service import MarketService
from market.symbols import Symbol
from paper.exchange import PaperConfig, PaperExchange
from paper.service import PaperTradingService
from paper.store import InMemorySignalStore, InMemoryStateStore
from risk.engine import RiskEngine, RiskLimits
from shared.models import Direction, Order
from strategy.base import TradeIntent

HOUR_MS = 3_600_000
MINUTE_MS = 60_000
D = Decimal


class _RecoveryDb:
    @asynccontextmanager
    async def session(self):
        yield object()


class _ImmediateLong:
    name = "immediate_long"
    warmup_bars = 1

    def on_bar(self, symbol: str, bar) -> TradeIntent | None:
        if symbol == "BBBUSDT":
            return TradeIntent(Direction.LONG, bar.close - 5, bar.close + 10, None, 1.0, "startup test")
        return None


def _symbol(name: str) -> Symbol:
    return Symbol(
        name=name, base_asset=name.removesuffix("USDT"), quote_asset="USDT",
        tick_size=D("0.1"), lot_size=D("0.001"), max_leverage=20, is_active=True,
    )


def _candle(symbol: str, open_ms: int, *, provenance: CandleProvenance, timestamp_ms: int) -> CandleClosedEvent:
    return CandleClosedEvent(
        timestamp_ms=timestamp_ms, symbol=symbol, timeframe="1m", open_time_ms=open_ms,
        open=D(100), high=D(101), low=D(99), close=D(100), volume=D(1), quote_volume=D(100), trade_count=1,
        quality=CandleQuality.COMPLETE, expected_count=1, received_count=1, provenance=provenance,
    )


def _hour(symbol: str, open_ms: int, timestamp_ms: int) -> CandleClosedEvent:
    return CandleClosedEvent(
        timestamp_ms=timestamp_ms, symbol=symbol, timeframe="1h", open_time_ms=open_ms,
        open=D(100), high=D(101), low=D(99), close=D(100), volume=D(1), quote_volume=D(100), trade_count=1,
        quality=CandleQuality.COMPLETE, expected_count=1, received_count=1,
        provenance=CandleProvenance.WEBSOCKET,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("cancel_startup", [False, True])
async def test_partial_startup_blocks_only_affected_entries_until_live_coverage(
    monkeypatch: pytest.MonkeyPatch, cancel_startup: bool,
) -> None:
    """A slow/partial handoff cannot order, but it cannot disable a restored stop."""
    for key, value in {
        "BINANCE_API_KEY": "test", "BINANCE_API_SECRET": "test",
        "POSTGRES_USER": "test", "POSTGRES_PASSWORD": "test",
    }.items():
        monkeypatch.setenv(key, value)
    import market.market_service as market_module
    from storage import repository

    now = {"ms": 1_800_000_000_000}
    monkeypatch.setattr(market_module.time, "time", lambda: now["ms"] / 1000)
    bus = EventBus()
    signals = InMemorySignalStore()
    state = InMemoryStateStore()
    exchange = PaperExchange(
        bus, PaperConfig(slippage=D(0), taker_fee=D(0), maker_fee=D(0), latency_ms=0),
        clock_ms=lambda: now["ms"], state_store=state,
    )
    paper = PaperTradingService(
        bus, exchange, _ImmediateLong(), RiskEngine(RiskLimits(leverage=5)), signals,
        timeframe="1h", symbols={"AAAUSDT", "BBBUSDT"}, clock_ms=lambda: now["ms"],
        id_factory=iter(("sig-1", "sig-2")).__next__, require_market_entry_readiness=True,
    )
    await paper.start()
    closed: list[PositionClosedEvent] = []

    async def collect_closed(event: PositionClosedEvent) -> None:
        closed.append(event)

    bus.subscribe(PositionClosedEvent, collect_closed)
    await bus.publish(SymbolsRefreshedEvent(timestamp_ms=now["ms"], symbols=(_symbol("AAAUSDT"), _symbol("BBBUSDT"))))

    # Establish an existing position directly, as if it was restored before
    # this boot. Its stop must remain operational while entry readiness is
    # blocked for both symbols.
    await bus.publish(MarkPriceUpdateEvent(
        timestamp_ms=now["ms"], symbol="AAAUSDT", mark_price=D(100), index_price=D(100), estimated_settle_price=D(100),
    ))
    await exchange.place_order(Order(
        order_id="restored", symbol="AAAUSDT", direction=Direction.LONG, quantity=D(1), order_type="MARKET",
        leverage=5, stop_loss=D(95), take_profit=None,
    ))
    await bus.publish(MarkPriceUpdateEvent(
        timestamp_ms=now["ms"] + 1, symbol="AAAUSDT", mark_price=D(100), index_price=D(100), estimated_settle_price=D(100),
    ))

    # A fresh service/exchange restores the persisted position, without a
    # cached mark from the prior process.
    await paper.stop()
    bus = EventBus()
    exchange = PaperExchange(bus, exchange.config, clock_ms=lambda: now["ms"], state_store=state)
    paper = PaperTradingService(
        bus, exchange, _ImmediateLong(), RiskEngine(RiskLimits(leverage=5)), signals,
        timeframe="1h", clock_ms=lambda: now["ms"],
        id_factory=iter(("sig-1", "sig-2")).__next__, require_market_entry_readiness=True,
    )
    await paper.start()
    bus.subscribe(PositionClosedEvent, collect_closed)
    assert "AAAUSDT" in exchange.ledger.positions
    assert "awaiting current marks" in (await paper.health()).detail

    # Mock only the network transport. The real manager, stream task,
    # reconnect loop, parser and paper handlers all run.
    mark_messages: asyncio.Queue[str] = asyncio.Queue()
    connected: asyncio.Queue[str] = asyncio.Queue()

    class Socket:
        def __init__(self, queue):
            self.queue = queue

        async def __aiter__(self):
            while True:
                message = await self.queue.get()
                yield message
                self.queue.task_done()

    @asynccontextmanager
    async def connect(url, **kwargs):
        await connected.put(url)
        yield Socket(mark_messages if "markPrice" in url else asyncio.Queue())

    monkeypatch.setattr("market.websocket.websockets.connect", connect)

    market = MarketService(bus, Settings(_env_file=None), database=_RecoveryDb())  # type: ignore[arg-type, call-arg]
    symbols = [_symbol("AAAUSDT"), _symbol("BBBUSDT")]
    market._symbol_registry._symbols = {symbol.name: symbol for symbol in symbols}
    market._rest_client.start = AsyncMock()  # type: ignore[method-assign]
    market._symbol_registry.start = AsyncMock()  # type: ignore[method-assign]
    market._scheduler = SimpleNamespace(add_job=Mock(), start=AsyncMock(), stop=AsyncMock())  # type: ignore[assignment]
    monkeypatch.setattr(repository, "get_latest_candle_time", AsyncMock(return_value=None))
    monkeypatch.setattr(repository, "get_candles", AsyncMock(return_value=[]))

    delayed = asyncio.Event()
    initial_request_started = asyncio.Event()
    live_handoff_candle_emitted = False

    async def recovery_get(path: str, params: dict | None = None, weight: int = 1) -> list[list]:
        nonlocal live_handoff_candle_emitted
        assert params is not None
        if market._entry_handoff_started:
            # This models a WebSocket connection that establishes only while
            # the final REST handoff is in flight. It independently proves
            # BBB's current live path even though that REST request fails.
            if not live_handoff_candle_emitted:
                live_handoff_candle_emitted = True
                await bus.publish(_candle(
                    "BBBUSDT", now["ms"] - MINUTE_MS,
                    provenance=CandleProvenance.WEBSOCKET, timestamp_ms=now["ms"],
                ))
            raise TimeoutError("slow venue during handoff")
        initial_request_started.set()
        await delayed.wait()
        return [
            [open_ms, "1", "2", "1", "2", "3", open_ms + 59_999, "6", 4, "1", "2", "0"]
            for open_ms in range(int(params["startTime"]), int(params["endTime"]) + 1, MINUTE_MS)
        ]

    market._rest_client.get = recovery_get  # type: ignore[method-assign]
    startup = asyncio.create_task(market.start())
    await initial_request_started.wait()
    assert "markPrice" in await asyncio.wait_for(connected.get(), 2)
    mark_task = market._ws_manager._mark_price_stream._task
    assert market._ws_manager._groups == []
    assert not market._ws_manager.mark_price_stream_health().healthy

    # A paper decision made while REST recovery is slow is discarded, while
    # the already-open AAA position still exits on its mark-price stop.
    hour_open = now["ms"] // HOUR_MS * HOUR_MS - HOUR_MS
    await bus.publish(_hour("BBBUSDT", hour_open, now["ms"]))
    assert not signals.signals
    for price, timestamp in [("NaN", now["ms"]), ("94", now["ms"] - MINUTE_MS)]:
        await mark_messages.put(json.dumps({"data": [{"s": "AAAUSDT", "p": price, "E": timestamp}]}))
    await asyncio.wait_for(mark_messages.join(), 2)
    assert not closed
    assert not market._ws_manager.mark_price_stream_health().healthy
    await mark_messages.put(json.dumps({"data": [{"s": "AAAUSDT", "p": "94", "E": now["ms"]}]}))
    await asyncio.wait_for(mark_messages.join(), 2)
    assert closed and closed[-1].reason == STOP
    assert market._ws_manager.mark_price_stream_health().healthy
    assert not startup.done() and not signals.signals
    if cancel_startup:
        startup.cancel()
        with pytest.raises(asyncio.CancelledError):
            await startup
        assert mark_task is not None and mark_task.done()
        assert market._ws_manager._mark_price_stream._task is None
        return

    # Let two closes pass while the initial REST request is outstanding so
    # the final handoff has a real interval to reconcile.
    now["ms"] += 2 * MINUTE_MS
    delayed.set()
    await startup
    assert market._ws_manager._mark_price_stream._task is mark_task
    assert len(market._ws_manager._groups) == 1
    assert market._ws_manager._groups[0].stream_count == 4

    # The handoff failed for both symbols, but BBB's complete WebSocket close
    # during the handoff is sufficient current coverage to assess BBB
    # independently. AAA remains explicitly limited, so recovery remains
    # PARTIAL without blocking BBB's eventual entry.
    assert live_handoff_candle_emitted
    assert not signals.signals
    assert "BBBUSDT" not in paper._entry_readiness_blocked
    assert paper._entry_readiness_blocked["AAAUSDT"] == "startup_recovery_limited"
    assert market._recovery_stats["status"] == "PARTIAL"
    eligible_open = hour_open + HOUR_MS
    now["ms"] = eligible_open + HOUR_MS
    await bus.publish(_hour("BBBUSDT", eligible_open, now["ms"]))
    assert signals.signals["sig-1"].symbol == "BBBUSDT"

    # A later verified live close legitimately reassesses AAA as well; this
    # is intentionally not a persisted StreamGap repair.
    await bus.publish(_candle(
        "AAAUSDT", now["ms"] - MINUTE_MS,
        provenance=CandleProvenance.WEBSOCKET, timestamp_ms=now["ms"],
    ))
    assert "AAAUSDT" not in paper._entry_readiness_blocked
    assert market._recovery_stats["status"] == "PARTIAL"
    assert market._recovery_stats["handoff_missing_rows"] == 4
    await market.stop()
    assert mark_task is not None and mark_task.done()
    assert market._ws_manager._groups == []
    market._ws_manager.start_mark_price_stream()
    restarted_task = market._ws_manager._mark_price_stream._task
    market._ws_manager.start_mark_price_stream()
    assert restarted_task is not mark_task
    assert restarted_task is market._ws_manager._mark_price_stream._task
    assert not market._ws_manager.mark_price_stream_health().healthy
    await market._ws_manager.start()
    await market._ws_manager.start()
    assert market._ws_manager._mark_price_stream._task is restarted_task
    assert len(market._ws_manager._groups) == 1
    assert market._ws_manager._groups[0].stream_count == 4
    await market._ws_manager.stop()
    assert restarted_task is not None and restarted_task.done()


@pytest.mark.asyncio
@pytest.mark.parametrize("exit_reason,late_price", [
    (EXPIRED, "101.27"), (STOP, "94.37"), (LIQUIDATED, "70"), (TARGET, "111.27"),
])
async def test_restored_expiry_before_exchange_info_keeps_protection_operational(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, exit_reason: str, late_price: str,
) -> None:
    """Real stream + registry lifecycle, with exchangeInfo delayed at the REST boundary."""
    for key in ("BINANCE_API_KEY", "BINANCE_API_SECRET", "POSTGRES_USER", "POSTGRES_PASSWORD"):
        monkeypatch.setenv(key, "test")
    import market.market_service as market_module

    now = {"ms": 1_800_000_000_000 // HOUR_MS * HOUR_MS}
    monkeypatch.setattr(market_module.time, "time", lambda: now["ms"] / 1000)

    class ExpiringLong:
        name = "expiring_long"
        warmup_bars = 1

        def on_bar(self, symbol, bar):
            stop = 75.0 if exit_reason == LIQUIDATED else 95.0
            return TradeIntent(Direction.LONG, stop, 110.0, 1, 1.0, "persisted expiry")

    state, signals = InMemoryStateStore(), InMemorySignalStore()
    bus = EventBus()
    config = PaperConfig(slippage=D(0), taker_fee=D(0), maker_fee=D(0), latency_ms=0)
    exchange = PaperExchange(bus, config, clock_ms=lambda: now["ms"], state_store=state)
    paper = PaperTradingService(
        bus, exchange, ExpiringLong(), RiskEngine(RiskLimits(leverage=5)), signals,
        timeframe="1h", clock_ms=lambda: now["ms"], id_factory=lambda: "seed",
    )
    await paper.start()
    await bus.publish(SymbolsRefreshedEvent(timestamp_ms=now["ms"], symbols=(_symbol("AAAUSDT"),)))
    mark = MarkPriceUpdateEvent(
        timestamp_ms=now["ms"], symbol="AAAUSDT", mark_price=D(100),
        index_price=D(100), estimated_settle_price=D(100),
    )
    await bus.publish(mark)
    await bus.publish(_hour("AAAUSDT", now["ms"] - HOUR_MS, now["ms"]))
    await bus.publish(mark)
    assert signals.signals["seed"].max_bars == 1
    assert exchange.ledger.positions["AAAUSDT"].meta["max_bars"] == 1
    await paper.stop()

    # Restore an actual strategy-created, persisted expiry after its deadline.
    now["ms"] += 2 * HOUR_MS
    bus = EventBus()
    exchange = PaperExchange(bus, config, clock_ms=lambda: now["ms"], state_store=state)
    paper = PaperTradingService(
        bus, exchange, ExpiringLong(), RiskEngine(RiskLimits(leverage=5)), signals,
        timeframe="1h", clock_ms=lambda: now["ms"], id_factory=lambda: "unexpected-entry",
        require_market_entry_readiness=True,
    )
    await paper.start()
    pos = exchange.ledger.positions["AAAUSDT"]
    assert pos.opened_at_ms + HOUR_MS < now["ms"]
    assert paper._tracked["AAAUSDT"].max_bars == 1
    assert not exchange._specs
    initial_balance = exchange.ledger.balance
    liquidation_price = exchange.ledger.liquidation_price(pos)
    closed: list[PositionClosedEvent] = []

    async def collect(event: PositionClosedEvent) -> None:
        closed.append(event)

    bus.subscribe(PositionClosedEvent, collect)
    messages: asyncio.Queue[str] = asyncio.Queue()
    connected = asyncio.Event()

    class Socket:
        def __init__(self, queue):
            self.queue = queue

        async def __aiter__(self):
            while True:
                yield await self.queue.get()
                self.queue.task_done()

    @asynccontextmanager
    async def connect(url, **kwargs):
        if "markPrice" in url:
            connected.set()
        yield Socket(messages if "markPrice" in url else asyncio.Queue())

    monkeypatch.setattr("market.websocket.websockets.connect", connect)
    market = MarketService(bus, Settings(_env_file=None))  # type: ignore[call-arg]
    market._rest_client.start = AsyncMock()  # type: ignore[method-assign]
    market._scheduler = SimpleNamespace(add_job=Mock(), start=AsyncMock(), stop=AsyncMock())  # type: ignore[assignment]
    metadata_requested, metadata_available = asyncio.Event(), asyncio.Event()

    async def rest_get(path, params=None, weight=1):
        assert path == "/fapi/v1/exchangeInfo"
        metadata_requested.set()
        await metadata_available.wait()
        return {"symbols": [{
            "symbol": "AAAUSDT", "baseAsset": "AAA", "quoteAsset": "USDT", "status": "TRADING",
            "filters": [
                {"filterType": "PRICE_FILTER", "tickSize": "0.1"},
                {"filterType": "LOT_SIZE", "stepSize": "0.001"},
            ],
        }]}

    market._rest_client.get = rest_get  # type: ignore[method-assign]

    async def fresh_mark(price: str) -> None:
        now["ms"] += 1000
        await messages.put(json.dumps({"data": [{"s": "AAAUSDT", "p": price, "E": now["ms"]}]}))
        await asyncio.wait_for(messages.join(), 2)
        # EventBus isolates exceptions: assert against swallowed handler failures too.
        assert not [r for r in caplog.records if r.levelname in {"ERROR", "CRITICAL"}]

    startup = asyncio.create_task(market.start())
    try:
        await asyncio.wait_for(metadata_requested.wait(), 2)
        await asyncio.wait_for(connected.wait(), 2)
        assert not market._symbol_registry.all()
        assert market._ws_manager._groups == []
        await fresh_mark("100")  # queues expiry, but cannot fill without specifications
        expiry = exchange._orders["seed:EXPIRED"]
        await fresh_mark("100")  # formerly raised KeyError before checking protection
        assert not closed and not signals.outcomes
        assert expiry.filled == 0
        assert paper._tracked["AAAUSDT"].closing
        health = await paper.health()
        assert not health.healthy and "orders awaiting symbol specifications: AAAUSDT" in health.detail

        await fresh_mark(late_price)
        assert not startup.done() and not exchange._specs
        if exit_reason == EXPIRED:
            assert not closed and expiry.filled == 0
        else:
            assert len(closed) == 1 and closed[0].reason == exit_reason
            expected_price = {STOP: D(late_price), LIQUIDATED: liquidation_price, TARGET: D(110)}[exit_reason]
            assert closed[0].exit_price == expected_price
            assert expiry.status == CANCELED and expiry.filled == 0

        await bus.publish(_hour("AAAUSDT", now["ms"] // HOUR_MS * HOUR_MS - HOUR_MS, now["ms"]))
        assert set(signals.signals) == {"seed"}
        assert exchange.pending_entry_count() == 0
        metadata_available.set()
        await asyncio.wait_for(startup, 2)
        assert exchange._specs["AAAUSDT"].tick_size == D("0.1")
        assert "orders awaiting symbol specifications" not in (await paper.health()).detail
        assert len(closed) == (0 if exit_reason == EXPIRED else 1)  # metadata cannot execute a cached mark
        await fresh_mark("103.27")
        assert len(closed) == 1 and closed[0].reason == exit_reason
        if exit_reason == EXPIRED:
            assert closed[0].exit_price == D("103.2")  # actual metadata + next live mark
            assert closed[0].timestamp_ms == now["ms"] and expiry.status == FILLED
        balance_after_close = exchange.ledger.balance
        assert balance_after_close == initial_balance + closed[0].net_pnl
        await fresh_mark("94")
        assert len(closed) == 1 and len(signals.outcomes) == 1 and paper.counts["outcomes"] == 1
        assert exchange.ledger.balance == balance_after_close
        assert not exchange._pending["AAAUSDT"] and not exchange.ledger.positions
        assert set(signals.signals) == {"seed"} and exchange.pending_entry_count() == 0
        assert "AAAUSDT" in paper._entry_readiness_blocked
        # A further process restore cannot resurrect the closed position/expiry.
        restored = PaperExchange(EventBus(), config, state_store=state)
        assert await restored.restore() and not restored.ledger.positions
    finally:
        if not startup.done():
            startup.cancel()
            with pytest.raises(asyncio.CancelledError):
                await startup
        await market.stop()
        await paper.stop()

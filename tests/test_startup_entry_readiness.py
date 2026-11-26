"""Integrated startup recovery -> paper-entry gate regression coverage."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from core.config import Settings
from core.events import EventBus
from execution.base import STOP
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
from paper.store import InMemorySignalStore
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
async def test_partial_startup_blocks_only_affected_entries_until_live_coverage(monkeypatch: pytest.MonkeyPatch) -> None:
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
    exchange = PaperExchange(
        bus, PaperConfig(slippage=D(0), taker_fee=D(0), maker_fee=D(0), latency_ms=0),
        clock_ms=lambda: now["ms"],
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

    market = MarketService(bus, Settings(_env_file=None), database=_RecoveryDb())  # type: ignore[arg-type, call-arg]
    symbols = [_symbol("AAAUSDT"), _symbol("BBBUSDT")]
    market._symbol_registry._symbols = {symbol.name: symbol for symbol in symbols}
    market._rest_client.start = AsyncMock()  # type: ignore[method-assign]
    market._symbol_registry.start = AsyncMock()  # type: ignore[method-assign]
    market._ws_manager = SimpleNamespace(subscribe=AsyncMock(), start=AsyncMock(), stop=AsyncMock())  # type: ignore[assignment]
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

    # A paper decision made while REST recovery is slow is discarded, while
    # the already-open AAA position still exits on its mark-price stop.
    hour_open = now["ms"] // HOUR_MS * HOUR_MS - HOUR_MS
    await bus.publish(_hour("BBBUSDT", hour_open, now["ms"]))
    assert not signals.signals
    await bus.publish(MarkPriceUpdateEvent(
        timestamp_ms=now["ms"] + 2, symbol="AAAUSDT", mark_price=D(94), index_price=D(94), estimated_settle_price=D(94),
    ))
    assert closed and closed[-1].reason == STOP

    # Let two closes pass while the initial REST request is outstanding so
    # the final handoff has a real interval to reconcile.
    now["ms"] += 2 * MINUTE_MS
    delayed.set()
    await startup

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
    assert market._recovery_stats["status"] == "RECOVERED"

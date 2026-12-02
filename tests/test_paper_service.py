"""The Strategy -> Risk -> Execution chain against the paper exchange, through the real event bus."""

from __future__ import annotations

import asyncio
from decimal import Decimal

import pytest

from core.events import EventBus
from execution.base import EXPIRED, STOP, TARGET
from execution.events import PositionClosedEvent
from market.events import (
    CandleClosedEvent,
    CandleHistoryRepairedEvent,
    CandleProvenance,
    CandleQuality,
    MarkPriceUpdateEvent,
    SymbolEntryReadinessEvent,
    SymbolsRefreshedEvent,
)
from paper.exchange import PaperConfig, PaperExchange
from paper.service import PaperTradingService
from paper.store import (
    SIGNAL_INVALID,
    SIGNAL_ORDERED,
    SIGNAL_REJECTED,
    SIGNAL_SKIPPED,
    SOURCE_PAPER,
    InMemorySignalStore,
    InMemoryStateStore,
)
from risk.engine import RiskEngine, RiskLimits
from shared.models import Direction, Symbol
from strategy.base import Bar, TradeIntent

D = Decimal
H = 3_600_000
T0 = 1_800_000_000_000 // H * H


class Scripted:
    name = "scripted"
    warmup_bars = 1

    def __init__(self, script: dict[tuple[str, int], TradeIntent] | None = None) -> None:
        self.script = script or {}
        self.seen: list[tuple[str, int]] = []

    def on_bar(self, symbol: str, bar: Bar) -> TradeIntent | None:
        self.seen.append((symbol, bar.open_time_ms))
        return self.script.get((symbol, (bar.open_time_ms - T0) // H))

    def reset(self, symbol: str) -> None:
        pass


def spec(name: str) -> Symbol:
    return Symbol(name=name, base_asset=name[:3], quote_asset="USDT", tick_size=D("0.01"), lot_size=D("0.001"),
                  max_leverage=20)


def long_intent(stop=95.0, target=110.0, max_bars=120, direction=Direction.LONG) -> TradeIntent:
    return TradeIntent(direction, stop, target, max_bars, 1.0, "test")


def candle_event(
    symbol: str, open_ms: int, close: float, *, quality=CandleQuality.COMPLETE,
    provenance=CandleProvenance.WEBSOCKET, recovered: bool = False, timestamp_ms: int | None = None,
) -> CandleClosedEvent:
    price = D(str(close))
    return CandleClosedEvent(
        timestamp_ms=open_ms + H if timestamp_ms is None else timestamp_ms,
        symbol=symbol, timeframe="1h", open_time_ms=open_ms,
        open=price, high=price, low=price, close=price, volume=D(1), quote_volume=D(1), trade_count=1,
        quality=quality, expected_count=1, received_count=1, provenance=provenance, recovered=recovered,
    )


class World:
    def __init__(self, script, symbols=("AAAUSDT",), *, config=None, allowed=None, store=None, limits=None) -> None:
        self.t = T0
        self.bus = EventBus()
        cfg = config or PaperConfig(slippage=D(0), taker_fee=D(0), maker_fee=D(0), latency_ms=0)
        self.state = store or InMemoryStateStore()
        self.exchange = PaperExchange(self.bus, cfg, clock_ms=lambda: self.t, state_store=self.state)
        self.signals = InMemorySignalStore()
        self.strategy = Scripted(script)
        self.service = PaperTradingService(
            self.bus, self.exchange, self.strategy, RiskEngine(limits or RiskLimits(leverage=5)), self.signals,
            timeframe="1h", symbols=allowed, id_factory=self._ids().__next__, clock_ms=lambda: self.t,
        )
        self.symbols = symbols
        self.closed: list[PositionClosedEvent] = []

    @staticmethod
    def _ids():
        n = 0
        while True:
            n += 1
            yield f"sig{n}"

    async def start(self) -> None:
        await self.service.start()
        self.bus.subscribe(PositionClosedEvent, self._collect)
        await self.bus.publish(SymbolsRefreshedEvent(timestamp_ms=self.t, symbols=tuple(spec(s) for s in self.symbols)))

    async def _collect(self, e: PositionClosedEvent) -> None:
        self.closed.append(e)

    async def price(self, symbol: str, price: float, dt_ms: int = 1000) -> None:
        self.t += dt_ms
        await self.bus.publish(MarkPriceUpdateEvent(
            timestamp_ms=self.t, symbol=symbol, mark_price=D(str(price)), index_price=D(str(price)),
            estimated_settle_price=D(str(price)),
        ))

    async def candle(self, symbol: str, i: int, close: float) -> None:
        self.t = T0 + (i + 1) * H            # the bar closes at the start of the next hour
        c = D(str(close))
        await self.bus.publish(CandleClosedEvent(
            timestamp_ms=self.t, symbol=symbol, timeframe="1h", open_time_ms=T0 + i * H, open=c, high=c, low=c,
            close=c, volume=D(1), quote_volume=D(1), trade_count=1, quality=CandleQuality.COMPLETE,
            expected_count=1, received_count=1, provenance=CandleProvenance.WEBSOCKET,
        ))


async def test_signal_flows_to_a_filled_trade_and_a_recorded_outcome():
    w = World({("AAAUSDT", 0): long_intent()})
    await w.start()
    await w.price("AAAUSDT", 100)
    await w.candle("AAAUSDT", 0, 100)                     # strategy signals on the closed bar
    sig = w.signals.signals["sig1"]
    assert sig.status == SIGNAL_ORDERED and sig.stop_loss == D("95.00")
    assert sig.expiry_ms == sig.created_ms + 120 * H
    assert sig.created_ms == T0 + H and sig.ref_price == D("100")
    await w.price("AAAUSDT", 100)                         # the order fills on the next price
    assert w.exchange.ledger.positions["AAAUSDT"].quantity == D("20")     # 1% of 10 000 / 5 stop distance
    await w.price("AAAUSDT", 111)                         # target
    out = w.signals.outcomes["sig1"]
    assert out.outcome == TARGET and out.verification_source == SOURCE_PAPER
    assert out.exit_price == D("110") and out.r_multiple == pytest.approx(2.0)
    assert out.net_pnl == D("200")
    assert not w.service._tracked


async def test_stop_outcome_scores_minus_one_r():
    w = World({("AAAUSDT", 0): long_intent()})
    await w.start()
    await w.price("AAAUSDT", 100)
    await w.candle("AAAUSDT", 0, 100)
    await w.price("AAAUSDT", 100)
    await w.price("AAAUSDT", 94)
    out = w.signals.outcomes["sig1"]
    assert out.outcome == STOP and out.r_multiple == pytest.approx(-1.2)   # gapped through the stop to 94


async def test_expiry_closes_at_the_close_of_the_nth_bar_after_entry():
    w = World({("AAAUSDT", 0): long_intent(target=1_000.0, max_bars=2)})
    await w.start()
    await w.price("AAAUSDT", 100)
    await w.candle("AAAUSDT", 0, 100)
    await w.price("AAAUSDT", 100)
    await w.candle("AAAUSDT", 1, 101)                     # bar 1 held
    assert not w.closed
    await w.price("AAAUSDT", 102)
    await w.candle("AAAUSDT", 2, 102)                     # bar 2 held -> expire
    await w.price("AAAUSDT", 102)
    await w.price("AAAUSDT", 102)                         # next live mark fills the latency-aware exit
    assert [c.reason for c in w.closed] == [EXPIRED]
    assert w.signals.outcomes["sig1"].outcome == EXPIRED


async def test_a_second_signal_in_an_open_symbol_is_recorded_as_skipped():
    w = World({("AAAUSDT", 0): long_intent(target=1_000.0), ("AAAUSDT", 1): long_intent(target=1_000.0)})
    await w.start()
    await w.price("AAAUSDT", 100)
    await w.candle("AAAUSDT", 0, 100)
    await w.price("AAAUSDT", 100)
    await w.candle("AAAUSDT", 1, 101)
    sig2 = w.signals.signals["sig2"]
    assert sig2.status == SIGNAL_SKIPPED and sig2.reason == "position_open"
    assert "sig2" not in w.signals.outcomes
    assert [s.signal_id for s in await w.signals.unresolved_signals()] == ["sig2"]


async def test_invalid_intent_is_recorded_with_its_reason():
    w = World({("AAAUSDT", 0): long_intent(stop=101.0)})  # stop on the wrong side of the price
    await w.start()
    await w.price("AAAUSDT", 100)
    await w.candle("AAAUSDT", 0, 100)
    sig = w.signals.signals["sig1"]
    assert sig.status == SIGNAL_INVALID and sig.reason == "invalid_stop"
    assert not w.exchange.ledger.positions


@pytest.mark.parametrize(("direction", "stop", "target", "expiry", "reason"), [
    ("SIDEWAYS", 105.0, 90.0, 3, "invalid_direction"),
    ("SHORT", 105.0, 90.0, 3, "invalid_direction"),
    (Direction.LONG, "95", 110.0, 3, "invalid_stop"),
    (Direction.LONG, 95.0, object(), 3, "invalid_target"),
    (Direction.LONG, float("-inf"), 110.0, 3, "invalid_stop"),
    (Direction.LONG, None, 110.0, 3, "invalid_stop"),
    (Direction.LONG, float("nan"), 110.0, 3, "invalid_stop"),
    (Direction.LONG, 0.0, 110.0, 3, "invalid_stop"),
    (Direction.LONG, 101.0, 110.0, 3, "invalid_stop"),
    (Direction.SHORT, 95.0, 90.0, 3, "invalid_stop"),
    (Direction.LONG, 95.0, None, 3, "invalid_target"),
    (Direction.LONG, 95.0, float("inf"), 3, "invalid_target"),
    (Direction.SHORT, 105.0, 110.0, 3, "invalid_target"),
    (Direction.LONG, 95.0, 110.0, None, "invalid_expiry"),
    (Direction.LONG, 95.0, 110.0, 0, "invalid_expiry"),
    (Direction.LONG, 95.0, 110.0, -1, "invalid_expiry"),
    (Direction.LONG, 95.0, 110.0, True, "invalid_expiry"),
    (Direction.LONG, 95.0, 110.0, 1.5, "invalid_expiry"),
])
async def test_backtest_and_paper_reject_the_same_invalid_intent(direction, stop, target, expiry, reason):
    from unittest.mock import AsyncMock

    from backtest.engine import Backtester
    from backtest.models import BacktestConfig

    symbol = "AAAUSDT"
    script = {(symbol, 0): TradeIntent(direction, stop, target, expiry)}
    w = World(script)
    submit = AsyncMock()
    w.exchange.place_order = submit
    await w.start()
    await w.price(symbol, 100)
    await w.candle(symbol, 0, 100)
    submit.assert_not_awaited()
    assert w.service.counts[f"rejected_{reason}"] == 1
    # A wrong-side stop cannot become valid because the next bar gaps higher.
    bars = [Bar(T0, 100, 100, 100, 100, 1), Bar(T0 + H, 102, 102, 102, 102, 1)]
    result = Backtester(BacktestConfig(slippage=0), Scripted(script)).run({symbol: bars})
    assert not result.trades and result.skipped == {reason: 1}


async def test_rounded_stop_at_entry_is_rejected_before_order_submission():
    from unittest.mock import AsyncMock

    w = World({("AAAUSDT", 0): long_intent(stop=99.999)})
    submit = AsyncMock()
    w.exchange.place_order = submit
    await w.start()
    await w.price("AAAUSDT", 100)
    await w.candle("AAAUSDT", 0, 100)
    submit.assert_not_awaited()
    assert w.signals.signals["sig1"].reason == "invalid_stop"


async def test_rounded_target_at_entry_is_rejected_before_order_submission():
    w = World({("AAAUSDT", 0): long_intent(target=100.001)})
    await w.start()
    await w.price("AAAUSDT", 100)
    await w.candle("AAAUSDT", 0, 100)
    assert w.signals.signals["sig1"].reason == "invalid_target"
    assert not w.exchange.pending_entry_count()


async def test_malformed_entry_price_rejects_before_decimal_conversion_or_slippage():
    from backtest.engine import Backtester
    from backtest.models import BacktestConfig

    w = World({})
    await w.start()
    await w.service._act_on_intent("AAAUSDT", Bar(T0, 100, 100, 100, "bad", 1), long_intent())
    assert w.service.counts["rejected_invalid_entry"] == 1 and not w.signals.signals
    script = {("AAAUSDT", 0): long_intent()}
    bars = [Bar(T0, 100, 100, 100, 100, 1), Bar(T0 + H, "bad", 100, 100, 100, 1)]
    result = Backtester(BacktestConfig(), Scripted(script)).run({"AAAUSDT": bars})
    assert not result.trades and result.skipped == {"invalid_entry": 1}


async def test_partial_fill_save_failure_cancels_remainder_even_if_nested_retry_succeeds():
    class Store(InMemoryStateStore):
        writes = 0

        async def save(self, data):
            self.writes += 1
            if self.writes == 1:
                raise OSError("first fill bookkeeping save fails")
            await super().save(data)

    store = Store()
    w = World({("AAAUSDT", 0): long_intent(max_bars=2)}, store=store,
              config=PaperConfig(latency_ms=0, fill_chunk_notional=D(250)))
    await w.start()
    await w.price("AAAUSDT", 100)
    await w.candle("AAAUSDT", 0, 100)
    await w.price("AAAUSDT", 100)
    assert w.exchange.persist_ok  # the latest snapshot was successfully retried
    assert w.exchange.pending_entry_count() == 0
    assert w.service._tracked["AAAUSDT"].filled
    assert w.signals.signals["sig1"].status == SIGNAL_ORDERED
    await w.price("AAAUSDT", 100)
    assert w.exchange.ledger.positions["AAAUSDT"].quantity == D("2.5")
    assert store.data is not None and store.data["positions"][0]["meta"]["max_bars"] == 2
    await w.price("AAAUSDT", 94)
    assert w.signals.outcomes["sig1"].outcome == STOP


@pytest.mark.parametrize(("direction", "stop", "target", "price", "reason"), [
    (Direction.LONG, 95.0, 110.0, 94.99, "invalid_stop"),
    (Direction.SHORT, 105.0, 90.0, 105.01, "invalid_stop"),
    (Direction.LONG, 95.0, 110.0, 111.0, "invalid_target"),
    (Direction.SHORT, 105.0, 90.0, 89.0, "invalid_target"),
])
async def test_gap_across_protection_rejects_paper_fill_and_backtest_open(direction, stop, target, price, reason):
    from backtest.engine import Backtester
    from backtest.models import BacktestConfig

    symbol = "AAAUSDT"
    script = {(symbol, 0): long_intent(direction=direction, stop=stop, target=target)}
    w = World(script, config=PaperConfig(slippage=D("0.0005"), latency_ms=0))
    await w.start()
    await w.price(symbol, 100)
    await w.candle(symbol, 0, 100)
    assert w.exchange.pending_entry_count() == 1
    # For the stop cases slippage alone would hide the breach.
    await w.price(symbol, price)
    assert not w.exchange.ledger.positions and not w.closed
    assert w.signals.signals["sig1"].reason == reason
    # These are valid strategy candidates rejected at execution, not malformed intents.
    assert [s.signal_id for s in await w.signals.unresolved_signals()] == ["sig1"]
    bars = [Bar(T0, 100, 100, 100, 100, 1), Bar(T0 + H, price, price, price, price, 1)]
    result = Backtester(BacktestConfig(slippage=0.0005), Scripted(script)).run({symbol: bars})
    assert not result.trades and result.skipped == {reason: 1}


async def test_valid_short_intent_can_open_and_take_profit():
    w = World({("AAAUSDT", 0): long_intent(direction=Direction.SHORT, stop=105.0, target=90.0)})
    await w.start()
    await w.price("AAAUSDT", 100)
    await w.candle("AAAUSDT", 0, 100)
    await w.price("AAAUSDT", 100)
    assert w.exchange.ledger.positions["AAAUSDT"].direction is Direction.SHORT
    await w.price("AAAUSDT", 89)
    assert w.signals.outcomes["sig1"].outcome == TARGET


@pytest.mark.parametrize(("target", "max_bars"), [(None, None), (D(110), None), (None, 2)])
async def test_legacy_position_restores_and_remains_protected_with_optional_fields(target, max_bars):
    store = InMemoryStateStore()
    seed = World({}, store=store)
    seed.exchange.ledger.apply_entry_fill(
        symbol="AAAUSDT", direction=Direction.LONG, quantity=D(1), price=D(100), fee=D(0), leverage=5,
        ts_ms=seed.t - 1, stop_loss=D(95), take_profit=target, tag="legacy", meta={"max_bars": max_bars},
    )
    await seed.exchange.persist()
    boot = World({}, store=store)
    await boot.start()
    assert boot.exchange.ledger.positions["AAAUSDT"].take_profit == target
    assert boot.service._tracked["AAAUSDT"].max_bars == max_bars
    await boot.price("AAAUSDT", 94)
    assert boot.signals.outcomes["legacy"].outcome == STOP


async def test_max_positions_limit_is_enforced():
    script = {(s, 0): long_intent(target=1_000.0) for s in ("AAAUSDT", "BBBUSDT")}
    w = World(script, ("AAAUSDT", "BBBUSDT"), limits=RiskLimits(leverage=5, max_positions=1))
    await w.start()
    for s in ("AAAUSDT", "BBBUSDT"):
        await w.price(s, 100)
    await w.candle("AAAUSDT", 0, 100)
    await w.price("AAAUSDT", 100)
    await w.candle("BBBUSDT", 0, 100)
    assert w.signals.signals["sig2"].reason == "max_positions"


async def test_exchange_rejection_is_recorded_and_clears_tracking():
    w = World({("AAAUSDT", 0): long_intent()})
    await w.start()                                       # no price yet: the exchange has no market data
    await w.candle("AAAUSDT", 0, 100)
    sig = w.signals.signals["sig1"]
    assert sig.status == SIGNAL_REJECTED and sig.reason == "no_market_data"
    assert not w.service._tracked


async def test_only_the_configured_timeframe_and_symbols_reach_the_strategy():
    w = World({}, ("AAAUSDT", "BBBUSDT"), allowed={"AAAUSDT"})
    await w.start()
    await w.candle("AAAUSDT", 0, 100)
    await w.candle("BBBUSDT", 0, 100)
    c = D(100)
    await w.bus.publish(CandleClosedEvent(
        timestamp_ms=w.t, symbol="AAAUSDT", timeframe="4h", open_time_ms=T0, open=c, high=c, low=c, close=c,
        volume=c, quote_volume=c, trade_count=1, quality=CandleQuality.COMPLETE,
    ))
    assert w.strategy.seen == [("AAAUSDT", T0)]


async def test_restart_restores_positions_and_keeps_counting_bars():
    store = InMemoryStateStore()
    w = World({("AAAUSDT", 0): long_intent(target=1_000.0, max_bars=3)}, store=store)
    await w.start()
    await w.price("AAAUSDT", 100)
    await w.candle("AAAUSDT", 0, 100)
    await w.price("AAAUSDT", 100)
    await w.candle("AAAUSDT", 1, 100)                     # 1 bar held, saved with the ledger
    assert w.exchange.ledger.positions["AAAUSDT"].meta["last_accounted_bar_open_ms"] == T0 + H

    w2 = World({}, store=store)
    w2.t = w.t
    await w2.start()                                      # a fresh process restores from the store
    tr = w2.service._tracked["AAAUSDT"]
    assert tr.signal_id == "sig1" and tr.bars_held == 1 and tr.max_bars == 3 and tr.filled
    await w2.bus.publish(candle_event(
        "AAAUSDT", T0 + H, 100, provenance=CandleProvenance.REST_BACKFILL, recovered=True,
        timestamp_ms=T0 + 2 * H,
    ))
    assert tr.bars_held == 1 and tr.last_accounted_bar_open_ms == T0 + H
    await w2.price("AAAUSDT", 100)
    await w2.candle("AAAUSDT", 2, 100)
    assert tr.bars_held == 2
    w3 = World({}, store=store)
    w3.t = w2.t
    await w3.start()
    tr3 = w3.service._tracked["AAAUSDT"]
    assert tr3.bars_held == 2 and tr3.last_accounted_bar_open_ms == T0 + 2 * H
    for open_ms in (T0 + H, T0 + 2 * H):
        await w3.bus.publish(candle_event(
            "AAAUSDT", open_ms, 100, provenance=CandleProvenance.REST_BACKFILL, recovered=True,
            timestamp_ms=T0 + 3 * H,
        ))
    assert tr3.bars_held == 2
    await w3.candle("AAAUSDT", 3, 100)                    # third accounted bar
    await w3.price("AAAUSDT", 100)
    await w3.price("AAAUSDT", 100)
    assert [c.reason for c in w3.closed] == [EXPIRED]


async def test_warm_up_feeds_the_strategy_without_trading():
    w = World({("AAAUSDT", 0): long_intent()})
    await w.start()
    w.service.warm_up({"AAAUSDT": [Bar(T0, 100, 100, 100, 100, 1.0)]})
    assert w.strategy.seen == [("AAAUSDT", T0)]
    assert not w.signals.signals and not w.exchange.ledger.positions


@pytest.mark.parametrize("quality", [CandleQuality.UNKNOWN, CandleQuality.INCOMPLETE])
async def test_unknown_or_incomplete_candle_is_rejected_before_strategy(quality):
    w = World({("AAAUSDT", 0): long_intent()})
    await w.start()
    await w.price("AAAUSDT", 100)
    await w.bus.publish(CandleClosedEvent(
        timestamp_ms=T0 + H, symbol="AAAUSDT", timeframe="1h", open_time_ms=T0,
        open=D(100), high=D(100), low=D(100), close=D(100), volume=D(1), quote_volume=D(1),
        trade_count=1, quality=quality,
    ))
    assert not w.strategy.seen
    assert not w.signals.signals
    assert w.service.counts["rejected_data_quality"] == 1


async def test_recovered_signal_intent_is_discarded_and_duplicate_bar_runs_once():
    w = World({("AAAUSDT", 0): long_intent()})
    await w.start()
    await w.price("AAAUSDT", 100)
    recovered = CandleClosedEvent(
        timestamp_ms=T0 + H, symbol="AAAUSDT", timeframe="1h", open_time_ms=T0,
        open=D(100), high=D(100), low=D(100), close=D(100), volume=D(1), quote_volume=D(1),
        trade_count=1, quality=CandleQuality.COMPLETE, expected_count=1, received_count=1,
        provenance=CandleProvenance.REST_BACKFILL, recovered=True,
    )
    await w.bus.publish(recovered)
    assert w.strategy.seen == [("AAAUSDT", T0)]
    assert w.service.counts["recovered_intents_discarded"] == 1
    assert not w.signals.signals and not w.exchange.ledger.positions

    await w.bus.publish(recovered.model_copy(update={"provenance": CandleProvenance.WEBSOCKET, "recovered": False}))
    assert len(w.strategy.seen) == 1
    assert not w.signals.signals


async def test_stale_complete_observation_updates_strategy_but_cannot_create_an_entry():
    w = World({("AAAUSDT", 0): long_intent()})
    w.service._max_entry_age_ms = 30_000
    await w.start()
    w.t = T0 + H + 60_000
    await w.bus.publish(candle_event("AAAUSDT", T0, 100, timestamp_ms=T0 + H))
    assert w.strategy.seen == [("AAAUSDT", T0)]
    assert not w.signals.signals
    assert w.service.counts["stale_complete_events"] == 1
    assert w.service.counts["stale_complete_intents_discarded"] == 1


async def test_delayed_recovered_observation_rebuilds_state_without_authorizing_entry():
    w = World({("AAAUSDT", 0): long_intent()})
    await w.start()
    w.t = T0 + 11 * H
    await w.bus.publish(candle_event(
        "AAAUSDT", T0, 100, provenance=CandleProvenance.REST_BACKFILL,
        recovered=True, timestamp_ms=T0 + H,
    ))
    assert w.strategy.seen == [("AAAUSDT", T0)]
    assert w.service.counts["recovered_intents_discarded"] == 1
    assert not w.signals.signals


async def test_strategy_stays_degraded_until_contiguous_post_gap_warmup():
    w = World({("AAAUSDT", 5): long_intent()})
    w.strategy.warmup_bars = 3
    await w.start()
    await w.price("AAAUSDT", 100)
    await w.candle("AAAUSDT", 0, 100)
    await w.candle("AAAUSDT", 1, 100)
    assert not (await w.service.health()).healthy
    await w.bus.publish(candle_event(
        "AAAUSDT", T0 + 2 * H, 100, quality=CandleQuality.UNKNOWN,
        timestamp_ms=T0 + 3 * H,
    ))
    assert not (await w.service.health()).healthy
    for i in (3, 4):
        await w.candle("AAAUSDT", i, 100)
        assert not (await w.service.health()).healthy
    await w.candle("AAAUSDT", 5, 100)
    assert (await w.service.health()).healthy
    assert w.signals.signals["sig1"].status == SIGNAL_ORDERED


async def test_open_position_expiry_is_counted_after_symbol_leaves_entry_universe():
    w = World({("AAAUSDT", 0): long_intent(target=1_000.0, max_bars=1)}, allowed={"AAAUSDT"})
    await w.start()
    await w.price("AAAUSDT", 100)
    await w.candle("AAAUSDT", 0, 100)
    await w.price("AAAUSDT", 100)
    assert "AAAUSDT" in w.exchange.ledger.positions

    w.service.restrict_to(frozenset())
    await w.candle("AAAUSDT", 1, 101)
    await w.price("AAAUSDT", 101)
    await w.price("AAAUSDT", 101)
    assert [closed.reason for closed in w.closed] == [EXPIRED]
    assert "AAAUSDT" not in w.exchange.ledger.positions


@pytest.mark.parametrize("quality", [CandleQuality.UNKNOWN, CandleQuality.INCOMPLETE])
async def test_bad_quality_bar_counts_existing_position_but_expiry_waits_for_a_valid_mark(quality):
    w = World({("AAAUSDT", 0): long_intent(target=1_000.0, max_bars=1)}, allowed={"AAAUSDT"})
    await w.start()
    await w.price("AAAUSDT", 100)
    await w.candle("AAAUSDT", 0, 100)
    await w.price("AAAUSDT", 100)
    w.service.restrict_to(frozenset())
    w.t = T0 + 2 * H
    await w.bus.publish(candle_event(
        "AAAUSDT", T0 + H, 101, quality=quality, timestamp_ms=T0 + 2 * H,
    ))
    tracked = w.service._tracked["AAAUSDT"]
    assert tracked.bars_held == 1 and tracked.last_accounted_bar_open_ms == T0 + H
    assert not w.closed and "AAAUSDT" in w.exchange.ledger.positions
    await w.price("AAAUSDT", 101)
    assert not w.closed and tracked.closing
    await w.price("AAAUSDT", 101)
    assert [closed.reason for closed in w.closed] == [EXPIRED]


async def test_position_expiry_uses_mark_clock_when_no_candles_arrive():
    w = World({("AAAUSDT", 0): long_intent(target=1_000.0, max_bars=1)})
    await w.start()
    await w.price("AAAUSDT", 100)
    await w.candle("AAAUSDT", 0, 100)
    await w.price("AAAUSDT", 100)
    pos = w.exchange.ledger.positions["AAAUSDT"]
    due_ms = pos.opened_at_ms + H
    w.t = due_ms - 1_000
    await w.price("AAAUSDT", 100)
    assert not w.closed
    await w.price("AAAUSDT", 100)
    await w.price("AAAUSDT", 100)
    assert [closed.reason for closed in w.closed] == [EXPIRED]


async def test_expiry_health_degrades_until_a_fresh_post_deadline_mark_arrives():
    w = World({("AAAUSDT", 0): long_intent(target=1_000.0, max_bars=1)})
    await w.start()
    await w.price("AAAUSDT", 100)
    await w.candle("AAAUSDT", 0, 100)
    await w.price("AAAUSDT", 100)
    pos = w.exchange.ledger.positions["AAAUSDT"]
    due_ms = pos.opened_at_ms + H
    w.t = due_ms + 60_000
    await w.bus.publish(MarkPriceUpdateEvent(
        timestamp_ms=due_ms, symbol="AAAUSDT", mark_price=D(100), index_price=D(100),
        estimated_settle_price=D(100),
    ))
    health = await w.service.health()
    assert not health.healthy and "expiry awaiting a fresh post-deadline mark" in health.detail
    assert not w.service._tracked["AAAUSDT"].closing


async def test_legacy_restored_position_uses_a_conservative_non_replaying_cursor():
    store = InMemoryStateStore()
    w = World({("AAAUSDT", 0): long_intent(target=1_000.0, max_bars=3)}, store=store)
    await w.start()
    await w.price("AAAUSDT", 100)
    await w.candle("AAAUSDT", 0, 100)
    await w.price("AAAUSDT", 100)
    await w.candle("AAAUSDT", 1, 100)
    pos = w.exchange.ledger.positions["AAAUSDT"]
    pos.meta.pop("last_accounted_bar_open_ms")
    await w.exchange.persist()

    restored = World({}, store=store)
    restored.t = w.t

    async def loader():
        return {"AAAUSDT": [Bar(T0 + i * H, 100, 100, 100, 100, 1.0) for i in range(2)]}

    restored.service._warmup_loader = loader
    await restored.start()
    tracked = restored.service._tracked["AAAUSDT"]
    assert tracked.bars_held == 1 and tracked.last_accounted_bar_open_ms == T0 + H
    assert restored.exchange.ledger.positions["AAAUSDT"].meta["last_accounted_bar_open_ms"] == T0 + H
    await restored.bus.publish(candle_event(
        "AAAUSDT", T0 + H, 100, provenance=CandleProvenance.REST_BACKFILL, recovered=True,
        timestamp_ms=T0 + 2 * H,
    ))
    assert tracked.bars_held == 1


@pytest.mark.parametrize(("exit_price", "reason"), [(112.0, TARGET), (93.0, STOP)])
async def test_paper_trade_matches_its_backtest_twin(exit_price, reason):
    """Same costs, same price path: the paper exchange and the backtester must book the same trade."""
    from backtest.engine import Backtester
    from backtest.models import BacktestConfig

    costs = {"slippage": 0.0005, "taker_fee": 0.0005, "maker_fee": 0.0002}
    cfg = PaperConfig(
        slippage=D("0.0005"), taker_fee=D("0.0005"), maker_fee=D("0.0002"), latency_ms=0,
    )
    w = World({("AAAUSDT", 0): long_intent(stop=95.0, target=110.0)}, config=cfg)
    await w.start()
    await w.price("AAAUSDT", 100)
    await w.candle("AAAUSDT", 0, 100)
    await w.price("AAAUSDT", 100)                         # entry fills here
    await w.price("AAAUSDT", exit_price)
    paper = w.closed[0]
    assert paper.reason == reason

    def b(i: int, o: float, h: float, low: float, c: float) -> Bar:
        return Bar(T0 + i * H, o, h, low, c, 1.0)

    bars = [b(0, 100, 100, 100, 100), b(1, 100, 101, 99, 100), b(2, exit_price, max(exit_price, 100), min(exit_price, 100), exit_price)]
    bt_cfg = BacktestConfig(
        leverage=5.0, assumed_funding_8h=0.0, risk_per_trade=0.01, **costs,
    )
    result = Backtester(bt_cfg, Scripted({("AAAUSDT", 0): long_intent(stop=95.0, target=110.0)})).run({"AAAUSDT": bars})
    twin = result.trades[0]
    assert twin.exit_reason == reason
    # Two known, documented differences: the paper service sizes on the signal bar's close (the fill price is
    # not known yet) while the backtester sizes on its slipped entry, and the paper exchange rounds fills to
    # the tick size. So compare per unit and per R, with tolerances of one tick and one percent.
    assert float(paper.entry_price) == pytest.approx(twin.entry_price, abs=0.01)
    assert float(paper.exit_price) == pytest.approx(twin.exit_price, abs=0.01)
    assert float(paper.net_pnl / paper.quantity) == pytest.approx(twin.net_pnl / twin.quantity, abs=0.03)
    assert float(paper.quantity) == pytest.approx(twin.quantity, rel=0.02)
    risk = float(paper.quantity) * (float(paper.entry_price) - 95.0)
    assert float(paper.net_pnl) / risk == pytest.approx(twin.r_multiple, abs=0.03)


async def test_order_lost_in_a_restart_is_marked_so_candles_can_judge_it():
    from paper.store import SIGNAL_LOST

    w = World({("AAAUSDT", 0): long_intent()})
    await w.start()
    await w.price("AAAUSDT", 100)
    await w.candle("AAAUSDT", 0, 100)                     # order placed, entry still pending
    assert w.signals.signals["sig1"].status == SIGNAL_ORDERED

    w2 = World({}, store=w.state)                         # restart: the pending order is gone
    w2.signals = w.signals
    w2.service._store = w.signals
    await w2.start()
    row = w.signals.signals["sig1"]
    assert (row.status, row.reason) == (SIGNAL_LOST, "lost_on_restart")
    assert [s.signal_id for s in await w.signals.unresolved_signals()] == ["sig1"]


async def test_warm_up_runs_inside_start_before_anything_else():
    w = World({})
    loaded = []

    async def loader():
        loaded.append(1)
        return {"AAAUSDT": [Bar(T0, 100, 100, 100, 100, 1.0)]}

    w.service._warmup_loader = loader
    await w.service.start()
    assert loaded == [1] and w.strategy.seen == [("AAAUSDT", T0)]


async def test_health_goes_red_when_state_saving_fails():
    w = World({})
    await w.start()
    assert (await w.service.health()).healthy
    w.exchange.persist_ok = False
    assert not (await w.service.health()).healthy


async def test_persistence_retry_times_out_and_shutdown_cancels_active_attempt(monkeypatch):
    import paper.service as paper_module

    monkeypatch.setattr(paper_module, "_PERSIST_RETRY_INTERVAL_S", 0.02)
    monkeypatch.setattr(paper_module, "_PERSIST_RETRY_MAX_INTERVAL_S", 0.04)
    monkeypatch.setattr(paper_module, "_PERSIST_RETRY_TIMEOUT_S", 0.05)

    class Store(InMemoryStateStore):
        def __init__(self) -> None:
            super().__init__()
            self.fail_next = False
            self.stall = False
            self.writes = 0
            self.attempts = 0
            self.canceled = 0
            self.second_attempt = asyncio.Event()

        async def save(self, data):
            self.writes += 1
            if self.fail_next:
                self.fail_next, self.stall = False, True
                raise OSError("close snapshot failed")
            if self.stall:
                self.attempts += 1
                if self.attempts == 2:
                    self.second_attempt.set()
                try:
                    await asyncio.Future()
                finally:
                    self.canceled += 1
            await super().save(data)

    store = Store()
    w = World({("AAAUSDT", 0): long_intent()}, store=store)
    try:
        await w.start()
        await w.price("AAAUSDT", 100)
        await w.candle("AAAUSDT", 0, 100)
        await w.price("AAAUSDT", 100)
        writes = store.writes
        await asyncio.sleep(0.06)
        assert store.writes == writes  # healthy ticks never write
        store.fail_next = True
        await w.price("AAAUSDT", 94)
        revision = w.exchange._ledger_revision
        await asyncio.wait_for(store.second_attempt.wait(), 2)
        assert store.canceled == 1 and not w.exchange.persist_ok
        assert w.exchange.stats["persistence_failures"] == 2
        task = w.service._persistence_retry_task
        await asyncio.wait_for(w.service.stop(), 2)
        assert task is not None and task.cancelled() and store.canceled == 2
        assert w.exchange._ledger_revision == revision
    finally:
        await w.service.stop()


async def test_a_burst_of_signals_from_one_candle_close_respects_the_position_cap():
    syms = tuple(f"S{i:02d}USDT" for i in range(12))
    w = World({(s, 0): long_intent() for s in syms}, symbols=syms, limits=RiskLimits(leverage=5, max_positions=3))
    await w.start()
    for s in syms:
        await w.price(s, 100)
    for s in syms:
        await w.candle(s, 0, 100)             # twelve signals in the same instant; no order has filled yet
    statuses = [row.status for row in w.signals.signals.values()]
    assert statuses.count(SIGNAL_ORDERED) == 3
    assert statuses.count(SIGNAL_REJECTED) == 9
    assert w.exchange.pending_entry_count() == 3
    for s in syms:
        await w.price(s, 100)                 # the orders fill on the next price
    assert len(w.exchange.ledger.positions) == 3
    assert w.exchange.pending_entry_count() == 0


async def test_a_slot_is_free_again_once_a_position_closes():
    syms = ("AAAUSDT", "BBBUSDT", "CCCUSDT")
    script = {("AAAUSDT", 0): long_intent(), ("BBBUSDT", 0): long_intent(),
              ("CCCUSDT", 1): long_intent(), ("CCCUSDT", 2): long_intent()}
    w = World(script, symbols=syms, limits=RiskLimits(leverage=5, max_positions=2))
    await w.start()
    for s in syms:
        await w.price(s, 100)
    await w.candle("AAAUSDT", 0, 100)
    await w.candle("BBBUSDT", 0, 100)
    await w.price("AAAUSDT", 100)
    await w.price("BBBUSDT", 100)             # two positions open
    await w.candle("CCCUSDT", 1, 100)         # no free slot
    assert w.signals.signals["sig3"].status == SIGNAL_REJECTED
    await w.price("AAAUSDT", 111)             # A hits its target and closes
    await w.candle("CCCUSDT", 2, 100)         # a slot is free again
    assert w.signals.signals["sig4"].status == SIGNAL_ORDERED


async def test_restrict_to_limits_trading_to_the_given_symbols():
    syms = ("AAAUSDT", "TSLAUSDT")
    w = World({("AAAUSDT", 0): long_intent(), ("TSLAUSDT", 0): long_intent()}, symbols=syms)
    await w.start()
    w.service.restrict_to(frozenset({"AAAUSDT"}))
    for s in syms:
        await w.price(s, 100)
    for s in syms:
        await w.candle(s, 0, 100)
    assert [row.symbol for row in w.signals.signals.values()] == ["AAAUSDT"]


async def test_restrict_to_intersects_with_the_configured_symbols():
    syms = ("AAAUSDT", "BBBUSDT", "CCCUSDT")
    w = World({(s, 0): long_intent() for s in syms}, symbols=syms, allowed=["AAAUSDT", "BBBUSDT"])
    await w.start()
    w.service.restrict_to(frozenset({"BBBUSDT", "CCCUSDT"}))
    for s in syms:
        await w.price(s, 100)
    for s in syms:
        await w.candle(s, 0, 100)
    assert [row.symbol for row in w.signals.signals.values()] == ["BBBUSDT"]


async def test_runtime_universe_refresh_filters_health_and_keeps_delisted_position_protected():
    from backtest.universe import is_usdt_perp_crypto

    aaa, new, historical, excluded, not_configured = "AAAUSDT", "NEWUSDT", "OLDUSDT", "EQUSDT", "OTHERUSDT"
    w = World({(aaa, 0): long_intent(max_bars=3), (new, 1): long_intent(), (new, 2): long_intent()}, symbols=())
    w.strategy.warmup_bars = 2

    def coin(name, **updates):
        return spec(name).model_copy(update={"contract_type": "PERPETUAL", "underlying_type": "COIN", **updates})

    def allowed(snapshot):
        return [s.name for s in snapshot if is_usdt_perp_crypto(s.contract_type, s.quote_asset, s.underlying_type)]

    async def publish_symbols(*symbols):
        await w.bus.publish(SymbolsRefreshedEvent(timestamp_ms=w.t, symbols=symbols))

    async def ready(symbol, value):
        await w.bus.publish(SymbolEntryReadinessEvent(timestamp_ms=w.t, symbol=symbol, ready=value, reason="test"))

    w.service = PaperTradingService(
        w.bus, w.exchange, w.strategy, RiskEngine(RiskLimits(leverage=5)), w.signals,
        symbols={aaa, new, historical, excluded}, active_universe=allowed,
        clock_ms=lambda: w.t, id_factory=w._ids().__next__, require_market_entry_readiness=True,
    )
    await w.service.start()
    await publish_symbols(coin(aaa), coin(historical, is_active=False), coin(excluded, underlying_type="EQUITY"),
                          coin(not_configured))
    for name in (historical, excluded, not_configured, new):
        await ready(name, False)
    assert (await w.service.health()).diagnostics["market_readiness"] == {
        "count": 1, "symbols": [aaa], "reasons": {aaa: "market_readiness_unknown"},
    }
    await ready(aaa, True)
    await w.price(aaa, 100)
    await w.candle(aaa, -1, 100)
    await w.candle(aaa, 0, 100)
    await w.price(aaa, 100)
    assert aaa in w.exchange.ledger.positions

    await publish_symbols(coin(aaa, is_active=False), coin(new))
    await ready(aaa, False)
    await ready(new, True)
    assert w.service.priority_symbols() == (aaa, new)
    assert (await w.service.health()).diagnostics["strategy_degradation"] == {"count": 1, "symbols": [new]}
    await w.price(new, 100)
    await w.candle(new, 1, 100)
    assert len(w.signals.signals) == 1  # first new-listing bar cannot trade
    await w.candle(aaa, 1, 100)
    assert w.service._tracked[aaa].bars_held == 1
    await w.price(aaa, 94)
    assert w.signals.outcomes["sig1"].outcome == STOP
    await w.candle(new, 2, 100)
    assert w.signals.signals["sig2"].symbol == new
    assert (await w.service.health()).healthy


async def test_verified_warmup_reload_discards_racing_snapshot_and_replays_without_intents():
    symbol = "AAAUSDT"
    w = World({(symbol, i): long_intent() for i in range(4)})
    w.strategy.warmup_bars = 3
    requested, release = asyncio.Event(), asyncio.Event()
    queries = 0
    repaired = False

    async def reload(symbols):
        nonlocal queries
        queries += 1
        assert symbols == [symbol]
        requested.set()
        await release.wait()
        if queries > 1 and not repaired:
            return {}
        latest = w.t // H * H - H
        return {symbol: [Bar(t, 100, 100, 100, 100, 1) for t in range(latest - 2 * H, latest + H, H)]}

    w.service = PaperTradingService(
        w.bus, w.exchange, w.strategy, RiskEngine(RiskLimits()), w.signals,
        warmup_reload=reload, clock_ms=lambda: w.t, id_factory=w._ids().__next__,
    )
    await w.start()
    try:
        await w.candle(symbol, 0, 100)
        await asyncio.wait_for(requested.wait(), 2)
        await w.candle(symbol, 2, 100)
        release.set()
        assert w.service._reload_task is not None
        await w.service._reload_task
        assert symbol in w.service._strategy_degraded
        assert w.service.counts.get("strategy_warmup_reloaded", 0) == 0
        repaired = True
        await w.bus.publish(CandleHistoryRepairedEvent(timestamp_ms=w.t, symbol=symbol, timeframe="1h"))
        assert w.service._reload_task is not None
        await w.service._reload_task
        assert symbol not in w.service._strategy_degraded and not w.signals.signals
        assert w.service.counts["strategy_warmup_reloaded"] == 1
        await w.price(symbol, 100)
        await w.candle(symbol, 3, 100)
        assert w.signals.signals["sig1"].status == SIGNAL_ORDERED
    finally:
        await w.service.stop()


async def test_delisting_cancels_pending_entry_without_filling_on_a_later_mark():
    symbol = "AAAUSDT"
    w = World({(symbol, 0): long_intent()})
    w.service = PaperTradingService(
        w.bus, w.exchange, w.strategy, RiskEngine(RiskLimits()), w.signals,
        active_universe=lambda snapshot: [s.name for s in snapshot],
        clock_ms=lambda: w.t, id_factory=w._ids().__next__,
    )
    await w.start()
    await w.price(symbol, 100)
    await w.candle(symbol, 0, 100)
    assert w.exchange.pending_entry_count() == 1
    await w.bus.publish(SymbolsRefreshedEvent(timestamp_ms=w.t, symbols=()))
    await w.price(symbol, 100)
    assert w.exchange.pending_entry_count() == 0
    assert not w.exchange.ledger.positions
    assert w.signals.signals["sig1"].reason == "symbol_left_entry_universe"

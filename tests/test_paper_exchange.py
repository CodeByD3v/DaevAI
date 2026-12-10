"""Paper exchange: latency, slippage, partial fills, protective exits, liquidation, funding, kill switch."""

from __future__ import annotations

import asyncio
from decimal import Decimal
from typing import Any

import pytest

from execution.base import EXPIRED, KILL_SWITCH, NEW, REJECTED, STOP, TARGET
from execution.events import (
    OrderFailedEvent,
    OrderFilledEvent,
    OrderPlacedEvent,
    PositionClosedEvent,
)
from market.events import FundingRateEvent
from paper.exchange import PaperConfig, PaperExchange
from paper.store import InMemoryStateStore
from shared.models import Direction, Order, Symbol

D = Decimal


class Bus:
    def __init__(self) -> None:
        self.events: list = []

    async def publish(self, event) -> None:
        self.events.append(event)

    def of(self, kind):
        return [e for e in self.events if isinstance(e, kind)]


class Clock:
    def __init__(self, t: int = 1_000_000) -> None:
        self.t = t

    def __call__(self) -> int:
        return self.t


def spec(name: str = "AAAUSDT", tick: str = "0.01", lot: str = "0.001") -> Symbol:
    return Symbol(name=name, base_asset="AAA", quote_asset="USDT", tick_size=D(tick), lot_size=D(lot), max_leverage=20)


def cfg(**kw) -> PaperConfig:
    base: dict[str, Any] = {"slippage": D(0), "taker_fee": D(0), "maker_fee": D(0), "latency_ms": 0}
    base.update(kw)
    return PaperConfig(**base)


def make(config: PaperConfig | None = None, store=None):
    bus, clock = Bus(), Clock()
    ex = PaperExchange(bus, config or cfg(), clock_ms=clock, state_store=store)
    ex.set_symbols([spec()])
    return ex, bus, clock


def order(oid="o1", direction=Direction.LONG, qty="1", stop="95", target="110", lev=5, symbol="AAAUSDT") -> Order:
    return Order(
        order_id=oid, symbol=symbol, direction=direction, quantity=D(qty), order_type="MARKET", leverage=lev,
        stop_loss=None if stop is None else D(stop), take_profit=None if target is None else D(target),
    )


async def px(ex: PaperExchange, price: str, t: int, symbol: str = "AAAUSDT") -> None:
    await ex.process_price(symbol, D(price), t)


async def open_long(ex, clock, price="100", **kw):
    await px(ex, price, clock.t)
    ack = await ex.place_order(order(**kw))
    assert ack.status == NEW
    await px(ex, price, clock.t + 1)
    return ack


async def test_entry_fills_on_next_price_after_latency_with_slippage():
    ex, bus, clock = make(cfg(latency_ms=500, slippage=D("0.001"), taker_fee=D("0.0005")))
    await px(ex, "100", clock.t)
    ack = await ex.place_order(order())
    assert ack.status == NEW and ack.filled_quantity == 0
    await px(ex, "100", clock.t + 499)
    assert not ex.ledger.positions                      # too early: the order is still in flight
    await px(ex, "100", clock.t + 500)
    pos = ex.ledger.positions["AAAUSDT"]
    assert pos.entry_price == D("100.10")               # 100 x 1.001 rounded up to the tick
    fills = bus.of(OrderFilledEvent)
    assert len(fills) == 1 and fills[0].fee == D("0.0005") * D("100.10")
    assert ex.ledger.balance == D("10000") - fills[0].fee
    assert bus.of(OrderPlacedEvent)


async def test_order_is_idempotent_on_order_id():
    ex, bus, clock = make()
    await px(ex, "100", clock.t)
    first = await ex.place_order(order("dup"))
    second = await ex.place_order(order("dup"))
    assert first.exchange_order_id == second.exchange_order_id
    await px(ex, "100", clock.t + 1)
    assert ex.ledger.positions["AAAUSDT"].quantity == D("1")      # filled once, not twice
    assert len(bus.of(OrderPlacedEvent)) == 1


async def test_saves_serialize_and_stale_success_cannot_reopen_entry():
    class Store(InMemoryStateStore):
        def __init__(self) -> None:
            super().__init__()
            self.started = [asyncio.Event() for _ in range(4)]
            self.release = [asyncio.Event() for _ in range(4)]
            self.snapshots: list[dict[str, Any]] = []

        async def save(self, data):
            idx = len(self.snapshots)
            self.snapshots.append(data)
            self.started[idx].set()
            await self.release[idx].wait()
            if idx == 1:
                raise OSError("second write fails")
            await super().save(data)

    store = Store()
    ex, _, clock = make(store=store)
    await px(ex, "100", clock.t)
    tasks = []

    async def request(balance):
        ex.ledger.balance = D(balance)
        await ex.persist()

    try:
        tasks.append(asyncio.create_task(request("9999")))
        await asyncio.wait_for(store.started[0].wait(), 2)
        tasks.append(asyncio.create_task(request("9998")))
        await asyncio.sleep(0)
        assert not store.started[1].is_set()
        store.release[0].set()
        await asyncio.wait_for(store.started[1].wait(), 2)
        assert (await ex.place_order(order("dirty"))).status == REJECTED
        store.release[1].set()
        await tasks[-1]
        assert not ex.persist_ok

        tasks.append(asyncio.create_task(request("9997")))
        await asyncio.wait_for(store.started[2].wait(), 2)
        tasks.append(asyncio.create_task(request("9996")))
        await asyncio.sleep(0)
        store.release[2].set()
        await asyncio.wait_for(store.started[3].wait(), 2)
        assert not ex.persist_ok
        assert (await ex.place_order(order("still-degraded"))).status == REJECTED
        store.release[3].set()
        await asyncio.gather(*tasks)
        assert ex.persist_ok
        assert await store.load() == ex.ledger.to_dict()
        assert (await ex.place_order(order("recovered"))).status == NEW
    finally:
        for signal in store.release:
            signal.set()
        await asyncio.gather(*tasks, return_exceptions=True)


@pytest.mark.parametrize("exit_reason", [STOP, TARGET, EXPIRED])
async def test_failed_ledger_save_blocks_queued_and_new_entries_but_keeps_exits_operational(exit_reason):
    class Store(InMemoryStateStore):
        failing = False

        async def save(self, data):
            if self.failing:
                raise OSError("injected save failure")
            await super().save(data)

    store = Store()
    ex, bus, clock = make(store=store)
    ex.set_symbols([spec(name) for name in ("BBBUSDT", "CCCUSDT")])
    await px(ex, "100", clock.t, "BBBUSDT")
    await px(ex, "100", clock.t, "CCCUSDT")
    assert (await ex.place_order(order("queued", symbol="BBBUSDT"))).status == NEW
    store.failing = True
    await open_long(ex, clock)
    assert not ex.persist_ok

    ack = await ex.place_order(order("fresh", symbol="CCCUSDT"))
    assert ack.status == REJECTED
    await px(ex, "100", clock.t + 2, "BBBUSDT")
    assert list(ex.ledger.positions) == ["AAAUSDT"]
    assert {e.order_id: e.reason for e in bus.of(OrderFailedEvent)} == {
        "fresh": "persistence_degraded", "queued": "persistence_degraded",
    }
    if exit_reason == EXPIRED:
        assert (await ex.close_position("AAAUSDT", "expiry", EXPIRED)).status == NEW
    await px(ex, {STOP: "94", TARGET: "111", EXPIRED: "100"}[exit_reason], clock.t + 3)
    assert not ex.ledger.positions and bus.of(PositionClosedEvent)[0].reason == exit_reason
    assert not ex.persist_ok
    store.failing = False
    await ex.persist()
    assert ex.persist_ok
    assert (await ex.place_order(order("after-recovery", symbol="CCCUSDT"))).status == NEW


@pytest.mark.parametrize(
    ("kwargs", "reason"),
    [
        ({"stop": "101"}, "invalid_stop"),
        ({"stop": None}, "stop_required"),
        ({"target": "99"}, "invalid_target"),
        ({"qty": "0.0001"}, "invalid_quantity"),
        ({"qty": "0.01"}, "below_min_notional"),
        ({"lev": 50}, "invalid_leverage"),
        ({"qty": "1000"}, "insufficient_margin"),
        ({"symbol": "NOPEUSDT"}, "no_market_data"),
    ],
)
async def test_rejections(kwargs, reason):
    ex, bus, clock = make()
    await px(ex, "100", clock.t)
    ack = await ex.place_order(order(**kwargs))
    assert ack.status == REJECTED
    assert [e.reason for e in bus.of(OrderFailedEvent)] == [reason]
    assert not ex.ledger.positions


async def test_second_entry_for_a_symbol_is_rejected():
    ex, bus, clock = make()
    await open_long(ex, clock)
    ack = await ex.place_order(order("o2"))
    assert ack.status == REJECTED and bus.of(OrderFailedEvent)[-1].reason == "position_open"


async def test_stop_exit_fills_at_the_mark_price_with_slippage_and_publishes_closed():
    ex, bus, clock = make(cfg(slippage=D("0.001"), taker_fee=D("0.0005")))
    await open_long(ex, clock)
    entry = ex.ledger.positions["AAAUSDT"].entry_price
    await px(ex, "94", clock.t + 10)                    # gapped through the 95 stop
    assert not ex.ledger.positions
    closed = bus.of(PositionClosedEvent)[0]
    assert closed.reason == STOP and closed.tag == "o1"
    assert closed.exit_price == D("93.90")              # sold at 94 less 0.1% slippage, floored to tick
    assert closed.net_pnl == (closed.exit_price - entry) * D(1) - closed.fees
    assert ex.ledger.balance == D("10000") + closed.net_pnl


async def test_target_needs_price_through_not_touch():
    ex, bus, clock = make(cfg(maker_fee=D("0.0002")))
    await open_long(ex, clock)
    await px(ex, "110", clock.t + 5)
    assert "AAAUSDT" in ex.ledger.positions             # touching is not enough
    await px(ex, "110.01", clock.t + 6)
    closed = bus.of(PositionClosedEvent)[0]
    assert closed.reason == TARGET and closed.exit_price == D("110")   # limit fill: at the target, no slippage
    assert closed.fees == D("0.0002") * D("110")


async def test_target_touch_fills_when_configured():
    ex, bus, clock = make(cfg(target_must_trade_through=False))
    await open_long(ex, clock)
    await px(ex, "110", clock.t + 5)
    assert bus.of(PositionClosedEvent)[0].reason == TARGET


async def test_short_side_mirrors_long():
    ex, bus, clock = make()
    await px(ex, "100", clock.t)
    await ex.place_order(order(direction=Direction.SHORT, stop="105", target="90"))
    await px(ex, "100", clock.t + 1)
    await px(ex, "89", clock.t + 2)
    closed = bus.of(PositionClosedEvent)[0]
    assert closed.direction is Direction.SHORT and closed.reason == TARGET and closed.net_pnl == D("10")


async def test_liquidation_loses_at_most_the_margin():
    ex, bus, clock = make(cfg(liquidation_fee=D("0.005")))
    await px(ex, "100", clock.t)
    await ex.place_order(order(qty="10", stop="50", target=None, lev=10))
    await px(ex, "100", clock.t + 1)
    margin = ex.ledger.positions["AAAUSDT"].margin
    await px(ex, "80", clock.t + 2)
    closed = bus.of(PositionClosedEvent)[0]
    assert closed.reason == "LIQUIDATED" and closed.exit_price == D("100") * (1 - (D("0.1") - D("0.005")))
    assert closed.net_pnl >= -margin
    assert ex.ledger.balance == D("10000") + closed.net_pnl


async def test_liquidation_remains_operational_when_state_saves_keep_failing():
    class Store(InMemoryStateStore):
        async def save(self, data):
            raise OSError("store unavailable")

    ex, bus, clock = make(store=Store())
    await open_long(ex, clock, stop="50", lev=10)
    assert not ex.persist_ok
    await px(ex, "80", clock.t + 2)
    assert not ex.ledger.positions and not ex.persist_ok
    assert [e.reason for e in bus.of(PositionClosedEvent)] == ["LIQUIDATED"]


async def test_partial_fills_across_price_updates():
    ex, bus, clock = make(cfg(fill_chunk_notional=D("250")))
    await px(ex, "100", clock.t)
    ack = await ex.place_order(order(qty="10", stop="50", target=None))
    for i in range(1, 5):
        await px(ex, "100", clock.t + i)
    fills = bus.of(OrderFilledEvent)
    assert [f.quantity for f in fills] == [D("2.5")] * 4
    assert [f.partial for f in fills] == [True, True, True, False]
    assert ex.ledger.positions["AAAUSDT"].quantity == D("10")
    assert (await ex.close_position("AAAUSDT", "c1")).status == NEW
    assert ack.status == NEW


async def test_partial_entry_gets_the_average_price():
    ex, _, clock = make(cfg(fill_chunk_notional=D("500")))
    await px(ex, "100", clock.t)
    await ex.place_order(order(qty="10", stop="50", target=None))
    await px(ex, "100", clock.t + 1)
    await px(ex, "102", clock.t + 2)
    pos = ex.ledger.positions["AAAUSDT"]
    second = D("4.901")                                  # floor(500 / 102, lot 0.001)
    assert pos.quantity == D("5") + second
    assert pos.entry_price == (D("5") * D("100") + second * D("102")) / (D("5") + second)


async def test_close_position_is_a_market_exit_after_latency():
    ex, bus, clock = make(cfg(latency_ms=200))
    await px(ex, "100", clock.t)
    await ex.place_order(order())
    await px(ex, "100", clock.t + 200)
    clock.t += 1000
    ack = await ex.close_position("AAAUSDT", "c1", "EXPIRED")
    assert ack.status == NEW
    await px(ex, "101", clock.t + 100)
    assert "AAAUSDT" in ex.ledger.positions
    await px(ex, "101", clock.t + 200)
    closed = bus.of(PositionClosedEvent)[0]
    assert closed.reason == "EXPIRED" and closed.net_pnl == D("1")
    assert (await ex.close_position("AAAUSDT", "c2")).status == REJECTED   # nothing left to close


async def test_kill_switch_flattens_everything_and_cancels_pending():
    ex, bus, clock = make()
    ex.set_symbols([spec("BBBUSDT")])
    await open_long(ex, clock)
    await px(ex, "50", clock.t, "BBBUSDT")
    await ex.place_order(order("o2", symbol="BBBUSDT", stop="45", target="60"))     # still in flight
    ex._pending["BBBUSDT"][0].effective_ms += 10_000
    assert await ex.flatten_all(KILL_SWITCH) == 1
    assert not ex.ledger.positions and not ex._pending
    assert bus.of(PositionClosedEvent)[0].reason == KILL_SWITCH


async def test_funding_charged_once_per_settlement_and_only_when_held_through_it():
    ex, _bus, clock = make()
    await px(ex, "100", clock.t)
    await ex.place_order(order(qty="10", stop="50", target=None))
    await px(ex, "100", clock.t + 1)

    def fe(rate: str, upcoming: int) -> FundingRateEvent:
        return FundingRateEvent(
            timestamp_ms=clock.t, symbol="AAAUSDT", funding_rate=D(rate), funding_time_ms=upcoming,
            next_funding_time_ms=upcoming,
        )

    await ex.on_funding(fe("0.0001", clock.t + 5_000))          # first snapshot: nothing to settle yet
    await ex.on_funding(fe("0.0002", clock.t + 5_000 + 28_800_000))   # the 5 000 ms settlement just happened
    pos = ex.ledger.positions["AAAUSDT"]
    assert pos.funding_paid == D("0.0002") * D("10") * D("100")
    await ex.on_funding(fe("0.0002", clock.t + 5_000 + 28_800_000))   # duplicate snapshot: no second charge
    assert ex.ledger.positions["AAAUSDT"].funding_paid == D("0.2")
    # a position opened AFTER the settlement does not pay for it
    ex2, _, clock2 = make()
    await px(ex2, "100", clock2.t)
    await ex2.on_funding(FundingRateEvent(timestamp_ms=1, symbol="AAAUSDT", funding_rate=D("0.001"),
                                          funding_time_ms=clock2.t - 1, next_funding_time_ms=clock2.t - 1))
    await ex2.place_order(order(qty="10", stop="50", target=None))
    await px(ex2, "100", clock2.t + 1)
    await ex2.on_funding(FundingRateEvent(timestamp_ms=2, symbol="AAAUSDT", funding_rate=D("0.001"),
                                          funding_time_ms=clock2.t + 99, next_funding_time_ms=clock2.t + 99))
    assert ex2.ledger.positions["AAAUSDT"].funding_paid == 0


async def test_portfolio_snapshot_matches_the_ledger():
    ex, _, clock = make()
    await open_long(ex, clock)
    await px(ex, "104", clock.t + 5)
    pf = await ex.get_portfolio()
    assert pf.equity == D("10004") and pf.margin_used == D("20")      # 1 unit x 100 / 5x
    assert pf.open_positions[0].unrealized_pnl == D("4")
    assert (await ex.get_position("AAAUSDT")) is not None and (await ex.get_position("ZZZ")) is None


async def test_open_position_survives_a_restart():
    store = InMemoryStateStore()
    ex, _, clock = make(store=store)
    await open_long(ex, clock)
    assert store.data is not None
    ex2, bus2, clock2 = make(store=store)
    assert await ex2.restore()
    pos = ex2.ledger.positions["AAAUSDT"]
    assert pos.quantity == D("1") and pos.stop_loss == D("95") and pos.tag == "o1"
    await px(ex2, "94", clock2.t + 5)                   # the restored stop still works
    assert bus2.of(PositionClosedEvent)[0].reason == STOP


async def test_target_is_reachable_when_the_stop_lies_beyond_liquidation():
    # 5x long at 100: liquidation is near 80.5; the stop at 50 can never trigger, but the target can.
    ex, bus, clock = make()
    await open_long(ex, clock, stop="50", target="110")
    await px(ex, "111", clock.t + 2)
    closed = bus.of(PositionClosedEvent)
    assert len(closed) == 1 and closed[0].reason == TARGET


async def test_stop_wins_over_an_exit_order_still_in_flight():
    ex, bus, clock = make(cfg(latency_ms=500))
    await px(ex, "100", clock.t)
    await ex.place_order(order())
    await px(ex, "100", clock.t + 600)                      # entry filled
    clock.t += 600                                            # order timestamp follows the latest mark
    await ex.close_position("AAAUSDT", "o1:manual")           # exit now pending behind 500 ms latency
    await px(ex, "94", clock.t + 200)                         # stop crossed before it fills (due at +500)
    closed = bus.of(PositionClosedEvent)
    assert len(closed) == 1 and closed[0].reason == STOP


async def test_out_of_order_mark_does_not_replace_current_mark():
    ex, _bus, clock = make()
    await px(ex, "100", clock.t)
    await px(ex, "94", clock.t + 200)
    await px(ex, "120", clock.t + 100)
    assert ex.mark_timestamp_ms("AAAUSDT") == clock.t + 200
    assert ex._marks["AAAUSDT"] == D("94")
    assert ex.stats["out_of_order_marks_ignored"] == 1


async def test_failed_state_save_is_flagged_not_hidden():
    class Broken(InMemoryStateStore):
        async def save(self, data) -> None:
            raise RuntimeError("db down")

    ex, _bus, clock = make(store=Broken())
    assert ex.persist_ok
    await open_long(ex, clock)
    assert not ex.persist_ok


async def test_every_close_logs_the_triggering_mark_for_reconciliation():
    from structlog.testing import capture_logs

    # Stop: the exit trigger is the mark that crossed it, not the slipped fill price.
    ex, _, clock = make(cfg(slippage=D("0.001")))
    await open_long(ex, clock)
    with capture_logs() as logs:
        await px(ex, "94", clock.t + 10)
    [stop] = [e for e in logs if e["event"] == "paper_exchange.position_closed"]
    assert stop["reason"] == STOP and stop["tag"] == "o1" and stop["symbol"] == "AAAUSDT"
    assert stop["trigger_mark"] == "94" and stop["exit_price"] == "93.90" and stop["trigger_ts_ms"] == clock.t + 10
    assert stop["stop_loss"] == "95" and stop["take_profit"] == "110" and stop["balance_after"] == str(ex.ledger.balance)

    # Target: filled at the target price, but the log keeps the mark that passed through it.
    ex, _, clock = make()
    await open_long(ex, clock)
    with capture_logs() as logs:
        await px(ex, "110.01", clock.t + 6)
    [target] = [e for e in logs if e["event"] == "paper_exchange.position_closed"]
    assert target["reason"] == TARGET and target["exit_price"] == "110" and target["trigger_mark"] == "110.01"

    # Kill switch: closed at the last mark.
    ex, _, clock = make()
    await open_long(ex, clock)
    with capture_logs() as logs:
        await ex.flatten_all()
    [flat] = [e for e in logs if e["event"] == "paper_exchange.position_closed"]
    assert flat["reason"] == KILL_SWITCH and flat["trigger_mark"] == "100"

"""The position cap must hold at every instant, in the backtester and in the paper risk check.

Two leaks this file guards against (both found on 2026-11-22 when a baseline showed +506%):

* backtester: an entry that stopped or hit its target inside its own entry bar freed its slot
  before the next entry of the same bar was made, so a crash bar could open 54 positions with a cap of 10;
* backtester: positions that exit during a bar were still open at its open, when that bar's entries are
  made, so carried exits freed slots too early;
* paper trader: orders waiting out the latency window were not counted, so a burst of signals from one
  candle close all saw an empty book.
"""

from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace

from backtest.engine import Backtester
from backtest.models import HOUR_MS, BacktestConfig
from risk.engine import RiskEngine, RiskLimits
from shared.models import Direction
from strategy.base import Bar, TradeIntent

H = HOUR_MS
T0 = 1


def bar(i: int, o: float, h: float, low: float, c: float) -> Bar:
    return Bar(T0 + i * H, o, h, low, c, 1000.0)


def flat(i: int) -> Bar:
    return bar(i, 100.0, 100.0, 100.0, 100.0)


def target_hit(i: int) -> Bar:
    """Opens at 100 and trades up through the 110 target without touching the 95 stop."""
    return bar(i, 100.0, 120.0, 100.0, 120.0)


class Scripted:
    name = "scripted"

    def __init__(self, script: dict[tuple[str, int], TradeIntent]) -> None:
        self.script = script

    def on_bar(self, symbol: str, b: Bar) -> TradeIntent | None:
        return self.script.get((symbol, (b.open_time_ms - T0) // H))


def config(max_positions: int) -> BacktestConfig:
    return BacktestConfig(
        slippage=0.0, taker_fee=0.0, maker_fee=0.0, assumed_funding_8h=0.0, leverage=5.0,
        max_positions=max_positions,
    )


def long_intent() -> TradeIntent:
    return TradeIntent(Direction.LONG, 95.0, 110.0, 120, 1.0)


def names(n: int) -> list[str]:
    return [f"S{i:02d}USDT" for i in range(n)]


def test_same_bar_exits_do_not_free_slots_for_the_same_bars_entries():
    # 12 intents arrive together; every one would hit its target inside its entry bar.
    syms = names(12)
    script = {(s, 0): long_intent() for s in syms}
    bars = [flat(0), target_hit(1), flat(2)]
    r = Backtester(config(3), Scripted(script)).run({s: bars for s in syms})
    assert len(r.trades) == 3
    assert r.skipped.get("max_positions") == 9


def test_cap_still_admits_exactly_the_cap_when_nothing_is_crowded():
    syms = names(3)
    script = {(s, 0): long_intent() for s in syms}
    bars = [flat(0), target_hit(1), flat(2)]
    r = Backtester(config(3), Scripted(script)).run({s: bars for s in syms})
    assert len(r.trades) == 3
    assert not r.skipped.get("max_positions")


def test_positions_that_exit_during_a_bar_still_hold_their_slot_at_its_open():
    # A and B are open going into bar 2 and take their target during it. C and D were decided on bar 1
    # and would enter at bar 2's open, when A and B are still open: with a cap of 2 they must not enter.
    syms = ["AAAUSDT", "BBBUSDT", "CCCUSDT", "DDDUSDT"]
    script = {
        ("AAAUSDT", 0): long_intent(), ("BBBUSDT", 0): long_intent(),
        ("CCCUSDT", 1): long_intent(), ("DDDUSDT", 1): long_intent(),
    }
    bars = [flat(0), flat(1), target_hit(2), flat(3)]
    r = Backtester(config(2), Scripted(script)).run({s: bars for s in syms})
    assert sorted(t.symbol for t in r.trades) == ["AAAUSDT", "BBBUSDT"]
    assert r.skipped.get("max_positions") == 2


def test_slot_is_free_again_on_the_next_bar():
    # Once A and B have exited, C and D decided on bar 2 enter at bar 3's open.
    syms = ["AAAUSDT", "BBBUSDT", "CCCUSDT", "DDDUSDT"]
    script = {
        ("AAAUSDT", 0): long_intent(), ("BBBUSDT", 0): long_intent(),
        ("CCCUSDT", 2): long_intent(), ("DDDUSDT", 2): long_intent(),
    }
    bars = [flat(0), flat(1), target_hit(2), target_hit(3), flat(4)]
    # C and D signal off an actual close below their targets, while A and B
    # reach their targets during the same bar on their own symbols.
    late_bars = [flat(0), flat(1), flat(2), target_hit(3), flat(4)]
    r = Backtester(config(2), Scripted(script)).run({
        s: bars if s in {"AAAUSDT", "BBBUSDT"} else late_bars for s in syms
    })
    assert len(r.trades) == 4


# ── paper trader's risk check ────────────────────────────────────────────────


def book(open_positions: int) -> SimpleNamespace:
    return SimpleNamespace(
        open_positions=[object()] * open_positions, equity=Decimal(10_000), margin_used=Decimal(0),
    )


def assess(engine: RiskEngine, open_positions: int, pending_entries: int):
    return engine.assess(
        direction=Direction.LONG, ref_price=Decimal(100), stop_loss=95.0, take_profit=110.0,
        portfolio=book(open_positions),  # type: ignore[arg-type]
        lot_size=Decimal("0.001"), symbol_has_position=False, pending_entries=pending_entries,
    )


def test_pending_entries_take_a_slot_in_the_risk_check():
    engine = RiskEngine(RiskLimits(leverage=5, max_positions=3))
    assert assess(engine, open_positions=0, pending_entries=2).approved
    refused = assess(engine, open_positions=0, pending_entries=3)
    assert not refused.approved and refused.reason == "max_positions"


def test_open_and_pending_entries_add_up():
    engine = RiskEngine(RiskLimits(leverage=5, max_positions=3))
    assert not assess(engine, open_positions=2, pending_entries=1).approved
    assert assess(engine, open_positions=1, pending_entries=1).approved


def test_pending_entries_default_to_zero():
    engine = RiskEngine(RiskLimits(leverage=5, max_positions=3))
    result = engine.assess(
        direction=Direction.LONG, ref_price=Decimal(100), stop_loss=95.0, take_profit=110.0,
        portfolio=book(2),  # type: ignore[arg-type]
        lot_size=Decimal("0.001"), symbol_has_position=False,
    )
    assert result.approved

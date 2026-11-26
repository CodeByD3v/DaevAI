from __future__ import annotations

from decimal import Decimal

from paper.resolver import resolve_signal
from paper.store import SignalRow
from strategy.base import Bar

H = 3_600_000


def sig(direction="LONG", stop="95", target="110", max_bars=3):
    return SignalRow(
        signal_id="s", symbol="X", timeframe="1h", strategy_name="t", direction=direction, created_ms=H,
        ref_price=Decimal(100), stop_loss=Decimal(stop), take_profit=Decimal(target), max_bars=max_bars,
        expiry_ms=None, confidence=1.0, rationale="",
    )


def bar(i, o, h, low, c):
    return Bar(i * H, o, h, low, c, 1.0, None)


def test_target_hit_gives_positive_r():
    out = resolve_signal(sig(), [bar(1, 100, 112, 99, 111)], H, 0)
    assert out.outcome == "TARGET" and out.r_multiple == 2.0 and out.verification_source == "candles"


def test_stop_beats_target_in_same_bar():
    out = resolve_signal(sig(), [bar(1, 100, 112, 94, 100)], H, 0)
    assert out.outcome == "STOP" and out.r_multiple == -1.0


def test_gap_through_stop_fills_at_open():
    out = resolve_signal(sig(), [bar(1, 100, 100, 99, 100), bar(2, 90, 91, 89, 90)], H, 0)
    assert out.outcome == "STOP" and out.exit_price == Decimal(90)


def test_expiry_at_close_of_last_bar():
    bars = [bar(1, 100, 101, 99, 100), bar(2, 100, 101, 99, 100), bar(3, 100, 102, 99, 102)]
    out = resolve_signal(sig(), bars, H, 0)
    assert out.outcome == "EXPIRED" and out.exit_price == Decimal(102)


def test_short_target():
    out = resolve_signal(sig("SHORT", stop="105", target="90"), [bar(1, 100, 101, 89, 91)], H, 0)
    assert out.outcome == "TARGET" and out.r_multiple == 2.0


def test_not_enough_bars_returns_none():
    assert resolve_signal(sig(), [bar(1, 100, 101, 99, 100)], H, 0) is None
    assert resolve_signal(sig(), [], H, 0) is None


def test_late_first_bar_is_unresolved():
    # A single observed bar cannot establish whether an earlier entry window was complete.
    assert resolve_signal(sig(), [bar(5, 100, 101, 99, 100)], H, 0) is None


def test_touching_the_target_is_not_a_fill():
    # High reaches exactly the target: the backtester needs price to trade past it, so this is not hit.
    assert resolve_signal(sig(), [bar(1, 100, 110, 99, 105)], H, 0) is None

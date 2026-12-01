"""Universe filter and engine warm-up."""

from __future__ import annotations

import pytest

from backtest.engine import Backtester
from backtest.models import HOUR_MS, BacktestConfig
from backtest.universe import UNIVERSES, is_usdt_perp_crypto, partition_symbols
from shared.models import Direction
from strategy.base import Bar, TradeIntent
from strategy.ema_cross import EmaCrossStrategy

H = HOUR_MS

ROWS = [
    ("BTCUSDT", "PERPETUAL", "USDT", "COIN"),
    ("ETHUSDT_270326", "CURRENT_QUARTER", "USDT", "COIN"),
    ("BTCUSDC", "PERPETUAL", "USDC", "COIN"),
    ("COSTUSDT", "PERPETUAL", "USDT", "EQUITY"),
    ("OLDUSDT", "PERPETUAL", "USDT", "COIN"),  # delisted: still a valid crypto perp
]


def test_rule_accepts_only_usdt_coin_perpetuals():
    assert is_usdt_perp_crypto("PERPETUAL", "USDT", "COIN")
    assert not is_usdt_perp_crypto("CURRENT_QUARTER", "USDT", "COIN")
    assert not is_usdt_perp_crypto("PERPETUAL", "USDC", "COIN")
    assert not is_usdt_perp_crypto("PERPETUAL", "USDT", "EQUITY")
    assert not is_usdt_perp_crypto("", "", "")


def test_all_universe_keeps_everything_and_sorts():
    sel = partition_symbols(["B", "A", "A"], [], "all")
    assert sel.selected == ["A", "B"] and not sel.excluded


def test_filtered_universe_splits_selected_excluded_and_unclassified():
    wanted = ["BTCUSDT", "ETHUSDT_270326", "BTCUSDC", "COSTUSDT", "OLDUSDT", "MYSTERYUSDT"]
    sel = partition_symbols(wanted, ROWS, "usdt-perp-crypto")
    assert sel.selected == ["BTCUSDT", "OLDUSDT"]
    assert sorted(sel.excluded) == ["BTCUSDC", "COSTUSDT", "ETHUSDT_270326", "MYSTERYUSDT"]
    assert sel.unclassified == ["MYSTERYUSDT"]


def test_filter_never_uses_listing_status():
    # delisted symbols keep their row and are not dropped for being delisted (no survivorship bias)
    assert "OLDUSDT" in partition_symbols(["OLDUSDT"], ROWS, "usdt-perp-crypto").selected


def test_unknown_universe_rejected():
    assert "all" in UNIVERSES
    with pytest.raises(ValueError):
        partition_symbols(["A"], [], "top-gainers")


# ── warm-up ─────────────────────────────────────────────────────────────────


class Recorder:
    name = "rec"

    def __init__(self, enter_at: int | None = None) -> None:
        self.seen: list[int] = []
        self.enter_at = enter_at

    def on_bar(self, symbol: str, b: Bar) -> TradeIntent | None:
        self.seen.append(b.open_time_ms)
        if b.open_time_ms == self.enter_at:
            return TradeIntent(Direction.LONG, 90.0, 1_000.0, 120)
        return None


def flat(i: int) -> Bar:
    return Bar(1 + i * H, 100.0, 100.0, 100.0, 100.0, 1.0)


def cfg() -> BacktestConfig:
    return BacktestConfig(slippage=0.0, taker_fee=0.0, maker_fee=0.0, assumed_funding_8h=0.0)


def test_warmup_bars_reach_strategy_but_are_not_counted_or_recorded():
    bars = {"A": [flat(i) for i in range(10)]}
    rec = Recorder()
    r = Backtester(cfg(), rec).run(bars, trade_from_ms=1 + 4 * H)
    assert len(rec.seen) == 10          # strategy saw every bar
    assert r.warmup_bars == 4 and r.bars == 6
    assert r.equity_curve[0][0] == 1 + 4 * H  # curve starts when trading starts


def test_intent_made_during_warmup_is_discarded():
    bars = {"A": [flat(i) for i in range(10)]}
    r = Backtester(cfg(), Recorder(enter_at=1 + 2 * H)).run(bars, trade_from_ms=1 + 4 * H)
    assert not r.trades and r.signals == 0


def test_no_trade_from_means_no_warmup():
    bars = {"A": [flat(i) for i in range(6)]}
    r = Backtester(cfg(), Recorder()).run(bars)
    assert r.warmup_bars == 0 and r.bars == 6


def test_warmup_lets_ema_strategy_trade_from_the_first_bar():
    closes = [100.0] * 10 + [100 + 2 * i for i in range(1, 12)] + [122 - 3 * i for i in range(1, 25)]
    bars = {"A": [Bar(1 + i * H, c, c + 1, c - 1, c, 1.0) for i, c in enumerate(closes)]}
    start = 1 + 14 * H  # starts mid-rally, after the cross that would have needed warm-up bars
    cold = Backtester(cfg(), EmaCrossStrategy(fast=3, slow=6, atr_period=3)).run(
        {"A": bars["A"][14:]},
    )
    warm = Backtester(cfg(), EmaCrossStrategy(fast=3, slow=6, atr_period=3)).run(bars, trade_from_ms=start)
    assert warm.warmup_bars == 14 and warm.bars == cold.bars
    # the cold run spends its first bars warming up on the trading clock, so it reacts later
    assert warm.signals >= cold.signals
    assert min(t.entry_time_ms for t in warm.trades) <= min(t.entry_time_ms for t in cold.trades)

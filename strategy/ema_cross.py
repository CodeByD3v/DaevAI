"""
Baseline strategy for Phase 3: EMA crossover with ATR-based stop and target.

It exists to prove the pipeline end to end and to be the bar every later model
must beat (the "Phase 3 baseline" in docs/ROADMAP.md), not to make money.

* Long when the fast EMA crosses above the slow EMA, short when it crosses below.
* Stop = ``stop_atr`` x ATR from the close, target = ``target_atr`` x ATR.
* Expires after ``max_bars`` bars.

All state is incremental (one EMA/ATR update per bar) so a year of 1h bars for
every symbol replays quickly.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from shared.models import Direction
from strategy.base import Bar, TradeIntent


@dataclass(slots=True)
class _SymbolState:
    bars_seen: int = 0
    ema_fast: float = 0.0
    ema_slow: float = 0.0
    atr: float = 0.0
    prev_close: float = 0.0
    prev_diff: float = 0.0
    tr_sum: float = 0.0


@dataclass
class EmaCrossStrategy:
    fast: int = 12
    slow: int = 26
    atr_period: int = 14
    stop_atr: float = 2.0
    target_atr: float = 3.0
    max_bars: int = 48
    name: str = "ema_cross"
    _state: dict[str, _SymbolState] = field(default_factory=dict, repr=False)

    def __post_init__(self) -> None:
        if not 1 <= self.fast < self.slow:
            raise ValueError("need 1 <= fast < slow")
        if self.atr_period < 1 or self.stop_atr <= 0 or self.target_atr <= 0:
            raise ValueError("atr_period, stop_atr and target_atr must be positive")

    def reset(self, symbol: str) -> None:
        """Drop indicator state after a verified time-series discontinuity."""
        self._state.pop(symbol, None)

    @property
    def warmup_bars(self) -> int:
        return max(self.slow, self.atr_period) + 1

    def on_bar(self, symbol: str, bar: Bar) -> TradeIntent | None:
        st = self._state.get(symbol)
        if st is None:
            st = self._state[symbol] = _SymbolState()
        close = bar.close
        if st.bars_seen == 0:
            st.ema_fast = st.ema_slow = close
            st.prev_close = close
            st.bars_seen = 1
            return None

        tr = max(bar.high - bar.low, abs(bar.high - st.prev_close), abs(bar.low - st.prev_close))
        st.ema_fast += (close - st.ema_fast) * 2.0 / (self.fast + 1)
        st.ema_slow += (close - st.ema_slow) * 2.0 / (self.slow + 1)
        if st.bars_seen <= self.atr_period:
            st.tr_sum += tr
            st.atr = st.tr_sum / st.bars_seen
        else:
            st.atr = (st.atr * (self.atr_period - 1) + tr) / self.atr_period
        st.prev_close = close
        st.bars_seen += 1

        diff = st.ema_fast - st.ema_slow
        prev_diff, st.prev_diff = st.prev_diff, diff
        if st.bars_seen < self.warmup_bars or st.atr <= 0:
            return None

        if prev_diff <= 0 < diff:
            direction = Direction.LONG
        elif prev_diff >= 0 > diff:
            direction = Direction.SHORT
        else:
            return None

        sign = 1.0 if direction is Direction.LONG else -1.0
        return TradeIntent(
            direction=direction,
            stop_loss=close - sign * self.stop_atr * st.atr,
            take_profit=close + sign * self.target_atr * st.atr,
            max_bars=self.max_bars,
            rationale=f"EMA{self.fast}/{self.slow} cross, ATR{self.atr_period}={st.atr:.6g}",
        )

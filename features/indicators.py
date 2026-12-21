"""Shared bounded indicator state and safe binary64 arithmetic."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from math import frexp, isfinite, ldexp
from sys import float_info
from typing import NamedTuple

from features.registry import Parameters

WARMUP = "warmup"
NONFINITE = "nonfinite_arithmetic"
ZERO_DENOMINATOR = "zero_denominator"
DAMAGED = "damaged_feature_state"
_UNIT_SHIFT = 1074


class Metric(NamedTuple):
    value: float | None
    reason: str | None = None


_WARM = Metric(None, WARMUP)
_ZERO_DENOMINATOR = Metric(None, ZERO_DENOMINATOR)
_NONFINITE = Metric(None, NONFINITE)
_DAMAGED = Metric(None, DAMAGED)


def scaled_ratio(numerator: float, denominator: float, scale: float = 1) -> Metric:
    if denominator <= 0:
        return _ZERO_DENOMINATOR
    if not numerator:
        return Metric(0.0)
    ratio = numerator / denominator
    if scale == 1 or abs(ratio) >= float_info.min:
        result = ratio * scale
    else:
        n, n_exp = frexp(numerator)
        d, d_exp = frexp(denominator)
        try:
            result = ldexp(n / d * scale, n_exp - d_exp)
        except OverflowError:
            return _NONFINITE
    return Metric(result) if isfinite(result) else _NONFINITE


def _units(value: float) -> int:
    numerator, denominator = value.as_integer_ratio()
    return numerator << (_UNIT_SHIFT - denominator.bit_length() + 1)


@dataclass(slots=True)
class Smooth:
    period: int
    weight: float
    count: int = 0
    seed_units: int = 0
    value: float | None = None
    reason: str | None = WARMUP

    def reset(self) -> None:
        self.count = 0
        self.seed_units = 0
        self.value = None
        self.reason = WARMUP

    def update(self, sample: float) -> float | None:
        previous = self.value
        if previous is None:
            self.seed_units += _units(sample)
            self.count += 1
            if self.count < self.period:
                self.reason = WARMUP
                return None
            self.value = self.seed_units / (self.period << _UNIT_SHIFT)
            self.seed_units = 0
        elif not isfinite(previous) or previous < 0:
            self.reset()
            if self.period > 1:
                self.update(sample)
            self.reason = DAMAGED
            return None
        else:
            self.value = sample if self.period == 1 else previous + (sample - previous) * self.weight
            if not isfinite(self.value):
                self.reset()
                self.reason = NONFINITE
                return None
        self.reason = None
        return self.value


class VolumeWindow:
    """A prior-only window whose exact accumulator also supports exact expiry."""

    __slots__ = ("positive", "total", "values", "width")

    def __init__(self, width: int) -> None:
        self.width = width
        self.values: deque[float] = deque()
        self.total = 0
        self.positive = 0

    def reset(self) -> None:
        self.values.clear()
        self.total = 0
        self.positive = 0

    def update(self, volume: float) -> Metric:
        if self.total < self.positive or (self.positive == 0 and self.total != 0) or self.total.bit_length() > 2106:
            if any(not isfinite(value) or value < 0 for value in self.values):
                self.reset()
                self.update(volume)
                return _DAMAGED
            self.total = sum(_units(value) for value in self.values)
            self.positive = sum(value > 0 for value in self.values)
        current = _units(volume)
        metric = _WARM
        if len(self.values) == self.width:
            if self.total:
                try:
                    metric = Metric(current * self.width / self.total)
                except OverflowError:
                    metric = _NONFINITE
            else:
                metric = _ZERO_DENOMINATOR
            departing = self.values.popleft()
            self.total -= _units(departing)
            self.positive -= departing > 0
        self.values.append(volume)
        self.total += current
        self.positive += current > 0
        return metric


class CandleIndicators:
    """Update one contiguous sequence. A caller owns continuity and input validation."""

    def __init__(self, parameters: Parameters) -> None:
        self.atr = Smooth(parameters.atr, 1 / parameters.atr)
        self.ema = Smooth(parameters.ema, 2 / (parameters.ema + 1))
        self.adx_period = parameters.adx
        self.dm_up, self.dm_down, self.adx_tr, self.adx = (Smooth(parameters.adx, 1 / parameters.adx) for _ in range(4))
        self.volume = VolumeWindow(parameters.volume)
        self.donchian = parameters.donchian
        self.closes: deque[float] = deque(maxlen=6)
        self.high: deque[tuple[int, float]] = deque()
        self.low: deque[tuple[int, float]] = deque()
        self.last_high = self.last_low = 0.0
        self.count = 0

    def _directional(self, high: float, low: float, true_range: float) -> Metric:
        up, down = high - self.last_high, self.last_low - low
        pos = self.dm_up.update(up if up > 0 and up > down else 0.0)
        neg = self.dm_down.update(down if down > 0 and down > up else 0.0)
        tr = self.adx_tr.update(true_range)
        if pos is None or neg is None or tr is None:
            self.adx.reset()
            reason = self.dm_up.reason or self.dm_down.reason or self.adx_tr.reason
            return Metric(None, reason)
        largest = max(pos, neg)
        if not tr or not largest:
            self.adx.reset()
            return _ZERO_DENOMINATOR
        a, b = pos / largest, neg / largest
        value = self.adx.update(100 * abs(a - b) / (a + b))
        return Metric(value, self.adx.reason)

    def _channel(self, high: float, low: float) -> tuple[Metric, Metric]:
        first = self.count - self.donchian
        if self.high and self.high[0][0] < first:
            self.high.popleft()
        if self.low and self.low[0][0] < first:
            self.low.popleft()
        bounds = (Metric(self.high[0][1]), Metric(self.low[0][1])) if first >= 0 else (_WARM, _WARM)
        while self.high and self.high[-1][1] <= high:
            self.high.pop()
        while self.low and self.low[-1][1] >= low:
            self.low.pop()
        self.high.append((self.count, high))
        self.low.append((self.count, low))
        return bounds

    def update(self, high: float, low: float, close: float, volume: float | None, buy: float | None,
               *, bad_buy: bool = False) -> tuple[Metric, ...]:
        ret_1 = ret_6 = atr = atr_pct = adx = ema_slope = _WARM
        previous_ema = self.ema.value
        ema = self.ema.update(close)
        if ema is not None and previous_ema is not None:
            ema_slope = scaled_ratio(ema - previous_ema, previous_ema)
        elif self.ema.reason is not None:
            ema_slope = Metric(None, self.ema.reason)
        if self.closes:
            previous = self.closes[-1]
            ret_1 = scaled_ratio(close - previous, previous)
            if len(self.closes) == 6:
                ret_6 = scaled_ratio(close - self.closes[0], self.closes[0])
            true_range = max(high, previous) - min(low, previous)
            atr_value = self.atr.update(true_range)
            atr = Metric(atr_value, self.atr.reason)
            atr_pct = scaled_ratio(atr_value, close, 100) if atr_value is not None else atr
            adx = self._directional(high, low, true_range)
        if volume is None or volume < 0:
            relative = imbalance = Metric(None, "invalid_volume")
            self.volume.reset()
        else:
            relative = self.volume.update(volume)
            if bad_buy or (buy is not None and not 0 <= buy <= volume):
                imbalance = Metric(None, "invalid_taker_buy_volume")
            elif buy is None:
                imbalance = Metric(None, "missing_taker_buy_volume")
            else:
                imbalance = Metric(2 * (buy / volume) - 1) if volume else _ZERO_DENOMINATOR
        upper, lower = self._channel(high, low)
        self.closes.append(close)
        self.last_high, self.last_low = high, low
        self.count += 1
        return ret_1, ret_6, atr, atr_pct, ema_slope, adx, relative, imbalance, upper, lower

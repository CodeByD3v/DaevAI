"""Exact, deliberately non-streaming arithmetic for synthetic P1-C fixtures."""

from fractions import Fraction
from typing import NamedTuple


class Sample(NamedTuple):
    high: float
    low: float
    close: float
    volume: float = 100
    buy: float | None = 70


RECURSIVE = tuple(Sample(*item) for item in (
    (101, 99, 100), (104, 100, 103), (106, 102, 105), (105, 100, 101),
    (104, 98, 99), (105, 99, 104), (108, 102, 107),
))


def _smooth(values: list[Fraction], period: int, alpha: Fraction) -> Fraction | None:
    if len(values) < period:
        return None
    return sum((alpha * value * (1 - alpha) ** (len(values) - index - 1)
                for index, value in enumerate(values[period:], period)),
               sum(values[:period], Fraction(0)) / period * (1 - alpha) ** (len(values) - period))


def reference(
    series: tuple[Sample, ...], *, atr: int = 14, ema: int = 20, adx: int = 14, volume: int = 20, donchian: int = 20,
) -> tuple[Fraction | None, ...]:
    closes = [Fraction(row.close) for row in series]
    highs = [Fraction(row.high) for row in series]
    lows = [Fraction(row.low) for row in series]
    volumes = [Fraction(row.volume) for row in series]
    tr, ups, downs = [], [], []
    for i in range(1, len(series)):
        tr.append(max(highs[i], closes[i - 1]) - min(lows[i], closes[i - 1]))
        up, down = highs[i] - highs[i - 1], lows[i - 1] - lows[i]
        ups.append(up if up > 0 and up > down else Fraction(0))
        downs.append(down if down > 0 and down > up else Fraction(0))
    a = _smooth(tr, atr, Fraction(1, atr))
    previous = _smooth(closes[:-1], ema, Fraction(2, ema + 1))
    current = _smooth(closes, ema, Fraction(2, ema + 1))
    dx: list[Fraction] = []
    for i in range(adx, len(tr) + 1):
        pos, neg = (_smooth(dm[:i], adx, Fraction(1, adx)) for dm in (ups, downs))
        assert pos is not None and neg is not None
        if pos + neg:
            dx.append(100 * abs(pos - neg) / (pos + neg))
        else:
            dx.clear()
    reference_volume = sum(volumes[-volume - 1:-1]) if len(volumes) > volume else 0
    buy = series[-1].buy
    return (
        closes[-1] / closes[-2] - 1 if len(series) > 1 else None,
        closes[-1] / closes[-7] - 1 if len(series) > 6 else None,
        a, 100 * a / closes[-1] if a is not None else None,
        current / previous - 1 if previous and current is not None else None,
        _smooth(dx, adx, Fraction(1, adx)), volume * volumes[-1] / reference_volume if reference_volume else None,
        (2 * Fraction(buy) - volumes[-1]) / volumes[-1] if buy is not None and volumes[-1] else None,
        max(highs[-donchian - 1:-1]) if len(series) > donchian else None,
        min(lows[-donchian - 1:-1]) if len(series) > donchian else None,
    )

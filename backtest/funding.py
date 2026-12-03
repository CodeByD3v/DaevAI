"""Funding payments for the backtester.

A perpetual position pays (long) or receives (short) ``rate x notional`` at each
funding settlement. The ``funding_rates`` table holds what the collector saw
live; Binance does not serve our backfill tool older rates, so anything before
collection started has no stored rate. The backtester therefore uses stored
rates where they exist and a configurable assumption elsewhere, and the report
says how many settlements were of each kind.

Stored-row semantics (see FundingRateRecord): ``funding_time_ms`` is the period's
UPCOMING settlement time and ``funding_rate`` is the LAST SETTLED rate, i.e. the
rate that settled at the previous settlement. :func:`settled_rates` rebuilds
(settlement time, rate) pairs from that.
"""

from __future__ import annotations

from bisect import bisect_left
from collections.abc import Iterable, Mapping, Sequence

from backtest.models import HOUR_MS

DEFAULT_INTERVAL_MS = 8 * HOUR_MS
MINUTE_MS = 60_000
# A stored settlement within this distance of a grid time IS that settlement (Binance reports
# fundingTime with millisecond jitter). Half the shortest funding interval (1 h).
SETTLEMENT_MATCH_MS = HOUR_MS // 2


def merge_settlements(
    exact: Mapping[str, Sequence[tuple[int, float]]],
    snapshots: Mapping[str, Sequence[tuple[int, float]]],
) -> dict[str, list[tuple[int, float]]]:
    """Prefer exact settled rates (``funding_settlements``); keep snapshot-derived rates only
    where no exact settlement lies within :data:`SETTLEMENT_MATCH_MS`. Exact times are rounded
    to the minute, the finest resolution the replay has."""
    out: dict[str, list[tuple[int, float]]] = {}
    for symbol in set(exact) | set(snapshots):
        rounded = {round(t / MINUTE_MS) * MINUTE_MS: rate for t, rate in exact.get(symbol, ())}
        times = sorted(rounded)
        merged = dict(rounded)
        for t, rate in snapshots.get(symbol, ()):
            i = bisect_left(times, t)
            near = [times[j] for j in (i - 1, i) if 0 <= j < len(times)]
            if not any(abs(n - t) <= SETTLEMENT_MATCH_MS for n in near):
                merged[t] = rate
        out[symbol] = sorted(merged.items())
    return out


def settled_rates(rows: Iterable[tuple[str, int, float]]) -> dict[str, list[tuple[int, float]]]:
    """``rows`` = (symbol, funding_time_ms, funding_rate). Returns, per symbol, a
    sorted list of (settlement_time_ms, rate) for rates that really settled."""
    per_symbol: dict[str, dict[int, float]] = {}
    for symbol, funding_time_ms, rate in rows:
        per_symbol.setdefault(symbol, {})[int(funding_time_ms)] = float(rate)
    out: dict[str, list[tuple[int, float]]] = {}
    for symbol, by_time in per_symbol.items():
        times = sorted(by_time)
        settled: dict[int, float] = {}
        for i, t in enumerate(times):
            gap = t - times[i - 1] if i else None
            # Consecutive periods: the rate in this row settled when the previous period ended.
            # Otherwise assume the usual 8 h period.
            settle = times[i - 1] if gap is not None and HOUR_MS <= gap <= DEFAULT_INTERVAL_MS else t - DEFAULT_INTERVAL_MS
            settled[settle] = by_time[t]
        out[symbol] = sorted(settled.items())
    return out


class FundingSchedule:
    """Settlements and rates between two instants, stored where known, assumed elsewhere."""

    def __init__(
        self,
        assumed_rate: float,
        interval_ms: int = DEFAULT_INTERVAL_MS,
        stored: Mapping[str, Sequence[tuple[int, float]]] | None = None,
    ) -> None:
        self._assumed = assumed_rate
        self._interval = interval_ms
        self._stored = {s: dict(v) for s, v in (stored or {}).items()}

    def settlements(self, symbol: str, after_ms: int, up_to_ms: int) -> list[tuple[int, float, bool]]:
        """(time, rate, from_stored) for settlements with ``after_ms < time <= up_to_ms``.
        Settlement times are the stored ones plus the UTC grid (00:00, 08:00, 16:00 for
        8 h) wherever nothing is stored."""
        known = self._stored.get(symbol, {})
        stored_times = sorted(known)
        out: dict[int, tuple[float, bool]] = {}
        first = (after_ms // self._interval + 1) * self._interval
        t = first
        while t <= up_to_ms:
            if t in known:
                out[t] = (known[t], True)
            elif not _has_near(stored_times, t):
                out[t] = (self._assumed, False)
            t += self._interval
        for t, rate in known.items():
            if after_ms < t <= up_to_ms:
                out[t] = (rate, True)
        return [(t, r, s) for t, (r, s) in sorted(out.items())]


def _has_near(sorted_times: Sequence[int], t: int) -> bool:
    i = bisect_left(sorted_times, t)
    return any(0 <= j < len(sorted_times) and abs(sorted_times[j] - t) <= SETTLEMENT_MATCH_MS for j in (i - 1, i))

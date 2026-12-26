"""Synthetic evidence builders shared by the acceptance fixtures."""

from dataclasses import replace

from features.contracts import (
    ApprovedInputs,
    CandleObservation,
    DatasetScope,
    Evidence,
    MarketKey,
    ResearchRequest,
)
from features.manifest import scope_sha256
from features.registry import TIMEFRAMES
from strategy.base import Bar

HOUR = TIMEFRAMES["1h"]
A = MarketKey("A", "1h")
B = MarketKey("B", "1h")


def authorized(*keys, bars=50, **changes):
    scope = replace(DatasetScope("fixture", "synthetic-only", "fixture", "mainnet", "fixture.v1", "synthetic",
                                 "fixture_clocks.v1", keys or (A,), 0, 10_000 * HOUR), **changes)
    request = ResearchRequest(scope_sha256(scope), scope.network, scope.source, scope.evidence_class,
                              scope.markets, HOUR, (bars + 1) * HOUR, HOUR, 0)
    return scope, request


def evidence(request, ts, record_id, *, key=A, available=None, observation=None):
    return Evidence(request.scope_sha256, request.network, request.source, key, record_id, ts,
                    ts if observation is None else observation, ts if available is None else available, "fixture.clock")


def candle(request, index, *, key=A, values=None, buy=70, available=None, record_id=None,
           quality="COMPLETE", recovered=False, supersedes=None):
    width = TIMEFRAMES[key.timeframe]
    open_ms = index * width
    opening, high, low, close, volume = values or (100, 101, 99, 100, 100)
    return CandleObservation(
        evidence(request, open_ms + width, record_id or f"{key.symbol}/{key.timeframe}/{index}", key=key,
                 available=available),
        Bar(open_ms, opening, high, low, close, volume, buy), quality, "synthetic.v1", recovered, supersedes,
    )


def feed(request, records):
    def read(window):
        rows = records.get(window.stream, ())
        if window.stream.family == "candle":
            return (row for row in rows if not isinstance(row, CandleObservation)
                    or window.start_ms <= row.bar.open_time_ms < window.end_ms)
        return iter(rows)

    return ApprovedInputs(request.scope_sha256, request.network, request.source, request.purpose,
                          read)

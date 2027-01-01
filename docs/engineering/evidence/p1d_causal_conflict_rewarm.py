"""Verify equal-clock contradiction, rewarm and shared selected evidence using synthetic bars."""

from __future__ import annotations

import json
from dataclasses import asdict, replace

from features.contracts import CandleObservation, MarketKey, StreamKey
from features.manifest import snapshot_bytes
from features.registry import FeatureProfile
from research.contracts import BAR_MS, Span
from research.manifest import canonical_json, digest
from research.replay import EmaReference, SealedDecisionInput, decisions, seal_decisions
from shared.models import Direction
from strategy.ema_cross import EmaCrossStrategy
from tests.p1c_cases import authorized, candle, feed

W = BAR_MS
MARKET = MarketKey("FIXTURE", "4h")


def main() -> None:
    scope, design = authorized(MARKET)
    request = replace(design, start_ms=W, end_ms=11 * W, warmup_start_ms=W)
    stream = StreamKey(MARKET, "candle")
    trading = Span(start=3 * W, end=11 * W)
    bars = tuple(candle(request, i, key=MARKET, record_id=f"bar-{i}",
                        values=(100, 105, 99, 104, 100) if i in (3, 8) else (100, 100, 100, 100, 100))
                 for i in range(10))
    repair = candle(request, 0, key=MARKET, record_id="repair-0", supersedes="bar-0", available=W + 1,
                    values=(100, 121, 99, 120, 100))
    next_repair = candle(request, 3, key=MARKET, record_id="repair-3", supersedes="bar-3", available=4 * W + 1,
                         values=(100, 106, 99, 105, 100))
    conflict = candle(request, 4, key=MARKET, record_id="bar-4", values=(100, 102, 99, 101, 100))

    def selected(rows: tuple[CandleObservation, ...], lag: int = 0) -> tuple[SealedDecisionInput, ...]:
        return tuple(seal_decisions(scope, request, feed(request, {stream: rows}),
                                    FeatureProfile("shared-clock", (), decision_lag_ms=lag)))

    def shape(rows: tuple[SealedDecisionInput, ...]) -> tuple[bytes, ...]:
        return tuple(snapshot_bytes(item.snapshot) for item in rows)

    with_repairs = (bars[0], repair, *bars[1:4], next_repair, *bars[4:])
    clean = selected(bars)
    zero = selected(with_repairs)
    delayed = selected(with_repairs, 1)
    assert shape(zero) == shape(clean) and zero == clean
    for index, price in ((0, 120), (3, 105)):
        admitted = delayed[index]
        assert admitted.candle is not None and admitted.candle.bar.close == price
        assert admitted.cutoff_ms == (index + 1) * W + 1

    left = selected((*bars[:5], conflict, *bars[5:]))
    right = selected((*bars[:4], conflict, *bars[4:]))
    missing = selected((*bars[:4], *bars[5:]))
    unknown = selected((*bars[:4], replace(bars[4], quality="UNKNOWN"), *bars[5:]))
    assert shape(left) == shape(right)
    assert left[4].candle is right[4].candle is None

    class ObservedEma(EmaReference):
        def __init__(self) -> None:
            super().__init__()
            self.strategy = EmaCrossStrategy(fast=2, slow=3, atr_period=2)
            self.selected: list[tuple[str, int, str]] = []

        def observe(self, item: SealedDecisionInput):  # type: ignore[no-untyped-def]
            assert item.candle is not None
            self.selected.append((item.symbol, item.cutoff_ms, item.candle.evidence.record_id))
            return super().observe(item)

    output = {}
    for label, source in (("same_id_conflict", left), ("reversed_conflict", right), ("missing", missing),
                          ("unknown_quality", unknown)):
        ema, audit_consumer = ObservedEma(), ObservedEma()
        values = tuple(decisions(source, ema, trading))
        other = tuple(decisions(source, audit_consumer, trading))
        assert values == other and ema.selected == audit_consumer.selected
        assert values[3].intent is not None and values[8].intent == values[3].intent
        assert values[3].intent.direction == Direction.LONG
        assert (values[3].intent.stop_loss, values[3].intent.take_profit) == (98, 113)
        assert values[4].reason == "decision_candle_unavailable" and values[4].close_price is None
        assert all(item.intent is None for item in values[4:8])
        assert all(cutoff != 5 * W for _, cutoff, _ in ema.selected)
        output[label] = {"decision_sha256": digest(canonical_json([asdict(item) for item in values])),
                         "selected_evidence": ema.selected, "rewarmed_cutoff_ms": values[8].cutoff_ms}
    print(json.dumps(output, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()

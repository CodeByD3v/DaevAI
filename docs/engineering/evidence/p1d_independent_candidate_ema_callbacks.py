"""Verify exact registered W10 candidate and EMA callback inputs for both approved lags."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TypeAlias

from pytest import MonkeyPatch

from research import runner
from research.contracts import BAR_MS
from research.manifest import canonical_json, digest
from research.replay import SealedDecisionInput
from strategy.base import TradeIntent
from tests.test_p1d_study_fit import (
    test_registered_development_fits_each_fold_with_causal_label_lineage,
)

CallbackKey: TypeAlias = tuple[str, int, str, int, int]


def evidence_key(item: SealedDecisionInput) -> CallbackKey:
    assert item.candle is not None and not item.snapshot.abstain
    evidence = item.candle.evidence
    assert evidence.available_ms is not None and evidence.available_ms <= item.cutoff_ms
    return item.symbol, item.cutoff_ms, evidence.record_id, evidence.event_ms, evidence.available_ms


async def verify(root: Path, lag_ms: int) -> dict[str, object]:
    candidate_calls: list[list[CallbackKey]] = []
    ema_calls: list[list[CallbackKey]] = []

    class Candidate(runner._FixturePolicy):
        def __init__(self) -> None:
            super().__init__()
            self.recorded: list[CallbackKey] = []
            candidate_calls.append(self.recorded)

        def observe(self, item: SealedDecisionInput) -> TradeIntent | None:
            self.recorded.append(evidence_key(item))
            return super().observe(item)

    class EMA(runner.EmaReference):
        def __init__(self) -> None:
            super().__init__()
            self.recorded: list[CallbackKey] = []
            ema_calls.append(self.recorded)

        def observe(self, item: SealedDecisionInput) -> TradeIntent | None:
            self.recorded.append(evidence_key(item))
            return super().observe(item)

    with MonkeyPatch.context() as patch:
        patch.setattr(runner, "_FixturePolicy", Candidate)
        patch.setattr(runner, "EmaReference", EMA)
        await test_registered_development_fits_each_fold_with_causal_label_lineage(root, patch, lag_ms)
    assert len(candidate_calls) == len(ema_calls) == 3
    assert candidate_calls == ema_calls
    decisions = json.loads((root / "report" / "decisions.json").read_bytes())
    for callbacks, fold in zip(candidate_calls, decisions, strict=True):
        expected = {(item["symbol"], item["cutoff_ms"]) for item in fold["cohort"]
                    if item["reason"] not in ("decision_candle_unavailable", "required_features_unavailable")}
        assert {(symbol, cutoff) for symbol, cutoff, *_ in callbacks} == expected
        assert len(callbacks) == len(expected)
    first = candidate_calls[0]
    amended = next(key for key in first if key[:2] == ("AAA", 14 * BAR_MS + lag_ms))
    assert amended[2] == ("later-fill-evidence" if lag_ms else f"candle-{13 * BAR_MS}")
    assert all(key[:2] != ("BBB", 11 * BAR_MS + lag_ms) for key in first)
    return {
        "lag_ms": lag_ms,
        "calls_per_fold": list(map(len, candidate_calls)),
        "shared_callback_sha256": digest(canonical_json(candidate_calls)),
        "amended_or_original": amended,
        "required_abstention": ["BBB", 11 * BAR_MS + lag_ms],
        "real_data": 0,
        "official_seeds": 0,
    }


async def main(root: Path) -> list[dict[str, object]]:
    results = []
    for lag_ms in (0, 1):
        location = root / str(lag_ms)
        location.mkdir()
        results.append(await verify(location, lag_ms))
    return results


if __name__ == "__main__":
    with TemporaryDirectory(prefix="w10-candidate-ema-callbacks-") as scratch:
        print(json.dumps(asyncio.run(main(Path(scratch))), indent=2))

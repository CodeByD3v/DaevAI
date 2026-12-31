"""Registered-study arithmetic witness for recursive EMA rewarm on two markets."""

from __future__ import annotations

import asyncio
import json
from dataclasses import replace
from math import isclose
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from research.contracts import (
    ActivePolicy,
    Budget,
    Family,
    Fold,
    FoldDesign,
    ReadWindow,
    Registration,
    ScopeGrant,
    SourceIdentity,
    TrialPlan,
)
from research.datasets import SourceRow
from research.registry import Registry
from research.robustness import BootstrapSpec
from research.runner import Coordinator, StudyDesign, _SyntheticSource, runtime_identity
from research.study_fit import CandidateRegistration, candidate_code_identity
from tests.test_p1d_runner import FAMILY, PIN, W, span
from tests.test_p1d_snapshots import FixtureSource
from tests.test_p1d_study_fit import label

MARKETS = ("AAA", "BBB")
GAP_OPEN = 95
WARMUP = 35


def check_ema(report: dict[str, Any], fold: Fold, lag: int) -> int:
    oracle: dict[str, tuple[float, float, float, float, list[float], int]] = {}
    emitted = 0
    clocks = [(item["cutoff_ms"], item["symbol"]) for item in report["ema"]]
    assert clocks == sorted(set(clocks))
    assert clocks == [(item["cutoff_ms"], item["symbol"]) for item in report["cohort"]]
    for row in report["ema"]:
        name, cutoff = row["symbol"], row["cutoff_ms"]
        close_ms = cutoff - lag
        opened = close_ms // W - 1
        assert opened >= fold.validation.start // W - WARMUP
        assert row["release_ms"] == close_ms + bool(lag) * W
        if name == "BBB" and opened == GAP_OPEN:
            assert row["close_price"] is None
            assert row["reason"] == "decision_candle_unavailable" and row["intent"] is None
            oracle.pop(name)
            continue
        number = MARKETS.index(name)
        close = 100. + ((opened + 3 * number) % 17) / 5.
        assert row["close_price"] == close
        if name not in oracle:
            oracle[name] = close, close, close, 0., [], 1
            assert row["intent"] is None
            continue
        fast, slow, previous, atr, true_ranges, length = oracle[name]
        previous_difference = fast - slow
        # Independent recurrence using literal weights and true-range endpoints.
        fast = (11. * fast + 2. * close) / 13.
        slow = (25. * slow + 2. * close) / 27.
        true_range = max(close + 1.5, previous) - min(close - 1., previous)
        if length <= 14:
            true_ranges.append(true_range)
            atr = sum(true_ranges) / len(true_ranges)
        else:
            atr = (13. * atr + true_range) / 14.
        length += 1
        oracle[name] = fast, slow, close, atr, true_ranges, length
        difference = fast - slow
        acceptable = fold.validation.start < row["release_ms"] < fold.validation.end and length >= 27
        sign = int(previous_difference <= 0 < difference) - int(previous_difference >= 0 > difference)
        # Avoid relying on a floating-point tie at the first sample after initialization.
        if not acceptable or sign == 0:
            assert row["intent"] is None, row
            continue
        intent = row["intent"]
        assert intent is not None, row
        assert intent["direction"] == ("LONG" if sign > 0 else "SHORT")
        assert isclose(intent["stop_loss"], close - 2. * sign * atr, abs_tol=1e-10)
        assert isclose(intent["take_profit"], close + 3. * sign * atr, abs_tol=1e-10)
        assert intent["max_bars"] == 48
        emitted += 1
    return emitted


async def run(root: Path, lag: int) -> dict[str, Any]:
    identity = SourceIdentity(name="recursive-fixture", venue="synthetic", network="testnet", retained_root="recursive")
    window_specs: tuple[tuple[Family, int], ...] = (
        ("lifetime", 1), ("trade", 315), ("mark", 315), ("funding", 317), ("labels", 315),
    )
    windows = tuple(ReadWindow(family=family, event=span(0, stop), evidence=span(0, 320))
                    for family, stop in window_specs)
    grant = ScopeGrant(
        grant_id="capture", requester="fixture-owner", purpose="synthetic", source=identity,
        operations=("snapshot",), markets=MARKETS, evaluation=span(0, 315), windows=windows,
        development_end_ms=320 * W, closed_through_ms=315 * W, valid_until_ms=330 * W,
    )
    labels = [label(f"fit-{period}", "AAA", period, .5) for period in (49, 51, 147, 227)]
    if lag == 0:
        labels = [replace(item, event_ms=item.event_ms - 1, payload=(item.event_ms - 1, *item.payload[1:]))
                  for item in labels]
    rows: list[SourceRow] = labels
    source = _SyntheticSource(grant)
    for window in windows:
        async for item in source.rows(window):
            if (item.family, item.symbol, item.event_ms) == ("trade", "BBB", GAP_OPEN * W):
                # The old quality is unusable at the historical decision. The qualified correction
                # is visible before common financial adjudication.
                rows.append(replace(item, payload=(*item.payload[:9], "UNKNOWN", *item.payload[10:])))
                stamp = (GAP_OPEN + 3) * W
                item = replace(item, record_id="quality-repair", observed_ms=stamp, received_ms=stamp,
                               available_ms=stamp, payload=(*item.payload[:-2], item.record_id, None))
            rows.append(item)
    provider = FixtureSource(identity, tuple(sorted(rows, key=SourceRow.sort_prefix)))
    current = [ActivePolicy(requester=grant.requester, grants=(grant,), protected=())]
    registry = Registry(root / "registry.sqlite", clock=lambda: 320 * W)
    coord = Coordinator(registry, root, "recursive", lambda: current[0], quota_bytes=1 << 28,
                        clock=lambda: 320 * W, sources={identity: provider})
    stored = await coord.snapshot("capture", root / "scope")
    replay = grant.model_copy(update={"grant_id": "replay", "snapshots": (stored,),
                                      "operations": ("plan", "run-development", "verify")})
    current[0] = ActivePolicy(requester=grant.requester, grants=(grant, replay), protected=())
    design = StudyDesign(
        runtime_sha256=runtime_identity(), candidate=CandidateRegistration(
            method="synthetic-parity-fit.v1", source_sha256=candidate_code_identity(),
        ), adjudication_ms=318 * W, profile_id="recursive-ema", timing_evidence_ref="synthetic-clock",
        required_features=("taker_buy_imbalance.v1",),
        inference=BootstrapSpec(family=FAMILY, block_lengths=(1,), resamples=999,
                                alpha=.05, seed=37, plausibility_sha256=PIN),
        minimum_effect=.01, target_power=.8, max_report_bytes=8 << 20,
    )
    folds = FoldDesign(mode="expanding", warmup_periods=WARMUP, decision_lag_ms=lag,
                       reuse_validation=False, embargo_ms=W, folds=(
        Fold(fold_id="a", train=span(40, 60), validation=span(80, 144)),
        Fold(fold_id="b", train=span(40, 150), validation=span(160, 224)),
        Fold(fold_id="c", train=span(40, 230), validation=span(240, 304)),
    ))
    registered = Registration(
        registration_id="recursive", owner_approval="fixture-owner", independent_reviewer="fixture-review",
        hypothesis="recursive EMA rewarm", registered_ms=0, purpose="synthetic", grant_sha256=replay.sha256,
        dataset_sha256=stored.manifest_sha256, replay_sha256=design.sha256, policy_sha256=current[0].sha256,
        specification_sha256=PIN, endpoint="mean-paired-return", deadline_ms=325 * W, folds=folds,
        candidate_budget=Budget(configurations=1, fits=3, evaluations=27),
        control_budget=Budget(configurations=0, fits=0, evaluations=0), retry_limit=0,
    )
    registry.register(registered)
    registry.enroll_design("recursive", design.canonical_bytes)
    registry.enroll_trial(TrialPlan(trial_id="compute", registration_id="recursive", configuration_sha256=design.sha256,
                                   kind="candidate", units=registered.candidate_budget))
    folder = root / "result"
    result = coord.run_development("recursive", "compute", stored.acquisition_id, folder)
    semantic = coord.verify("recursive", result.run_id)["semantic"]
    assert isinstance(semantic, dict) and semantic["status"] == "RECORDED"
    records = json.loads((folder / "decisions.json").read_bytes())
    counts = [check_ema(item, fold, lag) for item, fold in zip(records, folds.folds, strict=True)]
    assert all(counts)
    financial = json.loads((folder / "financial.json").read_bytes())
    ema_trades = sum(len(arm["trades"]) for arm in financial if arm["arm"] == "ema")
    assert len(financial) == 36 and ema_trades > 0
    fold_bounds = {fold.fold_id: fold.validation for fold in folds.folds}
    for arm in financial:
        bounds = fold_bounds[arm["fold_id"]]
        assert arm["equity"][0] == [bounds.start, design.initial_equity]
        assert arm["equity"][-1][0] == bounds.end
        for trade in arm["trades"]:
            assert bounds.start + W <= trade["entry_time_ms"] < bounds.end
            assert trade["exit_time_ms"] <= bounds.end
    assert provider.opens == 1
    return {"lag_ms": lag, "warmup_bars": WARMUP, "fold_intents": counts,
            "financial_arms": len(financial), "ema_trades": ema_trades, "repaired_gap_close_ms": (GAP_OPEN + 1) * W}


if __name__ == "__main__":
    with TemporaryDirectory(prefix="p1d-recursive-ema-") as temporary:
        root = Path(temporary)
        output = []
        for lag in (0, 1):
            case = root / str(lag)
            case.mkdir()
            output.append(asyncio.run(run(case, lag)))
        print(json.dumps(output, indent=2))

"""Registered two-market fitting uses causal P1-C input and admissible label revisions."""

from __future__ import annotations

import json
from dataclasses import asdict, replace
from hashlib import sha256
from pathlib import Path

import pytest

from backtest.engine import Backtester
from backtest.mark import MarkHistory
from backtest.models import BacktestConfig
from research.contracts import (
    ActivePolicy,
    Budget,
    Fold,
    FoldDesign,
    ReadWindow,
    Registration,
    ResearchError,
    ScopeGrant,
    SourceIdentity,
    Span,
    TrialPlan,
)
from research.datasets import SourceRow
from research.manifest import canonical_json, digest
from research.registry import Registry
from research.replay import execution_projection, stress_costs
from research.robustness import BootstrapSpec
from research.runner import Coordinator, StudyDesign, _SyntheticSource, runtime_identity
from research.study_fit import CandidateRegistration, candidate_code_identity
from shared.models import Direction
from strategy.base import TradeIntent
from tests.test_backtest_mark_liquidation import Scripted
from tests.test_p1d_runner import FAMILY, PIN, W, span
from tests.test_p1d_snapshots import FixtureSource


def label(
    id_: str, market: str, period: int, payoff: float | None, *,
    outcome: str = "resolved", available: int | None = None, parent: str | None = None,
    unknown: bool = False, tail: int | None = None,
) -> SourceRow:
    decision = period * W + 1
    endpoint = (period + 1 if tail is None else tail) * W
    stamp = None if unknown else (endpoint if available is None else available)
    return SourceRow("labels", market, decision, "outcome", id_, endpoint, endpoint, stamp,
                     None if unknown else "fixture-receipt",
                     (decision, endpoint, outcome, payoff, parent, "visibility-unproved" if unknown else None))


@pytest.mark.asyncio
@pytest.mark.parametrize("lag_ms", (0, 1))
async def test_registered_development_fits_each_fold_with_causal_label_lineage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, lag_ms: int,
) -> None:
    windows = (
        ReadWindow(family="lifetime", event=span(0, 1), evidence=span(0, 39)),
        ReadWindow(family="trade", event=span(0, 35), evidence=span(0, 39)),
        ReadWindow(family="mark", event=span(0, 35), evidence=span(0, 39)),
        ReadWindow(family="funding", event=span(0, 37), evidence=span(0, 39)),
        ReadWindow(family="labels", event=span(0, 35), evidence=span(0, 39)),
    )
    source = SourceIdentity(name="fit-fixture", venue="synthetic", network="testnet", retained_root="fixture")
    grant = ScopeGrant(grant_id="extract", requester="test-owner", purpose="synthetic", source=source,
                       operations=("snapshot",), markets=("AAA", "BBB"), evaluation=span(0, 35), windows=windows,
                       development_end_ms=39 * W, closed_through_ms=35 * W, valid_until_ms=50 * W)
    rows: list[SourceRow] = [
        label("purged", "AAA", 1, .4, tail=7),
        label("unknown", "AAA", 2, .5, unknown=True),
        label("terminal", "AAA", 3, None, outcome="terminal"),
        label("gap-masked", "BBB", 3, .5),
        label("required-masked", "BBB", 4, .6),
        label("z-original", "AAA", 4, .9),
        label("a-amendment", "AAA", 4, -.8, available=6 * W + 20, parent="z-original"),
        label("unresolved-one", "BBB", 5, .7),
        label("unresolved-two", "BBB", 5, -.7),
        label("timeout", "AAA", 5, None, outcome="timeout"),
        label("ambiguous", "BBB", 2, None, outcome="ambiguous"),
        label("cal-a", "AAA", 7, .6),
        label("old-validation", "AAA", 11, 2.),
        label("post-validation-embargo", "AAA", 15, 1.2),
        label("cal-b", "AAA", 16, .6),
        label("cal-c", "AAA", 25, .6),
    ]
    if lag_ms == 0:
        rows = [replace(row, event_ms=row.event_ms - 1, payload=(row.event_ms - 1, *row.payload[1:]))
                for row in rows]
    fixture = _SyntheticSource(grant)
    for window in windows:
        async for row in fixture.rows(window):
            if row.family == "trade" and row.symbol == "BBB" and row.event_ms == 2 * W:
                row = replace(row, payload=(*row.payload[:9], "UNKNOWN", *row.payload[10:]))
            if row.family == "trade" and row.symbol == "BBB" and row.event_ms in (3 * W, 10 * W):
                row = replace(row, payload=(*row.payload[:6], None, None, *row.payload[8:]))
            if row.family == "mark" and row.symbol == "AAA" and row.event_ms == 11 * W:
                row = replace(row, payload=(*row.payload[:2], 1., *row.payload[3:]))
            if row.family == "trade" and row.symbol == "BBB" and row.event_ms == 13 * W:
                opening = float(str(row.payload[0]))
                row = replace(row, payload=(opening, opening + 12, opening - 10, *row.payload[3:]))
            rows.append(row)
            if row.family == "trade" and row.symbol == "AAA" and row.event_ms == 13 * W:
                rows.append(replace(
                    row, record_id="later-fill-evidence", observed_ms=14 * W + 1, received_ms=14 * W + 1,
                    available_ms=14 * W + 1, payload=(*row.payload[:3], float(str(row.payload[3])) + .125,
                                                     *row.payload[4:-2], row.record_id, None),
                ))
    policy = [ActivePolicy(requester=grant.requester, grants=(grant,), protected=())]
    registry = Registry(tmp_path / "trials.sqlite", clock=lambda: 38 * W)
    provider = FixtureSource(source, tuple(sorted(rows, key=SourceRow.sort_prefix)))
    coordinator = Coordinator(registry, tmp_path, "fixture", lambda: policy[0], quota_bytes=1 << 28,
                              clock=lambda: 38 * W, sources={source: provider})
    reference = await coordinator.snapshot(grant.grant_id, tmp_path / "bundle")
    replay = grant.model_copy(update={"grant_id": "replay", "snapshots": (reference,),
                                      "operations": ("plan", "run-development", "verify")})
    policy[0] = ActivePolicy(requester=grant.requester, grants=(grant, replay), protected=())
    folds = FoldDesign(mode="expanding", reuse_validation=False, embargo_ms=W, warmup_periods=1,
                       decision_lag_ms=lag_ms, timeout_negative=True, folds=(
        Fold(fold_id="a", train=span(1, 6), calibration=span(7, 9), validation=span(10, 15)),
        Fold(fold_id="b", train=span(1, 14), calibration=span(16, 18), validation=span(19, 24)),
        Fold(fold_id="c", train=span(1, 23), calibration=span(25, 27), validation=span(28, 33)),
    ))
    candidate = CandidateRegistration(method="synthetic-parity-fit.v1", source_sha256=candidate_code_identity())
    design = StudyDesign(runtime_sha256=runtime_identity(), candidate=candidate, adjudication_ms=37 * W,
                         profile_id="synthetic-fit", timing_evidence_ref="synthetic-lag", required_features=("taker_buy_imbalance.v1",),
                         inference=BootstrapSpec(family=FAMILY, block_lengths=(1,), resamples=999,
                                                 alpha=.05, seed=17, plausibility_sha256=PIN),
                         minimum_effect=.001, target_power=.8, max_report_bytes=8 << 20)
    record = Registration(
        registration_id="fitted-study", owner_approval="fixture-owner", independent_reviewer="fixture-review",
        hypothesis="synthetic fit lifecycle", registered_ms=0, purpose="synthetic", grant_sha256=replay.sha256,
        dataset_sha256=reference.manifest_sha256, replay_sha256=design.sha256, policy_sha256=policy[0].sha256,
        specification_sha256=PIN, endpoint="paired-return", deadline_ms=40 * W, folds=folds,
        candidate_budget=Budget(configurations=1, fits=6, evaluations=27),
        control_budget=Budget(configurations=0, fits=0, evaluations=0), retry_limit=0,
    )
    registry.register(record)
    registry.enroll_design(record.registration_id, design.canonical_bytes)
    for name, fits in (("wrong-budget", 5), ("fitted", 6)):
        registry.enroll_trial(TrialPlan(trial_id=name, registration_id=record.registration_id,
                                       configuration_sha256=design.sha256, kind="candidate",
                                       units=Budget(configurations=1, fits=fits, evaluations=27)))
    with monkeypatch.context() as spies:
        spies.setattr(coordinator.store, "open_snapshot", lambda *_a, **_k: pytest.fail("opened an invalid fit"))
        with pytest.raises(ResearchError, match="trial_work_mismatch"):
            coordinator.run_development(record.registration_id, "wrong-budget", reference.acquisition_id,
                                        tmp_path / "wrong")
        wrong = candidate.model_copy(update={"source_sha256": "0" * 64})
        with pytest.raises(ResearchError, match="candidate_fit_unapproved"):
            coordinator._plan(record, coordinator._lease(replay, "plan"), design.model_copy(update={"candidate": wrong}))
    assert registry.trials(record.registration_id) == ()
    output = tmp_path / "report"
    run = coordinator.run_development(record.registration_id, "fitted", reference.acquisition_id, output)
    manifest = coordinator.verify(record.registration_id, run.run_id)
    assert manifest["semantic"]["status"] == "RECORDED"
    fitted = json.loads((output / "fits.json").read_bytes())
    assert [item["status"] for item in fitted] == ["AVAILABLE"] * 3
    assert all(item["calibration"]["samples"] == 1 and item["source_sha256"] == candidate.source_sha256
               for item in fitted)
    for fit in fitted:
        projection = {key: fit[key] for key in ("source_sha256", "selection_parity", "enabled", "training", "calibration")}
        assert fit["state_sha256"] == digest(canonical_json(projection))
    assert fitted[0]["training"]["parity_votes"] == [1, -1] and fitted[0]["selection_parity"] == 0
    assert fitted[1]["training"]["cohort_sha256"] != fitted[0]["training"]["cohort_sha256"]
    assert dict(fitted[0]["training"]["exclusions"])["decision_candle_unavailable"] == 1
    assert dict(fitted[0]["training"]["exclusions"])["required_features_unavailable"] == 1
    admitted = json.loads((output / "labels.json").read_bytes())
    membership = {(item["fold_id"], item["partition"], item["label"]["label_id"]): item["reason"] for item in admitted}
    assert membership["a", "train", "z-original"] is None and ("a", "train", "a-amendment") not in membership
    assert membership["b", "train", "a-amendment"] is None and ("b", "train", "z-original") not in membership
    assert membership["a", "train", "timeout"] is None
    assert membership["a", "train", "ambiguous"] == "label_ambiguous"
    assert membership["a", "train", "terminal"] == "label_terminal"
    assert membership["a", "train", "purged"] == "label_purged"
    assert membership["a", "train", "unknown"] == "label_unproved"
    assert membership["c", "train", "post-validation-embargo"] == "label_embargoed"
    assert "label_conflicting_versions" in membership.values()
    assert membership["b", "train", "old-validation"] == "label_embargoed"
    finances = json.loads((output / "financial.json").read_bytes())
    assert len(finances) == 36 and all(item["requested_markets"] == item["replayed_markets"] for item in finances)
    assert all(
        deal["entry_time_ms"] >= (folds.folds[0].validation.start + W)
        for arm in finances if arm["fold_id"] == "a" for deal in arm["trades"]
    )
    observed = json.loads((output / "decisions.json").read_bytes())
    first = observed[0]
    assert any(item["symbol"] == "BBB" and item["reason"] == "required_features_unavailable"
               for item in first["cohort"])
    for report in observed:
        assert [(row["symbol"], row["cutoff_ms"], row["close_price"]) for row in report["cohort"]] == [
            (row["symbol"], row["cutoff_ms"], row["close_price"]) for row in report["ema"]
        ]
    revised = next(row for row in first["cohort"] if row["symbol"] == "AAA" and row["cutoff_ms"] == 14 * W + lag_ms)
    assert revised["close_price"] == pytest.approx(102.6 + (.125 if lag_ms else 0.))
    assert any(deal["exit_reason"] == "LIQUIDATED"
               for arm in finances if arm["fold_id"] == "a" for deal in arm["trades"])
    with coordinator.store.open_snapshot(coordinator._lease(replay, "run-development", reference), reference) as kept:
        config = BacktestConfig(timeframe="4h", liquidation_source="mark", funding_mode="strict",
                                initial_equity=design.initial_equity, leverage=design.leverage,
                                max_positions=design.max_positions, risk_per_trade=design.risk_per_trade)
        for fold_index, fold in enumerate(folds.folds):
            span_ = fold.validation
            clock = design.adjudication_ms
            selected = {}
            for row in kept.rows():
                market_key = (row.family, row.event_ms, row.symbol)
                if row.available_ms is None or row.available_ms > clock:
                    continue
                if ((row.family == "trade" and span_.start - W <= row.event_ms < span_.end)
                        or (row.family == "mark" and span_.start <= row.event_ms < span_.end)
                        or (row.family == "funding" and row.kind == "regular"
                            and span_.start <= row.event_ms <= span_.end)):
                    # This fixture contains exactly one explicit in-order supersession.
                    selected[market_key] = row
            expected = sha256(b"daevai.execution-input.v1\n")
            for row in selected.values():
                expected.update(canonical_json(asdict(row)) + b"\n")
            evidence = observed[fold_index]["provenance"]
            assert evidence["adjudication_ms"] == clock
            assert evidence["adjudicated_input_sha256"] == expected.hexdigest()
            assert sum(evidence["adjudicated_counts"].values()) == len(selected)
            if fold_index == 0:
                corrected = selected["trade", 13 * W, "AAA"]
                assert corrected.record_id == "later-fill-evidence"
            projection = execution_projection(
                kept.rows(), ("AAA", "BBB"), span_, config, adjudication_ms=design.adjudication_ms,
                warmup_start_ms=span_.start - W, funding_window=Span(start=span_.start, end=span_.end + 1),
            )
            marks = MarkHistory("4h", span_.start, span_.end, projection.marks, span_.end)
            state = fitted[fold_index]
            for arm in (row for row in finances if row["fold_id"] == fold.fold_id and row["arm"] != "cash"):
                name = arm["arm"]
                cohort = observed[fold_index]["ema" if name == "ema" else "cohort"]
                orders = {}
                for row in cohort:
                    intent = row["intent"]
                    if intent is None or not span_.start < row["release_ms"] < span_.end:
                        continue
                    if name == "candidate" and (
                        row["cutoff_ms"] // W % 2 != state["selection_parity"] or not state["enabled"]
                    ):
                        continue
                    orders[row["symbol"], row["release_ms"] - W] = TradeIntent(
                        **{**intent, "direction": Direction(intent["direction"])},
                    )
                direct = Backtester(stress_costs(config, arm["factor"]), Scripted(orders), projection.funding).run(
                    projection.trade, trade_from_ms=span_.start, mark_history=marks,
                )
                assert canonical_json(direct.equity_curve) == canonical_json(arm["equity"])
                assert canonical_json([asdict(trade) for trade in direct.trades]) == canonical_json(arm["trades"])
    assert provider.opens == 1

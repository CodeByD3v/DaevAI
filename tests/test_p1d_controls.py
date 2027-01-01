"""Exact Monte Carlo arithmetic and immutable control acceptance fixtures."""

import json
import sqlite3
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import asdict, replace
from fractions import Fraction
from hashlib import sha256
from math import comb
from pathlib import Path
from statistics import NormalDist
from threading import Barrier

import pytest

from backtest.models import BacktestConfig
from research import control_generator
from research.contracts import ResearchError
from research.control_artifacts import verify_control_artifact
from research.control_generator import FAMILY, calibrate, pilot_programme
from research.controls import (
    ControlProgramme,
    ControlScenario,
    ControlUsage,
    ControlWork,
    OfficialHostEnvelope,
    PolicyActivation,
    ProgrammeBudget,
    Replication,
    control_schedule_sha256,
    engineering_envelope,
    exact_binomial_limits,
    null_acceptance_probability,
    run_control_pilot,
    run_controls,
    screen,
)
from research.folds import IndexedLabel, Membership
from research.limits import OfficialHostQualification
from research.manifest import canonical_json, digest
from research.registry import Registry
from research.robustness import BootstrapSpec, seed_for
from tools.benchmark_p1d import _portfolio


def test_exact_count_cutoffs_and_operative_policy_gate() -> None:
    scenario = ControlScenario(scenario_id="null", kind="null", proof_sha256="a" * 64)
    rows = tuple(Replication(index=index, detected=index < 44) for index in range(600))
    with pytest.raises(ResearchError, match="control_policy_unapproved"):
        screen(scenario, rows, activated=False)
    result = screen(scenario, rows, activated=True)
    assert result.accepted and result.detections == 44
    assert result.upper == pytest.approx(.093289150314, abs=1e-11)
    assert not screen(scenario, tuple(Replication(index=i, detected=i < 45) for i in range(600)),
                      activated=True).accepted
    with pytest.raises(ResearchError, match="control_incomplete"):
        screen(scenario, rows[:-1], activated=True)
    with pytest.raises(ResearchError, match="control_incomplete"):
        screen(scenario, (*rows[:-1], Replication(index=599, detected=None)), activated=True)
    assert null_acceptance_probability(600, 44, Fraction(1, 20)) == pytest.approx(.994892952852)
    assert null_acceptance_probability(600, 44, Fraction(1, 10)) == pytest.approx(.014581628261)


def test_known_edge_detection_does_not_require_economic_pass() -> None:
    scenario = ControlScenario(scenario_id="edge", kind="alternative", hypothesis_id="ema",
                               proof_sha256="e" * 64)
    records = tuple(Replication(index=i, detected=i < 454) for i in range(600))
    result = screen(scenario, records, activated=True)
    assert result.accepted and result.lower == pytest.approx(.726112166310, abs=1e-11)
    assert exact_binomial_limits(0, 10)[1] == pytest.approx(1 - .05**.1, abs=1e-13)
    assert exact_binomial_limits(10, 10)[0] == pytest.approx(.05**.1, abs=1e-13)
    assert not screen(scenario, tuple(Replication(index=i, detected=i < 453) for i in range(600)),
                      activated=True).accepted


def test_legacy_and_approved_operating_characteristics_against_integer_oracle() -> None:
    def cdf(trials: int, count: int, rate: Fraction) -> Fraction:
        num, den = rate.as_integer_ratio()
        return Fraction(sum(comb(trials, i) * num**i * (den - num)**(trials - i)
                            for i in range(count + 1)), den**trials)

    good_null, bad_null = Fraction(1, 20), Fraction(1, 10)
    good_edge, bad_edge = Fraction(4, 5), Fraction(7, 10)
    false_block, false_accept = Fraction(8, 1000), Fraction(25, 1000)
    assert 1 - cdf(400, 30, good_null) > false_block >= 1 - cdf(400, 31, good_null)
    assert cdf(400, 28, bad_null) <= false_accept < cdf(400, 29, bad_null)
    for trials, count, rate in ((400, 20, good_null), (400, 319, good_edge), (600, 44, good_null),
                                (600, 44, bad_null), (600, 453, good_edge), (600, 453, bad_edge)):
        assert null_acceptance_probability(trials, count, rate) == pytest.approx(float(cdf(trials, count, rate)),
                                                                                abs=1e-14)
    assert 3 * (1 - cdf(600, 44, good_null)) + 6 * cdf(600, 453, good_edge) <= Fraction(1, 20)
    assert max(cdf(600, 44, bad_null), 1 - cdf(600, 453, bad_edge)) <= false_accept


def programme() -> tuple[PolicyActivation, ControlProgramme]:
    pin = "a" * 64
    policy = PolicyActivation(approval_ref="fixture-owner", approved_specification_sha256=pin, activated_ms=1)
    family = tuple(f"comparison-{index}" for index in range(6))
    controls = ControlProgramme(
        programme_id="fixture", activated_policy_sha256=policy.sha256, family=family, seed=6, folds=3,
        budget_probe_sha256=pin, measured_replay_ms=2, measured_inference_ms=1,
        measured_bytes_per_replication=100,
        scenarios=tuple(ControlScenario(scenario_id=f"null-{i}", kind="null", proof_sha256=pin) for i in range(3))
        + tuple(ControlScenario(scenario_id=key, kind="alternative", hypothesis_id=key, proof_sha256=pin)
                for key in family),
    )
    return policy, controls


def budget(controls: ControlProgramme, **changes) -> ProgrammeBudget:
    body = {"programme_sha256": controls.sha256, "approval_ref": "fixture-owner", "engine_calls": 97_200,
            "inference_calls": 5400, "fit_calls": 0, "elapsed_ms": 220_000,
            "artifact_bytes": 540_000, "peak_rss_bytes": 512 << 20, **changes}
    return ProgrammeBudget.model_validate(body)


def test_exact_policy_activation_does_not_authorize_compute(tmp_path: Path) -> None:
    registry = Registry(tmp_path / "research.sqlite")
    policy, controls = programme()
    assert controls.engine_calls == 97_200
    with pytest.raises(ResearchError, match="control_policy_unapproved"):
        run_controls(controls, registry)
    registry.activate_control_policy(policy)
    with pytest.raises(ResearchError, match="control_budget_unapproved"):
        run_controls(controls, registry)
    registry.approve_control_budget(budget(controls, engine_calls=97_199))
    with pytest.raises(ResearchError, match="control_budget_exhausted"):
        run_controls(controls, registry)


def test_control_reservation_survives_invalid_replacement_and_process_restart(tmp_path: Path) -> None:
    path = tmp_path / "research.sqlite"
    registry = Registry(path, max_bytes=32 << 20)
    one = pilot_programme(6, "pilot-compete-one")
    other = pilot_programme(6, "pilot-compete-two")
    enrolled = engineering_envelope((one, other), approval_ref="fixture-owner",
                                    registry_bytes=32 << 20, transient_bytes=16 << 20)
    registry.enroll_control_engineering(enrolled.model_copy(update={"engine_calls": 162}))
    barrier = Barrier(2)

    def compete(item: ControlProgramme) -> str:
        registrar = Registry(path, max_bytes=32 << 20)
        barrier.wait(timeout=5)
        try:
            registrar.begin_control_pilot(item)
        except ResearchError as error:
            assert error.reason == "control_programme_busy"
            return ""
        return item.programme_id

    with ThreadPoolExecutor(2) as worker:
        winners = [name for name in worker.map(compete, (one, other)) if name]
    winner, = winners
    name = one.scenarios[0].scenario_id
    next_name = one.scenarios[1].scenario_id
    seed = seed_for(one.seed, f"pilot-{name}", 0)
    with pytest.raises(ResearchError, match="control_attempt_mismatch"):
        registry.log_control_attempt(winner, name, 0, seed + 1)
    registry.log_control_attempt(winner, name, 0, seed)
    usage = ControlUsage(18, 1, 0, 180_001, 10 << 20, 12)
    with pytest.raises(ResearchError, match="control_budget_exhausted"):
        registry.complete_control_attempt(winner, name, 0, True, usage=usage)
    with pytest.raises(ResearchError, match="control_attempt_consumed"):
        registry.log_control_attempt(winner, name, 0, seed)
    with pytest.raises(ResearchError, match="control_incomplete"):
        registry.log_control_attempt(winner, next_name, 0, seed_for(one.seed, f"pilot-{next_name}", 0))
    winner_plan = one if winner == one.programme_id else other
    Registry(path).interrupt_controls(winner)
    with pytest.raises(ResearchError, match="control_programme_consumed"):
        Registry(path, max_bytes=32 << 20).begin_control_pilot(winner_plan)
    with pytest.raises(ResearchError, match="control_pilot_budget_exhausted"):
        Registry(path, max_bytes=32 << 20).begin_control_pilot(other if winner_plan == one else one)
    unlisted = one.model_copy(update={"programme_id": "pilot-unlisted"})
    with pytest.raises(ResearchError, match="control_pilot_unenrolled"):
        registry.begin_control_pilot(unlisted)


def test_actual_control_meter_blocks_last_arm_artifacts_timeout_and_rss(monkeypatch) -> None:
    _, controls = programme()
    config, execution = _portfolio(1, 8)
    work = ControlWork(budget(controls, engine_calls=1, artifact_bytes=4))
    assert work.replay(config, execution, (), name="fixture").replayed_symbols == ["M000"]
    assert work.usage.engine_calls == 1
    with pytest.raises(ResearchError, match="control_engine_budget"):
        work.replay(config, execution, (), name="overflow")
    assert work.retain(b"1234") == b"1234"
    with pytest.raises(ResearchError, match="control_artifact_budget"):
        work.retain(b"x")
    with pytest.raises(ResearchError, match="worker_rss_limit"):
        ControlWork(budget(controls, peak_rss_bytes=1)).check()

    clock = [0.0]
    monkeypatch.setattr("research.limits.monotonic", lambda: clock[0])
    last = ControlWork(budget(controls, engine_calls=1, elapsed_ms=100))

    def timeout(_config: BacktestConfig, *_args, **kwargs):
        clock[0] = .2
        kwargs["resource_check"]()

    monkeypatch.setattr("research.controls.run_fold_arm", timeout)
    with pytest.raises(ResearchError, match="worker_timeout"):
        last.replay(config, execution, (), name="final")
    assert last.usage.engine_calls == 1


def independent_rewards(multiplier: Fraction) -> tuple[Fraction, Fraction]:
    fee = multiplier / 1000
    entry = 100 + multiplier / 10
    exposure = Fraction(1, 100) / (entry - 95)
    debit = entry * (1 + fee)
    return (exposure * ((95 - 95 * fee) * (1 - fee) - debit),
            exposure * (105 * (1 - fee) - debit))


def test_whole_block_permutation_changes_a_causal_model_when_old_score_is_invariant() -> None:
    # Both blocks have the same mask but opposite feature/label signs.
    feature_rows = ((None, None),) + ((1., -1.),) * 7 + ((None, None),) + ((-1., 1.),) * 7
    labels = feature_rows
    moved = labels[8:] + labels[:8]

    def old_score(rows: tuple[tuple[float | None, float | None], ...]) -> float:
        return sum((1 if i % 8 in (2, 4) else -1) * (a - b)
                   for i, (a, b) in enumerate(rows) if a is not None and b is not None)

    assert old_score(labels) == old_score(moved) == 0
    assert control_generator._fit_slope(feature_rows, labels) == 1.
    assert control_generator._fit_slope(feature_rows, moved) == -1.
    assert control_generator._fit_slope(feature_rows, moved) * 1.5 == -1.5


def test_fit_ignores_a_label_from_the_validation_partition(monkeypatch) -> None:
    _, controls = programme()
    scenario = pilot_programme(20261229).scenarios[1]
    dataset = control_generator.replication_dataset(scenario, 3, 1729)
    plan = control_generator._folds(3, scenario.proof_sha256, True, dataset.sha256)
    fold = plan.folds[0]
    first = ControlWork(budget(controls, fit_calls=1))
    reference = control_generator._permuted_fit(control_generator._training_rows(dataset, plan, fold), fold.fold_id, 1729, first)
    assert first.usage.fit_calls == 1
    original = control_generator.admit_labels

    def with_validation(*args):
        yield from original(*args)
        t = fold.validation.start
        label = IndexedLabel(label_id="outside-training", symbol="A", decision_ms=t, execution_ms=t,
                             endpoint_ms=t + control_generator.BAR_MS, available_ms=t + control_generator.BAR_MS,
                             outcome="resolved", net_r=1e9)
        yield Membership(fold_id=fold.fold_id, partition="validation", label=label)

    monkeypatch.setattr(control_generator, "admit_labels", with_validation)
    replayed = ControlWork(budget(controls, fit_calls=1))
    assert control_generator._permuted_fit(control_generator._training_rows(dataset, plan, fold), fold.fold_id, 1729, replayed) == reference
    assert replayed.usage.fit_calls == 1
    with pytest.raises(ResearchError, match="control_fit_budget"):
        replayed.start_fit()
    spec = BootstrapSpec(family=("cash",), block_lengths=(1,), resamples=999, alpha=.05,
                         seed=1729, plausibility_sha256="a" * 64)
    with pytest.raises(ResearchError, match="control_inference_budget"):
        ControlWork(budget(controls, inference_calls=0)).inference((), spec)


def independent_variance(mean: float, active: float, squared: float, *, relative: bool) -> tuple[float, float]:
    gamma = []
    for lag in range(8):
        physical_pairs = []
        for left in range(96 - lag):
            right = left + lag
            left_active, right_active = left % 8 in (2, 4), right % 8 in (2, 4)
            left_mean, right_mean = active * left_active, active * right_active
            product = left_mean * right_mean
            if left // 8 == right // 8:
                product = squared if left_active and right_active and (left == right or not relative) else 0.
            physical_pairs.append(product - mean * (left_mean + right_mean) + mean * mean)
        gamma.append(sum(physical_pairs) / 96)
    variance = max(gamma[0], *(gamma[0] + sum(2 * (1 - lag / length) * gamma[lag] for lag in range(1, length))
                               for length in (4, 6, 8)))
    return gamma[0], variance


def test_design_truth_before_opening_any_replication_seed() -> None:
    normal = NormalDist()
    z = normal.inv_cdf(119 / 120) + normal.inv_cdf(.8)
    for cost, multiplier in (("base", Fraction(1)), ("stress", Fraction(3, 2))):
        loss, win = independent_rewards(multiplier)
        # There are two nonoverlapping trades every eight observations, fixed
        # sizing, and simultaneous A/B alternatives share the same constraints.
        assert (loss + win) / 8 < 0
        for reference in ("cash", "ema", "take-all"):
            values = calibrate(f"{reference}-{cost}", 3)
            if reference == "take-all":
                # A is preferred once and B once. When A is preferred both arms
                # execute A. The second slot compares Bernoulli rates separated
                # by 2d. Shared shocks cancel in expectation, as do fixed fees.
                mean = float(win - loss) * (2 * values.preference_edge) / 8
                d = values.preference_edge
                split = .5 + d
                # In the selected-B slot, the two indicators disagree with
                # probability 2d in a shared draw and q²+(1-q)² independently.
                discordance = (2 * d + split**2 + (1 - split)**2) / 2
                squared = discordance * float((win - loss)**2) / 2
            else:
                p = values.probability
                mean = (p * float(win) + (1 - p) * float(loss)) / 4
                squared = p * float(win**2) + (1 - p) * float(loss**2)
            gamma0, variance = independent_variance(mean, 4 * mean, squared, relative=reference == "take-all")
            assert values.expected_effect == pytest.approx(mean, abs=1e-15)
            assert values.gamma0 == pytest.approx(gamma0, abs=1e-15)
            assert values.planning_variance == pytest.approx(variance, abs=1e-15)
            assert values.expected_effect == pytest.approx(z * (variance / 288) ** .5, abs=1e-14)


def test_joined_stochastic_pilot_uses_real_fills_and_completes_consumed_ledger(tmp_path: Path) -> None:
    path = tmp_path / "pilot.sqlite"
    registry = Registry(path, max_bytes=32 << 20)
    plan = pilot_programme(20261228)
    registry.enroll_control_engineering(engineering_envelope(
        (plan,), approval_ref="fixture-owner", registry_bytes=32 << 20, transient_bytes=16 << 20,
    ))
    pilot = run_control_pilot(plan, registry)
    assert pilot["engineering"] is True
    assert registry.control_progress(plan.programme_id) == {
        "state": "COMPLETED", "reason": None, "started": 9, "completed": 9, "invalid": 0, "scheduled": 9,
        "unfinished": 0, "consumed": True,
    }
    with sqlite3.connect(path) as db:
        saved = db.execute("SELECT sha, body FROM control_result_artifacts_v1 ORDER BY scenario_id").fetchall()
        assert db.execute("SELECT SUM(engine_calls), SUM(inference_calls), SUM(fit_calls), SUM(artifact_bytes)"
                          " FROM control_result_usage_v1").fetchone() == (162, 9, 3, sum(len(body) for _, body in saved))
    for sha, body in saved:
        assert digest(body) == sha
        row = json.loads(body)
        assert len(row["inference"]["lengths"]) == 3 and len(row["ledger"]) == 18
        assert tuple(c["hypothesis_id"] for c in row["inference"]["lengths"][0]["comparisons"]) == FAMILY
        assert len(row["fits"]) == (3 if row["scenario"] == "permuted-label" else 0)
        for evidence, fold in zip(row["availability"], row["fold_plan"]["design"]["folds"], strict=True):
            start = fold["validation"]["start"]
            if start == 192 * control_generator.BAR_MS:
                assert evidence["delayed"][0] < start
            else:
                assert evidence["delayed"] is None
            assert evidence["eligible_active"] == evidence["optional_funding_unavailable"] == 48
            assert len(evidence["masked"]) == 12
            assert all((stamp - start) // control_generator.BAR_MS % 8 in (5, 6, 7)
                       for stamp, _ in evidence["masked"])
        for fit, fold in zip(row["fits"], row["fold_plan"]["design"]["folds"] if row["fits"] else (), strict=True):
            assert fit["clocks"][-1] < fold["train"]["end"] < fold["validation"]["start"]
            reasons = {reason for _, reason, _ in fit["membership"]}
            assert reasons >= {None, "label_censored"}
            assert ("label_unavailable_at_cutoff" in reasons) == (fit["fold"] == "fold-0")
            assert all(x == y for xx, yy in zip(fit["features"], fit["labels"], strict=True)
                       for x, y in zip(xx, yy, strict=True) if y is not None)
            labels, permuted = fit["labels"], fit["permuted"]
            assert [[v is None for v in r] for r in labels] == [[v is None for v in r] for r in permuted]
            full = len(labels) // 8 * 8
            assert Counter(map(canonical_json, (labels[i:i + 8] for i in range(0, full, 8)))) == Counter(
                map(canonical_json, (permuted[i:i + 8] for i in range(0, full, 8))),
            )
            assert labels[full:] == permuted[full:]
            pairs = [(int(x), int(y)) for xs, ys in zip(fit["features"], permuted, strict=True)
                     for x, y in zip(xs, ys, strict=True) if x is not None and y is not None]
            expected_slope = Fraction(sum(x * y for x, y in pairs), sum(x * x for x, _ in pairs))
            assert fit["slope"] == float(expected_slope)
            fold_index = int(fit["fold"].split("-")[-1])
            trades = next(t for index, factor, arm, _, t, _, _ in row["ledger"]
                          if index == fold_index and factor == 1 and arm == "candidate")
            assert fit["validation_prediction_sha256"] == digest(canonical_json(
                [(t["entry_time_ms"], t["symbol"]) for t in trades],
            ))
        for _, factor, arm, _, trades, _, _ in row["ledger"]:
            loss, win = independent_rewards(Fraction(str(factor)))
            equity = 10_000.
            for trade in trades:
                expected = equity * float(win if trade["exit_reason"] == "TARGET" else loss)
                assert trade["net_pnl"] == pytest.approx(expected, abs=3e-10)
                equity += expected
            if arm == "take-all":
                assert {trade["symbol"] for trade in trades} == {"A"}
            if arm == "candidate":
                assert sum(trade["symbol"] == "A" for trade in trades) == 12
        if row["scenario"] == "permuted-label":
            exercise_artifact_rejection(row, plan, registry)
    with pytest.raises(ResearchError, match="control_programme_consumed"):
        run_control_pilot(plan, Registry(path))
    # Verify terminal failure with a fully formed, rehashed artifact in a disposable ledger copy.
    altered = Registry(tmp_path / "rehashed-artifact.sqlite")
    with sqlite3.connect(path) as source, sqlite3.connect(altered.path) as target:
        source.backup(target)
        target.execute("DELETE FROM control_terminals_v1")
        body, = target.execute("SELECT body FROM control_result_artifacts_v1 WHERE scenario_id='cash-base'").fetchone()
        changed = json.loads(body)
        changed["ledger"][0][3] += 1
        body = canonical_json(changed)
        target.execute("UPDATE control_result_artifacts_v1 SET sha=?, body=? WHERE scenario_id='cash-base'",
                       (digest(body), body))
    with pytest.raises(ResearchError, match="control_artifact_integrity"):
        altered.finish_controls(plan.programme_id)
    assert altered.control_progress(plan.programme_id) == {
        "state": "FAILED", "reason": "control_artifact_integrity", "started": 9, "completed": 8, "invalid": 1,
        "scheduled": 9, "unfinished": 0, "consumed": True,
    }
    with sqlite3.connect(altered.path) as db:
        assert db.execute("SELECT scenario_id, replication, reason FROM control_artifact_rejections_v1").fetchall() == [
            ("cash-base", 0, "control_artifact_integrity"),
        ]


def exercise_artifact_rejection(row: dict, plan: ControlProgramme, registry: Registry) -> None:
    mutations: tuple[tuple[tuple[str | int, ...], object], ...] = (
        (("proof",), "a" * 64),
        (("dataset_sha256",), "a" * 64),
        (("runtime_sha256",), "a" * 64),
        (("replication",), 1),
        (("ledger", 1), row["ledger"][0]),
        (("ledger", 0, 3), 23),
        (("ledger", 0, 4, 0, "fees"), 40.),
        (("ledger", 0, 5), {}),
        (("inference", "lengths", 0, "comparisons"), row["inference"]["lengths"][0]["comparisons"][:-1]),
        (("inference", "lengths", 0, "comparisons", 0, "hypothesis_id"), "unregistered"),
        (("inference", "lengths", 0, "block_length"), 5),
        (("inference", "resamples"), 4998),
        (("inference", "lengths", 0, "comparisons", 0, "raw_p"), -0.1),
        (("inference", "lengths", 0, "comparisons", 0, "adjusted_p"), .123456),
        (("fold_plan", "design", "folds", 0, "validation", "end"), 4 * control_generator.BAR_MS),
        (("inference", "seed"), row["inference"]["seed"] + 1),
        (("detected",), not row["detected"]),
        (("fits",), []),
        (("availability", 0, "masked"), []),
        (("paired_returns", 0, "rows", 0, 0), .1),
        (("paired_returns", 0, "rows"), [[.1] * 6 for _ in range(96)]),
    )
    scenario = next(s for s in plan.scenarios if s.scenario_id == row["scenario"])
    for path, value in mutations:
        bad = json.loads(canonical_json(row))
        target = bad
        for key in path[:-1]:
            target = target[key]
        target[path[-1]] = value
        body = canonical_json(bad)
        assert body != canonical_json(row), path
        with pytest.raises(ResearchError, match="control_artifact_integrity"):
            verify_control_artifact(body, sha256(body).hexdigest(), plan, scenario, 0, row["seed"], bad["detected"])
    # JSON's non-finite extension must fail even when the received bytes have a matching digest.
    row["inference"]["lengths"][0]["comparisons"][0]["raw_p"] = float("nan")
    body = json.dumps(row, sort_keys=True, separators=(",", ":")).encode()
    with pytest.raises(ResearchError, match="control_artifact_integrity"):
        verify_control_artifact(body, sha256(body).hexdigest(), plan, scenario, 0, row["seed"], row["detected"])
    assert registry.control_progress(plan.programme_id)["state"] == "COMPLETED"


def test_registered_programme_requires_separate_compute_approval(tmp_path: Path) -> None:
    registry = Registry(tmp_path / "official.sqlite")
    policy, _ = programme()
    plan = pilot_programme(20261228, "registered-engineering-example").model_copy(
        update={"activated_policy_sha256": policy.sha256},
    )
    registry.register_controls(plan)
    assert registry.control_progress(plan.programme_id)["state"] == "REGISTERED"
    registry.activate_control_policy(policy)
    with pytest.raises(ResearchError, match="control_budget_unapproved"):
        run_controls(plan, registry)
    # An insufficient fit reservation must stop before the official seed schedule.
    registry.approve_control_budget(budget(plan, fit_calls=1799))
    assert registry.control_progress(plan.programme_id)["state"] == "APPROVED"
    with pytest.raises(ResearchError, match="control_budget_exhausted"):
        run_controls(plan, registry)
    assert registry.control_progress(plan.programme_id)["consumed"] is False


def test_adequate_fixture_budget_still_requires_qualified_supervisor(tmp_path: Path) -> None:
    registry = Registry(tmp_path / "approval-fixture.sqlite")
    policy, _ = programme()
    plan = pilot_programme(20261228, "supervisor-approval-fixture").model_copy(
        update={"activated_policy_sha256": policy.sha256},
    )
    registry.register_controls(plan)
    registry.activate_control_policy(policy)
    registry.approve_control_budget(budget(plan, fit_calls=1800))
    with pytest.raises(ResearchError, match="control_host_unqualified"):
        run_controls(plan, registry)
    assert registry.control_progress(plan.programme_id) == {"state": "APPROVED", "consumed": False}
    with sqlite3.connect(registry.path) as db:
        assert db.execute("SELECT COUNT(*) FROM control_attempts").fetchone() == (0,)


def test_registry_storage_abort_preserves_started_pilot_attempt(tmp_path: Path) -> None:
    path = tmp_path / "page-limit.sqlite"
    registry = Registry(path, max_bytes=32 << 20)
    plan = pilot_programme(20261228)
    registry.enroll_control_engineering(engineering_envelope(
        (plan,), approval_ref="fixture-owner", registry_bytes=32 << 20, transient_bytes=16 << 20,
    ))
    registry.begin_control_pilot(plan)
    name = plan.scenarios[0].scenario_id
    seed = seed_for(plan.seed, f"pilot-{name}", 0)
    registry.log_control_attempt(plan.programme_id, name, 0, seed)
    bound = Registry(path, max_bytes=path.stat().st_size + 4096)
    body = b"x" * 64_000
    usage = ControlUsage(18, 1, 0, 10, 10, len(body))
    with pytest.raises(ResearchError, match="registry_storage_limit"):
        bound.complete_control_attempt(plan.programme_id, name, 0, False, usage=usage, artifact=body)
    assert registry.control_progress(plan.programme_id)["unfinished"] == 1
    with pytest.raises(ResearchError, match="control_incomplete"):
        registry.finish_controls(plan.programme_id)
    registry.interrupt_controls(plan.programme_id)
    with pytest.raises(ResearchError, match="control_programme_consumed"):
        registry.begin_control_pilot(plan)


def test_replication_dataset_exists_before_fold_specific_fit() -> None:
    g = control_generator
    programme = pilot_programme(20261229)
    scenario = programme.scenarios[1]
    seed = seed_for(programme.seed, "pilot-permuted-label", 0)
    dataset = g.replication_dataset(scenario, 3, seed)
    plan = g._folds(3, scenario.proof_sha256, True, dataset.sha256)
    assert sha256(dataset.canonical_bytes()).hexdigest() == dataset.sha256
    raw = json.loads(dataset.canonical_bytes())
    labels = {r["label_id"]: r for r in raw["labels"]}
    observations = {(m["symbol"], row["bar"]["open_time_ms"] + g.BAR_MS): row
                    for m in raw["markets"] for row in m["candles"]}
    features = []
    for fold in plan.folds:
        clocks, values, outcomes, membership = g._training_rows(dataset, plan, fold)
        admitted = {}
        for label in labels.values():
            if label["decision_ms"] >= fold.train.end:
                continue
            if label["outcome"] == "censored":
                reason = "label_censored"
            elif label["endpoint_ms"] > fold.train.end:
                reason = "label_purged"
            elif label["available_ms"] > fold.train.end:
                reason = "label_unavailable_at_cutoff"
            else:
                reason = None
                admitted[label["decision_ms"], label["symbol"]] = label["net_r"]
            assert (label["label_id"], reason, label["available_ms"]) in membership
        assert outcomes == tuple(tuple(admitted.get((t, symbol)) for symbol in ("A", "B")) for t in clocks)
        assert values == tuple(tuple(observations[symbol, t]["bar"]["volume"] - 15
                                     for symbol in ("A", "B")) for t in clocks)
        features.append(values)
        start, end = fold.train.start, fold.train.end
        independent_slice = {
            "start": start, "end": end, "markets": [{
                "symbol": market["symbol"],
                "candles": [c for c in market["candles"] if start <= c["bar"]["open_time_ms"] < end],
                "marks": [m for m in market["marks"] if start <= m["open_time_ms"] < end],
                "funding": [f for f in market["funding"] if start <= f[0] <= end],
            } for market in raw["markets"]],
            "labels": [r for r in raw["labels"] if start <= r["decision_ms"] < end],
        }
        assert dataset.slice_sha256(start, end) == sha256(json.dumps(
            independent_slice, sort_keys=True, separators=(",", ":"), allow_nan=False,
        ).encode()).hexdigest()
    assert features[0] == features[1][:len(features[0])] == features[2][:len(features[0])]
    first, second, _ = plan.folds
    warm = second.validation.start - g.WARMUP * g.BAR_MS
    slices = (g._seal_series(dataset, first.validation, g._PROFILE, warm=first.validation.start),
              g._seal_series(dataset, second.validation, g._PROFILE, warm=warm))
    overlaps = [{(r.symbol, r.close_ms): asdict(r.candle.bar) for r in rows
                 if r.candle is not None and warm < r.close_ms < first.validation.end} for rows in slices]
    assert len(overlaps[0]) == (g.WARMUP - 1) * 2 and overlaps[0] == overlaps[1]
    assert all(bar == observations[key]["bar"] for key, bar in overlaps[0].items())
    for symbol, bars in dataset.execution(first.validation).trade.items():
        assert bars[-g.WARMUP:] == tuple(candle.bar for candle in dataset.candles(symbol, warm, first.validation.end))
    permutations = set()
    for permutation_seed in (1729, 1730):
        _, fit = g._permuted_fit(g._training_rows(dataset, plan, first), first.fold_id, permutation_seed,
                                ControlWork(budget(programme, fit_calls=1)))
        permutations.add(fit["permutation_sha256"])
        assert dataset.sha256 == sha256(dataset.canonical_bytes()).hexdigest()
    assert len(permutations) == 2
    changed = g.replication_dataset(scenario, 3, seed + 1)
    assert changed.sha256 != dataset.sha256
    assert dict(changed.domains)["replication-markets"] != dict(dataset.domains)["replication-markets"]
    a, b = dataset.markets
    row = a.candles[0]
    revised = replace(row, bar=replace(row.bar, volume=row.bar.volume + .5))
    new = replace(dataset, markets=(replace(a, candles=(revised, *a.candles[1:])), b))
    assert new.sha256 != dataset.sha256
    for fold in plan.folds:
        assert new.slice_sha256(0, fold.train.end) != dataset.slice_sha256(0, fold.train.end)
        assert new.slice_sha256(fold.validation.start, fold.validation.end) == dataset.slice_sha256(
            fold.validation.start, fold.validation.end,
        )
    future = first.validation.end // g.BAR_MS + 1
    row = a.candles[future]
    updated = replace(row, bar=replace(row.bar, volume=row.bar.volume + .5))
    changed_future = replace(dataset, markets=(replace(a, candles=(
        *a.candles[:future], updated, *a.candles[future + 1:],
    )), b))
    assert changed_future.sha256 != dataset.sha256
    assert changed_future.slice_sha256(0, first.validation.end) == dataset.slice_sha256(0, first.validation.end)
    assert g._training_rows(changed_future, plan, first) == g._training_rows(dataset, plan, first)
    with pytest.raises(ResearchError, match="control_dataset_scope"):
        dataset.candles("A", 0, dataset.end + g.BAR_MS)


@pytest.mark.parametrize(("case", "reason"), (
    ("policy", "control_policy_unapproved"),
    ("owner", "control_budget_unapproved"),
    ("enrollment", "control_programme_unregistered"),
    ("altered", "control_budget_unapproved"),
    ("generator", "control_generator_unverified"),
    ("missing-host", "control_host_unqualified"),
    ("another-host", "control_host_unqualified"),
    ("host-runtime", "control_host_mismatch"),
    ("host-limits", "control_host_mismatch"),
    ("host-approval", "control_host_mismatch"),
    ("fit-budget", "control_budget_exhausted"),
    ("replay-budget", "control_budget_exhausted"),
    ("inference-budget", "control_budget_exhausted"),
    ("hard-deadline", "control_budget_exhausted"),
    ("supervisor", "control_supervisor_unqualified"),
    ("consumed", "control_programme_consumed"),
    ("competing", "control_programme_busy"),
))
def test_direct_official_reservation_denies_unqualified_host(tmp_path: Path, monkeypatch, case, reason) -> None:
    registry = Registry(tmp_path / "direct-fixture.sqlite", max_bytes=32 << 20)
    policy, _ = programme()
    plan = pilot_programme(20261229, "official-admission-fixture").model_copy(
        update={"activated_policy_sha256": policy.sha256},
    )
    if case == "generator":
        plan = plan.model_copy(update={"scenarios": (
            plan.scenarios[0].model_copy(update={"proof_sha256": "a" * 64}), *plan.scenarios[1:],
        )})
    if case != "enrollment":
        registry.register_controls(plan)
    if case != "policy":
        registry.activate_control_policy(policy)
    approval = budget(plan, fit_calls=1799 if case == "fit-budget" else 1800, peak_rss_bytes=128 << 20,
                      engine_calls=97_199 if case == "replay-budget" else 97_200,
                      inference_calls=5399 if case == "inference-budget" else 5400)
    if case == "hard-deadline":
        approval = approval.model_copy(update={"elapsed_ms": 14_400_001})
    if case not in ("policy", "owner"):
        registry.approve_control_budget(approval)
    if case in ("supervisor", "another-host", "host-runtime", "host-limits", "host-approval", "hard-deadline"):
        other = plan.model_copy(update={"programme_id": "other-fixture"}) if case == "another-host" else plan
        if other != plan:
            registry.register_controls(other)
        registry.register_control_host(OfficialHostEnvelope(
            programme_id=other.programme_id, programme_sha256=other.sha256, budget_sha256=approval.sha256,
            runtime_sha256="a" * 64 if case == "host-runtime" else control_generator.runtime_identity(),
            generator_proofs=tuple(item.proof_sha256 for item in other.scenarios), independent_review_ref="fixture",
            owner_approval_ref="other-owner" if case == "host-approval" else approval.approval_ref,
            execution_identity="fixture", supervisor_sha256="a" * 64, private_commit_bytes=512 << 20,
            registry_bytes=(3 << 30) - int(case == "host-limits"), transient_bytes=512 << 20,
            schedule_sha256=control_schedule_sha256(other), projected_elapsed_ms=200_000,
            projected_artifact_bytes=500_000,
        ))
    if case == "altered":
        plan = plan.model_copy(update={"seed": plan.seed + 1})
    pilot = pilot_programme(10, "pilot-competing")
    if case == "competing":
        registry.enroll_control_engineering(engineering_envelope(
            (pilot,), approval_ref="fixture-owner", registry_bytes=32 << 20, transient_bytes=16 << 20,
        ))
        registry.begin_control_pilot(pilot)
    if case == "consumed":
        # Seed a historical reservation only in this disposable SQLite fixture.
        with sqlite3.connect(registry.path) as db:
            db.execute("INSERT INTO control_programmes VALUES (?, ?, ?, 1)",
                       (plan.programme_id, plan.sha256, plan.canonical_bytes))

    def forbidden(*args, **kwargs):
        pytest.fail("Denied reservation reached seed derivation or execution")

    monkeypatch.setattr("research.robustness.seed_for", forbidden)
    monkeypatch.setattr(control_generator, "seed_for", forbidden)
    monkeypatch.setattr(control_generator, "generate", forbidden)
    monkeypatch.setattr(ControlWork, "replay", forbidden)
    monkeypatch.setattr(ControlWork, "inference", forbidden)
    monkeypatch.setattr(ControlWork, "start_fit", forbidden)
    with pytest.raises(ResearchError, match=reason):
        registry.begin_controls(plan)
    with sqlite3.connect(registry.path) as db:
        assert db.execute("SELECT COUNT(*) FROM control_programmes").fetchone() == (
            int(case in ("competing", "consumed")),)
        assert db.execute("SELECT COUNT(*) FROM control_attempts").fetchone() == (0,)


def test_exact_official_reservation_in_isolated_host_fixture(tmp_path: Path, monkeypatch, capsys) -> None:
    """Exercise the authorized write transaction without opening the official seed schedule."""
    from research.deployment import deployment_record
    from tools.p1d_official_controls import main
    registry = Registry(tmp_path / "isolated-reservation.sqlite", max_bytes=3 << 30)
    policy, _ = programme()
    plan = pilot_programme(7, "isolated-reservation-fixture").model_copy(
        update={"activated_policy_sha256": policy.sha256},
    )
    approval = budget(plan, fit_calls=1800, peak_rss_bytes=128 << 20)
    host = OfficialHostEnvelope(
        programme_id=plan.programme_id, programme_sha256=plan.sha256, budget_sha256=approval.sha256,
        runtime_sha256=control_generator.runtime_identity(),
        generator_proofs=tuple(item.proof_sha256 for item in plan.scenarios), independent_review_ref="isolated-review",
        owner_approval_ref=approval.approval_ref, execution_identity="isolated-worker", supervisor_sha256="a" * 64,
        schedule_sha256=control_schedule_sha256(plan), projected_elapsed_ms=200_000,
        projected_artifact_bytes=500_000, private_commit_bytes=512 << 20, registry_bytes=3 << 30,
        transient_bytes=512 << 20,
    )
    registry.register_controls(plan)
    registry.activate_control_policy(policy)
    registry.approve_control_budget(approval)
    registry.register_control_host(host)
    enrollment = tmp_path / "deployment.json"
    record = deployment_record(registry.path, registry.path.parent, "official-controls", 3 << 30)
    enrollment.write_bytes(record)
    arguments = ["--registry", str(registry.path), "--deployment", str(enrollment),
                 "--deployment-sha256", sha256(record).hexdigest(), "--programme", plan.programme_id,
                 "--programme-sha256", plan.sha256]

    def forbidden(*args, **kwargs):
        pytest.fail("The reservation fixture must never open a seed or execute a replication")

    monkeypatch.setattr("research.robustness.seed_for", forbidden)
    monkeypatch.setattr("research.controls.seed_for", forbidden)
    monkeypatch.setattr(control_generator, "generate", forbidden)
    assert main(["status", *arguments]) == 0
    assert '"state": "APPROVED"' in capsys.readouterr().out
    assert main(["status", *arguments[:-1], "0" * 64]) == 1
    assert "control_programme_unregistered" in capsys.readouterr().err
    for action, reason in (
        ("preflight", "control_supervisor_unqualified"),
        ("run", "control_supervisor_unqualified"),
        ("recover", "control_programme_unregistered"),
        ("adjudicate", "control_screens_unavailable"),
    ):
        assert main([action, *arguments]) == 1
        assert reason in capsys.readouterr().err
    assert registry.control_progress(plan.programme_id) == {"state": "APPROVED", "consumed": False}
    observation = OfficialHostQualification(host.execution_identity, host.supervisor_sha256, approval.peak_rss_bytes,
                                            host.private_commit_bytes, host.registry_bytes, host.transient_bytes,
                                            approval.elapsed_ms)
    monkeypatch.setattr("research.limits.require_official_host",
                        lambda _path: replace(observation, execution_identity="wrong-worker"))
    with pytest.raises(ResearchError, match="control_host_mismatch"):
        registry.begin_controls(plan)
    assert registry.control_progress(plan.programme_id) == {"state": "APPROVED", "consumed": False}
    monkeypatch.setattr("research.limits.require_official_host", lambda _path: observation)
    assert main(["preflight", *arguments]) == 0
    assert "PREFLIGHT_PASSED" in capsys.readouterr().out
    assert registry.control_progress(plan.programme_id) == {"state": "APPROVED", "consumed": False}
    assert registry.begin_controls(plan) == approval
    with sqlite3.connect(registry.path) as db:
        assert db.execute("SELECT programme_id, host_sha, schedule_sha FROM control_official_admissions_v1").fetchone() == (
            plan.programme_id, host.sha256, host.schedule_sha256,
        )
        assert db.execute("SELECT COUNT(*) FROM control_attempts").fetchone() == (0,)
    with pytest.raises(ResearchError, match="control_programme_consumed"):
        registry.begin_controls(plan)
    monkeypatch.setattr("research.limits.require_official_host",
                        lambda _path: replace(observation, execution_identity="foreign-writer"))
    with pytest.raises(ResearchError, match="control_host_mismatch"):
        registry.log_control_attempt(plan.programme_id, plan.scenarios[0].scenario_id, 0, 0)
    with pytest.raises(ResearchError, match="control_host_mismatch"):
        registry.start_official_control_attempt(plan.programme_id, plan.scenarios[0].scenario_id, 0)
    with pytest.raises(ResearchError, match="control_host_mismatch"):
        registry.finish_controls(plan.programme_id)
    assert registry.control_progress(plan.programme_id)["started"] == 0
    stale = Registry(tmp_path / "isolated-stale-screen.sqlite", max_bytes=3 << 30)
    with closing(sqlite3.connect(registry.path)) as original, closing(sqlite3.connect(stale.path)) as copied:
        original.backup(copied)
        # Exercise the read guard on a deliberately forged terminal in a
        # disposable copy. There are still no attempts or result records.
        copied.execute("INSERT INTO control_terminals_v1 VALUES (?, 'COMPLETED', 0, NULL)", (plan.programme_id,))
        copied.commit()
    assert stale.verified_control_screens(plan.programme_id, plan.sha256, host.runtime_sha256) is None
    with closing(sqlite3.connect(stale.path)) as copied:
        copied.execute("INSERT INTO control_terminal_proofs_v1 VALUES (?, ?)", (plan.programme_id, "0" * 64))
        copied.commit()
    with pytest.raises(ResearchError, match="control_artifact_integrity"):
        stale.verified_control_screens(plan.programme_id, plan.sha256, host.runtime_sha256)
    with registry.control_worker():
        with pytest.raises(ResearchError, match="control_worker_busy"):
            Registry(registry.path).interrupt_controls(plan.programme_id)
        assert main(["recover", *arguments]) == 1
        assert "control_worker_busy" in capsys.readouterr().err
        assert registry.control_progress(plan.programme_id)["state"] == "RESERVED"
    for _ in range(2):
        assert main(["recover", *arguments]) == 0
        assert '"state": "INTERRUPTED"' in capsys.readouterr().out
    assert registry.control_progress(plan.programme_id)["state"] == "INTERRUPTED"


def test_official_launcher_cannot_create_or_rebind_ledger(tmp_path: Path) -> None:
    from shutil import copyfile

    from research.deployment import deployment_record
    from tools.p1d_official_controls import existing_registry

    path = tmp_path / "ledger.sqlite"
    enrollment = tmp_path / "deployment.json"
    with pytest.raises(ResearchError, match="deployment_identity_mismatch"):
        existing_registry(path, enrollment, "0" * 64)
    assert not path.exists()
    Registry(path)
    record = deployment_record(path, path.parent, "official-controls", 3 << 30)
    enrollment.write_bytes(record)
    pin = sha256(record).hexdigest()
    launcher = existing_registry(path, enrollment, pin)
    original = path.rename(path.with_suffix(".old"))
    copyfile(original, path)
    with pytest.raises(ResearchError, match="deployment_identity_mismatch"):
        existing_registry(path, enrollment, pin)
    with pytest.raises(ResearchError, match="deployment_identity_mismatch"):
        launcher.control_progress("unopened")


def test_bad_artifact_cannot_complete_a_pilot(tmp_path: Path) -> None:
    registry = Registry(tmp_path / "artifact.sqlite", max_bytes=32 << 20)
    plan = pilot_programme(20261228)
    with pytest.raises(ResearchError, match="control_pilot_unenrolled"):
        registry.begin_control_pilot(plan)
    registry.enroll_control_engineering(engineering_envelope(
        (plan,), approval_ref="fixture-owner", registry_bytes=32 << 20, transient_bytes=16 << 20,
    ))
    registry.begin_control_pilot(plan)
    scenario = plan.scenarios[0].scenario_id
    seed = seed_for(plan.seed, f"pilot-{scenario}", 0)
    registry.log_control_attempt(plan.programme_id, scenario, 0, seed)
    body = canonical_json({"scenario": scenario, "seed": "not-the-attempt-seed", "detected": False})
    registry.complete_control_attempt(plan.programme_id, scenario, 0, False,
                                      usage=ControlUsage(18, 1, 0, 10, 10, len(body)), artifact=body)
    with pytest.raises(ResearchError, match="control_artifact_integrity"):
        registry.finish_controls(plan.programme_id)
    assert registry.control_progress(plan.programme_id)["state"] == "FAILED"
    assert registry.control_progress(plan.programme_id)["reason"] == "control_artifact_integrity"


@pytest.mark.parametrize(("error", "state", "invalid"), (
    ("control_artifact_budget", "FAILED", 1),
    ("worker_interrupted", "INTERRUPTED", 0),
))
def test_joined_programme_persists_failed_or_interrupted_attempt(
    tmp_path: Path, monkeypatch, error: str, state: str, invalid: int,
) -> None:
    path = tmp_path / "bounded.sqlite"
    registry = Registry(path, max_bytes=32 << 20)
    plan = pilot_programme(20261228)
    registry.enroll_control_engineering(engineering_envelope(
        (plan,), approval_ref="fixture-owner", registry_bytes=32 << 20, transient_bytes=16 << 20,
    ))

    def exhausted(_scenario, _folds, _seed, work: ControlWork):
        if error == "worker_interrupted":
            raise KeyboardInterrupt
        work.retain(b"x" * (1 + work.budget.artifact_bytes))

    monkeypatch.setattr("research.control_generator.generate", exhausted)
    if error == "worker_interrupted":
        with pytest.raises(KeyboardInterrupt):
            run_control_pilot(plan, registry)
    else:
        with pytest.raises(ResearchError, match=error):
            run_control_pilot(plan, registry)
    fresh = Registry(path)
    result = fresh.control_progress(plan.programme_id)
    assert (result["state"], result["started"], result["invalid"], result["unfinished"]) == (
        state, 1, invalid, 1 - invalid,
    )
    with pytest.raises(ResearchError, match="control_programme_consumed"):
        run_control_pilot(plan, fresh)

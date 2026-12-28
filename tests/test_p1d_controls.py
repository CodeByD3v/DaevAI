"""Exact Monte Carlo arithmetic and immutable control acceptance fixtures."""

import json
import sqlite3
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction
from math import comb
from pathlib import Path
from statistics import NormalDist
from threading import Barrier

import pytest

from backtest.models import BacktestConfig
from research import control_generator
from research.contracts import ResearchError
from research.control_generator import FAMILY, calibrate, pilot_programme
from research.controls import (
    ControlProgramme,
    ControlScenario,
    ControlUsage,
    ControlWork,
    PolicyActivation,
    ProgrammeBudget,
    Replication,
    exact_binomial_limits,
    null_acceptance_probability,
    run_control_pilot,
    run_controls,
    screen,
)
from research.folds import IndexedLabel, Membership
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
    registry = Registry(path)
    policy, one = programme()
    other = one.model_copy(update={"programme_id": "competitor"})
    registry.activate_control_policy(policy)
    for item in (one, other):
        registry.approve_control_budget(budget(item))
        with pytest.raises(ResearchError, match="control_generator_unverified"):
            run_controls(item, registry)
    barrier = Barrier(2)

    def compete(item: ControlProgramme) -> str:
        registrar = Registry(path)
        barrier.wait(timeout=5)
        try:
            registrar.begin_controls(item)
        except ResearchError as error:
            assert error.reason == "control_programme_busy"
            return ""
        return item.programme_id

    with ThreadPoolExecutor(2) as worker:
        winners = [name for name in worker.map(compete, (one, other)) if name]
    winner, = winners
    seed = seed_for(one.seed, "control-null-0", 0)
    with pytest.raises(ResearchError, match="control_attempt_mismatch"):
        registry.log_control_attempt(winner, "null-0", 0, seed + 1)
    registry.log_control_attempt(winner, "null-0", 0, seed)
    usage = ControlUsage(18, 1, 0, 220_001, 10 << 20, 12)
    with pytest.raises(ResearchError, match="control_budget_exhausted"):
        registry.complete_control_attempt(winner, "null-0", 0, True, usage=usage)
    with pytest.raises(ResearchError, match="control_attempt_consumed"):
        registry.log_control_attempt(winner, "null-0", 0, seed)
    with pytest.raises(ResearchError, match="control_incomplete"):
        registry.log_control_attempt(winner, "null-0", 1, seed_for(one.seed, "control-null-0", 1))
    winner_plan = one if winner == one.programme_id else other
    Registry(path).interrupt_controls(winner)
    with pytest.raises(ResearchError, match="control_programme_consumed"):
        Registry(path).begin_controls(winner_plan)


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
    plan = control_generator._folds(3, "a" * 64, True)
    fold = plan.folds[0]
    first = ControlWork(budget(controls, fit_calls=1))
    reference = control_generator._permuted_fit(plan, fold.fold_id, 1729, first)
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
    assert control_generator._permuted_fit(plan, fold.fold_id, 1729, replayed) == reference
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
            assert values.expected_effect == pytest.approx(z * (variance / 288) ** .5, abs=1e-14)


def test_joined_stochastic_pilot_uses_real_fills_and_completes_consumed_ledger(tmp_path: Path) -> None:
    path = tmp_path / "pilot.sqlite"
    registry = Registry(path)
    plan = pilot_programme(20261228)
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
            assert evidence["delayed"][0] < start
            assert evidence["eligible_active"] == evidence["optional_funding_unavailable"] == 48
            assert len(evidence["masked"]) == 12
            assert all((stamp - start) // control_generator.BAR_MS % 8 in (5, 6, 7)
                       for stamp, _ in evidence["masked"])
        for fit, fold in zip(row["fits"], row["fold_plan"]["design"]["folds"] if row["fits"] else (), strict=True):
            assert fit["clocks"][-1] < fold["train"]["end"] < fold["validation"]["start"]
            assert {reason for _, reason, _ in fit["membership"]} >= {
                None, "label_censored", "label_unavailable_at_cutoff",
            }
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
    with pytest.raises(ResearchError, match="control_programme_consumed"):
        run_control_pilot(plan, Registry(path))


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
    with pytest.raises(ResearchError, match="control_supervisor_unqualified"):
        run_controls(plan, registry)
    assert registry.control_progress(plan.programme_id) == {"state": "APPROVED", "consumed": False}
    with sqlite3.connect(registry.path) as db:
        assert db.execute("SELECT COUNT(*) FROM control_attempts").fetchone() == (0,)


def test_registry_storage_abort_preserves_started_pilot_attempt(tmp_path: Path) -> None:
    path = tmp_path / "page-limit.sqlite"
    registry = Registry(path)
    plan = pilot_programme(20261228)
    registry.begin_controls(plan, engineering_pilot=True)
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
        registry.begin_controls(plan, engineering_pilot=True)


def test_bad_artifact_cannot_complete_a_pilot(tmp_path: Path) -> None:
    registry = Registry(tmp_path / "artifact.sqlite")
    plan = pilot_programme(20261228)
    registry.begin_controls(plan, engineering_pilot=True)
    scenario = plan.scenarios[0].scenario_id
    seed = seed_for(plan.seed, f"pilot-{scenario}", 0)
    registry.log_control_attempt(plan.programme_id, scenario, 0, seed)
    body = canonical_json({"scenario": scenario, "seed": "not-the-attempt-seed", "detected": False})
    registry.complete_control_attempt(plan.programme_id, scenario, 0, False,
                                      usage=ControlUsage(18, 1, 0, 10, 10, len(body)), artifact=body)
    with pytest.raises(ResearchError, match="control_artifact_integrity"):
        registry.finish_controls(plan.programme_id)
    assert registry.control_progress(plan.programme_id)["state"] == "IN_PROGRESS"


@pytest.mark.parametrize(("error", "state", "invalid"), (
    ("control_artifact_budget", "FAILED", 1),
    ("worker_interrupted", "INTERRUPTED", 0),
))
def test_joined_programme_persists_failed_or_interrupted_attempt(
    tmp_path: Path, monkeypatch, error: str, state: str, invalid: int,
) -> None:
    path = tmp_path / "bounded.sqlite"
    registry = Registry(path)
    plan = pilot_programme(20261228)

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

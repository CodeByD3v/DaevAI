"""Exact Monte Carlo arithmetic and immutable control acceptance fixtures."""

from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction
from math import comb
from pathlib import Path
from threading import Barrier

import pytest

from backtest.models import BacktestConfig
from research.contracts import ResearchError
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
    run_controls,
    screen,
)
from research.registry import Registry
from research.robustness import seed_for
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

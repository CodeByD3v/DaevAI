"""Exact Monte Carlo arithmetic and immutable control acceptance fixtures."""

from fractions import Fraction
from math import comb
from pathlib import Path

import pytest

from research.contracts import ResearchError
from research.controls import (
    ControlProgramme,
    ControlScenario,
    PolicyActivation,
    Replication,
    exact_binomial_limits,
    null_acceptance_probability,
    screen,
)
from research.registry import Registry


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


def test_exact_policy_activation_does_not_authorize_compute(tmp_path: Path) -> None:
    registry = Registry(tmp_path / "research.sqlite")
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
    assert controls.engine_calls == 97_200
    with pytest.raises(ResearchError, match="control_policy_unapproved"):
        registry.begin_controls(controls)
    registry.activate_control_policy(policy)
    with pytest.raises(ResearchError, match="control_budget_unapproved"):
        registry.begin_controls(controls)

"""Adversarial support and runtime-pin fixtures for research qualification."""

from dataclasses import asdict
from math import sqrt
from pathlib import Path
from statistics import NormalDist

import pytest

from research import runner
from research.contracts import BAR_MS
from research.qualification import realized_power_support
from research.reports import GateEvidence, QualificationCheck, qualify
from research.robustness import BootstrapSpec, PairedFold, infer, power_for_variance

FAMILY = ("cash-base", "ema-base", "take-all-base", "cash-stress", "ema-stress", "take-all-stress")


@pytest.mark.parametrize(("rows_per_fold", "expected"), ((64, "INSUFFICIENT"), (128, "PASS")))
def test_realized_power_uses_actual_holdout_n_and_immutable_development_variance(
    rows_per_fold: int, expected: str,
) -> None:
    spec = BootstrapSpec(family=FAMILY, block_lengths=(4, 6, 8), resamples=999, alpha=.05,
                         seed=117, plausibility_sha256="a" * 64)
    variance, target, floor = .0009, .8, .005
    planning = power_for_variance(gamma0=.0004, variance=variance, periods=400, comparisons=6,
                                  alpha=spec.alpha, target=target, effect=floor)
    assert planning.required_periods == 377
    report: dict[str, object] = {"status": "AVAILABLE", "required_periods": planning.required_periods,
                                 "comparisons": tuple((key, length, asdict(planning)) for key in FAMILY
                                                      for length in spec.block_lengths)}
    folds = tuple(PairedFold(f"fold-{idx}", idx * 140 * BAR_MS, FAMILY, ((.015625,) * 6,) * rows_per_fold)
                  for idx in range(3))
    actual = infer(folds, spec)
    mdes, support = realized_power_support(report, actual, spec, target=target, effect=floor)
    normal = NormalDist()
    independent_mde = (normal.inv_cdf(1 - .05 / 6) + normal.inv_cdf(.8)) * sqrt(.0009 / (3 * rows_per_fold))
    assert support["periods"] == 3 * rows_per_fold
    assert list(mdes.values()) == pytest.approx([independent_mde] * 6, abs=1e-15)
    checks = tuple(QualificationCheck(row.hypothesis_id, row.estimate, row.adjusted_p, row.lower, row.upper,
                                      floor, mdes[row.hypothesis_id]) for row in actual.lengths[0].comparisons)
    controls = GateEvidence(False, True, "b" * 64, True, True, support["status"] == "AVAILABLE")
    assert qualify(controls, checks, FAMILY, alpha=.05).status == expected


def test_runtime_commitment_includes_shared_financial_and_risk_inputs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    checkout = tmp_path / "fixture"
    for folder in ("research", "risk", "shared"):
        (checkout / folder).mkdir(parents=True)
    position_sizing = checkout / "risk" / "engine.py"
    shared_direction = checkout / "shared" / "models.py"
    position_sizing.write_bytes(b"POSITION_LIMIT = 1\n")
    shared_direction.write_bytes(b"LONG = 'LONG'\n")
    monkeypatch.setattr(runner, "__file__", str(checkout / "research" / "runner.py"))
    old = runner.runtime_identity()
    position_sizing.write_bytes(b"POSITION_LIMIT = 2\n")
    changed_risk = runner.runtime_identity()
    shared_direction.write_bytes(b"LONG = 'LONG_V2'\n")
    assert len({old, changed_risk, runner.runtime_identity()}) == 3

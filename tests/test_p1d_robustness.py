"""Independent arithmetic checks for the registered inference contract."""

from fractions import Fraction
from itertools import product

import pytest

from research.contracts import BAR_MS, ResearchError, Span
from research.robustness import (
    BootstrapSpec,
    PairedFold,
    aligned_differences,
    conditional_block_mean,
    holm,
    infer,
    power_for_variance,
)

W = BAR_MS


def test_paired_cash_period_and_terminal_equity_are_retained() -> None:
    window = Span(start=0, end=3 * W)
    candidate = tuple((i * W, float(e)) for i, e in enumerate((100, 104, 104, 103)))
    control = tuple((i * W, float(e)) for i, e in enumerate((100, 101, 101, 102)))
    differences = aligned_differences(window, candidate, control)
    expected = (0.03, 0.0, float(Fraction(103, 104) - Fraction(102, 101)))
    assert differences == pytest.approx(expected, abs=1e-14)
    with pytest.raises(ResearchError, match="unaligned_equity"):
        aligned_differences(window, candidate, (control[0], control[2], control[2], control[3]))


def test_conditional_mean_weights_edges_and_truncated_final_blocks() -> None:
    data = (0, 0, 0, 4)
    means = [Fraction(sum(data[a:a + 2]) + sum(data[b:b + 2]), 4) for a, b in product(range(3), repeat=2)]
    assert means.count(Fraction(2)) == 1
    assert conditional_block_mean(data, 2) == pytest.approx(float(sum(means) / len(means)))
    residual = (0, 0, 0, 4, 7)
    means = [Fraction(sum(residual[a:a + 2]) + sum(residual[b:b + 2]) + residual[c], 5)
             for a, b, c in product(range(4), repeat=3)]
    assert conditional_block_mean(residual, 2) == pytest.approx(float(sum(means) / len(means)))


def test_holm_and_development_power_match_hand_fixtures() -> None:
    assert holm({"a": .01, "b": .03, "c": .04}) == pytest.approx({"a": .03, "b": .06, "c": .06})
    result = power_for_variance(gamma0=.0001, variance=.000225, periods=100, comparisons=6,
                                alpha=.05, target=.80, effect=.005)
    assert result.effective_periods == pytest.approx(44.444444444444)
    assert result.mde == pytest.approx(.004853401550087)
    assert result.required_periods == 95


def test_seeded_paired_bootstrap_is_reproducible_and_family_cannot_shrink() -> None:
    spec = BootstrapSpec(family=("ema", "cash"), block_lengths=(2,), resamples=999,
                         alpha=.05, seed=321, plausibility_sha256="a" * 64)
    a = PairedFold("first", 0, spec.family, tuple((.002 + (i % 5) * .001, .003 + (i % 5) * .001)
                                                   for i in range(24)))
    b = PairedFold("second", 30 * W, spec.family, a.rows)
    expected = infer((a, b), spec)
    assert expected == infer((a, b), spec)
    comparisons = expected.lengths[0].comparisons
    assert comparisons[0].estimate == pytest.approx(.002 + sum(i % 5 for i in range(24)) * .001 / 24)
    assert comparisons[1].lower - comparisons[0].lower == pytest.approx(.001)
    assert comparisons[0].adjusted_p <= .05
    missing = PairedFold("second", 30 * W, ("ema",), tuple((row[0],) for row in a.rows))
    with pytest.raises(ResearchError, match="missing_inference_family"):
        infer((a, missing), spec)

"""A01, A08 and A13 numerical fixtures for the shared kernels."""

from math import isfinite, ulp
from random import Random

import pytest

from features.indicators import CandleIndicators, VolumeWindow, scaled_ratio
from features.registry import DEFAULT_PARAMETERS, Parameters
from tests.p1c_oracle import RECURSIVE, Sample, reference

REDUCED = Parameters(atr=3, ema=3, adx=3, volume=3, donchian=3)


@pytest.mark.parametrize("parameters", [REDUCED, DEFAULT_PARAMETERS])
def test_a01_all_candle_indicators_against_independent_exact_oracle(parameters):
    rng = Random(20261221)
    rows = [*RECURSIVE]
    for _ in range(40):
        center = rng.randrange(90, 111)
        rows.append(Sample(center + 2, center - 2, center, rng.randrange(80, 150), 60))
    model = CandleIndicators(parameters)
    for index, row in enumerate(rows):
        actual = model.update(*row)
        expected = reference(tuple(rows[:index + 1]), atr=parameters.atr, ema=parameters.ema, adx=parameters.adx,
                             volume=parameters.volume, donchian=parameters.donchian)
        for got, want in zip(actual, expected, strict=True):
            if want is None:
                assert got.value is None and got.reason
            else:
                assert got.reason is None and got.value == pytest.approx(float(want), rel=1e-12, abs=1e-12)


def test_a08_real_zeros_missing_taker_and_unsupported_denominators():
    candle = CandleIndicators(REDUCED)
    for _ in range(8):
        metrics = candle.update(100, 100, 100, 100, 50)
    assert [metrics[i].value for i in (0, 1, 2, 3, 4, 7)] == [0] * 6
    assert metrics[5].reason == "zero_denominator"
    assert candle.update(100, 100, 100, 100, None)[7].reason == "missing_taker_buy_volume"
    assert candle.update(100, 100, 100, 100, 110)[7].reason == "invalid_taker_buy_volume"
    assert candle.update(100, 100, 100, 100, 0)[7].value == -1
    zero = candle.update(100, 100, 100, 0, 0)
    assert zero[6].value == 0 and zero[7].reason == "zero_denominator"
    candle.update(100, 100, 100, 0, 0)
    candle.update(100, 100, 100, 0, 0)
    assert candle.update(100, 100, 100, 100, 10)[6].reason == "zero_denominator"


def test_a13_large_atr_normalizes_and_genuine_overflow_is_local():
    cfg = Parameters(atr=1)
    first = CandleIndicators(cfg)
    first.update(1e308, 1e308, 1e308, 100, 70)
    actual = first.update(1.6e308, 4e307, 1e308, 100, 70)
    assert actual[3].value == pytest.approx(120, rel=1e-12)
    assert actual[2].value is not None and isfinite(actual[2].value)
    second = CandleIndicators(cfg)
    second.update(1e-300, 1e-300, 1e-300, 100, 70)
    actual = second.update(1.6e308, 1e-300, 1e-300, 100, 70)
    assert actual[3].reason == "nonfinite_arithmetic"
    assert actual[0].value == 0 and actual[2].value == 1.6e308
    assert scaled_ratio(ulp(0.0), 100, 100).value == ulp(0.0)


def test_a13_relative_volume_preserves_small_values_after_outlier_and_recovers():
    window = VolumeWindow(3)
    for volume in (1e308, 1, 2):
        assert window.update(volume).reason == "warmup"
    metric = window.update(3)
    assert metric.value is not None and metric.value > 0
    assert metric.value == pytest.approx(9e-308, rel=1e-12, abs=0)
    window.total = 0
    assert window.update(4).value == 2
    window.values[-1] = -1
    window.total = -1
    assert window.update(5).reason == "damaged_feature_state"
    assert window.update(6).reason == window.update(7).reason == "warmup"
    assert window.update(8).value == pytest.approx(8 / 6)
    huge = VolumeWindow(3)
    for _ in range(3):
        huge.update(1e308)
    assert huge.update(1e308).value == 1


def test_a13_damaged_recursive_state_rewarms_only_affected_family():
    healthy, damaged = CandleIndicators(REDUCED), CandleIndicators(REDUCED)
    for row in RECURSIVE:
        assert healthy.update(*row) == damaged.update(*row)
    damaged.atr.value = float("nan")
    for step in range(3):
        normal = healthy.update(109, 102, 105, 100, 60)
        actual = damaged.update(109, 102, 105, 100, 60)
        assert actual[:2] + actual[4:] == normal[:2] + normal[4:]
        assert actual[2].reason == ("damaged_feature_state", "warmup", None)[step]

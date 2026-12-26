"""Hand results checked against an independent rational implementation."""

from fractions import Fraction as Q
from math import isclose, ulp

from tests.p1c_oracle import RECURSIVE, Sample, reference


def test_recursive_oracle_matches_hand_seed_and_updates_n02_n04():
    fixtures = (
        (3, Q(13, 3), Q(1300, 303), Q(-5, 616), None),
        (4, Q(44, 9), Q(400, 81), Q(-17, 1222), None),
        (5, Q(142, 27), Q(1775, 351), Q(43, 2410), Q(1000, 49)),
        (6, Q(446, 81), Q(44600, 8667), Q(115, 4906), Q(843100, 26313)),
    )
    for index, *want in fixtures:
        assert reference(RECURSIVE[:index + 1], atr=3, ema=3, adx=3)[2:6] == tuple(want)


def test_oracle_volume_extrema_and_returns_n01_n05_n07():
    series = tuple(Sample(*values) for values in (
        (101, 97, 100, 80, 40), (104, 99, 100, 110, 55),
        (103, 98, 100, 110, 55), (110, 95, 110, 150, 105),
    ))
    actual = reference(series, volume=3, donchian=3)
    assert actual[0] == Q(1, 10)
    assert actual[6:] == (Q(3, 2), Q(2, 5), 104, 97)


def test_oracle_extreme_arithmetic_n12_n13():
    scale = reference((Sample(1e308, 1e308, 1e308), Sample(1.6e308, 4e307, 1e308)), atr=1)[3]
    assert scale is not None and isclose(float(scale), 120)
    subnormal = ulp(0.0)
    assert float(Q(subnormal) / 100 * 100) == subnormal
    series = tuple(Sample(101, 99, 100, item, None) for item in (1e308, 1, 2, 3, 4, 5))
    ratios = [reference(series[:end], volume=3)[6] for end in (4, 5, 6)]
    assert ratios[0] is not None and isclose(float(ratios[0]), 9e-308, rel_tol=1e-12)
    assert ratios[1:] == [2, Q(5, 3)]

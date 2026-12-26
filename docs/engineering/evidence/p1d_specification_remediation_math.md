# P1-D review remediation — specification arithmetic

**2026-12-26 · Documentation-level evidence**

The oracle below uses only standard-library arithmetic on synthetic constants and no project
imports or market observations. Binomial tails are exact rational sums. Confidence endpoints
use bisection on those tails, and normal probabilities use the explicitly approximate Gaussian
power illustration. This verifies the proposed specification's arithmetic. All corresponding
W10 acceptance scenarios are **PLANNED — NOT EXECUTED**.
[Specification](../P1D_WALK_FORWARD_ROBUSTNESS_SPECIFICATION.md) · [Traceability](../P1D_WALK_FORWARD_ROBUSTNESS_TRACEABILITY.md)

Copy the code block to a temporary file outside application source and run it with Python 3.11.

```python
from fractions import Fraction
from math import ceil, comb, isclose, sqrt
from statistics import NormalDist


def binomial_tail(n, k, probability, *, upper=False):
    successes, denominator = probability.as_integer_ratio()
    indices = range(k, n + 1) if upper else range(k + 1)
    numerator = sum(
        comb(n, i) * successes**i * (denominator - successes)**(n - i)
        for i in indices
    )
    return Fraction(numerator, denominator**n)


def exact_endpoint(n, k, *, lower):
    if lower and k == 0:
        return Fraction(0)
    if not lower and k == n:
        return Fraction(1)
    left, right = Fraction(0), Fraction(1)
    for _ in range(56):
        midpoint = (left + right) / 2
        tail = binomial_tail(n, k, midpoint, upper=lower)
        if (tail < Fraction(1, 20)) == lower:
            left = midpoint
        else:
            right = midpoint
    return (left + right) / 2


good_null, bad_null = Fraction(1, 20), Fraction(1, 10)
good_detection, bad_detection = Fraction(4, 5), Fraction(7, 10)
block_cap, accept_bad_cap = Fraction(8, 1000), Fraction(25, 1000)
assert 1 - binomial_tail(400, 30, good_null) > block_cap
assert 1 - binomial_tail(400, 31, good_null) <= block_cap
assert binomial_tail(400, 28, bad_null) <= accept_bad_cap
assert binomial_tail(400, 29, bad_null) > accept_bad_cap
print(f"Literal 400-count rates: {float(binomial_tail(400, 20, good_null)):.12f}, "
      f"{float(binomial_tail(400, 320, good_detection, upper=True)):.12f}")

null_block = 1 - binomial_tail(600, 44, good_null)
detection_block = 1 - binomial_tail(600, 454, good_detection, upper=True)
null_accept_bad = binomial_tail(600, 44, bad_null)
detection_accept_bad = binomial_tail(600, 454, bad_detection, upper=True)
assert max(null_block, detection_block) <= block_cap
assert max(null_accept_bad, detection_accept_bad) <= accept_bad_cap
programme_block_bound = 3 * null_block + 6 * detection_block
assert programme_block_bound <= Fraction(1, 20)
print(f"Programme bounds: block acceptable {float(programme_block_bound):.12f}, "
      f"accept unacceptable {float(max(null_accept_bad, detection_accept_bad)):.12f}")

for rate in ("0.03", "0.05", "0.075", "0.10", "0.12"):
    print(f"Null acceptance at {rate}: {float(binomial_tail(600, 44, Fraction(rate))):.12f}")
for rate in ("0.65", "0.70", "0.75", "0.80", "0.85"):
    accept = binomial_tail(600, 454, Fraction(rate), upper=True)
    print(f"Edge acceptance at {rate}: {float(accept):.12f}")
for n, k, lower in [(600, 44, False), (600, 454, True), (10, 0, False), (10, 10, True)]:
    print(f"Exact 95% endpoint {n}/{k}, lower={lower}: {float(exact_endpoint(n, k, lower=lower)):.12f}")

normal = NormalDist()
variance, periods, economic_floor = 0.000225, 100, 0.005
standard_error = sqrt(variance / periods)
critical_z = normal.inv_cdf(1 - 0.05 / 6)
critical_effect = critical_z * standard_error
mde = critical_effect + normal.inv_cdf(0.80) * standard_error
assert ceil(variance * ((critical_z + normal.inv_cdf(0.80)) / economic_floor)**2) == 95
assert isclose(normal.cdf((mde - critical_effect) / standard_error), 0.80)
assert normal.cdf((economic_floor - economic_floor) / standard_error) == 0.50
strong_fixture = economic_floor + critical_effect
assert isclose(normal.cdf((strong_fixture - economic_floor) / standard_error), 1 - 0.05 / 6)
for effect in (0, 0.004, mde, economic_floor, 0.007, strong_fixture):
    rejection = normal.cdf((effect - critical_effect) / standard_error)
    materiality = normal.cdf((effect - economic_floor) / standard_error)
    print(f"Effect {effect:.12f}: reject {rejection:.12f}, reach materiality {materiality:.12f}")

markets, periods, warmup, domains, cap = 519, 2190, 256, 2, 250_000
annual = markets * periods * domains
padded_annual = markets * (periods + warmup) * domains
assert (annual, padded_annual) == (2_273_220, 2_538_948)
assert cap // (domains * periods) == 57
assert cap // (domains * (periods + warmup)) == 51
assert cap // (domains * markets) == 240
assert 600 * 9 * 3 * 3 * 2 == 97_200
print(f"Whole-year scope: {annual} candles, {padded_annual} with warmup, {annual/cap:.5f}× cap")

# Three causally admitted flat bars seed EMA at 100 and ATR at zero.
# The fourth bar has close 104 and true range 6.
fast = 100 + Fraction(2, 3) * 4
slow = 100 + Fraction(2, 4) * 4
atr = Fraction(6, 2)
assert fast == Fraction(308, 3) and slow == 102 and atr == 3
assert (104 - 2 * atr, 104 + 3 * atr) == (98, 113)
```

The documentation check confirmed 400-replication null cutoffs would need to be both
at least 31 and at most 28. The proposed programme bounds are .039708105234 and
.014581628261. At the 600 acceptance counts the one-sided null upper and detection lower
limits are .093289150314 and .726112166310. With 100 periods the Gaussian planning fixture
gives MDE .004853401550, where inferential power is .8 and the fraction clearing .005
is .461072433340. At true .005, those probabilities are .826225369190 and .5.
The padded full-universe example is 2,538,948 candle rows. All assertions in this
documentation oracle completed successfully. No empirical performance is claimed.

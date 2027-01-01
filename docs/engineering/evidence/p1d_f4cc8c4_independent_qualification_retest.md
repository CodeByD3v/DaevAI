# Independent qualification retest at f4cc8c4

Tested application and fixture revision
`f4cc8c41548a19db141c80a4865e5f94acdce979`, reproduced from a fresh
`git archive --format=zip f4cc8c41548a19db141c80a4865e5f94acdce979`
extracted into a temporary directory. Execution used CPython 3.11.9 on
Windows build 26300 and disposable synthetic SQLite data. The tests never
opened an official seed schedule or a real protected dataset.
[Prior independent findings](p1d_c11f7e9_independent_qualification_audit.md)

## Focused command and result

The command below is shown on separate lines for PowerShell. It is equivalent
to the one-line command run from the archive checkout.

```powershell
python -B -m pytest -p no:cacheprovider -q `
  tests/test_p1d_power_support.py `
  tests/test_p1d_funding_sensitivity.py `
  'tests/test_p1d_runner.py::test_synthetic_lifecycle_reproduces_without_source_fallback[prior-coverage-ineligible]' `
  'tests/test_p1d_runner.py::test_synthetic_lifecycle_reproduces_without_source_fallback[funding-ledger-integrity]' `
  tests/test_p1d_controls.py::test_exact_official_reservation_in_isolated_host_fixture
```

Exit 0. Pytest reported `9 passed in 5.80s`, with zero skips.

| Earlier finding | Independent recheck |
| --- | --- |
| Development MDE reused despite insufficient realized support | The study calls `realized_power_support` on the actual six-column inference, uses prior `gamma0` and variance for every binding length, and gates on the realized status. Frozen preflight also requires the power window to match the freeze, the end to respect the registration deadline, and the planned retained periods in the registered folds to cover the sample. Pinned tests cover the 192 and 384 usable-period cases. The separate boundary oracle below exercises one period below, at, and above 377. |
| Stale official runtime and omitted risk/shared inputs | Completed-screen reads now require both the stored host runtime to match the registered study runtime and generator proof verification against the current runtime. The source digest includes `risk` and `shared`. A modified risk/shared fixture changed the digest. The stale-terminal read test returned unavailable with no attempts. This is a deliberately constructed read-guard fixture with seed and generator spies, not an official completed ledger or native host qualification. |
| Unverified prior developmental coverage | The actual coordinator test rejected the bound prior development report with `development_power_coverage_unverified`. The report now must carry a hash-verified qualification artifact with positive coverage, one matching audit per fold, matching acquisition and content IDs, and no exclusions before the registered return payload can feed power. |
| Funding baseline integrity downgraded to insufficient alternative evidence | The coordinator fault test returned durable `ERROR` and no valid release for `funding_price_reconciliation`. The real repricer tests independently detect mismatch between booked and recalculated cash at base and 1.5× costs. Unsupported alternative prices use a separate reason. The coordinator test injects the typed integrity reason. The financial unit tests separately exercise it from actual cash inputs. |

The four defects are addressed within the tested implementation scope. This
does not establish positive native official admission, a completed calibrated
programme, real protected access, or a real economic PASS. The available
frozen coordinator test is a synthetic RECORDED release. W10 integrated
evidence and owner decision boundaries remain separately tracked.
[Executed matrix](../P1D_WALK_FORWARD_ROBUSTNESS_RESULTS.md)

## Independent realized-period boundary oracle

Run the following from the same pinned archive with `python -B <probe.py>`
or provide the block to `python -B -`. The 377-period threshold is the
earlier independent planning fixture, using variance .0009, a six-test
family, alpha .05 and target power .80. The actual bootstrap uses the
registered block lengths 4/6/8 and a synthetic local test seed.

```python
from math import isclose, sqrt
from statistics import NormalDist

from research.contracts import BAR_MS, ResearchError
from research.qualification import realized_power_support
from research.reports import GateEvidence, QualificationCheck, qualify
from research.robustness import BootstrapSpec, PairedFold, infer

family = ("cash-base", "ema-base", "take-all-base", "cash-stress",
          "ema-stress", "take-all-stress")
spec = BootstrapSpec(family=family, block_lengths=(4, 6, 8), resamples=999,
                     alpha=.05, seed=91, plausibility_sha256="a" * 64)
variance, floor, target = .0009, .005, .80
normal = NormalDist()
critical = normal.inv_cdf(1 - .05 / 6) + normal.inv_cdf(target)
required = 377
checks = tuple(
    (name, length, {"gamma0": .0004, "variance": variance,
                    "mde": critical * sqrt(variance / 400)})
    for name in family for length in spec.block_lengths
)
plan = {"status": "AVAILABLE", "required_periods": required,
        "comparisons": checks}
for want in (376, 377, 378):
    sizes = (125, 125, want - 250)
    segments = tuple(
        PairedFold(str(index), index * 160 * BAR_MS, family, ((.015625,) * 6,) * n)
        for index, n in enumerate(sizes)
    )
    result = infer(segments, spec)
    mdes, evidence = realized_power_support(
        plan, result, spec, target=target, effect=floor,
    )
    expected = critical * sqrt(variance / want)
    assert result.periods == want
    assert all(isclose(mde, expected, rel_tol=0, abs_tol=1e-15)
               for mde in mdes.values())
    comparisons = tuple(
        QualificationCheck(row.hypothesis_id, row.estimate, row.adjusted_p,
                           row.lower, row.upper, floor, mdes[row.hypothesis_id])
        for row in result.lengths[0].comparisons
    )
    gates = GateEvidence(False, True, "b" * 64, True, True,
                         evidence["status"] == "AVAILABLE")
    outcome = qualify(gates, comparisons, family, alpha=.05).status
    assert outcome == ("INSUFFICIENT" if want < required else "PASS")
    print(f"{want} usable periods -> MDE {expected:.12f} -> {outcome}")
try:
    realized_power_support(
        {**plan, "comparisons": checks[:-1]}, result, spec,
        target=target, effect=floor,
    )
except ResearchError as error:
    assert error.reason == "power_basis_integrity"
    print("Incomplete binding development variance family denied.")
else:
    raise AssertionError("Incomplete variance family admitted")
```

Exit 0. The PASS values below are from a pure hypothetical gate fixture.
They do not authorize or publish a freeze.

```text
376 usable periods -> MDE 0.005005901475 -> INSUFFICIENT
377 usable periods -> MDE 0.004999257940 -> PASS
378 usable periods -> MDE 0.004992640786 -> PASS
Incomplete binding development variance family denied.
```

# Independent review of qualification at c11f7e9

Audit revision `c11f7e9a1268095a99388fb7e537b253325d4383`. The review used
the pinned source and one synthetic gate witness from a fresh Git archive.
No official programme was reserved or executed and no official seed or
protected data was opened. This records findings at that revision. Any
remediation needs verification at its own exact revision.

## Material findings

| Evidence boundary | Observation | Required independent retest |
| --- | --- | --- |
| Realized power and its time budget | The planner derives forecast `required_periods` and development-sample MDEs. The final study checks `power.status` and reuses those MDEs without verifying the realized eligible period count. The power-window start is matched to the freeze. The end and registered schedule still need reconciliation with the study deadline and binding validation folds. Using the development MDE can turn a supported small-sample statistical rejection into an economic pass without adequate planned power. | Retain the development variance and threshold. Test scheduled and actually usable support at one period below, at and above the frozen requirement. Compute realized MDE from the pinned prior variance and realized sample count. Verify underpowered or out-of-window results stay INSUFFICIENT. |
| Completed official controls can outlive the runtime they qualified | New official admission validates the host runtime and generator proofs. A later study reads the pinned programme and screen counts through `verified_control_screens` without checking the admitted runtime against the study runtime, even though historical calibration was for the former implementation. The runtime digest also omits `risk.engine`, which supplies actual Backtester position sizing, and `shared.models`. | Fail closed on a completed ledger from an earlier relevant implementation or runtime. Exercise stale control pin and changed transitive risk source cases while preserving old ledger evidence. This test can use a labeled mechanism fixture without executing official controls. |
| Prior development power provenance | A matched acquisition/registration, release pin, evidence class and immutable paired returns are validated. A prior report's `RECORDED` status and `qualified_development` purpose do not by themselves establish verified coverage. The runner can release coherent developmental paired returns with `qualification.gates.coverage=false`, while `_development_power` only reads the immutable return artifact and report identity. | Bind a qualified prior coverage and sample verdict to the same report before using its variance for confirmation. Test a valid retained report with a known coverage veto and the same evidence class. It must not establish required power. |
| Alternative funding-price integrity classification | The repricer emits `funding_price_reconciliation` for contradictory booked settlement cash, original net, settlement counts, equity clock or terminal equity, as well as other projection problems. The coordinator catches that reason and records an insufficient alternate arm. Development can still release a RECORDED financial result because non-frozen classification precedes qualification gates. | Distinguish missing/unqualified alternative evidence from inconsistent booked inputs. A baseline accounting contradiction must produce a durable ERROR with no valid release. A genuinely unsupported alternative stays INSUFFICIENT for the qualifying comparison, with baseline financial results unaffected. |

The current frozen coordinator admits only labeled synthetic releases.
The successful joined restricted-worker demonstration can exercise scope,
consumption and release. Its RECORDED outcome does not independently prove
the actual economic PASS/FAIL path. The issues above do not imply a real
market approval was published. Existing F07 and W10-26 work covers
joined draft audit/projection tests and fixed-path repricing with prior
booked fees and quantities. Final qualification still needs the evidence
gates, independent retest and separate authority.
[Specification, inference and power](../P1D_WALK_FORWARD_ROBUSTNESS_SPECIFICATION.md#8-economic-endpoint-inference-and-power) ·
[Specification, failures](../P1D_WALK_FORWARD_ROBUSTNESS_SPECIFICATION.md#10-failure-artifacts-and-reproducibility) ·
[Coordinator](../../../research/runner.py) · [Registry](../../../research/registry.py) ·
[Repricer](../../../research/funding_sensitivity.py)

## Independent numerical witness

The exact candidate ran the following case in CPython 3.11.9 on a synthetic
series with the registered six-column comparison family and 4/6/8 block
lengths. Development variance is `.0009` in the fixed witness. The
prior sample of 400 periods gives MDE `.0048534015500871375`. Planning
requires 377 periods at floor `.005`. The three 64-period folds admit
192 actual periods and generate genuine strong inference. At the same
prior variance the realized MDE is `.007005281728570388`. The pure gate
returns PASS with the copied development MDE and INSUFFICIENT
(`inference_support`) with the realized-period MDE. The synthetic
booleans below select a hypothetical qualification branch in the pure
gate. They do not enroll or open a freeze.

```python
from research.contracts import BAR_MS
from research.reports import GateEvidence, QualificationCheck, qualify
from research.robustness import BootstrapSpec, PairedFold, infer, power_for_variance

family = ("cash-base", "ema-base", "take-all-base", "cash-stress",
          "ema-stress", "take-all-stress")
spec = BootstrapSpec(family=family, block_lengths=(4, 6, 8), resamples=999,
                     alpha=.05, seed=1, plausibility_sha256="a" * 64)
folds = tuple(
    PairedFold(str(i), i * 64 * BAR_MS, family, tuple(
        tuple(.02 + .0001 * (j % 3) - .0001 * k for k in range(6))
        for j in range(64)
    ))
    for i in range(3)
)
result = infer(folds, spec)
prior, realized = (
    power_for_variance(gamma0=.0009, variance=.0009, periods=periods,
                       comparisons=6, alpha=.05, target=.8, effect=.005)
    for periods in (400, result.periods)
)
evidence = GateEvidence(synthetic=False, frozen=True, approval_sha256="a" * 64,
                        coverage=True, controls=True, power=True)
decisions = []
for basis in (prior, realized):
    checks = tuple(
        QualificationCheck(row.hypothesis_id, row.estimate, row.adjusted_p,
                           row.lower, row.upper, .005, basis.mde)
        for row in result.lengths[0].comparisons
    )
    decisions.append(qualify(evidence, checks, family, alpha=.05))
assert prior.required_periods == 377 and result.periods == 192
assert [decision.status for decision in decisions] == ["PASS", "INSUFFICIENT"]
```

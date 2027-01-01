# IR27 representative resource comparison plan

The candidate adds an optional selected-candle observer, an enrolled prospective
guard and an additional provenance consistency check during snapshot encoding.
On existing callers the observer is absent, prospective admission is disabled
and no observations are copied into a research adapter. The evidence class
check still executes in ordinary serialization. The IR27 patches do not touch
the feature implementation or the P1-C harness.

Use the approved specification merge tree `36cc63f08977904231fa20e8ab5689dd532b64f9`
and the candidate commit recorded at launch, with the same Windows host,
interpreter, dependencies, fixture seed `20261221`, representative workloads and
default host power settings. Run one worker at a time. Record all attempts,
versions, wall time, peak RSS, input counts and the encoded stream commitment.
Use the existing independent manifest golden and P1-C compatibility fixtures.

The fixed diagnostic sequence is baseline, candidate, candidate, baseline for
compute, and candidate, baseline, baseline, candidate for encoding. Use
`python -B -m tools.benchmark_p1c --worker representative <variant>` for each
sample. Compare grouped results without treating two observations as the formal
five-repeat acceptance result. Retain every sample including any worker failure.

Run one formal candidate repeat on the representative shape with the unchanged
default warmup and five scored repeats. Evaluate its compute and encoded medians
against 12,000 and 6,000 decisions/s and use every existing latency, RSS,
input and determinism condition. Preserve all prior failed attempts. No additional
repeat is selected based on outcomes. If the representative gate misses again,
keep W10-31 failed and retain the paired diagnostics without attributing a cause
that the evidence does not distinguish.

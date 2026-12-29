# PR #27 implementation remediation

The December 29 checkpoint adds durable engineering enrollment, verified
official admission in an isolated fixture, typed terminal integration, and
coordinator fixes. Its tested scope and remaining approvals are tracked in
the [final follow-up](P1D_IR27_FINAL_REMEDIATION.md).

The [final follow-up](P1D_IR27_FINAL_REMEDIATION.md) records IR27-05–07,
the synthetic security evidence and the latest acceptance status.

The independently reviewed starting head was
`8c62ec0a300bc2d9591022dc27ca0cfe150984b9`. The local branch and remote draft
matched after fetching. The governing specification remains the PR #26 merge at
`36cc63f08977904231fa20e8ab5689dd532b64f9`.
The [acceptance record](P1D_WALK_FORWARD_ROBUSTNESS_ACCEPTANCE.md) preserves
the historical counts. The [W10 matrix](P1D_WALK_FORWARD_ROBUSTNESS_RESULTS.md)
records each executed requirement and remaining limitation.

## Final verification

The final application and test tree was verified at
`537b14757d5ea89e191e6ac9a220be617a535e02`. The implementation and test
files match `fa8ea62d312523ee26112aca11ab30e5414341a8`. Subsequent commits
retain documentation and evidence only.

| Check | Executed result |
| --- | --- |
| Standard suite | 1,109 passed, 25 PostgreSQL opt-in skips, 83.89 s. |
| Disposable PostgreSQL 18 suite | 1,134 passed, zero skips, 105.86 s. The loopback-only cluster was migrated to `d7e2b4f9a601` and stopped after the run. |
| Frozen P1-B differential | All four trade/mark and diagnostic-off/on projections passed in both suites. |
| Audited-main financial artifacts | All 20 retained comparisons matched between `fa8ea62d312523ee26112aca11ab30e5414341a8` and `d076cceb6ab38268f739bb61ca225272976d398e`. [Archived projection](evidence/p1d_ir27_replay.json) |
| Static and repository checks | Ruff clean, MyPy clean across 188 files, local links and whitespace clean. |

Commands used for the final suites and static checks on Windows CPython 3.11.9:

```text
python -B -m pytest -p no:cacheprovider -v -rs -o faulthandler_timeout=25
alembic upgrade head
alembic current
python -B -m pytest -p no:cacheprovider -v -rs -o faulthandler_timeout=25
ruff check --no-cache .
mypy --explicit-package-bases --cache-dir <writable-cache> .
git diff --check
```

The second pytest run used `DAEVAI_RUN_DB_TESTS=1` and disposable loopback
credentials. An earlier standard attempt ended before pytest emitted a
summary. Its partial transcript supplies no final result.

## Findings

| Finding | Root cause and change | Executed regression and scope |
| --- | --- | --- |
| IR27-01 · W10-13, 28, 49 | The released-run ledger stored the semantic digest only. The additive local SQLite `release_manifest_pins_v1` table commits the canonical complete manifest in the same transaction as its release. Historical rows stay intact and verification refuses an unpinned release. | The operational acquisition mutation originally passed verification. `test_p1d_runner.py` and `test_p1d_reports.py` now cover equal projections with different exact manifests, altered operational inputs, wrong pins, full substitution, artifact corruption, interruption before and after registry commitment, and offline verification. Focused report/runner run passed eight cases before the subsequent frozen expansion. |
| IR27-02 · W10-01, 02, 16, 18, 44 | A single bounding span conflated event, evidence and family permissions. Planning now sweeps authorized event slices by family and checks the corresponding union of evidence windows, evaluation, protection and registered padding before opening inputs. | The coordinator originally accepted a trade-window gap. `test_p1d_folds.py` and `test_p1d_runner.py` exercise allowed adjacent windows, disjoint trade and evidence gaps, mark absence, warmup, funding and positive-lag boundaries, and an input-open spy. Historical fitted-label pathways still require their own acceptance. |
| IR27-03 · W10-01–03, 09, 12 | Nullable SQL clocks admitted old event keys without version proof. The enrolled v1 relation must carry the actual per-version observation and receipt within scope. A proved receipt with null consumer visibility is retained with its absence reason and is ineligible for causal features. Source-row validation also rejects unproved version clocks. | The disposable SQL red fixture reached a malformed protected-version payload. The corrected predicate retained exactly the authorized original and the separately proved receipt, excluding unproved clocks, an out-of-order clock, and revisions at the protected evidence boundary. The final fixture also exercises absent enrolled evidence and no fallback. No alternate source contract or latest-row proof was inferred. |
| IR27-04 · W10-06–08, 11–13, 32–34, 47 | Physical segment order was not logical order. Overlapping segments now use a bounded streaming merge after envelope validation. Coverage and execution use the same bounded identity/alias resolver. Jobs with nonoverlapping segments retain the streaming extraction path. | The red fixture reported a false conflict for a correction in another evidence segment. `test_cross_segment_candle_has_one_execution_version_and_coherent_coverage` compares early and late financial cutoffs, original causal selection, and a restart-safe coverage audit. Existing replay regressions cover contradictory aliases and invalid ancestry. Broader segment and resource cases remain listed in the W10 matrix. |
| IR27-05 · W10-25, 29–30, 38–41 | A free-form evaluator could run work outside the registered estimates. The entry point no longer accepts callbacks. Versioned preflight checks the separate aggregate approval. The bounded engineering pilot charges actual replay and inference calls, bytes, wall time and RSS. The durable ledger rejects competing or repeated reservations, seed changes and replacement of invalid work. | `test_p1d_controls.py` and `test_p1d_limits.py` exercise preflight, actual arm and output caps, timeout inside the last arm, memory, competing reservation, retained failure and restart denial. Programme admission fails closed at `control_generator_unverified` even with synthetic approval fixtures. Full joined generator execution and complete calibration verification remain open. |

## Synthetic frozen evaluation

The full synthetic release at `24544d3` pins the exact registration, candidate,
runtime, synthetic input content ID and release policy. It checks the fixed
validation interval before access, records durable access intent, consumes once,
and captures the invented data in a private verified snapshot. It then runs three
folds, matched controls, binding cost stress and inference before releasing the
decision and its provenance. The restricted output contains one decision file
and the full manifest. The synthetic status is `RECORDED`.

`test_full_synthetic_frozen_replay_has_only_a_verified_approved_release`
independently encodes the fixture input commitment and verifies 77 accessed
records. The same test covers contamination denial, changed input commitment,
worker interruption, cleanup, recovery of the release by digest alone, and
refusal to consume twice. The existing concurrent registry tests exercise
same-grant contenders. The Windows test process was outside the Administrator
role and had no enrolled second synthetic OS identity. Separate-identity
filesystem and database isolation remain unverified.
No actual protected data or production service was used.

### Reproduced failures

The targeted red checks used the working implementation immediately before
the corresponding fix. Pytest reported `DID NOT RAISE ResearchError` for
both the acquisition mutation and trade-window gap. Disposable PostgreSQL
reached the intentionally malformed unauthorized payload and returned
`invalid_source_record`. The retained split-segment fixture raised
`execution_conflict` on its proved child version. The new full frozen fixture
initially raised `frozen_release_unapproved`. The committed fixtures preserve
these scenarios with their original expected outcomes.

## Control readiness

The finite flat-market oracle proves the complete null for six comparisons in
that fixture. Zero-rate settlements and matched opportunities are explicit,
and transaction costs never improve the candidate over cash or the EMA. The
matched take-all arm has identical executions. A separate independent
cash-accounting oracle uses fixed stop and target hits to verify a stronger
synthetic edge and a base-cost success with binding stressed-cost failure.
The placebo fixture independently checks counts, masks, whole blocks and tails.
[Finite fixture source](../../tests/test_p1d_control_oracles.py)

The engineering pilot scores six comparisons on the actual 18 engine-arm
results from three synthetic folds and two binding costs. Its inference output
is a resource measurement. The finite truth fixtures do not validate three
independent stochastic complete-null generators or six MDE-calibrated
alternatives. The approved programme remains at **0 of 5,400** replications and
requires both an independently reviewed joined generator and separate compute
approval. The 600-per-scenario design, count thresholds and nominal alpha
remain pinned. A full execution budget cannot be proposed as qualified from an
engineering pilot alone.

### Measured pilot and provisional budget

Two isolated pilots at `fa8ea62d312523ee26112aca11ab30e5414341a8` used seed
`20261227`. Each scheduled, started and completed one engineering replication.
Each consumed 18 engine calls, one inference call, zero fits and 12,794 canonical
retained bytes. The worker supervisor recorded 66,646,016 and 66,109,440 bytes
peak RSS. Individual replay arms took 2.50–7.09 ms and inference took 1.877 and
2.070 s. End-to-end retained output was 15,243 and 15,236 bytes.

The independently calculated plan requires 97,200 engine calls and 5,400
inference calls if the joined generator uses three folds, three financial arms,
and two binding costs. Extrapolation from the slower measured pilot gives
11,869.50 s and at least 82,312,200 bytes at the observed full record size.
Generation, durable ledger, retained inputs and operating overhead are additional.
These are provisional inputs to a future aggregate budget. There is no approved
full-programme budget, and the integrated generator proof is incomplete.

## Timing and handoff

The controlled representative work followed the [preregistered timing plan](evidence/p1d_ir27_performance_plan.md).
Every ABBA/BAAB worker completed on the same host and interpreter, with identical
input counts. The four encoded workers produced the same stream digest.

| Diagnostic variant | Baseline samples at `e4c39af` | Candidate samples at `537b147` |
| --- | --- | --- |
| Compute, decisions/s | 15,766.81 and 14,666.60 | 15,743.95 and 14,711.11 |
| Encoded, decisions/s | 7,631.87 and 7,757.60 | 7,529.11 and 7,713.05 |

The diagnostic did not isolate a reproducible compute slowdown. The candidate's
two encoded samples averaged about 0.96% below the baseline's two samples.
That comparison alone does not establish a regression or independently close a gate.
The one predeclared five-repeat candidate run at
`537b14757d5ea89e191e6ac9a220be617a535e02` passed the original thresholds
with medians of **15,751.16 compute and 7,640.12 encoded decisions/s**.
P95/P99 latency was 108/169 µs and RSS uplift was 7.95 MiB. Deterministic
bytes and same-input checks passed. The two historical representative misses
remain in the acceptance record.
[Paired samples](evidence/p1d_ir27_p1c_paired.json) ·
[Unchanged five-repeat run](evidence/p1d_ir27_p1c_representative.json)

The P1-D matrix at `fa8ea62d312523ee26112aca11ab30e5414341a8` repeated all six
engineering workload shapes twice. Both 519-market acquisitions retained
2,273,739 rows and matching content IDs. Export completed in 127.59 and 138.53 s,
with offline verification in 81.17 and 84.80 s and indexing in 87.05 and 87.33 s.
Shard and coverage size was 349,333,709 bytes and the index used 61,845,504 bytes.
The 249,660-candle replay arm ran in 1.34 and 1.36 s. Six-comparison inference
took 2.18 and 2.28 s. Both over-limit plans were rejected.
[Raw P1-D matrix](evidence/p1d_ir27_p1d_resources.json)

The [PR diff](https://github.com/CodeByD3v/DaevAI/pull/27/files)
shows the exact source/test changes. The [commit list](https://github.com/CodeByD3v/DaevAI/pull/27/commits)
keeps the evidence attributable to the relevant implementation revisions.
F07 and F12 remain open pending independent implementation acceptance and owner
sign-off. W10-45 remains a downstream P1-E prerequisite.

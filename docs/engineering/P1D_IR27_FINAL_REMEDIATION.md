# PR #27 final implementation follow-up

## Statistical remediation after independent review

This follow-up starts at independently reviewed draft head
`0004de81d65063ebda6685f19925e6fb112fadd4`. The approved specification
remains `36cc63f08977904231fa20e8ab5689dd532b64f9`. The application checkpoint
for the new verification is `916d421f3538cd42db805ed54ed66a5314b8773f`.
The earlier results below retain their original revisions and observations.

### IR27-08 · Permutation-sensitive causal fitting

The old statistic weighted offsets inside each whole block identically.
If (P) moves whole blocks with equal masks, the aggregate
`sum(weight[i % 8] * label[i])` is invariant to (P). It could exercise the
permutation API without changing the feature-label alignment used to fit.
The counterexample keeps the old score at zero before and after swapping
two valid blocks. With fixed features and (y=x), the new regression
slope changes from (+1) to (-1) and the prediction for (x=1.5)
changes from (+1.5) to (-1.5). The first focused run reproduced the
missing replacement fit at the reviewed checkpoint.

Each training fold now builds a causal per-market volume-contrast matrix
from sealed candles. Independently seeded block coefficients supply
variation across blocks. Constructed training labels have the known
association (y=x), with censored and late labels independently excluded
by chronological admission. The permutation moves whole joint label blocks
among identical masks, leaving feature values, clocks, membership and the
short tail fixed. The learner uses the observed-pair statistic
`sum(x*y)/sum(x*x)`. The validation policy selects from the signed model
score using the already sealed volume contrast, with a fixed tie rule.
A permutation may leave the fitted decision unchanged.

The test recomputes the fitted slope with integer arithmetic and a rational
denominator. A validation-partition label with a deliberately extreme value
leaves the result unchanged. The retained v2 payload records feature clocks
and values, label membership, paired masks, the permutation seed and digest,
the slope and the validation selection digest. Pilot tests bind the selection
digest to actual entry times and symbols in the financial ledger.

### IR27-09 · Seeded decision missingness

A separate per-fold domain chooses the symbol and a one-millisecond candle
delay early in warmup. The original decision abstains under its earlier
cutoff. Recovery precedes active validation. A separately selected symbol
has missing required taker imbalance on one of cash offsets 5, 6 or 7 in
each block. That decision abstains and the next available in-fold
same-symbol decision recovers. The other symbol at the affected timestamp remains
eligible. Optional causal funding remains unavailable, while the execution
ledger retains the shared exact zero-rate settlement schedule. Causal
decisions receive no imputed required value and all financial arms receive
the same complete execution paths.

The observed absence pattern is generated independently of the market
shock seeds. Required validation gaps occur on baseline cash slots. All
48 active symbol decisions per fold remain usable and each trading arm
retains 24 realized fills under the shared one-position capacity. The
candidate retains 12 fills per market. The take-all arm uses the unchanged
fixed priority. Accordingly the active return vectors, dependence and
MDE calibration are unchanged. This is a local fixture for independent
missingness on known cash slots. It leaves outcome-dependent or
active-slot missingness to separately specified experiments.

### Aggregate supervision

The bounded Windows pilot assigns its suspended launcher to a Job Object
before its first thread runs. Child processes inherit the job. A kernel
private-commit ceiling and accounting are separate from the sampled
process-tree working set. External wall time includes startup, shutdown and
registry work. The supervisor records observed durable SQLite, sidecar and
scratch high-water marks and stops an over-budget worker. SQLite page
limits also reject durable growth inside the transaction. The final
ledger check binds artifacts to the attempted seed, scenario, outcome and
expected v2 fold structure before recording completion. Malformed,
missing and interrupted artifacts cannot produce an accepted screen.

The local storage supervisor samples transient files and does not supply
an operating-system disk quota. An exact process-tree RSS ceiling and
hard transient journal/scratch quotas on the official host remain
pre-launch requirements. Official admission fails closed at
`control_supervisor_unqualified` even with a complete synthetic approval
fixture. The official seed schedule remains unopened.

See the [statistical budget update](P1D_CONTROL_COMPUTE_PROPOSAL.md) and
[executed W10 matrix](P1D_WALK_FORWARD_ROBUSTNESS_RESULTS.md).

### Verification and handoff at `916d421`

| Check | Executed result |
| --- | --- |
| Standard regression | 1,135 passed, 26 opt-in PostgreSQL skips, 88.98 s. |
| Disposable PostgreSQL 18 | 1,161 passed, zero skips, 108.65 s. The loopback SCRAM cluster reached Alembic `d7e2b4f9a601` and was shut down. |
| Compatibility | All four frozen P1-B projections matched in both suites. All 20 audited-main artifacts matched. [Recorded projections](evidence/p1d_stat_replay.json) |
| Static and documentation | Ruff clean, MyPy clean across 194 files, local links and Git whitespace clean. |
| Affected workloads | Two fresh processes each for registered inference, the prior engineering control pilot and the revised joined pilot. All six completed. [Raw measured results](evidence/p1d_stat_resources.json) |
| Recovery and retained data | Actual termination of both synthetic children preserves consumption and honest unknown counts. The disposable repair fixture retains INCOMPLETE as well as UNKNOWN. Eight separate input mutations changed their scoped content IDs. [Crash evidence](evidence/p1d_stat_faults.json) · [Coverage evidence](evidence/p1d_stat_coverage.json) · [Mutation and offline replay evidence](evidence/p1d_stat_retention.json) |

Windows CPython 3.11.9 executed the two full suites with
`python -B -m pytest -p no:cacheprovider -v -rs -o faulthandler_timeout=25`.
The disposable integration run set `DAEVAI_RUN_DB_TESTS=1` and
`DAEVAI_W10_SCRAM_TEST=1`. The affected resource matrix ran with
`python -B -m tools.benchmark_p1d --out <fresh-directory> --workloads inference controls-pilot stochastic-controls-pilot --repeats 2`.
The existing P1-C resource and full-size P1-D snapshot results retain
their original revisions. The feature engine, Backtester, paper paths and
1h EMA are outside the changes.

The first pair of native-job pilots at `77701f4` failed during OpenBLAS
startup. Their full resource records remain alongside the final matrix.
The revised deterministic one-thread startup allows the worker to run
inside the Windows Job cap. Initial local fixture failures exposed the
missing slope fit and invalid metadata-row arity and were corrected before
retaining the executable witnesses.

The changes support independent generator re-review. W10 currently has
15 passed, 31 partial, 2 blocked and 1 downstream scenario. Remaining
subcases include integrated restricted-worker deployment, the remaining
publication and iterator fault points, financial provenance combinations
and official programme resource validation. F07 and F12 still require
independent acceptance and owner sign-off. Zero official Monte Carlo
replications ran.

## Previous implementation follow-up

The starting draft matched independent review head
`6b7a1886a746a8baf1f8efd21466799ad0e5eaa1`. The approved P1-D specification
remains the PR #26 merge at `36cc63f08977904231fa20e8ab5689dd532b64f9`.
The [previous review and tested results](P1D_IR27_REMEDIATION.md) remain tied
to their original revisions.

## Exact final verification

The complete application and regression revision was
`5ff43942b6269492286f2e650582d99ca5a05d60`. Subsequent changes retain
documentation and evidence. The synthetic integration oracle also used this
application tree.

| Check | Executed result |
| --- | --- |
| Standard | 1,125 passed with 26 opt-in PostgreSQL skips in 103.97 s. |
| Disposable PostgreSQL 18 | 1,151 passed, zero skipped, in 129.98 s. The loopback-only SCRAM cluster reached Alembic `d7e2b4f9a601` and was stopped before benchmarking. |
| Compatibility | All four frozen P1-B projections passed in both suites. All 20 audited-main artifacts matched the oracle at `d076cceb6ab38268f739bb61ca225272976d398e`. [Audited projection](evidence/p1d_ir27_final_replay.json) |
| Static | Ruff clean. MyPy clean across 189 files for the application/standard test tree and 191 including the standalone evidence probes. |
| Supplemental integration | [Recorded assertions](evidence/p1d_ir27_final_integration.json) include equal offline projections, four actual lag queue cases and four exact/estimated funding replay cases, plus return, power and count oracles. |

Executed pytest command in both modes was
`python -B -m pytest -p no:cacheprovider -v -rs -o faulthandler_timeout=25`.
The database run used `DAEVAI_RUN_DB_TESTS=1`, test-only SCRAM credentials and
the disposable-cluster-only `DAEVAI_W10_SCRAM_TEST=1` assertion. Static checks
used `ruff check --no-cache .` and
`mypy --explicit-package-bases --cache-dir <writable-cache> .`.
An earlier attempt at `8232143` passed the standard suite but reported
1,150 database passes and one fixture failure. PostgreSQL refused the
deliberately incorrect password and SQLAlchemy wrapped the driver's exception.
The final fixture tests the SCRAM refusal directly at the driver boundary and
continues to test direct relation denial under a valid ordinary login.

## Resource results

The [serial matrix](evidence/p1d_ir27_final_resources.json) completed two
fresh-process repetitions each of small snapshot, full-size snapshot,
limit-edge joint replay, registered inference, existing control pilot,
overflow guard and joined stochastic controls. The full-size exports both
retained 2,273,739 rows and the same content ID. Export took 99.06 and 100.08 s
under the existing 180 s limit. Offline verification took 64.49 and 65.03 s,
and indexing took 63.41 and 63.86 s. Both retained 349,333,709 bytes of shards
and coverage and used 61,845,504 index bytes. Process-tree RSS peaks were
77,021,184 and 78,172,160 bytes. The processing accounts recorded
348,977,800 decoded normalized bytes on each acquisition.

The P1-C feature engine and the financial, paper and 1h EMA paths are unchanged.
The affected export and study workloads were rerun. The historical P1-C
representative pass and earlier misses remain in the original record.

```powershell
python -B -m tools.benchmark_p1d --out '<fresh-output-directory>' --workloads small-snapshot joint-arm inference controls-pilot overflow stochastic-controls-pilot representative --repeats 2
```

## Remediation and verification boundaries

| Finding | Implementation and evidence |
| --- | --- |
| IR27-01 | The existing exact full-manifest pin and offline release verification remain in use. The reproduction probe verifies both new report runs with their independent registry pins. |
| IR27-02 | The existing family-specific planning unions run before input access. The synthetic control pipeline passes through the same planning and label admission entry points. |
| IR27-03 | The existing PostgreSQL event and receipt/observation predicates run before payload projection. The adapter additionally checks returned family, market, event and evidence metadata before handling the payload. |
| IR27-04 | The existing bounded merge and common revision resolver remain in use. Decoded-input counters are charged before per-segment duplicate elimination, including overlapping authorized segments. |
| IR27-05 | A fixed enrolled generator drives causal decisions, portfolio arms, training-label permutation, inference and artifact accounting under one aggregate meter. SQLite retains reservation, seeds, started attempts, results or invalid reasons, actual usage, artifacts and terminal state. Bounded engineering runs cannot publish an official screen. The 5,400-replication screen requires separate aggregate compute approval and independent re-review. |
| IR27-06 | The producer counts received normalized objects against the requested family before validation. The scope check sees the envelope and the funding attestation timestamp needed for authorization. A prohibited return stops consumption and blocks replay and publication. The journal persists possible contamination with the consumed grant using redacted counters and bounded reasons. |
| IR27-07 | The approved four-million-row and 1 GiB normalized decoded-byte processing ceilings are checked before deduplication. Retained quota, shard and record size remain independent. The versioned acquisition ledger records processing separately from the content descriptor. A pre-publication overflow removes staging and leaves no complete manifest. |

The fail-first source-event fixture at the reviewed checkpoint raised the scope
error but logged `INTERRUPTED` instead of `CONTAMINATED`. Both duplicate-cap
fixtures reached pytest's `DID NOT RAISE ResearchError` assertion. The corrected
fixtures cover out-of-window event and evidence clocks, wrong market and family,
malformed authorized data, midstream provider failure, a payload object that
raises on inspection, journal failure, blocked release and retry, unknown counts
after restart, exact row/byte limits, equivalent-content duplicates, cumulative
segments and families, and index cleanup.
[Frozen tests](../../tests/test_p1d_runner.py) · [Snapshot tests](../../tests/test_p1d_snapshots.py)

## Access and processing records

`InputAccounting` records received, validated, rejected, duplicate and written
rows, plus normalized decoded and staged bytes by requested family. The
materialized transport byte count remains unknown when the source exposes only
objects. An interrupted iterator, including a PostgreSQL cursor with a buffered
page, supplies only observed counts from the exposed prefix. Writes on a failed
attempt describe staging work. A crash with no durable final accounting
preserves the started attempt and marks final counters and contamination as
unknown. When journal insertion fails, durable consumption still denies retries
and exact release requires a completed clean accounting record.

An authorized record's JSON size counts even when its canonical bytes match a
previous record. At the first row beyond the aggregate limit, the scope
envelope may be checked but payload processing stops. Processing measurements
live in the registry independently of manifest and content-derived IDs.

The [Windows restricted-process probe](evidence/p1d_windows_isolation_probe.ps1)
created a disposable NTFS fixture and an unprivileged low-integrity child with
only `SystemRoot` and `WINDIR` in its environment. The coordinator could open
the raw synthetic file. The child could read the approved decision and was
denied raw access through the file, hard link and junction at the OS boundary.
The host did not authorize creation of a symbolic link. A separate disposable
PostgreSQL login fixture checks the database boundary. The frozen release and
offline verifier fixtures exercise the application boundary.

The [cross-process and numerical oracle](evidence/p1d_final_oracles.py) replays
one physical acquisition under two hash seeds with source callbacks poisoned.
The report semantic projection, all artifact commitments and the P1-C stream
match. The independently pinned full run manifests are distinct. The same
probe covers aligned returns, zero returns and undefined Sharpe, invalid
equity clocks and denominators, planning variance and support, and the
fixed-count screen diagnostics. It also executes the zero- and positive-lag
queue fixtures through the financial engine and reconciles reported and
estimated funding prices under both cost settings.

The [disposable PostgreSQL coverage probe](evidence/p1d_postgres_coverage_probe.py)
committed a repair after the first family return. The first retained
repeatable-read acquisition kept the older-than-48-hours missing candle, while
the child moved the complete count from two to three and kept the UNKNOWN
candle. The original audit survived restart. The other market's unproved
lifetime kept its expected count null. All seven families were retained,
funding disclosure preserved one reported and one estimated price, and
reversed physical insertion gave the same repaired content with a distinct
acquisition and manifest. [Initial execution](evidence/p1d_ir27_coverage_initial.json) ·
[Expanded restart and duplicate checks](evidence/p1d_ir27_final_coverage.json)

## Remaining acceptance

The [49-scenario executed matrix](P1D_WALK_FORWARD_ROBUSTNESS_RESULTS.md)
identifies each outstanding subcase. The official programme has zero executed
replications. The [measured budget proposal](P1D_CONTROL_COMPUTE_PROPOSAL.md)
is pending owner approval. The operating-system probes establish specific local synthetic
boundaries. A deployment-bound end-to-end exercise, additional supported path
variants and deployment identities remain separate. F07 and F12 remain open
for independent acceptance and owner sign-off. W10-45 remains a downstream
P1-E dependency.

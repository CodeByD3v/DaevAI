# PR #27 final implementation follow-up

## 2026-12-29 · Enrolled controls, independently pinned power, and source identity

The published review baseline is `0f3f11f29d50e14f23e58af50f06af1a141b2d38`.
The immutable-history implementation and its original local evidence remain
at `083f9f1e457ebf60c34576f0bf16fd889cfb540f`. The next application
checkpoint is `a749df896a97470878c709cc26ae54cf917a800b`.

The registry now records an immutable engineering envelope with exact named
programme commitments and cumulative work, elapsed, artifact and storage
limits. A reservation consumes its full allocation, even if the worker
terminates before it can report usage. The benchmark enrolls both named
fresh-process pilots in one ledger. Their seeds remain in the pilot namespace.
The official branch checks the schedule commitment without deriving a seed,
verifies the host and application bindings, and records the authoritative
admission atomically. Its terminal path uses the same streamed semantic
verification as engineering. A positive reservation test uses an isolated
fixture and prohibits seed derivation and execution. No available official
host attestation has been established.

The development-power path uses the exact approved prior report and
paired-return artifact, checks the prior dataset and reviewer pins, and
requires eligible, independently reviewed pre-registration or pre-freeze
evidence. It never hands the current validation portfolio to power planning.
Nonstationary or unavailable evidence is explicit. Hard inference and
publication failures propagate as errors. A known coverage insufficiency
retains reasons and scope without publishing financial artifacts as complete.
The statistical report records the binding block-length veto. Estimated
settlement-price use discloses the unsupported sensitivity case pending a
registered, qualified alternative-price projection.

PostgreSQL admission verifies the connected endpoint, session and execution
principal, exact schema-qualified relation, and a pinned catalogue commitment
before family reads. The extractor locks the enrolled relation before the
repeatable-read payload view and never falls back to an unqualified name.
Development extraction can use an enrolled provider through the coordinator.
Retained replay stays offline. The coverage audit now records independently
proved funding due keys, rates and price provenance, uncovered schedule
intervals and lifetime generations. It does not infer missing settlement
cadence from observed settlements. Export has an independent timeout for a
stalled source. Platform, protected-principal integration, additional
publication faults and empirical qualification remain separate acceptance
items in the executed matrix.

## Walk-forward integrity and official admission

This follow-up starts at reviewed draft head `0f3f11f29d50e14f23e58af50f06af1a141b2d38`.
The approved specification remains `36cc63f08977904231fa20e8ab5689dd532b64f9`.
The application checkpoint for this follow-up is `083f9f1e457ebf60c34576f0bf16fd889cfb540f`.

### IR27-10 · One immutable history per replication

The engineering probe at master seed `20261229` reproduced volumes 13, 16
and 14 for the same market A candle closing at 14,400,000 ms on the old
engine. Fold-local generators also independently generated warmup bars
that overlapped earlier validation data.

V3 generates a frozen chronological dataset once per engineering
replication. Distinct replication-level streams drive training,
opportunity assignments, market shocks and missingness. The commitment
includes the runtime and generator proof, replication identity, all domain
commitments, ordered trade and mark bars, exact zero-rate funding records,
raw training labels with endpoint and availability clocks, masks and
opportunity memberships. No synthetic revision stream is registered for
this generator. Each candle carries a stable record identity and receipt
clock. Each fold slices that dataset and starts a new feature, strategy and
portfolio instance. Permutation and fitting still use their own fold seed.

A synthetic label that becomes visible after the first training cutoff
retains the same identity, event and outcome in all folds. The later
training cutoff can admit it without rewriting history. The existing P1-C
decision seal requires exact causal candle availability; the replay
request clips candle reads at the requested slice. The fold plan binds
the parent dataset and the artifact binds the train, warmup, validation,
decision and fit evidence. Funding, trade and mark data in overlapping
slices have one lineage, even when consumers admit different views.

The membership test independently derives the chronological label set
and feature values from canonical rows, rehashes source slices with
standard-library JSON and SHA-256, compares earlier validation against
later warmup, mutates a shared bar and a future bar, and changes the
replication and permutation seeds separately. Half-open decision
intervals compare 62 shared sealed candles. The raw execution and warmup
slices compare all 64 source candles, including the two whose decision
closes at the prior validation endpoint. [Regression oracle](../../tests/test_p1d_controls.py) ·
[Executable probe](evidence/p1d_ir27_integrity_probe.py)

### IR27-11 · Authoritative registry admission

The previous public registry method accepted a synthetic fake-approved
non-pilot reservation on the unqualified host. Its public runner check
did not cover that path. The same SQLite write transaction now checks
consumption and conflicts, exact approved policy and programme bytes,
generator and source/runtime commitments, replay, inference and fitting
budgets, and an immutable typed host envelope. The envelope binds an
independent review reference, owner approval reference, execution identity,
supervisor configuration digest and the proposed host limits. Registering
an envelope records claims from the trusted coordinator. The execution
boundary still requires a qualified host, which this revision cannot
attest. The direct registry route and the wrapper share that decision.

The isolated tests cover 16 admission denial cases, including altered
programme and runtime, resource and owner mismatches, insufficient
replay/inference/fit budgets, missing enrollment or approval, prior
consumption and a competing pilot. Spies prohibit seed derivation, replay,
fit and inference on the denied path. Disposable historical-row and
pilot fixtures exercise the active/consumed cases with zero new official
reservations and zero attempts. The registry has no revocation protocol
in this package. The trusted coordinator remains responsible for who may
write registry records. Engineering uses a separate reservation method,
`pilot-*` namespace and a one-attempt-per-scenario cap.

### IR27-12 · Typed artifact and terminal semantics

`synthetic-control-replication.v3` is a strict, finite, canonical JSON
contract. The verifier streams one SQLite row at a time and checks the
byte limit before selecting the BLOB. It checks the artifact digest and
schema, verifies programme/scenario/attempt/seed bindings and regenerates
the bounded synthetic dataset. The verifier rechecks chronological fold
and membership, the causal seal and availability evidence, fit masks and
permutation, the prescribed order set, and the paired return grid. It
independently reconciles the recorded synthetic ledger against trade
bars, fixed costs, risk sizing, shared opportunity capacity and booked
equity. The checks cover the exact six hypotheses, both costs, the
registered draw and block counts, NumPy runtime, inference seed, p-value
lattice, stored means and Holm adjustments. Detection is the primary
family rejection under a complete null and the primary designated
rejection for an alternative. Economic qualification and risk vetoes
remain separate.

The index digest is checked for its canonical representation. Terminal
verification does not reproduce every bootstrap draw or recalibrate
the raw p-values or confidence bounds. The separate bootstrap and MDE
oracles verify the arithmetic on bounded fixtures. Existing v2 artifacts
retain their original schema and review history.

Twenty-one independently rehashed JSON mutations plus a nonfinite JSON
extension exercise schema and semantic denial. A separate synthetic
ledger copy changes a requested opportunity count, rehashes the entire
artifact and attempts terminal publication. A fail-first assertion
showed the pilot failed but still counted the corrupt row as completed.
The terminal transaction now attaches the failure to the consumed
scenario/replication and reports it as invalid, preserving the raw
artifact and attempt. A failed or interrupted programme cannot qualify.
[Artifact verifier](../../research/control_artifacts.py) ·
[Negative fixtures](../../tests/test_p1d_controls.py)

The [compute proposal](P1D_CONTROL_COMPUTE_PROPOSAL.md) documents the
updated statistical assumptions and measurement basis. The [executed
matrix](P1D_WALK_FORWARD_ROBUSTNESS_RESULTS.md) records which W10 scopes
remain partial or blocked. Official execution remains disabled.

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

At `433a71110fd70239f59a2b936fefb5eab8497ec4`, all seven synthetic
resource workloads passed twice. The optimized representative export
took 62.678 and 59.782 seconds against the unchanged 180-second limit.
The successful reruns and the earlier timeout are both retained.
[Optimized verification record](evidence/p1d_enrolled_verification.md)

Inference revision `5e5cdea` preserves the registered seed and index
schedule. The matched pilot projects to 9,318.6 seconds under the
unchanged provisional elapsed cap. The representative export and all
other synthetic resource workloads passed twice at that revision.
IR27-05 exact host enforcement and approval remain open.
[Latest execution evidence](evidence/p1d_inference_optimization.md)

The [49-scenario executed matrix](P1D_WALK_FORWARD_ROBUSTNESS_RESULTS.md)
identifies each outstanding subcase. The official programme has zero executed
replications. The [measured budget proposal](P1D_CONTROL_COMPUTE_PROPOSAL.md)
is pending owner approval. The operating-system probes establish specific local synthetic
boundaries. A deployment-bound end-to-end exercise, additional supported path
variants and deployment identities remain separate. F07 and F12 remain open
for independent acceptance and owner sign-off. W10-45 remains a downstream
P1-E dependency.

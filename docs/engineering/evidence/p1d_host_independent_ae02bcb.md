# P1-D / W10 host-independent checkpoint

Recorded 2027-01-01 UTC. Local PR #27 application
ae02bcb39ec456d3f3052fd64d02669c20d144c7, against reviewed
15ace1775c1b9025df208851253aa71868f449dd and audited main
36cc63f08977904231fa20e8ab5689dd532b64f9. The local work is for review.
Official execution remains at 0 of 5,400 with zero seeds opened.

## Independent findings and corrections

| Finding | Execution and evidence |
| --- | --- |
| Negative required quote volume passed financial coverage | At `15ace17` one AAA bar at 144,000,000 ms with quote volume −1,000 remained verified and produced all 36 financial arms. At `ae02bcb` the same retained row is incomplete; the registered study ends INSUFFICIENT with execution_coverage and produces no financial artifact. The clean control still produces 36 arms. [Registered regression](../../../tests/test_p1d_runner.py) |
| Per-interval metadata and failure examples were absent | An independent 44-slot synthetic audit showed 22 missing intervals. Coverage v3 now includes interval reason, first discovery and last verification in UTC milliseconds, exact reason totals and the first 20 interval examples per reason. The old audit bytes remain pinned; a rerun gets its own verification clock. The forced interval-limit case preserves partial counters and examples with a distinct failed audit record. [Coverage regression](../../../tests/test_p1d_coverage.py) |
| Failed diagnostic evidence exceeded a tiny acquisition budget | At `a7535f6` a one-byte quota retained 101 bytes of diagnostics. At `ae02bcb` the same quota rejects before source open. At 65,537 bytes the independent test confirms 65,436 bytes held for staging plus the 101-byte retained diagnostic while cleanup is pending; only those 101 bytes remain charged afterward. |
| Retained iteration survived grant revocation, and a checked path could be replaced | The revocation test opens a raw row stream, offset stream and cached availability stream in the same acquisition, then revokes the grant. All three deny the next logical read. Same-content replacement of a checked file is refused before consuming the opened descriptor. Physical root custody and the native same-byte symlink fixture remain separate. [Snapshot regressions](../../../tests/test_p1d_snapshots.py) |
| Launcher accepted a replacement ledger, recovery could interrupt active work, and proofless adjudication could publish screens | Physical registry and directory enrollment are pinned independently from the programme. The public interruption operation takes the worker lock and preserves the durable one-shot state. Adjudication requires the successful terminal commitment and recomputes it over all retained artifacts and detections. A proved live host and authorized reservation are checked before any attempt seed is derived. The independent portable suite passed 38 tests; its synthetic admission fixture has zero attempts. [Control tests](../../../tests/test_p1d_controls.py) |

## F07 and F12 evidence for owner review

F07 engineering now includes required candle volume admission,
non-grid and watermark checks, pending versus missing settlements,
generation boundaries and conflict/Special evidence. The registered
negative-volume fixture proves that an unsupported fold reaches neither
strategy evaluation nor financial output. The separate registered
availability oracle compared 56 earlier decision projections, retained
the original close of 103, preserved earlier audit and manifest bytes,
preserved optional missingness and blocked required-feature or
missing-visibility strategy callbacks. Different authorized acquisitions
have distinct scope commitments.

F12 engineering includes same-view PostgreSQL identity and role checks,
canonical acquisition bytes, independent manifests, parent/repair
retention, digest checks and interruption/recovery accounting. The
independent seven-family oracle used disposable PostgreSQL 18.6 with
SCRAM, two markets, two-row pages and opposite insertion orders. Each
retained 28 lines with the shared content ID
9109df5ef80a95197f1a644b201de123848041343dcdfabec682f6790694ffc3.
The manifest pins differ. Oversize, nonfinite and wrong-type rows were
refused before publication. Numeric checks covered binary64, exact source
decimal strings, nullability, signed zero and revisions.

Owner F07 and F12 sign-offs remain open. The evidence is synthetic and
disposable. Actual venue funding schedules, historical consumer
visibility and prospective qualification require separately authorized
evidence. Acquisition admission reserves up to 64 KiB for bounded failed-audit evidence within the existing quota.
The diagnostic ledger records observed intervals only on failure. Loss of the ledger or a hard process death before its commit
still limits retained evidence to the last durable checkpoint.

## Exact verification results

| Check | Result at ae02bcb |
| --- | --- |
| Standard suite | 1,250 passed, 27 PostgreSQL-only skips, 226.12 s |
| Disposable PostgreSQL 18.6 SCRAM | 1,277 passed, zero skipped, 248.74 s, Alembic d7e2b4f9a601 |
| Frozen P1-B projections | Four passed in both suites |
| Audited-main compatibility | All 20 artifacts matched pinned hashes and byte counts |
| Independent coverage and custody | 10 focused tests passed. Registered volume and visibility probes and the seven-family SCRAM oracle passed |
| Independent portable controls | 38 tests passed. Live-native check refused on Windows |
| Restricted low-integrity Windows worker | Exit zero. Direct, junction and hard-link access denied. Two CLI workers raced and one release was registered. No native symlink was available |
| Ruff, MyPy and documentation | Ruff clean. MyPy clean over 106 application/tool files and eight explicit evidence probes. Link targets and all ten Bash snippets passed |

The MyPy probe pass follows imported fixture types silently because the
test tree is outside the application's MyPy scope. Both full suites ran
from a detached candidate checkout with native
fixture permissions. The standard runner used
`python -B -m pytest -p no:cacheprovider --basetemp '<fresh>' -v -rs -o faulthandler_timeout=45`
with DAEVAI_RUN_DB_TESTS=0. The SCRAM pass set
DAEVAI_RUN_DB_TESTS=1 and DAEVAI_W10_SCRAM_TEST=1. All thread-control
variables were set to one. The unsuccessful earlier database run and
fixture startup are retained in the transcripts. The earlier database
run mixed parent and subprocess source bytes while work continued. The
two complete reruns used detached worktrees. The first restricted
invocation selected a database name refused by the fixture's disposable
scope guard. The corrected invocation used its required fixture name.

[Standard, SCRAM and independent verification transcripts](p1d_host_independent_ae02bcb_transcripts.json.gz) ·
[Registered invalid-volume oracle](p1d_independent_registered_quote_volume.py) ·
[Cross-acquisition oracle](p1d_independent_cross_acquisition_profiles.py) ·
[Seven-family PostgreSQL byte oracle](p1d_independent_all_families_postgres.py) ·
[Failure quota oracle](p1d_independent_failed_audit_quota.py)

## Chronology and financial witnesses

The [exact-rational EMA oracle](p1d_recursive_ema_fraction_oracle.py)
matched 43 zero-lag and 42 positive-lag intents against the registered
two-market fixture. The [contradiction witness](p1d_causal_conflict_rewarm.py)
adds identical canonical snapshots for reversed same-ID evidence, lawful
one-millisecond revisions, identical consumer IDs and clocks, and a
required four-bar rewarm after a missing, unknown or contradictory candle.
The expected stop is 98 and target is 113. The causal conflict fixture uses a second EMA observer.
The independent [registered callback probe](p1d_independent_candidate_ema_callbacks.py)
separately instruments the actual admitted candidate and EMA methods.
Both receive identical market, cutoff, record ID and evidence clocks
through all three folds at 0 ms and 1 ms. Each lag has 9, 10 and 10
callbacks per fold. Both omit the required-feature gap. These witnesses
cover W10-32 and W10-33 without allowing an unsupported registered fold
to reach trading.

The [fold boundary witness](p1d_fold_execution_boundary.py) retains
the same release intent across price variants. A release close above
target, next open below stop and slipped entry above target produce
no fill. The valid two-unit terminal trade closes at 103 for ending
equity of 1,006. The shared engine rejects noncontiguous bars, the research
arm rejects insufficient coverage, and a missed release is discarded.
The next fold starts at 1,000 with no fills or balance carry. The
[registered study fixture](../../../tests/test_p1d_study_fit.py) provides
distinct fitted and EMA comparisons under sealed label and execution
provenance with funding, liquidation and costs.

The [registration and amendment witness](p1d_registration_lineage.py)
verifies 19 missing-field refusals, one durable valid amendment and four
invalid lineage/reuse cases. It does not stand in for every registered
cost, support and release-stage combination.

## Engineering resource and statistical verification

All seven workloads completed twice from the exact application:

    python -B -m tools.benchmark_p1d --out '<fresh-directory>' --workloads small-snapshot joint-arm inference controls-pilot overflow stochastic-controls-pilot representative --repeats 2

| Workload | First and second elapsed seconds |
| --- | --- |
| Small snapshot | 1.907 and 1.875 |
| Joint arm | 3.062 and 3.016 |
| Inference | 2.703 and 2.672 |
| Controls pilot | 2.765 and 2.516 |
| Overflow | 1.703 and 1.687 with the expected typed refusal |
| Stochastic controls pilot | 14.859 and 15.531 |
| Representative | 185.375 and 185.281 including verification and indexing |

Representative export itself took 71.183 and 70.947 seconds under the
unchanged 180-second export gate. Both runs covered 2,273,739 rows and
retained bundles of 349,523,676 bytes. The stochastic pilots each
completed nine engineering replications, 162 financial replays, nine
inferences and three fits. The slowest internal projection was 8,257.2
seconds at 600 engineering units, and the outer projection was 9,318.6
seconds. Pilot peak RSS was 99,110,912 bytes, peak Job private commitment
72,318,976 bytes, peak registry 5,939,200 bytes, peak rollback journal
41,552 bytes and sampled scratch zero. These measurements use the
Windows engineering worker and cannot qualify the native limits.

Both pilot repetitions retain the same nine canonical artifacts. Against
9c5cf53, all nine inference objects, nine detection flags and 27
bootstrap index commitments agree. The independent oracle rechecked
the recorded detections and independently recalculated the registered
moving-block summaries for cash-base and permuted-label. The Windows
96 MiB Job witness denied a 112 MiB commit, terminated a descendant and
verified rollback after the journal monitor interrupted a transaction.
The exact 128 MiB official working-set gate remains unqualified.

The power witness planned 24 usable periods and required 84,109,363
under its deliberately underpowered synthetic inputs. It refused before
source access and recorded zero rows. A separate evidence-class case
refused use of a synthetic prior report for a nonsynthetic consumer
before either prior-report or source payload. The historical default
mode of that probe expected the original admitted outcome and failed;
the explicit current rejection mode passed.

[Raw workload matrix](p1d_host_independent_ae02bcb_resources.json) ·
[Canonical engineering pilot artifacts](p1d_host_independent_ae02bcb_pilots.json.gz) ·
[Independent bootstrap oracle](p1d_enrolled_control_oracle.py)

## Status and outstanding dependencies

The current disposition is 27 passed, 19 partial, 2 blocked and 1 downstream.
See the [49-row executed matrix](../P1D_WALK_FORWARD_ROBUSTNESS_RESULTS.md)
for each disposition and the [approved traceability](../P1D_WALK_FORWARD_ROBUSTNESS_TRACEABILITY.md)
for the precise scenarios. Other known partials include a single
restricted-provider trace at all source/accounting interruption points,
combined prospective multi-market provenance, complete amendments and
registration-stage permutations, audit support through the actual
frozen release, and native symlink and hard resource witnesses. Separate
stochastic official screens, F06 venue qualification and any real
prospective grant remain outstanding. W10-45 remains downstream in P1-E.

The [Ubuntu procedure](../P1D_UBUNTU_SUPERVISOR_SETUP.md) records the exact
CLI and safe refusal behavior, protected storage layout, qualification
commands and conditional native handoff. The live official host verifier
still fails closed. Exact logical journal and scratch enforcement,
positive supervisor admission, an end-to-end native deadline and
process-tree/resource witnesses remain open. The Windows portable tests
cannot qualify those hard limits. The current status is incomplete and
PR #27 remains within its local no-push gate.

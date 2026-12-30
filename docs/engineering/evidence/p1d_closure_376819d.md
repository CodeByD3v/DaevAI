# PR #27 final-closure candidate at 376819d

Application `376819de2b0a46c05878242b37e9683f902f7242` continues
reviewed head `2e6361ae379b790a0d9e0777daf58a4e1b3c5ac7`.
Approved main `36cc63f08977904231fa20e8ab5689dd532b64f9`.
P1-D remains open. The executed matrix records 20 passed, 26 partial,
2 blocked and 1 downstream.
[Executed 49 scenarios](../P1D_WALK_FORWARD_ROBUSTNESS_RESULTS.md) ·
[Remaining obligations and earlier closure checkpoint](p1d_closure_08007f7.md)

## Implemented changes

- `research/deployment.py`, `registry.py`, `runner.py` and `postgres.py`
  bind runtime startup to owner-enrolled policy and physical registry
  and root identifiers. The enrolled synthetic frozen CLI uses the
  preflight-checked disposable TCP provider and opens it under consumed
  authorization. SQL admits complete grid-aligned candle intervals.
- `research/runner.py`, `replay.py`, `qualification.py` and `datasets.py`
  retain exact fold eligibility on unsupported evidence and explicitly
  close verification iterators. Missing native marks and unresolved
  equal-time revisions prevent financial replay for the affected fold.
  Known underpowered freezes deny before a source call. A synthetic
  prior cannot supply a non-synthetic study's power variance.
- `research/reports.py`, `registry.py` and `runner.py` promote the entire
  checked report directory atomically and commit the release and
  development terminal event together. The scope-checked recovery
  operation retires interrupted attempts under the coordinator lock.
  Report files already committed remain immutable. A process killed
  before the release transaction commits can leave private staging or
  a complete unregistered directory. Recovery cannot release that
  directory or reopen consumed input. Private staging cleanup is open.

Shared financial, risk, feature and bootstrap implementations are
unchanged. Recovery retains rather than refunds trial and frozen
accounting. No venue or production changes were made.

## Independent and actual integration evidence

The approved W10-03 scope is satisfied by two actual exact-revision
runs. The low-integrity Windows coordinator used the bound CLI and an
ordinary disposable SCRAM role. It denied a copied registry, altered
policy pin, wrong configured database, wrong TCP endpoint, socket
URL and invalid source revision before consumption. It denied file
reads through direct, hard-link and junction paths and denied an
ungranted relation with SQLSTATE 42501. Two separately launched workers
gave one release and a `replay_worker_busy` denial. The consumed retry
was denied before opening a source. The separately run full SCRAM
suite proves misrouted connected database, role and relation identity
denial before any family cursor. The unprivileged fixture could not
create its symbolic-link variant, and real deployment is a separate
gate. [Restricted CLI](p1d_closure_376819d_restricted.json) ·
[Full exact suite](p1d_closure_376819d_pytest.json.gz)

Independent archive tests on intermediate revisions found and reproduced
the coverage, registered power, CLI provider and source-grade defects.
The retained raw witnesses show missing-mark and equal-time conflict
outcomes before and after correction. One genuine prior-calculation
fixture required 84,109,363 periods with only 24 planned. The corrected
coordinator recorded a denial with zero rows and bytes. A fully covered
synthetic prior labeled qualified development previously qualified a
non-synthetic metadata-only consumer. The exact final probe rejects it
before reading the report. The paired synthetic-only check still
produces all six estimates and remains `AVAILABLE` with 20 required
and 24 planned. The independent final revision probe confirms invalid
source revision yields precise denial with zero engine initialization,
zero consumption and zero source opens.
[Independent coverage and early power](p1d_closure_independent_cases.json) ·
[Independent positive and adverse evidence class](p1d_closure_independent_b037289.json) ·
[Exact evidence-class denial](p1d_closure_376819d_evidence_class.json) ·
[Malformed revision red](p1d-b037289-empty-source-revision-result.json) ·
[Independent exact revision retest](p1d-376819d-empty-source-revision-retest.json)

The independent numerical oracle covered return alignment, order
release at positive lag, cash and stressed funding/fee/equity
reconciliation, and cross-process replay. The retained corruption
oracle crossed all source families, verified offline behavior and
refused a Unix socket. The three-market PostgreSQL oracle retained
the original audit and the immutable repaired child in separate
transactions. The synthetic process kill oracle retained a consumed
frozen attempt with unknown counters, denied retry and preserved
the enrolled engineering pilot's consumed attempt.
[Numerical and financial results](p1d_closure_376819d_oracles.json) ·
[Immutable retention](p1d_closure_376819d_retention.json) ·
[PostgreSQL coverage](p1d_closure_376819d_coverage.json) ·
[Actual process termination](p1d_closure_376819d_faults.json)

The healthy two-market case reconciled exactly 36 registered fold,
cost and arm combinations with both markets. Both adverse runs
released no financial arm. The 4h research-backed mark-mode arm
also retained byte-identical base artifacts after optional diagnostic
aggregation and legacy publication faults. The legacy sidecar
publisher recorded `unavailable` and removed its partial optional
output. W10-28 still has additional hard-kill and cleanup coverage
to complete at the report coordinator.
[Exact market-scope witness](p1d_closure_376819d_multi_market_arms.json) ·
[Optional diagnostic probe](p1d_closure_diagnostic_probe.py) ·
[Financial artifact witness](p1d_closure_376819d_diagnostic.json)


## Regression runs

Both suites ran on Windows with CPython 3.11.9 and the pinned
repository environment. Disposable PostgreSQL was 18.6 and Alembic
was `d7e2b4f9a601`. The database fixture used TCP and SCRAM with
`DAEVAI_RUN_DB_TESTS=1` and `DAEVAI_W10_SCRAM_TEST=1`.
The standard suite set `DAEVAI_RUN_DB_TESTS=0`.
Each suite exited 0.

```powershell
python -B -m pytest -p no:cacheprovider -v -rs -o faulthandler_timeout=45
```

| Check | Executed result |
| --- | --- |
| Standard | 1,207 passed, 26 database-only skips, 182.67 s |
| Disposable PostgreSQL | 1,233 passed, zero skips, 201.40 s |
| P1-B frozen projections | All four passed in both full suites |
| Audited-main artifact commitments | All 20 matched |
| Independent archived startup and source revision | Physical binding, hard-link and source-grade guards retained under their exact tested revisions |

[Full exact logs](p1d_closure_376819d_pytest.json.gz) ·
[Interim exact suites and prior SQL failure](p1d_closure_interim_pytest.json.gz) ·
[Audited-main comparisons](p1d_closure_376819d_replay.json)

## Resource rerun

All seven approved local engineering workloads completed twice.
The two representative exports retained 2,273,739 rows and the
identical 349,421,464-byte snapshot under the unchanged 180-second
export ceiling. Export time was 72.697 and 73.270 s. The 191.422 and
191.516 s outer durations include verification and indexing.

```powershell
python -B -m tools.benchmark_p1d --out '<fresh-engineering-directory>' --workloads small-snapshot joint-arm inference controls-pilot overflow stochastic-controls-pilot representative --repeats 2
```

The separately enrolled engineering pilots ran in 15.219 and 15.453 s.
The slower result projects to 9,271.8 seconds at 600 repetitions of
the nine-scenario engineering unit. This is local engineering
evidence under the proposed 14,400-second envelope. The pilot's
maximum sampled working set was 100,069,376 bytes and Windows Job
peak private commit was 73,445,376 bytes. Maximum registry size was
5,873,664 bytes, rollback journal was 12,824 bytes and scratch was zero.

Both pilots retained the same nine canonical artifacts, totaling
2,744,516 bytes per pilot. All nine inference objects and 27 bootstrap
index commitments match the earlier reviewed checkpoint. The retained
oracle recomputed all nine decisions and two complete bootstrap cases.
Ruff, MyPy for 101 application files and nine evidence files,
documentation links and whitespace passed.
[Seven-workload raw matrix](p1d_closure_376819d_resources.json) ·
[Exact pilot summary](p1d_closure_376819d_pilots.json) ·
[Canonical artifacts](p1d_closure_376819d_pilot_artifacts.json.gz) ·
[Cross-revision comparison](p1d_closure_376819d_pilot_comparison.json) ·
[Independent Holm and bootstrap](p1d_closure_376819d_independence.json)

## Official host and owner decisions

The 128 MiB working-set limit is 134,217,728 bytes. Current samples
reached that exact value on all three final native trials. Windows'
kernel lifetime peaks were 134,225,920, 134,225,920 and 134,221,824
bytes. Exact working-set qualification failed. Hard aggregate
transient storage including journal and scratch remains unverified.
The 512 MiB private-commit, 512 MiB transient, 3 GiB registry and
14,400-second envelopes remain unchanged. Positive
official admission remains unimplemented and fail-closed.
[Exact host samples](p1d_closure_376819d_host.json) ·
[Host comparison and owner preflight](p1d_closure_08007f7.md#native-resource-gate)

For a qualified-host attempt, the owner must provide an isolated
research host and dedicated hard-quota volume with legitimate
operator permissions. Record exact aggregate resident and private
commit limits and quota refusal for SQLite registry, its rollback
journal, and scratch. If the approved metric cannot be enforced,
submit any alternative metric and bound for explicit review before
changing the contract. Official compute approval is separate and
comes after native enforcement and independent preflight.

No official seeds were opened and zero of 5,400 official
replications ran. All official screens remain pending.

| Registered scenarios | Official result |
| --- | --- |
| `random-entry`, `permuted-label`, `synthetic-null` | 0/600 each. The acceptance maximum remains 44 null rejections per scenario. |
| `cash-base`, `ema-base`, `take-all-base`, `cash-stress`, `ema-stress`, `take-all-stress` | 0/600 each. The acceptance minimum remains 454 designated detections per scenario. |

The enrolled engineering unit runs 162 engine calls, nine bootstraps
and three fits per set of nine scenarios. At the unchanged 600-fold
programme scale these are 97,200 engine calls, 5,400 inferences and
1,800 fits. Official execution still requires an approved reservation.

F07 and F12 owner sign-offs, actual protected
deployment, final independent acceptance and merge approval remain
open. W10-45 remains the separate P1-E prerequisite.

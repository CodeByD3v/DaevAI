# PR #27 implementation and execution-readiness checkpoint

Reviewed start `93c71ac9c3fef36c03e327489ee5485cf2b3e79b`.
Approved specification and fetched main
`36cc63f08977904231fa20e8ab5689dd532b64f9`.
Acquisition recovery, coverage and native engineering checkpoint
`c11f7e9a1268095a99388fb7e537b253325d4383`.
Qualification remediation checkpoint
`f4cc8c41548a19db141c80a4865e5f94acdce979`.
Keep this PR draft while the remaining engineering and official gates are
open. [Independent requirement register](../P1D_FINAL_GAP_REGISTER.md)

## Application and accepted behavior

| Module | Change |
| --- | --- |
| `research/datasets.py`, `research/registry.py` | Kernel-released per-registry publication lock, durable source checkpoints, independent preparation and publication, atomic no-clobber promotion, scoped idempotent recovery, terminal and cleanup accounting. The old published bundle layout and immutable snapshot bytes are retained. |
| `research/runner.py`, `research/qualification.py` | Owner-operated recovery entry point. Historical qualification now consumes the manifest-bound audit, rebuilds per-fold coverage at the adjudication cutoff and reconciles the requested, eligible and actual cohort for all arms. |
| `research/funding_sensitivity.py` | Optional preregistration of the native-mark-close alternative for estimated funding. Preserve booked prices, positions, quantities, schedule, rates and fees. Reconcile funding and terminal equity at fixed path and apply the existing six-comparison inference and binding materiality to the alternative. |
| `research/windows_job.py`, control registry | Qualify no execution from monitoring samples. A native fixture exercises the single-process Job restriction and Windows hard working-set flag. Direct official writes and successful terminal verification now recheck the live bound supervisor after initial reservation. |

The inference implementation, PCG64 streams, typed seed domains, schedule
and artifact format, original exact screens and historical Backtester were
preserved. Runtime pins change when source bytes change. Any official run
requires new exact-revision review and enrollment.

## Snapshot restart evidence

The independent review reproduced the earlier stranded journal states
and found four additional edge classes. The candidate has targeted fixtures
for simultaneous staging namespaces, stale zero-byte reservations held by a
different principal, cleanup quota overrun, and orphaned verifier scratch.
The current fixture also verifies same-footprint grant renewal, preserving
the original manifest and separately recording the renewed publication pin.
[Independent red and green observations](../P1D_FINAL_GAP_REGISTER.md#independent-snapshot-implementation-review) ·
[Process-termination fixtures](../../../tests/test_p1d_acquisition_recovery.py)

The candidate passed 18 recovery fixtures and the standalone append,
flush and copy-isolation oracle. The retained-input oracle denied
28 failures over seven input families plus an altered descriptor.
[Publication witness](p1d_readiness_publication.json) ·
[Retention witness](p1d_readiness_retention.json) ·
[Hard-terminated synthetic frozen and pilot witnesses](p1d_readiness_faults.json)

- The process owner holds the SQLite acquisition lock from before source
  reservation through publication. Fresh workers prove liveness by taking
  that lock. A live competitor cannot retire a publisher. Worker death
  releases the lock regardless of arbitrary PID reuse.
- The journal starts before source access. Durable checkpoints record
  known complete reads or lower bounds on interrupted reads. A crash
  with no complete evidence is never relabelled complete. File artifacts
  are sealed and registered before promotion. Readers require the
  original published manifest and an admitted scope.
- A new, demonstrably unused pre-write reservation releases its byte
  charge on retirement without touching the prior grant's path. A
  potentially populated incomplete stage remains charged until the
  original or equivalent renewed scope safely clears it. Corrupted sealed
  artifacts and namespace collisions receive terminal integrity decisions
  and remain untouched under retention rules.
- Isolated recovery copies live under the exact acquisition's managed
  private namespace. A kill during verification leaves a reclaimable
  copy, with access restricted to the original scope. The promoted
  acquisition and audit remain separate from retained scratch.
- The restart tests exercise Windows process death. Actual sudden power
  loss and Linux promotion on a selected deployment filesystem have not
  been reproduced. An unexplained empty directory left by an old writer
  can be denied and terminalized without overwriting it. Physically
  inaccessible staging that may contain bytes still requires legitimate
  owner-authorized cleanup or additional storage.

## Historical coverage and funding

The joined two-market fixture contains a later-available native mark,
generation discontinuity, schedule change and missing exact rate. The
runner's coverage gate requires actual audit and execution evidence.
The healthy market remains visible while the adverse scope cannot support
the registered full-cohort comparison. A repaired child has distinct
content, lineages and as-of evidence. The original acquisition remains
readable on its own admitted pin.
[Coverage fixture](../../../tests/test_p1d_qualification_coverage.py)

For funding-price sensitivity, the existing trade-close estimate is
reconciled to the booked settlement cash. Only that estimate is
substituted with the same bar's native mark close under a source-pinned
registered method. Exact reported prices remain as booked. All six
comparisons keep their original cost arms and seeds. The alternative
cannot clear the gate when a binding comparison misses registered
economic materiality, even when its adjusted p-value is significant.
No additional live or protected grants were used.
[Fixed-path and inference fixtures](../../../tests/test_p1d_funding_sensitivity.py)

The disposable three-market PostgreSQL witness kept the original gap
and immutable first audit, preserved UNKNOWN and INCOMPLETE evidence,
and observed a repair only in subsequent acquisitions. Reversed
insertion produced the same repaired content under a different
manifest. The first invocation hit the explicit database-name and
opt-in guard. The corrected invocation used
`DAEVAI_W10_COVERAGE_FIXTURE=1` and `daevai_p1d_coverage_probe` on
loopback. [Raw PostgreSQL coverage](p1d_readiness_postgres_coverage.json)

The low-integrity witness on 2026-12-30 runs the actual Coordinator
twice in separately enrolled synthetic environments. The first uses
the in-memory provider. The second uses a disposable loopback SCRAM
principal enrolled against the exact relation and allowed no access
to a separate excluded relation. In both cases the restricted worker
cannot write the enrolled policy or read the direct synthetic
sentinel, its hard link, or the junction path. It verifies the released
decision and manifest and denies consumed-grant retry before opening a
source. Symlink creation, full multi-market provenance permutations
and actual deployment-bound prospective access remain separate.
[Restricted synthetic evidence](p1d_readiness_restricted_synthetic.json) ·
[Restricted SCRAM evidence](p1d_readiness_restricted_postgres.json) ·
[Executable fixtures](p1d_restricted_release_fixture.py)

The synthetic coordinator remains limited to engineering and the
existing synthetic release projections. Deployment-bound restricted
worker and database integration, the complete qualification permutations,
F07 and F12 owner sign-off, market data calibration and prospective
qualification remain open. [Executed acceptance matrix](../P1D_WALK_FORWARD_ROBUSTNESS_RESULTS.md)

## Hard-host dependency

The Windows Ryzen session is unelevated. A read-only NTFS quota inspection
returned access denied. The local Docker Desktop Linux engine pipe was
absent. The base interpreter entered one real Windows Job while suspended
and a child attempt could not run its marker. The 32 MiB working-set
exercise reported a peak of 33,558,528 bytes against a request of
33,554,432 bytes, with 33,538,048 bytes resident at the observation. The
initial strict hard-ceiling assertion failed by one 4 KiB page, so this
host evidence cannot prove the exact ceiling. Prior local probes prove
specific private-commit rejection and termination. Sampled scratch and
journal safeguards cannot attest a kernel quota.
[Windows working-set API](https://learn.microsoft.com/en-us/windows/win32/api/memoryapi/nf-memoryapi-setprocessworkingsetsizeex) ·
[Windows Job limits](https://learn.microsoft.com/en-us/windows/win32/api/winnt/ns-winnt-jobobject_basic_limit_information) ·
[NTFS quota semantics](https://learn.microsoft.com/en-us/windows/desktop/fileio/disk-quota-limits)

Owner preflight can reproduce the current capabilities on an isolated
checkout. Use an explicitly selected research volume. The quota command
is a read-only diagnostic and requires an operator with legitimate
local access.

```powershell
git rev-parse HEAD
([Security.Principal.WindowsPrincipal]::new([Security.Principal.WindowsIdentity]::GetCurrent())).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
fsutil quota query '<isolated-research-volume>'
python -B -m pytest -p no:cacheprovider -q -s tests/test_p1d_limits.py tests/test_p1d_controls.py::test_exact_official_reservation_in_isolated_host_fixture
```

A qualification candidate still needs separately enforced aggregate
working-set and transient-storage ceilings, including the SQLite
rollback journal. Record the enrolled supervisor and executable digests,
effective OS limits and roles, syscall or filesystem refusal witnesses,
monotonic timeout and abrupt supervisor death, cleanup and restart, and
exact runtime and programme identities. The 128 MiB working-set, 512 MiB
Job private-commit, 512 MiB transient, 3 GiB registry and 14,400-second
envelopes remain unchanged. The current `require_official_host` remains
fail-closed. This work does not supply a positive native supervisor
admission or a storage hard-limit proof. Separate compute authorization
and independent preflight remain mandatory. Zero official seeds were
opened and zero official replications ran.

## Exact regression runs

The Windows CPython 3.11.9 standard suite on `c11f7e9` passed 1,190
with 26 opt-in PostgreSQL skips in 158.59 s. The disposable PostgreSQL
18.6 SCRAM run passed 1,216 with zero skips in 181.82 s at Alembic
`d7e2b4f9a601`. Both ran
`python -B -m pytest -p no:cacheprovider -v -rs -o faulthandler_timeout=25`.
The database run set `DAEVAI_RUN_DB_TESTS=1` and
`DAEVAI_W10_SCRAM_TEST=1` on a freshly created loopback database.
The four frozen P1-B projections passed and 20 audited-main artifact
comparisons matched.
[Standard, PostgreSQL and guarded attempt logs](p1d_readiness_pytest.json.gz) ·
[Exact replay comparisons](p1d_readiness_replay.json)

## Candidate resource measurements

All seven resource workloads completed twice on `c11f7e9`.
Representative exports took 68.616 and 69.719 s under the
unchanged 180-second export cap. Both retained 2,273,739 rows
and reproduced the prior content digest. Total supervised time
including verification and indexing was 178.344 and 180.938 s.

Two explicitly enrolled pilots completed in 14.485 and 14.500 s.
Each charged 162 engine calls, nine inferences and three fits,
and retained 2,744,516 artifact bytes. All nine canonical
artifacts matched across the workers. The slower pilot projects
to 8,700 s for 600 repetitions of the nine-scenario pilot, including
startup, SQLite and terminal verification. Peak sampled working
set was 98,136,064 bytes, Windows Job peak private commit
71,077,888 bytes, registry 5,861,376 bytes after both pilots,
journal 29,240 bytes and scratch zero bytes. These are bounded
engineering observations.

All nine inference objects and all 27 index commitments matched
the previously reviewed inference revision. Differences in other
artifact fields were confined to the pinned source/runtime and
derived identity fields. Independent postprocessing recomputed
the nine Holm decisions and two complete bootstrap witnesses.
[Resource matrix](p1d_readiness_resources.json) ·
[Pilot artifact comparison](p1d_readiness_pilots.json) ·
[Inherited inference evidence](p1d_readiness_pilot_comparison.json) ·
[Independent inference and planning](p1d_readiness_independent.json)

## Independent qualification review and remediation

Independent review at `c11f7e9` reproduced a false power gate and identified
three additional admission and ledger gaps. The original observations and
counterexample are retained. [Independent review](p1d_c11f7e9_independent_qualification_audit.md)

- Realized power applies the pinned development variance to the actual
  supported number of evaluation periods across every hypothesis and
  registered length. The 192-period case requires 377 periods and now
  returns INSUFFICIENT. Its realized MDE is approximately 0.00700528 against
  the 0.005 effect floor. The independent calculation used the unchanged
  planning formula; no power variance is fitted from evaluation data.
  Frozen preflight also binds the prospective power window and deadline
  and rejects insufficient planned usable periods.
- Completed official screens can supply a gate only for the current runtime
  and generator proofs. The runtime commitment includes the risk and shared
  sources. The stale-runtime admission fixture uses a synthetic registry
  record with spies on seed and replay access.
- Prior qualified-development returns can feed power only when their verified
  qualification artifact proves coverage of the exact fold set and
  acquisition/content pins with empty exclusions. The actual coordinator
  refuses a recorded but coverage-ineligible prior report.
- An inconsistent baseline funding ledger fails with a durable ERROR and no
  release. A support failure specific to the alternative price stays an
  unavailable sensitivity. Independent accounting fixtures exercise the
  fixed-path replacement separately from the injected coordinator fault.

The focused application suite passed all 29 tests. The restricted replay
using a freshly initialized SCRAM database repeated successfully. It
released only the approved two files and denied a consumed retry before
source open. The worker had no access to real protected inputs.
[Power regressions](../../../tests/test_p1d_power_support.py) ·
[Coordinator regressions](../../../tests/test_p1d_runner.py) ·
[Runtime and registry regressions](../../../tests/test_p1d_controls.py) ·
[Fixed-path reconciliation](../../../tests/test_p1d_funding_sensitivity.py) ·
[Independent exact-commit retest](p1d_f4cc8c4_independent_qualification_retest.md) ·
[Restricted Windows and ordinary SCRAM witness](p1d_f4cc8c4_restricted_postgres.json)

The independent reviewer ran nine focused tests from a fresh Git archive
and independently evaluated the exact sample support boundary. At 376
periods the MDE is 0.005005901475 and the gate returns INSUFFICIENT.
At 377 and 378 the MDEs are 0.004999257940 and 0.004992640786, sufficient
for the hypothetical gate with the other inputs held supported. No
actual confirmatory decision was made.

The exact `f4cc8c4` standard suite passed 1,195 tests with 26 opt-in
skips in 173.78 s. The fresh loopback SCRAM PostgreSQL 18.6 suite
passed 1,221 with zero skips in 193.34 s at Alembic `d7e2b4f9a601`.
All four frozen P1-B projections passed in both runs and all 20
audited-main artifact comparisons matched. The run retained its original
inference methods, risk code and financial engines.
[Focused, standard and PostgreSQL logs](p1d_f4cc8c4_pytest.json.gz) ·
[Exact base artifact comparisons](p1d_f4cc8c4_replay.json)

The approved real frozen release path still requires a separately
enrolled deployment authority, immutable runner and qualified candidate.
The coordinator accepts only its synthetic release identities at this
checkpoint. The joined witness validates that limited path with real
filesystem and database permissions.

## Exact resource rerun

All seven workloads completed twice on `f4cc8c4` under the existing
engineering workload limits.

```powershell
python -B -m tools.benchmark_p1d --out '<fresh-engineering-directory>' --workloads small-snapshot joint-arm inference controls-pilot overflow stochastic-controls-pilot representative --repeats 2
```

The representative exports took 68.607 and 67.478 s against the unchanged
180-second export cap. The 180.657 and 178.032 s outer durations include
artifact verification and indexing. Both exports reproduced the prior
content ID with 2,273,739 rows. The two enrolled nine-scenario pilots
took 14.562 and 14.812 s including terminal verification. Each charged
162 engine calls, nine inferences and three fits. Peak sampled working
set was 98,787,328 bytes, Windows Job private commit was 71,372,800
bytes, registry was 5,861,376 bytes, rollback journal was 29,240 bytes,
and scratch was zero. The slower nine-scenario pilot projects to
8,887.2 seconds for 600 repetitions under the provisional 14,400-second
envelope. These are engineering observations on the local workstation.

Both workers retained the same nine canonical artifacts, totaling
2,744,516 bytes each. All nine inference objects and all 27 bootstrap
index commitments match the earlier checkpoint. The independent oracle
recomputed all nine Holm decisions and two full bootstrap witnesses.
No official seeds were opened and no official replications executed.
[Resource matrix](p1d_f4cc8c4_resources.json) ·
[Pilot verification](p1d_f4cc8c4_pilots.json) ·
[Canonical artifact archive](p1d_f4cc8c4_pilot_artifacts.json.gz) ·
[Cross-revision comparison](p1d_f4cc8c4_pilot_comparison.json) ·
[Independent inference oracle results](p1d_f4cc8c4_independent.json)

Ruff passed and MyPy passed for 100 application and three benchmark
and evidence entry-point files. Link and whitespace checks passed.

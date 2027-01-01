# PR #27 enrolled P1-D verification

## Revisions and authorization

| Checkpoint | Revision |
| --- | --- |
| Approved specification | `36cc63f08977904231fa20e8ab5689dd532b64f9` |
| Independently audited starting PR head | `0f3f11f29d50e14f23e58af50f06af1a141b2d38` |
| Previously local immutable-history checkpoint | `083f9f1e457ebf60c34576f0bf16fd889cfb540f` |
| Enrolled programme and coordinator verification | `a749df896a97470878c709cc26ae54cf917a800b` |
| Snapshot performance change | `433a71110fd70239f59a2b936fefb5eab8497ec4` |

This work uses synthetic inputs, isolated local SQLite registries, and a
loopback disposable PostgreSQL 18.6 cluster with SCRAM. No production or
prospective observations were used. The only positive official-shaped
reservation is a separately identified isolated test fixture and never
derives a seed. Actual official attempts and seed consumption are zero.

The code and artifact environment is Windows build 26300, AMD64 Python
3.11.9, NumPy 2.4.6, Pydantic 2.14.1, SQLAlchemy 2.1.5 and pytest 9.1.1.
The benchmark sets BLAS, OpenMP and MKL to a single worker thread for the
supervised pilot processes. Raw reports retain runtime and source pins.

## Executed at the enrolled programme and coordinator checkpoint

| Gate | Observed result |
| --- | --- |
| Standard pytest | 1,161 passed and 26 PostgreSQL opt-in skips in 104.88 s |
| Disposable PostgreSQL pytest | 1,187 passed with zero skips in 121.45 s |
| Four frozen P1-B projections | All four passed |
| Audited-main replay | 20 artifact commitments plus schema, input, configuration and scope pin comparisons matched `d076cceb6ab38268f739bb61ca225272976d398e` |
| Ruff, MyPy and CLI smoke | Clean, MyPy checked 197 files including the independent evidence probe. The coordinator command help loaded. |
| Enrolled resource matrix | Both runs each of small snapshot, capped joint arm, inference, overflow, small controls and joined engineering pilots completed. |
| Representative snapshot runs | The first worker hit the 180-second export deadline. The second exported in 97.317 s and completed offline verification and indexing. Both attempts are retained. |

The standard run set `DAEVAI_RUN_DB_TESTS=0`. The PostgreSQL suite set
`DAEVAI_RUN_DB_TESTS=1` and `DAEVAI_W10_SCRAM_TEST=1`. The database
was initialized on a fresh loopback port using UTF-8 and SCRAM. Alembic
applied the existing chain through `d7e2b4f9a601`. No migrations were added.

```powershell
python -B -m alembic upgrade head
python -B -m pytest -p no:cacheprovider -v -rs -o faulthandler_timeout=25
python -B -m ruff check --no-cache .
python -B -m mypy --explicit-package-bases --cache-dir '<writable-cache>' .
python -B -m tools.benchmark_p1d --out '<fresh-workloads>' --workloads inference controls-pilot stochastic-controls-pilot small-snapshot joint-arm overflow --repeats 2
python -B -m tools.benchmark_p1d --out '<fresh-representative>' --workloads representative --repeats 2
python -B -m docs.engineering.evidence.p1d_ir27_integrity_probe --pilots '<fresh-workloads>' --archive '<fresh-artifacts.json.gz>'
python -B -m docs.engineering.evidence.p1d_enrolled_control_oracle '<fresh-artifacts.json.gz>'
python -B -m docs.engineering.evidence.p1d_ir27_integrity_probe --host '<fresh-native-probe>'
python -B -m docs.engineering.evidence.p1d_stat_fault_probe
```

The retained coordinator regressions reproduced a hard inference timeout
falling through to evaluation-based power. The corrected runner retains
`ERROR` for inference timeout, RSS failure and inference resource exhaustion,
and the synthetic registered-prior-report fixture independently verifies
power admission. The PostgreSQL red fixture showed the endpoint-only grant
attempting a connection. The corrected implementation denies an unbound
relation before checkout.

[Suite logs and fail-first probes](p1d_enrolled_pytest.json.gz) ·
[Audit-main replay](p1d_enrolled_replay.json) ·
[Disposable coordinator coverage and repair](p1d_enrolled_postgres_coverage.json) ·
[Raw enrolled resources](p1d_enrolled_resources.json) ·
[Retained artifacts](p1d_enrolled_pilot_artifacts.json.gz) ·
[Independent numerical and chronological oracle](p1d_enrolled_independent.json) ·
[Native host and interruption data](p1d_enrolled_native_host.json) ·
[Crash recovery](p1d_enrolled_faults.json)

The independent oracle recomputes the archived Holm decisions for every
scenario and all 4,999 draws at block lengths 4, 6 and 8 for the cash-base
and permuted-label engineering cases. Raw p-values coincide and the
largest confidence-bound discrepancy is `4.34e-19`.
The oracle checks all expanding training prefixes and the original
and corrected same-candle values remain retained. These are engineering
observations. Official false-positive and detection rates require the
separately authorized full programme.

## Open qualification

The host's exact tree working-set and hard transient storage limits are
unqualified. Host choice, an independently reviewed final
implementation and enforcement envelope, and separate owner compute
authorization precede any official seed use. The outstanding joined
acceptance cases and required F07/F12 sign-off remain in the
[executed W10 matrix](../P1D_WALK_FORWARD_ROBUSTNESS_RESULTS.md).

## Optimized snapshot verification

Application revision `433a71110fd70239f59a2b936fefb5eab8497ec4`.
The change amortizes canonical encoder setup, precomputes validators,
and simplifies coverage hashing while preserving canonical bytes and
the original export deadline. The same normalized representative
content commitment and 2,273,739 retained rows were reproduced.

| Gate | Executed result |
| --- | --- |
| Standard pytest | 1,161 passed and 26 PostgreSQL opt-in skips in 106.09 s |
| Disposable PostgreSQL 18.6 | 1,187 passed, zero skips, in 133.80 s at Alembic `d7e2b4f9a601` |
| P1-B differential and audited main | All four frozen projections and all 20 artifact comparisons matched |
| Representative exports | 62.678 s and 59.782 s using the unchanged 180-second cap |
| Representative verify / private index | 47.189 and 47.055 s / 47.646 and 49.078 s |
| Seven-workload resource matrix | Both repeats completed in each workload |
| Enrolled joined pilots | 19.125 s and 19.813 s. All nine canonical artifact pairs identical. |
| Trial lifecycle | Two fresh processes competed for the last reservation. The probe verified retry limits, cancellation, hard crash recovery, no refund, and separate fit, evaluation and control charges. |
| Retained-input authorization | All 28 missing, truncated, mutated and substituted shard cases across seven families were denied before consumption. A changed descriptor count was denied. The OS did not permit the symlink exercise. |

The trial probe initially completed its assertions but left its own
SQLite read handle open during Windows temporary-directory cleanup.
The retained probe explicitly closes the handle and exited successfully.
The paired-dependence oracle verified exact interval scaling for two
perfectly correlated synthetic markets at all three registered block
lengths. The zero-return fixture gives (p=1), and absent support
returns `insufficient_blocks`.

[Full test logs](p1d_optimized_pytest.json.gz) ·
[20 artifact comparisons](p1d_optimized_replay.json) ·
[Exact resource matrix](p1d_optimized_resources.json) ·
[Prior failed and successful export repeats](p1d_optimized_snapshot_interim.json) ·
[Prior deadline error](p1d_optimized_snapshot_interim_error.txt) ·
[Independent inference and dependence](p1d_optimized_independent.json) ·
[Exact pilot comparisons](p1d_optimized_pilot_comparison.json) ·
[Canonical pilot artifacts](p1d_optimized_pilot_artifacts.json.gz) ·
[Disposable coverage](p1d_optimized_disposable_coverage.json) ·
[Trial lifecycle](p1d_optimized_trials.json) ·
[Retention and corruption](p1d_optimized_retention.json) ·
[Native limits](p1d_optimized_native.json) ·
[Process faults](p1d_optimized_faults.json)

## Snapshot publication fault follow-up

The additional [probe](p1d_snapshot_publication_probe.py) ran against application
revision `433a71110fd70239f59a2b936fefb5eab8497ec4` using synthetic input and a
temporary owner-local SQLite registry. Run it from the repository root with
`python -B -m docs.engineering.evidence.p1d_snapshot_publication_probe`.

- Injected shard, coverage and manifest flush failures all recorded `ERROR`,
  removed incomplete staging and permitted a new acquisition. Coverage and
  manifest failures preserve the fact that source ingestion completed.
- An injected failure after the registry writes `PUBLISHED` but before its
  SQLite commit rolls that write back. The promoted bundle stays unreadable
  until restart verifies the original pin and publishes it idempotently.
  The source is opened once.
- A retained shard changed after its checked copy cannot affect the current
  verified reader. Current consumption sees 101, while a new reader rejects
  the modified retained bytes at 102 before consumption.
- A caught rename failure and a process exit immediately before rename
  leave `PREPARED`, a verified candidate under staging and an empty
  destination. The original pin remains unreadable. Recovery returns
  `snapshot_integrity` and a fresh destination returns
  `acquisition_in_progress` before source access.
- A process exit at the first shard flush leaves `STARTED` with no sealed
  reference and likewise blocks a new acquisition before source access.

Both crash fixtures were fresh subprocesses. These are fail-closed recovery
defects, so W10-12 and W10-48 remain partial and F12 remains open. A complete
recovery design must prove publisher exit before retiring unsealed staging,
and preserve no-clobber, identity and original byte verification when
reconciling the publication boundary. [Raw outcome](p1d_snapshot_publication_probe.json)

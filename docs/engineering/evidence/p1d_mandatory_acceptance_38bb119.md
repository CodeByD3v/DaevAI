# PR #27 mandatory P1-D acceptance follow-up

2026-12-31. Tested application `38bb11958c3ee505d7d993e4e021a990c39843d1`.
The reviewed starting head was `c7dc79ccc4aba7e6ba2dd0dada393e76f8b69945`
and the approved specification is on main at `36cc63f08977904231fa20e8ab5689dd532b64f9`.
The evidence commit adds documents and executable witnesses after the pinned
application. PR #27 remains in draft. Merge readiness has open engineering and host gates.
[All 49 executed dispositions](../P1D_WALK_FORWARD_ROBUSTNESS_RESULTS.md#requirement-results) ·
[Approved fixtures](../P1D_WALK_FORWARD_ROBUSTNESS_TRACEABILITY.md) ·
[Baseline audit and gaps](../P1D_FINAL_GAP_REGISTER.md)

## Work packages

| Package | Executed result | Outstanding acceptance |
| --- | --- | --- |
| A · Native host | Added an Ubuntu systemd synthetic preflight with canonical paths, exact worker UID and unit cgroup, one task, hard 128 MiB address-space limit, oversize mapping refusal and code/runtime identity output. Twelve portable tests pass in the full suites. The guide provides VM, ACL, quota, dependency and refusal commands. | No isolated Linux host is available. The live guest checks, exact resident and private committed-memory qualification, dual-storage and rollback/scratch enforcement, programme identity binding and positive official admission are still open. Windows' three native boundary trials exceeded 128 MiB by 4–8 KiB. |
| B · Registered fitting | Ran three real development fits plus three calibration calls with sealed P1-C data, separate partitions, label revisions, censoring, warmup, positive lag, required-feature abstention and pre-read fit-budget denial. All 27 non-cash arms match direct Backtester outputs. Nine cash arms retain the common grid. | Combined recursive EMA reset/rewarm, both lag settings, exact per-row adjudicated fill provenance, and pending/carry isolation require additional joined witnesses. This is an intentionally bounded registered synthetic method. |
| C · Retained coverage and authority | The repaired two-market study independently enumerates 280 candle periods, 108 due records and five lifetime spans. The damaged cohort is INSUFFICIENT with no financial artifact. A separate off-grid mark fails before manifest publication. The retained availability fixture proves 28 identical sealed snapshots under extended delivery and independent missing-feature masks. | Pending-watermark distinctions, restricted all-provider callback and lookahead traces, equal-time PostgreSQL codec combinations, physical path variants, and F07/F12 sign-off remain open. |
| D · Qualification | The common 36 arms across three folds and three costs reconcile. The independent oracle verifies fees, slippage, gross/net, R and terminal equity on 57 trades and detects 19 divergent quantity paths. An adverse variant verifies 60 trades including six capped native-mark liquidations and six maker targets. Independent fixed-path price checks cover 18 alternatives, including exact/native and estimated settlements. Removing the registered price sensitivity leaves booked artifact bytes identical and blocks the sensitivity. | The synthetic release cannot certify empirical funding/venue quality, operational power, all qualified release outcomes or deployment-bound prospective readiness. The coordinator still limits frozen releases to enrolled synthetic providers. |
| E · Report recovery | Journal attempt, physical ownership, exact manifest and workspace charges. Hard-death witnesses exercise interrupted report stages, unregistered promotion, terminal rollback and optional diagnostics. Scoped recovery reclaims owned bytes without opening inputs or refunding trial budgets. A killed diagnostic writer left 20 optional bytes and no registered release, then authorized recovery removed the workspace without input reads. | Pre-bind mkdir interruption leaves an unowned empty directory and retained charge. It fails closed. Legacy released directories predate the new size journal. Historical recovery/charging and safe reconciliation of ambiguous ownership remain open. |

[Ubuntu VM and kernel preflight](../P1D_UBUNTU_SUPERVISOR_SETUP.md) ·
[Operator recovery procedure](../P1D_RESEARCH_RUNBOOK.md) ·
[Prior exact Windows host evidence](p1d_closure_376819d_host.json)

## Independent findings and exact reruns

The original report recovery failed to reclaim private and public orphan output.
An intermediate repair still undercounted scratch: a 4 KiB report budget
could leave 34,818 uncharged workspace bytes. The exact independent witness
now retains the entire authorized logical reservation across worker death and
charges the successful control only for its verified 1,174-byte report.
Recovery refuses inaccessible, substituted and unbound directories.
Measured logical charges do not establish a native physical quota.

Independent review at `e0680b133c63bea66fda6880d48376caf69ccc16`
also revoked the grant while the promoted report was being verified.
The red run recorded one release. Exact archived verification at
`38bb119` returns `scope_denied`, records zero releases, and retains
`STARTED → EXPOSED → ERROR`. Authorized recovery removes the checked
report. A second registration sharing the same grant is denied on
verify, run-ID recovery and trial-ID recovery before any payload callback.

Independent reviewers exercised the source, coverage and liquidation
oracles at the preceding application revision. The retained oracles also
passed on the final application. The scoped recovery and revocation
oracles were independently rerun from a fresh archive of the final
application. The pre-bind
hard-death probes also confirmed the outstanding failure boundary. They
exit 94 and preserve the empty directory and its full logical reservation.

[Raw independent and historical results](p1d_mandatory_38bb119_probes.json) ·
[Joined coordinator](p1d_mandatory_cohort_probe.py) ·
[Independent costs and coverage](p1d_mandatory_cohort_independent.py) ·
[Adverse financing and fees](p1d_mandatory_liquidation_oracle.py) ·
[Availability](p1d_mandatory_availability_independent.py) ·
[Off-grid mark](p1d_mandatory_cohort_mark_grid.py) ·
[Report revocation](p1d_mandatory_publication_revocation_probe.py) ·
[Pre-bind process death](p1d_mandatory_prebind_death_probe.py)

## Regression verification

CPython 3.11.9 on Windows. The disposable cluster used PostgreSQL 18.6,
loopback TCP SCRAM and Alembic revision `d7e2b4f9a601`. No live or
production data was used.

| Check | Actual result |
| --- | --- |
| Standard | 1,227 passed, 26 database-only skips in 257.19 s |
| Disposable PostgreSQL | 1,253 passed with zero skips in 284.04 s |
| Frozen P1-B projections | All four pass in both full suites |
| Audited-main replay artifacts | All 20 committed digest and byte-count comparisons match |
| Ruff | Repository scan clean |
| MyPy | 104 application/supervisor files and 12 supplemental probe files clean |
| Independent arithmetic | Retained return-grid, power and thresholds, funding and financial path assertions pass |

`python -B -m pytest -p no:cacheprovider -v -rs -o faulthandler_timeout=45`
was used for both full suites. The standard suite set `DAEVAI_RUN_DB_TESTS=0`.
The disposable suite used `DAEVAI_RUN_DB_TESTS=1` and `DAEVAI_W10_SCRAM_TEST=1`.
[Exact tests and red/green regression logs](p1d_mandatory_38bb119_pytest.json.gz)

On separate disposable SCRAM databases, the restricted Windows
coordinator verified the enrolled reader and denied other relations, a
shadow registry, a changed scope pin, a wrong database/endpoint, a Unix
socket and a malformed source revision. The two-worker race registered
one release, and a consumed retry was denied before source access. The
same-view coverage probe retained the original gap, unknown quality and
immutable earlier manifest. Reordering the repaired input preserved its
content ID while retaining a distinct manifest. [Exact disposable results](p1d_mandatory_38bb119_probes.json)

## Resource and hosted qualification

All seven approved local engineering workloads completed twice. The
representative export retained 2,273,739 records, including 2,273,220
candles, in the same 349,421,464 bytes each time. Export took
96.949 and 95.440 s against the 180-second export cap.
Outer durations of 240.875 and 248.844 s include verification
and indexing. The overflow workload denied 2,538,948 joint-arm candles.
The registered capacity probe independently verifies 11 market/warmup/
padding scenarios with zero payload calls. The 519-market row
budget admits a coverage audit and independently rejects the
over-cap joint plan.

Two fresh pilot workers produced nine identical canonical artifacts
(2,744,516 bytes). Each completed 162 engine calls, nine inference calls
and three fits. Compared with the prior retained application, all nine
inference objects and detection flags and all 27 bootstrap index
commitments agree. The independent oracle rederived all nine detection
decisions and reran exact bootstrap calculations for two fixtures.

The two internal pilot times were 17.662 and 20.261 s.
Scaling the slower to 600 engineering units projects 12,156.6 s.
Including worker startup, the slower outer run projects 13,284.0 s
against the unchanged 14,400-second envelope. The maximum sampled RSS
was 98,324,480 bytes, native Job peak private commit was 70,905,856 bytes
and peak registry size was 5,906,432 bytes. Journal and scratch
peaks for this run were zero. These measurements describe the local
engineering pilot. The native hard limits and qualified runtime
projection remain open. [Raw resource and inference results](p1d_mandatory_38bb119_resources.json) ·
[Retained engineering artifacts](p1d_mandatory_38bb119_pilot_artifacts.json.gz) ·
[Registered capacity probe](p1d_mandatory_capacity_probe.py)

The approved official design is 600 independent replications per scenario,
three nulls and six known-edge alternatives, totaling 5,400 replications,
97,200 engine calls, 5,400 inference calls and 1,800 fits. Null acceptance
requires `X <= 44`, and alternative acceptance requires `Y >= 454`.
**Official execution is 0 of 5,400. No official seed was opened or consumed.**
The engineering pilot uses a separate seed domain. Neither local resource
measurements nor the pilot establish official operating characteristics.

Host qualification requires the provisioned guest and the live enforcement
steps in the guide. Official execution also requires an independently
qualified final preflight and separate explicit owner approval. Real
prospective access requires separate enrollment and an authorized grant.
F07/F12 sign-off, real F06 qualification and empirical/economic
qualification remain open. W10-45 stays with P1-E.

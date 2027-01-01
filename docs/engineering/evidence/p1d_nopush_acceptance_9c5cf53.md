# PR #27 local final-mandate verification

2026-12-31. Tested application `9c5cf536d32827078aa68284b1171bf18bf6d467`.
Reviewed branch baseline `8a27ce7ce48cdd85a5dda7acfba5f59e19264958`.
Approved main `36cc63f08977904231fa20e8ab5689dd532b64f9`.
The local implementation history continues from the reviewed PR head.
The local checkpoint has no remote. **The push gate is closed. Merge
readiness and independent final acceptance remain open.**

The reviewed disposition remains **23 passed, 23 partial, two blocked and
one downstream** because the final acceptance and independent review
criteria have open cases. [All 49 dispositions](../P1D_WALK_FORWARD_ROBUSTNESS_RESULTS.md#requirement-results) ·
[Unresolved checklist](../P1D_FINAL_MANDATE_LOCAL_CHECKLIST.md)

## Implementation and observed local verification

- **Report custody.** Direct release registration requires a prepared
  publication journal, exact release and registration identities, the
  enrolled root and active lease, original manifest and actual verified
  report byte counts. The release transaction rechecks authority after
  verification and before commit. Actual subprocess exits exercise
  before-directory, after-mkdir, required artifact, manifest, optional
  diagnostic, promotion, final verification, release write and cleanup
  boundaries across current fixtures and retained earlier probes.
  Unbound empty placeholders are recorded and left intact while the
  unused payload reservation is returned. An ambiguous nonempty,
  substituted or inaccessible path requires trusted reconciliation.
  Historical output is charged only through scoped, verified accounting.
  Reports remain immutable, and a preexisting unpinned record requires
  original evidence. [Local operation](../P1D_RESEARCH_RUNBOOK.md)
- **Retained evidence.** A funding due at the closed watermark without an
  exact rate stays missing. A proved future due with no settlement is
  pending. An unknown schedule remains distinct. The later acquisition
  and independently extended transport preserve the earlier causal
  projection while the exact scope and manifest pins remain distinct.
  [Availability and funding fixtures](../../../tests/test_p1d_coverage.py)
- **Disposable PostgreSQL.** Independent review reproduced four
  equal-prefix ordering faults in both insertion directions on the
  reviewed head. Canonicalization now handles tied indexed prefixes
  after scope and accounting checks. The SCRAM fixture retains both
  distinct versions and counts the duplicate across pages. It compares
  physical shard bytes and content IDs in both directions. [Disposable fixture](../../../tests/test_p1d_postgres.py)
- **Replay and fit.** The registered two-market fit and calibration
  comparison runs at zero and one millisecond decision lag. The approved
  delayed candle amendment is available at the later decision clock.
  Both runs use it in financial adjudication. The retained report commits
  separately to causal selections and adjudicated execution inputs.
  Direct shared-Backtester comparisons cover all non-cash arms at both
  timings. The 35-bar warmup oracle revealed an adapter error before the fit when
  the independent funding window started later than candle warmup. The
  corrected adapter keeps the funding observation boundary fixed. Both
  timing variants retain 36 financial arms and 36 EMA trades each. A
  BBB candle with UNKNOWN quality triggers a reset despite later
  adjudicated repair, and an independently calculated EMA/ATR path
  verifies rewarm and matching stops and targets. A separate test
  rejects earlier funding inputs while admitting a supported settlement
  at the authorized boundary. Conflict-driven rewarm, stale pending
  behavior and restricted prospective evidence remain open.
  [Recursive EMA witness](p1d_nopush_recursive_ema.py) [Joined fixture](../../../tests/test_p1d_study_fit.py)

## Regression and engineering resources

| Check | Exact candidate result |
| --- | --- |
| Standard tests | 1,238 passed, 27 PostgreSQL-only skips, 220.17 s |
| Disposable SCRAM PostgreSQL | 1,265 passed with zero skips, 245.76 s |
| Frozen P1-B projections | Four passed in each full suite |
| Audited-main artifacts | All 20 hashes and byte counts matched |
| Independent arithmetic | Exact-rational EMA/ATR, funding, return-grid, power and numerical probes passed |
| Ruff and MyPy | Clean. MyPy checked 104 application files plus four supplemental probe files |
| Same-view coverage and restricted CLI | Both passed against separate disposable loopback databases. The worker race registered one release and refused consumed retry before source access. |

Both suites ran under CPython 3.11.9 with Windows native fixture access.
PostgreSQL was 18.6, Alembic `d7e2b4f9a601`, and SCRAM was required on
loopback. The exact suite command was
`python -B -m pytest -p no:cacheprovider --basetemp '<fresh-test-directory>' -v -rs -o faulthandler_timeout=45`.
Standard set `DAEVAI_RUN_DB_TESTS=0`. PostgreSQL set
`DAEVAI_RUN_DB_TESTS=1` and `DAEVAI_W10_SCRAM_TEST=1`.
The previous sandboxed runs each reported a WinError 5 when creating
a synthetic hard link. The native reruns retained the test and passed.
[Full final and historical test logs](p1d_nopush_9c5cf53_pytest.json.gz) ·
[Raw negative and positive witnesses](p1d_nopush_9c5cf53_witnesses.json)

From a fresh archive, the independent rational oracle verified 43 zero-lag
and 42 positive-lag intents, with 196 matched decision rows per fold and
timing. BBB's first signal after the UNKNOWN gap followed 33 valid
observations. The funding regression verifies that older settlements
stay outside the decision stream. Index construction remains over the
separately authorized retained snapshot. [Exact-rational oracle](p1d_recursive_ema_fraction_oracle.py) ·
[Scoped denial witness](p1d_nopush_scope_denials.py)

The independent ABBA timing comparison matched fresh archives of
`376819de2b0a46c05878242b37e9683f902f7242` and
`38bb11958c3ee505d7d993e4e021a990c39843d1` on the same host and
separate fresh pilot ledgers. The large historical timing increase did
not reproduce. The older 9,271.8-second number measured the outer
boundary and its corresponding internal time was 8,232.6 seconds.
Median differences in the matched comparison were +1.45% internally
and +1.88% externally. All nine inference objects and all 27 index
commitments matched. [Matched raw evidence](p1d_nopush_matched_performance.json) ·
[Executable pairing](p1d_final_performance_review.py)

All seven engineering workloads completed twice. The two representative
exports took 71.571 and 71.494 seconds against the 180-second export cap.
Their 181.203 and 181.359 second outer durations include verification and
indexing. Each retained 2,273,739 rows and the same 349,421,464-byte bundle.

The slower internal pilot projects to 8,244.6 seconds and the slower
outer worker projects to 9,159.6 seconds at 600 engineering units.
The approved runtime envelope is 14,400 seconds. Maximum measured pilot
RSS was 98,508,800 bytes, Job peak private commitment 71,168,000 bytes,
registry 5,922,816 bytes, rollback journal 8,720 bytes and scratch
0 bytes. These local measurements do not qualify a native host.
Each pilot ran 162 engine calls, nine inferences and three fits. Both retained
nine byte-identical artifacts. The independent numerical oracle checked all
nine detections and recomputed exact bootstrap summaries on two fixtures.
All nine inference objects, nine detection flags and 27 bootstrap index
commitments matched the prior application. [Raw exact matrix and arithmetic](p1d_nopush_9c5cf53_resources.json) ·
[Pilot artifacts](p1d_nopush_9c5cf53_pilot_artifacts.json.gz)

## Official and independent gates

The staged Ubuntu supervisor provides a synthetic feasibility check.
A live isolated guest, native resident and committed-memory enforcement,
storage and rollback/scratch quota evidence, process-tree supervision,
qualified exact-runtime execution and positive official admission remain
outstanding. Previous Windows exact 128 MiB working-set trials remain
failed. [Required Ubuntu setup](../P1D_UBUNTU_SUPERVISOR_SETUP.md)

Official work is **0 of 5,400**. All nine screens remain unevaluated and
zero official seeds were consumed. Before scheduling any official work,
finish prerequisite engineering, verify the exact native host and
workload, complete independent preflight and obtain explicit owner
compute authorization. F07/F12 owner sign-off, scoped integration
verification, deployment-bound prospective qualification and final
independent acceptance remain open. Creating a native same-byte
symbolic-link fixture failed with Windows error 1314. The owner can
provide a symlink-capable isolated test environment for that variant. W10-45 remains assigned to P1-E.


## Final push gate

| Requirement | Disposition |
| --- | --- |
| 48 applicable passes, zero partial, zero blocked | Open. Reviewed status remains 23 passed, 23 partial and two blocked |
| W10-45 downstream | Retained |
| Qualified native host, positive admission and enforceable aggregate limits | Open |
| 5,400 official replications and nine passing screens | Open. Zero official seeds and replications |
| F07/F12 engineering sign-offs | Open |
| Complete standard, disposable SCRAM, static and local matrix checks | Verified at the pinned local application revision |
| Scope, replay, qualification, recovery and artifact final independent review | Open. Targeted independent evidence is retained |
| Specification, traceability and final application/evidence pins | Local records retained. Acceptance remains open |
| Merge readiness and final coordinated push | Withheld |

The required infrastructure action is to provision the isolated Ubuntu
guest from the setup guide and provide administrator access inside that
guest for the dedicated quota volume, resource supervisor and native
test procedures. The remaining independent engineering review and
F07/F12 owner sign-offs are separate gates. Owner compute authorization
is required only after the native and final preflight prerequisites pass.

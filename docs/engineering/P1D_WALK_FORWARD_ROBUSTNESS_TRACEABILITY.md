# P1-D / W10 — Proposed requirement-to-test traceability

**2026-12-26 · Independent review draft**

This page preserves the specification-era plan. The dated [implementation results](P1D_WALK_FORWARD_ROBUSTNESS_RESULTS.md)
record the executed evidence, partial cases and open work.
The [final PR #27 follow-up](P1D_IR27_FINAL_REMEDIATION.md) maps new source and
control fixtures to the original scenario IDs.
IR27-08 maps to W10-17, W10-25 and W10-41. IR27-09 maps to W10-09,
W10-18, W10-22 and W10-25. Revised IR27-05 supervision, failure and
acceptance are recorded under W10-28 through W10-31 and W10-39 through
W10-40 in the [executed matrix](P1D_WALK_FORWARD_ROBUSTNESS_RESULTS.md).
The December 28 follow-up maps IR27-10 to W10-13 and W10-16 through
W10-18, IR27-11 to W10-14–15 and W10-39–40, and IR27-12 to W10-25,
W10-29 and W10-39–41. Native resource and interruption checks extend
W10-29–31 and W10-48. The executed matrix preserves each outstanding
subcase and approval dependency.
The optimized checkpoint retains fresh-process trial accounting for
W10-15, the paired-market dependence and support oracle for W10-22,
all-family retained corruption evidence for W10-06 and W10-12, and
the measured W10-29–31 resource reruns. The approved assertions below
retain their original wording.

The inference follow-up maps exact draw scheduling and centered
reduction to W10-22/23, bounded batching and cancellation to W10-29,
and the matched pilots and full regression matrix to W10-30/31.
The official schedule and statistical approval gates retain their
original acceptance thresholds. [Executed inference evidence](evidence/p1d_inference_optimization.md)

**PLANNED — NOT EXECUTED** applies to every W10 scenario and subcase below. No W10
application code, strategy run, dataset extraction or
protected-data access was executed for this specification. Numeric examples are synthetic
fixture expectations. Final acceptance must record the actual test/probe path, exact revisions,
result, setup, seeds, raw artifacts and any blocker for each row. An unresolved empirical or
operational requirement remains open even when its synthetic fixture passes.
[Proposed specification](P1D_WALK_FORWARD_ROBUSTNESS_SPECIFICATION.md)

## Independent-review findings

| Finding and original gap | Revised contract and sections | Acceptance and independent oracle | Failure, dependencies and owner decision |
| --- | --- | --- | --- |
| R01 · Raw engine callbacks could expose repaired OHLC to strategy state. | §3 and §7 seal raw decision data with the P1-C snapshot, and reserve execution prices for the financial engine and release checks. Define lag, warmup, first-fold timing and version eligibility. | W10-09, 18–20, 32–36. Hand-derived EMA/ATR, cutoff ledger and immutable intent digest, plus direct Backtester financial parity. | Unavailable/contradictory decision data abstains or makes the fold insufficient. Reject out-of-scope evidence. Requires the narrow P1-C selection observer and unchanged Backtester adapter under D4/D7. |
| R02 · Literal empirical thresholds frequently blocked acceptable pipelines at their true design boundaries. | §§9–12 and proposed protocol 12 §5A amendment. Preregister exact count thresholds and distinct producer/consumer error bounds. | W10-25, 30, 37–40. Exact rational binomial sums and independent tail inversion. | Failed or incomplete control blocks confirmation. Diagnosis of systematic failure is separate. D5/D7 require explicit policy, risk bands, 600 count gates and whole-programme compute approval. |
| R03 · Inferential detection was pooled with full economic qualification. | §§8–10 separate designated statistical rejection, economic effect and joint qualification, retaining status rules. | W10-24–27 and 41–43. Normal-quantile oracle, parametric margin arithmetic, hand-built outcomes for all gates. | Unsupported comparison or subdetectable effect yields insufficiency. Existing adverse-evidence or risk-veto fail paths stay intact. D5/D6 freeze alternatives, materiality, costs and policy. |
| R04 · Storage scale exceeded joint replay capacity without a formal P1-E handoff. | §11 and plan 11 track full-universe capacity as an open dependency. Existing hard limits stand. | W10-29–30 and 44–45. Independent grid counts and future joint accounting/scale benchmarks. | Over-cap plans reject pre-read. Full-universe P1-E stays blocked pending benchmarked capacity, parity and separate approval under D7. |
| R05 · Identical bytes could make acquisition and publication identity ambiguous. | §§3, 5 and 10 bind content ID, unique acquisition ID and exact manifest hash. Store one independent bundle per acquisition and preserve all audit lineage. | W10-06–07, 10–13, 28 and 46–49. Canonical per-artifact byte oracle and independent filesystem/registry event chronology. | Integrity/collision errors refuse publication or replay and preserve records. Cross-acquisition reuse needs its own grant. D1–D3 govern retention, quota, publication and authorization. |

All revisions above are proposed. The prior W10 IDs remain active. Numerical documentation
checks independently validate the fixture arithmetic without executing these acceptance tests.
[Arithmetic evidence](evidence/p1d_specification_remediation_math.md)

## Access, coverage and retained inputs

| ID and source | Proposed committed executable evidence | Acceptance assertion |
| --- | --- | --- |
| W10-01 · 12 §5A/9 · D3 | `tests/test_p1d_access.py::test_denial_precedes_every_payload_read` | Spy on DB/factory, SQL, iterator initialization/next, file open/stat or inventory scan, hashing, feature and strategy callbacks. Missing/expired grant, requester/audience substitution, revoked policy, stage, source/network/market/family scope, or protected overlap are denied before any protected path. Even `plan` and `verify` cannot peek. |
| W10-02 · C03, 12 §5A · D3 | `test_padded_bounds_guard_complete_intervals_and_versions` | In 4h, grant ends 06:00 and protection starts 06:00. Candle 04:00–08:00 never appears in a query predicate, prefetch or physical shard. Admit 00:00–04:00 if the open, close, visibility and watermark qualify. Test exact boundary, overflow, lagger, warmup from a denied range, funding padding and a post-cutoff repair. Inspect actual SQL predicates and a poison-iterator spy. |
| W10-03 · P1-A identity, 13 F12 · D2/D3 | [Restricted CLI witness](evidence/p1d_closure_376819d_restricted.json) and `test_repair_between_family_queries_is_one_read_only_view` · disposable PostgreSQL | Reject configured/connected database mismatch, TCP endpoint mismatch/Unix socket, altered independently pinned scope and forged/shadow registry before family reads. Confirm approved TCP path uses the enrolled reader. |
| W10-04 · 12 §§5/5A · D3 | `test_prospective_only_via_single_consumed_freeze` | Attempt read through development exporter, loader and worker with a synthetic protected sentinel. Deny all. Independently pinned freeze starts at an unseen eligible boundary; its single enrolled evaluation authorizes exactly its registered families, padded ranges, and outputs. Concurrent attempts have exactly one winner. Check distinct prospective feature provenance and unchanged bytes for every current v1 class. |
| W10-05 · 12 §5A · D3 | `test_access_journal_fail_closed_and_recovers` | Fail ledger durability before read. Crash before and during synthetic protected use and verify consumption, honest partial/unknown row counts and no frozen retry. Record redacted deny/use/cancel attempts, revocation and contamination. Simulate a bypass report, revoke the freeze, and require a fresh interval approval. |
| W10-06 · 12 §9, 13 F12 · D2/D3 | `test_physical_shard_authorization_and_substitution` | Deny a protected shared shard before hashing it. Spoof the descriptor, file path, symlink/reparse point, coverage pin, digest and authorized handle while preserving bytes in other families. Ensure no unverified rows reach callbacks and no direct database fallback. |
| W10-07 · 13 F07 · D1 | `tests/test_p1d_coverage.py::test_old_gap_after_restart_and_partial_repair` · disposable PostgreSQL | At a 4h grid, retain a gap older than 48h. Recompute after restart from retained bytes. A repair of one bar narrows only that part in a child audit. Check explicit UNKNOWN/INCOMPLETE after repair, unknown lifetime bounds, duplicate notice and no mutation of the old report. |
| W10-08 · 02 §9, 13 F07/F06 · D1/D6 | [Joined cohort](evidence/p1d_mandatory_cohort_probe.py) and [independent inventory](evidence/p1d_mandatory_cohort_independent.py) | Match independently enumerated opens, close/watermark, known listing/delivery, mark misalignment, native price proof, regular schedule events and a conflict/Special. Verify pending/unknown funding and estimated price counts independently. Agree with requested, excluded and actual replay universe; current metadata alone cannot infer an earlier eligible set. |
| W10-09 · C01/C02/C03, 12 §9 · D1/D2 | [Retained availability oracle](evidence/p1d_mandatory_availability_independent.py) | Snapshot of repaired latest-row data retains quality and missing visibility separately. Required feature abstains; optional same-market missingness leaves healthy candle features intact. Later transport watermark or later append leaves sealed earlier qualified inputs and snapshots unchanged. Retain actual observation/receipt/revision proof when supplied. |
| W10-10 · 13 F12, 12 §9 · D2 | `tests/test_p1d_snapshots.py::test_repair_between_family_queries_is_one_view` · disposable PostgreSQL | Synchronize writer to commit after first family query; retain coherent old inputs/metadata in one extraction, new inputs in next, and a different hash. Verify `READ ONLY` rejects a write and closed transaction/temp cleanup on progress failure. Pin DB/schema and raw counts. |
| W10-11 · F12 · D2 | `test_canonical_snapshot_codec_against_independent_rows` | Exact byte golden for two synthetic market IDs and nullable fields, signed zero, source decimal and binary64 round-trip. Reversed incoming order with equal times yields canonical byte order for the same valid DB view. Exact copies deduplicate, legitimate revision and contradictory bytes remain, and invalid/duplicate/oversize/nonfinite records fail. |
| W10-12 · F12 · D2/D3 | `test_corruption_missing_bytes_and_publish_faults` | Remove, truncate or mutate each required family, change descriptor counts, point an availability index outside its lease, and tamper after hash. Reject before invoking downstream callbacks. Fault at source, flush, append, and manifest/rename boundaries. A partial cannot appear as a valid retained dataset or overwrite an approved ID. No secrets in files. |
| W10-13 · F12 · D2/D7 | `test_deterministic_rerun_from_retained_scope_without_db` | Poison every database/fallback path during replay; rerun under a second process/hash seed with pinned code/runtime/data. Compare semantic report bytes, ordered memberships, seed/provenance hashes, P1-C bytes and normalized commitments. Exact manifest pin matches for one acquired bundle; across equal-content acquisitions compare the semantic projection while requiring distinct immutable manifest digests. Each relevant trade/mark/rate/lifetime/quality/availability mutation changes its appropriate commitment. |

The [local checkpoint](evidence/p1d_host_independent_ae02bcb.md) connects W10-06 and W10-49 to
descriptor and physical ledger checks, W10-08 to invalid-volume admission
and retained coverage diagnostics, and W10-09/W10-11 to the independent
cross-acquisition and seven-family SCRAM oracles.

## Registration, chronology and financial parity

| ID and source | Proposed committed executable evidence | Acceptance assertion |
| --- | --- | --- |
| W10-14 · 12 §3 · D3/D5 | `tests/test_p1d_registry.py::test_registration_immutable_and_canonical` | Missing endpoint/risk, family, power, cost, ownership, seeds, budget/freeze or cutoff fields fail at the appropriate stage. Register and amend with lineage. Reuse the ID with altered bytes and reject. Distinguish exploratory, engineering and frozen confirmation. |
| W10-15 · 12 §§3/7 · D5 | `test_all_trials_and_failures_count_under_concurrency` | Two processes compete for the remaining budget. Maintain exact candidate/fit/eval, seed-selection, control and retry accounting for manual variants, pre-result infrastructure failure, exposed error, cancellation and crash. Reopen registry without dropping ledger entries or refunding exposed attempts. |
| W10-16 · 02 §6, 12 §4 · D4 | `tests/test_p1d_folds.py::test_three_ordered_disjoint_validation_folds` | Independent set oracle verifies expanding/rolling fold membership. Reject fewer than three folds, validation overlap, phase reversal, wrong grid, holdout contamination and duplicate validation returns. All decisions at a timestamp co-partition. |
| W10-17 · 02 §6, 12 §4 · D4 | [Registered causal fit and calibration](../../tests/test_p1d_study_fit.py) and tests/test_p1d_folds.py | Use the half-open fixture below. Exercise holding overlap, delayed label, exact cutoffs, ambiguous stop/target, timeout convention, terminal/unknown tail, and post-validation embargo when a prior fold joins later training. Fit/calibrate hooks receive no future/split-excluded tuple. |
| W10-18 · P1-C C02, 12 §4 · D4 | [Registered fitted study](../../tests/test_p1d_study_fit.py) and tests/test_p1d_replay.py | Verify zero and positive lag fixture below, mutable state reset, no warmup fit/fill, throwing future inputs never reach hooks, optional null tolerated and required missing feature abstains independently across markets. Tie-break at the same UTC cohort. |
| W10-19 · 02 §6, 12 §§4/5 · D4/D6 | [Direct-engine comparison](../../tests/test_p1d_study_fit.py) and tests/test_p1d_replay.py | Hand/engine comparisons for open→stop/target, strict funding, mark liquidation, terminal costs, dropped pending, carry-free folds and valid zero fills. Verify common capital/risk/cap/qualified dataset and identical canonical input with EMA, deterministic take-all and cash controls. |
| W10-20 · P0–P1-C · D7 | `test_legacy_cli_zero_mark_reads_and_unchanged_artifacts` and retained prior suites | Trade compatibility does zero mark SQL/file reads. Compare pre-change artifacts/manifest v3 and diagnostic v1, four frozen P1-B projections and 20 audited-main artifact pairs. Execute full P1-C A01–A16/C01–C05 and R01–R05 with all R03 subcases. Verify existing paper/EMA interfaces and default CLI behavior. |
| W10-21 · 02 §6, 12 §4 · D4/D5 | `test_paired_return_grid_and_cash` | Use equity fixture below. Match pair-wise returns including cash and terminal fee. Reject missing, duplicated or misaligned dates and nonpositive denominators without dropping rows. Distinguish flat valid series from unsupported series and undefined Sharpe. |

The local final-mandate witnesses include the refreshed retained-history
and source-order tests, the joined study at both timing settings, and
the interruption and legacy-accounting cases. The [open checklist](P1D_FINAL_MANDATE_LOCAL_CHECKLIST.md)
maps the evidence gaps to each acceptance condition.

## Robustness, reporting and resources

| ID and source | Proposed committed executable evidence | Acceptance assertion |
| --- | --- | --- |
| W10-22 · 02 §6, 12 §4 · D5 | `tests/test_p1d_robustness.py::test_block_sampler_against_exhaustive_oracle` | Verify toy enumeration below, residual partial-block expectation, paired indices across columns, no fold gap/wrap, segment weighting and exact reproducibility. Test correlated symbol fixtures and support/degenerate cases, zero observed support and serial dependence against a simple independent oracle. |
| W10-23 · 12 §4 · D5 | `test_familywise_adjustment_and_bound_availability` | Verify Holm fixture, tied p-values stable IDs, out-of-range adjusted quantiles, incomplete family, conservative LCBs at `alpha/m`, and mandatory block-length sensitivity veto. No selective omission or newly chosen claim after outcomes. |
| W10-24 · 12 §5A · D5 | `test_development_only_power_and_fixed_deadline` | Verify power fixture below and independently enumerate aligned dates. Positive dependence reduces effective n. Check constant series, imprecise support, nonstationarity veto, underpowered deadline, and sensitivity sample floor. Poison every protected callback; no availability or power data from holdout. |
| W10-25 · 12 §5A · D5 | `tests/test_p1d_controls.py::test_placebos_and_known_edge_through_pipeline` | Retain generator source and seeds. Assert feasible random intent frequency and matched sizing/cost, intact whole-cohort label blocks, fixed tails and masks, and no-edge and injected truth via an independent oracle. Count family null rejections and designated known-edge rejections after Holm. Retain every replicate and exact bounds. Threshold failure or any invalid/missing replication blocks confirmation. |
| W10-26 · P1-A/F06, 02 §6, 12 §5 · D6 | [Joined funding/cost matrix](evidence/p1d_mandatory_cohort_independent.py), [native mark and maker variant](evidence/p1d_mandatory_liquidation_oracle.py) and tests/test_p1d_funding_sensitivity.py | Exercise the fixed-quantity fixture below plus a divergent sizing/capacity path. Bind baseline/1.5× costs to separate Backtester results. Preserve exact funding rate/schedule, estimate support, price sensitivity status and unchanged primary liquidation fee. Reconcile gross, fees, funding, net and terminal portfolio equity, with slippage charged once. |
| W10-27 · 12 §§5/7 · D5/D6 | `tests/test_p1d_reports.py::test_results_and_qualification_orthogonal` | Independently trigger REJECTED, ERROR, missing evidence, low power, under-MDE, disabled controls, sensitivity exclusion, insufficient data, recorded development, registered risk fail and synthetic frozen pass/fail. No success from one significant arm, non-confirmatory source or altered freeze. |
| W10-28 · 12 §§7/9, F12 · D2/D7 | [Publication tests](../../tests/test_p1d_reports.py) and [coordinator hard-death cases](../../tests/test_p1d_runner.py) | Fresh directories, no overwrite, manifest last, correct file hashes, monotone trial lifecycle, redacted auth/data and no partial declared complete. Nondeterministic metadata excluded only from the pinned canonical projection. Simulate required report failure and optional P1-B diagnostic failure without changing booked results. |
| W10-29 · 13 F07/F12 · D1/D2/D7 | `tests/test_p1d_limits.py::test_bounded_reads_and_malformed_input` · disposable PostgreSQL | Verify consecutive boundary, one connection, timeouts, row/shard/line/index/cap limits, total exported/audited intervals, bounded reasons, iterator overrun, preflight plan caps, RSS/wall abort and cleanup of state/journal/artifacts. Concurrent repair and priorities remain independent of collector. |
| W10-30 · Spec §11 · D7 | Retained `tools/benchmark_p1d.py` and raw records | Execute synthetic 519×2,190 scope export/coverage/offline verification, 249,660-row arm, 3-fold/4,999-draw/six-test inference and separately approved small 600-per-scenario control workload. Preflight all nine scenarios, 5,400 replicates and their aggregate costs, and measure peak RSS, elapsed, disk, row counts, connection and component time. Test cold/warm, fixed seed, bound edges and interrupted runs. Keep all attempts. Any necessary threshold revision returns to owner. |
| W10-31 · Spec §12 · D7 | Recorded full regression, Ruff, MyPy, docs/link/whitespace and comparison transcripts | Use a fresh tested commit and disposable PostgreSQL. Report tested revisions, standard vs DB counts/skip reasons and frozen comparisons, re-run impacted resource gates, and verify no changes to production interfaces, schema, dependency set or 1h EMA. |

## R01–R05 remediation scenarios

| ID and finding | Proposed fixture / independent oracle | Acceptance assertion |
| --- | --- | --- |
| W10-32 · R01 | Two cutoff ledgers and a frozen decision digest | Original closes 100 at `C`. Correction to 120 with valid supersession available `C+1ms`. Lag zero seals 100, later append leaves original and ongoing recursive state intact. Separately preregistered lag 1 ms can select 120 at equality. A correction to a newer current candle can enter its own later valid seal. Same ID conflicting bytes reject consistently under reversed arrivals. |
| W10-33 · R01 | Hand-derived EMA/ATR reference, warmup and gap sequences | For `fast=2, slow=3, atr_period=2`, the first three proved bars are flat 100, followed by `O=100,H=105,L=99,C=104`. EMA fast/slow = 102⅔/102, ATR = 3, and LONG stop/target = 98/113 at the fourth seal, the first eligible after four observations. A delayed repair of the first bar to 120 leaves these values unchanged. With a missing/UNKNOWN/unproved or unresolved conflict in warmup, assert reset and required rewarm, no raw close fallback. Confirm candidate and EMA receive the identical selected bar IDs and cutoffs for their common input. |
| W10-34 · R01 | Direct engine queue/entry checks with early close 100 and fixed intent, compare intent bytes across later outcome variants | Use LONG stop/target 95/110 and valid expiry. Later financial release close 100 can queue; close 120 fails the unchanged release-side target check. Initial intent and decision-side checks match. A subsequent open below stop or slipped fill above target fails using the original prices. A qualified repair may change outcome accounting by `A`. Unqualified adjudication evidence, after-`A` version and out-of-lease clocks cannot qualify. |
| W10-35 · R01 | Explicit cutoff/release/first-fill clock ledger | At validation start `V0` zero-lag decision is warmup only, even though legacy callback fires. The first executable zero-lag intent comes at `V0+W`. A proved positive-lag decision from the candle closing at `V0` can release at `V0+W`, never `V0`. Inject poison OHLC/features from the release bar, vary outcome history and assert no regenerated decision, mutated sealed intent, duplicate queue or executable `V1` release. |
| W10-36 · R01 | Two markets and exact provenance digests, separate poisoned execution callback | Detect attempts to read the execution bar, fills or latest metadata from the strategy worker. Compare cohort order under input permutations. Unchanged eligible decisions survive unrelated outcome changes; bad outcome coverage may block comparison without selecting a different causal universe. Document failure classification before any unauthorized or unverified callback. |
| W10-37 · R02 | Exact integer `comb` sums and exact-tail bisection on rational fixtures | Reproduce old 400-count screening probabilities, incompatible 400 null cutoffs and all 600-count operating examples. Independently verify chosen inequalities at good/bad rates and exact boundary counts 44/45 and 453/454. Compute inverse-tail endpoints at 44/600 and 454/600 plus 0/10 and 10/10 boundaries. |
| W10-38 · R02 | Fixed-count calibrated, miscalibrated, indifference and underpowered ledgers | In a complete null count family rejections even if risk/threshold gates would suppress a positive economic claim. Under alternatives count only designated rejection. Validate both marginal and programme error bounds. Distinguish blocked screen, acceptable realized count and exact-bound evidence of systematic miscalibration. |
| W10-39 · R02 | Fixed original seed manifest with missing, invalid, interrupted and duplicate IDs | Preserve scheduled and attempted counts plus every seed/reason. Reject a changed seed list or count after results. No substitution for failed replication, and no result publication as a passing control after omission or opportunistic continuation. |
| W10-40 · R02 | Programme preflight and protocol-state oracle | With proposed but unapproved §5A policy require the operative rule, no prospective use of alternate thresholds. After synthetic approval simulation enforce exactly 600 × 9 plus declared fold-arm limits. Count 97,200 engine calls for the three-fold illustration with three non-cash arms and two costs. Reject a budget that cannot cover the frozen plan. |
| W10-41 · R03 | Normal-quantile and empirical bootstrap inference oracles | Verify zero, .004, MDE .004853401550, threshold .005 and above-threshold .007 planning cases in §8. The designated null can be rejected below materiality and at MDE. Verify per-comparison support, and that one comparison at 80% does not confer 80% joint power. |
| W10-42 · R03 | Independent fixed six-column economic gate table | Test observed threshold just below, equal and above with all other gates satisfied, positive significance but below materiality, one missing mandatory comparison, base supported with inconclusive stressed evidence, adequately supported adverse stress, and risk veto with positive returns. Exercise INSUFFICIENT versus FAIL on exact existing evidence rules. |
| W10-43 · R03 | Independently constructed full-gate alternative and status projection | Verify the .008590969700 margin and union bound under the declared toy Gaussian assumptions, then exercise a deterministic supported strong synthetic all-arm pass with fixed costs/risk. Check no economic PASS for a RECORDED development run, REJECTED invalid requests, ERROR integrity, insufficient joint support and separate inferential known-edge tallies. |
| W10-44 · R04 | [Registered capacity probe](evidence/p1d_mandatory_capacity_probe.py) and representative export matrix | Distinguish snapshot capacity from audit intervals, one replay arm and whole programme. Check 2,273,220/2,538,948 full-scope rows and maxima of 57/51 markets and 240 periods. Permit an authorized broad coverage audit, deny the over-cap joint plan before payload reads even when storage capacity passes. Warmup and execution/funding padding can independently exhaust limits. |
| W10-45 · R04 | Future P1-E dependency benchmark and small direct engine parity oracles | The dependency remains open at W10 completion. Require a separate future qualification record at target full scope and actual padded windows across folds/arms, with shared cash/exposure/caps, cross-market priority, strict funding/fees/mark and aligned deterministic returns. A liquid subset, smaller folds, or a symbol-batched result cannot clear the gate. |
| W10-46 · R05 | Exact canonical hash plus publication identity ledger | Same records twice under distinct extraction times/grants with same authorized source/scope give one content ID, two acquisition IDs and two exact manifest digests and physical bundles. Initial and repeated coverage audits have independent audit IDs. Changes to audit UTC do not alter normalized content. |
| W10-47 · R05 | Independent byte digest and disposable PostgreSQL repair | Change one valid normalized byte or commit a repair. New content and acquired manifest differ, parent triple and original audit remain immutable. Corrupt a stored shard under an unchanged approved manifest and assert integrity failure. |
| W10-48 · R05 | Filesystem and registry crash/concurrency oracle | Two publishers for one acquisition admit one winner without overwrite. Competing grants can publish equal content only in independent bundles. Exact repeat completion is idempotent after valid auth/integrity. A different committed manifest or corrupt file fails. Fault before manifest-last, after promotion and before journal commit. Recover only authorized and verified development publication or allocate a new ID for extraction. Protected restart logs incomplete from allowed metadata only. |
| W10-49 · R05 | Auth spy at registry, manifest and shard reads | An authorized acquisition matching protected content cannot be used to resolve or inspect the protected acquisition. Test matching hashes, parent IDs, audit IDs and direct path injection. Deny before any unauthorized artifact read, checksum, link or lookup discloses protected information. Charge independent bundles to quota. |

## Numerical and interval fixtures

`W = 14,400,000 ms`. Set the test epoch to a UTC 4h grid boundary. The following fixture
identities and expected values are planning assertions. Validate arithmetic separately from
the implementation, with exact fractions for the toy tests and absolute tolerance `1e-12`
for the listed normal-quantile, return and cash projections.

| Fixture | Inputs and expected result |
| --- | --- |
| F07 repair | Expected opens `{0,W,2W,3W}`. In v1, 0 and 3W are proved COMPLETE, W is missing and 2W is UNKNOWN. In v2 repair W to COMPLETE, leaving 2W unchanged. Eligible quality counts are 2 then 3, and the earlier digest remains fixed. A scope without proved lifetime carries null expected count with an unknown-boundary reason. |
| Purge and embargo | Train `[0,4W)`, calibration `[5W,7W)`, validation `[8W,12W)`, `E=W`. Train decision 3W with footprint ending and visible at 4W qualifies. The same endpoint with visibility 4W+1 is unavailable to fit; end 4W+1 is purged. Decisions at 4W and 7W are embargoed. Calibration start 5W and validation start 8W are eligible given other checks. A prior validation ending at 12W protects decisions in `[12W,13W)` from later fit. Include two symbols at 8W and at the 12W boundary. |
| Timing | For a fold starting at 0, a candle closing at W may release at W under synthetic zero lag if its decision-side and engine checks pass. With registered one-millisecond lag and availability W+1, release and earliest fill are 2W, unless the fold ends at 2W. At the fold start itself the zero-lag callback is warmup-only. Positive lag from that start's close can first release at W. Register the boundary semantics equally for candidate and controls. |
| Aligned returns | Equity at start and three closes, candidate `[100,104,104,103]`, control `[100,101,101,102]`. Paired differences `[0.03,0,-0.0195163747143945]`; mean `0.0034945417618685`. Last equity carries terminal accounting. Use a separate valid equity-constant no-trade arm with three zero returns and null Sharpe. |
| Block distribution | For deliberately undersized toy sequence `[0,0,0,4]` with L=2, moving-block sums are `[0,0,4]`. Two starts independently sampled give nine full means `[0,0,0,0,1,1,1,1,2]`, with conditional expectation 2/3. With observed 1 and toy B=9, one centered draw reaches the mean and the add-one p-value is 0.2. Test the production support guard on this same toy input. |
| Multiplicity | Three predeclared toy p-values `[0.01,0.03,0.04]` yield adjusted `[0.03,0.06,0.06]`. At alpha 0.05 only the first rejects. A dropped second arm cannot become a two-test family. |
| Planning | With `gamma_0=0.0001`, `V_plan=0.000225`, `n=100`, `m=6`, `alpha=0.05`, power 0.8 and `delta=0.005`, effective n is 44.444444444444 and MDE is 0.004853401550087. 95 periods are necessary before block and availability floors. With retention 1.0 and no stronger floor, they need 380h from the eligible start. A 94-period deadline is underpowered. |
| Costs | Long quantity 2, taker entry/exit references 100/110, adverse slip 0.001, fee 0.002 both ways, exact funding paid 0.40. Base execution 100.1/109.89 gives gross 19.58, fee 0.83996 and net 18.34004. Under 1.5× the values are 100.15/109.835, gross 19.37, fee 1.25991 and net 17.71009. Funding is unchanged. Use fixed quantity only for the oracle; separately test an actual sized replay. |

## Acceptance evidence and approval

Implementation evidence needs three distinct records.

1. Source and synthetic engineering verification, including both original failing assertions
   and fixed results, oracles, deterministic corpus and raw resource measurements.
2. Explicitly authorized development comparison and coverage/replay evidence, if granted.
   Unavailable authorization or missing historical visibility stays a named blocker. It
   cannot establish prospective or economic qualification.
3. Future experiment-specific qualification under protocol 12. It requires a separate fixed
   registration, proof of access isolation, unseen scope, F06 qualification, owner approval,
   and retained outcome/contamination record. No such evaluation is part of this specification.

Before coding, independent review should resolve D1–D7 and pin the approved revision. Mark
P1-D implemented only after the applicable planned checks have actual passing evidence,
unresolved limitations are explicit, and the owner has reviewed the independent acceptance
record. Any unsupported production, dataset, or market claim remains open.

# P1-D / W10 executed traceability

These rows record evidence from synthetic fixtures and disposable loopback PostgreSQL.
Partial means the stated assertion ran successfully, with at least one approved subcase
still open. The [planned traceability](P1D_WALK_FORWARD_ROBUSTNESS_TRACEABILITY.md) defines
the complete scope. The [acceptance record](P1D_WALK_FORWARD_ROBUSTNESS_ACCEPTANCE.md)
identifies full-suite revisions, platform and commands.
The [IR27 implementation review](P1D_IR27_REMEDIATION.md) connects supplemental
regressions to the original W10 requirements.

The current 49-scenario matrix records 8 passed, 38 partial, 2 blocked and 1
downstream. The historical checkpoint remains in the acceptance record.

## Requirement results

Test names are under `tests/`. Revisions apply to the executed evidence in each row.

| Scenario | Executed evidence | Result | Revision | Remaining limitation |
| --- | --- | --- | --- | --- |
| W10-01 | `test_p1d_access.py` denial and metadata cases, `test_p1d_postgres.py` offline access guard | Partial | `73719c9`, `7fa67b2` | Complete per-backend callback trace and OS boundary absent. |
| W10-02 | Off-grid SQL sentinel, exact version-clock SQL predicates, positive lag, warmup and protected funding padding admission | Partial | `4da1c50`, `af1ea1c` | Combined physical prefetch and cross-provider lookahead remains open. |
| W10-03 | Configured identity mismatch before connection and connected identity mismatch before family reads on disposable PostgreSQL | Partial | `4da1c50` | Unix socket and forged registry integration not executed. |
| W10-04 | Concurrent registry denial, full pinned synthetic replay and checked one-shot release, with the protected input entry point poisoned during verification | Partial | `4da1c50`, `24544d3` | Full synthetic path verified. Separate OS principals and deployment permissions remain open. |
| W10-05 | Durable denial before issuing a capability, contamination, bad snapshot pin, interrupted synthetic worker, actual 77-row final count and no retry | Partial | `4da1c50`, `24544d3` | Hard process termination at every journal boundary and independent OS isolation remain open. |
| W10-06 | Immutable-store corruption and wrong source plus [retained scope probe](evidence/p1d_2026-12-27_retained_scope_probe.md) denying a protected overlap before the retained path guard | Partial | `6f6ddb3` | Full symlink/reparse and shard-substitution matrix open. |
| W10-07 | Old gap and partial repair fixture, repeatable audits and cross-segment correction coverage matching the retained replay | Partial | `7fa67b2`, `af1ea1c` | Restart and repair coverage are synthetic. The combined F07 coverage-and-repair fixture through disposable PostgreSQL is still open. |
| W10-08 | Coverage interval oracle and two-domain synthetic benchmark | Partial | `a53e989`, `b5e6759` | Integrated historical funding, lifetime generations and per-arm exclusion reconciliation incomplete. |
| W10-09 | P1-C late-repair regressions and SQL retaining a proved receipt with unknown consumer visibility while excluding unproved versions | Partial | `b48699a`, `af1ea1c` | No latest-row fallback. The combined retained coverage and per-feature abstention fixture is open. |
| W10-10 | Disposable PostgreSQL writer changes native mark from 101 to 102 between reads. Existing reader retains 101, next reader sees 102. Direct write is rejected and the next connection reads after timeout. | Partial | `030a1e3` | Hash changes are demonstrated separately by the synthetic retained snapshot fixture. |
| W10-11 | [Independent two-market byte oracle](evidence/p1d_ir27_codec_oracle.md), exact decimal/null and signed-zero round trips, malformed bytes, duplicates, row size and reversed physical order | Partial | `a53e989`, `537b147` | Same-view PostgreSQL equal-time reversed-insertion and full family key combinations remain open. |
| W10-12 | Synthetic source abort, hash corruption and interrupted publication recovery | Partial | `a53e989` | All shard mutation, index tampering and flush/rename fault points were not exercised. |
| W10-13 | Two matching offline semantic digests with distinct full registry pins; operational provenance mutation and substitution both rejected | Partial | `af1ea1c` | Separate process/hash seed and every family mutation not verified. |
| W10-14 | `test_registration_immutable_and_canonical` | Partial | `73719c9` | Full missing-field and amended lineage combinations not run. |
| W10-15 | Concurrent trial reservation, durable exposed failure and one active replay worker per registry | Partial | `73719c9`, `40db773` | Local independent connections passed. Independent process, cancellation and retry matrices incomplete. |
| W10-16 | [Independent expanding and rolling membership](evidence/p1d_ir27_fold_oracle.md), simultaneous market cohorts and rejected overlap, wrong grid, fewer folds, phase reversal and duplicate return timestamps | Passed | `af1ea1c`, `537b147` | Synthetic chronology evidence. |
| W10-17 | `test_purge_and_embargo_use_footprint_and_independent_visibility` | Partial | `5f18cb9` | All ambiguous stop/target and terminal label cases through trusted fit/calibrate hooks remain open. |
| W10-18 | First-validation and end-boundary replay, P1-C consumer masks and callback spy on missing required ATR | Partial | `b48699a`, `0026573` | Combined positive lag, warmup fit and per-market mask orchestration fixture open. |
| W10-19 | Release bridge, strict funding/fee stress and coordinator replay, `test_p1d_replay.py`, `test_p1d_runner.py` | Partial | `b48699a`, `b5e6759` | Direct-engine parity across all proposed terminal, mark liquidation and pending-order scenarios remains open. |
| W10-20 | `test_p1b_differential.py`, P1-C acceptance/review suites, existing trade, mark, manifest and paper regressions, [20 audited-main artifact projections](evidence/p1d_ir27_replay.json) | Passed | `fa8ea62`, `537b147` | Comparison covers the retained synthetic cases. |
| W10-21 | `test_paired_cash_period_and_terminal_equity_are_retained` | Partial | `61a5db8` | Separate undefined-Sharpe and all invalid alignment variants not exercised at the coordinator boundary. |
| W10-22 | [Independent exact block oracle](evidence/p1d_ir27_block_oracle.md), 999 common draws across three ragged and separated folds, schedule hash, tail and support guards | Partial | `61a5db8`, `fa8ea62` | Independent cross-symbol correlation calibration remains open. |
| W10-23 | Exact Holm ties, unavailable tail for insufficient draw resolution, simultaneous bounds, pinned family and registered sensitivity veto | Passed | `ba5401a`, `fa8ea62` | Numerical and qualification-rule fixtures, with no empirical calibration claim. |
| W10-24 | MDE and effective-period arithmetic, independently ranged fold plans | Partial | `5f18cb9`, `61a5db8` | Protected-callback spy is separate from power. All power failure subcases were not executed. |
| W10-25 | Isolated engineering pilot using 18 actual engine calls and matched inference, finite flat-market truth, separate strong and adverse-stress oracles and mask/frequency placebo checks | Blocked | `24544d3`, `fa8ea62` | Independent stochastic null and six MDE generator proofs and aggregate owner compute approval are open. Zero full-programme replicates. |
| W10-26 | `test_cost_stress_reruns_sizing_and_preserves_funding_and_liquidation_fees` | Partial | `b48699a` | Actual sized path checked. Full estimated settlement price and sensitivity disclosure fixture open. |
| W10-27 | Six binding comparisons, actual synthetic strong/stressed replays, independent gate failures and frozen replay restricted to RECORDED | Partial | `fa8ea62`, `24544d3` | Actual prospective PASS/FAIL needs independent data and owner approval. Complete frozen status and risk-veto coverage remains open. |
| W10-28 | Full release pin, deterministic offline lifecycle, manifest promotion failure and interruption before/after the registry commits | Partial | `af1ea1c`, `24544d3` | Integrated optional diagnostic fault injection and hard process crash testing remain open. |
| W10-29 | SQL statement timeout, direct arm guard, competing reservations, and metered execution deadline/RSS/output limits, including a final-arm deadline | Partial | `030a1e3`, `24544d3` | Whole-programme feedback and full iterator fault matrix remain open. |
| W10-30 | [Two complete engineering repeats](evidence/p1d_ir27_p1d_resources.json) of the P1-D resource shapes, including full-size export, bounded joint arm and actual paired control pilots | Blocked | `fa8ea62` | Engineering workloads passed time/RSS gates. Full joined controls remain blocked as in W10-25. |
| W10-31 | Standard and PostgreSQL suites, four frozen P1-B comparisons, 20 audited-main projections, static/link checks, and all seven P1-C resource workloads including the [predeclared representative rerun](evidence/p1d_ir27_p1c_representative.json) | Passed | `4da1c50`, `fa8ea62`, `537b147` | Representative medians reached 15,751.16 compute and 7,640.12 encoded decisions/s under the original gates. Earlier misses at `4da1c50` and `1479737` are retained in the acceptance record. |
| W10-32 | `test_after_cutoff_repair_changes_only_a_separately_admitted_lag` plus existing P1-C conflicting revisions | Partial | `b48699a` | Combined recursive-state and conflict-order intent digest still open. |
| W10-33 | `test_ema_atr_uses_the_sealed_warmup_and_rewarms_after_a_gap` verifies stop/target 98/113, late-repair equality and rewarm | Partial | `89d70c3` | UNKNOWN and conflict rewarm through both candidate and EMA were not asserted in this fixture. |
| W10-34 | Release-price validation, separate physical correction segment with sealed original, distinct financial cutoff outcomes, alias and missing/future lineage regressions | Partial | `0026573`, `fa8ea62` | The full subsequent fill-price and adjudication provenance cases remain open. |
| W10-35 | `test_first_validation_callback_and_end_are_non_executable` | Partial | `b48699a` | Combined poisoned outcome history and complete positive-lag queue replay not run. |
| W10-36 | Release receives slot identity only, interface review and poisoned source fixture | Partial | `b48699a`, `b5e6759` | Independent worker OS isolation and multi-market provenance permutation fixture absent. |
| W10-37 | Exact endpoints, 44/45 and 453/454 screens, and integer oracle for historical 400-count and approved 600-count programme bounds | Passed | `89d70c3` | Arithmetic only. Empirical calibration remains W10-25. |
| W10-38 | Exact count acceptance and independent designated known-edge vs economic gates | Partial | `272e47e` | No observed frequency or systematic-miscalibration finding from a completed programme. |
| W10-39 | Immutable ordered seed ledger, seed tamper denial, measured overflow retains the invalid attempt, competitor and restart denied | Partial | `24544d3` | OS process interruption across the full joined programme remains open. |
| W10-40 | Exact policy/compute separation, 97,200 call count and short engine-reservation rejection, with metered matched pilots | Partial | `24544d3` | Full measured budget and independently verified generators remain open. |
| W10-41 | Independent MDE/effective sample arithmetic and known-edge detection gate | Partial | `61a5db8`, `272e47e` | All planning margin cases and joint-power interpretation not exercised through one run. |
| W10-42 | Six-column materiality, support, stress and adverse-risk cases in `test_all_six_binding_comparisons_and_evidence_gates_are_required` | Passed | `ba5401a` | The acceptance fixture evaluates qualification logic. A qualified end-to-end alternative remains W10-43. |
| W10-43 | Independent Gaussian margin oracle and six-comparison strong synthetic replay with hand-calculated quantity, PnL and equity at both costs, stressed failure, risk veto and non-confirmatory release cases | Passed | `030a1e3`, `fa8ea62`, `24544d3` | Deterministic synthetic qualification fixture only. Stochastic calibration and real prospective use remain separate. |
| W10-44 | Independent 250,000 cap boundary and 2,538,948-row rejection, full-size synthetic storage benchmark | Partial | `5f18cb9`, `b5e6759` | Additional asymmetric warmup/funding padding cases and capacity factors remain open. |
| W10-45 | Joint replay preflight and 249,660-row arm evidence | Downstream | `5f18cb9`, `b5e6759` | Full-universe P1-E capacity, parity and qualification remain separate prerequisites. |
| W10-46 | Distinct equal-content acquisitions and independent audits survive restart. The retained scope probe checks distinct grant and UTC times against one content ID. | Passed | `7fa67b2`, `6f6ddb3` | Synthetic retained input. |
| W10-47 | One valid price mutation changes content, original/child lineage survives repair, corrupt shard rejected | Partial | `a53e989`, `7fa67b2` | PostgreSQL repair coherence and retained parent are separate tests. |
| W10-48 | Prepared recovery after interruption, no second source read, and concurrent same-destination publisher blocked before source open | Partial | `a53e989`, `ba5401a` | Complete fault injection before/after each promotion boundary including protected restart remains open. |
| W10-49 | Equal-content cross-acquisition and audit substitution denied before snapshot path access. Two physical bundles charged independently to quota. | Partial | `6f6ddb3` | Direct-path and parent alias checks under OS restrictions remain open. |

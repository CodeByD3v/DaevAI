# P1-D / W10 executed traceability

These rows record evidence from synthetic fixtures and disposable loopback PostgreSQL.
Partial means the stated assertion ran successfully, with at least one approved subcase
still open. The [planned traceability](P1D_WALK_FORWARD_ROBUSTNESS_TRACEABILITY.md) defines
the complete scope. The [acceptance record](P1D_WALK_FORWARD_ROBUSTNESS_ACCEPTANCE.md)
identifies full-suite revisions, platform and commands.

## Requirement results

Test names are under `tests/`. Revisions apply to the executed evidence in each row.

| Scenario | Executed evidence | Result | Revision | Remaining limitation |
| --- | --- | --- | --- | --- |
| W10-01 | `test_p1d_access.py` denial and metadata cases, `test_p1d_postgres.py` offline access guard | Partial | `73719c9`, `7fa67b2` | Complete per-backend callback trace and OS boundary absent. |
| W10-02 | `test_complete_candle_and_evidence_bounds_precede_payload_reads`, PostgreSQL off-grid boundary with malformed crossing-row sentinel | Partial | `4da1c50` | Combined lag, funding padding and protected physical lookahead oracle incomplete. |
| W10-03 | Configured identity mismatch before connection and connected identity mismatch before family reads on disposable PostgreSQL | Partial | `4da1c50` | Unix socket and forged registry integration not executed. |
| W10-04 | Concurrent freeze denial, CLI synthetic release and prospective manifest guard-before-read fixture | Partial | `4da1c50`, `b5e6759` | Frozen CLI is a metadata-only fixture. Full authorized synthetic prospective replay is open. |
| W10-05 | Registry durability injection denies before issuing a capability. Concurrent evaluator and retry after interruption both denied. | Partial | `4da1c50` | No hard process crash at every journal boundary or full contamination cycle executed. |
| W10-06 | Immutable-store corruption and wrong source plus [retained scope probe](evidence/p1d_2026-12-27_retained_scope_probe.md) denying a protected overlap before the retained path guard | Partial | `6f6ddb3` | Full symlink/reparse and shard-substitution matrix open. |
| W10-07 | `test_old_gap_and_partial_repair_leave_unknown_quality`; `test_repeated_coverage_audits_bind_the_same_snapshot_after_restart` | Partial | `a53e989`, `7fa67b2` | Restart and repair coverage are synthetic. The combined F07 coverage-and-repair fixture through disposable PostgreSQL is still open. |
| W10-08 | Coverage interval oracle and two-domain synthetic benchmark | Partial | `a53e989`, `b5e6759` | Integrated historical funding, lifetime generations and per-arm exclusion reconciliation incomplete. |
| W10-09 | P1-C qualification regression and `test_after_cutoff_repair_changes_only_a_separately_admitted_lag` | Partial | `b48699a` | No actual latest-row historical dataset is eligible. The combined retained coverage and abstention fixture is open. |
| W10-10 | Disposable PostgreSQL writer changes native mark from 101 to 102 between reads. Existing reader retains 101, next reader sees 102. Direct write is rejected and the next connection reads after timeout. | Partial | `030a1e3` | Hash changes are demonstrated separately by the synthetic retained snapshot fixture. |
| W10-11 | Exact independent trade line bytes, stable content ID, and invalid scope row rejection in `test_p1d_snapshots.py` | Partial | `a53e989` | Decimal, signed zero, reversed equal-time order and independent two-market byte fixture incomplete. |
| W10-12 | Synthetic source abort, hash corruption and interrupted publication recovery | Partial | `a53e989` | All shard mutation, index tampering and flush/rename fault points were not exercised. |
| W10-13 | `test_synthetic_lifecycle_reproduces_without_source_fallback` compares offline semantic digest twice with source poisoned | Partial | `b5e6759` | Separate process/hash seed and every family mutation not verified. |
| W10-14 | `test_registration_immutable_and_canonical` | Partial | `73719c9` | Full missing-field and amended lineage combinations not run. |
| W10-15 | Concurrent trial reservation, durable exposed failure and one active replay worker per registry | Partial | `73719c9`, `40db773` | Local independent connections passed. Independent process, cancellation and retry matrices incomplete. |
| W10-16 | `test_three_ordered_folds_and_pre_read_scope` | Partial | `5f18cb9` | The full expanding/rolling membership and simultaneous two-market partition oracle is open. |
| W10-17 | `test_purge_and_embargo_use_footprint_and_independent_visibility` | Partial | `5f18cb9` | All ambiguous stop/target and terminal label cases through trusted fit/calibrate hooks remain open. |
| W10-18 | First-validation and end-boundary replay, P1-C consumer masks and callback spy on missing required ATR | Partial | `b48699a`, `0026573` | Combined positive lag, warmup fit and per-market mask orchestration fixture open. |
| W10-19 | Release bridge, strict funding/fee stress and coordinator replay, `test_p1d_replay.py`, `test_p1d_runner.py` | Partial | `b48699a`, `b5e6759` | Direct-engine parity across all proposed terminal, mark liquidation and pending-order scenarios remains open. |
| W10-20 | `test_p1b_differential.py`, P1-C acceptance/review suites, existing trade, mark, manifest and paper regressions, 20 audited-main artifact projections | Passed | `ff603ea` | Comparison covers the retained synthetic cases. |
| W10-21 | `test_paired_cash_period_and_terminal_equity_are_retained` | Partial | `61a5db8` | Separate undefined-Sharpe and all invalid alignment variants not exercised at the coordinator boundary. |
| W10-22 | Conditional moving-block centering and truncated-block arithmetic, seeded paired replication | Partial | `61a5db8` | Every segment/gap and correlation-support fixture was not executed. |
| W10-23 | Exact Holm fixture, seeded family cannot shrink, full inference workload | Partial | `61a5db8`, `b5e6759` | No independent tied-bound and sensitivity-veto end-to-end oracle. |
| W10-24 | MDE and effective-period arithmetic, independently ranged fold plans | Partial | `5f18cb9`, `61a5db8` | Protected-callback spy is separate from power. All power failure subcases were not executed. |
| W10-25 | Count oracles, control-policy/compute gate, 18-engine-call pilots | Blocked | `272e47e`, `b5e6759` | No separately approved compute budget or independently validated joined null/edge portfolio generator. Zero programme replicates. |
| W10-26 | `test_cost_stress_reruns_sizing_and_preserves_funding_and_liquidation_fees` | Partial | `b48699a` | Actual sized path checked. Full estimated settlement price and sensitivity disclosure fixture open. |
| W10-27 | Six binding comparisons, independent coverage/controls/power/sensitivity failures, adverse and risk outcomes, and a frozen insufficient release fixture | Partial | `ba5401a`, `b5e6759` | A supported frozen pass/fail through the full pipeline is open. |
| W10-28 | Deterministic offline lifecycle and interrupted manifest promotion leaves no verifiable result | Partial | `ba5401a`, `b5e6759` | Integrated optional diagnostic fault injection and all release crash boundaries remain open. |
| W10-29 | SQL statement-timeout fault, supervisor deadline/RSS tests, decoded scope rejection and direct arm guard before iteration | Partial | `ff603ea`, `4b75b6c`, `030a1e3` | Complete iterator and diagnostic failure matrix open. |
| W10-30 | `tools/benchmark_p1d.py` snapshot, joint arm, inference and overflow; control pilots | Blocked | `cc2b706`, `ff603ea` | Corrected engineering workloads passed time and RSS gates. Full controls blocked as in W10-25. |
| W10-31 | Final standard/PostgreSQL suites, frozen comparisons, static and link checks, all seven P1-C resource workloads and an unchanged representative rerun | Failed | `584aeab`, `4da1c50`, `1479737` | The representative encoded gate missed at 5,994.47 decisions/s. Its rerun returned 11,455.83 compute and 5,716.75 encoded decisions/s against 12,000 and 6,000 respectively. |
| W10-32 | `test_after_cutoff_repair_changes_only_a_separately_admitted_lag` plus existing P1-C conflicting revisions | Partial | `b48699a` | Combined recursive-state and conflict-order intent digest still open. |
| W10-33 | `test_ema_atr_uses_the_sealed_warmup_and_rewarms_after_a_gap` verifies stop/target 98/113, late-repair equality and rewarm | Partial | `89d70c3` | UNKNOWN and conflict rewarm through both candidate and EMA were not asserted in this fixture. |
| W10-34 | Release-price validation plus adjudication alias, future-proof, contradiction and later-parent regressions | Partial | `b48699a`, `0026573` | The same intent is rejected by the changed release-side price. All subsequent fill and adjudication provenance cases remain open. |
| W10-35 | `test_first_validation_callback_and_end_are_non_executable` | Partial | `b48699a` | Combined poisoned outcome history and complete positive-lag queue replay not run. |
| W10-36 | Release receives slot identity only, interface review and poisoned source fixture | Partial | `b48699a`, `b5e6759` | Independent worker OS isolation and multi-market provenance permutation fixture absent. |
| W10-37 | Exact endpoints, 44/45 and 453/454 screens, and integer oracle for historical 400-count and approved 600-count programme bounds | Passed | `89d70c3` | Arithmetic only. Empirical calibration remains W10-25. |
| W10-38 | Exact count acceptance and independent designated known-edge vs economic gates | Partial | `272e47e` | No observed frequency or systematic-miscalibration finding from a completed programme. |
| W10-39 | Incomplete advertised count blocks qualification, exact schedule and immutable ledger implemented | Partial | `272e47e` | No executed interruption/duplicate matrix over the fixed full seed schedule. |
| W10-40 | `test_exact_policy_activation_does_not_authorize_compute` and two engine/inference preflight pilots | Partial | `272e47e`, `b5e6759` | Policy approval and compute approval are separate. Full measured budget and generator remain open. |
| W10-41 | Independent MDE/effective sample arithmetic and known-edge detection gate | Partial | `61a5db8`, `272e47e` | All planning margin cases and joint-power interpretation not exercised through one run. |
| W10-42 | Six-column materiality, support, stress and adverse-risk cases in `test_all_six_binding_comparisons_and_evidence_gates_are_required` | Passed | `ba5401a` | The acceptance fixture evaluates qualification logic. A qualified end-to-end alternative remains W10-43. |
| W10-43 | Reporting engine and synthetic development release | Partial | `4efa797`, `b5e6759` | Toy margin plus full-pipeline strong synthetic alternative remains open. |
| W10-44 | Independent 250,000 cap boundary and 2,538,948-row rejection, full-size synthetic storage benchmark | Partial | `5f18cb9`, `b5e6759` | Additional asymmetric warmup/funding padding cases and capacity factors remain open. |
| W10-45 | Joint replay preflight and 249,660-row arm evidence | Downstream | `5f18cb9`, `b5e6759` | Full-universe P1-E capacity, parity and qualification remain separate prerequisites. |
| W10-46 | Distinct equal-content acquisitions and independent audits survive restart. The retained scope probe checks distinct grant and UTC times against one content ID. | Passed | `7fa67b2`, `6f6ddb3` | Synthetic retained input. |
| W10-47 | One valid price mutation changes content, original/child lineage survives repair, corrupt shard rejected | Partial | `a53e989`, `7fa67b2` | PostgreSQL repair coherence and retained parent are separate tests. |
| W10-48 | Prepared recovery after interruption, no second source read, and concurrent same-destination publisher blocked before source open | Partial | `a53e989`, `ba5401a` | Complete fault injection before/after each promotion boundary including protected restart remains open. |
| W10-49 | Equal-content cross-acquisition and audit substitution denied before snapshot path access. Two physical bundles charged independently to quota. | Partial | `6f6ddb3` | Direct-path and parent alias checks under OS restrictions remain open. |

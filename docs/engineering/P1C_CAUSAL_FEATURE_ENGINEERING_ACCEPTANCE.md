# P1-C / W09 implementation evidence

**Status** P1-C / W09 is merged and locally verified.

## Repository merge

[PR #25](https://github.com/CodeByD3v/DaevAI/pull/25) merged on 2026-12-26 at 16:29:13 UTC as
`803247334741b919ddedb011ec29e726bec4b1fa`. The merged tree matches the final PR head
`bddcf7b36196fca878edfe803fd7d9dc921da595`. The last application revision tested was
`6e8f01368b36d6ed8e32c66442d7807e8deb247b`. At that revision 117 focused checks passed, the
standard suite passed 1,043 tests with 24 PostgreSQL-only skips, and disposable PostgreSQL passed
1,067 with zero skips. All four P1-B projections, 20 audited-main artifact comparisons, Ruff, MyPy
across 157 source files and the seven resource workloads passed. Git tree and source comparisons
tie the retained evidence to the merge. The suites were run on the tested implementation revision.
[Final verification](#r03-f-verification) · [Resource evidence](#r03-f-resource-verification)

The last documented server revision remains owner-reported `d20e82d84e3b85446ea87f8e49685213eb8c305b`.
P1-D proposes F07 durable coverage, F12 retained inputs and upstream holdout enforcement. Historical
consumer availability, venue qualification, prospective and economic qualification, and the open
audit findings below remain open. [Server evidence](evidence/2026-12-14_f05_server_operational_evidence.md) · [P1-D proposal](P1D_WALK_FORWARD_ROBUSTNESS_SPECIFICATION.md)

## Scope and revisions

The owner approved D1–D6 and C01–C05 at `b978c17e51c148e380311bd98f5f65f2ecea22bf`. The implementation
branch starts from that document over audited main `d076cceb6ab38268f739bb61ca225272976d398e`.
The independent rational oracle and hand fixtures were committed first at
`390cf865a59d0d5597ebc93af6d836259a176900`. The initial implementation is
`d9447eba517b66fc41271c62555174381d6d22fd`. The optimized feature and benchmark source is
`2fbd7ea8c28cbdfa2f5cbcfd8c061a4fef3e55f2`. Revision
`9e355511116b967de3ae2c6401d2b9aabc4bea7a` corrects the benchmark instrumentation. The original feature
source, `3107631fdb7dd9afd817e2b6e03a542a6c8831ce`, applies the effective funding state's schedule
tie-break to pending evidence. Benchmark revision `d444fa41b15b1a1826e549e91cfbeeeede69ba50` adds an
occupied-slot control in the benchmark harness. [Approved specification](P1C_CAUSAL_FEATURE_ENGINEERING_SPECIFICATION.md)

The provider computes the fixed 11-value registry from admitted, availability-ordered input. The historical
adapter calls the incremental engine through the same ingestion and seal boundaries. Both paths emit ordered,
immutable snapshots. The consumer mask controls abstention. Feature calculations do not initiate reads or
trades. The only source callback is the authorized normalized input adapter.

Synthetic fixtures supply proven visibility times by construction. An explicitly authorized development
adapter must receive actual consumer-availability evidence before producing point-in-time feature values.
The repository's latest-row tables and equivalent immutable exports still lack historical visibility evidence
for those rows. Exploratory snapshots carry a non-confirmatory evidence class. P1-D owns full upstream
holdout-loader enforcement and immutable retention. F06, F07, F12, F10, F01–F03 and other P2-A findings, F05,
M01, ASTSUSDT, economic and prospective qualification remain open. [Availability and follow-up owners](P1C_CAUSAL_FEATURE_ENGINEERING_SPECIFICATION.md#c01-historical-availability-and-research-qualification)

## Verification before the independent-review follow-up

| Check | Actual result |
| --- | --- |
| P1-C numerical and acceptance fixtures | 41 passed in 2.20 seconds on the original implementation. The seeded parity run uses 21, 326 and 20261221. A separate order test uses distinct interpreter hash seeds. |
| Standard suite | 967 passed and 24 PostgreSQL-only opt-in skips in 54.03 seconds on `3107631`. |
| Disposable PostgreSQL suite | 991 passed with zero skips in 72.40 seconds on `3107631` using PostgreSQL 18.6 at Alembic head `d7e2b4f9a601`. |
| Dedicated P1-B projections | 4 passed in 6.01 seconds on `3107631`. Trade and mark each matched their frozen financial projection with diagnostics enabled and disabled. |
| Synthetic base report comparison | Four audited-main and `3107631` cases matched each base artifact and any requested diagnostic sidecar hashes, normalized inputs, config and scope digests, and schema version. The comparison uses `write_fixture_report` from the existing compatibility tests and excludes manifest run identity and code provenance from the equality check. [Matched hashes](evidence/p1c_replay_compatibility.json) · [Fixture source](../../tests/test_p1a_manifest_compatibility.py) |
| Static and whitespace | Ruff passed. MyPy passed across 156 source files on `d444fa4`. Git whitespace checks passed. |
| Documentation and evidence | 249 relative and 42 pinned Git links resolved. The traceability check resolved all 21 referenced test symbols and all 16 scenario rows. Both retained comparison and final resource JSON files were checked against their raw outputs. |

Standard and database-enabled checks used `python -B -m pytest -p no:cacheprovider -q -rs --tb=short`.
The database-enabled run set `DAEVAI_RUN_DB_TESTS=1` in a fresh migrated loopback cluster. The frozen
projections used `python -B -m pytest -p no:cacheprovider -v tests/test_p1b_differential.py`.
The harness-only revision leaves the feature code and checked test files byte-identical.
Ruff used `python -B -m ruff check --no-cache .` and MyPy used
`python -B -m mypy --explicit-package-bases --cache-dir <scratch-cache> .`. Both earlier implementation
revisions, `d9447eb` and `2fbd7ea`, passed 959 tests with 24 opt-in skips, 983 tests with PostgreSQL
enabled and all four frozen projections.
All verification used synthetic fixtures or a fresh local database.

## Performance methodology

Run the matrix from the tested implementation checkout.

```powershell
python -B -m tools.benchmark_p1c --out <fresh-directory> --shapes cap scale_1x scale_2x small representative stress long
```

The fixture seed is 20261221. Each case uses a warm-up followed by five fresh worker processes per path.
Comparable paths consume the same generated trade candles, regular settlement evidence and issue notices.
The streaming driver measures input enumeration without feature state. The compute path emits snapshots,
the encoded path also serializes and hashes them, and the incremental path records per-key latency.
The incremental harness records time spent in input delivery and sealing in bounded per-key and
timestamp-batch histograms. The cap control measures the largest active key at 2,000 keys with 256-bar
parameters, two buffered candle slots and a retained snapshot per key. The long-history control processes
100,000 decisions per key and samples retained state without keeping past snapshots. The scaling control
subtracts the matched driver's retained bytes.

No external data source, schema migration or background production workload is part of this benchmark.
The approved limits are unchanged. [Approved thresholds](P1C_CAUSAL_FEATURE_ENGINEERING_SPECIFICATION.md#9-proposed-performance-limits) · [Benchmark source](../../tools/benchmark_p1c.py)

The initial revision passed the small workload. Its first three scored representative compute samples
processed 10,812, 11,756 and 10,420 decisions per second. This made the 12,000 decisions-per-second median
gate unattainable for that revision, so the initial matrix was stopped before the remaining workloads.
The optimized path reuses normalized single-version candle payloads, skips exhausted or already-watermarked
cursors, and reduces per-indicator allocation. It retains the same feature, authorization and timing contracts.
[Initial partial matrix](evidence/p1c_resource_matrix_initial_partial.json)

The first optimized matrix was stopped after its small workload when review found that the object-size
walker did not traverse the instrumented engine subclass. The corrected matrix traverses its retained
feature state and records timestamp-batch wall time separately.

## Resource results before the independent-review follow-up

All seven workload controls passed at `d444fa4` on Windows build 26300, AMD64 with 16 logical CPUs
and Python 3.11.9. The run finished on 2026-12-22 local time. The retained JSON contains all 126 workers,
including warm-ups, input record and decision counts, rotated execution order, fixture setup, latency,
RSS and ordered output digests for every encoded worker. [Full resource matrix](evidence/p1c_resource_matrix.json)

| Workload | Scored result |
| --- | --- |
| Small, 15 × 720 hourly | 0.618 s median compute against a 0.90 s limit. All five encoded output digests matched. |
| Representative, 519 × 2,190 4h | Median 14,051 decisions/s compute and 7,993/s encoded. Incremental p95/p99 115/190 μs. Peak RSS uplift 7.90 MiB. Timestamp-batch wall time median 83.12 s total with median worker p95/p99 56/73 ms per batch. |
| Stress, 817 × 2,190 4h | Median 16,204 decisions/s compute and 9,336/s encoded. Incremental p95/p99 101/154 μs. Peak RSS uplift 12.12 MiB. Timestamp-batch wall time median 121.52 s total with median worker p95/p99 77/105 ms per batch. |
| Scaling, 400 to 800 keys × 320 4h | Compute time 2.01× (limit 2.5×) and driver-adjusted retained heap 1.98× (limit 2.25×). |
| Key and parameter cap | Largest active key used 25,902 bytes (limit 65,536), with 2,000 active keys, 256-bar parameters, two buffered candle slots and a retained snapshot per key. |
| Long history, 15 × 100,000 4h | Maximum retained heap growth from 10,000 to 100,000 decisions/key was 4,396 bytes (limit 1 MiB). Peak RSS uplift was 0.20 MiB (limit 16 MiB). Median incremental worker time was 86.63 s. |

All compared paths read the same number of observations for their workload. Each encoded workload produced
the same ordered digest across all five scored workers. A02 separately compares batch and incremental
snapshot values and canonical bytes across seeded multi-timeframe input.
These resource measurements cover the registered synthetic desktop workloads. ARM performance, live
decision timing and qualification of historical venue inputs remain open.

## Requirement-to-test traceability

| Scenario | Executable evidence | Assertion |
| --- | --- | --- |
| A01 | `test_a01_all_candle_indicators_against_independent_exact_oracle`, `test_p1c_oracles.py`, A10 funding fixtures | Compare all candle indicators against a non-streaming rational calculation with hand seeds and updates, default and reduced windows. Verify exact-rate funding separately at its decision cutoff. |
| A02 | `test_a02_a03_a04_seeded_incremental_parity_and_future_poisoning`, `test_a02_a09_funding_schedule_tie_matches_with_ahead_of_seal_delivery` | Same snapshots, provenance, status and ordering from the common update path and the historical adapter for three retained seeds. Ahead-of-seal funding schedule ties match the replay that delivers only through the cutoff. |
| A03 | Same seeded parity fixture | Extending a fixed authorization within the same dataset preserves earlier bytes and fingerprints. Different bound scopes have distinct identities in A11. |
| A04 | Same seeded parity fixture, `test_a05_watermark_after_cutoff_and_behind_watermark_are_different` | Future repair with a huge price, funding issue and lifetime update cannot affect earlier values or eligibility. Awaiting a later watermark cannot promote market evidence across a cutoff. |
| A05 | Funding cutoff and watermark fixtures, `test_a05_ongoing_candle_and_contradictory_clocks_are_isolated`, `test_a05_registered_decision_lag_admits_equality_and_keeps_close_separate` | Funding timestamps at D−1, D and D+1. Reject a claimed already-delivered observation behind a watermark. Isolate an ongoing bar and contradictory clocks. Require registered development timing, admit exact equality and preserve the close timestamp. |
| A06 | `test_a06_a07_gaps_rewarm_and_only_timely_repairs_are_admitted`, `test_a06_a13_invalid_ohlc_volume_and_funding_serialize_without_nonfinite_values` | Warm-up, UNKNOWN quality, unusable price, grid mismatch and bounded recovery. |
| A07 | Timely/late repair and watermark tests | A timely linked repair is chosen. A late repair leaves the gap and subsequent rewarm intact. A candle stream failure leaves eligible funding usable. |
| A08 | `test_a08_real_zeros_missing_taker_and_unsupported_denominators`, `test_a12_masks_and_identity_versioning` | Actual zero remains valid where supported. Zero denominator, missing/aggressor volumes and unavailable rate are explicit. |
| A09 | `test_a09_conflict_duplicate_and_fatal_ordering_isolate_healthy_keys`, A05/A14/A16 | A duplicate is stable, a conflicting key is unavailable, and a stream-fatal ordering violation leaves another key usable. Provider-wide protection and buffer denial have separate assertions. |
| A10 | `test_a10_ineligible_funding_sources_and_conflicts`, `test_a10_funding_expires_when_as_of_schedule_coverage_ends`, `test_a10_requires_schedule_and_regular_rate_without_settlement_price`, funding-cutoff parameterizations | Preserve signed or zero regular rates with no required settlement price, prohibit indicative and assumed fallback, require schedule evidence, invalidate approved due keys with issues, and stop carry at schedule coverage expiry. |
| A11 | `test_a11_lifetime_and_network_isolation`, seeded multi-timeframe fixtures | Enforce listing and delivery boundaries. Scope and identity separate networks. Same-symbol timeframes and neighboring keys remain isolated. |
| A12 | `test_a12_masks_and_identity_versioning`, `test_a12_equal_cutoffs_have_canonical_order_under_distinct_hash_seeds` | Registry order, masks, strict digest and version checks, metadata provenance, key tie ordering, and byte stability across process hash seeds. |
| A13 | `test_a13_large_atr_normalizes_and_genuine_overflow_is_local`, outlier expiry, damaged state and invalid-input serialization fixtures | Avoid intermediate arithmetic failure and retain finite independent values. Restore recoverable volume state, rewarm damaged state, and emit finite JSON. |
| A14 | `test_a14_candle_funding_revision_and_buffer_bounds`, `test_a14_provider_key_cap_precedes_setting_up_iterators`, approved performance matrix | Bounded candle/funding slots and revisions, early key-cap denial, progress for a healthy control, steady retained state and resource measurements. |
| A15 | Full standard and database-enabled suites, frozen P1-B projections and audited-main report comparison | Strategy and replay interfaces, accounting, trade/mark admissions, manifests and diagnostic sidecars preserve existing behavior. |
| A16 | `test_a16_scope_rejection_precedes_source_open`, `test_a16_latest_rows_remain_unavailable_in_both_evidence_classes`, A11 source substitution | Check authorization before opening a source, reject identity drift after opening, and preserve absent historical visibility in both development evidence classes. |

The amended C01–C05 requirements map to A03, A05, A09–A14 and A16 in the approved
[clarification traceability plan](P1C_CAUSAL_FEATURE_ENGINEERING_SPECIFICATION.md#8-acceptance-and-traceability-plan).
The source and roadmap reconciliation retains conditional reference-distance, OI and cross-sectional work
outside the 11-feature v1 registry. [Research catalogue](02_QUANTITATIVE_RESEARCH_ENGINE.md#3-feature-engine-specification) · [Availability handoff](11_RECONCILED_IMPLEMENTATION_PLAN.md#p1-c-follow-up-evidence)

## Independent-review follow-up

The review targeted the original draft head `681da558f6b96c26fae24516770aee666f9eea52`. The first
regression commit, `0e53351da2b1c13b06b67f12507a59afa283a0fb`, precedes the fixes. Its test file
reproduced 26 failures and one passing generation control against that implementation. The review
fixes and expanded cases are pinned at `9ddaf86b9626b818bcc6b19ec25760fdb4996585`.
[Review regression source](../../tests/test_p1c_review_findings.py)

| Finding | Requirement trace | Regression and effect |
| --- | --- | --- |
| R01 | A05, A11, A14, A16 · C02, C03 | `test_r01_partial_candle_never_reaches_source_iteration`, `test_r01_incremental_rejects_candle_overlapping_protection` and `test_r01_empty_read_window_is_skipped_and_inconsistent_lookahead_is_rejected`. Bound complete candle intervals at the last authorized close with a decision inside the request. The callback spy covers 01:30, non-grid ends, 15m/1h/4h, positive lag and a mixed timeframe with an empty window. The provider also rejects an out-of-window envelope supplied by an inconsistent adapter. |
| R02 | A03, A07, A10, A11, A12 · C02, C03 | `test_r02_empty_lifetime_leaves_required_profile_unverified`, `test_r02_discovered_or_corrected_listing_discards_incompatible_state` and `test_r02_generation_change_and_terminal_correction_preserve_sealed_history`. An empty attestation leaves membership unverified. Newly admitted bounds exclude incompatible retained funding and reset contaminated candle state at the eligible cutoff. An attested generation transition rewarms the new generation. Earlier sealed bytes stay fixed. |
| R03 | A02, A09, A10, A14 · C03 | `test_r03_same_identity_candle_contradiction_is_order_independent`, `test_r03_version_identity_budget_is_bounded_while_exact_copies_collapse`, `test_r03_same_identity_funding_schedule_cannot_choose_its_coverage`, `test_r03_same_identity_lifetime_cannot_pick_between_distinct_boundaries`, `test_r03_funding_rate_and_issue_identity_conflicts_stay_local` and `test_r03_later_contradiction_of_effective_schedule_matches_batch`. Opposite arrival orders, earlier sealed cutoffs and ahead-of-seal delivery retain deterministic behavior. Distinct identities retain their existing selection order. Exact copies collapse. Distinct identities and contradictory payloads consume the existing four-candidate evidence budget. |
| R04 | A03, A10, A12 · C03 | `test_r04_funding_commitment_includes_predecessor_and_schedule` changes an accepted predecessor while selecting the same final rate. The dependency includes the schedule and both rate versions, records count three and the actual maximum availability, and changes the commitment and snapshot fingerprint. |
| R05 | A12, A13 · C02, C03, C04 | `test_r05_malformed_snapshots_fail_with_typed_rejection` covers malformed tuple sizes, value/reason inconsistencies, nonfinite values, invalid required-missing data, incompatible bound profiles and actual dependency availability. `test_r05_valid_candle_snapshot_keeps_frozen_serialized_digest` checks a valid snapshot digest against the original draft revision. |

R01 verifies pre-read bounds for registered normalized adapters. Arbitrary adapters that disregard those
bounds can only be rejected once an inconsistent envelope reaches this provider. P1-D retains responsibility
for enforcing the bounds at the protected database, snapshot and export loaders.

### Verification on the review revision

| Check | Actual result at `9ddaf86` |
| --- | --- |
| A01–A16, C01–C05 and review fixtures | 76 passed in 2.30 seconds, including 35 review cases. |
| Standard suite | 1,002 passed and 24 PostgreSQL-only skips in 63.89 seconds. |
| Disposable PostgreSQL suite | 1,026 passed with zero skips in 83.55 seconds on PostgreSQL 18.6 at Alembic head `d7e2b4f9a601`. |
| P1-B frozen projections | 4 passed in 7.03 seconds. Trade and mark each matched with diagnostics on and off. |
| Audited-main report comparison | All four trade/mark and diagnostics on/off cases matched 20 artifact files byte for byte, as well as report schema, inputs, configuration and scope digests. [Review comparison evidence](evidence/p1c_review_replay_compatibility.json) |
| Static checks | Ruff passed. MyPy passed across 157 source files. |
| Documentation and evidence | Local Markdown links, traceability references, retained JSON integrity and Git whitespace checks passed. |

The standard, disposable PostgreSQL and P1-B commands are the same as in the original evidence above.
The disposable database used only loopback and was stopped after the run. The approved specification,
registry, formulas, existing replay and trading paths, database schema and dependencies remain unchanged.

### Resource rerun on the review revision

The review reran the same seven workload controls with the same fixture seed, worker counts and thresholds.
All seven passed on `9ddaf86b9626b818bcc6b19ec25760fdb4996585` on 2026-12-22 local time.
The retained evidence includes all 126 workers, including warm-ups. [Review resource matrix](evidence/p1c_review_resource_matrix.json)

| Workload | Scored result |
| --- | --- |
| Small | Median compute 0.612 s. All five encoded output digests matched. |
| Representative | Median compute 12,772 decisions/s and encoded 6,924/s. Incremental p95/p99 137/233 μs. Peak RSS uplift 7.81 MiB. Timestamp-batch wall time median 96.67 s total with median worker p95/p99 66/90 ms per batch. |
| Stress | Median compute 12,006 decisions/s and encoded 6,310/s. Incremental p95/p99 150/242 μs. Peak RSS uplift 12.45 MiB. Timestamp-batch wall time median 168.47 s total with median worker p95/p99 111/150 ms per batch. |
| Scaling | Compute time 2.07× and driver-adjusted heap 1.98× from 400 to 800 keys. |
| Key and parameter cap | Largest active key used 26,687 bytes with 2,000 active keys, 256-bar parameters, two buffered candle slots and a retained snapshot per key. |
| Long history | Maximum retained heap grew by 3,676 bytes over 10,000 to 100,000 decisions per key. Peak RSS uplift was 0.18 MiB. Median incremental worker time was 124.69 s. |

The stress compute median cleared the 12,000 decisions/s gate by approximately 6 decisions/s.
Two of five measured compute workers were below the threshold on each of the representative and stress
workloads. The approved gate uses the median. All samples remain in the evidence.

## R03 consistency follow-up

Independent review of `07ec440531b846ca3b7e268705646ab356db9d53` confirmed R01, R02, R04 and R05.
The six new cases at `db9cbbc75344561e4debcbb0921616121950dc4b` reproduced the two remaining R03
issues before application changes. The scoped fix revision is `380223fc47451b8b3cb8a91fbc88cac6582ca86f`.

| Finding | Requirement trace | Regression and effect |
| --- | --- | --- |
| R03-A | A02, A09, A10, A14 · C03 | `test_r03a_pending_regular_funding_uses_the_effective_revision_cap` delivers five observations with three identities and two payloads in both orders. Batch and ahead-of-seal delivery both report `conflicting_observation` with identical dependency provenance and snapshot bytes. `test_r03_funding_lookahead_shares_identity_budget_with_active_versions` exercises a valid fourth identity and a true fifth-identity overflow after an earlier seal. Both use the effective resolver and preserve the four-candidate bound. |
| R03-B | A02, A07, A09, A10, A12 · C03 | `test_r03b_equivalent_alias_preserves_the_named_revision_predecessor` verifies both candle and funding chains in both arrival orders. Equivalent payloads collapse while the explicit predecessor's identity and proof remain available to the bounded resolver. Candle and funding provenance match the controls without aliases. `test_r03_alias_cannot_backdate_the_named_funding_predecessor` rejects a genuinely late predecessor. `test_r03_pending_revisions_cannot_restore_an_invalidated_funding_base` checks parity across a seal that invalidates the previously effective state. |

The staged funding state uses the same identity and payload accounting as the active state. Advance
delivery remains invisible to the current seal. At the eligible seal, the staged result uses the
still-valid base or the new evidence alone if that base was invalidated. Conflicting payloads for one
identity continue to block the affected observation.

### Verification at the R03 fix revision

| Check | Actual result at `380223f` |
| --- | --- |
| P1-C focused suite | 86 passed in 3.19 seconds, including all 35 previously retained review cases and 10 R03 follow-up cases. |
| Standard suite | 1,012 passed and 24 PostgreSQL-only skips in 62.61 seconds. |
| Disposable PostgreSQL suite | 1,036 passed with zero skips in 81.87 seconds on PostgreSQL 18.6 at Alembic head `d7e2b4f9a601`. |
| P1-B frozen projections | 4 passed in 7.44 seconds. |
| Audited-main report comparison | Four cases matched all 20 report artifacts byte for byte, plus manifest schema, input, configuration and scope digests. [R03 artifact comparison](evidence/p1c_r03_replay_compatibility.json) |
| Static checks | Ruff and MyPy across 157 source files passed. |
| Documentation and evidence | Local and pinned Git links, traceability references, retained JSON integrity and Git whitespace checks passed. |

The prior verification commands and synthetic fixture scope apply. The disposable cluster was stopped
after verification. The approved specification, feature registry, formulas and other package behavior
are unchanged.

### Resource rerun at the R03 fix revision

The serial run used the original seed, limits and one warm-up plus five scored workers per workload path.
It ran representative and stress first, followed by small, cap, scaling and long-history controls.
The first matrix retained all 126 workers and completed with one failed gate.
[First R03 resource matrix](evidence/p1c_r03_resource_matrix.json)

| Workload | Scored result |
| --- | --- |
| Representative | Median compute 16,883 decisions/s and encoded 8,655/s. Incremental p95/p99 100/154 μs. Peak RSS uplift 7.97 MiB. Timestamp-batch wall time median 71.62 s total, with median worker p95/p99 46/66 ms per batch. |
| Stress, first run | Median compute 11,376 decisions/s, below the 12,000 gate. Encoding passed at 6,297 decisions/s. Incremental p95/p99 110/180 μs and peak RSS uplift 12.23 MiB passed. All five encoded digests matched. |
| Stress-only repeat | Median compute 11,726 decisions/s, below the 12,000 gate. Encoding passed at 6,040 decisions/s. Incremental p95/p99 145/231 μs and peak RSS uplift 12.37 MiB passed. All five encoded digests matched the first run. |
| Small | Median compute 0.563 s. All five scored encoded digests matched. |
| Scaling | Compute time 2.15× and driver-adjusted heap 1.98× from 400 to 800 keys. |
| Key and parameter cap | Largest active key used 26,742 bytes with 2,000 active keys, 256-bar parameters, two buffered candle slots and a retained snapshot per key. |
| Long history | Maximum retained heap grew by 3,676 bytes over 10,000 to 100,000 decisions per key. Peak RSS uplift was 0.19 MiB. Median incremental worker time was 78.33 s. |

The unscored stress compute warm-up spanned a host interruption and recorded 1,216.055 s wall time.
That sample is retained under warm-ups and is excluded from the scored median by the original protocol.
The repeat kept a temporary Windows system wake request active for the process and used the unchanged
harness, inputs, worker order and thresholds. It retained all 24 workers, including four warm-ups.
Stress compute remains open. [R03 stress-only repeat](evidence/p1c_r03_stress_repeat.json)

A supplemental stress compute comparison used fresh workers on the reviewed revision and the fix in
reviewed, fix, fix, reviewed order. Each invoked `python -B -m tools.benchmark_p1c --worker stress compute`
with the same seed and input counts. The two reviewed workers measured 11,946 and 12,215 decisions/s.
The two fix workers measured 12,259 and 12,068 decisions/s. These samples did not reproduce a slowdown
specific to the fix. The diagnostic has two workers per revision. The five-worker acceptance runs
both missed the compute gate, so final resource acceptance remains open.
[Supplemental paired compute evidence](evidence/p1c_r03_paired_compute.json)

## R03-C and R03-D cutoff follow-up

The owner confirmed R03-A and R03-B at `615bb5de36c947aa19bc5433c9fd8c67ef3c8efc` and reported
two failures across consecutive seals. Both were reproduced before application changes at
`b7a1b3effb049c9cf4c092b7cadac2756f34f590`. Both fixtures also passed in a separate checkout of
`07ec440531b846ca3b7e268705646ab356db9d53`. The fix and verification source is
`1e4aede2c12d0bd1a1e3fd04d157b07788b1ea6e`.

| Finding | Requirement trace | Executable evidence |
| --- | --- | --- |
| R03-C | A02, A03, A05, A10, A12, A14 · C02, C03 | `test_r03_funding_revisions_follow_each_seal_cutoff` yields .01, .02, .03 when V2 first qualifies at the third cutoff. The second snapshot retains its own dependency availability and canonical bytes. |
| R03-D | A02, A05, A09, A10, A12 · C02, C03 | The same fixture yields .01, .03, .03 when V2 qualifies at the second cutoff. The pending V1 and eligible V2 both contribute to the effective lineage. |
| Shared bounds and failure behavior | A02, A05, A09, A10, A11, A12, A14 · C02, C03 | `test_r03_revision_lineage_across_seals_is_independent_of_delivery` checks five seals, three delivery patterns, reversed equal-time arrivals, alias provenance, contradictions and overflow. `test_r03_overflow_provenance_uses_first_combined_cap_crossing` checks that the failure time is the first combined cap crossing even when the pending bucket later overflows on its own. The earlier lifetime invalidation and R03-A/B fixtures still run. |

Regular funding keeps a bounded proof summary by due key and seal cutoff. Applying it uses the
effective state at that seal after lifetime handling. The summary retains up to four payload
candidates and four identity proofs per bucket and preserves the timestamp of an earlier combined
cap crossing. Future buckets remain invisible until their own cutoff.

The resource follow-up reuses candle dependency descriptors, avoids redundant empty cursor and
optional-input work, and reduces allocations on the normal seal path. The formulas, parameter
limits, availability validation, canonical serialization and benchmark harness stay fixed.

### Correctness verification at the cutoff fix

| Check | Actual result at `1e4aede` |
| --- | --- |
| R03-C/D before the fix | Both cases failed at `615bb5d` with the stale and premature sequences reported by review. [Failure transcript](evidence/p1c_r03cd_regression_before.txt) |
| P1-C focused suite | 91 passed in 2.74 seconds, including the existing acceptance, oracle and review cases and five new cutoff cases. |
| Standard suite | 1,017 passed and 24 PostgreSQL-only skips in 67.37 seconds. |
| Disposable PostgreSQL suite | 1,041 passed with zero skips in 89.11 seconds at Alembic head `d7e2b4f9a601`. |
| P1-B frozen projections | All four passed in 9.70 seconds. |
| Audited-main artifact comparison | All 20 files matched byte for byte across trade and mark with diagnostics on and off. Report schema, inputs, configuration and scope digests also matched. [Artifact comparison](evidence/p1c_r03cd_replay_compatibility.json) |
| Static checks | Ruff and MyPy across 157 source files passed. |

The disposable PostgreSQL cluster used loopback and was stopped after verification. These checks used
the commands in the original evidence and the same audited-main artifact baseline.
[Verification transcript](evidence/p1c_r03cd_verification.txt)

### Resource verification at the cutoff fix

The serial rerun used the unchanged seven workloads, seed, thresholds and scoring. The order was
stress, representative, small, key cap, both scaling controls and long history. A process-local
Windows wake request was active for the run. All seven workloads passed on `1e4aede`, with all
126 workers retained. [Raw cutoff-fix matrix](evidence/p1c_r03cd_resource_matrix.json)

| Workload | Scored result |
| --- | --- |
| Stress | Median compute 13,386 decisions/s against the 12,000 gate. All five scored compute workers cleared the floor. Median encoding 7,668 decisions/s. Incremental p95/p99 119/189 μs and peak RSS uplift 12.20 MiB. Timestamp-batch wall time median 136.60 s total, with median worker p95/p99 95/130 ms per batch. |
| Representative | Median compute 19,865 decisions/s and encoding 9,797 decisions/s. Incremental p95/p99 84/125 μs and peak RSS uplift 7.74 MiB. Timestamp-batch wall time median 60.13 s total, with median worker p95/p99 41/57 ms per batch. |
| Small | Median compute 0.601 s against the 0.90 s limit. |
| Key and parameter cap | Max 26,678 bytes for one active key against the 64 KiB limit, with 2,000 keys, 256-bar parameters, both candle input slots occupied and a retained snapshot per key. |
| Scaling | From 400 to 800 keys, median compute grew 2.08× and driver-adjusted retained heap grew 1.98×. |
| Long history | Max retained heap growth of 3,676 bytes from 10,000 to 100,000 decisions per key. Peak RSS uplift was 0.17 MiB and median incremental worker time was 77.81 s. |

The small, representative and stress runs preserved the input counts, decision counts and canonical
output digests from the prior R03 matrix. The two prior stress compute misses remain in the R03
consistency follow-up and its raw evidence.

## R03-E lifetime invalidation follow-up

The fetched main revision was `d076cceb6ab38268f739bb61ca225272976d398e` and the fetched draft head
was `4d1535ed1d66d7b97ddd79432ef0b9ac8678b0fd`. The reproduction precedes the fix at
`f0313776f2531504323f872214c82fd71ae47fb1`. The tested implementation is
`867cf86954676dcb7966088c518312a0719f5f00`.

`_ingest_funding()` can admit eligible evidence directly to `FundingState` or defer it in the
per-market lookahead buffers. `_apply_lifetime()` cleared effective funding at a conflicting
lifetime seal, then `_apply_optional_inputs()` reapplied observations that lookahead had staged
for that same seal. `_seal_market()` therefore emitted different funding values and provenance
for identical evidence. At 2h and 3h replay produced null with `funding_schedule_unknown` and no
funding dependency. Lookahead produced 0.01 with a two-record dependency and maximum availability
7,199,900 ms. The 1h snapshot matched. The corrected paths produce the same three snapshot digests.
[Before and after fixture transcript](evidence/p1c_r03e_reproduction.txt)

The implementation applies the approved A02 equivalence, C02 cutoff and C03 local invalidation rules
to the existing lifetime reset. At the first seal that contradicts an active lifetime identity,
both effective funding and staged funding that qualifies by that cutoff are discarded for that key.
The lifetime stream retains its existing failed status. Prior snapshots and other instrument keys
stay immutable. Funding supplied after the invalidating cutoff can recover through a fresh proved
schedule and rate lineage. A lifetime-required profile continues to abstain without verified lifetime
evidence. Accepted listing and delivery corrections and generation changes filter funding by the
effective lifetime bounds. They preserve eligible post-transition evidence.

Pending schedule and issue proofs are grouped by cutoff. Each group retains the best fresh
attestation and bounded witnesses for the eligible effective or earlier staged identities, so a
later proved schedule survives a reset without reviving the invalidated lineage. The limits on
lookahead, due keys and revision candidates remain in force.

| Requirement | Executed evidence |
| --- | --- |
| Exact conflict and independent cutoff, A02/A05/A09/A10/A12 · C02/C03 | `test_r03e_lifetime_conflict_invalidates_same_cutoff_funding` and `test_r03e_cutoff_boundary_clears_effective_and_staged_funding`. Compare zero, full and mixed lookahead and reversed equal-time arrivals. Check the neighboring key, valid zero-dependency state, funding maximum availability, alias recovery, and rejection of revisions whose predecessor was discarded. |
| Lifetime boundaries, lineage and adversarial differential, A02/A07/A10/A11/A12 · C02/C03 | `test_r03e_seeded_lifetime_and_funding_differential` compares 96 generated timelines with three incremental delivery patterns each across conflicts, generation changes, listing and terminal corrections, two due keys and aliases. The existing lifetime and revision fixtures cover explicit eligibility and prior-seal invariance. |
| Bounded three-settlement behavior, A14 · C03/C04 | `test_r03e_third_simultaneously_pending_settlement_fails_only_its_stream`. Two concurrent pending due keys are admitted. A third offered before a seal releases earlier state triggers `input_buffer_limit` locally. Chronological delivery can process the same three settlements as earlier keys become obsolete, consistent with the bounded-input contract. |

The owner-reported independent verification on the reviewed head included 18,000 synthetic differential
scenarios. The retained R03-E tests above use their own fixtures and seeds.

### R03-E verification

| Check | Result at `867cf86` |
| --- | --- |
| P1-C acceptance, oracles and review regressions | 101 passed in 2.33 s, including all earlier 91 cases. |
| Standard suite | 1,027 passed and 24 PostgreSQL-only skips in 63.86 s. |
| Disposable PostgreSQL 18.6 on loopback | 1,051 passed in 81.40 s with no skips, at Alembic head `d7e2b4f9a601`. |
| Frozen P1-B projections | All four passed in 6.72 s. |
| Audited-main artifact comparison | All 20 report files matched byte for byte. Report schema, inputs, configuration and scope digests also matched. [Comparison evidence](evidence/p1c_r03e_replay_compatibility.json) |
| Static checks | Ruff and MyPy passed across the applicable files. MyPy checked 157 source files. |

The comparison used audited main `d076cceb6ab38268f739bb61ca225272976d398e`. The disposable
PostgreSQL process was stopped after testing. [Verification transcript](evidence/p1c_r03e_verification.txt)

The first resource run was interrupted by the host during stress. The partial JSON retains all
completed samples. The complete protocol was restarted with the same source, workloads, fixture
seed, limits and scoring. [Interrupted matrix](evidence/p1c_r03e_interrupted_matrix.json)

### R03-E resource verification

The serial rerun used the existing harness with a process-local wake request. It ran on Windows
build 26300 using CPython 3.11.9, AMD64 Family 25 Model 116 and 16 logical CPUs. All seven workloads
passed on `867cf86`, with all 126 warm-up and scored workers retained. [Complete matrix](evidence/p1c_r03e_resource_matrix.json)

| Workload | Measured result |
| --- | --- |
| Stress | Median compute 14,305 decisions/s against the 12,000 floor, with all five scored workers above it. Encoding 7,755 decisions/s. Incremental p95/p99 109/185 μs. Peak RSS uplift 12.26 MiB. Median timestamp-batch total 127.31 s and median worker p95/p99 88/119 ms. |
| Representative | Median compute 12,418 decisions/s and encoding 7,721 decisions/s. Incremental p95/p99 107/156 μs. Peak RSS uplift 7.82 MiB. Median timestamp-batch total 75.93 s and median worker p95/p99 54/70 ms. |
| Small | Median compute 0.683 s against the 0.90 s limit. |
| Key and parameter cap | Max 26,678 bytes for one active key against the 64 KiB limit, with 2,000 keys and 256-bar parameters. |
| Scaling | From 400 to 800 keys, median compute grew 2.06× and driver-adjusted retained heap grew 1.98×. |
| Long history | Max retained heap growth of 3,676 bytes from 10,000 to 100,000 decisions per key. Peak RSS uplift was 0 MiB and median incremental worker time was 108.32 s. |

All scored encoded runs matched the corresponding input counts, decision counts and canonical output
digests from the R03-C/D matrix. Both the interrupted attempt and earlier failed stress results
remain in the evidence. Markdown links, traceability references, JSON integrity and Git whitespace
checks passed.

The performance evidence covers the approved synthetic workloads on this host. A lifetime conflict
can leave a lifetime-required consumer abstaining even after independently evidenced funding recovers.
The two-due-key buffer still limits permitted ahead-of-seal delivery. At this checkpoint P1-C
was awaiting independent final review and owner merge approval. [Subsequent merge](#repository-merge)

## R03-F canonical funding attestations

Fetched main was `d076cceb6ab38268f739bb61ca225272976d398e` and fetched draft head was
`f5df38935c71665f6a03c558c422270be5b94a9a`. The failing fixtures are at
`a62c2515fd514eba364431eea7964f1aa11be523`. The tested reducer is at
`6e8f01368b36d6ed8e32c66442d7807e8deb247b`.

`FundingState.add()` and `_stage_funding_attestation()` both called `funding_attestation()`.
An effective group already holding a conflict selected the latest competing proof, while a staged
group of copies preserved the earliest proof of that payload. At 2h, historical and zero-lookahead
execution recorded maximum availability 7,200,000 ms, commitment `fda5d557…` and digest `d5b71c05…`.
Full and mixed lookahead recorded 3,600,001 ms, commitment `58b48833…` and digest `85093060…`.
Both paths already returned null, `conflicting_observation` and a two-record dependency. The fix
gives all paths the earlier proof, commitment and digest. [Before and after](evidence/p1c_r03f_reproduction.txt)

The approved availability clock in §4 uses the earliest proven access to a version. C03 resolves
duplicates deterministically, and §6 allows repeated issue notices to collapse to bounded evidence.
A later copy of the same normalized payload adds no new evidence of when the conflict became
eligible. Within the selected identity, the reducer keeps the lowest proof by proven availability,
then stable identity, event, observation, reference and canonical payload order. It also keeps the
lowest proof whose payload differs from the selected proof. This is sufficient to reduce a union of
same-identity summaries. If a proof changes the selected payload, the former selected proof is
available as a contradiction witness. Otherwise the earlier witness remains eligible.

The effective identity still follows established earliest availability and stable identity ordering.
Staging preserves the possible winning identities separately across cutoffs. It does not combine
competing record IDs as if they shared a payload lineage. Lifetime invalidation still clears eligible
evidence at the reset, and later evidence can qualify independently. This applies to schedule,
conflict and special attestations. The active reducer holds at most two proofs, and the existing
stage, lookahead, settlement and regular-revision limits remain in force.

| Requirement | Executed evidence |
| --- | --- |
| Exact reproduction, A02/A05/A09/A10/A12 · C02/C03 | `test_r03f_repeated_schedule_contradiction_uses_the_first_proven_witness` checks all four delivery paths and captures exact before/after proof metadata. |
| Associative bounded reduction, A02/A09/A14 · C03 | `test_r03f_same_identity_reduction_matches_partitioned_evidence` checks 120 permutations per attestation kind, all six split positions, exact copies, equivalent references and distinct contradictory payloads. `test_r03f_repeated_contradictions_do_not_grow_pending_or_effective_state` checks 256 staged contradictions and the bounded effective result. |
| Cutoff and unaffected key, A02/A05/A09/A10/A11/A12 · C02/C03 | `test_r03f_provenance_changes_at_the_first_eligible_cutoff` checks all three attestation kinds at one millisecond before, on, and after the cutoff, on zero, full and mixed lookahead and against a healthy instrument. |
| Prefix, revisions, aliases and lifetime differential, A02/A03/A05/A07/A09/A10/A11/A12 · C02/C03 | `test_r03f_seeded_attestation_revision_and_lifetime_delivery` checks 144 timelines with seeds 321 and 20261226, each against three incremental delivery patterns and an independently truncated prefix. Canonical bytes match, including values, reasons, provenance, availability, flags and consumer masks. Earlier R03-A through R03-E fixtures remain in the suite. |

The supplied independent-review report counted 15 mismatches in 20,000 comparisons at the reviewed
head. This follow-up retains its own minimized fixture and seeded comparisons.

### R03-F verification

| Check | Result at `6e8f013` |
| --- | --- |
| P1-C acceptance, oracles and review regressions | 117 passed in 2.99 s, including the prior 101 cases. |
| Standard suite | 1,043 passed and 24 PostgreSQL-only skips in 65.20 s. |
| Disposable PostgreSQL 18.6 on loopback | 1,067 passed with no skips in 84.01 s at Alembic head `d7e2b4f9a601`. |
| P1-B frozen projections | All four passed in 6.20 s. |
| Audited-main replay | All 20 artifacts matched byte for byte, with matching report schema, inputs, configuration and scope digests. [Replay comparison](evidence/p1c_r03f_replay_compatibility.json) |
| Static checks | Ruff and MyPy passed. MyPy checked 157 source files. |

The disposable cluster was stopped after verification. [Full verification transcript](evidence/p1c_r03f_verification.txt)

### R03-F resource verification

On 2026-12-26 the unchanged matrix passed all seven workloads at `6e8f013`. It used
CPython 3.11.9 on Windows build 26300 with an AMD64 Family 25 Model 116 processor and 16
logical CPUs. A process-local wake request kept the host awake for the serial run.
The harness retained all 126 workers, one warmup and five scored repeats per workload and path,
with fixture seed 20261221 and the established rotated order. [Complete raw matrix](evidence/p1c_r03f_resource_matrix.json)

```powershell
python -B -m tools.benchmark_p1c --out p1c-r03f-resource-matrix --shapes representative stress small cap scale_1x scale_2x long
```

| Workload | Measured result |
| --- | --- |
| Representative | Median compute 17,696 decisions/s against 12,000 and encoding 8,875 decisions/s against 6,000. Incremental p95/p99 100/164 μs against 250/1,000 μs. Peak RSS uplift 7.44 MiB against 64 MiB. Median timestamp-batch total 70.88 s and median worker p95/p99 45/67 ms. |
| Stress | Median compute 16,558 decisions/s against 12,000 and encoding 8,528 decisions/s against 6,000. Incremental p95/p99 99/152 μs against 250/1,000 μs. Peak RSS uplift 11.89 MiB against 96 MiB. Median timestamp-batch total 116.04 s and median worker p95/p99 75/108 ms. |
| Small | Median compute 0.520 s against 0.90 s. |
| Key and parameter cap | Maximum 26,678 retained bytes per active key against 64 KiB, with 2,000 keys and 256-bar parameters. |
| Scale 1× and 2× | From 400 to 800 keys, median compute grew 2.19× against 2.50× and driver-adjusted retained heap grew 1.98× against 2.25×. |
| Long history | Maximum retained heap growth of 3,676 bytes against 1 MiB from 10,000 to 100,000 decisions per key. Peak RSS uplift was 0 MiB against 16 MiB. Median incremental worker time was 75.74 s. |

Every worker preserved its input and decision counts from the R03-E matrix. Representative,
stress and small encoding workers also produced the same canonical stream digests. The complete
R03-F run finished on its first attempt. Earlier interrupted and failed resource attempts remain
in the R03-C/D and R03-E records.

The conflict and partition fixtures exercise repeated attestation evidence. The resource matrix
measures the approved synthetic workloads on this host. At the tested checkpoint PR #25 was still
draft pending independent final review and owner approval. [Subsequent merge](#repository-merge)

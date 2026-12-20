# P1-B / W06 requirement traceability

The approved numerical fixtures and section 9 requirements are defined in the [pinned specification](P1B_PER_TRADE_DIAGNOSTICS_SPECIFICATION.md).
Executable entry points are linked below. Run status and resource evidence are recorded in the [implementation acceptance](P1B_PER_TRADE_DIAGNOSTICS_ACCEPTANCE.md).

- [Numerical and diagnostics assertions](../../tests/test_p1b_diagnostics.py)
- [Frozen main projection](../../tests/test_p1b_differential.py)
- [Versioned reports and publication failures](../../tests/test_p1a_manifest_compatibility.py)
- [CLI admission and pinned report scenarios](../../tests/test_p1a_admission_followup.py)
- [Disposable PostgreSQL integration](../../tests/test_backtest_mark_data.py)
- [Historical P1-A A01–A59 and T1–T12](P1A_MARK_PRICE_LIQUIDATION_TRACEABILITY.md)

## Numerical scenarios

| ID | Executable assertion | Scope |
| --- | --- | --- |
| N01 | `test_accounting_bridge[N01-long]` | 20 gross, .50 costs before funding, .20 paid, 19.30 net, 1.93 R, 100 reserved USDT-hours and .193 net per reserved margin-hour. |
| N02 | `test_accounting_bridge[N02-short]` | 20 gross, .20 funding receipt, 19.70 net, 1.97 R and .197 per reserved margin-hour. |
| N03 | `test_n03_exact_extrema_and_first_intervals`, `test_horizon_support_first_tie_and_uneven_terminal_reservation` | Long and short extrema with reversed first-attainment windows. Earliest supported tie and three supported holding-path horizons. |
| N04 | `test_stop_clock_and_excursion_ranges` with `N04-intrabar` in both modes | MFE [8, 30], MAE [3, 12], held [1, 2] hours, 100 reserved USDT-hours and null attainment times. |
| N05 | `test_stop_clock_and_excursion_ranges` with `N05-opening` in both modes | Opening stop at 94, exact one-hour holding, exclusion of later extreme prices from excursions, and two-hour reservation. |
| N06 | `test_stop_clock_and_excursion_ranges` with `N06-entry-bar` in both modes | Zero full bars, MFE [0, 18], MAE [0, 6], net −10, held [0, 1] hours and null held efficiency. |
| N07 | `test_n07_immediate_mark_liquidation_uses_one_slot_and_no_holding_time` | Zero holding, zero entry-boundary funding, net −2.20, positive reservation, 997.80 equity and a rejected same-opening competitor. |
| N08 | `test_n08_n19_capped_liquidation_and_reconciliation` | Calculator checks −80 raw, +14.9333333333 cap, −65.0666666667 booked gross and −66.6666666667 net. The mark engine tests preserve the separate P1-A sensitivity fields. |
| N09 | `test_n09_exact_rate_fallback_price_and_cutoff` | Actual event provenance for a selected cutoff settlement and excluded boundary events. Calculator verifies zero-gross cash with .50 fees for both signs and prices 100 and 110. |
| N10 | `test_n10_n11_slippage_once_and_sizer_output` | 20 reference gross, 4.20 embedded adverse slippage, 15.80 executed gross and 15.10 net. |
| N11 | `test_n10_n11_slippage_once_and_sizer_output` | Real legacy sizer returns 1.98 units, risk 9.90 and margin 99. Calculator observes those accepted values and reconciles net 19.30. |
| N12 | `test_n12_overlap_and_n13_unsupported_allocation_grid` | 400 reserved USDT-hours, 40 net, .10 cohort efficiency, 1.25 average concurrent exposure, 62.5% slot utilization and turnover 1,240. |
| N13 | N07, `test_n16_b04_empty_absent_and_rejected_are_distinct`, `test_n13_unobserved_exit_clock_retains_financial_attribution` and N12 unsupported allocation grid | Separate exact zero, absence of observation clock and unsupported capacity. Ratios with unsupported denominators are null and booked net is retained. |
| N14 | `test_n14_bad_observations_and_continuity_before_callbacks` | Whole-symbol mark exclusion, trade OHLC invalidation of the excursion, and direct continuity preflight before any callback. |
| N15 | `test_n15_warmup_horizons_and_terminal_close`, `test_horizon_support_first_tie_and_uneven_terminal_reservation` | Expiry and END count the final candle once and exclude warmup. Unequal tails separate holding and allocation release, and unsupported off-grid reservations remain null. |
| N16 | `test_n16_b04_empty_absent_and_rejected_are_distinct`, `test_mark_report_scenarios[A23]`, real pinned PostgreSQL control | Full CSV header with zero fills and positive observation duration, unavailable warmup-only diagnostics and rejected coverage without valid sidecars. |
| N17 | `test_n17_n18_liquidation_opening_and_adverse_trade_reference[trade]`, `test_n17_trade_ranked_entries_keep_one_allocation_for_the_opening_batch`, `test_p1b_frozen_main_projection`, existing P1-A A25 | Trade barrier executes at 70 with 1.60 fees, 938.40 terminal equity and original attribution fields. Ranked allocation holds the same slot through the batch. Randomized parity preserves legacy ranking, skips, sizing, callbacks and equity. |
| N18 | `test_n17_n18_liquidation_opening_and_adverse_trade_reference[mark]`, `test_n18_a37_does_not_read_later_ranges_for_opening_size`, N07, frozen main projection and existing P1-A A33/A41 | A02 stays at the 80 trade proxy, varied A37 ranges preserve B size 1.99860, selected opening and same-batch outcomes remain covered. |
| N19 | `test_n08_n19_capped_liquidation_and_reconciliation`, `test_n19_interim_equity_is_separate_from_terminal_ledger` | Cash bridge closes at 952.6333333333 with risk-weighted net R about −.4736667. Intermediate 993 equity includes open −4 and cash 997. |
| N20 | `test_n20_v3_diagnostics_are_deterministic_and_join_existing_records`, retained v2 and v3 reader tests, `test_mark_report_scenarios[P1B-pinned]` and real pinned PostgreSQL replay | 16-column historical v2 fixture and 36-column v3 base trades remain readable. Checksummed v1 artifacts are deterministic. Mode-specific final equity and fingerprints remain the same with capture enabled. |

## Section 9 requirements

| ID | Retained evidence |
| --- | --- |
| B01, initial risk and modeled entry | N01, N02, N10, N11, N15. Quantity and risk are taken from the accepted position. Adjacent timestamps yield zero modeled milliseconds and one bar step. |
| B02, exposure and excursions | N03–N07, N14, N15. Known close or opening boundaries and inferred intrabar ranges keep different observation support. |
| B03, financial bridge | N01, N02, N08–N11, N18, N19. An independent fixture specifies each component of the ledger and compares against observer output. |
| B04, capital-time and opportunities | N05–N07, N12–N16, N19 and the frozen main projection. The approved overlapping, zero, unsupported and terminal clocks have direct assertions. |
| B05, fixed-path attribution | N09, N12 and N19. Signed funding, cost, risk-weighted return, support and symbol capital-time share use the same booked cohort. |
| B06, behavioral parity | N17/N18, frozen main projection with capture on and off, and the full preexisting P1-A regression suite. The retained independent P1-A opening-budget probe gives supplemental coverage. |
| B07, qualification and failure | N14/N16, CLI pinned scenarios, PostgreSQL verified intake, mismatched identity and pins, changed trade/funding/mark rows, plus the inherited P1-A row, iterator, funding and timeout tests. |
| B08, publication | N16/N20 and clarification tests below. Base hashes, exact row order, strict JSON, manifest-last and explicit rejected or unavailable output are checked. |
| B09, resources and governance | [Matrix runner](../../tools/benchmark_p1b.py) and [high-churn runner](../../tools/benchmark_p1b_churn.py). See the acceptance record for actual results and limitations. |

## Final owner clarifications

| ID | Retained evidence |
| --- | --- |
| B01, optional protections | `test_b01_preserves_signal_admission` checks the audited entry validator in both modes. `test_b01_optional_values_in_downstream_stop_or_end_fixture` isolates each existing downstream path and observes null target, distance and expiry with STOP and terminal END. |
| B02, selected trigger versus execution | `test_b02_chosen_trade_trigger_threshold_observation_and_prices` distinguishes gap target, gap stop and inferred stop across both modes, including slipped execution. N07 and N17–N18 cover mark opening and mark/trade adverse references. N13 covers missing timing and supporting price. |
| B03, failure isolation and reset | `test_b03_failure_isolation_and_repeated_runs` injects capture, aggregation and reconciliation faults, compares booked results and reruns the same engine. `test_b03_optional_publication_failure_preserves_artifact_bytes` injects serialization, checksum and second-install faults, and verifies preserved base bytes and unavailable status. |
| B04, JSON status and nullability | N13, N14, N16, N20, `test_b04_partial_publication_keeps_known_finances_and_empty_affected_fields` and `test_cli_diagnostics_require_an_output_directory_before_replay` cover opt-in field shapes, valid zero, absent observations, partial, rejected, diagnostic integrity failure and intake-only. The real bound intake uses the flag while forbidding strategy callbacks. |

## Independent review of PR #24

| ID | Retained assertion | Verified outcome |
| --- | --- | --- |
| R01 | `test_b03_failure_isolation_and_repeated_runs` in trade and mark modes | Injects capture, aggregation, trade reconciliation and portfolio reconciliation failures. The failed observer is released before any further replay. The unavailable report retains the base artifact bytes. Subsequent disabled and enabled runs on the same engine reproduce their prior results. |
| R02 | `test_r02_nonfinite_excursion_bounds_are_partial_and_serialize` in trade and mark modes | The `1e308` candle leaves an 80 USDT booked target profit. The finite lower cash and R bounds, observed price bounds, adverse excursion and held close remain available. The affected upper endpoints are empty and counted in portfolio and group support. A separate case overflows R alone and retains finite cash. Both cases publish deterministic, finite partial sidecars. |

The tests reproduced both findings at `50f75960f4becf65578df81d2383cafcd5588219`. The [review verification record](P1B_PER_TRADE_DIAGNOSTICS_ACCEPTANCE.md#independent-review-follow-up) gives the tested fix revision and rerun results.

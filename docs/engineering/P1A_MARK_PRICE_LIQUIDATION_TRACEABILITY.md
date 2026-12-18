# P1-A requirement traceability

P1-A and the tested F04 remediation are merged and locally verified at `7ff76f0b06ee9a71fb6ca880b85ca29a7ff90550`. The owner reports 882 tests passed, zero skipped, Ruff clean and MyPy clean across 138 source files after merging PR #22 at 13:17 UTC on 2026-12-17. [Post-merge verification](P1A_MARK_PRICE_LIQUIDATION_ACCEPTANCE.md#post-merge-verification)

The scenario rows identify the executable assertion and the outcome it verifies. The group rows identify the corresponding requirements and any narrower evidence or unexecuted subcase. See the [acceptance report](P1A_MARK_PRICE_LIQUIDATION_ACCEPTANCE.md) for run status, benchmark thresholds and outstanding qualification.

- [Mark engine](../../tests/test_backtest_mark_liquidation.py)
- [Scenario assertions](../../tests/test_p1a_trace_scenarios.py)
- [Admission assertions](../../tests/test_p1a_admission_followup.py)
- [Mark data and disposable PostgreSQL integration](../../tests/test_backtest_mark_data.py), including `test_bound_postgres_intake_and_replay_rejects_changed_input`
- [Funding and publication regressions](../../tests/test_funding_settlements.py)
- [Manifest version-dispatch assertions](../../tests/test_p1a_manifest_compatibility.py) and [retained v2 fixture](../../tests/fixtures/p1a_manifest_v2/README.md)
- [Approved-base probe](P1A_MARK_PRICE_LIQUIDATION_SPECIFICATION.md#appendix-a-executable-baseline-reproduction)
- [Independent reviewer probe and oracle](../../tests/p1a_probes/opening_budget_review.py), executable with `python -m tests.p1a_probes.opening_budget_review`
- [Post-merge differential evidence and scope](evidence/2026-12-18_p1a_differential_review.md)

## Approved scenarios

| Scenario | Retained assertion | Verified outcome |
| --- | --- | --- |
| A01 | Scenario assertions `test_exit_scenarios[A01]` | No exit at the decision bar, opening and final fees, END cash. |
| A02 | Mark engine `test_liquidation_uses_mark_crossing[A02]`; Admission assertions `test_mark_report_scenarios[A29]` | Mark-only long liquidation, trade fill 80, fees 1.80 and equity 958.20. |
| A03 | Mark engine `test_liquidation_uses_mark_crossing[A03]` | Trade excursion alone does not liquidate. END and equity 999.60. |
| A04 | Scenario assertions `test_exit_scenarios[A04]` | Trade stop at 65, funding, fees and equity. |
| A05 | Scenario assertions `test_exit_scenarios[A05]` | Trade-through target at 120 with maker fees. |
| A06 | Scenario assertions `test_exit_scenarios[A06-through]` and `[A06-touch]` | Target equality with both settings. |
| A07 | Scenario assertions `test_exit_scenarios[A07]` | Inclusive mark barrier. Trade proxy is 80. |
| A08 | Scenario assertions `test_exit_scenarios[A08]` | Stop wins competing adverse cash outcomes. |
| A09 | Scenario assertions `test_exit_scenarios[A09]` | Liquidation wins opposing adverse cash outcomes. |
| A10 | Scenario assertions `test_exit_scenarios[A10]` | Liquidation precedes the intrabar target. |
| A11 | Scenario assertions `test_exit_scenarios[A11]` | Stop precedes the intrabar target. |
| A12 | Scenario assertions `test_exit_scenarios[A12]` | Mark-open liquidation precedes the later trade stop. |
| A13 | Scenario assertions `test_exit_scenarios[A13]` | Stop gap fills at trade open. |
| A14 | Scenario assertions `test_exit_scenarios[A14]` | Resting target wins at open, before later adverse ranges. |
| A15 | Scenario assertions `test_exit_scenarios[A15]`; Mark engine `test_immediate_liquidation_still_reserves_slot` | Entry-bar opening liquidation and capacity retained through the batch. |
| A16 | Scenario assertions `test_exit_scenarios[A16]`; Scenario assertions `test_intrabar_close_does_not_release_entry_slot` | Entry-bar intrabar liquidation and no slot release for the opening batch. |
| A17 | Mark engine `test_liquidation_uses_mark_crossing[A17]` | Mark-only short liquidation, trade fill 120, fees 2.60 and equity 957.40. |
| A18 | Mark engine `test_liquidation_uses_mark_crossing[A18]` | Trade excursion alone does not liquidate. END and equity 999.60. |
| A19 | Mark data `test_missing_or_invalid_marks_exclude_entire_symbol`, leading fixture | Missing first executable mark excludes the symbol. |
| A20 | Mark data `test_missing_or_invalid_marks_exclude_entire_symbol`, off-grid fixture | One-millisecond key drift excludes the symbol. |
| A21 | Scenario assertions `test_A51_preflight_excludes_and_disappearance_fails_closed`; Admission assertions `test_mark_report_scenarios[A24]` | Exact internal gap [2h, 3h) relative to the requested start. |
| A22 | Mark data `test_missing_or_invalid_marks_exclude_entire_symbol`, OHLC variants | Inverted range, NaN, infinity, zero and negative prices. |
| A23 | Admission assertions `test_mark_report_scenarios[A23]` | Both trade-qualified, no marks, exit 2, manifest only, no funding read or callback. |
| A24 | Admission assertions `test_mark_report_scenarios[A24]` | Only A replays or enters the benchmark. B's gap excludes it. A END at 999.60. |
| A25 | Scenario assertions `test_historical_trade_exit[A25]`; approved-base probe | Legacy trade liquidation at 70, fees 1.60, equity 938.40. |
| A26 | Scenario assertions `test_four_hour_funding_clock[A26]`; Mark engine `test_known_open_exit_uses_boundary_funding_once_and_no_later_funding` | Opening settlement charged once, later excluded, exact amount 0.182. |
| A27 | Scenario assertions `test_A27_liquidation_cap_applies_to_raw_and_all_variations` | Raw and all sensitivity variants cap at margin; fee and funding reconciliation. |
| A28 | Scenario assertions `test_intrabar_close_does_not_release_entry_slot` | Carried and simultaneously pending cases. B is rejected at cap. |
| A29 | Admission assertions `test_mark_report_scenarios[A29]`; PostgreSQL repeat | Fresh A02 executions share deterministic digests and identical financial artifact bytes. |
| A30 | Admission assertions `test_mark_report_scenarios[A30]` | Only mark high changes, content hash differs, configuration and financial artifacts stay equal. |
| A31 | Scenario assertions `test_historical_trade_exit[A31]`; PostgreSQL trade control | Legacy END and equity 999.60; no mark SQL. |
| A32 | Scenario assertions `test_exit_scenarios[A32]` | Opening stop is worse than the capped liquidation candidate. |
| A33 | Mark engine `test_open_all_eligible_exits_compare_raw_cash_and_stress_is_unbooked`, long | Opening target competitor, gain flags and raw/price/cost/joint economics. |
| A34 | Scenario assertions `test_four_hour_funding_clock`, A34 long and short | Signed exact and estimated settlement amounts and provenance. |
| A35 | Scenario assertions `test_A35_open_beyond_stop_rejects_new_entry` | Invalid protection at next open. No fill, fee or mark exit. |
| A36 | Scenario assertions `test_exit_scenarios[A36-expiry]` and `[A36-end]` | Expiry and END at the same modeled close. |
| A37 | Scenario assertions `test_A37_independent_range_and_funding_perturbations`; approved-base probe | Range, settlement, and combined perturbations keep B at 1.99860 in mark mode. Historical leak reproduced. |
| A38 | Scenario assertions `test_exit_scenarios[A38]` | Opening gap stop with single application of modeled slippage. |
| A39 | Scenario assertions `test_exit_scenarios[A39]` | Short opening liquidation and trade-open fill. |
| A40 | Scenario assertions `test_four_hour_funding_clock[A40]` | Immediate new fill excludes that opening settlement. |
| A41 | Mark engine `test_open_all_eligible_exits_compare_raw_cash_and_stress_is_unbooked`, short | Opening target competitor, signed divergence, gains and raw/stress cash. |
| A42 | Scenario assertions `test_single_liquidation_profit_condition_blocks[A42-net-only]` | Funding credit sets the net-profit gate alone. |
| A43 | Scenario assertions `test_single_liquidation_profit_condition_blocks[A43-price-only]` | Positive price proxy sets the price-profit gate alone despite a net loss. |
| A44 | Scenario assertions `test_A44_zero_liquidation_rate_has_no_cost_uplift` | Fee-only uplift is zero, adverse price stress is retained and profit flags are clear. |
| A45 | Scenario assertions `test_carried_equity_scenarios[A45]` | Adverse carried long gap reduces B size to 1.91460. |
| A46 | Scenario assertions `test_carried_equity_scenarios[A46]` | Favorable carried gap confers no opening sizing credit. |
| A47 | Scenario assertions `test_A47_multiple_carried_positions_and_ranked_entries` | Two carries, opposite gap handling, priority and earlier entry fee. |
| A48 | Scenario assertions `test_carried_equity_scenarios[A48]` | Opening exact funding and liquidation fee reduce B size. |
| A49 | Scenario assertions `test_carried_equity_scenarios[A49]` | Capped settlement preserves the adverse trade-open budget bound. |
| A50 | Scenario assertions `test_carried_equity_scenarios[A50]` | Carried margin retained through B's scaling. |
| A51 | Scenario assertions `test_A51_preflight_excludes_and_disappearance_fails_closed` | Whole-symbol preflight exclusion and injected loss of an admitted mark abort. |
| A52 | Scenario assertions `test_carried_equity_scenarios[A52]` | Known profitable target does not increase same-batch budget. |
| A53 | Scenario assertions `test_carried_equity_scenarios[A53]` | Adverse carried short gap mirrors A45. |
| A54 | Mark engine `test_immediate_liquidation_still_reserves_slot` | A immediate liquidation holds the only slot. |
| A55 | Mark engine `test_new_open_liquidation_debits_later_eligible_entry`, long 65/65 | Same-opening loss reduces B quantity to 1.99560. |
| A56 | Mark engine `test_new_open_liquidation_debits_later_eligible_entry`, short 135/135 | Short mirror of the same-opening loss case. |
| A57 | Mark engine `test_new_open_liquidation_debits_later_eligible_entry`, long 97/99 | Margin scaling keeps A's reservation and the lower budget. |
| A58 | Mark engine `test_new_open_liquidation_debits_later_eligible_entry`, 1% slip | A's slippage and booked loss affect B once. |
| A59 | Mark engine `test_known_opening_slippage_debits_next_entry_without_immediate_liquidation` | Opening slippage alone is a provisional debit. B quantity 1.995596. |

## Verification groups

| Group | Requirements | Executed evidence | Evidence limits and blockers |
| --- | --- | --- | --- |
| T1 | R03–R05, R07 | A01–A07, A11, A17–A18, A25 and A31 above. The approved-base probe reproduced both false negatives and both false positives. The resting target equality is a separate T1 scenario. | The legacy probe runs the public engine against the approved application base. |
| T2 | R04–R08 | A08–A16, A26–A28, A32–A33 and A35–A40 above. `test_exit_scenarios[T2-exact-adverse-tie]` forces the same stop and proxy, fees and raw cash. The full suite includes engine, position-cap and paper comparisons. | The comparison is a modeled cash tie; exchange fills are outside verification. |
| T3 | R01–R03, R08–R09 | A19–A24 and A30–A31 and `test_t3_postgres_executable_lifetime_boundaries`. The real bound runner checked listing at grid ±1 ms, delivery at and before the requested end, unknown metadata, a missing executable mark, and trade-only warmup. Both cases assert executable windows, raw and matched row counts, rejection reasons, callback scope, and manifest cohort. | The fixture exercises synthetic exchange metadata on disposable PostgreSQL. |
| T4 | R01–R03, R08–R10 | PostgreSQL intake, composite-key duplicate rejection, timeframe and half-open timestamp filtering, funding network filtering, missing relation SQLSTATE 42P01 and timeout. `test_mark_report_scenarios[T4-strict-funding-cohort]` excludes a mark-qualified symbol before replay. The performance harness exercises multi-chunk SQL and retains EXPLAIN output. | The strict-funding cohort is a synthetic CLI fixture. The missing relation is isolated with a transaction-local search path. |
| T5 | R05, R06, R08 | A26, A34, A40, A42–A43 and A48–A49, and `test_funding_settlements.py`. Tests assert raw endpoints, signed exact and estimated payments, strict coverage conflicts, event source/counters, and the chosen booking once. | Coverage and engine fixtures use synthetic settlement evidence. |
| T6 | R03, R09, R10 | A23–A24 and A29–A31, `test_t6_mark_fields_change_digest_even_for_excluded_history`, the publication and digest regressions, and the explicit v2/v3 consumer assertions. The consumer checks retained artifact bytes, shared manifest values, the historical trade CSV columns, normalized input identity, equity bytes, and unsupported versions. Its v3 mark case reads trigger, execution, sensitivity and provenance as distinct fields. | The repository’s CLI writes reports. The version-dispatch consumer is a test fixture. |
| T7 | R01, R02, R10, D7 | Run matrix, worker samples, queries, EXPLAIN, row counts and timings in the acceptance report. The integrated representative probe records separate extraction, validation, admission, sensitivity, hashing and publication measurements. | The original matched harness used combined loader and replay phases. The finer split comes from one instrumented representative sample. [Integrated phase timings](evidence/p1a_final_verification.md#benchmark-equivalence-and-phase-measurements) |
| T8 | R01–R10 | Baseline Appendix A, complete test and static checks, independent seed-1457 probe, traceability table, local merge closeout and open qualifications in the acceptance report. | Protected holdout, venue coverage, economic qualification and production qualification remain separate. |
| T9 | R04–R06, R08–R10, D3 | A02, A27, A33, A41–A44. `test_missing_sensitivity_is_an_independent_block` tests absent and nonfinite evidence. `test_nonconservative_sensitivity_is_an_independent_block` exercises a stressed net more favorable than raw with an unusually large modeled fee. The ordinary A44 control has neither sensitivity block. | Engineering-only and exploratory labels remain present as separate policy reasons. |
| T10 | R04–R08, D4 | A28, A37, A40 and A45–A59, `test_t10_mark_open_skips_quantity_below_minimum_notional`, and the independent 200-case opening-budget probe. The baseline probe retains the historical trade behavior. | A51 runtime integrity loss is injected after preflight; it does not represent an observed venue outage. |
| T11 | R01–R03, R09–R10, D2 | `test_t11_unauthorized_admission_never_opens_a_database`, real PostgreSQL identity and pin probes, same-name address mismatch, substitute record, trade/funding/mark mutations, nonexecuting intake, direct claim rejection, and direct caller mutation after admission. | Trade/mark tables lack per-row network labels. Mixed venue price history cannot be independently certified by replay; approved segregation and external provenance remain required. |
| T12 | R01–R03, R09–R10, D7 | Direct and CLI exact row boundary, exact-limit synthetic query sentinel, zero mark reads above limit, lazy iteration and diagnostics with false sizes, two-million missing range, real timeout SQLSTATE 57014, PG trade-mode zero mark SQL, bounded funding candidate tests, and the matched benchmark rerun. | The SQL timeout test verifies the actual 30 s setting and uses a 400 ms transaction-local test deadline to trigger the real PostgreSQL cancellation. |

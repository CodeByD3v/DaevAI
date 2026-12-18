# P1-A Mark-Price Liquidation Acceptance

**Status** P1-A and the tested F04 remediation are merged and locally verified. Venue, economic and production qualification remain open.

## Post-merge verification

PR #22 merged at `7ff76f0b06ee9a71fb6ca880b85ca29a7ff90550` on 2026-12-17 at 13:17:42 UTC. The owner reports 882 tests passed, zero skipped, Ruff clean and MyPy clean across 138 source files on that merge revision. The integrated pre-merge runs, their exact commands and the nine D7 measurements remain recorded below and in their original evidence files. [Merged PR](https://github.com/CodeByD3v/DaevAI/pull/22) · [Integrated verification evidence](evidence/p1a_final_verification.md)

The last documented deployment is the owner-reported server revision `d20e82d84e3b85446ea87f8e49685213eb8c305b`, activated on 2026-12-11 at 16:05 UTC. [Server evidence](evidence/2026-12-14_f05_server_operational_evidence.md)

Conservative liquidation modeling changes preconditions, timing and the cash outcome of individual exits. Those exits can change position sizing, later exposure, fees and the rest of the portfolio path. Aggregate returns may therefore move in either direction. [Differential evidence](evidence/2026-12-18_p1a_differential_review.md)

## Approved scope and revisions

The [approved P1-A specification](P1A_MARK_PRICE_LIQUIDATION_SPECIFICATION.md) is committed at `c0121ced6b7bb74b87e5edb72436449579be75c6`. The final approval covers D1–D7, the same-opening loss correction in §5.5 and the bounded digest intake in §4.5. The verified application base is `3e9332d1391906939add97336a71677ab7138482`. Merged PR #19 was still the latest `main` merge at the start of implementation. The implementation is `8bff706f824c9f3f839c7482a35acc52c90a83f3` on `codex/p1a-mark-price-liquidation`.

Mark is the CLI default. The historical trade mode remains explicitly selectable and is the existing Python default. For mark mode, the database runner uses a read-only, identity-bound intake and compares two owner-controlled pins before strategy callbacks. Raw Python `MarkHistory` remains engineering-only. The async Python runner supports bound replay against a verified database, including an authorized extract loaded into that database. This package adds no independent venue extractor, migrations, paper execution or deployment behavior.

## Expected and actual behavior

| Approved contract | Observed implementation and evidence |
| --- | --- |
| Worsening mark range triggers liquidation independently of trade OHLC | The engine consumes admitted aligned marks. A02 and A17 liquidate at their trade proxy. A03 and A18 stay open through their decision bar. Stop and target remain trade-domain. |
| Opening outcomes precede range outcomes, and only the approved candidates are compared | A12 and A14 respect the opening event. A08 and A09 each select the worse adverse cash outcome even though the winning reason differs. A33 and A41 compare all simultaneous opening candidates, including eligible targets. A10 and A11 preserve adverse-before-target intrabar. |
| Causal opening budget, including earlier irrevocable opening losses and funded boundaries | Opening uses cash through the previous completed boundary, trade opens, last completed carry valuations, and known opening exit cash. New entries retain slot and margin reservations through the batch. Immediate loss and fee cash and unrealized opening slippage reduce subsequent sizing once under the provisional bound. Booking uses the actual entry and exit ledger entries. |
| Coverage before callbacks with no live marks or missing-bar fallback | The bounded loader reads stored historical mark OHLC and excludes malformed, missing, off-grid or unsupported symbol inputs. Warmup uses trade candles. The guard rejects more than 2,000,000 expected marks before loading them. Faulty admitted stream keys fail closed. |
| Scoped non-executing intake, verified replay, deterministic artifacts | The disposable PostgreSQL CLI test produced only an intake manifest with zero strategy callbacks. Pinned replay reproduced both digests and all deterministic artifact bytes. Wrong connected identity, independent scope-pin drift, substituted evidence and isolated trade, funding and mark mutations failed admission. |
| Report execution uncertainty without converting modeled gains to qualifying evidence | Version 3 appends fixed-header trade columns. Raw price reference, mark trigger, timing uncertainty, recorded ambiguity, divergence and stress results are separate fields. Positive raw liquidation price or net gains set the research block. The matched stress cases leave raw ledger and equity unchanged. |

### Numerical reconciliation

Amounts are in USDT. Each long/short divergence fixture starts at 1,000 with quantity 2. Following the table, `raw net` on a liquidation is the expected final equity minus initial equity.

| Scenario | Expected | Actual |
| --- | --- | --- |
| A02 mark-only long | Liquidate at raw trade 80, fees 1.80, equity 958.20 | 80, 1.80, 958.20 |
| A03 trade-only long | No false liquidation, later END at 100, equity 999.60 | END at 100, 999.60 |
| A17 mark-only short | Liquidate at raw trade 120, fees 2.60, equity 957.40 | 120, 2.60, 957.40 |
| A18 trade-only short | No false liquidation, later END at 100, equity 999.60 | END at 100, 999.60 |
| A08/A09 most adverse intrabar outcome | Stop at 65, equity 929.67. With tighter stop, liquidation at proxy 80, equity 958.20 | Same reasons, references and equity |
| A26/A48 boundary funding | A pays 0.182 once, closing equity 977.818. With B present, B quantity 1.955636 and final equity 977.4268728 | 0.182 once, 977.818, 1.955636 and 977.4268728 |
| A33 opening liquidation versus target | Raw +37.40, price −63.58, fee +36.20, joint −64.27. Raw equity 1037.40, qualifying-use block | +37.40, −63.58, +36.20, −64.27, 1037.40, blocked |
| A41 short opening comparison | Raw +38.20, price −64.82, fee +37.40, joint −66.13. Raw equity 1038.20, qualifying-use block | +38.20, −64.82, +37.40, −66.13, 1038.20, blocked |
| A42 funded credit | Raw proxy price 0, net +0.80 and equity 1000.80. Net-profit gate alone | 0, +0.80, 1000.80. One exact 3.00 credit, net-profit block independently present |
| A43 funded debit | Raw proxy price +4.00, net −1.24 and equity 998.76. Price-profit gate alone | +4.00, −1.24, 998.76. One exact 3.00 debit, price-profit block independently present |
| A44 zero liquidation fee | Raw −40.20, price −60.20, cost −40.20, joint −60.20. Equity 959.80 | All four net values and equity matched. Neither profit nor sensitivity blocked this control |
| A37 later low moves 95 → 89 | Mark-mode B quantity 1.99860 both times | 1.99860, 1.99860 |
| A45/A46 opening gap | Adverse long gap reduces B to 1.91460. Favorable gap keeps B at 1.99860 | 1.91460, 1.99860 |
| A47 opposing carries and ranked B/D | B 1.91320098, D 1.912818339804, final 996.4357761360392 | 1.91320098, 1.912818339804, 996.4357761360391 |
| A49/A50 opening cap and ordinary margin pressure | A49 B 2.364685714286, final 932.860396190476. A50 B 4.59030, final 994.4152733333 | 2.364685714286 and 932.860396190476. 4.59030 and 994.4152733333 |
| A52 target known at open | B 1.99960, final 1039.28008 | 1.99960, 1039.28008 |
| A54 slot held after immediate exit | B skipped, equity 997.80 | `max_positions` skip, 997.80 |
| A55/A56 immediate A liquidation and eligible B | B 1.99560 in both directions. Final 997.40088 | 1.99560 both ways, 997.40088 |
| A57 margin retained and known exit fee debited | B 5.83770, final 973.1657933333 | 5.83770, 973.1657933333 |
| A58 opening slippage and immediate liquidation | B 1.991596, final 991.4164888. Entry slippage not double charged | 1.991596, 991.4164888 |
| A59 opening slippage without liquidation | B 1.995596, final 991.2096888 | 1.995596, 991.2096888 |

The approved-base red run of `tests/test_backtest_mark_liquidation.py` exercised the historical path and failed all nine initial cases. It missed both mark-only liquidations, returned both false trade-only liquidations, and closed the four immediate-entry A positions at END. The baseline sizing reproduction in §3 changed B from 1.99860 to 1.85734 when only the later low changed. The red fixture that also perturbs a later settlement yielded 1.84334 for that second entry. Both decision inputs are now out of the opening clock in mark mode. Explicit trade compatibility preserves baseline behavior.

The supplemental synthetic assertions are retained in [the scenario suite](../../tests/test_p1a_trace_scenarios.py). The approved-base probe also reran from the specification appendix. It reproduced the four historical trade/mark divergences and B's size change from 1.99860 to 1.85734 when only A's later low moved. The mark-mode tests independently perturb price range and funding and keep B at 1.99860 in each case.

## Requirement-to-verification record

The [traceability record](P1A_MARK_PRICE_LIQUIDATION_TRACEABILITY.md) identifies a retained executable assertion for each of A01–A59. Its T1–T12 rows map requirements to evidence and name the unexecuted subcases.

| Follow-up | Result |
| --- | --- |
| T11 admission and input binding | Configured host, port, database and network mismatches, unauthorized warmup and read bounds, the inclusive right funding pad, leading funding pad, unclosed ending and mismatched source/scope failed before constructing a database reader. In PostgreSQL, a same-name connection with a mismatched server address failed before schema or history reads. A wrong scope pin with the correct content pin, an evidence substitution and three independent input mutations each failed before callbacks and produced only a rejected manifest. The funding query excluded the co-located testnet settlement. Source attestation, database and digest binding, and independent venue verification are recorded separately. |
| T9 independent research blocks | A42 and A43 each triggered the profit block through only one flag. A44 cleared the profit and sensitivity gates with a zero fee uplift. Missing and nonfinite sensitivity separately triggered the unavailable block. A modeled fee of 110% made the price-stressed net −4.20 more favorable than raw −6.20 and triggered only the nonconservative sensitivity condition. Synthetic input and exploratory funding labels remained separate in every case. |
| T12 rows and diagnostics | Both public paths calculate the 2,000,000 boundary before reading marks. At 2,000,001, the direct trap saw no mapping access and the CLI trap saw no mark query or downstream funding read. Lazy inputs stopped at the first unexpected/repeated key or the per-symbol expected-plus-one sentinel. Malformed and missing examples stopped at 20, with a separate total or lower-bound count. The empty selection issued zero mark queries. |
| T12 PostgreSQL timeout and legacy reads | The integration verified the 30 s transaction-local statement timeout and used a 400 ms local override under a lock to trigger PostgreSQL cancellation (SQLSTATE 57014). The CLI published only the `mark_history_unavailable` manifest. Explicit trade mode issued zero statements involving the mark table and reported zero mark rows. |
| Funding event resource policy | Compatibility mark mode rejects an interval that would produce more than 256 grid ticks in a full bar. A 1 ms interval would request 3.6 million ticks in 1h and 14.4 million in 4h. Every mark-mode funding window counts stored candidates and grid ticks before slicing, grid iteration or overlap suppression. Strict mode counts only stored exact candidates. The check keeps the `(after, cutoff]` clock and rejects the whole over-budget window. Trade mode uses the original uncapped path. The regression uses a three-millisecond window to verify that behavior with a small allocation. |

## Final integrated verification

PR #22 integrates `f462266db661851a5a09f8001f3b34629b57e9ee`, the main tip that merged PR #21. The integrated application, tests and phase probe were verified at `6db6233aaba8d316227b9dedf32aaad93412b2a8`. The original approved application base stays recorded separately. Git merged the roadmap and documents 11 and 13 while retaining the PR #20 state-key and operator changes and the PR #21 verification ledger, F03 and F15 dispositions, F05/F06 evidence and M01 diagnostic plan.

| Final criterion | Status | Result |
| --- | --- | --- |
| C01 / T3 lifetime coverage | PASS | Two disposable PostgreSQL cases exercised listing on either side of the grid, known and unknown delivery metadata, the half-open request boundary, mark gaps, trade-only warmup, rejected-symbol callback barriers and the published cohort. |
| C02 / T6 v2 and v3 readers | PASS | Seven tests exercised a retained v2 report and current v3 trade and mark reports, historical field meanings and hashes, and rejection of unsupported schemas. |
| C03 exact integrated verification | PASS | 882 collected. Standard suite 858 passed and 24 PostgreSQL opt-ins skipped. PostgreSQL-enabled suite 882 passed with zero skips. Both had zero failures. The independent 200-case probe, Ruff, MyPy, Git whitespace and link checks passed. |
| C04 latest main | PASS | The verified main SHA is an ancestor of the tested PR branch. The overlap was merged by Git. PR #20 and #21 changes remain present. |
| C05 performance applicability | PASS | Runtime and fixture equivalence support reuse of the nine passed numeric comparisons. A separate representative run captured the finer-grained phases and matched input, configuration, equity and trade hashes. |
| Owner merge approval at integrated verification | PENDING at the time | PR #22 later merged on 2026-12-17. |

The detailed record includes the exact commands, versions, skip classification, scope of the benchmark equivalence check and measured phase timings. [Final verification evidence](evidence/p1a_final_verification.md)

## Follow-up source verification before integration

The pre-integration follow-up application and test sources were verified at `e7d349a1092251286685562a7705c1f8ac707156` on December 17, 2026. The benchmark runtime is `a56c3eeee97320c7240223e49b58b3e9f327cd7d`. Its changed runtime file blobs match the integrated revision.

| Check | Executed result |
| --- | --- |
| Complete applicable suite | Fresh loopback PostgreSQL 18.6 migrated with `python -B -m alembic upgrade head`. Confirmed revision `d7e2b4f9a601`. With `DAEVAI_RUN_DB_TESTS=1` and a disposable `DATABASE_URL`, `python -B -m pytest -q -rs --tb=short -p no:cacheprovider` passed all 872 tests in 59.18 s, with zero skips or failures. |
| Independent opening budget | `python -B -m tests.p1a_probes.opening_budget_review` passed 200/200 seeded cases. |
| Approved-base reproduction | Appendix A ran from the approved application checkout and confirmed all four divergence controls and both historical B quantities, 1.99860 and 1.85734. |
| Ruff and MyPy | `python -B -m ruff check --no-cache .` passed. `python -B -m mypy --no-incremental --cache-dir <scratch> --explicit-package-bases .` found no issues across 136 source files. |
| Git whitespace | `git diff --check origin/main...HEAD` and the working-tree and staged diff checks completed without whitespace errors. |

## Initial implementation test and review results

Verification used Windows x64, Python 3.11.9, pytest 9.1.1, SQLAlchemy 2.1.5, asyncpg 0.32.0, Alembic 1.20.0, Ruff 0.17.1, MyPy 2.4.0 and PostgreSQL 18.6. All PostgreSQL checks used isolated loopback scratch instances at `d7e2b4f9a601`, with synthetic configuration values and properly prepared candle/trade partitions. No real venue or protected dataset was loaded.

| Check | Command or evidence | Result |
| --- | --- | --- |
| Fresh base | `python -m pytest --collect-only -q -p no:cacheprovider` and `python -m pytest -q -rs -p no:cacheprovider` before code changes | 745 collected. 725 passed, 20 opt-in PG skips, 0 failed. Fresh base Ruff/MyPy and whitespace passed. The original specification separately records 745/745 disposable PG on the same application base. |
| Implementation collection | `python -m pytest --collect-only -q -p no:cacheprovider` | 778 collected. |
| Standard suite | `python -m pytest -q -rs --tb=short -p no:cacheprovider` | 757 passed, 21 expected `DAEVAI_RUN_DB_TESTS=1` skips, 0 failed in 43.81 s. |
| Full PostgreSQL suite | After `alembic upgrade head`, `alembic current` and partition helpers, set `DATABASE_URL` to the isolated loopback cluster and `DAEVAI_RUN_DB_TESTS=1`. Run `python -m pytest -q -rs --tb=short -p no:cacheprovider`. | 778 passed, 0 skipped, 0 failed in 58.58 s. Intentionally invalid-source and digest-drift cases rejected inside the passing integration. |
| Static and whitespace | `python -m ruff check --no-cache .`, `python -m mypy --no-incremental --cache-dir <scratch> --explicit-package-bases .`, `git diff --check origin/main...HEAD` | Ruff clean, MyPy no issues across 132 source files, whitespace clean. |

An independent reviewer examined the implementation and executed a 200-case seeded randomized D4 comparison with separate cash arithmetic for both directions, immediate liquidation, leverage, slippage, fees and margin scaling. A's raw capped economics and B's resulting quantity and presence matched all 200 cases. The original seed 1457, draw order, oracle and assertions are retained in [the independent probe](../../tests/p1a_probes/opening_budget_review.py) and all 200 cases passed in the follow-up.

| Severity | Finding | Resolution |
| --- | --- | --- |
| High | An exact settlement with NaN rate passed the previous strict coverage classifier and could corrupt equity. A nonpositive fallback interval could also break or stall replay. | Mark admission checks finite stored rates, positive finite supplied settlement marks, finite assumed rate and positive integral interval. Booking checks finite funding charges. The independent reviewer rechecked rejection before strategy callbacks. |
| Medium | Unsupported Decimal values in direct Python mark input could pass structural checks and fail during the engine's exit arithmetic. | Direct OHLC values are checked as native numeric types during admission. Database decimals are normalized on the bounded read after SQL OHLC checks. SQLite-free synthetic direct tests and disposable PG tests exercise the two paths. |
| Medium | A misleading custom mapping could evade the original len-only assumption during key enumeration. | Enumeration now terminates on first repeated or unexpected key and never accumulates a set beyond the expected symbol scope. The expected-row cap applies before inspecting any mark mapping. |
| Medium | An invalid CLI date could raise an unhandled exception with exit code 1. | CLI dispatch turns invalid argument values into usage error 2. Independently reproduced after the fix. |
| Low | A matching provenance record and digests lacked an explicit machine-readable pin result in the manifest. | Version 3 records `dataset_pins_matched` as true, false or unevaluated. The PostgreSQL test exercises true and false. |

## Initial performance budget

The matched local benchmark uses `tools/benchmark_p1a.py` with a bound synthetic dataset and an empty, migrated loopback database. The base application is read from the specification worktree, whose runtime source matches `3e9332d`. The tool rotates legacy base, current trade and current mark subprocesses. Each shape has five measured passes per variant, following warm-up. It records worker-process peak RSS, query counts/plans, loaded rows and stage durations. The host reported Windows build 26300, 8 physical and 16 logical processors, and 15.2 GiB of RAM.

The 817-symbol workload completed across two sessions. Three measured rotations from December 14 were retained from the console, and two were completed on December 15 after a fresh warm-up on the same synthetic fixture. The evidence records the original samples at their emitted precision and the full telemetry from the resumed samples. Exploratory launcher-PID memory readings were excluded. [Benchmark evidence](evidence/p1a_replay_benchmark.json)

Run the following against the benchmark's dedicated empty cluster and an unused output path:

~~~powershell
python -B tools/benchmark_p1a.py --baseline <approved-base-checkout> --out <unused-local-path>
~~~

The representative benchmark finished with five measured runs per variant. It loaded 1,136,610 mark rows across 519 symbols in 13 mark SELECTs. The approved 40-symbol chunk limit gives `ceil(519 / 40) = 13`. Median runtime was 35.96 s on the original trade path, 33.68 s on changed trade and 50.46 s for mark mode. The changed-trade ratio was 93.6% of baseline and mark mode was 149.8% of changed trade. Maximum measured worker peak RSS was 585.1, 585.0 and 859.9 MiB respectively. Median mark fingerprint duration was 5.21 s, about 4.58 s per million marks and 10.3% of mark end-to-end time. These representative limits passed.

In the matched representative run, base and changed trade had identical normalized input hashes and identical equity CSV checksums. Both produced 430 trades and final equity 3,669.64486446223 on synthetic data. This is a financial compatibility check.

At 120 symbols the median incremental mark time was 14.25 s per million rows, compared with 14.77 s at 519 symbols, a 1.04× scaling ratio. Maximum mark-worker RSS was 301.2 MiB at 120 and 859.9 MiB at 519, equivalent to about 1,146 and 756 MiB per million mark rows respectively. Per-row worker RSS fell as the cohort grew. The incremental peak difference versus changed trade was 26.9 MiB at 120 symbols and 274.9 MiB at 519 symbols. Report both measures because the total worker peak and the difference between two workers' peaks describe different resource costs.

The table reports median / maximum real worker wall seconds, and the highest worker RSS in each variant.

| Workload | Base seconds | Trade seconds | Mark seconds | Peak RSS base / trade / mark (MiB) | Mark rows / SELECTs | Median mark hash (s) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 15 × 720 hourly | 0.88 / 1.11 | 0.83 / 0.94 | 1.13 / 1.16 | 82.1 / 82.4 / 82.9 | 10,800 / 1 | 0.070 |
| 15 × 2,190 four-hour | 1.79 / 2.02 | 1.70 / 1.75 | 2.35 / 2.53 | 104.7 / 105.1 / 105.5 | 32,850 / 1 | 0.176 |
| 120 × 2,190 four-hour | 8.79 / 8.96 | 8.48 / 8.74 | 12.23 / 12.63 | 273.5 / 274.3 / 301.2 | 262,800 / 3 | 1.22 |
| 519 × 2,190 four-hour | 35.96 / 45.24 | 33.68 / 40.27 | 50.46 / 53.08 | 585.1 / 585.0 / 859.9 | 1,136,610 / 13 | 5.21 |
| 817 × 2,190 four-hour | 55.25 / 69.94 | 51.51 / 51.97 | 76.71 / 96.47 | 844.3 / 845.1 / 1,272.4 | 1,789,230 / 21 | 7.69 (two resumed samples) |

At stress scale, mark mode used 427.3 MiB more peak RSS than changed trade, within the approved 480 MiB limit. The resumed runs each matched 1,789,230 marks and used 21 mark SELECTs. For all shapes the observed mark SELECT count equaled the required ceiling of one SELECT per group of up to 40 symbols. PostgreSQL EXPLAIN shows that both timeframes use the existing mark-price primary-key index.

In a separate 519-symbol sparse probe, a temporary fixture view omitted the first mark for 11 symbols and introduced one deliberately off-grid record for another. The loader excluded all 12 affected symbols, admitted 507, and read 1,136,600 raw marks through 13 mark SELECTs. The off-grid symbol recorded the invalid timestamp, a bounded overflow and a resulting trailing gap. Trade load took 15.224 s and mark load plus qualification took 10.979 s.

A separately instrumented representative intake counted 283,050,394 canonical bytes across 1,151,142 trade candles, 569,862 funding observations and 1,136,610 marks. The marks contributed 125,628,159 bytes. Trade reads took 16.08 s and trade validation took 0.73 s. Mark reads took 9.57 s and mark validation and alignment took 1.63 s. Funding load took 4.90 s. The byte meter was supplemental to the approved end-to-end measurements. The raw benchmark evidence records replay and publication timings for the resumed stress and smaller workloads.

## Follow-up performance

The same harness reran the small, 15-symbol scale, 120-symbol scale, representative and stress shapes using strict funding and the original synthetic fixture. Each variant finished five measured cold subprocesses after one warm-up. The database ran on Windows build 26300 with 8 physical cores, 16 logical processors and 15.2 GiB of RAM using Python 3.11.9 and PostgreSQL 18.6. The retained evidence contains unrounded worker times, peak RSS, query counts and plans, row counts, phase samples and artifact digests. [Follow-up benchmark evidence](evidence/p1a_followup_benchmark.json)

| Workload | Base median / max s | Trade median / max s | Mark median / max s | Max RSS base / trade / mark MiB | Mark rows / SELECTs | Median mark hash s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
+| 15 × 720 hourly | 0.62 / 0.69 | 0.51 / 0.66 | 0.49 / 0.59 | 82.3 / 82.4 / 83.0 | 10,800 / 1 | 0.025 |
| 15 × 2,190 four-hour | 1.38 / 1.52 | 1.32 / 1.51 | 1.84 / 2.04 | 104.6 / 105.2 / 105.6 | 32,850 / 1 | 0.128 |
| 120 × 2,190 four-hour | 8.63 / 8.97 | 7.70 / 8.34 | 11.22 / 12.32 | 273.6 / 274.4 / 301.4 | 262,800 / 3 | 1.003 |
| 519 × 2,190 four-hour | 31.27 / 41.20 | 29.15 / 32.14 | 41.15 / 61.92 | 584.9 / 585.8 / 860.3 | 1,136,610 / 13 | 4.039 |
| 817 × 2,190 four-hour | 47.36 / 55.42 | 49.33 / 53.46 | 69.40 / 74.82 | 844.9 / 845.2 / 1272.4 | 1,789,230 / 21 | 6.524 |

| Approved D7 comparison | Measured | Limit |
| --- | ---: | ---: |
| Representative trade runtime vs base | 93.2% | 110% |
| Representative trade extra peak RSS vs base | 0.9 MiB | 32 MiB |
| Representative mark runtime vs trade | 141.1% | 225% |
| Representative mark extra peak RSS vs trade | 274.5 MiB | 320 MiB |
| Stress mark extra peak RSS vs trade | 427.2 MiB | 480 MiB |
| Representative incremental mark hashing | 3.55 s per million mark rows | 5.00 s per million |
| Representative mark hashing share | 9.8% | 25% |
| 519 vs 120 incremental mark time per row | 0.79× | 1.50× |
| 519 vs 120 peak mark-worker RSS per row | 0.66× | 1.50× |

All nine quantitative comparisons met their approved limits. Each shape used at most one mark SELECT per 40 symbols, and explicit trade mode used zero. Matched baseline and changed-trade runs had equal normalized input digests, equity CSV checksums, trade counts and final equity across all five shapes. The representative trade result stayed at 430 trades and 3,669.644864462226 USDT on the synthetic fixture. Within each variant and shape, measured copies reproduced their own hashes and financial artifact bytes.

The [sparse probe](../../tests/p1a_probes/sparse_mark_benchmark.py) reran on 519 symbols using a temporary PostgreSQL view. It retained 507 symbols and excluded 12. It read 1,136,600 raw marks through 13 SELECTs. The off-grid symbol reached its 2,191-row sentinel, reported a lower-bound count and retained one invalid timestamp and one trailing gap in diagnostics. Trade load took 15.52 s and mark load with qualification took 11.11 s.

The harness measures loading and qualification together and includes sensitivity in replay time. The initial byte-meter results remain the recorded measurement of canonical input size. Brief verification commands overlapped some early benchmark measurements. Early manifests identify the pre-commit dirty checkout, and the evidence records the matching runtime blobs used throughout. The D7 limits used the measured samples as emitted.

## Qualification and rollback

| Gate | Status |
| --- | --- |
| Local P1-A code behavior and tested F04 remediation | **Merged and locally verified.** The measured threshold outcomes are recorded in the performance sections. |
| Venue-data qualification | **Open.** ASTSUSDT remains **UNVERIFIED**. F06 full funding and venue qualification and F07 historical coverage inventory remain open. |
| Economic research qualification | **Open.** The sensitivity results describe fixed replayed trades. Economic evaluation and the prospective holdout follow separate doc 12 qualification. F12 immutable snapshots remain open under P1-D. |
| Account isolation and collector memory | **Open.** F03 full account isolation stays under P2-A. M01 remains an open collector memory investigation. |
| Production and execution parity | **Open.** F05 production restore, rollback and ARM resource qualification and F10 / P3-A paper and backtest parity remain open. Other unresolved findings stay with their assigned packages. |

For historical financial comparisons use `--liquidation-source trade`. For original version 2 output use the pinned baseline in a fresh output directory. Local comparisons can use an approved checkout of the base. Production rollback retains its separate F05 qualification. [Runbook](../RUNBOOK.md#p1-a-historical-replay-on-a-research-database)

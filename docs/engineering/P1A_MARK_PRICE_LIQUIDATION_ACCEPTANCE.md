# P1-A Mark-Price Liquidation Acceptance

**Status** Local code acceptance passed on synthetic and disposable PostgreSQL inputs, including the approved D7 performance limits. Final owner acceptance review is required before merging.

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
| Scoped non-executing intake, verified replay, deterministic artifacts | The disposable PostgreSQL CLI test showed intake with zero strategy callbacks and only a manifest. The same pinned data replayed with the intake digests. Mutating one valid mark row changed the digest, failed admission and produced a rejected manifest without performance artifacts. |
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

The automated suite covers the core examples above. Supplemental synthetic assertions ran the specification's A01, A04–A14, A32, A47–A50 and A52 outcomes against the implementation using the fixture helper in `tests/test_backtest_mark_liquidation.py`, with separately supplied expected cash values and directions. Their expected and actual cash outcomes matched within floating-point precision. The entire specification matrix is a coverage plan. The listed fixture executions and independent review give evidence for the individual cases and invariants they exercise.

## Requirement-to-verification record

| Group | Scope and evidence |
| --- | --- |
| T1 | R03–R05 and R07. Four divergence cases, two directions, original red evidence, and unchanged existing trade replay tests. |
| T2 | R04–R08. Opening priority, adverse-first intrabar, two different adverse winners, target touch, expiry/end, opening reservations and raw ledger. Core assertions and supplemental numeric probes. |
| T3 | R01–R03 and R08–R09. Missing edges, malformed OHLC, duplicate and off-grid rows, empty and undersized history, mode validation and the existing trade-coverage/listing tests. |
| T4 | R01–R03 and R08–R10. The disposable PG test passed real range and timeframe reads, synthetic dataset binding, admitted replay and changed-row rejection. Existing partition, mark ingestion, storage and funding integration tests passed. |
| T5 | R05, R06 and R08. Boundary exact charge and exclusion of later funding for a known opening exit. Perturbing a later settlement left entry quantity unchanged. Existing strict-settlement and estimated-price tests passed. Nonfinite settlement rate/price rejects before callbacks. |
| T6 | R03, R09 and R10. Existing CLI/manifest suite with the explicitly selected compatibility route plus version 3 expectations. Bound replay checked input pins, actual cohort, and full empty-trade header. Existing tests checked artifact bytes, sorting, scope/digest drift and manifest-last publication. Historical artifacts were not rewritten. |
| T7 | R01, R02, R10 and D7. Benchmarked workload evidence in §5. |
| T8 | R01–R10. This acceptance record, original red evidence, complete applicable test commands, independent review and ownership boundaries. |
| T9 | D3. Independently calculated long/short price, fee and joint sensitivity totals were checked against raw replay, including the opening-target competitor and separate profit block. |
| T10 | D4. A37 and A45–A59 include opening gap direction, boundary funding, same-opening loss and slippage, immediate A liquidation and eligible B, margin limits, fees and slot retention. The independent review checked another 200 cases. |
| T11 | D2. CLI intake is non-executing, unpinned replay is rejected, both pinned digests repeat, and a mark mutation rejects before callbacks. Public synthetic mark input rejects prequalified impostors and mismatched timeframe. Source-class and evidence labels are documented. |
| T12 | D7. Test arithmetic accepts exactly two million expected observations, rejects two million and one before touching a trap mapping, and issues zero SELECTs for an empty mark cohort. DB raw bounds, validation example limits and transaction timeout are in the loader. Large-workload evidence is in §5. |

## Test and review results

Verification used Windows x64, Python 3.11.9, pytest 9.1.1, SQLAlchemy 2.1.5, asyncpg 0.32.0, Alembic 1.20.0, Ruff 0.17.1, MyPy 2.4.0 and PostgreSQL 18.6. All PostgreSQL checks used isolated loopback scratch instances at `d7e2b4f9a601`, with synthetic configuration values and properly prepared candle/trade partitions. No real venue or protected dataset was loaded.

| Check | Command or evidence | Result |
| --- | --- | --- |
| Fresh base | `python -m pytest --collect-only -q -p no:cacheprovider` and `python -m pytest -q -rs -p no:cacheprovider` before code changes | 745 collected. 725 passed, 20 opt-in PG skips, 0 failed. Fresh base Ruff/MyPy and whitespace passed. The original specification separately records 745/745 disposable PG on the same application base. |
| Implementation collection | `python -m pytest --collect-only -q -p no:cacheprovider` | 778 collected. |
| Standard suite | `python -m pytest -q -rs --tb=short -p no:cacheprovider` | 757 passed, 21 expected `DAEVAI_RUN_DB_TESTS=1` skips, 0 failed in 43.81 s. |
| Full PostgreSQL suite | After `alembic upgrade head`, `alembic current` and partition helpers, set `DATABASE_URL` to the isolated loopback cluster and `DAEVAI_RUN_DB_TESTS=1`. Run `python -m pytest -q -rs --tb=short -p no:cacheprovider`. | 778 passed, 0 skipped, 0 failed in 58.58 s. Intentionally invalid-source and digest-drift cases rejected inside the passing integration. |
| Static and whitespace | `python -m ruff check --no-cache .`, `python -m mypy --no-incremental --cache-dir <scratch> --explicit-package-bases .`, `git diff --check origin/main...HEAD` | Ruff clean, MyPy no issues across 132 source files, whitespace clean. |

An independent reviewer examined the implementation and executed a 200-case seeded randomized D4 comparison with separate cash arithmetic for both directions, immediate liquidation, leverage, slippage, fees and margin scaling. A's raw capped economics and B's resulting quantity/presence matched all 200 cases. Findings and resolutions:

| Severity | Finding | Resolution |
| --- | --- | --- |
| High | An exact settlement with NaN rate passed the previous strict coverage classifier and could corrupt equity. A nonpositive fallback interval could also break or stall replay. | Mark admission checks finite stored rates, positive finite supplied settlement marks, finite assumed rate and positive integral interval. Booking checks finite funding charges. The independent reviewer rechecked rejection before strategy callbacks. |
| Medium | Unsupported Decimal values in direct Python mark input could pass structural checks and fail during the engine's exit arithmetic. | Direct OHLC values are checked as native numeric types during admission. Database decimals are normalized on the bounded read after SQL OHLC checks. SQLite-free synthetic direct tests and disposable PG tests exercise the two paths. |
| Medium | A misleading custom mapping could evade the original len-only assumption during key enumeration. | Enumeration now terminates on first repeated or unexpected key and never accumulates a set beyond the expected symbol scope. The expected-row cap applies before inspecting any mark mapping. |
| Medium | An invalid CLI date could raise an unhandled exception with exit code 1. | CLI dispatch turns invalid argument values into usage error 2. Independently reproduced after the fix. |
| Low | A matching provenance record and digests lacked an explicit machine-readable pin result in the manifest. | Version 3 records `dataset_pins_matched` as true, false or unevaluated. The PostgreSQL test exercises true and false. |

## 5. Performance budget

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

## Qualification and rollback

| Gate | Status |
| --- | --- |
| Local P1-A code behavior | Implemented and verified on synthetic and disposable PostgreSQL inputs. Representative, scaling, stress and sparse resource evidence is recorded above. |
| Venue-data qualification | ASTSUSDT remains **UNVERIFIED**. This work produced no venue-history certification. F06 and F07 retain their separate coverage gates. |
| Economic research qualification | Unqualified. The fixed-trade sensitivity diagnostics do not reproduce exchange fills, propagate changes into new portfolio decisions or replace doc 12 research approval. F12 governs retained snapshots. |
| Production and execution parity | Unqualified. P3-A, deployment, ARM capacity and account parity remain separate. No migrations, AWS changes, venue backfills, prospective-data access or production writes were performed. |

For historical financial comparisons use `--liquidation-source trade`. For original version 2 output use the pinned baseline in a fresh output directory. A source rollback can revert the implementation commit or use an approved checkout of the base. Neither option requires schema downgrade, row deletion or a balance reset. Final owner review precedes merging.

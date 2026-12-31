# DaevAI — Reconciled Implementation Plan (docs 01–10, 12 vs. the real system)

**Date:** 2026-11-26 | **Status (2026-11-27):** P0-A implementation and corrective files merged through `6418e00`; owner reports 559 passed, 0 failed/skipped on isolated PostgreSQL 18.6 (`daevai_p0a_test`, head `f4a1c9d2e730`). Production backup/restore, complete rollback startup/protection, ARM/Linux qualification and AWS deployment remain pending. No change to those gates. The remaining P0/P1/P2 ordering and owner decisions below remain proposals. No production change is made or implied by this document.
**Scope:** reconciles `docs/engineering/01–10` with the code and server as they stand after the Nov 22–24 work, `ROADMAP.md` (Nov 23 copy), `BACKTESTING.md` (Nov 24 rewrite) and the pasted server output.

---

> **2026-12-13 — HEAD reconciliation (operative planning update).** At audited main `d3745d213dcad788c1bea340b1862cf635a07861`, P0-A through P0-D implementation is merged (PR #18 is HEAD). The original dates, findings, test results and handoffs below are historical records; they do not represent current deployment status. See [13 — HEAD audit and remediation](13_PHASE_4_1_HEAD_AUDIT_AND_REMEDIATION.md) for pinned source evidence, failure scenarios, detailed tests and closure criteria. Section 6A below is the canonical mapping of the new audit labels to **existing** work packages. It supersedes conflicting schedules in docs 01–10 and earlier status language here, not research governance in doc 12 or owner approval gates. No new phase, P0-E, DAI ID, or production authorization is introduced.

## 1. Verdict

The ten documents are a good backlog but were written against a **stale snapshot** and a **stale baseline**. Three consequences:

1. **They missed the most important defect found so far.** The position-cap leak (a backtest bar opening 54 positions against a cap of 10, behind the +506 % result; a related leak in the paper trader) is in none of the 18 findings. It is fixed and deployed (Nov 22–23). Its test file is `tests/test_position_cap.py`.
2. **Their baseline numbers are superseded.** Docs 01, 02, 06, 07 quote −36.0 % / −96.6 % / −7.3 %. Current corrected figures (15 majors, Nov 24): **4h −30.9 %, 1h −96.9 %, 4h zero-cost −1.4 %**; whole 519-symbol COIN universe 4h **−0.9 %**. The conclusion they draw (no demonstrated edge) still stands. DAI-10 is therefore closed; DAI-17 is confirmed.
3. **Their scale assumptions are too heavy for the actual deployment** (one operator, one paper account, 2 GB server). Roughly half of doc 04's new tables and the multi-account machinery should be deferred until there is a second account to isolate.

**Keep:** Phases 0–4 as built; the engine design; EMA as control. **Change:** order of work. The research harness (features, walk-forward, candidate strategies) does not need to wait for the full financial-journal work. It does need three small correctness fixes first (§5, P0).

## 2. What I could and could not verify

| Evidence source | What it covers |
|---|---|
| Code excerpts you pasted (engine.py 107–330, paper/service.py 221–270, risk/engine.py 55–100, exchange.py, tests) and my own patches | Backtest exit logic, risk checks, paper intent handling, cap logic |
| Server output you pasted (daevai-status, signals, outcomes, journal, `\d paper_state`) | Runtime state through Nov 24 |
| ROADMAP (Nov 23), BACKTESTING (Nov 24) | Phase status |
| Second `DaevAI-main.zip` (Nov 26, current repo incl. cap fixes and `docs/engineering/`) | **Read directly: every item previously marked Unverified is now resolved against code** (the first zip was a stale Nov 19 snapshot and was not used) |

I have **no access to the server from this session**. Code findings are verified against the Nov 26 repo zip; runtime facts (DB sizes, signals, gaps, restarts) come only from output you pasted through Nov 24. I have not run anything on AWS for this document. I do not know the paper results after Nov 24. The last numbers I saw: 16 closed trades (14 stops, 2 targets), net ≈ −1,031. That is far too few to judge.

## 3. Findings register (reconciled)

Status key: **Fixed** = changed, tested, deployed by us. **Confirmed** = visible in code/output I saw. **Doc-confirmed** = stated in repo docs, not seen in code by me. **Unverified** = needs §9.

| ID | Doc pri. | Status | Evidence / note | Plan item |
|---|---|---|---|---|
| DAI-01 liquidation from trade-price bars | P1 | **Confirmed** | `engine.py` ~188–191 compares `pos.liq_price` with stop on trade-price bars; ROADMAP line "Mark-price-based liquidation check" unchecked | P1-B |
| DAI-02 funding semantics | P1 | **Confirmed, worse than doc** | Only ≈700 of ≈11,400 settlements stored in the whole-universe run; the rest assumed 0.01 %/8h. Real rates are extreme for small caps (CYBERUSDT −0.26 % to −0.50 % per 4h) | P0-C |
| DAI-03 partial bars look complete | P1 | **Confirmed operationally** | Each restart (Nov 23 12:05 and 16:05 UTC) left partial 15m/1h/4h bars until `backfill_history.py --overwrite`; no completeness flag reaches the strategy | P0-A |
| DAI-04 funding missed offline | P1 | **Confirmed (code)** | `paper/exchange.py` `on_funding` charges only from consecutive snapshots; module docstring states offline settlements are skipped; 2 restarts so far | P2-A |
| DAI-05 ledger/outcome not atomic | P1 | **Confirmed (code)** | `exchange.py:498–505` `_persist` sets `persist_ok=False` and trading continues (comment says so); only `health()` reports it. Snapshot has a `version` field, restored 10 positions cleanly after the 16:05 restart | P0-B (minimal), P2-A (full) |
| DAI-06 protection contract | P1 | **Confirmed (partial)** | Stop is mandatory (`_validate_entry` rejects `stop_loss is None`); target and `max_bars` are `Optional` in `TradeIntent`, `RiskEngine.assess`, `paper/service.py:_act_on_intent` | P0-B |
| DAI-07 batches dropped after retries | P1 | Doc-confirmed | Policy documented. Observed `flush_failed: 0`, liquidations `dropped: 0` in checks I saw | P2-B (counters only) |
| DAI-08 gap logging only for liquidations | P2 | **Confirmed** | `stream_gaps` has 3 rows, all `liquidations`. Nov 23 14:38–14:52 UTC shows ≥20 trade/mark socket drops with no gap rows | P0-A |
| DAI-09 irrecoverable data | P2 | Limitation | Accept; flag in features | P1-C |
| DAI-10 baseline stale | P1 | **Fixed** | Reruns recorded in BACKTESTING.md, history table preserved | done |
| DAI-11 fill/margin realism | P2 | Limitation | Paper fills on mark price after 300 ms + fixed slippage; backtest fills at next open, paper about 1 min after close | P3-A |
| DAI-12 startup pagination (1,000) | P1 | **Confirmed (code)** | `storage/paper_store.py:55–67` `ordered_unresolved(limit=1000)`, single page; with ≈11 ORDERED signals the risk is nil today | P2-A |
| DAI-13 bus delivery | P2 | Doc-confirmed | Accept; telemetry only | P2-B |
| DAI-14 duplicate/out-of-order constituents | P2 | **Confirmed (code)** | `market/candles.py` `add()` has no per-minute dedupe; `is_complete` is `received >= expected_count`, so a duplicate minute can complete a bar early | P0-A |
| DAI-15 funding poll timing | P2 | **Confirmed (code)** | Charge needs the position to exist at the next poll; docstring admits a close between polls misses it | P2-A |
| DAI-16 README entry point | P3 | **Confirmed** | `README.md:94` says `python -m market.market_service`; RUNBOOK and the service use `main.py` | P0-D |
| DAI-17 no edge | P2 | **Confirmed** | See §1 | research |
| DAI-18 account scoping | P2 | **Confirmed** | `paper_state` is one text row, `key varchar(32)`, no account/run columns | P2-A, only when a 2nd account exists |
| **DAI-19 position-cap leaks** (new) | not in docs | **Fixed** | Same-bar exits and carried exits freed slots (+506 %, 64 concurrent → fix 1 +135.8 %/18 → fix 2 −0.9 %/10). Paper pending orders were not counted: `pending_entries` added | done |
| **DAI-20 paper traded the TradFi/non-COIN universe** (new) | not in docs | **Fixed** | `paper_universe` setting + `restrict_to`; 655 → 519 eligible COIN perps; live since Nov 23 21:35 IST restart | done |
| **DAI-21 provenance gaps** (new) | not in docs | **Confirmed, cause found** | `storage/run_log.py::detect_code_version` shells out to `git`; the server copy has no `.git`, so every row says `unknown`. One `crashed` run (Nov 5). No dataset fingerprint in backtest outputs | P0-D |
| **DAI-22 lint/type debt** | n/a | **Fixed in the repo** | The engine and resolver incorporate the fixes. P0-D removes the obsolete `fix_lint_types.py` helper following local lint and type verification. Deployed source still requires qualification. | P0-D |

## 4. Existing functionality vs. what the docs propose

| Doc proposal | Already exists | Gap |
|---|---|---|
| Collector, bus, storage, partitioning, retention | Yes (173 GB DB: candles 80, mark_price_klines 53, trades 33; disk 24 %) | Per-stream gaps (DAI-08) |
| Deterministic backtester, costs, universe rule, metrics | Yes (`backtest/*`, `universe.py`) | Mark-liquidation, funding truth, per-trade MFE/MAE, manifest |
| Paper exchange, risk, ledger, signals/outcomes, resolver | Yes | Fail-closed persistence, scoping, funding replay |
| `strategy/base.py` Bar/TradeIntent | Yes | Shared validator |
| `features/`, `analytics/`, `models/`, `dashboard/` | **Empty `__init__.py` only** | Everything |
| Feature service, regime, scanner | No | P1 |
| Experiment runner, walk-forward, bootstrap | No | P1 |
| Strategy registry, 3 candidates | No (EMA only) | P1 |
| Phase 5 risk (circuit breaker, daily loss, correlated cap) | Only per-trade sizing and max positions | P2 |
| ML, registry, external intelligence | No | P4, later |

## 5. Conflicts between the documents, and how I resolve them

| Conflict | Resolution |
|---|---|
| Doc 02 §4 suggests a weighted-rank candidate score; doc 06/08 and MODELING.md forbid hand-weighted composites | Follow 06/08: single-factor rankings first, learned weights later |
| Doc 04 adds ~11 tables (`paper_accounts`, `account_journal`, `strategy_versions`, `feature_snapshots`, `model_versions`…) | Add only what a work item needs. Now: `funding_settlements`, a completeness column on candles, a `data_quality_intervals`-style gap table (can reuse `stream_gaps`). Defer the rest |
| Doc 03 offers a journal (Option B) or single-transaction (Option A) for financial state | Option A. One writer, one account, low throughput |
| Docs 05/06 create "Phase 4.1–4.5"; ROADMAP has Phases 4–9 | Do not add phases. Add one "Phase 4.1 — Hardening" block to ROADMAP and keep the numbering |
| Doc 05 Ticket F / W11 expect a forward paper challenger beside the EMA account, while this plan defers multi-account isolation | Offline research does not need a second account. **Forward paper evaluation of any candidate does**: the 1h EMA control must not be altered, and a 4h candidate cannot run in the same account/timeframe. Build isolation (P2-A account/run scoping, one writer per account) before the first forward-paper candidate, not before offline work |
| Doc 05 gates research on W03/W11 (journal, multi-account) | Offline experiments may use a verified, immutable local snapshot after the data-quality and continuity gates pass. They do not authorize model output in paper/live trading; account journaling and multi-account isolation remain gates for financial deployment |
| Docs assume the research workload can share AWS | **No.** t4g.small has 1.8 GB RAM, ≈0.9 GB available, with the collector and Postgres on it. Run backtests and training locally or on a separate instance with a read-only snapshot (I already flagged the 1h whole-universe memory risk) |
| Docs 07/08 list `arch`, `hmmlearn`, LightGBM, Kronos, etc. | Local research environment only; never in the service venv; pin versions; license review first (doc 09 §5) |
| Docs say "all collected symbols" as the default universe | Superseded by the `usdt-perp-crypto` universe rule (PERPETUAL/USDT/COIN) |
| Doc 02 uses the 15-symbol `--symbols` run as "the baseline" | Keep it as a control but report the whole-universe number beside it; the 15 were picked retrospectively |
| Evidence boundary | Any change to paper decision or fill logic starts a new **evidence epoch**. Current epoch counts signals with `created_ms >= 1795453200000` (17:00 UTC Nov 23, after the cap fix). Record every later paper-affecting deploy in ROADMAP with its timestamp |

## 6. Work plan

Each item: files (re-grep; my patches moved line numbers), change, tests, acceptance, deploy note. Sizes: S ≤ 1 day, M ≈ 2–4 days, L > 1 week.

### P0 — small fixes that protect the evidence (do first, about one week)

**P0-A corrective implementation (DAI-03, 08, 14; R01–R11; M).** Candle quality defaults to `UNKNOWN`; `COMPLETE` is never downgraded, authoritative REST observations can upgrade lower quality/source rows, and equal-source conflicts remain first-writer-wins unless the documented operator overwrite is used. Recovery metadata and candle writes are deduplicated by primary key. Position accounting has its own persisted candle cursor; legacy positions adopt the latest warmup/latest closed candle without retroactive replay. Existing positions remain managed across bad-quality bars, and expiry waits for a fresh post-deadline mark. Backtests reject internal gaps; candle-only signal resolution leaves a decision unresolved when the entry/holding interval is missing. New entries have a configurable age limit. Startup performs a final, rate-budgeted REST handoff after live subscriptions, and partial recovery degrades readiness. Runtime kline outages remain `UNRESOLVED` until an operator verifies a repair; other stream outages remain `NOT_RECOVERABLE`. Historical repair has bounded windows, a weight cap, an estimate mode, resumable checkpoints, coverage output, and paper-warmup/4h-research profiles.

The temporary review findings map to the existing register as follows: R01→DAI-03/14; R02→DAI-05/18; R03→DAI-05/09; R04→DAI-03/17; R05→DAI-08/12; R06→DAI-03; R07→DAI-08/09; R08→DAI-03/14; R09→DAI-03/08; R10→DAI-03/14; R11→DAI-03/17. They do not create new DAI identifiers. Regression coverage includes both `UNKNOWN` and `INCOMPLETE`, restored positions and repeated restarts, 1h/4h aggregate recovery, stale/recovered intents, gap lifecycle writes, backtest and resolver continuity, and startup time advancing through handoff.

Acceptance is not inferred from code presence. Local automated checks, PostgreSQL migration tests, and a synthetic benchmark must pass and be recorded in §12. The host migration, backup restore rehearsal against production-sized data, first live recovery report, and paper evidence epoch remain deployment checks. Do not proceed to P0-B from this task.

**P0-B  Shared intent validator and fail-closed persistence (DAI-05 minimal, 06; S–M).**
- Files: new `strategy/validate.py` (finite positive prices, stop on the correct side, target on the correct side, `max_bars` positive int); call it from `backtest/engine.py::_open` and `paper/service.py::_act_on_intent`; reject with reasons `invalid_stop|invalid_target|invalid_expiry`. Decision to make: **require target and expiry**, as the roadmap says (the EMA strategy already supplies both), or formally amend the roadmap to allow stop-only.
- `paper/exchange.py::_persist`: when `persist_ok` is false, reject new entries (reason `persistence_degraded`) while still processing stops, targets and expiries. Flag in `daevai-status`.
- Tests: NaN/inf, wrong-side levels, zero expiry, tick rounding collapsing stop and entry, gap across stop; fault-injected store failure blocks entries and still permits exits.
- Acceptance: invalid intents never reach `exchange.place`; backtest and paper reject the same set (parametrised shared fixture).

**P0-C  Funding history backfill (DAI-02; M).**
- New `tools/backfill_funding.py` using `/fapi/v1/fundingRate` (paginated, rate-budgeted, resumable, `--dry-run`), writing to a new `funding_settlements` table (`symbol, settlement_ms, rate, mark_price NULL, source, observed_ms`, unique `(symbol, settlement_ms)`). Leave the existing `funding_rates` snapshot table untouched.
- `backtest/data.py::load_funding` prefers `funding_settlements`, falls back to existing logic; the report prints **actual vs assumed counts and amounts**.
- Tests: variable interval (1h/4h/8h), sign for long/short, duplicate import, boundary timestamps, partial coverage report.
- Acceptance: rerun the 4h whole-universe baseline; record the change in the BACKTESTING.md history table. Expect CYBER-type symbols to move materially. Do not assume the endpoint returns a full year for every symbol. Check first, on 3 symbols.
- Deploy: run on the server at low priority with a pause between requests. Binance request budget is shared with the collector (same IP).

**P0-D  Provenance and housekeeping (DAI-16, 21, 22; S).**
- `tools/build_release.py` packages an approved commit with a `VERSION` stamp and a SHA-256 checksum. The run log uses the stamp in an extracted release. The backtest manifest records the code version, arguments, resolved window, universe and input fingerprints, and row counts.
- Restored the README entry point, canonicalized the status script source path while retaining the installed `daevai-status` command, and removed the one-time lint helper. Default pytest discovery uses `tests/` and the development requirements include `psutil`.
- Local verification from `f7d6ee8` collected 721 baseline tests. P0-D collected and passed 723 tests on disposable PostgreSQL 18.6 at `d7e2b4f9a601` with no failures or skips. Scoped Ruff, MyPy and whitespace checks passed. Host qualification and deployment remain separate.

### P1 — research engine (offline, local machine; about 3–5 weeks)

**P1-A  Mark-price liquidation (DAI-01; M).** `backtest/data.py` loads aligned `mark_price_klines` for the same symbols and interval. The mark-mode exit resolver evaluates liquidation on mark bars and stops and targets on trade bars. Incomplete mark coverage excludes the whole symbol. Use `--liquidation-source trade` for historical comparisons. Tests cover mark-only and trade-only crossings, opening gaps, competing stops and liquidations, and missing bars. Independent ASTSUSDT coverage remains a venue qualification gate.

**P1-A local verification, 2026-12-15.** The independent mark trigger, causal sizing, dataset intake and version 3 replay evidence are implemented and locally verified. Final owner review is pending. ASTSUSDT remains unverified and belongs to the separate venue-history gate. [P1-A acceptance report](P1A_MARK_PRICE_LIQUIDATION_ACCEPTANCE.md)

**P1-A final integration and merge.** PR #22 incorporated main through PR #21. Direct PostgreSQL tests cover combined mark listing, delivery and warmup boundaries, and a version-dispatch test verifies a retained v2 report against v3 trade compatibility. P1-A and the tested F04 remediation are merged and locally verified at `7ff76f0b06ee9a71fb6ca880b85ca29a7ff90550` (2026-12-17, 13:17 UTC). The reported post-merge suite passed 882 tests with zero skips. Ruff was clean and MyPy was clean across 138 source files. [P1-A acceptance](P1A_MARK_PRICE_LIQUIDATION_ACCEPTANCE.md#post-merge-verification)

ASTSUSDT venue coverage, F06 full funding and venue qualification, F07 historical coverage, F12 immutable snapshots, prospective holdout and economic qualification remain open. F03 full account isolation, M01, F05 restore, rollback and ARM qualification, and F10 / P3-A parity stay with their assigned packages. The last documented deployed revision is owner-reported `d20e82d84e3b85446ea87f8e49685213eb8c305b`. [Server evidence](evidence/2026-12-14_f05_server_operational_evidence.md)

**P1-B  Per-trade diagnostics (W06; M).** The approved design retains the existing `TradeRecord` and manifest version 3. Opt-in version 1 sidecars report fixed initial risk, trade-price MFE/MAE with timing bounds, separate holding and allocation clocks, and booked performance attribution. Existing modeled slippage is included in executed prices. The completed ledger reconciles against equity change. The work covers synthetic engineering verification. The historical EMA observations remain comparison evidence, and the funding-qualified EMA control and economic qualification remain open. [Approved specification](P1B_PER_TRADE_DIAGNOSTICS_SPECIFICATION.md) · [Implementation acceptance](P1B_PER_TRADE_DIAGNOSTICS_ACCEPTANCE.md)

**P1-B repository milestone, 2026-12-20.** PR #24 merged at `d076cceb6ab38268f739bb61ca225272976d398e`.
The acceptance record preserves the local verification results on their tested revisions and the deployment distinction. [Merge and evidence](P1B_PER_TRADE_DIAGNOSTICS_ACCEPTANCE.md#repository-merge)

**P1-C  Feature module (W09; L).** The owner-approved implementation uses one point-in-time computation
path for returns, ATR and ATR%, EMA slope, ADX, relative volume, taker-buy imbalance, prior Donchian
and settled funding. It uses versioned definitions, measured availability and explicit nulls. PR #25
merged on 2026-12-26 at `803247334741b919ddedb011ec29e726bec4b1fa`. Local verification is retained on
the tested source, including the seven-workload resource matrix. Historical consumer availability,
F06/F07 qualification, immutable retention and the production handoff remain separate. [P1-C specification](P1C_CAUSAL_FEATURE_ENGINEERING_SPECIFICATION.md) · [Merge and evidence](P1C_CAUSAL_FEATURE_ENGINEERING_ACCEPTANCE.md#repository-merge)

**P1-D  Walk-forward runner and robustness (W10, 07; L).** `research/{manifest,folds,runner,robustness}.py` reusing `Backtester`. Chronological folds (≥3), purge/embargo on holding intervals, untouched final window. **The Nov 2025–Nov 2026 year is already inspected and cannot be the holdout**; reserve Dec 2026 onward for prospective evidence, but only uninspected data after candidate/protocol freeze qualifies. Apply the trial budget, multiplicity and access rules in 12, including its power, placebo and loader-enforced holdout requirements (§5A). Prospective data qualifies only for intervals with verified candle quality (P0-A) and settled funding history (P0-C); otherwise delay the freeze or report INSUFFICIENT. Moving-block bootstrap on aligned portfolio returns, 1.5× cost stress, register every trial including failures. Tests: leakage, fold overlap, seed determinism, constant returns (Sharpe undefined, not 0).

**2026-12-26 planning update.** [P1-D specification](P1D_WALK_FORWARD_ROBUSTNESS_SPECIFICATION.md)
and [traceability](P1D_WALK_FORWARD_ROBUSTNESS_TRACEABILITY.md) propose a persisted F07 audit
bound to F12 retained inputs, bounded read authorization and 4h replay. F07 and F12 remain open
pending accepted evidence. Independent review and explicit owner approval are required before coding.

**Implementation checkpoint.** The reviewed specification merged in PR #26 at
`36cc63f08977904231fa20e8ab5689dd532b64f9`, and the owner subsequently approved D1–D7.
The engineering implementation and evidence are in draft PR #27. The control design
still requires a qualified host and an approved aggregate execution budget. At
`5e5cdea` the local synthetic inference batches retain the exact random-schedule
commitments and reduce the pilot runtime. F07/F12 closure and any real
experiment approvals are separate milestones. [W10 acceptance](P1D_WALK_FORWARD_ROBUSTNESS_ACCEPTANCE.md)

**2026-12-30 implementation checkpoint.** Draft PR #27 now has local
fresh-process recovery, as-of coverage and funding-price qualification
checks, and a restricted synthetic release over disposable PostgreSQL.
On application `f4cc8c4` the full standard and PostgreSQL suites passed.
W10-12 and W10-48 passed within the tested scope. Real frozen deployment,
exact native host admission, aggregate compute approval, official screens
and F07/F12 owner sign-off remain open. [Executed W10 matrix](P1D_WALK_FORWARD_ROBUSTNESS_RESULTS.md)

**Final mandate, local no-push checkpoint.** The local candidate adds
report custody and legacy accounting plus synthetic cutoff and retained
ordering witnesses. W10 remains open pending complete acceptance,
qualified native supervision, independent audit, F07/F12 sign-offs and
official programme results. [Local verification](evidence/p1d_nopush_acceptance_9c5cf53.md)

**2026-12-31 PR #27 follow-up.**
Registered synthetic fitting, joined funding and coverage, and authorized process-level
report recovery have local evidence. W10, F07/F12 sign-off and prospective/economic
qualification remain open. The official programme requires a qualified supervisor,
independent preflight and separate owner authorization. [Evidence](evidence/p1d_mandatory_acceptance_38bb119.md)

**Later 2026-12-30 closure checkpoint.** Exact application `376819d`
adds the owner-bound registry and restricted SCRAM CLI, records interrupted
reports without reopening data, and preserves precise fold exclusions.
Official host enforcement and the remaining engineering cases are open.
[Closure evidence](evidence/p1d_closure_376819d.md)

**P1-E  Three candidates (W10; M each).** Donchian breakout, regime-filtered trend, cross-sectional momentum, each with a pre-registered hypothesis and parameter range; EMA control unchanged. A rejection is a valid result. Report on both the whole universe and liquid subset; include no-trade and take-every-trade baselines.

#### Full-universe replay prerequisite for P1-E

**Open W10 handoff.** P1-D can propose retaining/auditing 519 markets × 2,190 4h periods in
two domains. A single year-long joint P1-E replay needs 2,273,220 candles before warmup,
about 9.09× the proposed 250,000-candle per-arm cap. Keep the bounded P1-D scope. Before
P1-E execution, qualify the full joint universe and frozen final interval with registered
warmup/padding. The owner and independent reviewer must approve any new scalable replay
path or resource contract using measured evidence. Until that dependency passes, P1-E's
whole-universe and liquid-subset programme remains blocked. A shorter fold or liquid
subset can provide scoped development evidence only under its own approval and cannot
satisfy the full-universe requirement. Preserve joint capital, exposure, position limits,
cross-market execution priority, funding, costs and aligned returns. [Benchmark and parity requirements](P1D_WALK_FORWARD_ROBUSTNESS_SPECIFICATION.md#r04-full-universe-replay-prerequisite-for-p1-e)

Acceptance for P1 as a whole: a decision report per candidate with net expectancy, a confidence interval, cost-stress result, concentration (top-10 trades and best day share; the cap-leak episode showed one day producing a fifth of the year's profit) and the explicit statement "pass / fail / insufficient sample".

**Deferred research refinements.** Evaluate these in the existing research packages with measured cost and validation evidence.

- Create bounded local Parquet snapshots for DuckDB queries and columnar feature processing. Keep snapshot dependencies off the collector.
- Qualify funding coverage for historical and delisted symbols and report selection bias from listings, delistings, and coverage exclusions.
- Record liquidation price, protection-trigger price and execution price separately. Report funding sensitivity when the exit and a funding boundary can occur in either order within a bar.
- Report gross R before trading costs and risk-weighted R using initial risk as the weight. Evaluate bounded minute-level resolution for ambiguous barrier labels and preserve ambiguity where minute coverage is insufficient.
- Compare simple volatility baselines with causal HMM filtering. Evaluate an aligned stationary bootstrap that resamples the same time blocks across portfolio inputs and register sample-overlap weighting before evaluation.
- Report time-aligned mark-to-trade price deviation and measure bid-ask spread as a separate quantity.

### P2 — financial durability and Phase 5 risk (before any real-money step; about 3–4 weeks)

**P2-A  Durable account state (DAI-04, 05, 12, 15, 18; L).** Single DB transaction for fill + ledger snapshot + outcome (doc 03 Option A); funding replay from stored settlements on startup using exposure from fills; cursor pagination in `SignalStore.ordered_unresolved`; account/run id on `signals`, `signal_outcomes` and `paper_state.key` (additive migration, legacy account kept; never reset the balance). Financial atomicity, funding replay and cursor recovery are required for integrated model paper promotion even with one account. Defer multi-account isolation until needed. Tests: fault injection between each write; restart over 2,500 unresolved; duplicate funding replay; two accounts same timeframe.

**P2-B  Telemetry (DAI-07, 13; S).** Per-table accepted/persisted/dropped counters in `daevai-status`; bus handler-failure counters. No new infrastructure.

**P2-C  Phase 5 risk layer (W12; L).** Order: circuit breaker (daily loss, drawdown lockout persisted across restart) → aggregate stop-risk and gross-notional cap → correlated-group cap → trailing stops → sizing styles. Pending orders and reservations count in every limit (the paper cap leak is the template for the test). Concurrent-signal test (burst of N signals, shared margin). Statistical risk models (ES, shrinkage covariance; doc 07 §5) stay advisory.

### P3 — execution realism and parity (M, after P1)

**P3-A.** Parity harness (same recorded bars, one strategy, both engines; assert signals, sizes, exits, fees) with the known timing difference (next open vs ≈1 min after close) documented, not hidden. Spread/latency observations from paper fills; BBO collection only for a shortlisted subset and only after a storage budget (current growth: 173 GB database).

### P4 — models and external intelligence (offline research after applicable data/label gates; promotion separately gated)

Docs 07–10 apply under [12](12_RESEARCH_PREREGISTRATION_PROTOCOL.md): mandatory research infrastructure and E00–E04 initial hypotheses/baselines; E05 boosting and E06 allocation conditional; E07 statistical/foundation/external models optional, justified by residual need and separate budget. Net economic performance under matched risk is primary; capital-time is a secondary challenger. Preconditions: P1-C/D done, labels from the corrected replay (target-before-stop, timeout negative, raw outcome kept), calibration on a disjoint period, registry with SHA-256 and trusted loading (no untrusted pickle), shadow → isolated paper → owner approval. External intelligence starts with official Binance announcements in shadow mode; free public sources and local models only, no paid Grok/X or other paid inference/data APIs. Offline baseline ML may test whether an edge exists once corrected data, labels and validation are ready; deterministic strategy profitability is not a prerequisite for exploratory research. Shadow/paper promotion still requires economic, execution-parity, financial durability, risk, resource and owner-approval gates. All model families remain research candidates.

**Capital-turnover research extension (2026-11-27; no new work-package IDs).** The user-supplied X desk descriptions are hypotheses, not demonstrated profitability or proof of Claude authorship. Canonical contract: doc 08 §6; modeling policy: MODELING.md §7.1; experiments: doc 10. No paid inference, news or market-data dependency. Reuse existing work:
- P1-B/W06: holding/reservation time, actual net PnL per margin-hour, exposure and decision attribution.
- P1-C/W09: the 11-feature v1 core includes volatility, signed volume, prior price references and as-of settled
  funding. Reference-distance, OI change/reset and cross-sectional relative strength remain conditional on data
  evidence and separate feature approval. Order-book and whale-related feeds remain separately gated. [Feature disposition](P1C_CAUSAL_FEATURE_ENGINEERING_SPECIFICATION.md#3-proposed-versioned-feature-inventory)
- P1-D/E/W10: matched factor, calibrated probability, return, net R, notional and capital-time ranking ablations; causal Kalman versus EMA/EWMA; no-trade/EMA/take-all; 4h research, 1h paper unchanged.
- P2-C/W12: independent portfolio hard constraints, atomic reservations, candidate allocation and release; P2-A financial correctness required for integrated paper, regardless of account count.
- P3-A/W07: consistent cohort ordering, cost/fill/duration and capital-release semantics in replay and paper; no retroactive intents.
- P4/W15: logistic/ridge/empirical baselines, calibrated tree challengers, duration/downside and ranking; complete decision traces, shadow and registry; optional foundation/verified external features. Phase 8 monitors calibration, realized return/duration and ranking drift; Phase 9 presents read-only candidate ranks and reasons.
These are research specifications, not runtime authorization. P0-A deployment gates remain unchanged. P0-B local work may be separately authorized on its own branch; no P0-B merge/deploy, AWS change, live trading, database edit or production research dependency is authorized here.

### P5 — dashboard API (parallel when convenient)

Read-only FastAPI with a read-only DB role and visible freshness/mock labels (spec F0 in ROADMAP). Not on the critical path.

## 6A. HEAD audit integration — canonical work ownership (2026-12-13)

The F labels are audit references in [13 §3](13_PHASE_4_1_HEAD_AUDIT_AND_REMEDIATION.md#3-finding-register), not duplicate backlog items. Detailed requirements and source links remain there. Each row has one closure owner; consumers may depend on its outcome but must not reimplement it. Status is OPEN (F13 deferred); no fix or test run is claimed by this documentation change.

| Audit ID | Closure owner / existing IDs | Required result and timing | Technical specification |
|---|---|---|---|
| F01 | P2-A / DAI-05, W03 | Atomic fill, ledger, signal and outcome transition; durable identities and one writer; before integrated model paper | [03](03_BACKTEST_AND_PAPER_TRADING_V2.md), [04](04_ARCHITECTURE_EVOLUTION.md) |
| F02 | P2-A / DAI-04,15, W02/W03 | Settlement replay against historical fill exposure, same-transaction dedup; unresolved evidence gates financial readiness | [03](03_BACKTEST_AND_PAPER_TRADING_V2.md) |
| F03 | P2-A / DAI-18, W04/W11 | Account/run-scoped reads, writes and identity; before first independent challenger, not offline research | [04](04_ARCHITECTURE_EVOLUTION.md), [03](03_BACKTEST_AND_PAPER_TRADING_V2.md) |
| F04 | P1-A / DAI-01 | Tested local remediation merged and locally verified. Aligned mark-price liquidation, coverage guards and labelled trade compatibility. | [P1-A acceptance](P1A_MARK_PRICE_LIQUIDATION_ACCEPTANCE.md) |
| F05 | P0 operational qualification / Q02 | Backup/restore, retained-schema rollback, ARM/Linux and live provenance; before production rollout | [13 F05](13_PHASE_4_1_HEAD_AUDIT_AND_REMEDIATION.md#f05--production-migration-rollback-and-host-qualification-operational), [RUNBOOK](../RUNBOOK.md) |
| F06 | P0-C empirical qualification / Q03 | Venue-history evidence, strict coverage and frozen corrected EMA baseline or INSUFFICIENT DATA | [02](02_QUANTITATIVE_RESEARCH_ENGINE.md), [P0-C report](P0C_FUNDING_SETTLEMENTS.md) |
| F07 | P1 data qualification (P1-A/D prerequisite; Q03) | Durable historical coverage evidence or reproducible persisted audit; preserve bounded operational recovery; choose approach before broad research | [02](02_QUANTITATIVE_RESEARCH_ENGINE.md), [04](04_ARCHITECTURE_EVOLUTION.md) |
| F08 | P2-A / DAI-12, W03 | Scoped keyset pagination for startup and resolver; no starvation or false scoring | [03](03_BACKTEST_AND_PAPER_TRADING_V2.md) |
| F09 | P2-A / decision audit foundation (P4 consumes) | Durable sanitized invalid-intent envelope, no fake typed prices or scoring; preserve mandatory validation | [03](03_BACKTEST_AND_PAPER_TRADING_V2.md), [08](08_AI_ML_INTELLIGENCE_ARCHITECTURE.md) |
| F10 | P3-A / W07 | Explicit timing, trigger and fill domains; measured parity, ambiguity and tolerance policy | [03](03_BACKTEST_AND_PAPER_TRADING_V2.md), [07](07_STATISTICAL_MODELING_ENGINE.md) |
| F11 | P2-A / W03/W11 (P3 and Phase 6 consume) | Durable paper pending-order terminal/recovery state and reservation release; remote reconciliation separately in Phase 6 | [03](03_BACKTEST_AND_PAPER_TRADING_V2.md) |
| F12 | P1-D / W10 | Retained consistent bounded research inputs with versioned checksums and access enforcement | [02](02_QUANTITATIVE_RESEARCH_ENGINE.md), [12](12_RESEARCH_PREREGISTRATION_PROTOCOL.md) |
| F13 | Phase 6 / execution adapter (deferred) | Minimal common execution capability boundary, testnet reconciliation, no simulator-specific shared orchestration | [04](04_ARCHITECTURE_EVOLUTION.md) |
| F14 | P2-A / W02/W03 | Durable funding identity authoritative; bounded dedup cache with safe eviction | [03](03_BACKTEST_AND_PAPER_TRADING_V2.md) |
| F15 | Immediate documentation maintenance / Q01 | Correct current operator docs, status and docstrings; retain historical evidence | [13 F15](13_PHASE_4_1_HEAD_AUDIT_AND_REMEDIATION.md#f15--documentation-drift-immediate-docs-only-follow-up) |

### Investigations (not reproduced defects)

| Investigation | Owner | Closure evidence |
|---|---|---|
| Pending capital/stop-risk reservations | P2-C | Burst/partial fill/cancel/restart tests; atomic check and reserve |
| Out-of-order mark expiry | P3-A (reproduce during Q01; escalate to current safety fix if reproduced) | Accepted mark clock vs raw event; stale/future marks and reduce-only fill timing |
| Out-of-order funding snapshots | P2-A | Old event cannot regress settlement cursor or cause duplicate payment |
| Concurrent funding ingestion | P0-C qualification (targeted fix only if reproduced) | Isolated PG concurrent conflict test; issue evidence preserved |
| Persistence/event-bus telemetry | P2-B / DAI-07,13 | Accepted/persisted/dropped/failed counts reconcile; bounded diagnostics |
| Release authenticity | P0-D operational qualification | Trusted expected checksum and source; distinguish integrity from signing/attestation |

### P1-C follow-up evidence

- **F06 and F07:** qualify an authorized prospective source for observation, receipt, revision and consumer-visible
  timestamps, with retries, repairs, clock uncertainty and venue/network binding. Register unavailable history explicitly.
- **F12 / P1-D:** preserve the exact availability and revision evidence in bounded immutable research inputs.
  Enforce protected-data authorization through actual loader and export entry points under protocol 12.
- **F10 / P3-A and later paper integration:** measure timing at the consumer boundary and register justified
  lag and late-data policies. Require recorded-stream parity and separate operational approval.

The follow-up plan retains each existing package owner and approval gate. The merged P1-C scope was
the versioned feature provider and its engineering evidence. [Availability evidence plan](P1C_CAUSAL_FEATURE_ENGINEERING_SPECIFICATION.md#c01-historical-availability-and-research-qualification)

### Entry and exit gates by package

> **Q01 checkpoint 2026-12-14 (dated addition; earlier results below are historical and unchanged).** On main `d3745d2` in a disposable scratch environment (Python 3.13.18, PostgreSQL 16.15): 745 tests collected; standard run 725 passed / 20 skipped; `DAEVAI_RUN_DB_TESTS=1` run 745 passed / 0 skipped; `ruff check .` and `mypy --explicit-package-bases .` clean. See the [Q01 evidence record](evidence/2026-12-14_q01_exact_head_d3745d2.md). Not covered by this checkpoint and still outstanding: frontend build, migration rehearsal on a representative copy, restore rehearsal, rollback qualification, ARM resource evidence and all operational qualification (Q02-Q04). PR #20 (merged 2026-12-17, merge commit `cd9be51265cf1f6106be879f5cd32d91dd4c5e9f`) adds one test: 746 collected, 746 passed / 0 skipped with `DAEVAI_RUN_DB_TESTS=1` on its branch commit `d3bc4f3` (standard run 725 passed / 21 skipped), scratch environment.

- **P0 / immediate:** Q01 fresh exact-HEAD isolated PostgreSQL test evidence, static checks and F15 docs; Q02 host qualification and approval before production migration; Q03 bounded candle/funding qualification. The final earlier P0-D acceptance was 744 passed/0 skipped. The supplied exact-HEAD report was 725 passed/20 skipped/0 failures; 745 is collected/reported total, not passing. *(Historical, as written 2026-12-13; superseded for `d3745d2` only by the 2026-12-14 PostgreSQL-enabled result of 745 passed / 0 skipped. See the verification ledger in [13 §2.1](13_PHASE_4_1_HEAD_AUDIT_AND_REMEDIATION.md#21-test-evidence-baseline). Not a result for any newer revision.)* Do not reopen accepted packages wholesale. A reproduced safety regression is triaged immediately.
- **P1-A:** qualify mark coverage before strict liquidation replay; record trigger and fill domains, exclusions, source and compatibility mode. **P1-B:** include initial risk, MFE/MAE only during holding, delay/duration, gross/fees/funding/net R, trigger/fill attribution and equity reconciliation; do not double-charge slippage. **P1-C:** causal features and explicit missingness. **P1-D:** F07/F12 evidence, local snapshot retention, doc 12 preregistration/holdout enforcement; >=3 chronological folds, purge/embargo, dependence-aware uncertainty and registered cost stress. **P1-E:** frozen candidates and controls; pass/fail/insufficient is valid. Offline work requires applicable data/label gates, not P2 account migration.
- **P2-A:** use doc 03 Option A, one transaction and one writer per account; F01/F02/F08 are necessary even for integrated single-account model paper. F03 must precede a separate challenger; implement F09/F11/F14 as shared durability work, not model-specific copies. Keep legacy state and protect exposure during persistence degradation. **P2-B:** telemetry. **P2-C:** deterministic persisted risk constraints and atomic reservations; no model override.
- **P3-A:** F10 recorded-stream parity, known timing differences and cost/trigger measurements. No unbudgeted BBO expansion. **Phase 6:** F13 boundary plus durable remote order identity/reconciliation, testnet and independent kill switch. Production orders require separate owner approval.
- **P4:** reuse P1 data/labels, P2 financial and risk contracts and P3 parity. Offline baseline ML is permissible after applicable research prerequisites, not evidence of deployment safety. Integrated promotion requires financial durability, risk, parity, resource and economic gates; independent challenger requires isolation. **P5:** read-only backend and truthful UI can proceed in parallel; display coverage, stale/mock data and account scope; no write/control endpoint by default.
- **Q04:** approved paper control deployment and multi-day evidence; preserve carried state, record deployment activation and later evaluation epoch separately, never reset balance or count historical outcomes as new evidence. This is not model promotion.

### Mandatory work-package handoff and completion

Before coding: recheck HEAD and applicable F evidence; record objective, existing behavior, reproduction or confirmed limitation, proposed contract, affected files, DB/schema and backward compatibility, dependencies, bounded resource cost, edge/failure cases, test matrix, acceptance criteria, rollback and excluded scope. Resolve relevant owner decisions before changing behavior. Reproduce inferred defects before declaring them fixed. For each PR preserve redacted before/after evidence using [13 §7](13_PHASE_4_1_HEAD_AUDIT_AND_REMEDIATION.md#7-evidence-retention-and-closure-contract); retain raw logs/artifacts via checksum/reference when too large. Record actual collection/pass/skip/failure counts and environment; zero unexplained failures/skips, not a fixed test count. Update status only after applicable local/merge/operational acceptance. No destructive data changes, retroactive fabricated fills/funding, hidden fallback, holdout tuning or unapproved production actions.

## 7. Deployment rules

1. Develop and test locally (venv Python, `.\.venv\Scripts\python.exe`), deliver changed files individually, apply on the server with a patch script that keeps backups, run the full suite on the server (`pytest -q`), then restart only at a 4h boundary (00/04/08/12/16/20 UTC + 5 min).
2. Every deploy that touches decision, fill, risk or bar-completeness logic is a new paper evidence epoch: write the UTC time into ROADMAP and count outcomes only from the next full bar.
3. Migrations are additive; run `alembic upgrade` on a database copy first (the server has 774 GB disk; a copy of the 173 GB database is not needed — test on the small tables: `signals`, `signal_outcomes`, `paper_state`, new tables).
4. Check `daevai-status` before any restart or repair. Startup recovery and its post-socket handoff are bounded; if status remains partial, estimate first, then run the request-capped resumable repair in `docs/RUNBOOK.md` and re-run the gap/coverage audit.
5. Research runs never execute on the AWS instance while the collector is running unless bounded (90-day window or smaller universe) and watched.
6. Rollback = disable the new flag or revert the patch from the `.bak` copy; never delete data or reset the paper balance.

## 8. Gates and prohibitions

- **G0 Engineering:** P0 done, suite green, ruff/mypy clean on touched files.
- **G1 Research:** a candidate beats no-trade, take-every-trade and the EMA control on matched out-of-sample periods with a positive lower confidence bound under 1.5× costs, plus 3 folds and the prospective window.
- **G2 Paper:** at least a couple of hundred closed trades in one epoch, matched expectations, reconciliation clean.
- **G3 Live readiness:** P2-A and P2-C complete, testnet, kill switch, separate written authorization. **Live trading is not part of this plan.**
- No hand-weighted scores, no zero-filling, no tuning on the holdout, no profitability claims. Zero trades is a valid output.

## 9. Remaining read-only server checks

Code items are resolved (see §3). Only runtime facts remain. Run on the server; nothing here changes anything:

```bash
cd ~/DaevAI
grep -c "return None" backtest/engine.py; grep -n "def d(" paper/resolver.py        # DAI-22 applied on the server?
sudo journalctl -u daevai --since "72 hours ago" --no-pager | grep -ciE "partial|stale|incomplete"
sudo -u postgres psql -P pager=off -d daevai -c "select key, length(value), updated_ms from paper_state;"
.venv/bin/python tools/audit_gaps.py --help | head -30
.venv/bin/python tools/backfill_history.py --help | head -40
```

## 10. Decisions I need from you

1. **Protection contract:** require stop + target + expiry (matches the roadmap; EMA complies) or allow named stop-only strategies?
2. **Where research runs:** local machine (recommended) or a separate AWS instance?
3. **Holdout:** 2025–26 inspected data is development only; reserve Dec 2026 onward but freeze the actual uninspected evaluation interval, candidate and paper epoch before access per 12.
4. **Order:** P0-A qualification → P0-B → P0-C → P0-D, then P1; P0-B local branch may progress separately with authorization. Financial correctness in P2-A is required for integrated paper; only multi-account scope is deferred.
5. **Horizons/universe for first candidates:** 4h whole COIN universe (research; existing paper control is 1h) or restrict to liquid names?

## 11. What this plan deliberately does not do

It does not rewrite working services, add a broker or microservices, add a multi-tenant account model, promote unvalidated ML (simple offline baseline research is allowed after applicable data/label gates), or trade real money. It does not treat the proposed PF > 1.2 / Sharpe > 1 floors as proof of edge; the gate is the positive cost-stressed confidence interval.

## 12. P0-A implementation handoff (local, 2026-11-26)

The independent review's R01–R11 fixes are implemented in this branch. Candle persistence uses deterministic quality and source precedence; a COMPLETE row cannot be downgraded, and the operator overwrite keeps quality/source precedence intact. Each position persists a separate held-bar cursor with a conservative legacy restore rule. Position management continues across unknown/incomplete candles, time expiry uses fresh post-deadline mark observations, and entry freshness is configurable. Backtest input fails closed on internal gaps, while signal resolution does not score a missing entry/holding interval. Startup recovery performs a final REST catch-up after sockets start, within one shared budget, and reports partial coverage through market health/readiness. Runtime kline records remain unresolved until manual repair verification; unreplayable trade, mark and liquidation gaps are distinct. Historical repair supports estimate, budget cap, fixed-window checkpoint resume, complete coverage, 120-bar `PAPER_TIMEFRAME` warmup, and the 365d 4h research scope.

`f4a1c9d2e730` is additive and retains legacy candle rows as `UNKNOWN`. The production migration, backup/restore rehearsal at the historical 196 GB size, service restart, and live paper evidence epoch remain outstanding. Backup choices and rollback limits are in `docs/RUNBOOK.md`; paper defaults, entry freshness, expiry, and financial-account limitations are in `docs/PAPER_TRADING.md`. No AWS account, production database, or service was accessed.

The paper timeframe remains 1h by default. The first research rehabilitation window is 4h over the active exchange universe; `--symbols all` does not recover delisted history, so survivorship limitations remain. Offline ML experiments may use verified local snapshots after data gates pass; this does not authorize models in paper or live trading. One persisted ledger is not proof of atomic, multi-account financial correctness, and funding missed during downtime remains deferred.

### Review finding response

- **R01 — Candle conflict handling:** Conflicting rows previously relied on insert/update paths that could replace trusted data or hit PostgreSQL's “same row affected twice” rule for duplicate keys in one batch. Candle batches are now deduplicated deterministically, then persisted by quality and source precedence. `COMPLETE` cannot be downgraded; REST observations can repair lower-ranked rows; `--overwrite` only permits equal-ranked repair. Real PostgreSQL conflict coverage passed, including batch conflicts and precedence checks.
- **R02 — Position restart accounting:** Strategy replay and held-bar accounting had no independent persisted cursor, so a restart could count replayed bars twice. Positions now persist `last_accounted_bar_open_ms` separately from the strategy cursor. Legacy positions without that field start at the latest warmup/latest closed bar and do not replay old holding periods. Restore and repeated-restart cases passed.
- **R03 — Position management during bad data:** The quality gate could return before updating an existing position's held-bar count, and bar-only expiry could wait indefinitely without a mark. Held bars advance before the quality/entry filters; existing risk controls continue on marks. Expiry closes only on a fresh mark at or after the deadline and degrades health while waiting. `UNKNOWN`, `INCOMPLETE`, stale mark, and allow-list cases passed.
- **R04 — Research continuity:** A missing interval could be treated as a shorter research sample. Backtest data loading and direct engine inputs now reject non-contiguous bars; signal resolution leaves outcomes unresolved when the entry bar or any required holding bar is absent. Gap and missing-symbol tests passed.
- **R05 — Startup handoff:** Initial recovery ran before sockets opened, leaving a window for bars to close during setup. Recovery now performs a bounded REST handoff after subscriptions start, shares one 1,000-unit request-weight budget with a 250-unit reserve, and marks partial coverage unhealthy/unready. Recovered bars may rebuild state but cannot authorize retroactive entries. Startup boundary and budget tests passed; the 817-symbol synthetic replay used no REST request weight.
- **R06 — Stale entries:** A complete but delayed close could still create an obsolete entry. `PAPER_ENTRY_MAX_AGE_SECONDS` defaults to 120 seconds; recovered events and complete events outside that age are state-only and cannot submit entries. Fresh and stale event tests passed.
- **R07 — Gap lifecycle:** Commit `9a80a393` emitted `PENDING` for a recoverable kline gap when a reconnect closed it. The corrective implementation changed runtime kline paths to `UNRESOLVED`. Persistence now advances recovery lifecycle monotonically and prevents stale updates from reversing it; kline gaps remain unresolved until independently verified repair, while trade, mark-price, and liquidation gaps remain `NOT_RECOVERABLE`. Lifecycle tests passed.
- **R08 — Historical repair controls:** A broad repair could spend unbounded API weight and had no safe resume or verified coverage report. The repair tool now has `--estimate`, a hard request-weight cap, a fixed-window atomic checkpoint advanced after each committed page, COMPLETE-only coverage counts, and `paper-warmup`/`research-4h` profiles. Tool unit and local PostgreSQL repair tests passed. AWS repair remains explicitly unauthorized by this task.
- **R09 — Startup entry readiness:** `MarketService` now publishes a narrow per-symbol readiness event. Every new entry remains blocked through recovery and the REST handoff; the gate opens only after a complete websocket 1m candle for that symbol. `PaperTradingService` consumes it only for new entries, so restored positions keep their mark-price stops, targets, liquidation checks and expiry management. A limited symbol does not block an unrelated ready symbol. A focused integration test uses the actual event bus, market service and paper service across slow recovery, delayed live data, partial handoff and eventual eligibility.
- **R10 — Paper warmup rehabilitation:** The `paper-warmup` profile follows `PAPER_TIMEFRAME` and requests the same 120 closed strategy bars as startup warmup. It reports symbols with fewer than the 27 contiguous bars required by the EMA baseline, without relabelling legacy rows as `COMPLETE`. Restart-time 1m reconstruction remains a distinct bounded operation; checkpoint, estimate and request-budget controls remain unchanged.
- **R11 — Research window boundaries:** Research loading now produces per-symbol requested/actual bounds, expected/observed verified-bar counts, missing intervals, known on-board/delivery bounds, and exclusion reasons. A known listing boundary does not demand pre-listing candles. A delivery-truncated requested range is excluded rather than being treated as a complete run with an artificial end-of-data close. The report is written beside normal backtest outputs.

### Verification record

- Full local suite after the final targeted R09 correction: **547 passed, 7 skipped** (third-review baseline: 543 passed, 7 skipped). The seven skips are opt-in PostgreSQL checks; the previously recorded disposable-local PostgreSQL 18.6 run passed **all 7/7**. No PostgreSQL integration rerun was performed for these corrections; schema and repository code are unchanged.
- Final R09 changed Python files: Ruff **passed**; MyPy **passed, 3 files** (`paper/exchange.py`, `paper/service.py`, `tests/test_startup_entry_readiness.py`). `git diff --check` **passed**. The third-review runtime/benchmark/lifecycle MyPy result remains **6 files passed** at that revision.
- PostgreSQL migration rehearsal: the full migration chain reached head; a seeded pre-migration candle retained its value and became `UNKNOWN`, a legacy stream gap gained safe default metadata, and a paper-state sentinel was unchanged. The new composite key accepted two connections with the same start time. The original downgrade restored the old key but deleted all but one of such colliding gap rows; it has since been replaced by a guarded downgrade that refuses, deleting nothing, when two gap rows differ only by `connection_id` (see `RUNBOOK.md`). Candle and paper state were preserved.
- The prior synthetic results (214 MiB / 49,124 candles/s / 131 ms, then 503 MiB / 34,768.9 candles/s / 255 ms) are retained as historical observations, **not comparable regression evidence**. That harness used wall-clock-dependent windows and a different number of recovery observations according to time within the 4h bucket. See the matched third-review measurements below.
- Third-review affected regression set: **154 passed** (startup lifecycle, replay boundaries, backtest engine, mark ingestion, WebSocket manager, paper and market services).
- Branch: work is limited to `codex/phase-4-1-p0-a`; no merge or production action is part of the result. P0-A local verification is recorded, while host restore rehearsal, production migration, restart, and new paper evidence epoch remain deployment work.

### Third independent review corrections

- **R09 ingestion lifecycle:** `MarketService.start()` starts the real manager's independent mark-price stream before exchange-info loading or candle reconciliation. Starting all sockets later reuses this task. Startup cancellation/failure explicitly unwinds resources because Runtime cannot unwind a service whose start has not completed. The transport-level integration test restores a persisted position, holds recovery open, and passes stale, invalid and then current messages through the real stream read loop and parser; only the current price triggers its stop. It also checks entry blocking, task identity, cancellation, shutdown and mark-stream restart. Stream and per-position health report missing current marks.
- **R09 truthful history:** Operational readiness reassessment no longer rewrites `_recovery_stats`. A symbol can resume entries after verified live coverage and strategy warmup while its original historical report remains `PARTIAL`, with original counts and handoff status. Historical gap repair remains separately verified.
- **R11 replay bounds:** `load_research_bars()` returns only candles inside the assessor's approved full-bar interval. Parametrized loader-to-engine tests cover non-aligned starts/ends, known listing bounds, preserved warmup and an out-of-window extreme price that never reaches the strategy or evaluation. No execution-model changes are included.

### Final targeted R09 correction (reviewed base `c00c485233a4623408dd7a8738d347c43513800c`)

The reported dependency-ordering defect was independently reproduced. A strategy-created
position with persisted `max_bars=1` was restored after its fill-based deadline, while
the real symbol registry waited on a delayed exchangeInfo response. The real mark
stream's transport received two fresh messages. The first queued expiry; the second
raised `KeyError('AAAUSDT')` in `_fill_order`, logged and swallowed by EventBus before
that exchange handler reached protection. All four new parametrized cases failed on
this error before the fix.

The explicit policy is to retain the expiry order, with zero fills, until actual symbol
specifications arrive. `_fill_order` now returns on missing metadata and increments
`fills_deferred_missing_spec`, allowing the same mark to continue through protection.
Paper health reports `orders awaiting symbol specifications: <symbols>` while such
orders are pending. This reason clears when metadata arrives or protection cancels
the pending order. Missing metadata never receives invented tick or lot precision.
Metadata publication itself executes no fill: an outstanding expiry resumes only on
a subsequent live mark, using the supplied specifications and normal execution rules.

Stops and liquidation keep their existing pricing rules. A reduce-only order stalled
on metadata also no longer suppresses the existing target check. A protective exit
cancels the deferred expiry. This preserves mark-based stop execution (without guessed
tick rounding when specifications are absent), the existing liquidation model and
the persisted target price. Startup ingestion, historical recovery, research replay
and all new-entry readiness rules are unchanged.

The four transport-level regressions cover expiry after metadata, a stop crossing,
liquidation, and a target crossing before metadata. They run real registry initialization,
WebSocket manager/stream/parser and paper handlers, with mocked REST/WebSocket network
boundaries. They verify multiple fresh observations during the metadata delay, no
swallowed handler errors, zero premature expiry fills, observable degradation and
recovery, no fill on metadata arrival, current-mark execution afterward, cancellation
of superseded expiry, exactly one closure/outcome/balance change, blocked new entries,
and an empty ledger on a further restore after closure. The existing lifecycle tests
continue to cover startup cancellation, shutdown and stream restart.

Final verification commands (Windows Python 3.11.9, existing `.venv`):

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_startup_entry_readiness.py tests/test_paper_exchange.py tests/test_paper_service.py tests/test_mark_price.py tests/test_mark_price_sampling.py tests/test_websocket.py tests/test_market_service.py -q --tb=short
# 160 passed in 2.03s
.\.venv\Scripts\python.exe -m pytest tests -q --tb=short
# 547 passed, 7 skipped in 27.63s
.\.venv\Scripts\python.exe -m ruff check paper/exchange.py paper/service.py tests/test_startup_entry_readiness.py
# All checks passed
.\.venv\Scripts\python.exe -m mypy --explicit-package-bases paper/exchange.py paper/service.py tests/test_startup_entry_readiness.py
# Success: no issues found in 3 source files
git diff --check
```

Root-directory pytest discovery also finds ignored historical source archives under
`reports/phase41-review3-work`, causing duplicate `tests.conftest` import errors. The
full-suite command explicitly targets `tests/`, which contains every tracked test;
no current repository tests are excluded. PostgreSQL deployment rehearsal remains
separate. The matched benchmark evidence and AWS resource gates below are retained
unchanged, not remeasured for this narrow correction. No merge, AWS deployment/restart,
production migration, financial-state reset or P0-B work was performed.

### Matched performance evidence (third review)

`tools/benchmark_phase41.py` now fixes the end at `1800014340000` ms and the first
open at `1799985600000` ms. Both stages receive the same 479 one-minute observations
for each of 817 symbols (391,343 total), including identical OHLCV and constituent
windows. This ends one minute before the 4h boundary and retains 239 minutes in
each current 4h bucket. The old harness varied that retained window with the clock;
its recovery input count also varied independently of its advertised 479 inputs.

All 24 retained runs used the same Windows host, Python 3.11.9 executable/venv and
psutil 7.2.2, with the same input SHA-256
`edb4db86779e3979b453a139ca8bc4f1f1be147d07d235326b67fa3f6fb30bd2`.
The harness imported archived sources at `47294c0` and `123bdc3`, and the corrected
working tree. Each measurement ran in a fresh process, sequentially. One isolated
aggregation run, one isolated recovery run and three combined runs were made per
revision. Because grouped timing drifted, three further rounds alternated corrected,
`47294c0`, `123bdc3`. No tests ran concurrently. Raw results, including outliers, are
in [phase41_review3_benchmark.json](evidence/phase41_review3_benchmark.json).

| Revision | Isolated aggregation RSS (MiB) | Isolated recovery RSS (MiB) | Combined OS peak RSS range (MiB), alternating |
|---|---:|---:|---:|
| `47294c0` | 841.9 | 508.6 | 841.9–842.5 |
| `123bdc3` | 842.2 | 508.9 | 841.7–842.7 |
| Third-review corrections | 842.0 | 509.0 | 842.1–842.4 |

These stage values include the roughly 69 MiB interpreter/import baseline; the
incremental residency is approximately 773 MiB for aggregation and 440 MiB for
recovery. Stage RSS is sampled during work, and total process peak uses the OS
working-set high-water mark. The stages are sequential and their peaks must not be
added. The combined process disposes of the aggregation instance before recovery;
fresh isolated runs avoid mistaking retained allocator memory for recovery demand.

| Revision | Median aggregation candles/s | Median recovery seconds | Recovery seconds range | Maximum loop-lag range (ms) |
|---|---:|---:|---:|---:|
| `47294c0` | 50,987.8 | 9.809 | 9.807–9.982 | 256–318 |
| `123bdc3` | 50,250.6 | 9.845 | 9.658–9.977 | 272–349 |
| Third-review corrections | 49,681.9 | 9.756 | 9.730–18.120 | 303–334 |

Timing table: three alternating rounds, not the earlier grouped samples. The
corrected recovery outlier of 18.120 s is retained; grouped samples also slowed
to 17–18 s in both reviewed and corrected code. Host scheduling and power state
were not pinned, so small differences or isolated stalls cannot be attributed to
the code. Aggregation source is byte-identical across all three revisions (Git
blob `335080632d6be76c89927ec1d4d8fbbd9e1410fd`). No reproducible memory regression
or algorithmic timing regression was established, so no speculative runtime
optimization was applied. All combined runs used 817 mocked DB sessions, zero
REST weight, 3,268 forming bars, and five 500-row writes in two transactions.

Reproduce with the same harness and venv, setting `DAEVAI_BENCH_SOURCE_ROOT` to an
archived revision (unset for the current tree), then run each command in a fresh
process. Repeat combined runs while alternating revisions:

```powershell
.\.venv\Scripts\python.exe tools/benchmark_phase41.py --stage aggregation --out reports/aggregation.json
.\.venv\Scripts\python.exe tools/benchmark_phase41.py --stage recovery --out reports/recovery.json
.\.venv\Scripts\python.exe tools/benchmark_phase41.py --stage combined --out reports/combined.json
```

The existing t4g.small's historical 1.8 GiB usable / 0.9 GiB available figures do
not establish safe capacity for this workload. The runbook now sets a planning
floor of 1.1 GiB collector allowance plus measured PostgreSQL/other-service usage,
with at least 512 MiB available at peak and no sustained swap pressure. A matching
ARM/Linux rehearsal with real ingestion and storage is still required; the local
fixture excludes those costs and cannot certify production latency or headroom.
Production restore rehearsal, resource checks, actual migration and restart remain
deployment gates. No AWS or financial-state action was performed.

### Alternative implementation assessment (2026-11-27)

The assessment branch started with the same file tree as accepted main
`67f39eb271b92f6c656f025a974df8bea1c5f109`. The alternative source and tests
were unavailable in the workspace and GitHub refs, so coverage was compared
against the review's scenario list. Existing tests cover forced reconnect
dispatch and stop/start, repeated failures at the gap tracker, and duplicate,
conflicting and late candle constituents. The added mark-stream regression
drives its reconnect loop with a simulated keepalive close and two refused
connections. It verifies one non-recoverable gap with connection metadata,
degraded health throughout the outage and after socket reconnect, and recovery
on the first fresh mark. It exercises the transport's reported close, without
testing the WebSocket library's ping timer.

In an isolated source archive, five deliberate mutations were rejected by
their targeted baseline tests: bypass the strategy's candle quality check,
prefer the last duplicate unconditionally, allow lower quality to overwrite
stored candles in PostgreSQL, bypass the startup entry gate, and remove the
restored held-bar cursor guard. Every baseline passed. Repeat this approach
for future P0-B invariants once those contracts exist.

The aggregator already shares event objects across timeframe buckets, but
retains separate minute-keyed dictionaries. Profile a shared per-symbol
minute store with bounded lifetime first. A bitmap can compress presence
tracking, while corrected OHLCV still needs the winning minute values and
ranking information. An incremental accumulator must handle replacement
of extrema and boundary values, and preserve late-arrival grace and recovery
provenance. Profile compact payload storage and allocation at ingestion before
choosing a representation. Use the fixed 817-symbol input for comparisons.
Representative ARM/Linux capacity evidence and measured benefit are required
before changing aggregation. See the matched benchmark and AWS gates above.

The full suite passed all 555 tests with disposable PostgreSQL integration
enabled. Scoped Ruff and MyPy checks passed for the new regression.

On disposable PostgreSQL 18.6 at `f4a1c9d2e730`, the actual pre-P0-A writer
from `ce06259` failed with SQLSTATE `42P10`. Changing only its conflict target
in the isolated copy to `(stream, connection_id, started_ms)` inserted one
legacy-shaped gap and zero on retry. Two same-start gaps with distinct
connection IDs and recovery statuses stayed intact, as did the paper-state
sentinel and migration head. This qualifies the writer adaptation. Qualification
of a complete rollback release on a restored deployment-sized database remains
a pre-deployment step. The [runbook](../RUNBOOK.md#application-rollback-with-the-p0-a-schema)
records the procedure, backup and approval requirements, and P0-D provenance plan.

# DaevAI — Reconciled Implementation Plan (docs 01–10 vs. the real system)

**Date:** 2026-11-26 | **Status:** P0-A implementation authorized and completed locally; the remaining P0/P1/P2 ordering and owner decisions below remain proposals. No production change is made or implied by this document.
**Scope:** reconciles `docs/engineering/01–10` with the code and server as they stand after the Nov 22–24 work, `ROADMAP.md` (Nov 23 copy), `BACKTESTING.md` (Nov 24 rewrite) and the pasted server output.

---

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
| **DAI-22 lint/type debt in my own patch** (new) | n/a | **Fixed in the local repo** | In the Nov 26 zip `_open` returns `None` on all four early exits and `resolver.py` uses `def d`. Not confirmed on the server. `fix_lint_types.py` is still in the repo root and should be deleted afterwards | P0-D |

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
| Doc 05 gates research on W03/W11 (journal, multi-account) | Not needed for offline research. Only the P0 items gate it |
| Docs assume the research workload can share AWS | **No.** t4g.small has 1.8 GB RAM, ≈0.9 GB available, with the collector and Postgres on it. Run backtests and training locally or on a separate instance with a read-only snapshot (I already flagged the 1h whole-universe memory risk) |
| Docs 07/08 list `arch`, `hmmlearn`, LightGBM, Kronos, etc. | Local research environment only; never in the service venv; pin versions; license review first (doc 09 §5) |
| Docs say "all collected symbols" as the default universe | Superseded by the `usdt-perp-crypto` universe rule (PERPETUAL/USDT/COIN) |
| Doc 02 uses the 15-symbol `--symbols` run as "the baseline" | Keep it as a control but report the whole-universe number beside it; the 15 were picked retrospectively |
| Evidence boundary | Any change to paper decision or fill logic starts a new **evidence epoch**. Current epoch counts signals with `created_ms >= 1795453200000` (17:00 UTC Nov 23, after the cap fix). Record every later paper-affecting deploy in ROADMAP with its timestamp |

## 6. Work plan

Each item: files (re-grep; my patches moved line numbers), change, tests, acceptance, deploy note. Sizes: S ≤ 1 day, M ≈ 2–4 days, L > 1 week.

### P0 — small fixes that protect the evidence (do first, about one week)

**P0-A  Complete-bar gate and gap telemetry (DAI-03, 08; M).**
- Files: `market/candles.py`, `market/events.py` (add `complete: bool`, `expected_count`, `received_count` to `CandleClosedEvent`, default `True` for compatibility), `paper/service.py` (skip decisions on `complete=False`, log `paper_trading.skipped_partial`), `market/websocket.py` plus `storage/persistence_service.py` (emit gap events for trade and mark-price groups, not only liquidations), `storage/models.py` and `storage/repository.py` (stream-gap rows already keyed by stream).
- Deduplicate constituent minutes by open time in the aggregator (DAI-14) here, since it is the same code.
- Tests: restart mid-hour and mid-4h; missing minute; duplicate minute; shuffled minutes; stream disconnect produces a gap row with start/end.
- Acceptance: no signal on a partial bar; the Nov 23 14:38 UTC disconnect pattern replayed in a test yields gap rows; `audit_gaps.py` output unchanged on clean data.
- Deploy: additive. Restart at a 4h boundary; start of a new evidence epoch for paper (note the timestamp).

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
- Fix `code_version`: have the deploy step write a `VERSION` file (git short hash from the local repo) and let `detect_code_version()` read it when git is absent; add a manifest file (commit, args, symbols hash, date range, row counts) to every `run_backtest.py` output directory.
- Confirm the lint fix is on the server (`grep -c 'return None' backtest/engine.py`), delete `fix_lint_types.py` from the repo root; ruff and `mypy --explicit-package-bases` on touched files; README line 94 → `python main.py`.
- Acceptance: ruff/mypy clean on touched files; pytest 507 passed, 6 skipped (current count).

### P1 — research engine (offline, local machine; about 3–5 weeks)

**P1-A  Mark-price liquidation (DAI-01; M).** `backtest/data.py` loads aligned `mark_price_klines` for the same symbols and interval; `engine.py::_exit_level` evaluates liquidation on mark bars and stop/target on trade bars; strict mode reports and excludes symbols/bars without coverage (never forward-fill); keep the old mode as `--liquidation-source trade` for comparison. Prerequisite: re-run the failed ASTSUSDT mark-price backfill. Tests: only-mark-crosses, only-trade-crosses, gap open, stop+liquidation in one bar (conservative order), missing bars.

**P1-B  Per-trade diagnostics (W06; M).** Extend `TradeRecord` compatibly (new CSV columns at the end): initial risk, MFE/MAE within the holding interval only, signal-to-fill delay, gross executed PnL, fees, funding, net R. Do not subtract slippage twice. Reconcile: sum of trade PnL = equity change. Output the attribution questions of doc 02 §2 for the EMA control. This tells us whether the loss is gross or cost-driven (current evidence: zero-cost 15-symbol run is −1.4 %, so costs explain almost all of the loss, but a gross edge is not demonstrated either).

**P1-C  Feature module (W09; L).** `features/` (currently empty): pure functions on closed bars; returns, ATR %, EMA slope, ADX, relative volume, taker-buy imbalance, Donchian (excluding the current bar), funding level from `funding_settlements`. Versioned names, explicit `None` for unknown. Tests: hand-calculated fixtures, **prefix invariance** (appending future bars cannot change history), batch = incremental, nulls. Reject any snapshot whose max input time > decision time.

**P1-D  Walk-forward runner and robustness (W10, 07; L).** `research/{manifest,folds,runner,robustness}.py` reusing `Backtester`. Chronological folds (≥3), purge/embargo on holding intervals, untouched final window. **The Nov 2025–Nov 2026 year is already inspected and cannot be the holdout**; reserve the data collected from Dec 2026 onward (and paper) as prospective. Moving-block bootstrap on aligned portfolio returns, 1.5× cost stress, register every trial including failures. Tests: leakage, fold overlap, seed determinism, constant returns (Sharpe undefined, not 0).

**P1-E  Three candidates (W10; M each).** Donchian breakout, regime-filtered trend, cross-sectional momentum, each with a pre-registered hypothesis and parameter range; EMA control unchanged. A rejection is a valid result. Report on both the whole universe and liquid subset; include no-trade and take-every-trade baselines.

Acceptance for P1 as a whole: a decision report per candidate with net expectancy, a confidence interval, cost-stress result, concentration (top-10 trades and best day share; the cap-leak episode showed one day producing a fifth of the year's profit) and the explicit statement "pass / fail / insufficient sample".

### P2 — financial durability and Phase 5 risk (before any real-money step; about 3–4 weeks)

**P2-A  Durable account state (DAI-04, 05, 12, 15, 18; L).** Single DB transaction for fill + ledger snapshot + outcome (doc 03 Option A); funding replay from stored settlements on startup using exposure from fills; cursor pagination in `SignalStore.ordered_unresolved`; account/run id on `signals`, `signal_outcomes` and `paper_state.key` (additive migration, legacy account kept; never reset the balance). Only worth doing when a second paper account is wanted or live work starts. Tests: fault injection between each write; restart over 2,500 unresolved; duplicate funding replay; two accounts same timeframe.

**P2-B  Telemetry (DAI-07, 13; S).** Per-table accepted/persisted/dropped counters in `daevai-status`; bus handler-failure counters. No new infrastructure.

**P2-C  Phase 5 risk layer (W12; L).** Order: circuit breaker (daily loss, drawdown lockout persisted across restart) → aggregate stop-risk and gross-notional cap → correlated-group cap → trailing stops → sizing styles. Pending orders and reservations count in every limit (the paper cap leak is the template for the test). Concurrent-signal test (burst of N signals, shared margin). Statistical risk models (ES, shrinkage covariance; doc 07 §5) stay advisory.

### P3 — execution realism and parity (M, after P1)

**P3-A.** Parity harness (same recorded bars, one strategy, both engines; assert signals, sizes, exits, fees) with the known timing difference (next open vs ≈1 min after close) documented, not hidden. Spread/latency observations from paper fills; BBO collection only for a shortlisted subset and only after a storage budget (current growth: 173 GB database).

### P4 — models and external intelligence (not before P1 has a positive candidate)

Docs 07–10 apply, in their own order: baselines (logistic/ridge) → boosting → ranking → foundation models as optional features → external events. Preconditions: P1-C/D done, labels from the corrected replay (target-before-stop, timeout negative, raw outcome kept), calibration on a disjoint period, registry with SHA-256 and trusted loading (no untrusted pickle), shadow → isolated paper → owner approval. External intelligence starts with official Binance announcements in shadow mode; Grok/X only as an optional bounded provider with no keys or order access. Nothing here is built until P1 shows there is something worth ranking. All model families remain research candidates.

### P5 — dashboard API (parallel when convenient)

Read-only FastAPI with a read-only DB role and visible freshness/mock labels (spec F0 in ROADMAP). Not on the critical path.

## 7. Deployment rules

1. Develop and test locally (venv Python, `.\.venv\Scripts\python.exe`), deliver changed files individually, apply on the server with a patch script that keeps backups, run the full suite on the server (`pytest -q`), then restart only at a 4h boundary (00/04/08/12/16/20 UTC + 5 min).
2. Every deploy that touches decision, fill, risk or bar-completeness logic is a new paper evidence epoch: write the UTC time into ROADMAP and count outcomes only from the next full bar.
3. Migrations are additive; run `alembic upgrade` on a database copy first (the server has 774 GB disk; a copy of the 173 GB database is not needed — test on the small tables: `signals`, `signal_outcomes`, `paper_state`, new tables).
4. No restart or backfill repair without checking `daevai-status` first; after a restart, repair partial 15m/1h/4h bars with `backfill_history.py --overwrite --start …` until P0-A removes the need.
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
3. **Holdout:** agree that data from Dec 2026 onward (and the paper epoch) is the untouched prospective set, and the 2025–26 year is development data only.
4. **Order:** approve P0-A → P0-B → P0-C → P0-D, then P1, with P2-A deferred until a second account or live work is planned.
5. **Horizons/universe for first candidates:** 4h whole COIN universe (current paper setting) or restrict to liquid names?

## 11. What this plan deliberately does not do

It does not rewrite working services, add a broker or microservices, add a multi-tenant account model, start ML before a deterministic candidate survives validation, or trade real money. It does not treat the proposed PF > 1.2 / Sharpe > 1 floors as proof of edge; the gate is the positive cost-stressed confidence interval.

## 12. P0-A implementation handoff (local, 2026-11-26)

P0-A is implemented locally for DAI-03, DAI-08 and DAI-14. The change adds a fail-closed `COMPLETE` candle gate, explicit quality/provenance/count fields, idempotent constituent selection, chronological OHLC aggregation, a late-arrival grace period, and a bounded startup reconciliation of recent 1m observations. Recovery rows remain identifiable and can repair stored rows; recovered strategy intents are discarded. Paper warmup uses the trailing contiguous complete run. Existing-position mark-price exits remain active, and held-bar expiry is counted before the allowed-entry universe filter.

Each WebSocket connection family now records a gap with connection identity and duration. Kline gaps are marked recoverable and initially `PENDING`; trade, mark-price and liquidation gaps are non-recoverable. Startup recovery emits a separate `RECOVERED` or `PARTIAL` summary. The new status report bounds freshness checks to the last 24 hours and groups recent gaps by recovery state.

Migration `f4a1c9d2e730` adds candle metadata and gap identity/status. Existing candle rows deliberately migrate as `UNKNOWN` and are excluded from backtests and paper decisions until a trusted backfill repairs them. Deployment remains outstanding: back up the database, stop the collector, apply the migration, restart at a 4h boundary, and verify recovery and freshness. The detailed deploy and rollback steps are in `docs/RUNBOOK.md`; paper behavior and the evidence-epoch rule are in `docs/PAPER_TRADING.md`. This session did not connect to AWS or run the migration on any shared database.

Local verification: `pytest -q` **515 passed, 6 skipped**; Ruff passed for every changed source, test and migration file; MyPy passed for all 11 changed runtime modules; `alembic heads` reports `f4a1c9d2e730 (head)`; and `git diff --check` passed. Repository-wide Ruff still reports 65 findings outside the changed-file set. Repository-wide MyPy reports 79 errors across 10 test modules, primarily mock/fixture typing; the 11 runtime modules pass the scoped check. No database migration or AWS deployment was performed.

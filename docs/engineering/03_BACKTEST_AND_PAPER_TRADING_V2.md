# DaevAI — Backtest & Paper Trading V2

**Date:** 2026-11-24 | **Status:** proposed design and remediation specification

**Source:** `backtest/{engine,data,funding,models,metrics}.py`, `strategy/base.py`, `paper/{exchange,service,store,resolver}.py`, `portfolio/ledger.py`, `risk/engine.py`, `execution/base.py`, `storage/paper_store.py`, `docs/BACKTESTING.md`, `docs/PAPER_TRADING.md`; uploaded snapshot. See original review for exact source line references and findings DAI-01–18. AWS runtime has not been independently audited. No changes have been deployed.

## 1. Purpose and current failure modes

Backtesting measures historical economics under a specified execution model. Paper trading tests forward decision and execution behavior against live observations with virtual capital. Neither proves actual executable profits. The same EMA reference strategy currently drives both; historical results are negative, but actual current paper returns are unknown. Phase 4 defaults to 1h, all collected symbols if no list supplied, $10k capital, 1% risk, 3x leverage, 10 positions and 300ms latency. Historical results cover 15 liquid symbols and different periods; compare only matched configurations.

| ID | Priority | Problem | Required correction / dependency |
|---|---|---|---|
| EX-01 | P0 | Trade-price liquidation in backtest | DAI-01: mark-price replay |
| EX-02 | P0 | Indicative funding mislabeled/assumed; missed settlements | DAI-02/04/15: authoritative settlement reconciliation |
| EX-03 | P0 | Financial state can diverge after failed persistence | DAI-05/13: atomic transitions or durable journal |
| EX-04 | P0 | Incomplete or duplicate bars influence signals | DAI-03/14: completeness gate and repair |
| EX-05 | P0 | Optional target/expiry violate documented contract | DAI-06: enforce in shared validator |
| EX-06 | P0 | Limited restart processing and pending orders lost | DAI-12: scoped recovery and explicit cancel policy |
| EX-07 | P1 | Mark-price fills not executable market prices | DAI-11: explicit fill reference and execution modes |
| EX-08 | P1 | Fixed slippage, no spread/depth/market impact | Size-aware model with calibrated uncertainty |
| EX-09 | P1 | Backtest/paper different sizing, rounding, timing, universe | Parity harness; don't pretend bar and tick execution identical |
| EX-10 | P1 | Single account, weak isolation | DAI-18: strategy/portfolio/run identity |
| EX-11 | P1 | No excursion or detailed cost attribution | QR-02: shared trade analytics |
| EX-12 | P1 | Reports predate fill-model correction | DAI-10: versioned reruns |
| EX-13 | P1 | Portfolio-wide exposure and daily loss limits incomplete | Phase 5 dependency, not a Phase 4 defect |
| EX-14 | P2 | Candle hypothetical outcomes mixed with actual executions if queried incorrectly | Preserve verification source; never count hypothetical PnL as account return |

## 2. Establish common execution semantics

Keep existing `Backtester` and `PaperExchange` interfaces initially. Extract pure policy functions shared by engines for intent validation, position sizing, rounding, fee arithmetic, trigger selection, settlement and exit classification. Do not force tick and bar engines into one timing loop; their information sets differ. Document policy version in every report. Make decision time, eligibility time, order submit time, first fill, last fill and close time distinct. Entry cannot occur before closed signal bar and modeled latency. For backtest, fill next available eligible bar open, with an explicit stale-signal policy if bars are missing. Verify actual exchange rounding against contract metadata, not guessed precision. Reject if post-rounding size is below min quantity/notional, margin insufficient or entry moves beyond stop/target geometry. Expiry is explicit in bar/time terms; define whether starts at signal or fill, version migration and ensure consistency. Preserve reasons for every rejection.

### Trigger versus fill sources

| Purpose | Proposed policy |
|---|---|
| Signal | Complete closed trade-price candles / feature snapshot |
| Liquidation | Mark-price observations and margin policy; flat maintenance margin remains approximation until tier metadata modeled |
| Stop/target trigger | Explicit configured source (trade or mark); identical semantics per experiment |
| Executed market fill | Observable bid/ask or trade proxy with adverse slippage and latency |
| Limit fill | Conservative trade-through rule and liquidity assumptions |
| Valuation | Mark price, with stale-data flag |

Backtest mark-price candles must be aligned to trade bars and never forward-filled through unknown intervals. If both target and stop/liquidation could occur inside a bar, use deterministic conservative policy, record ambiguity and optionally replay lower-resolution bars if available. Don't infer exact intrabar path from OHLC. Missing mark-price history in strict research mode invalidates affected trades/window; alternative proxy mode labeled. Liquidation proceeds and fees must reconcile; verify isolated vs portfolio margin approximation. Keep mark price for valuation, not an assumed executable price.

## 3. Funding and financial reconciliation

Separate indicative funding snapshots from settled funding events. Proposed key `(symbol, settlement_ms, source)` with unique authoritative settlement, rate, provenance, observed_ms and actual interval. Retrieve historical settled events via exchange adapter with pagination/rate budget; confirm endpoint behavior and actual schedules before coding. No universal fixed eight-hour interval assumption in strict mode. Preserve original raw rows rather than rewriting them in place. Determine exposure held at settlement using immutable fills and position lifecycle, including positions closed before next polling cycle. Charge signed `direction * quantity * settlement_reference_price * rate` (positive paid), using specified settlement reference. Apply exactly once per account/position/settlement using unique idempotency key. Handle funding credits, partial positions, restart replay and late settlement updates; correction entries append, not silently overwrite. If settlement price unavailable, flag approximation and track coverage; block promotion where material.

Ledger persistence and outcome writes must represent one financial transition. Option A: transactionally append journal event, update position/account snapshot and outcome with one DB session. Option B: append durable journal/outbox, idempotently rebuild projections after crash. Choose A for smallest reliable change unless measured throughput necessitates B. Keep Decimal monetary math and quantization. On storage failure pause new entries, expose degraded state and reconcile; do not blindly discard risk-reducing updates. Define bounded retry, escalation and durable pending event handling. On restart verify snapshot checksum/version, replay from last sequence and reconcile all unresolved orders via cursor pagination, not single limit. Existing pending orders can be explicitly canceled/lost with reason if no durable continuation; never invent fills. Existing open positions must remain represented. Stop accepting signals until recovery complete; keep market collector alive independently.

### Invariants and failure tests

- Cash/equity/margin reconcile to documented ledger equations, using actual convention for reserved margin; fees and funding counted once.
- Every closed position has one terminal outcome and traceable fills; retries cannot duplicate financial postings.
- Crash between fill and snapshot, between snapshot and outcome, during funding, during partial fill, and during startup pagination yields identical recovered accounting or explicit unresolved state.
- Replay duplicate settlement, delayed funding after exit, positive/negative funding, changing interval, missing event and partial exposure.
- Persist failure prevents new exposure; restart restores account without resetting cash or positions. Test two simultaneous accounts on same symbol and timeframe.

## 4. Execution realism and cost calibration

Use modes rather than claiming precise execution from inadequate data:

| Mode | Inputs | Use / limitation |
|---|---|---|
| Legacy | current fixed slippage and mark/next-open approximation | regression comparison only |
| Bar realistic | trade OHLC, aligned mark OHLC, turnover and calibrated spread/slippage proxy | long-history strategy screening; intrabar unknown |
| Tick proxy | live trades, mark, measured timing; BBO if added | forward paper and execution diagnostics |
| Depth-aware | BBO/depth summaries or snapshots, size and participation | future candidate; queue position still uncertain |

For market buy use ask or trade-price proxy plus adverse impact, sell use bid minus impact; do not add half-spread twice if using BBO. Suggested model: expected adverse price fraction = half-spread proxy + k*(order_notional/trailing_liquidity)^alpha + latency premium; parameters estimated from independent observations, not fitted to target profits. Bound and stress model; if no calibration data call it assumption, not measurement. For limits do not guarantee full fill from touching price; conservative trade-through and available quantity participation; include missed fills and queue uncertainty. Existing configurable partial fills are synthetic; validate order lifecycle, not venue fidelity. Fees per execution type/notional with actual fee schedule version or explicit assumed rates. Funding is signed and horizon-aware. Distinguish mark-to-market PnL from realized execution PnL. Keep stale-data/time thresholds and uncertainty flags.

Avoid raw full-depth retention across all symbols on current AWS server without resource study. Start with small BBO sampling or aggregate spread/depth for a controlled subset if authorized. Existing collector remains independent. Use observed live paper price references to compare simulated assumptions, but no real fill data means market impact remains uncertain. Stress 1x/1.5x/2x costs, latency, gaps and size (proposed scenarios), not as guarantees.

## 5. Detailed attribution and diagnostics

Extend `backtest.models.TradeRecord` or introduce a compatible versioned diagnostic sidecar; don't break CSV consumers. Paper should emit equivalent records via fills/journal and existing `signals`/`signal_outcomes`. Minimum per-trade fields:

| Group | Fields |
|---|---|
| Identity | run_id, account_id, strategy_id/version, signal_id, position_id, symbol, timeframe, direction, policy_version |
| Decision | created_ms, feature snapshot ID, regime, liquidity bucket, score, rationale, data quality, intended stop/target/expiry |
| Execution | order_id, eligibility_ms, submit_ms, fill_ms, reference price/source, fill price, qty, fee, slippage estimate, latency, fill type, rejection reason |
| Exit | close_ms, trigger source/price, fill price, reason, ambiguity flag, duration |
| Economics | initial cash risk, gross executed PnL, fees, signed funding, net PnL, net R, reference gross PnL, slippage attribution |
| Path | MFE, MAE, time to each, resolution, observation coverage, path incomplete flag |
| Portfolio | equity before/after, exposure at entry, concurrent positions, margin, risk decision |

Use formulas in 02. For multi-fill calculate weighted entry and per-fill fees, maintain initial risk definition and disclose any scaling. MFE/MAE use only observations within actual exposure interval; OHLC ambiguity must be marked. Separate economic attribution (gross/reference/fees/slippage/funding) from causal claims (regime, entry timing, exit policy). Diagnostic examples: high MFE followed by loss may indicate exit opportunity but not prove trailing stop would improve net results; low MFE and high early MAE suggests poor entries; stratify with prospective tests. Measure missed opportunities from rejected signals separately as counterfactuals; candle outcomes have R only, no actual PnL. Include rejection rates by reason and opportunities filtered by data quality.

### Backtest/paper comparison harness

Capture deterministic fixtures of closed bars, mark ticks, funding, metadata and accepted signal IDs. Run both with same strategy state warmup, universe, risk, initial balance, trigger policy, fees and reference prices. For exact parity tests synthesize ticks consistent with bar path and choose same fill timing/rounding policy. Assert signals, direction, risk decisions, fill qty, cash changes, funding and terminal reason; use explicit decimal tolerance per instrument and report mismatch. Then test realistic tick replay with differences expected due to intrabar ordering, mark/last divergence and timing; explain each divergence, don't require identical PnL. `tests/test_paper_service.py` has existing parity tolerances; extend them. Keep separate model version and matched evaluation window in reports.

## 6. Independent multi-strategy paper portfolios

Current `paper_state` key is network/timeframe and signals/outcomes are not fully scoped for concurrent strategies. Introduce stable account_id + strategy instance/version + run_id; scope orders, positions, snapshots, signal IDs, reconciliation and queries. Shared feed and feature cache; independent strategy states, ledgers, risk limits and execution queues. Start with EMA control + one challenger, then scale to three or more only after memory/DB load tests. Give equal virtual capital and comparable execution assumptions, but record strategy-specific horizons/risks. No cross-account access, shared position cap or implicit balance transfer. One account may later combine approved strategies through Phase 5 allocator; not initial A/B test.

Migration: additive nullable columns, backfill known legacy account only after validating identity, dual-read compatibility, populate non-null for new records, scoped indexes/unique keys, dry-run migration on copy. Existing `signal_id` references preserved. Do not clone active ledger balances into challengers; create independent explicitly initialized accounts. Keep old baseline history and prevent two writers for same account via lease/unique ownership. Rollback must preserve journal and new records; disable new account activation rather than deleting data.

## 7. Read-only AWS evidence collection

Use existing deployment credentials locally; never export secrets, `.env` or raw account JSON. Capture deployed commit and migration head, sanitized paper settings, timeframe/universe, account start time, uptime/restarts and collector health. Export bounded report aggregates and trade-level rows. Verify schema on deployed revision first. The following query follows documented fields in `docs/PAPER_TRADING.md`; use read-only role and bounded interval.

```sql
BEGIN READ ONLY;
SET LOCAL statement_timeout = '10s';
SELECT s.strategy_name, s.timeframe, s.direction, o.outcome,
       COUNT(*) AS trade_count, AVG(o.r_multiple) AS avg_r,
       SUM(o.net_pnl) AS net_pnl, SUM(o.fees) AS fees
FROM signals s JOIN signal_outcomes o USING (signal_id)
WHERE o.verification_source = 'paper_exchange'
  AND o.exit_ms >= extract(epoch FROM now() - interval '7 days') * 1000
GROUP BY 1,2,3,4 ORDER BY net_pnl;
SELECT status, reason, count(*) FROM signals
WHERE created_ms >= extract(epoch FROM now() - interval '7 days') * 1000
GROUP BY 1,2 ORDER BY count(*) DESC;
ROLLBACK;
```

Also export metrics/trades/equity from corrected baseline, actual paper trades for matched period, funding provenance, incomplete candles, stream gaps, persistence errors and restart reconciliation evidence. Use bounded batches and resource limits; run expensive queries against research copy. Current data could show paper profits or losses; neither inferred from old backtest. Inspect before any configuration adjustment.

## 8. Acceptance and rollout

- [ ] DAI findings independently verified on deployed revision; confirmed defects fixed or explicitly scoped.
- [ ] Trigger/fill sources distinct; no lookahead; missing/ambiguous data visible.
- [ ] Funding reconciliation survives restarts and delayed events exactly once.
- [ ] Durable financial transitions and failure injection tests pass; no lost/duplicate outcomes.
- [ ] Protection contract enforced; stale/invalid signals rejected with reasons.
- [ ] Matched execution parity harness passes; realistic differences documented.
- [ ] New trade attribution reconciles reference and executed PnL without double-counting.
- [ ] Baseline rerun, old reports preserved, matched paper metrics generated.
- [ ] Isolated accounts cannot share state or resolve each other's orders; load test demonstrates collector unaffected.
- [ ] Controlled paper canary and restart tests meet agreed resource, latency, data-quality and accounting gates.

Roll out pure shared policy and tests first; then funding and persistence migrations; then versioned cost and analytics; then isolated portfolios. Do not run duplicate production writers or reset existing balances. Keep paper mode; live capital deployment requires Phase 5/6 safety and research gates. This is a design proposal, not proof of current AWS incidents or completed remediation.

---

## 9. HEAD integration: P2-A durability and P3-A parity (2026-12-13)

[11 §6A](11_RECONCILED_IMPLEMENTATION_PLAN.md#6a-head-audit-integration--canonical-work-ownership-2026-12-13) governs sequencing; [13 F01–F04, F08–F11, F14](13_PHASE_4_1_HEAD_AUDIT_AND_REMEDIATION.md#3-finding-register) gives pinned source, failure scenarios and detailed tests. P0-B serializes ledger snapshots and blocks new exposure when persistence fails; it does not transactionally commit outcomes/fills. P0-C settled history is implemented for replay, not durable paper funding. Do not reopen either package wholesale.

### P2-A — financial unit of work (F01)
Option A is selected by doc 11: one DB transaction for durable fill/exposure identity, ledger snapshot/version, signal transition and outcome when applicable. A single authorized writer per account; stale durable revisions fail. Define the provisional in-memory vs committed state boundary, shared store session, idempotency keys and post-commit notification/retry policy (outbox only if justified). Keep exits active in degraded mode and block/cancel new exposure until reconciled; never announce durable success precommit. Test failure before/after each write, crash after commit before event, duplicate/retry, stale writer, partial fills and all exit types in disposable PostgreSQL. Expected: one complete or rolled-back durable transition, no mixed snapshot/outcome.

### P2-A — settlement replay (F02/F14)
Reconstruct historical exposure from durable fills including closed/reduced positions, using authoritative raw settlement time; define exact-boundary convention, signed Decimal cash flow and network/account/instrument/settlement identity. Book dedup and ledger update atomically; late conflicting evidence is a reconciliation issue, not silent overwrite. Missing exposure/rate/price evidence is explicit; distinguish estimated mark and unknown accounting, block new exposure when equity uncertain. Bounded startup and repair replay; never guessed retroactive debits or balance reset. Durable uniqueness is authoritative; bound/evict _funding_done only with safe replay proof. Test downtime across multiple settlements, old snapshot ordering, duplicate restart, partial quantity, close before poll, rate signs, conflicts, missing mark and failed booking; verify hand-calculated ledger reconciliation.

### P2-A — isolation, recovery and decision audit (F03/F08/F09/F11)
- Add account/run scope to every signal/outcome/state/fill/funding read/write/join and identity, additive legacy mapping, one writer; no truncated-name collisions. Run/epoch distinct from continuing account. Before separate challenger, prove two same-network/timeframe accounts cannot affect each other.
- Replace single-limit unresolved scans with scoped keyset (created_ms, signal_id), stable upper bound, bounded progress/resume and fair deferred reconsideration. Missing candles remain unresolved. Tests >2500 and >CLI batch, ties, concurrent status updates, permanently undecidable old rows ahead of resolvable rows, restart and wrong-account.
- Store non-storable invalid intents in a bounded sanitized decision envelope (ID, account/run, strategy/version, decision/bar timestamp, symbol, reason/type). Do not coerce bad prices/expiry or score invalid records. Preserve current validator. Test non-finite/type/overflow, no fill/outcome, redaction and audit write failure.
- Choose durable pending-order restore/reconcile or durable cancellation-on-restart with terminal reason and reservation release exactly once; protect filled portions, no blind resubmission. Test never-filled, partial, reduce-only, crash and duplicate restart. Phase 6 remote order reconciliation is separate; local paper policy cannot substitute.
- F01/F02/F08 are required even for integrated single-account model paper. F03 is required before independent challenger. F09/F11/F14 are owned here, consumed by P3/P4/Phase 6; use shared contracts, not model-specific stores.

### P1-A / P3-A — separate trigger and fill semantics (F04/F10)
P1-A owns aligned mark liquidation in historical replay with strict coverage and labelled trade compatibility (02 §9). P3-A owns recorded-stream comparison: same frozen strategy/cohort, bars/marks/specs, costs and risk; compare decision time, actual fill, quantity, trigger domain/price, exit reason/time, fees/funding/gross/net. Current paper expiry is actual fill timestamp + max_bars × timeframe and fresh post-deadline mark; backtest expiry is Nth bar close. Do not alter the protective rule without approval. Explicit ambiguity/tolerances per dimension; test delayed/out-of-order/stale mark, gap, touch/through, liquidation, funding boundary, restart and partial fills. Reproduce rejected mark handling before patching; escalate a reproduced safety regression immediately. No fabricated fresh marks or unbudgeted BBO. Expected: attributable, repeatable parity within registered tolerances, not tick equivalence from OHLC.

Evidence, migration and rollback requirements: 13 §7; retain legacy balances/positions and all original P0 regressions. This update specifies work, not completed code.

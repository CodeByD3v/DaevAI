# DaevAI — Consolidated Technical Solutions & Quantitative Improvement Specification

**Date:** 2026-11-24  
**Status:** Proposed implementation specification; verify against deployed revision before editing.  
**Scope:** Phase 0–4 corrections, Phase 4.1–4.5 research extensions, Phase 5 risk, and subsequent integration.  
**Companion:** [Master implementation plan](05_MASTER_IMPLEMENTATION_PLAN.md). This document describes how to solve the problems; Document 05 retains the historical work-ID register; Document 11 §6A governs current sequencing and gates.

## 1. Engineering decision

Retain the working asynchronous runtime, event bus, Binance USD-M collection, PostgreSQL storage, strategy protocol, historical replay, paper exchange and portfolio ledger. Do not replace the platform or introduce microservices merely to support research. The owner reports that the AWS deployment is working from collection through validation. Independent AWS access was not available in this review. A source finding is not necessarily an active production incident; a proposed enhancement is not a defect in a completed phase.

The reviewed historical EMA baseline has no demonstrated profitable edge. The documented 4h net return was -36%, 1h net return -96.6%, and 4h zero-cost return -7.3%; these are old experiments, not current AWS results, and predate a fill-model correction. The gap of 28.7 percentage points between the two 4h runs includes path-dependent portfolio effects and is not an exact attribution of fees. The strategy is an engineering control, not a production alpha model. No proposed strategy or AI model is guaranteed profitable.

### Target architecture

```mermaid
flowchart TD
    A[Existing Binance ingestion] --> B[Quality and reconciliation]
    B --> C[Canonical point-in-time observations]
    C --> D[Shared versioned feature engine]
    D --> E[Regime and liquidity context]
    E --> F[Strategy registry and candidate signals]
    F --> G[Eligibility and expected net edge ranking]
    G --> H[Portfolio risk and allocation]
    H --> I[Backtest or paper execution]
    I --> J[Atomic financial journal and attribution]
    J --> K[Research reports and model monitoring]
    K --> L[Controlled offline experiments and validation]
    L --> F
```

Feedback is an approved offline research and promotion process, not a permission for a model to change active trading parameters automatically. Live execution is a future gated adapter. The historical and live paths share contracts and feature definitions, not necessarily execution timing or data resolution.

## 2. Correctness solutions: all original findings

Use the exact source paths and reproduction details in [01](01_CODE_REVIEW_PHASE_0-4.md). Preserve stable DAI identifiers; the W identifiers below match Document 05. Revalidate before implementing; skip resolved findings with evidence.

| Finding | Work | Technical solution | Required verification |
|---|---|---|---|
| DAI-01 Mark-price liquidation | W05 | Align historical mark-price bars to position time; separate trigger and executable fill reference; apply documented margin model | Mark/last divergence fixture, gaps, ambiguous stop/liquidation order, missing mark coverage |
| DAI-02 Funding semantics | W02 | Store indicative observations separately from authoritative settled events keyed by symbol and actual settlement time | Snapshot next-time mismatch, variable settlement schedule, signed rates, duplicate imports |
| DAI-03 Partial bars | W01 | Require complete aligned constituent set; quarantine incomplete bars; reconcile after startup before signal use | Restart mid-hour, missing minute, late repair, no invalid signal |
| DAI-04 Offline funding | W02 | Replay settled events against historical exposure reconstructed from fills; idempotent charge journal | Restart spanning multiple settlements, repeated recovery, closed positions |
| DAI-05 Non-atomic financial state | W03 | Commit fill, journal, position, order and applicable outcome transitions atomically; publish after durable commit | Fault injection between writes, crash/replay, exact balance invariants |
| DAI-06 Protection contract | W04 | Shared validation of stop, target, expiry, direction, finite values and actual fill geometry | Invalid signals rejected consistently across engines; expiry and gap fixtures |
| DAI-07 Discarded storage batches | W01 | Bounded queue with recoverable spool or explicit loss record, backpressure, retry/dead-letter path | DB outage, process crash, replay duplicates, disk cap, visible degraded health |
| DAI-08 Stream-gap coverage | W01 | Extend per-stream health and gap records, distinguish reconnect from confirmed missing observations | Trade and mark stream interruption with collector still running |
| DAI-09 Irrecoverable history | W01 | Track coverage/provenance; backfill only supported observations; null unknown intervals | Irrecoverable liquidation/tick gaps remain explicit, never synthetic zeros |
| DAI-10 Outdated baseline | W05 | Immutable versioned reruns after corrections on matched datasets | Report commit/config/data manifest, reproducible results, no overwrite of old runs |
| DAI-11 Fill and margin realism | W07 | Separate mark trigger, last/BBO execution reference, spread/slippage and margin assumptions | Fill-side tests, partial fills, gap policy, cost stress, tier assumptions documented |
| DAI-12 Recovery pagination | W03 | Scoped stable cursor over unresolved items with idempotent processing | More than 1,000 unresolved items, restart mid-page, concurrent arrivals |
| DAI-13 Event delivery | W03 | Define per-event delivery guarantees, unique IDs, bounded queues, outbox for financial events where needed | Duplicate/redelivery, consumer failure, ordering and overflow tests |
| DAI-14 Candle uniqueness/order | W01 | Key constituents by aligned open time; deterministic rebuild; handle late arrivals explicitly | Duplicate, reordered and corrected constituents produce canonical result |
| DAI-15 Funding timing | W02 | Attribute funding to exposure at settlement, not exposure at poll time | Position closes after settlement before poll; partial fills around boundary |
| DAI-16 Startup docs | W08 | Confirm actual runtime entrypoint and service unit; update README/runbook | Clean environment startup smoke test with safe settings |
| DAI-17 Weak strategy | W06/W10 | Preserve EMA control; diagnose gross/net expectancy and develop independent hypotheses | Matched experiments, out-of-sample results and honest rejection |
| DAI-18 Account scope | W03/W11 | Portfolio/run/strategy identity in orders, fills, ledger, state and outcomes; preserve legacy balances | Two accounts on same symbol, migration, restart and no cross-account mutations |

### 2.1 Data integrity implementation

Canonical candles have symbol, timeframe, open/close timestamps, OHLCV, source, revision, quality state and provenance. For a derived 1h bar, expect the 60 distinct aligned 1m opens; for 4h expect 240. Validate finite values, nonnegative volume, high/low consistency and timestamp alignment. A count alone is insufficient: compare the actual timestamp set. Use exchange-native bars as reconciliation reference when available. Closed does not imply complete. A repaired bar may update research data but must not retroactively trigger a live decision. Preserve an audit trail of revisions and the original availability time.

Bound ingestion queues and measure oldest-event age, drops, reconnects, database latency and disk headroom. Use idempotent writes. For critical durable buffers, specify capacity and behavior when storage is full; pause affected signal generation and expose degraded health rather than silently losing observations. For irrecoverable feeds, record coverage limits. Do not promise exact historical liquidation reconstruction from snapshot streams.

### 2.2 Funding, liquidation and financial durability

Use actual settlement times and signed settlement rates, not a fixed assumption that all symbols settle every eight hours. Charge the signed position notional at settlement using an explicit reference-price policy. Reconstruct exposure using fills and timestamps, including positions already closed when the settlement is discovered. If the reference price is unavailable, mark the charge unresolved or explicitly estimated; never silently report exact accounting. Unique charge key must include account, instrument, settlement and the relevant exposure identity. Reconciliation is repeatable without duplicate effects.

Use mark price to evaluate liquidation, with execution modeled separately. Document isolated/cross margin, maintenance margin, tiers, fees and liquidation ordering; do not claim exchange-exact liquidation without implementing the matching margin model. If mark history is missing, exclude or explicitly label approximate runs. If multiple barriers are crossed in one bar and the order is unknown, use a declared conservative policy or higher-resolution evidence; report ambiguity.

Financial transactions should have an immutable event ID, account ID, order/fill reference, signed amounts, currency, timestamps and configuration version. Use Decimal or database NUMERIC for money. An atomic transaction or a durable journal with deterministic projection must ensure restart consistency. Never acknowledge an uncommitted fill as durable. On persistence failure, halt new simulated exposure, preserve a safe risk-reducing path and raise a health alert; do not simply continue trading with diverged memory. Test crash before/after commit and publication. Reconcile legacy accounts before migration; do not reset existing balances.

## 3. Establish the true cause of losses (W06)

Before changing EMA parameters, export actual AWS `metrics.json`, `trades.csv`, `equity.csv`, executed paper outcomes, rejection reasons, account start/end state and sanitized configuration. Match time range, symbols, strategy parameters, risk policy, costs and data version. Keep hypothetical candle-resolved outcomes separate from executed paper fills. Report historical and forward periods separately. Re-run the documented 1h/4h control after correctness fixes, first with realistic costs, then with explicitly zero costs including funding, and compare matched trades as well as full compounding simulations. Use cash/no-trade and appropriate matched-risk benchmarks.

### 3.1 Attribution equations

Let direction d be +1 for long and -1 for short, q quantity, E/X executed entry/exit, and E_ref/X_ref explicitly defined reference prices.

```text
reference_gross = d*q*(X_ref-E_ref)
executed_gross  = d*q*(X-E)
execution_cost  = reference_gross-executed_gross
net_pnl         = executed_gross-fees-signed_funding_paid
initial_R_cash  = q*abs(E-initial_stop)
net_R           = net_pnl/initial_R_cash
```

Execution cost can be negative (price improvement). Do not subtract spread/slippage again if embedded in executed prices. Funding can be a credit. For partial fills use quantity-weighted or fill-level accounting with a declared allocation policy. Reconcile trade totals to account-level changes, including open-position valuation and external transfers if applicable.

Track MFE and MAE as maximum favorable/adverse signed price excursion over actual holding interval, optionally normalized to initial R. For OHLC data, report path ambiguity and avoid using the full exit candle after an intrabar exit as if observed before it. Record signal-to-fill latency, post-entry returns, hold duration, stop distance, fee, funding, exit reason, liquidity and regime at decision time. Group by symbol, direction, timeframe, regime, liquidity, holding time and exit type; include sample size and uncertainty. Store rejected signals separately.

| Observed evidence | Next investigation |
|---|---|
| Negative gross expectancy | Entry hypothesis or exit design; no fee optimization can establish a gross edge |
| Positive gross but negative net | Turnover, spread, fees, funding, order size and cost-aware selection |
| Immediate adverse moves | Signal timing and entry quality |
| Positive MFE followed by losses | Exit-policy hypothesis; validate on new data |
| Frequent stop then reversal | Stop geometry and volatility context; avoid retrospectively optimizing on holdout |
| Losses concentrated in range regime | Test regime filter versus unfiltered control |
| Losses concentrated in illiquid symbols | Point-in-time eligibility and realistic fill assumptions |
| Backtest/paper mismatch | First reconcile timing, prices, state, data and cost assumptions |
| Portfolio drawdown despite favorable individual trades | Exposure, correlation, sizing and compounding |

These are diagnostic hypotheses, not established causes of the AWS account's results.

## 4. Feature engineering and market intelligence (W09)

Implement a shared versioned feature provider in the existing `features/` boundary. Batch historical and incremental live implementations must have equivalent output at the same decision timestamp and input availability. Every feature declares source, version, parameters, units, lookback, warmup, missing-data policy and maximum input availability time. Reject future-conditioned or stale snapshots. Do not compute rolling normalization on the entire dataset before splitting it.

| Feature family | Initial implementation | Later or conditional |
|---|---|---|
| Price/volatility | Returns, EMA slopes, ATR%, ADX, RSI, realized volatility, prior Donchian range | More complex market structure only if causal |
| Volume | Relative volume, trailing Z-score, taker-buy imbalance | Exact trade VWAP where coverage supports it |
| Derivatives | Funding level/Z-score, as-of OI change, mark/index divergence | Funding/OI research only with adequate history |
| Trade flow | Signed volume, intensity and cumulative imbalance | More granular models limited by retention |
| Liquidations | Observed signed notional/intensity and quality flags | No claim of complete liquidation stream |
| Cross-sectional | Trailing risk-adjusted returns, ranks, BTC/ETH relative returns, correlation and breadth | Point-in-time membership and synchronized watermark |
| Liquidity | Trailing quote turnover, trade count and range proxy | BBO/depth and market impact after measured need and storage review |
| Temporal | UTC hour/day, listing age, settlement proximity | External context only if acquired and versioned |

A feature snapshot includes symbol, timeframe, decision timestamp, feature-set version, values, missingness/quality flags and max availability timestamp. Required tests: hand-calculated fixtures, prefix invariance, historical/live parity, duplicate/late observation behavior, null propagation and bounded memory. Unknown observations are not zero. OI changes do not alone identify the direction of new positioning.

### Market intelligence and opportunity selection

Keep collecting the full intended universe; do not conflate market transport with trade eligibility. At each decision, reconstruct the eligible universe using listing/status and trailing liquidity available at that time. Classify trend direction, trend strength and volatility with transparent rules first (e.g. ADX, slope and trailing percentile); include unknown and extreme-volatility states. Use training-only thresholds and optional hysteresis. Compare filtered and unfiltered controls; regime labels are uncertain estimates, not ground truth. Later test filtered HMM probabilities or change-point methods, not future-smoothed states.

The opportunity layer screens freshness, liquidity, regime suitability, available costs and portfolio constraints; it ranks eligible candidates by conservative expected net return or utility. Initial rule scores are not probabilities and must be validated. Preserve candidate and rejection reasons. Permit no trade. Use estimated round-trip fees, spread/slippage, signed expected funding and impact without double counting. Where costs or edge are unknown, reject or keep the candidate in research-only mode. The risk engine remains independent of ranking.

## 5. Strategy and research engine (W10)

Keep EMA 12/26, ATR(14), 2 ATR stop, 3 ATR target and 48-bar expiry as a versioned control, subject to the actual deployed configuration. Do not silently replace it with a tuned version. Use a strategy registry and fresh instances per experiment/portfolio; adapt the existing Strategy/TradeIntent interface before replacing it. Separate candidate generation from position sizing and execution.

| Candidate | Falsifiable research hypothesis | First test |
|---|---|---|
| Regime-filtered trend | Trend filter improves net expectancy relative to EMA control | Same data/risk/cost with and without filter |
| Donchian breakout | Crossing prior range predicts persistence | Prior N-bar high/low excludes current bar |
| Cross-sectional momentum | Relative past strength predicts subsequent relative return | Point-in-time ranks, matched exposure, turnover |
| Volatility breakout | Compression followed by expansion improves directional expectancy | Causal compression threshold and volume confirmation |
| Mean reversion | Extreme standardized deviation reverses in suitable regimes | Range-only versus unfiltered, structural-break stress |
| Funding/OI | Positioning/carry context adds predictive information | Availability-aware ablation of funding and OI features |
| Order flow | Lagged signed volume predicts future price moves | Horizon/latency/cost stress, coverage restriction |
| Liquidation exhaustion | Observed forced flow plus stabilization predicts reversal | Explicit coverage, no future confirmation |
| Statistical arbitrage | Hedged residual reverts after costs | Later: multi-leg margin, hedge and execution risk |
| ML ranking | Learned ranking improves net outcomes versus simple rules | Later: frozen holdout and shadow inference |

Start with Donchian, regime trend and cross-sectional momentum because they can leverage existing candle history. These are experiments, not recommended live trades. Keep additional hypotheses registered but defer derivative and microstructure candidates until coverage supports them.

### 5.1 Experiment protocol

1. Register hypothesis, feature versions, strategy commit, allowed parameter grid, universe rule, horizon, target, costs, risk, random seed, data snapshot and acceptance criteria before running.
2. Use chronological training/calibration and at least three forward folds where feasible; purge overlapping label windows and apply appropriate separation/embargo. Fit transforms only on allowed training data. Reserve a final untouched holdout.
3. Run baseline, candidate, feature ablations and matched-risk comparisons. Track every trial, including failures; no selective reporting. Record data quality and rejected signals.
4. Stress fees, slippage, funding, latency, gaps, liquidity, parameter perturbations and market regimes. Use block bootstrap or another dependence-aware resampling approach for uncertainty and drawdown scenarios, not independent trade shuffling as the only test.
5. Report net expectancy, profit factor, Sharpe with declared annualization, drawdown, turnover, exposure, trade count, confidence intervals, concentration and cost sensitivity. Consider multiple testing and selection bias; thresholds alone do not prove an edge.
6. Promote only frozen strategy/config versions with positive out-of-sample net expectancy and adequate evidence. Proposed initial targets: PF >1.2, Sharpe >1, predefined drawdown budget, adequate sample size and cost-stress resilience. These are research targets, not universal standards or guaranteed profit. If no candidate qualifies, retain cash/control and continue research.

An experiment manifest should contain `run_id`, source revision, dataset hash or snapshot ID, strategy/config/feature versions, universe and split definitions, costs, seed, output paths, timestamps and status. Store immutable reports and trade/equity artifacts. Use bounded AWS workers or research copies; do not starve ingestion with expensive historical queries.

## 6. Backtest and paper execution improvements (W07/W11)

Use shared definitions for decision timestamp, order intent, expiry, risk sizing, fees, funding, mark trigger, execution reference and exit precedence. A signal based on a closed bar cannot receive an impossible fill before its decision. A stop/target barrier being crossed is not evidence that the order filled at that exact price. Model gaps, latency, partial fills and price improvement explicitly. Keep existing conservative rules where justified and expose assumptions in every report.

Paper fills should use an executable reference (last trade as an explicitly approximate proxy, or side-specific BBO when collected) rather than mark price by default. Introduce spread, slippage and size/liquidity calibration progressively. Record the reference price/time, execution price/time and quantity. Do not invent depth or queue priority from candle data. Use an execution parity harness with identical recorded events and strategy configuration to compare signal, order, fill, funding, position and account transitions. Different historical resolutions may legitimately produce different outcomes; report them rather than force equality.

### Independent forward portfolios

Use one AWS collector and shared feature computation; isolate strategy state, paper account balances, orders, fills, risk limits, positions and reporting. Begin with one existing EMA control and one validated challenger, then expand only after resource and correctness tests. Illustrative equal initial virtual capital: $10,000 each, with matched risk policies and observation windows. Do not reset the existing paper account to achieve this; create separately identified new experiments.

Proposed additive identities: `portfolio_id`, `strategy_id`, `strategy_version`, `run_id`, `signal_id`, `order_id`, `fill_id`, `event_id`. Define foreign keys and uniqueness within the right scope. Migration should assign legacy rows to an explicit legacy portfolio, verify counts and equity, then enable scoped writes. Preserve separate hypothetical signal outcomes. Recovery must paginate per account and restore pending orders or explicitly cancel/reconcile them with an audit record. Test simultaneous same-symbol positions in independent accounts and failure isolation.

Forward assessment requires comparable data and execution assumptions, stable accounting, sufficient independent observations and uncertainty reporting; a few profitable days are not sufficient. Paper success is not proof of real fills.

## 7. Advanced portfolio risk (W12 / Phase 5)

Independent sizing is not portfolio allocation. With the documented example of 1% equity risk per trade and 10 simultaneous positions, aggregate nominal stop risk is 10% equity, before gaps and execution costs. This is not a worst-case bound. Introduce independently enforced limits for gross/net notional, aggregate stop risk, margin utilization, per-symbol and correlated-group exposure, leverage, daily loss and drawdown. Include pending orders/reservations in all limits. Use a consistent equity reference and defined UTC or configured session boundaries for daily losses. Design risk limits with the owner rather than inventing production thresholds.

Use atomic reservation/check-and-commit semantics so simultaneous signals cannot each consume the same free margin. Estimate trailing correlations with point-in-time data; stress a common-market shock rather than relying exclusively on historically stable correlations. Reduce size or reject if data, account state or risk metrics are stale. Circuit breakers block new exposure while preserving safe exit/reconciliation paths. Persist risk lockout state across restart; release only under documented conditions. Validate concurrent signals, drawdown boundaries, restart, adverse gaps and correlated shock scenarios. Separate live order kill-switch design from Phase 4 paper work.

## 8. AI/ML progression (W15 / Phase 7)

Start with interpretable deterministic strategies, statistical research, logistic regression and gradient-boosted trees. Consider LightGBM/XGBoost, then sequence models (TCN/LSTM/Transformer) only if simpler models and sufficient data justify complexity. Do not start with reinforcement learning or assume an LLM can forecast prices reliably.

Candidate labels: positive net return over a defined horizon, TP-before-SL probability (with explicit barrier ambiguity and censoring), expected net return, realized volatility, maximum adverse excursion and cross-sectional opportunity ranking. All labels must use future outcomes only as training targets, never as decision features. Store horizon, cost policy, label version and eligibility. Use time-aware splits with overlapping label windows purged, training-only preprocessing and calibration. Compare against simple rules and unconditional baselines, assess calibration and economic utility, not just accuracy. Track feature/model versions, train interval, validation evidence, drift, inference latency and rollback artifact. Shadow models without affecting trading, then isolated paper validation before any promotion. Retraining is controlled and independently approved; no autonomous live parameter edits.

## 9. AWS, API and workstation integration (W13/W14)

Keep a single shared collector. Separate bounded research workers from time-sensitive ingestion; use indexed and partition-pruned queries, read-only snapshots or a research copy, resource limits and low-priority scheduling. Establish CPU, RAM, disk growth, queue age, DB latency and connection-pool baselines. Abort research jobs when resource budgets are exceeded. Avoid full-table counts or scans on large active tables without checking query cost. Backups and migration rollback need actual restore testing. Redact credentials from logs and reports. No production changes without approval.

Expose authenticated read-only API projections for health, coverage, signals/rejections, paper positions, equity, execution costs, experiments, strategy comparisons and risk. Include data timestamps, freshness, source, account/run scope and explicit simulation status. Connect existing UI rather than rebuilding it. Mock mode must be clearly labeled and not silently substitute fabricated balances for unavailable production data. API failure must not affect the collector or execution loop. UI integration may run in parallel once stable read models exist.

## 10. Delivery sequence and acceptance gates

| Milestone | Work IDs | Deliverable / exit gate |
|---|---|---|
| Stage 0 | All | Deployed commit, sanitized config, data coverage, actual paper/backtest exports, verified findings register; owner approves changes |
| 4.1A | W01/W13 | Complete-only signals, explicit loss/gap reporting, replay-safe ingestion, resource baseline |
| 4.1B | W02/W03/W04 | Settlement truth, atomic durable finance, account recovery, protection tests |
| 4.1C | W05/W06/W08 | Corrected simulations, matched baseline, actual loss report, docs startup fix |
| 4.2 | W09/W06 | Shared point-in-time features, regime research, trade attribution reconciled |
| 4.3 | W10/W07/W13 | Experiment registry, chronological folds, execution stress, uncertainty and reproducibility |
| 4.4 | W10 | Three independent initial candidates and EMA control; negative results retained |
| 4.5 | W11/W07 | Isolated paper accounts, parity harness, meaningful forward comparison |
| 5 | W12 | Independently enforced portfolio risk, concurrency/recovery tests |
| 6 | Existing roadmap | Testnet/live adapter readiness; real capital remains separately gated |
| 7–8 | W15 | Validated ML, shadow evaluation, controlled drift/retraining |
| 9 | W14 | Read-only real-data workstation; may run in parallel |

Phase 4.1–4.5 names are proposals. Phase 5 safety design should proceed alongside research when dependencies allow. No requirement that a strategy become profitable before engineering fixes can be accepted. Conversely, correct engineering is not sufficient to authorize live capital.

### Definition of done for each ticket

- Reproduce the original behavior with a failing test or document why it is already resolved/not applicable.
- Identify exact source files and contracts against the deployed revision; retain existing public interfaces or document an approved migration.
- Implement the smallest reliable correction, including observability and failure behavior.
- Add deterministic unit, integration and regression tests; run the existing suite, including paper tests in an environment with required dependencies.
- Validate data migrations against copies, account balances, row counts, uniqueness and backward compatibility; preserve all historical evidence.
- Document deployment order, rollback limitations, resource budget and owner approval; observe safe staging or shadow runs.
- Attach actual evidence (commit, test output, report ID and runtime result). Update ROADMAP only after acceptance, not when code is merely written.

## 11. Coding-agent implementation instruction

Read documents 01–10 and the existing ROADMAP, ARCHITECTURE, BACKTESTING, PAPER_TRADING, MODELING and RUNBOOK. Document 01 contains source findings, 02 research design, 03 simulation and paper specifications, 04 contracts and migration, 05 the stable work register, and 06 this consolidated solution. Treat overlaps as one ticket, not six independent tasks.

Initially operate read-only. Verify each DAI and W item against the current code and AWS deployment. Classify confirmed, fixed, conditional, limitation, deferred or not applicable, citing exact evidence. Produce a verified register, actual loss attribution report where data permits, a dependency-aware plan and the first proposed patch with tests. Ask for approval before modifying production. Do not reset accounts, delete data, reveal secrets, enable live trading or optimize on holdout data. Never claim profitability, complete tests or successful deployment without evidence. If no strategy passes, report that result and keep research/paper only.

## 12. Reference documents and review boundaries

- [01 — Original engineering review](01_CODE_REVIEW_PHASE_0-4.md): all 18 findings and source-level references.
- [02 — Quantitative research engine](02_QUANTITATIVE_RESEARCH_ENGINE.md): feature, strategy and statistical specifications.
- [03 — Backtest and paper trading V2](03_BACKTEST_AND_PAPER_TRADING_V2.md): execution semantics, finance and diagnostics.
- [04 — Architecture evolution](04_ARCHITECTURE_EVOLUTION.md): proposed contracts, schemas and operational topology.
- [05 — Master implementation plan](05_MASTER_IMPLEMENTATION_PLAN.md): W01–W15 backlog, tickets, rollout and acceptance.

This is a synthesis of those documents and the subsequent solution discussion, not a new source-code or AWS audit. The original review reported 45 passing backtest tests; its paper test run was blocked by missing `structlog`. No additional tests or production modifications were performed to create this document. Exact current loss causes, strategy viability, resource capacity and any AWS-only fixes remain to be established. All new interfaces, milestones and numerical research thresholds are proposed and subject to verification and owner approval.

## 13. Statistical, AI/ML and external intelligence extension (2026-11-26)

This extension resolves the decisions from the subsequent model architecture discussion. It supplements, rather than duplicates, the W01–W15 backlog. Read [07](07_STATISTICAL_MODELING_ENGINE.md), [08](08_AI_ML_INTELLIGENCE_ARCHITECTURE.md), [09](09_EXTERNAL_MARKET_INTELLIGENCE.md) and [10](10_MODEL_VALIDATION_AND_DEPLOYMENT.md) for implementation and test details.

| Decision | Solution / reference | Work mapping |
|---|---|---|
| Statistical strategy credibility | Block bootstrap, Monte Carlo, PSR/DSR/PBO as applicable, hypothesis tests, sensitivity, dependence-aware uncertainty | W06/W10; 07 |
| Statistical market understanding | EWMA, Student-t GARCH/HAR, rule-based regimes then causal HMM; Kalman/ARIMA/OU as research challengers | W09/W12/W15; 07/08 |
| Execution probability and costs | Empirical conditional slippage, latency, spread and fill/time-to-fill models only with adequate evidence | W07; 07 |
| Signal prediction | Logistic/ridge then boosting, meta-labeling, TP-first and net-return/quantile predictions; timeout negative and actual outcome retained | W15; 08 |
| Opportunity ranking | Transparent factor baseline then validated learned cross-sectional ranking; compare expected net return, net R and capital-time efficiency per 08 §6; no arbitrary weighted composite | W09/W15; 08 |
| Foundation models | Kronos, Chronos-Bolt, TimesFM, TabFM/TabPFN challengers; cutoff and compute checks, optional features first | W15; 08/10 |
| Risk and anomaly | Expected Shortfall, covariance shrinkage, volatility, quantile downside, robust Z-score; deterministic hard limits unchanged | W12/W15; 07/08 |
| External intelligence | Official announcements first, optional local FinBERT/free public cross-venue data; point-in-time verified structured events, no paid provider or execution authority | W09/W15; 09 |
| Open-source reuse | FreqAI/Qlib/NautilusTrader first references; Kronos/FinBERT, TradingAgents, Grok-based bots as candidates; verify licensing/security | W10/W13/W15; 09 |
| Governance and learning | Chronological splits, purge/embargo, manifests, registry, shadow/paper, drift, controlled retraining and rollback | W10/W15; 10 |

**Precedence clarification:** repository MODELING.md explicitly avoids hand-weighted composite scores and keyword-adjusted sentiment. Any illustrative weighted scanner in earlier documents is superseded by single-factor/independent transparent baselines or learned, validated weights. The registry ship gate remains beating take-every-trade and Phase 3 controls with positive cost-stressed confidence interval; PF/Sharpe floors are supplemental proposals. Store research artifacts separately from approved serving registry. No automatic promotion. Missing required features mean abstain, not zero-fill. Keep all-active collection, long/short and multiple horizons; first horizons and budgets are owner decisions.

**End goal:** human-supervised autonomous quantitative trading and research workstation, always-on AWS backend, explainable predictions and decisions, independent hard risk gates, no live capital without explicit authorization. No new runtime verification, model training, external provider connection or dependency security review was performed for this extension.

---

## 14. HEAD integration: use shared contracts, not duplicate fixes (2026-12-13)

Doc 05 retains W IDs; [11 §6A](11_RECONCILED_IMPLEMENTATION_PLAN.md#6a-head-audit-integration--canonical-work-ownership-2026-12-13) supersedes earlier sequencing statements here. [13](13_PHASE_4_1_HEAD_AUDIT_AND_REMEDIATION.md) is the source-evidence/closure register. Current HEAD P0-A–D implementation is merged; the following are later-package contracts, not instructions to redo P0.

- W06/P1-B: MFE/MAE bounded to holding, initial risk, actual delay/duration, gross executed/net R, fees/funding and trigger-vs-fill attribution. Reconcile equity (including any open exposure) without charging slippage twice. Use F06 qualified frozen EMA baseline; do not overwrite November evidence.
- P1-A/F04 and P1-D/F07/F12: use 02 §9 for aligned mark liquidation, strict coverage and durable historical evidence; retain exact normalized inputs with consistent extraction and manifest checksums; doc 12 protects holdout. Unknown is not zero.
- W02/W03/W04/P2-A F01/F02/F03/F08/F09/F11/F14: 03 §9 owns single transaction, historical exposure funding replay, scoped identities, pagination, safe invalid-decision envelope, restart-order policy and bounded durable dedup. Existing P0-B ledger lock is not a cross-store transaction. No competing journal architecture; use Option A unless separately approved.
- W12/P2-C: aggregate pending reservations must be included atomically in stop-risk, margin, position, notional and correlated-group caps. Define account equity reference, persistent daily loss/drawdown and reservation release per fill/cancel/expiry/restart. Test burst across symbols and partial quantities, crash/recovery, rejected order and concurrent risk checks; no overcommit. Owner sets limits; estimated ES/covariance are advisory.
- W07/P3-A F10: recorded-stream parity, separate trigger/execution domains and expiry clocks, explicit ambiguity and cost measurements. Do not change protective semantics to fit replay. F13 exchange abstraction is Phase 6, not a speculative rewrite.
- P2-B: per-table accepted/persisted/dropped counters and handler failure counts, reconcile with bounded diagnostics, no new infrastructure. P5 read-only UI reports quality/freshness and actual scope; mock data is explicit.

Use 13 §4 for targeted investigations; reproduce before calling them defects. Each closure requires 13 §7 evidence, migration preservation/rollback when relevant, applicable PostgreSQL and performance tests. No production writes or model promotion authorized.

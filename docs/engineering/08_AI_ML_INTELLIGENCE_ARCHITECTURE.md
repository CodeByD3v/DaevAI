# DaevAI — AI/ML Intelligence Architecture

Date: 2026-11-26 | Proposed design, W09/W10/W12/W15. Grounded in uploaded `docs/MODELING.md`, `docs/DESIGN.md` should be reconciled by implementer, and documents 01–07. Models below are candidates, not deployed systems or demonstrated profitable models.

## 1. Product decisions

The goal is a human-supervised autonomous quantitative research and trading operating system: continuously collect, understand, discover, evaluate, rank, allocate, execute within approved policies, monitor and learn. AWS backend runs independently of the workstation. Repository scope: all active eligible Binance USD-M futures collected, long and short, multiple horizons from minutes to days; initial research 4h with the existing 1h paper control unchanged; shorter horizons conditional on execution and data evidence. Keep delisted assets for point-in-time research; tradability is liquidity/cost dependent, not a permanent handpicked list. No forced trade. Research and paper first; real execution separately gated. Personal vs multi-user product remains undecided; scoped identities now avoid collisions without building unnecessary multi-tenancy.

## 2. Decision pipeline and responsibilities

```mermaid
flowchart TD
 A[Market collector and history] --> B[Quality and causal feature service]
 B --> C[Eligibility and lightweight scanner]
 C --> D[Strategy candidates]
 C --> E[Regime and volatility models]
 D --> F[Predictive barrier, return and duration models]
 E --> F
 C --> G[Optional foundation forecasts]
 G --> F
 H[External intelligence verified events] --> F
 F --> Q[Net expected edge gate]
 Q --> I[Validated net utility ranking; optional allocation challenger]
 I --> J[Deterministic portfolio risk and reservation]
 J --> K[Paper or authorized execution]
 K --> L[Outcomes and attribution]
 L --> M[Offline training and registry]
 M --> N[Shadow and approval gates]
 N --> F
```

Early hard safety/health gates run before expensive inference; final risk checks are atomic immediately before order reservation. Risk models advise; no model, ranking or LLM can override constraints. Missing inputs or unavailable model mean explicit abstention, not fabricated scores. Fallbacks must be separately validated and identified. No fixed hand-weighted composite scoring: this explicitly follows MODELING.md §10 and supersedes any illustrative weighted scanner idea in 02/06. Start transparent single-factor rankings/independent rules; learn combinations on training data and prove incremental value.

| Model family | Initial candidate / challenger | Output and consumer |
|---|---|---|
| Market regime | Causal rule baseline / HMM, mixture or boosted model | Trend/volatility state probabilities, unknown flag; strategy eligibility |
| Volatility | EWMA / Student-t GARCH, HAR | Conditional variance, quantiles; sizing and cost models |
| Direction | Logistic / LightGBM or XGBoost | Calibrated long/short/no-trade or side-specific probability; signal generation |
| Meta-label | Logistic / boosted classifier | Probability candidate meets defined outcome; accept/reject research |
| Barrier | Logistic/boosted / competing-risk survival | TP-first probability by side/horizon; timeout distinguished in raw outcome |
| Return | Ridge / boosted regression | Expected net return on fixed notional/horizon, uncertainty; ranking |
| Downside | Empirical quantiles / quantile boosted model | MAE and adverse return quantiles; risk advisory |
| Holding time | Empirical / survival model | Time-to-exit and reserve-to-release distribution, censoring; capital-time ranking and exposure planning |
| Cross-sectional rank | Single-factor or ridge / LightGBM Ranker, XGBoost Ranker | Comparable score within timestamp/horizon group; allocation candidate ordering |
| Forecast | Naive/zero-return / Kronos, Chronos-Bolt, TimesFM | Forecast distribution and sampled candle paths; optional features |
| Tabular foundation | Ridge/boosting / TabPFN, TabFM candidates | Classification/regression challengers, resource/license validation |
| Anomaly | Robust Z-score/EWMA / Isolation Forest, change-point, later autoencoder | Market anomaly vs collector health; risk caution or abstain |
| Sentiment/event | Verified rules / locally runnable FinBERT | Provenance-bearing context; no direct trade instructions |
| Performance monitoring | Rolling calibration, CUSUM / adaptive drift | Alarms and challenger proposal; no automatic promotion |

## 3. Inputs, targets and temporal rules

Reuse existing candle, trade, funding, open interest, mark-price, liquidation, symbol history and quality metadata. Begin with causal candle features; live-only features have shorter coverage. OI sampling is coarse; liquidation snapshots are lower bounds; raw trades subject to retention. Never treat missing as zero. External news/depth not present by default. Preserve `event_time`, `available_time`, `decision_time`, source, quality, units, feature version and history. Compute identical batch and streaming features with closed bars and known-at timestamps; test prefix invariance. Fit scaling/imputation/feature selection only on train; required missing data must abstain under MODELING.md, optional missingness needs explicitly validated schema/model.

Primary label from MODELING.md: side-specific P(target before stop), timeout label 0; preserve raw TP/SL/timeout/liquidation/ambiguous/unresolved outcome and actual net return. Generate label using corrected shared replay with entry fill after decision, fees, slippage, actual funding and mark-price liquidation. Do not fabricate barrier order from OHLC when ambiguous: conservative documented replay and ambiguity flag or exclusion; report impact. Label availability is after exit/expiry/reconciliation, never signal time. Direction prediction can compare long and short net returns under equivalent horizon/risk; define no-trade by predeclared economic threshold; don't choose best side using test outcomes. Fixed-horizon net-return labels must state benchmark, leverage/notional units and costs. For ranking, group by decision timestamp/horizon with consistent eligible universe; separate independent horizons or normalize via validated utility. Meta-labels for executed and hypothetical signals are separate populations; avoid treating rejected trades as real fills. Correct selection bias by logging all eligible candidates and reasons; counterfactual labels use same assumptions and explicit source.

## 4. Proposed contracts (adapt to existing code)

```python
@dataclass(frozen=True)
class Prediction:
    prediction_id: str
    symbol: str
    side: str | None
    decision_ms: int
    max_input_available_ms: int
    horizon_ms: int
    model_id: str
    feature_manifest_hash: str
    target_version: str
    status: str  # valid, abstain, stale, fallback, error
    probability: float | None
    expected_net_return: float | None
    downside_quantile: float | None
    units: str
    expires_ms: int
    reasons: tuple[str, ...]
```

Use separate typed payloads for regime/volatility/ranking where fields do not apply; avoid a single schema that falsely labels every output a probability. Prediction must be immutable, finite, within valid probability range, versioned and unexpired. Signal carries strategy version, side, entry rule, stop, target, expiry, prediction IDs and feature snapshot; risk decision records approved size, reservation, limits, rejection codes and policy version. Use actual signal/portfolio IDs and atomic ledger contracts from 03/04. Preserve all decision evidence and original model outputs; do not rewrite past predictions after retraining.

## 5. Model development sequence

The [pre-registration protocol](12_RESEARCH_PREREGISTRATION_PROTOCOL.md) is binding; steps 4–6 are conditional/optional, not a mandatory build order. Stop at the registered budget if the edge is unsupported.

1. Fix data and simulator; preserve EMA control and establish matched no-skill/take-every-trade baselines.
2. Build features and chronological datasets; research deterministic breakout/trend/cross-sectional hypotheses, statistical regime and volatility baselines.
3. Train logistic/ridge models; report calibration and out-of-sample net return. Only with a registered incremental hypothesis and credible simpler reference, compare one LightGBM or XGBoost family, calibrate on disjoint chronological period (isotonic only if enough samples; compare sigmoid calibration).
4. Add extra prediction heads and cross-sectional rank only for an approved residual need; test marginal contribution via matched ablations. No majority vote or unvalidated ensemble.
5. Optional: benchmark Kronos and other forecasting challengers only after a justified residual need: check exact artifact/license, training cutoff, context length, sampling/horizon, compute profile. Use genuinely post-cutoff prospective data if overlap uncertain. Compare MAE/quantile coverage and incremental economic benefit; zero-shot outputs as optional features first. Avoid inference on every tick or every symbol.
6. External intelligence (09) only after numerical baseline; isolated enrichment and ablation. Sequence models (TCN/LSTM/transformer) only if boosted models plateau with sufficient data. RL last and limited to sizing/selection research, costs in reward and deterministic risk constraints; no unrestricted live exploration.

## 6. Scanner, ranking and orchestration

All-active collection stays unchanged. Eligibility uses status, freshness, warmup, liquidity and estimated costs. Lightweight features for all eligible assets; more expensive inference for shortlisted candidates using reproducible filters. Candidate strategies remain independently versioned, with no hidden strategy replacement. Rank by validated expected net utility, uncertainty and exposure impact (not arbitrary model confidence); subtract costs only once depending on target definition. Compare ranking against single-factor baseline, top-k net returns, turnover, concentration, calibration and regime/liquidity slices. Portfolio optimizer is optional later; hard constraints on aggregate exposure, leverage, loss, margin and concurrent reservations remain independent. Zero candidates is valid. Model unavailable: block affected candidate or use explicit approved fallback; never disable risk or protective exits.

### 6.1 Economic eligibility and conditional capital-time challenger (canonical, research only)

Historical hypothesis sources only: the user-supplied X Hyperliquid desk post and Polymarket Quant Tree Turnover description (MODELING.md §7.1). Neither determines engineering priority. No advertised performance or model attribution is accepted as evidence. Use conventional local gradient boosting, not a paid LLM. For binary boosting, additive log-odds F(x)=F0+eta*sum(tree_m(x)); sigmoid(F) is a probability estimate requiring calibration, not independent majority votes. Tree count and learning rate are selected only from training/validation.

For candidate i at a fixed decision-time sizing reference, define mutually exclusive terminal outcomes k (TP, SL, timeout, liquidation, other defined exit) with calibrated probabilities p_k and conditional net PnL estimates. E[net PnL_i] = sum_k p_k * E[net PnL_i | k]. A direct net-return regression is a challenger, not an extra amount to add to the same expectation. Unresolved, ambiguous and censored outcomes retain their status; use a declared censoring/ambiguity policy, never fabricate probabilities or fills. Net PnL includes round-trip fees, signed funding and realistic execution costs exactly once. Missing required inputs, invalid/non-finite estimates or non-positive expected net edge mean abstain for model-driven entries.

Primary eligibility is positive estimated net edge with valid inputs, and independent deterministic portfolio risk constraints. The reference ranking is expected net return/utility at a matched sizing and risk budget, evaluated by net portfolio economics. Capital-time is a secondary diagnostic and a conditional E06 allocation challenger, not the primary objective. No duration predictor, recycling engine or extra orchestration is required for E00–E04.

Define capital-time score S_i = E[net PnL_i] / E[integral from reserve to release of C_i(t) dt], where C_i(t) is committed margin/reserved capital in USD and t is in hours (score per hour). Constant allocation approximation: E[net PnL] / (margin * expected holding hours), only when reservation delay/release timing is negligible or modeled. Estimate the denominator jointly where capital varies; do not substitute future observed duration or average individual profit/time ratios. Handle unfilled and partial orders, cancellation, margin release and censoring explicitly. Reject zero/negative/non-finite capital-time. Compare net return, net R, net/notional, simple factor and uncertainty-aware alternatives at matched leverage/risk. Faster turnover is not inherently better; no forced reinvestment, artificial duration floor tuning or leverage escalation to improve scores.

The ratio is sensitive to error in both numerator and denominator, especially small durations and underestimated fees. Before E06 evaluation, register denominator support and rejection rules, joint estimation/uncertainty treatment, turnover and cost-stress scenarios, and a paired portfolio comparison against the simpler rank at identical capital/risk. Require positive incremental net portfolio performance under the registered confidence and risk gates; faster turnover or a larger score alone cannot pass. If unsupported, omit the ranker.

Candidate cohorts: group by decision timestamp/horizon, point-in-time eligible universe, a predeclared bounded watermark/deadline and stable tie-break (e.g. symbol/strategy/side IDs). Freeze features as known at decision; log missing/late candidates, never use future events to rerank or place retroactive orders. Recheck freshness, margin, open positions, pending reservations, aggregate stop-risk, gross exposure, correlation and drawdown atomically before each allocation. Start with deterministic greedy allocation under independent risk; constrained optimization is optional after evidence. Resolve competing strategy/side intents for the same symbol by a versioned policy. Capital release triggers reassessment only for fresh eligible candidates; cash is valid. No score overrides hard risk or existing protective exits.

Decision trace: cohort ID, decision cutoff, candidate and strategy IDs/version, side/horizon, eligibility and exclusion, feature snapshot/availability/quality, model and calibration hashes, exit probabilities, net EV and uncertainty, cost assumptions, expected duration/capital-time, score units/rank/tie-break, sizing reference, approved size/reservation, rejection code, actual entry/exit, actual net PnL/fees/funding, duration/capital-time, MFE/MAE and counterfactual flag. Retain all evaluated and rejected candidates without presenting hypothetical trades as actual execution. Use W06/P1-B attribution and existing storage contracts; no new table or service is authorized by this specification.

### 6.2 Phase 7 build and ownership

Reuse P1 feature/label/replay/validation work and E00–E04 logistic/ridge/empirical baselines. Expected-edge eligibility, independent risk and traceability remain mandatory for integrated model entries. Boosting, ranking, duration/downside and allocation are conditional; statistical context beyond simple references, foundation models and external signals are optional residual-problem ablations under protocol 12. P2-C owns independent risk and reservations; P3 owns execution parity; Phase 8 owns controlled retraining/drift; Phase 9 exposes read-only rank/coverage/decision traces. Offline research is permitted once its data/label gates pass; shadow or paper integration requires the separate safety, parity, resource and promotion gates in 10/11. No paid inference, subscriptions or production training. Train locally with free libraries; verify checkpoint licenses and compute before adopting optional pretrained models.

## 7. Deployment boundaries and usability

Proposed logical modules: `features/`, `intelligence/{scanner,regime,ranker,orchestrator}.py`, `models/{statistical,predictive,foundation,risk,training,inference,evaluation,registry}/`, `research/`, `analytics/`, external provider adapters (09). Adapt existing interfaces, no empty scaffolding or premature microservices. Separate training workers from ingestion; bounded queues, timeout, freshness and resource budgets. Schedule lightweight statistical/ML inference at candle close or defined candidate events; heavy models only for shortlists. Workstation shows data freshness, model version, true status (loaded/inactive/fallback), forecast horizon, calibrated confidence vs heuristic score, candidate acceptance/rejection reason, risk, trade attribution and history. Do not advertise AI when only deterministic rules are running. User configures authorized modes and limits; closing UI must not stop backend. Read-only API first; authenticated mutations later with explicit authorization and audit.

## 8. Acceptance criteria

- Dataset labels reconcile with corrected backtester; point-in-time and live/batch parity tests pass.
- Each model has baseline, target, manifest, time split, calibration, economic and statistical report; failures remain recorded.
- ≥3 chronological folds, cost stress and untouched/prospective test; beat take-every-trade and EMA controls with positive cost-stressed confidence interval per MODELING.md. Candidate artifacts may be tracked but only approved models enter serving registry (10).
- Inference output bounds, stale/NaN/schema mismatch, resource timeout, unavailable model and duplicate event tests.
- Deterministic risk cannot be bypassed; no live orders, no automatic self-modification. No hard-coded illustrative predictions shown as live.
- AWS deployment and actual profitability remain unverified in this package.

---

## 9. HEAD integration: shared safety and decision evidence (2026-12-13)

[11 §6A](11_RECONCILED_IMPLEMENTATION_PLAN.md#6a-head-audit-integration--canonical-work-ownership-2026-12-13) owns remediation scheduling; [13](13_PHASE_4_1_HEAD_AUDIT_AND_REMEDIATION.md) F01/F02/F03/F09/F10/F11/F12 describes evidence. P4 consumes, not reimplements, P1 features/labels/snapshots, P2-A durable transactions/funding/decision identity, P2-C reservations and P3-A parity.

- A decision record links account/run/epoch, strategy/model/version/hash, input snapshot/freshness, event/decision times, normalized prediction/abstention/rejection, risk reservation and eventual order/fill/outcome identity. Reuse F09 sanitized invalid-intent envelope; no arbitrary repr or secret, no fake numeric labels, no scoring rejected malformed intent. Model traces do not substitute for financial journal.
- Offline work requires causal corrected inputs/labels and doc 12 protocol; it need not wait for independent accounts. Shadow outputs are non-executing. Integrated model paper requires F01/F02/F08 financial correctness even with one account. Independent challenger requires F03 isolation; preserve 1h EMA control and carried balances, distinguish run from account.
- Final hard risk checks and reservation must be atomic P2-C; missing financial readiness, invalid features, stale data or missing model means abstention for affected strategy, no override. F11 policy preserves pending/fill audit; F10 parity evidence before promotion.
- Acceptance: trace accepted, abstained, malformed and rejected decisions end-to-end; scope two accounts and restart; demonstrate model failure cannot bypass risk/persistence gates; verify snapshot hash/access and no secret. Use 10 and 12 for promotion and experiments. No automatic promotion, paid inference or live authorization.

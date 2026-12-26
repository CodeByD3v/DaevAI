# DaevAI — Quantitative Research Engine

**Date:** 2026-11-24 | **Status:** proposed implementation specification, not deployed functionality

**Source:** uploaded snapshot `DaevAI-main (3).zip`, especially `strategy/base.py`, `strategy/ema_cross.py`, `backtest/{engine,models,metrics,universe}.py`, `docs/BACKTESTING.md`, `docs/MODELING.md`, `docs/ROADMAP.md`. Companion: `01_CODE_REVIEW_PHASE_0-4.md` (DAI-01–18). AWS is reported operational by owner; current trades and deployment revision have not been independently retrieved.

## 1. Problem definition and evidence

The infrastructure is not the alpha. `EmaCrossStrategy` explicitly exists to prove the pipeline, not to make money. It uses closed OHLC bars, EMA 12/26 crossings, ATR(14), a 2 ATR stop and 3 ATR target measured from signal close, 48-bar expiry and 27-bar warmup. Actual entry occurs later, so realized reward/risk differs. Default simulation uses 3x leverage, 1% risk and 10 concurrent positions. Volume and taker-buy fields are available in `Bar` but unused by this strategy. Funding, OI, liquidation and mark/index information are not entry features.

| Documented run | Return | Trades | Win rate | PF | Max DD | Sharpe | Fees |
|---|---:|---:|---:|---:|---:|---:|---:|
| 4h default costs | -36.0% | 739 | 40.7% | 0.88 | 56.7% | -0.53 | 1256 |
| 1h default costs | -96.6% | 2583 | 39.1% | 0.73 | 96.7% | -3.59 | 2648 |
| 4h zero costs | -7.3% | 739 | 40.9% | 0.98 | 49.5% | 0.14 | 0 |

Source: `docs/BACKTESTING.md`, recorded Nov 14, before Nov 15 target-fill correction. Window Nov 15 2025–Nov 14 2026, 15 liquid contracts selected retrospectively (mild survivorship bias). Approximately 6100 of 6200 funding settlements were assumed in the cost runs. The 28.7 percentage point difference is a compounded scenario difference, not an exact fee attribution. Zero-cost average R +0.010 does not contradict negative compounded return. These are historical observations, not current AWS paper performance. Corrected reruns after the position-cap and target-fill fixes (15 majors): 4h -30.9%, 1h -96.9%, 4h zero-cost -1.4%; whole 519-symbol COIN universe 4h -0.9% (see 11 §1). Do not tune against the same year and then call it unseen data.

### Research issue register

| ID | Priority | Problem | Evidence / classification | Required result |
|---|---|---|---|---|
| QR-01 | P0 | No demonstrated net alpha | Documented baseline | Corrected reference reports and prospective validation |
| QR-02 | P0 | Incomplete attribution of losses | Existing metrics aggregate outcomes | Trade-level cost and excursion diagnostics |
| QR-03 | P0 | Data gaps and settlement provenance | DAI-01–04, 07–09, 14–15 | Point-in-time quality gate |
| QR-04 | P1 | Features not used in decisions | EMA implementation; MODELING plan | Shared feature service |
| QR-05 | P1 | No regime-aware routing | EMA implementation | Tested regime hypotheses |
| QR-06 | P1 | Single baseline strategy | Current runner and paper configuration | Strategy registry and experiment isolation |
| QR-07 | P1 | No automated robust validation pipeline | Reviewed runner; MODELING plan | Chronological folds, holdout, cost stress |
| QR-08 | P1 | No calibrated opportunity ranking | Proposed capability | Compare transparent ranking vs baseline |
| QR-09 | P1 | Liquidity and cost model insufficient | Flat cost assumptions | Size/horizon-aware estimates and uncertainty |
| QR-10 | P1 | Selection bias and multiple testing | Retrospective 15-symbol sample | Point-in-time universe and experiment ledger |
| QR-11 | P2 | No trained model demonstrated | Phase 7 planned | Baseline ML then challenger evaluation |

## 2. First investigate rather than optimize

Obtain current deployed commit, data snapshot/watermark, sanitized paper settings and reports. Reproduce the documented 1h and 4h configurations after DAI-01/02/10 fixes. Run a matched zero-cost control (zero fees, slippage and funding explicitly; verify actual funding rows are also disabled in that mode). Keep signals fixed for paired cost attribution, then separately run full portfolio simulations allowing sizing and eligibility to change. Compare to cash/no trade, market exposure benchmark and simple matched-risk momentum control. Report realized equity, ending open positions, drawdown, gross/net PnL and trade count. Never silently use a smaller or newer dataset.

```bash
python tools/run_backtest.py --timeframe 4h --start 2025-11-15 --end 2026-11-14 --universe usdt-perp-crypto --symbols BTCUSDT,ETHUSDT,BNBUSDT,SOLUSDT,XRPUSDT,DOGEUSDT,ADAUSDT,AVAXUSDT,LINKUSDT,DOTUSDT,LTCUSDT,TRXUSDT,ATOMUSDT,NEARUSDT,SUIUSDT --out reports/baseline_4h_audit
```

Repeat at 1h with distinct output path. Check deployed CLI help and run on a research copy or bounded workload, not at expense of the live collector. Record actual vs assumed funding counts. Keep old reports immutable. No result is promised.

### Loss attribution questions

- Is gross expectancy negative, or does execution cost erase it? Compare identical trade paths before and after cost, separately from portfolio compounding.
- Are long or short trades, specific symbols, timeframes, expiry exits or volatility regimes responsible? Include counts, exposure, uncertainty, not just aggregate winners.
- Are entries late? Measure signal-to-fill delay and post-entry forward returns at fixed horizons.
- Are stops/targets inappropriate? Analyze MFE/MAE and time to excursion; do not retrospectively select optimal exits on the holdout.
- Are excessive turnover, narrow stop distance, thin liquidity or correlated positions driving losses? Stratify by ex-ante liquidity, ATR%, notional, and concurrent exposures.
- Is apparent loss a simulator issue? Match trade paths across engines and investigate mismatches before tuning strategy.

For signed direction d in {+1,-1}, quantity q, executed entry E and exit X: gross executed PnL = d*q*(X-E); net = gross executed PnL - fees - signed funding paid. Slippage is already embedded in executed prices; measure separately relative to explicit reference prices and never subtract twice. R = net / initial cash risk (q*abs(E-stop)); preserve denominator at entry. MFE = max(0,max_t d*(P_t-E))*q and MAE = max(0,max_t -d*(P_t-E))*q over the holding path; normalize by initial risk. OHLC paths yield bounds/ambiguity, not exact excursions after intrabar exit. Store path resolution and completeness. Theoretical binary expectancy = p*W-(1-p)*L-C, break-even p=(L+C)/(W+L). At nominal W=1.5,L=1,C=.05 R, break-even is 42%; actual expiry and gap exits invalidate binary simplification. Use empirical mean net R and confidence intervals instead.

### Initial research programme and stopping rule

Use E00–E04 in [12](12_RESEARCH_PREREGISTRATION_PROTOCOL.md): reproduce the corrected EMA, test a small predeclared single-factor family and transparent trend/momentum/Donchian hypotheses, then logistic and ridge baselines. Record every result, including no edge. Do not build optional model layers or repeatedly expand the search to manufacture significance. At the registered trial cap or decision deadline, stop, report pass/fail/insufficient and require separate approval for a new hypothesis. A negative deterministic baseline does not prohibit simple offline ML.

## 3. Feature engine specification

Keep existing `strategy.base.Bar` contract working. Add a versioned point-in-time feature provider rather than changing every strategy immediately. Every feature has name, version, parameters, units, lookback, required inputs, computation, availability timestamp and missingness policy. Compute incremental live features and batch historical features from equivalent definitions. UTC epoch milliseconds throughout. Use only closed bars and observations received/available by decision time, not revised future data. Preserve nulls and quality flags. Require warmup and contiguous history; don't forward-fill an unknown liquidation interval into zero. Cross-sectional features use eligible symbols at the decision time and explicit completeness/watermark policy.

| Family | Initial candidates / calculation | Source and caveat |
|---|---|---|
| Returns | log(C_t/C_t-k), EMA slope, ROC | candles; positive prices |
| Volatility | ATR/close, rolling std of returns, Bollinger width | closed candles; consistent window |
| Trend | ADX, EMA separation/ATR, RSI | deterministic formula + warmup |
| Volume | trailing volume z-score, relative volume, VWAP distance, OBV | candle VWAP only proxy unless exact trade value available |
| Order flow | (2*taker_buy_volume-volume)/volume, cumulative signed volume, intensity, Kyle lambda regression | null if unknown or zero denominator; raw trade retention limits |
| Derivatives | funding level/z-score, delta log OI, mark/index or mark/last divergence | distinguish indicative and settled; as-of join; coarse OI sampling |
| Liquidations | signed liquidation notional and intensity | snapshot lower bound; flag feed gaps; no invented exact clusters |
| Cross-sectional | rank trailing return, BTC/ETH relative return, correlation, breadth | as-of universe, synchronized bars |
| Structure | Donchian prior highs/lows, range compression, optional causal structure detectors | exclude current bar from breakout reference; no future swing confirmation leakage |
| Context | UTC hour/day, listing age, regime, liquidity proxy | listing metadata provenance; no future listing filter |
| Liquidity | trailing quote turnover, trades, range-based spread proxy | proxy only; actual BBO/depth not collected in snapshot |

`docs/MODELING.md` already lists many features; implement rather than duplicate the plan. Long candle history supports initial tests; OI, trade flow and liquidations need coverage measurement before modeling. News, raw order books, true cross-venue basis and long/short ratios are deferred; mark/index divergence is not necessarily executable basis. Do not assume BTC dominance or sector data exists. Consider aggregate-on-arrival BBO/depth summaries only after measuring benefit and storage budget.

```python
# Proposed interface; not existing source
from dataclasses import dataclass
from typing import Mapping, Protocol
@dataclass(frozen=True)
class FeatureSnapshot:
    symbol: str
    timeframe: str
    decision_ms: int
    feature_set_version: str
    values: Mapping[str, float | None]
    quality_flags: tuple[str, ...]
    max_available_ms: int
class FeatureProvider(Protocol):
    def snapshot(self, symbol: str, timeframe: str, decision_ms: int) -> FeatureSnapshot: ...
```

Exercise hand-calculated fixtures, batch/incremental parity, append-stable historical snapshots, null and gap handling, late/revised/duplicate input, and bounded memory. Reject a snapshot with `max_available_ms > decision_ms`. For an otherwise usable snapshot, a consumer abstains when a required feature or quality gate is unavailable. Stale OI and cross-sectional ranking ties belong to the tests of their conditional extensions. [P1-C acceptance plan](P1C_CAUSAL_FEATURE_ENGINEERING_SPECIFICATION.md#8-acceptance-and-traceability-plan)

## 4. Market intelligence and opportunity scanner

Do not change collection scope to a hand-picked winning set. Keep the existing all-active collection objective; make tradability a point-in-time decision. Use `backtest/universe.py` as starting point; reconstruct listing/status history where available and state coverage limits. The scanner is separate from transport. For each symbol and horizon: check eligibility, data freshness, minimum liquidity and execution feasibility; compute regime and feature snapshot; emit candidate or rejection with reason; rank only eligible candidates.

Regime v1: deterministic trend strength (ADX/slope), direction and rolling volatility percentile; classify trending up/down, ranging, extreme volatility, unknown. Fit thresholds on training periods only. Require hysteresis or minimum state duration to avoid rapid switching. Test no-filter vs filter on identical folds. Later compare HMM (filtered probabilities, not smoothed future-conditioned states), mixture models and change-point methods. Regimes are estimates, not ground truth. Allow no trade.

Candidate score initially transparent and versioned: compare independent single-factor ranks or validated learned weights; no arbitrary hand-weighted composite. Use training data only to fit any learned combination. Do not label it a calibrated probability. Once models exist, rank by expected net return or utility with uncertainty and exposure penalties. Costs include estimated round-trip fees, spread/slippage, funding and market impact if estimated. Compare equal-risk allocations, not raw scores. Enforce risk engine independently. Reject stale, unknown cost or negative conservative edge where applicable. Record all screened candidates including rejections for later analysis.

### Capital-time research extension (2026-11-27)

The conditional capital-time allocation score and candidate cohort contract are in [08 §6](08_AI_ML_INTELLIGENCE_ARCHITECTURE.md#6-scanner-ranking-and-orchestration). Extend W06/P1-B attribution with decision-to-fill, reserve-to-release and fill-to-exit duration, time-integrated allocated margin/reservations, net PnL per margin-hour, exposure, turnover, unfilled/cancelled orders and capital freed. Separate hypothetical replay from actual fills. Report portfolio net PnL / total capital-time, not an unweighted average of trade ratios; zero denominator is undefined. Track concentration, slot utilization, missed opportunities and rejection reasons.

W09/P1-C v1 proposes 11 outputs across historical returns, ATR and ATR%, EMA slope, ADX, relative volume,
signed taker-buy imbalance, prior Donchian bounds and settled funding known at decision. Causal reference
distance, OI change/reset and cross-sectional relative strength remain conditional W09 work. Reference
distance needs an evidenced reference policy, OI needs qualified sample/receipt and reset evidence, and
cross-sectional work needs as-of membership, synchronization and retained cohort inputs for P1-E. Any
order-book work needs separate collection approval. Use 4h initial research with the existing 1h paper
control. [V1 inventory and later dependencies](P1C_CAUSAL_FEATURE_ENGINEERING_SPECIFICATION.md#3-proposed-versioned-feature-inventory)

W10/P1-D/E: subject to the staged approval and trial cap in 12, preregister matched comparisons of arrival-order/deterministic baseline, single-factor ranking, calibrated logistic/boosted probability, expected net return, net R/notional efficiency, capital-time efficiency, and causal filtering ablations. Use shared portfolio simulation with the same costs, risk and capital, no-trade/take-all/EMA controls, chronological folds, registered trial budget and prospective holdout. Do not infer strategy profitability from the source posts or speed of recycling.

## 5. Strategy hypotheses and common contract

| Candidate | Hypothesis and signal | Falsification / risks |
|---|---|---|
| EMA control | existing strategy unchanged | regression comparison only |
| Regime trend | EMA crossing plus ex-ante trend/volatility gate | filter may remove winners; compare coverage and net R |
| Donchian breakout | closed price crosses prior N-bar high/low | fake breakouts, turnover, gaps |
| Volatility breakout | range compression then expansion + volume | threshold mining; volatility risk |
| Cross-sectional momentum | rank trailing risk-adjusted returns, select top/bottom eligible | common beta, concentration, turnover |
| Mean reversion | extreme trailing z-score in range regime | structural breaks; no averaging down by default |
| Funding/OI | crowding/carry and OI change, conditioned on price | funding sign not causal; coarse/short history |
| Order-flow momentum | lagged signed-volume imbalance predicts next horizon | short-lived effects, cost/latency |
| Liquidation reversal | abnormal observed forced flow followed by causal stabilization | feed incomplete; ongoing trend may dominate |
| Statistical arbitrage | residual spread reversion after hedge | unstable relationships, simultaneous legs and margin; later |

Start with Donchian, regime trend and cross-sectional momentum because they use existing long history. Mean reversion is optional fourth. Freeze hypothesis, parameter ranges, horizons, cost and data requirements before each experiment. Use stop/target/expiry policy; no strategy can bypass risk. Keep `TradeIntent` and `Strategy.on_bar` via adapter until a richer context interface is agreed (see 04). Fresh strategy instance per run/account. Version code/config and deterministic tie-breakers. Do not replace EMA control with tuned EMA.

## 6. Experiment runner and validation

Proposed modules: `research/{manifest,datasets,folds,runner,attribution,robustness,promotion}.py` or equivalent within `analytics/` after checking existing layout. Reuse `Backtester`; no second inconsistent backtest engine. CLI design (not yet available): `python -m research.runner --spec experiment.yaml --out reports/<run_id>`. Manifest: run_id, parent, strategy/feature versions, commit, data snapshot ID/hash, as-of universe, date/time boundaries, fold config, seeds, cost/liquidation model, risk settings, code environment and status. Persist failed and rejected experiments; never overwrite a run.

1. Establish train/calibration/validation periods chronologically, with at least 3 walk-forward folds as existing MODELING plan requires. Example expanding 6-month training, 1-month calibration, 1-month validation, rolling monthly, adjusted for coverage. Separate an untouched final holdout or prospective period; the already-inspected 2025–26 year is not untouched.
2. Purge samples whose label/holding intervals overlap split boundaries; embargo as necessary for overlapping horizons. Fit scalers, thresholds, imputation, feature selection and models on training only; calibrate on calibration only. Warm-up earlier bars without permitting trades or labels to leak. Define treatment of positions crossing folds and avoid duplicate returns.
3. Run predeclared grid/sensitivity ranges, report all trials and parameter surfaces, not just optimum. Account for multiple testing via appropriate adjusted inference/deflated Sharpe or probability-of-overfitting diagnostics where applicable. Nested chronological selection if tuning.
4. Stress fees, slippage, funding, latency, gap handling, liquidity and margin; use base/1.5x/2x cost scenarios as proposed sensitivity settings, not observed estimates. Test market regimes, symbols, time slices and execution assumptions. Compare matched-risk controls and no-trade.
5. Estimate uncertainty using time-block bootstrap of portfolio returns or clustered trade groups to preserve serial/cross-symbol dependence. Report sample size, block length sensitivity, percentile intervals, drawdown distribution and probability of loss. Do not independently shuffle correlated trades and claim realistic portfolio risk.
6. Freeze selected candidate before final holdout and forward paper. If failed, register rejection; subsequent revisions require fresh validation, not repeated holdout tuning.

### Reporting and promotion gates

Required reports: `manifest.json`, `metrics.json`, `trades.csv`, `equity.csv`, `fold_metrics.csv`, `attribution.csv`, `cost_stress.csv`, `coverage.json`, `sensitivity.csv`, `decision.md`. Existing metrics cover win rate, PF, R, drawdown, Sharpe, fees/funding, duration, symbol/direction/exit breakdown; extend rather than rewrite. Include exposure, turnover, concentration, uncertainty and realized vs estimated costs. Compute Sharpe from consistently spaced net portfolio returns with stated annualization for 24/7 market; no metric for insufficient observations. Use max drawdown against running equity peak. Profit factor = sum positive net trade PnL / abs(sum negative net trade PnL), report undefined when denominator zero. Use net expectancy and a confidence interval as primary evidence.

Proposed screening floors (owner approval required): positive out-of-sample net return and expectancy, PF >1.2, Sharpe >1, at least 3 folds, positive cost-stressed performance, predefined drawdown cap, sufficient effective sample and no single symbol/time interval dominance. These are provisional research screens, not guarantees or industry standards. Stronger gate: lower confidence bound for net expectancy positive under specified base cost; quantify uncertainty when data insufficient. Document rejected trades, operational parity and integrity. Promote to paper only after valid evidence; no automatic live deployment.

## 7. ML progression (Phase 7 alignment)

Start logistic/ridge models under the E00–E04 budget. One boosted family is conditional on a credible simpler development reference and specific incremental hypothesis. Regime/volatility, filtering, duration, sequence/foundation models and ensembles are optional residual-problem experiments, not sequential obligations. See 12. Existing MODELING plan specifies target-before-stop labels with timeout negative and realized net return retained. Use identical replay semantics and separate ambiguous outcomes; label availability is exit/expiry, not entry. Additional targets: forward net returns, MAE quantiles, volatility and ranking. Probability calibration on separate chronological data (Brier score, reliability curve); evaluate net economic performance not accuracy alone. Registry tracks model, features, training data, validation and rollback. Shadow inference logs predictions without trading, drift and data quality; no self-modification or uncontrolled retraining. Risk rules cannot be overridden.

## 8. Implementation acceptance checklist

- [ ] Current baseline rerun and actual paper performance exported; source vs runtime differences resolved.
- [ ] DAI accuracy/durability gates closed or explicitly qualified; no mislabeled data in research.
- [ ] Shared features deterministic, causal, gap-aware and versioned.
- [ ] Candidate scanner logs reasons and reproducible point-in-time universe.
- [ ] Approved initial hypotheses plus EMA control tested under the registered budget; pass/fail/insufficient and stopped trials recorded.
- [ ] Experiment registry captures all trials, splits, provenance and failures.
- [ ] Fold leakage tests, cost stresses, clustered uncertainty and parameter stability documented.
- [ ] Research promotion gate reviewed; rejected candidates do not enter production paper automatically.
- [ ] AWS workloads benchmarked and bounded; ingestion remains priority.

No new strategy is asserted profitable. The precise root causes of current AWS losses remain unknown until trade-level exports are inspected.

---

## 9. HEAD integration: P1 research contracts and acceptance (2026-12-13)

Use [11 §6A](11_RECONCILED_IMPLEMENTATION_PLAN.md#6a-head-audit-integration--canonical-work-ownership-2026-12-13) for sequencing and [13](13_PHASE_4_1_HEAD_AUDIT_AND_REMEDIATION.md) F04/F06/F07/F12 for pinned evidence and detailed regression cases. The November baseline in this document is historical; the corrected Nov 24 figures are 15 majors 4h −30.9%, 1h −96.9%, zero-cost 4h −1.4%, 519-symbol COIN 4h −0.9%. They do not establish strict-funding performance or a net edge.

### P1-A — Liquidation and input coverage (F04, F07)
- `backtest/data.py`: load aligned closed mark_price_klines on identical UTC grid, symbol and interval as trade bars; validate coverage, listing boundary, positivity and finite OHLC. Do not forward-fill. Strict replay explicitly excludes unsupported scope, records exclusions in actual replayed universe and returns INSUFFICIENT DATA if none remain. Keep labelled trade compatibility mode per doc 11.
- `backtest/engine.py::_exit_level`: separate mark liquidation trigger from trade stop/target and execution reference; specify conservative same-bar precedence, gap and entry-bar cases, long/short symmetry. Record trigger source/price separately from fill price. Paper uses mark events and is not automatically equivalent (P3-A).
- F07: operational health and 48h process-local recovery are not history certification. Before broad research choose a durable interval inventory or retained coverage audit with equivalent restart/repair evidence; use half-open intervals, network/symbol/timeframe, COMPLETE committed data, and explicit unknown bounds. Preserve P0-A priority and workload limits.
- Acceptance: mark-only/trade-only crossings, missing/misaligned bars, same-bar protection/liquidation, repaired partial interval and restart evidence; manifest exclusions agree with replay; no silent fallback.

### P0-C empirical prerequisite and P1-B diagnostics (F06)
Qualify actual venue history using bounded dry run and capped repair; preserve source conflicts and Special issues. Strict exact-rate coverage is distinct from exact price coverage; disclose estimated settlement marks and amounts, register sensitivity. Frozen EMA control: same scope/cost/config, preserve historical reports, run strict baseline or report INSUFFICIENT DATA, rerun after P1-A if liquidation source changes. Do not tune on prospective holdout. P1-B must capture initial risk, MFE/MAE only during actual holding interval, delay, duration, gross executed PnL, fees, funding, net R and trigger/execution prices; reconcile equity with realized and any open-position components explicitly, never double-subtract embedded slippage. Hand-calculated trades, zero-trade schema and open-position reconciliation fixtures required.

### P1-C/D/E — causal features, snapshots and experiments (F12)
Causal feature engineering merged with PR #25. The [P1-D proposal](P1D_WALK_FORWARD_ROBUSTNESS_SPECIFICATION.md)
defines the proposed F07/F12 evidence, loader, runner and inference contracts under protocol 12.
Implementation and registered experiments require separate approvals.

Causal features include actual consumer availability, quality and version. Missing required data yields
abstention or exclusion. For P1-D, retain exact normalized trade, mark, funding, metadata and quality
inputs via bounded consistent read/export, with stable ordering, checksums, extraction revision, and
available observation, revision and visibility evidence. Verify concurrent repair, deterministic replay
and explicit failure for missing or corrupt snapshots. Immutable latest-row exports preserve their
extraction and require separate historical visibility evidence to support an earlier as-of claim. Apply
doc 12 loader-enforced holdout rules before extraction or inspection. Preserve the original November
2025–November 2026 interval as inspected development data. Retain the chronological folds, purge and
embargo, registered trial budget and dependence-aware uncertainty requirements. P1-E uses registered
Donchian, regime-trend and cross-sectional momentum hypotheses and matched no-trade, take-all and EMA
controls. Record pass, fail or insufficient. [P1-C qualification contract](P1C_CAUSAL_FEATURE_ENGINEERING_SPECIFICATION.md#c01-historical-availability-and-research-qualification)

Do not introduce a new research phase or require P2-A financial migration for offline research. Integrated paper and independent challengers retain separate gates in 11/10. Evidence packets per 13 §7 required before closure.

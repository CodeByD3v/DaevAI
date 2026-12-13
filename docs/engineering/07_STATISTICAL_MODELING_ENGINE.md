# DaevAI — Statistical Modeling Engine

Date: 2026-11-26 | Proposed specification; not implemented or validated. Extends W06/W07/W10/W12/W15. Read 01–06 first. Source basis: uploaded repository `docs/MODELING.md` §§1–12 and the existing engineering pack; additional methods below are research proposals.

## 1. Decisions and scope

Distinguish deterministic replay (what happened under specified execution assumptions), statistical inference (how uncertain the estimate is), forecasting (what might happen next) and hard risk enforcement (what is permitted). Do not replace the backtester with a stochastic price generator. Keep EMA 12/26 as control. The historical reported 4h return of -36%, 1h return of -96.6% and 4h zero-cost return of -7.3% predate the corrected fill model. Do not treat these as current AWS results. Corrected reruns (11 §1; 15 majors): 4h -30.9%, 1h -96.9%, 4h zero-cost -1.4%; whole COIN universe 4h -0.9%. Engineering correctness and economic viability are distinct gates.

First export actual AWS metrics/trades/equity and matched paper outcomes; reconcile all financial effects and repair DAI-01–18 as applicable. Use W06 attribution to separate entry/exit quality, spread, slippage, fees, funding, risk rejection, universe and regime effects. MFE/MAE must use only the trade's actual holding interval and distinguish mark from executable price. Reconcile net PnL against the ledger; do not subtract slippage twice when already embedded in fills.

**Priority and approval:** chronological validation, dependence-aware uncertainty and honest multiplicity control are mandatory; predictive statistical models are not. Under [12](12_RESEARCH_PREREGISTRATION_PROTOCOL.md), use simple empirical/EWMA/rule references where needed. GARCH/HMM/Kalman/survival and other advanced methods require an identified residual problem, adequate coverage, a frozen comparison and separate trial budget. No volatility or regime model is necessary merely to claim a sophisticated architecture.

## 2. Statistical method selection

| Method | Input/output | Decision and validation |
|---|---|---|
| Chronological walk-forward | Timestamped examples and outcome intervals → disjoint train/calibration/test | Mandatory; ≥3 folds; purge overlapping labels and embargo where necessary; untouched final or prospective holdout |
| Moving/stationary block bootstrap | Aligned net portfolio return matrix → sampling distribution | First implementation; preserve same-time cross-asset dependence; test block length sensitivity |
| Monte Carlo | Empirical or calibrated parametric scenarios → distribution of equity/drawdown | Use bootstrapped returns first; clearly separate hypothetical stresses from estimated probabilities |
| Probabilistic Sharpe ratio (PSR) | Sharpe benchmark, sample size, skew/kurtosis | Secondary evidence; serial dependence and small samples invalidate naive confidence |
| Deflated Sharpe ratio (DSR) | PSR inputs plus trial selection information | Report number/correlation of trials and effective trial-count assumptions; do not hide failed trials |
| Probability of Backtest Overfitting (PBO) | Comparable trial-by-period performance matrix | Diagnostic for selection bias using CSCV where appropriate; not a replacement for chronological testing |
| Bayesian estimation | Explicit prior, likelihood and data → posterior | Research challenger for expectancy/regime estimates; prior sensitivity and posterior predictive checks |
| Hypothesis testing | Matched out-of-sample net return differences | Block-based intervals/tests; adjust for multiple comparisons; report effect size, not just p-value |
| Parameter sensitivity | Predeclared local grid | Reject isolated peaks; record all trials; select only on allowed periods |

Use time-aligned portfolio returns at fixed intervals including flat intervals. Do not shuffle individual overlapping trades as IID. Define external cash flows separately. Annualize only with stated 24/7 sampling frequency and assumptions. For serial dependence use suitable HAC or bootstrap uncertainty; never claim exact confidence when observations are few or structurally changing.

## 3. Bootstrap and scenario implementation

Proposed interface: `research.robustness.run(spec, returns, exposures, costs) -> RobustnessReport`. `spec` includes run ID, seed, time unit, horizon, block scheme and lengths, scenario count, risk limits, cost stress grid and source snapshot. Defaults may start at 2,000 resamples with multiple block lengths chosen from dependence diagnostics; these are engineering starting points, not universal requirements. Resample entire aligned time blocks with all symbols and cash/portfolio effects; preserve cross-sectional dependence. Recompute compounded equity, max drawdown, downside quantiles, probability of negative terminal return, probability of breaching limits and confidence interval of mean net return. For dynamic strategies where sizing and risk change with path, rerun policy on coherent scenarios instead of claiming resampled returns are exact execution paths. Compare original path and stressed paths. Seed and version every run.

Costs: baseline calibrated costs, 1.5x fee/slippage stress per MODELING.md, wider spread, delayed fills, funding shocks, liquidity reduction, missing data and correlated adverse returns. A stress is not a forecast probability unless calibrated. Report assumptions and sample coverage. No forced profitability target. Never use holdout outcomes to tune a stress model.

## 4. Forecasting and state estimation

| Model | Target | Baseline / gate |
|---|---|---|
| EWMA | Conditional variance | First volatility baseline; positive finite variance, decay fitted on training |
| GARCH(1,1), Student-t | Next-horizon variance and heavy-tailed innovations | Compare EWMA and realized volatility; check convergence, persistence, residual diagnostics; fallback if fit invalid |
| EGARCH/GJR-GARCH | Asymmetric volatility | Challenger only if incremental out-of-sample benefit |
| HAR realized volatility | Multi-horizon realized variance | Compare EWMA/GARCH; causal aggregation |
| Rule-based regime | Trend, direction, volatility and unknown state | ADX/slope/volatility threshold baseline; training-fit thresholds, hysteresis |
| HMM | Filtered state probabilities | Fit training only; use forward filtering, never future-conditioned smoothing; stable state mapping, posterior uncertainty |
| Gaussian mixtures/change-point | Latent states / breaks | Challenger; distinguish online alarms from offline retrospective segmentation |
| Kalman filter | Dynamic trend or spread state | Compare moving average; causal filtering, not smoothing; tune process/measurement noise in train |
| ARIMA/ARIMAX | Conditional mean of stationary return or transformed series | Naive/zero-return baseline; use only external values available at forecast time; no priority as trading signal |
| OU / cointegration | Candidate mean-reverting spread | Train hedge ratio, stability and stationarity tests, out-of-sample decay/half-life; account for both legs, funding and liquidity |
| Bayesian/ridge regression | Factor/return estimates with uncertainty | Compare naive and regularized baseline; assess uncertainty and stability |

For example, GARCH variance `h_t = omega + alpha*epsilon_(t-1)^2 + beta*h_(t-1)` requires valid parameters and fit checks. It predicts volatility, not direction. A regime estimate is not an observed truth; allow overlapping trend and volatility dimensions and abstention. Avoid running refits on every tick. Evaluate variance forecasts with QLIKE or suitable realized-volatility loss and calibration, regimes with stability and downstream net utility, directional forecasts with economic metrics as well as forecast error. Store forecast origin, availability, horizon, model version, fit window, status and uncertainty.

### Causal prediction filtering and holding-duration research

Only in an approved optional filtering experiment, compare raw calibrated predictions, EMA/EWMA and causal Kalman filtering on the same folds. For binary probability filtering use bounded transformations such as clipped log-odds, fit process/measurement noise in training only and recalibrate the filtered output separately. For multiclass exits preserve a valid probability simplex. Evaluate Brier/log loss, calibration, false regime switches, delay around genuine reversals and net downstream utility; no smoothing with future data, no assumed improvement.

If the conditional capital-time challenger is approved, estimate holding duration first from empirical conditional distributions (by strategy, side, horizon and liquidity), then compare regression or survival/competing-risk models if supported. Separate entry-to-exit from reserve-to-release; include unfilled/cancelled candidates and right censoring, use a defined finite horizon and restricted mean survival time where appropriate. Do not use realized future duration in ranking. Report duration error, censoring coverage, calibration and estimated versus realized capital-time; missing or invalid estimates abstain. See 08 §6.

## 5. Risk modeling (advisory, W12)

Use historical Expected Shortfall first: loss is positive for adverse PnL; VaR is the loss quantile and ES is mean tail loss (with proper treatment of discrete tails). State horizon and confidence, e.g. daily 95%/99% research estimates. Evaluate exceedances and tail sample adequacy; use coverage and independence diagnostics for VaR and joint VaR/ES evaluation. EVT peaks-over-threshold/GPD is a later challenger with threshold sensitivity, sufficient extremes and dependence treatment. Shrinkage covariance first for correlation/exposure, DCC-GARCH only if materially useful. Quantile regression for expected adverse excursion and downside; check pinball loss and empirical coverage. Deterministic margin/liquidation and exposure limits remain authoritative; never use estimated VaR as maximum possible loss. Stress correlated moves, gap risk, stale market and funding shocks. If estimates are invalid, abstain or apply preapproved conservative fallback; do not relax hard limits.

## 6. Execution statistics for paper trading (W07)

Start with observed spread/slippage and latency distributions conditional on symbol/liquidity, size, volatility, side and time. Market impact is an empirical size/depth model, not a constant guarantee. Limit-order fill probability/time-to-fill models (logistic/survival) require quotes, order lifecycle and censoring; model queue position only if evidence supports it. Respect partial fills, cancellations, exchange filters and timestamps. Mark price is not an executable quote. Existing raw order-book collection was deliberately deferred: first measure value of signed-volume proxies, then propose bounded BBO/depth aggregates on shortlisted assets if approved. Paper fills alone cannot calibrate real exchange fill distributions; explicitly label estimates and require separate authorized testnet/live evidence for execution fidelity. No live authorization follows from this document.

## 7. Deliverables and acceptance

Proposed `research/{folds,robustness,statistics}.py`, `models/statistical/`, `models/risk/`, reuse existing analytics and replay. Suggested libraries: NumPy, SciPy, statsmodels, arch, hmmlearn, scikit-learn; FilterPy/PyMC only when justified. Pin versions and test licenses/resources before adoption. Persist manifest, returns, fold metrics, block sensitivity, uncertainty, trial history, stress, calibration, model status and decision report. Register rejected experiments.

- Deterministic seed replay and known synthetic fixtures; constant/no-trade returns handled explicitly; invalid Sharpe/PF undefined, not zero.
- Chronological leakage and prefix-invariance tests, fold-overlap and missing-data tests.
- Cross-asset dependence preserved in bootstrap; scenario cost accounting and equity reconciliation verified.
- Forecast fallback, stale input, fit failure, extreme-tail and insufficient-sample tests.
- Out-of-sample positive cost-stressed confidence interval and controls as defined in MODELING.md; proposed PF/Sharpe floors in 02 are supplemental, not substitutes.
- Resource load and bounded jobs on AWS; no collector interruption. No production changes or new model results asserted.

References for further research (not a fresh verification): Bailey et al., *The Probability of Backtest Overfitting*; Bailey & López de Prado, *The Deflated Sharpe Ratio*; Politis & Romano, *The Stationary Bootstrap*. See 08 for model contracts and 10 for release gates.

---

## 8. HEAD integration: validated data and execution uncertainty (2026-12-13)

[11 §6A](11_RECONCILED_IMPLEMENTATION_PLAN.md#6a-head-audit-integration--canonical-work-ownership-2026-12-13) defines ownership; [13 F04/F06/F07/F10/F12](13_PHASE_4_1_HEAD_AUDIT_AND_REMEDIATION.md#3-finding-register) identifies evidence limitations. Statistical estimates must consume P1-A corrected liquidation and qualified settled funding/coverage, P1-B diagnostics and P1-D retained consistent input snapshot; no retrospective coverage or exact-price claim from an exact-rate label. Register estimated price and intrabar ambiguity sensitivity before evaluation. No assumed missing returns/zero fill, no treating excluded symbols as successful trades; cash periods follow registered portfolio rules.

For P1-D retain aligned portfolio time blocks for dependence-aware bootstrap, preserve cross-symbol dependence, record seeds, effective sample adequacy and undefined metrics; doc 12 controls trials and untouched holdout. Test concurrent input repair through snapshot consistency and stable rerun; no further access to protected data without registration.

P3-A supplies measured delay, spread, trigger/fill and expiry differences; register conservative ordering and tolerances, compare matched exposure and funding boundaries rather than assume OHLC/tick equivalence. Risk estimates remain advisory to P2-C hard independent limits and atomic reservations. No new model required to fix these defects; optional models remain conditional. Expected evidence: comparable samples, reproducible uncertainty and explicit insufficient-data decisions, not guaranteed edge.

# 06 — Statistical Modeling & Preregistration Audit (`TASK-STA-*`)

Audit of `docs/engineering/07_STATISTICAL_MODELING_ENGINE.md`, `12_RESEARCH_PREREGISTRATION_PROTOCOL.md`, and `docs/MODELING.md`.

---

## 1. Key Strengths
- Correctly refuses to replace deterministic backtesting with synthetic stochastic price generators `[D]`.
- Separates **development data** (`Nov 2025 – Nov 2026`, already inspected!) from **prospective holdout** (`Dec 2026+`) `[D]`.
- Mandates chronological splits, purge + embargo, dependence-aware block resampling, cost stress, and beating take-every-trade + EMA + no-trade baselines with a positive cost-stressed CI `[D]`.
- Properly prioritizes **EWMA**, **Ledoit–Wolf shrinkage covariance**, **historical ES**, and **causal (filtered, never smoothed) HMM/Kalman** over fragile exotic models `[D]`.

---

## 2. Critical Statistical Flaws & Gaps Found

### 2.1 Severe Underpowering at `4h` & Unfilled Preregistration (`doc 12`)
- **All 32 fields** in `docs/engineering/12_RESEARCH_PREREGISTRATION_PROTOCOL.md` (alpha, trial cap, MDE, power target, block length, placebo replication count, holdout end, compute budget) are still **`null`** `[D]`.
- **Sample-size math reality:** 1 year of `4h` bars = `2,190` bars. At `max_bars = 48` (8-day max hold), there are only **~45 non-overlapping 8-day epochs** in a full year (~15 epochs per fold across 3 walk-forward folds!). Even across 519 altcoins, high BTC-beta correlation collapses cross-sectional breadth to far fewer independent bets (`N_eff`).
- Even with annualized Sharpe = `1.0` and zero skew/tails, a 1-year backtest has Sharpe standard error $\text{SE}(\widehat{\text{SR}}) \approx \sqrt{1/T} \approx 1.0$ (and `≥ 30 days` minimum in `backtest/metrics.py` has $\text{SE} \approx \sqrt{365/30} \approx 3.5$!).
- **Single-regime bias:** Nov 2025 – Nov 2026 was predominantly bearish (`BTC -27.8%`, `EW -37.8%`). Fitting `E00`–`E04` or regime thresholds on 1 macro year cannot certify bull/chop generalization.

### 2.2 Missing Validation & Multiple-Testing Tools (`07`–`13`)
None of `docs/engineering/07`–`13` include:
- **Purged K-Fold / CPCV (Combinatorial Purged Cross-Validation)** for low-variance path distributions across limited history (note: **CSCV** is mentioned in `07` for PBO, which is $\binom{S}{S/2}$ exponential if $S$ is large — pick e.g. $S = 8 \text{ or } 16$).
- **White's Reality Check (RC)**, **Hansen's Superior Predictive Ability (SPA)**, or **Romano–Wolf Stepdown** — all far better suited than conservative Holm-Bonferroni (`doc 12`) when testing dozens of correlated crypto strategies/features!
- **Effective sample size $N_{\text{eff}}$ formula** correcting for both temporal autocorrelation (Newey–West / Bartlett) and cross-sectional asset correlation.
- **Automatic block-length selection** (e.g., **Politis–White** optimal block length with Patton–Politis–White correction).
- **Sequential alpha-spending / anytime-valid testing** if the prospective holdout is monitored before its end date.

### 2.3 The 80-Hour Bootstrap Compute Trap
- `07 §2-3` asks for **2,000 block-bootstrap resamples × multiple block lengths** and warns that path-dependent policies must be rerun on coherent scenarios.
- At **~50 s** per P1-A replay (`13 F04`), `2,000 × 3 = 6,000` full-engine serial reruns would take **~83 hours per strategy**!
- **Fix:** Use **stationary block bootstrap on precomputed aligned portfolio return matrices** (4h/daily net returns + exposures) in NumPy (**2,000 resamples < 100 ms!**), and reserve full-engine dynamic-policy reruns for **50–100 targeted stress scenarios** (or vectorized NumPy policy runs under `TASK-BKT-08`).

### 2.4 Fat Tails, Non-Stationarity & Mathematical Edge Cases
- **Infinite variance / kurtosis traps:** Crypto altcoin returns routinely exhibit tail index $\nu \le 4$ (sometimes $\nu \le 2$ during cascades).
  - If $\nu \le 4$, the 4th moment diverges → **kurtosis-based PSR / DSR formulas (`07`) break down**!
  - If $\nu \le 2$, variance diverges → **OLS / Ridge / Sharpe / CLT break down**!
  - Require explicit tail-index / Hill-estimator diagnostics and report robust alternatives (Huber/trimmed mean, median/IQR, empirical quantile ES, bootstrap CI stability checks).
- **Stationarity gating:** `07` mentions stationarity only inside OU/cointegration. Gate mean-reversion/regression features and returns with ADF + KPSS + structural-break checks on train folds only.
- **Complexity traps on 519 symbols:**
  - Pairwise OU / cointegration (`07` L48): $\binom{519}{2} = \mathbf{134{,}421}$ pairs (severe multiple-testing explosion + singular matrices + delisting churn!). Only test curated economic pairs (e.g., BTC/ETH, L1/L2 sector baskets) or PCA/residual factor stat-arb.
  - `DCC-GARCH` (`07` L61): $O(N^2)$ over 519 symbols = 134,940 dynamic correlations — computationally brittle and statistically rank-deficient on 1 yr of data. Stick to **Ledoit–Wolf shrinkage** + **EWMA / HAR-RV** volatility (much cheaper and cleaner than Student-t GARCH for crypto!).
- **HMM pitfalls (`07` L44):** Missing label-switching stabilization rule (order states canonically by variance/mean on train) and explicit forward-only recursion (`alpha_t`, never Viterbi/forward-backward smoothing!).
- **Kalman on clipped log-odds (`07` L55):** Log-odds of binary probabilities are non-Gaussian and non-linear; tuning Kalman `(Q, R)` + post-hoc recalibration risks double-overfitting on small folds. Compare raw calibrated vs simple EWMA first.
- **Missing explicit equations in `07`:** Only `GARCH(1,1)` has a formula; Student-t QLIKE, HAR-RV, ES discrete-tail interpolation, RMST, PSR/DSR, and Politis–White block length all need canonical equations before implementation.
- **Capital-time Fieller ratio bias (`08 §6.1` L105):** Plug-in ratio $\hat{E}[\text{net PnL}] / \hat{E}[\text{margin\_hours}]$ blows up when predicted holding hours are tiny (classic Fieller problem) and biases toward tight-stop high-leverage turnover over total-equity risk-adjusted return. Use **stop-risk capital (`1R`)** + portfolio drawdown constraints, or impose a minimum expected-duration floor and bootstrap the ratio directly.
- **`initial_R_cash = q * |E - stop|` gap/sign bug (`02`, `06`):** If a gap fills `E` **at** `stop`, denominator is `0` (`inf`/`NaN`); if a gap fills **past** `stop`, `abs()` silently flips negative risk distance positive! Guard with `signed_risk = d * (E - stop)` and flag `gap_past_stop` separately instead of taking `abs()`.

### 2.5 Crypto-Perp Specifics Missing From `07`–`12`
1. **Dynamic funding-interval regimes** (`8h/4h ↔ 1h` flips under extreme basis — `[E]`) — regime indicator & carry feature, not just a cost.
2. **Intraday/weekly seasonality** (weekend liquidity drops, UTC 00/08/16 funding-stamp flow clustering, Asia/US session transitions).
3. **Scheduled macro jumps** (CPI, FOMC, token unlocks) — heteroskedasticity & gap risk.
4. **`!forceOrder@arr` 1 Hz throttle bias** (Binance caps liquidation stream at 1 event/symbol/sec, severely undercounting cascade peaks — treat strictly as lower-bound indicator!).
5. **Token redenominations / ticker migrations** (`1000SHIB`, contract swaps) and **single-quote USDT depeg** tail risk.

### 2.6 P1-D Exact Binomial Monte Carlo Review (`origin/main` PR #26 & Draft PR #27)
- **What is sound (keep):** P1-D §9 R02 replaces `doc 12`'s flawed literal rule (`X <= 20/400` only passes **55.91%** for a perfectly calibrated null; `Y >= 320/400` only **52.99%** at 80% power) with **600 exact binomial replications** (`X <= 44` across 3 nulls, `Y >= 454` across 6 known-edge alternatives; union bound `<= 0.0397` to block a valid pipeline, `<= 0.0146` to accept a bad one). `research/robustness.py` cleanly centers moving-block bootstraps at exact conditional expectations, preserves fold boundaries, and shares common PCG64 indices across arms (`[S]` PR #27).
- **Compute bottleneck measured in PR #27 (`p1d_ir27_final_resources.json`):** `research/controls.py` launches `9 × 600 × folds × 3 × 2` = **`97,200` full `Backtester` calls** at `folds=3` (`129,600` at 4, `388,800` at 12). The **1-rep tiny pilot** took `14.98 s` (`162` engine calls, `9` `infer()` calls, `2.70 MB`) → **~2.5 hours & ~1.62 GB** uncompressed even on the toy pilot! **~86% of that time** (`1,436 ms` vs `~77 ms` replay on `ema-stress`) is spent rebuilding `PCG64(seed_for(...))` via SHA-256 and hashing index bytes inside a Python loop per replicate (`TASK-REF-09`).
- **Statistical caveats:** Passing synthetic controls validates *plumbing*, **not** `alpha = 0.05` on real crypto returns with $\nu \le 4$ fat tails or regime shifts; indifference bands still accept `47.8%` at true FPR `7.5%` and `37.3%` at true detection `75%`; `power_for_variance()` uses a Gaussian `NormalDist` approximation that underestimates skewed/fat-tailed sample needs. *(Requires owner approval before overriding `doc 12`'s existing literal rule.)*

---

## 3. Ready-to-Fill `doc 12` Preregistration Skeleton

*(Fill every `[OWNER DECISION]` BEFORE inspecting any post-Nov-2026 data!)*

| Field | Audit Recommendation | Value |
| --- | --- | --- |
| `development_end_ms` | Freeze at `2026-11-30T23:59:59.999Z` (enforced in loader!) | `[OWNER DECISION]` |
| `prospective_start_ms` | First untouched day post-freeze + P0-C funding ready | `[OWNER DECISION]` |
| `research_timeframes` | Compare power/costs on `1h` and `4h` (and `15m` screened only if fees < edge) | `[OWNER DECISION]` |
| `primary_endpoint` | Mean daily aligned net portfolio return (after real fees, funding, impact slippage) | `[OWNER DECISION]` |
| `controls_E00` | No-trade, take-every-trade, EMA(12/26) with 120-bar warmup + arrival-order | Fixed |
| `validation_scheme` | Expanding walk-forward (≥ 4 folds) + CPCV diagnostic + disjoint calibration | `[OWNER DECISION]` |
| `purge_embargo_bars` | `purge = max_bars`; `embargo = ceil(0.01 * N_bars)` (min `max_bars`) | `[OWNER DECISION]` |
| `multiplicity_method` | Hansen's SPA / Romano–Wolf stepdown (α = 0.05) + DSR supplemental | `[OWNER DECISION]` |
| `trial_cap_total` | Count ALL manual tweaks, feature subsets, seeds, and retries (e.g., ≤ 50 for `E00`–`E04`) | `[OWNER DECISION]` |
| `bootstrap_config` | Politis–White stationary block bootstrap, `B = 2,000` on return matrix | `[OWNER DECISION]` |
| `placebo_replications` | Random-entry + block-permuted-label + synthetic no-edge (e.g., 200 reps each) | `[OWNER DECISION]` |
| `cost_stress_levels` | `1.0×`, `1.5×`, `2.0×`, `3.0×`, `10.0×` cascade stress (`TASK-BKT-04`) | `[OWNER DECISION]` |
| `power_target / MDE` | Compute from dev-window variance & $N_{\text{eff}}$ (`TASK-STA-01`) | `[OWNER DECISION]` |
| `compute_budget` | Max wall hours on `LOCAL-CPU` (no AWS research!) | `[OWNER DECISION]` |

---

## 4. Task Breakdown (`TASK-STA-*`)

### `TASK-STA-01` — Run Power / MDE Simulation & Complete `doc 12` Preregistration
- **Severity:** `P1-High` | **Machine:** `LOCAL-CPU` | **Effort:** `M` (1–2 d) | **Depends on:** `TASK-CMP-03`, `TASK-BIN-05`
- **Action:** Using dev-window Parquet data only, compute empirical variance, cross-asset average correlation, autocorrelation, effective sample size $N_{\text{eff}}$, and **Minimum Detectable Effect (MDE)** at 80% power / α = 0.05 across `15m`, `1h`, and `4h` horizons (comparing signal frequency vs fee/slippage drag!). Present owner with exact expected months/years of prospective holdout needed to prove Sharpe `0.5 / 1.0 / 1.5`, then freeze `doc 12`.
- **Acceptance Criteria:** Every `null` field in `docs/engineering/12_RESEARCH_PREREGISTRATION_PROTOCOL.md` populated and committed before touching `Dec 2026+` data.

### `TASK-STA-02` — Build `analytics/validation.py` (Purged K-Fold, CPCV, SPA/RC, Politis–White Bootstrap)
- **Severity:** `P1-High` | **Machine:** `LOCAL-CPU` | **Effort:** `M` (2–3 d) | **Depends on:** `TASK-CMP-03`, `TASK-CMP-06`
- **Action:** Implement in NumPy/SciPy (vectorized, fast on Ryzen 7840HS):
  1. `PurgedWalkForward` & `CPCV` splitters (global max-hold purge across simultaneous symbols + embargo).
  2. Automatic Politis–White stationary block length estimator + fast aligned return-matrix bootstrap (`B = 2,000` in < 1 s).
  3. **White's Reality Check / Hansen's SPA** + **PSR / DSR** (with explicit kurtosis validity check & fallback if $\nu \le 4$!).
  4. **Effective sample size $N_{\text{eff}}$** estimator correcting for both autocorrelation and cross-sectional BTC-beta correlation.
  5. Placebo suite (random entries, block-permuted labels, synthetic zero-edge random walk + positive MDE-injection control).
- **Acceptance Criteria:** Positive control passes at ≥ 80% power; negative placebo FPR ≤ 5% (± MC error) over 200 replications; `B = 2,000` bootstrap finishes < 1 s.

### `TASK-STA-03` — Document Exact Equations & Implement Lean Baseline Risk/Vol Estimators
- **Severity:** `P2-Med` | **Machine:** `LOCAL-CPU` | **Effort:** `M` (1–2 d) | **Depends on:** `TASK-STA-02`
- **Action:** Build `models/statistical/` with **cheap, numerically stable estimators first** — `EWMA` vol, `HAR-RV` (1d/7d/30d causal realized vol), **Ledoit–Wolf shrinkage covariance**, **historical quantile VaR/ES** (with Kupiec/Christoffersen coverage checks), and **ADF/KPSS + Hill tail-index diagnostics** — before touching Student-t GARCH, HMM, or OU/cointegration. Write canonical formulas (QLIKE, ES, RMST, `signed_risk`) into `07`.
- **Acceptance Criteria:** All estimators run on 519 symbols × 1 yr `4h` in < 5 s locally with zero look-ahead (prefix-invariance tests pass); NaN/non-convergence always returns explicit abstention.

### `TASK-STA-04` — Enforce `development_end_ms` Holdout Guard & Fix `initial_R` Gap Edge Case
- **Severity:** `P1-High` | **Machine:** `LOCAL-CPU` | **Effort:** `S` (0.5 d) | **Depends on:** `TASK-CMP-03`, `TASK-STA-01`
- **Action:** Hard-enforce `development_end_ms` inside the Parquet/DuckDB research loader (single audited unlock entry point for confirmatory test only; any read logs timestamp + git SHA). Update `P1-B`/analytics R-multiple helper to track `signed_risk = d * (E - stop)` and flag `gap_past_stop` rather than calling `abs()` or dividing by `0`.
- **Acceptance Criteria:** Attempting to load `>= development_end_ms` in exploration mode raises `HoldoutAccessDenied`; gap-at-stop and gap-past-stop tests return explicit sentinel flags instead of `±500R` or `ZeroDivisionError`.

### `TASK-STA-05` — Implement Crypto-Perp Regime & Seasonality Baseline (`E00`–`E02`)
- **Severity:** `P2-Med` | **Machine:** `LOCAL-CPU` | **Effort:** `M` (2 d) | **Depends on:** `TASK-BKT-08`, `TASK-STA-01`, `TASK-STA-02`
- **Action:** Build transparent, causal rule baselines with zero free magic weights:
  - `E00`: EMA(12/26) (120-bar warmup), no-trade, take-every-trade.
  - `E01`: Single-factor causal tests (returns, ATR%, ADX, rel volume, taker-buy imbalance, settled funding rate, funding-interval regime flag, UTC session/weekend flags).
  - `E02`: Donchian breakout, regime-filtered trend (causal vol-percentile + ADX with hysteresis, thresholds fit on train only), cross-sectional momentum (point-in-time universe, normalized by vol).
  - Evaluate all via `TASK-BKT-08` (fast screen) → confirm survivors in `backtest/engine.py` (mark mode, Binance 1.25%+ liq fee, impact slippage).
- **Acceptance Criteria:** Every trial logged (including failures); matched comparison tables by regime, direction, liquidity bucket, and cost stress (`1×/1.5×/2×/3×/10×`).

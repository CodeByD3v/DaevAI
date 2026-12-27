# 07 — ML Architecture, Feature Pipeline & `P1-C` Audit (`TASK-ML-*`)

Audit of `features/` (`contracts.py`, `indicators.py`, `inputs.py`, `manifest.py`, `registry.py`, `engine.py`), `docs/engineering/P1C_*`, and `docs/engineering/08`–`10` + `docs/DESIGN.md`.

---

## 1. Honest Verdict on `P1-C` (PR #25)

`P1-C` is exceptionally clean code — and a textbook case of **over-engineering relative to research velocity**:
- **6 review churn cycles** (`R03` → `R03-A/B` → `R03-C/D` → `R03-E` → `R03-F`) were spent solving rare canonical attestation/alias/cutoff edge cases on synthetic funding streams.
- **Zero real DB compatibility today:** Current PostgreSQL tables (`candles`, `funding_settlements`, `open_interest`, `symbols`) lack consumer-availability clocks, revision history, and per-row network columns (`P1C_SPEC` L38–42), so `P1-C` cannot produce strict point-in-time features from any existing DB table!
- **Only 11 scalar textbook indicators**, while high-value alpha families (cross-sectional RS, funding z-score, OI delta/reset, normalized Donchian/ATR position) remain deferred.
- **Performance wall:** Pure-Python 2,106-bit exact volume accumulators + canonical UTF-8 JSON + SHA-256 hash chain per bar yield **~16.6k decs/s compute / ~8.5k decs/s encoded** (`p1c_r03f_resource_matrix.json`) — projecting **4.4–8.6 hours** for 500 symbols × 1 yr of `1m` bars *before any DB I/O*!

> [!TIP]
> **Recommendation:** **Freeze `P1-C` as-is** as the thin live/audit reference contract (no more `R03-G`-style edge-case cycles!). Build a **fast vectorized Polars/NumPy research feature pipeline** over local Parquet with **unit-tested numerical parity** against `features/indicators.py`.

---

## 2. Concrete Bugs Found in `features/` (`[S]`)

1. **`features/inputs.py:290` (`FundingState._prepare_due`)** — Caps `len(self.due)` at `2`. Receiving 2 future `due` keys before `decision` advances past the old `latest_due` (e.g., interval shift `8h → 1h` or ahead-of-time schedule notices) returns `False` and **permanently fails** the funding stream with `input_buffer_limit`.
2. **`features/inputs.py:340` (`FundingState.metric`)** — Checks `if state.schedule is not None and due > decision`, but `state.schedule` is a `tuple` (never `None`!), so empty-tuple entries needlessly invalidate the `next_cutoff` cache.
3. **`features/indicators.py:160,165` (`CandleIndicators._directional`)** — Calls `self.adx.reset()` whenever `tr == 0` or `max(pos, neg) == 0`, wiping out the entire ADX warmup history on flat candles (frequent on illiquid `1m` perp bars!).
4. **Non-stationary raw quote-price features (`features/registry.py`)** — `atr.v1`, `donchian_upper.v1`, and `donchian_lower.v1` are in raw quote price units (e.g., `$90,000` BTC vs `$0.002` altcoin). Always convert to **scale-free ratios** (e.g., `(close - lower) / (upper - lower)`, `(close - upper) / atr`) before feeding to ML models!
5. **EMA seed mismatch vs live control:** `features/indicators.py` uses **SMA-seeded EMA**, whereas `EmaCrossStrategy` seeds from **first close** — harmless with 120-bar warmup, subtle parity trap at 27 bars!
6. **Input-window API footgun (`features/inputs.py` `admit()`)** — Rejects `warmup_start_ms == scope.start_ms` when `warmup_start_ms` aligns to bar grid (because `first - width < scope.start_ms`). Document clearly.
7. **Unexplained `+3,676 B` deterministic growth** in `P1-C` `long` benchmark (`274,108 → 277,784 B` from 10k→100k decisions/key; negligible, likely int/internal growth, worth checking once).

---

## 3. ML Architecture Audit (`docs/engineering/08`, `09`, `10`, `DESIGN.md`)

### 3.1 Missing ML Rigor in `08`–`10`
- **No sample uniqueness / overlap weighting** — Concurrent overlapping triple-barrier trades (up to 48-bar holds × 519 symbols!) heavily violate IID assumptions. Without **average uniqueness weights** (López de Prado) + effective sample weighting, GBDTs dramatically overfit persistent macro swings!
- **No explicit training loss functions** — `08` names evaluation metrics (Brier, QLIKE, pinball, MAE, CRPS) but **zero training losses** (log-loss with class/uniqueness weights, Huber/MSE for net return, LambdaRank/pairwise for cross-sectional ranking, competing-risk multinomial / discrete-time hazard for `TP / SL / timeout / liq`, pinball loss for MAE quantiles).
- **Binary `timeout = 0` collapses neutral exits into `-1R` stops** — Model either a **3-class / 4-class outcome head** (`TP`, `SL`, `timeout`, `liq`) + conditional `E[net_R | outcome]`, or direct **net-return regression** with uncertainty!
- **Calibration trap:** Isotonic regression overfits badly under ~1,000 independent samples — default to **Platt / sigmoid calibration** on a disjoint chronological calibration fold (compare isotonic only when $N_{\text{eff}} \ge 2{,}000$).
- **Cross-sectional normalization leakage:** Explicitly ban full-dataset z-scores or cross-sectional ranks; compute cross-sectional ranks strictly across **point-in-time eligible symbols at timestamp `t`**, fit scalers on train folds only.
- **Indicative vs settled funding leakage:** `/fapi/v1/fundingRate` stores *finalized settled* rate with backfill `observed_ms` — only expose the *previous* settled rate (`due_ms <= decision_ms - lag`), never the *next* period's rate!
- **Missing feature-store pragmatic choice:** Do **not** deploy Feast or MLflow yet. Local **Parquet + DuckDB + JSON manifest sidecar + Git SHA** covers reproducibility cleanly on your 643 GB SSD + 15 GB RAM.

### 3.2 Hardware-Aware Model & Foundation-Model Triage (`RTX 4060 8 GB VRAM` + `15 GB RAM`)

| Tier / Candidate | Compute Fit on Your Hardware | Pretraining Cutoff Risk | Verdict |
| --- | --- | --- | --- |
| **`E00`–`E02` Rules & Single-Factor** | Trivial (`LOCAL-CPU`, < 1 s on Parquet) | None | **Build first** |
| **`E03` Logistic / `E04` Ridge** | Trivial (`LOCAL-CPU`, seconds) | None | **Build next (baseline ML)** |
| **`E05` LightGBM / XGBoost (+ Ranker / Quantile)** | Excellent (`LOCAL-CPU` 8C/16T, minutes) | None | **Primary conditional ML model** |
| **Discrete-Time Survival / Competing Risks** | Easy (`LOCAL-CPU`, LightGBM/scikit-learn) | None | **Fix for `timeout=0` & holding time** |
| **`Kronos-mini` (4.1M) / `small` (24.7M) / `base` (102.3M)** | Fits **RTX 4060 8 GB** (zero-shot / LoRA) | **HIGH** on Nov 2025–Nov 2026 (AAAI 2026)! | **Late `E07` post-cutoff ablation only** |
| **`Kronos-large` (499.2M) full fine-tune** | **Exceeds 8 GB VRAM** (needs multi-GPU) | **HIGH** | **Skip** |
| **`Chronos-Bolt-small` / `TimesFM 2.5`** | Small fits 8 GB; larger tight | **HIGH** (non-financial corpus too) | **Late `E07` post-cutoff ablation only** |
| **`TabPFN` / `TabFM`** | Classic quadratic attention (~1k-row cap); TabFM multi-GPU bug | **HIGH** (TabFM 2026-06-30!) | **Skip / tiny tabular sanity check only** |
| **Local `FinBERT`** | Fits **RTX 4060 8 GB** easily (batch inference) | Low on crypto-specific events | **Optional `E07` on official news/notices** |
| **Hosted Grok / Paid LLMs / Live RL** | Excluded by free/local policy & sample-size reality | High / data-costly | **Explicitly do NOT build** |

> [!WARNING]
> **Artifact security (`doc 10 §4`):** Save trained models as **ONNX, `safetensors`, LightGBM text/JSON, or XGBoost UBJSON** — **never `pickle`/`joblib`** for served artifacts.

### 3.3 External Market Intelligence (`doc 09`) Priority
Do **not** start with Reddit/CryptoPanic/Twitter scraping (high noise, rate limits, bot manipulation, entity collisions). Start strictly with **official Binance announcements** (listings, delistings, contract migrations, maintenance windows, funding-interval changes) — high signal-to-noise, directly protects live positions and survivorship/eligibility tracking (`ROADMAP.md` Gap 10)!

---

## 4. Task Breakdown (`TASK-ML-*`)

### `TASK-ML-01` — Freeze `P1-C` & Fix Only the 3 Trivial `features/` Bugs (If Re-opened)
- **Severity:** `P2-Med` | **Machine:** `LOCAL-CPU` | **Effort:** `S` (0.5 d) | **Evidence:** `[S]`, `[D]`
- **Location:** `features/inputs.py:290,340`, `features/indicators.py:160,165`, `features/registry.py`.
- **Action:** Stop further `R03-*` synthetic attestation churn. On a tiny follow-up (or alongside live integration), fix: (a) `FundingState` `len(self.due) >= 2` false failure on legitimate upcoming schedules (use bounded deque/drop oldest expired rather than failing stream permanently); (b) `state.schedule is not None` → `bool(state.schedule)`; (c) `CandleIndicators._directional` preserve smoothed DM/TR across isolated flat bars (`adx` returns `None`/holds value instead of wiping warmup!). Document `warmup_start_ms == scope.start_ms` requirement and EMA seed difference.
- **Acceptance Criteria:** Flat candle inside valid series does not wipe ADX warmup; 3 rapid schedule announcements advance cleanly without `input_buffer_limit`.

### `TASK-ML-02` — Build Vectorized Polars/NumPy Research Feature Pipeline With Parity Tests
- **Severity:** `P1-High` | **Machine:** `LOCAL-CPU` | **Effort:** `M` (2–3 d) | **Depends on:** `TASK-CMP-03`
- **Action:** Implement `features/vectorized.py` over local Parquet (Polars + NumPy, strictly causal `.shift(1)` prior windows, scale-free normalized versions of ATR/Donchian/EMA-distance, cross-sectional point-in-time ranks at `t`, BTC/ETH relative returns, funding level & delta & z-score, funding-interval flag, OI % change with gap-safe timestamp delta, candle body/wick/close-location, UTC hour/day-of-week sin/cos). Add parity tests verifying exact match (`< 1e-10`) against `features/indicators.py` on the 11 overlapping v1 outputs.
- **Acceptance Criteria:** 519 symbols × 1 yr `4h` computes all features in **< 3 s** (vs 64–128 s in `P1-C`); 519 symbols × 1 yr `1m` runs in minutes instead of 4.4–8.6 hours; **zero future-bar leakage** verified via truncation-invariance test (chopping the last 50 bars yields identical values for all prior bars!).

### `TASK-ML-03` — Build Labeler (`TP / SL / timeout / liq`), Uniqueness Weights & Dataset Builder
- **Severity:** `P1-High` | **Machine:** `LOCAL-CPU` | **Effort:** `M` (2 d) | **Depends on:** `TASK-ML-02`, `TASK-BKT-04`, `TASK-STA-04`
- **Action:** Implement `research/labels.py` generating multi-outcome barrier labels (`TP`, `SL`, `timeout`, `liq`, `ambiguous`) + actual cost-adjusted net R return + **average sample uniqueness weights** (accounting for overlapping time spans across symbols) + `label_available_ms` (so training splits purge strictly by label availability, never signal time!). Never zero-fill missing features; mark missingness explicitly.
- **Acceptance Criteria:** Unit tests verify label availability ≥ exit time, uniqueness weights sum sensibly across overlapping trades, `timeout` stays distinguishable from `SL`, and `development_end_ms` blocks holdout reads.

### `TASK-ML-04` — Implement `E03` (Logistic) & `E04` (Ridge) Baselines With Safe Artifact Manifest
- **Severity:** `P1-High` | **Machine:** `LOCAL-CPU` | **Effort:** `M` (2 d) | **Depends on:** `TASK-ML-03`, `TASK-STA-02`
- **Action:** Build `models/predictive/` training + evaluation pipeline with: train-only scaling/imputation, uniqueness weighting, explicit loss functions (weighted log-loss; Huber/Ridge), **Platt/sigmoid calibration** on disjoint calibration fold, probability-to-net-EV gate (`E[net_R] > 0` after stress costs!), abstention on missing required features, and JSON/ONNX manifest saving (no `pickle`!). Log every run to `reports/experiments/` (SQLite/JSONL registry).
- **Acceptance Criteria:** Out-of-sample report emits AUC, Brier, log-loss, reliability curve, expectancy, Sharpe/DSR, cost-stressed CI (`1×/1.5×/2×/3×/10×`), and matched comparison vs `E00`–`E02`.

### `TASK-ML-05` — Conditional `E05` LightGBM (+ Competing-Risk Heads & Cross-Sectional Ranker)
- **Severity:** `P2-Med` | **Machine:** `LOCAL-CPU` | **Effort:** `M–L` (3 d) | **Depends on:** `TASK-ML-04` *(only if `E03`/`E04` pass dev sanity & preregistered gate allows!)*
- **Action:** Train **one** boosted family (`LightGBM` first; don't run 5 families before checking signal!): (a) multiclass `TP / SL / timeout / liq` probabilities (or separate calibrated barrier + net-return regression), (b) optional quantile head for MAE downside, (c) optional `LGBMRanker` grouped by timestamp `t` (LambdaRank loss, `E06`). Export Booster text/ONNX format. Watch RAM (< 6 GB peak interactive).
- **Acceptance Criteria:** Evaluated strictly on same purged walk-forward / CPCV folds and SPA/DSR trial budget as `E03`/`E04`; promoted to shadow only if net portfolio CI improves after costs.

### `TASK-ML-06` — Build Official Binance Announcements Watcher (`ROADMAP.md` Gap 10)
- **Severity:** `P2-Med` | **Machine:** `AWS` or `LOCAL-CPU` | **Effort:** `S–M` (1–2 d) | **Depends on:** None
- **Action:** Poll Binance's public announcements/CMS feed conservatively (zero auth keys, strict timeouts, circuit breaker, content-hash dedup, `published_ms` + `first_observed_ms` + `available_ms`) to flag **new listings, delistings, contract migrations/redenominations, maintenance, and funding-interval changes**. Emit alerts / eligibility events (never direct trades!).
- **Acceptance Criteria:** Historical sample archived with point-in-time `available_ms`; delisting/migration notices surface clearly in logs/DB.

### `TASK-ML-07` — Optional Post-Cutoff GPU Ablation (`E07`: Kronos-small, Chronos-Bolt, FinBERT)
- **Severity:** `P3-Low` | **Machine:** `LOCAL-GPU` (RTX 4060 8 GB) | **Effort:** `L` (3–5 d) | **Depends on:** `TASK-ML-05`, **post-cutoff prospective data (`Dec 2026+`)**
- **Action:** Benchmark **only** models fitting 8 GB VRAM (`Kronos-mini/small/base` zero-shot/LoRA, `Chronos-Bolt-small`, local `FinBERT` on `TASK-ML-06` announcements) on **strictly post-release-cutoff data** (zero pretraining leakage!) against the `E05` LightGBM baseline on matched shortlist symbols. Check license & pinned HF commit hashes first.
- **Acceptance Criteria:** VRAM peak ≤ 7 GB, latency profiled, matched OOS ablation proves incremental value over `E05` or records clean `FAIL` / `INSUFFICIENT`.

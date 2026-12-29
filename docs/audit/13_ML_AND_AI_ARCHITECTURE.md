# 13 — ML, Statistical & AI Architecture (With Decisions & Diagrams)

> [!IMPORTANT]
> **Docs-Only Architecture Reference (2026-12-27):** Defines DaevAI's **intended, evidence-driven ML, statistical, and AI architecture** — grounded in `DESIGN.md`, `MODELING.md`, `docs/engineering/07–12`, `features/` (`P1-C` merged at `8032473`), local hardware limits (**Ryzen 7 7840HS / 15.19 GB RAM / RTX 4060 8 GB VRAM**), and external benchmarks (`ml4t-diagnostic`, `qlib`, `freqtrade`, `Mimir`, `@RuuOnChain`). **Current reality check:** `analytics/` and `models/` are still 0-byte placeholders; zero ML models are trained or deployed; and zero net economic edge has been demonstrated yet.

For platform/infra design and ADRs, see [12_SYSTEM_DESIGN_AND_ADR_LOG.md](./12_SYSTEM_DESIGN_AND_ADR_LOG.md).

---

## 1. End-to-End ML & AI Pipeline Architecture

```mermaid
flowchart TD
    subgraph DATA["1. Point-in-Time Data Layer (Local Offline)"]
        PG["PostgreSQL Read-Only Export"] --> PQ["ZSTD Parquet + Snapshot Manifest (F12)"]
        PQ --> GATE{"Holdout Firewall (t before development_end_ms)"}
        GATE -- "Blocked in Dev" --> DENY["HoldoutAccessDenied"]
        GATE -- "Allowed" --> SNAP["Authorized Dev / Purged Snapshot"]
    end

    subgraph FEAT["2. Dual Feature Layer (Zero Look-Ahead)"]
        SNAP --> VEC["Vectorized Polars + NumPy Research Features (TASK-ML-02)"]
        SNAP --> P1C["P1-C Exact Online Contract (11 v1 Features, Frozen)"]
        VEC <-->|"Parity Test under 1e-10"| P1C
    end

    subgraph LABEL["3. Labeling & Weighting"]
        VEC --> BAR["Multi-Outcome Barrier Labeler (TP / SL / timeout / liq / ambiguous)"]
        BAR --> NETR["Cost-Adjusted net_R + label_available_ms (signed_risk Guard)"]
        NETR --> UNIQ["Sample Uniqueness Weights (Overlap Across Symbols & Time)"]
    end

    subgraph VAL["4. Leakage-Free Validation Engine (analytics/validation.py)"]
        UNIQ --> SPLIT["Purged Walk-Forward + CPCV (Disjoint Calibration Fold)"]
        SPLIT --> STATS["Hansen SPA / White RC / RAS / PBO / FDR / N_eff / Politis-White"]
    end

    subgraph MODEL["5. Model Tiers (Evidence-Gated, Advisory Only)"]
        STATS --> E00["E00-E02 Controls & Rules (CPU under 1s)"]
        E00 --> E03["E03 Logistic + E04 Ridge (CPU, Platt Calib)"]
        E03 --> E05["E05 Single GBDT: LightGBM OR XGBoost (CPU)"]
        E05 --> E06["E06 Cross-Sectional / Capital-Time Ranker"]
        E05 -.->|"Post-Cutoff Dec 2026+ Only"| E07["E07 Optional GPU (RTX 4060 8 GB: Kronos-small, Chronos-Bolt, FinBERT)"]
    end

    subgraph PROMO["6. Governance, Promotion & Memory"]
        E03 --> SHP{"Ship Gate: Cost-Stressed CI > 0 + SPA Pass?"}
        E05 --> SHP
        E06 --> SHP
        E07 --> SHP
        SHP -- "No / Underpowered" --> ABST["Log FAIL or INSUFFICIENT (Valid Outcome)"]
        SHP -- "Yes" --> REG["JSON / ONNX / UBJSON Manifest (trusted=True, NO pickle)"]
        REG --> GUARD["Hard-Coded: order_execution_authorized = False, live_admitted = False"]
        GUARD --> SHAD["Hash-Chained Non-Backfilling Shadow Journal (TASK-REF-02)"]
        SHAD --> PAPP["Isolated Paper Challenger -> RiskEngine -> PaperExchange"]
        PAPP --> DUCK["Append-Only DuckDB Journal (Executed + taken=False Skipped Setups)"]
        DUCK -.->|"Offline Phase 8 Champion-Challenger"| SPLIT
    end
```

---

## 2. Point-in-Time Causal Clock, Purge/Embargo & Holdout Firewall

```mermaid
flowchart LR
    T0["event_time (Bar Close / Funding Due)"] --> T1["observed_at (Local Receipt)"]
    T1 --> T2["available_at (DB/Feed Visible)"]
    T2 --> D["Decision Cutoff D (Half-Open Interval, Lag Applied)"]
    D --> W["Transport Watermark W >= D (Sealed, Late Arrivals Rejected)"]

    subgraph SPLITS["Chronological Fold Timeline (Never Random Split)"]
        direction LR
        TR["Train Fold (Fit Scalers & Weights Here Only)"] --> P1["Purge (Drop Labels Overlapping Calib)"]
        P1 --> CA["Disjoint Calibration (Platt / Sigmoid Fit)"]
        CA --> EM["Embargo (>= max_bars)"]
        EM --> TE["OOS Test Fold (No Tuning Here)"]
        TE --> HO["Locked Prospective Holdout (>= development_end_ms, Single Audited Read)"]
    end
```

**Core anti-leakage invariants:**
1. Every observation satisfies `event_time <= observed_at <= available_at <= D <= W`.
2. Training-fold scalers, volatility thresholds, and cross-sectional ranks are computed strictly on train data / point-in-time eligible symbols at timestamp `t` (never across the whole dataset).
3. Rows are purged using **`label_available_ms`** (exit/resolution time), *not* signal time.
4. **Honest data caveat (`[S]`):** current PostgreSQL tables lack historical `available_at` and revision history (`P1-C` C01), so existing `Nov 2025 – Nov 2026` data is **development-only** and cannot be retroactively certified as strict historical point-in-time availability.

---

## 3. Evidence-Driven Experiment Ladder (`E00`–`E07` Decision Tree)

```mermaid
flowchart TD
    START["Frozen doc 12 Preregistration + Power/MDE Check (TASK-STA-01)"] --> E00["E00: No-Trade, Take-All, EMA(12/26) Control"]
    E00 --> E01["E01: Single-Factor Causal Tests (Funding, Mom, Vol, Taker Imb)"]
    E01 --> E02["E02: Transparent Rules (Donchian, Regime Trend, CS Mom)"]
    E02 --> E03["E03: Regularized Logistic (Barrier Prob + Platt) & E04: Ridge (Expected net_R)"]
    E03 --> G1{"Dev Sanity + Residual Nonlinearity Question?"}
    G1 -- "No / Noise" --> STOP1["Record FAIL or INSUFFICIENT - Stop Batch"]
    G1 -- "Yes (Separate Trial Budget)" --> E05["E05: ONE Boosted Family (LightGBM First, Multiclass TP/SL/Timeout/Liq)"]
    E05 --> G2{"Beats E03/E04 After 1.5x-3x Cost Stress?"}
    G2 -- "No" --> STOP2["Keep Simpler Baseline or Abstain"]
    G2 -- "Yes" --> E06["E06: Bounded Cohort / Capital-Time Ranker (LGBMRanker vs Simpler Rank)"]
    E05 --> G3{"Post-Cutoff Dec 2026+ Data & Specific Residual Gap?"}
    G3 -- "Yes (8 GB VRAM Cap)" --> E07["E07: Optional Ablations (Kronos-small, Chronos-Bolt-small, FinBERT, HAR-RV/HMM)"]
    G3 -- "No" --> DONE["Freeze Survivor -> Shadow Journal -> Isolated Paper"]
    E06 --> DONE
    E07 --> DONE
```

**Why this ladder exists:** A failed or `INSUFFICIENT` result at `E00`–`E04` does **not** automatically unlock `E05` or `E07`. Complexity must earn its trial budget on matched risk, capital, fees, funding, and slippage.

---

## 4. AI / LLM External Intelligence & Safety Boundary

```mermaid
flowchart LR
    SRC["Binance Public Announcements (Listings, Delistings, Maintenance, Funding-Interval Shifts)"] --> RAW["Raw Text Archive (published_ms, first_observed_ms, available_ms)"]
    RAW --> QUOT["Quoted Untrusted Data Sandbox (Zero Shell / Tool / Config Authority)"]
    QUOT --> NLP["Local FinBERT / Deterministic Event Parser (RTX 4060 / CPU, Offline)"]
    NLP --> FEAT["Versioned Advisory Event Feature (Schema + Hash Checked)"]
    FEAT -.->|"Never Direct Orders"| MOD["Advisory Model Layer (No API Keys, trusted=True Artifact Load)"]
    MOD --> RSK["Deterministic RiskEngine (Hard Caps, One-Way CAPITAL_PRESERVATION)"]
    RSK --> EX["PaperExchange / Phase 6 Execution (Separate Isolated Keys)"]
```

**Non-negotiable rule (`ADR-13`, `TASK-REF-07`):** AI/LLM components hold **zero exchange API keys**, **zero config-edit rights**, and **zero order authority**. Unverified text (even official notices) is isolated as quoted data to prevent indirect prompt injection (borrowed from `@RuuOnChain` and `qlib v0.9.8` `trusted=True` hardening).

---

## 5. Five Logical Modeling Brains (Reconciled With `DESIGN.md §4`)

Rather than one monolithic "AI predictor", DaevAI separates five swappable responsibilities:

| Brain | Question Answered | Lean First Choice | Conditional Upgrade |
| --- | --- | --- | --- |
| **1. Regime / Context** | What vol/trend/funding regime is active right now? | Causal vol-percentile + ADX + funding-interval flag (`EWMA` / `HAR-RV`) | Forward-only causal HMM (label-ordered on train; never Viterbi smoothing) |
| **2. Opportunity Ranking** | Among 400+ active symbols at timestamp `t`, which deserve scarce slots? | Cross-sectional vol-adjusted momentum & liquidity filter (`E02`) | `E06` `LGBMRanker` (LambdaRank grouped by `t`) or bootstrapped capital-time score |
| **3. Direction / Outcome** | What are `P(TP)`, `P(SL)`, `P(timeout)`, `P(liq)` and `E[net_R]`? | `E03` Logistic (Platt) + `E04` Ridge (`Huber` fallback on fat tails) | `E05` LightGBM multiclass / competing-risks + net-return head |
| **4. Risk & Volatility** | How wide should stops/sizing be, and what is tail correlation? | `EWMA` vol, **Ledoit–Wolf shrinkage covariance**, historical quantile ES | `HAR-RV` / discrete-time survival duration head |
| **5. Learning / Meta** | Is a live/paper model decaying or broken? | Append-only DuckDB journal + weekly realized IC + one-way `CAPITAL_PRESERVATION` | Offline Phase 8 champion-challenger retraining (RAM-pinned swap, FreqAI pattern) |

---

## 6. ML & AI Architecture Decision Log (`ML-ADR-01` – `ML-ADR-14`)

| ID | Decision Area | Chosen Approach | Rejected Alternatives & Why | Trade-Offs / Status |
| --- | --- | --- | --- | --- |
| `ML-ADR-01` | **Feature Engine Split** | **Freeze `P1-C`** as the thin exact-oracle live/audit contract; build **vectorized Polars/NumPy `features/vectorized.py`** (`TASK-ML-02`) with `< 1e-10` parity tests | Continuing `R03-G+` synthetic attestation churn; running pure-Python `P1-C` over large history (**4.4–8.6 hr** projected for 500×1 yr `1m` before DB I/O!) | < 3 s for 519×1 yr `4h` research while keeping exact online contract; must fix 3 trivial `features/` bugs (`TASK-ML-01`). **Planned (Wave 2)** |
| `ML-ADR-02` | **Feature Normalization & Scope** | **Scale-free point-in-time ratios** (`(C-L)/(U-L)`, `ATR%`, z-scores across eligible symbols *at `t`*), candle + settled funding + OI delta (once qualified) | Raw quote-price `ATR`/`Donchian` (`$90k` BTC vs `$0.002` alt); full-dataset z-scores (look-ahead); FreqAI `10k+` unpruned expansion (overfits & strains 15 GB RAM); unverified SMC hype without backtest | Stationary cross-asset inputs; slower feature expansion keeps `doc 12` trial budgets honest. **Planned** |
| `ML-ADR-03` | **Label Formulation** | **Multi-outcome barrier** (`TP`, `SL`, `timeout`, `liq`, `ambiguous`) + **separate realized `net_R`** + `signed_risk = d*(E-stop)` gap guard + optional 1m ambiguity verifier (`TASK-REF-03`) | Binary-only `label=0` merging `timeout` with `-1R` `SL` (`Mimir` trap: *`TIMEOUT=0` is not expected return, `AUC>=0.53` is not profit*); `abs(E-stop)` hiding gap-past-stop fills | Preserves true payoff asymmetry & censoring; slightly more complex training heads. **Planned (`TASK-ML-03`)** |
| `ML-ADR-04` | **Dependence & Weighting** | **Average sample uniqueness weights** across overlapping holds + **`N_eff`** correcting temporal autocorr & cross-asset BTC-beta | Treating 519 symbols × 48-bar holds as i.i.d. (inflates significance 10×–50× and overfits macro swings) | Realistic variance & tighter tree regularization; reduces apparent sample size sharply (`4h` has only ~45 non-overlapping 8-day epochs/yr!). **Planned (`TASK-STA-02`, `TASK-ML-03`)** |
| `ML-ADR-05` | **Validation & Multiple Testing** | **Purged Walk-Forward + CPCV** + **Hansen's SPA / White's RC / RAS / PBO / FDR** + **Politis–White stationary block bootstrap on return matrices** (`< 1 s`) + refuse trade-level Sharpe (`Mimir`) | Random k-fold (catastrophic leakage); trade-level `sqrt(50)` fake Sharpe; `Mimir` 1,000-strategy sweep (selection bias); 6,000 full-engine serial replays (**~83 hr**) | Controls false discoveries in seconds on Ryzen 7840HS; targeted full-engine reruns kept for 50–100 stress scenarios. **Planned (`TASK-STA-02`, `TASK-REF-06`)** |
| `ML-ADR-06` | **Losses & Calibration** | Explicit losses (weighted log-loss, **CRPS / Huber / pinball** over MLE under fat tails), **`EMOS+` nonnegative weights** (prunes collinear members, `Gneiting 2005`), **Platt/sigmoid calibration** on disjoint fold | Leaving losses unspecified (`doc 08` gap); raw MLE/log-loss driving overdispersion under outliers; unconstrained negative blend weights; **isotonic regression at `N_eff < 2,000`**; tuning thresholds on test | Well-calibrated EV gating (`E[net_R] > 0` after stress); compare isotonic only if `N_eff >= 2,000`. **Planned (`TASK-ML-04`)** |
| `ML-ADR-07` | **Model Complexity Ladder** | **`E00`–`E04` first** (Logistic + Ridge) → conditional **single `E05` GBDT** (`LightGBM` first, *not* both LightGBM & XGBoost) → `E06` ranker | Jumping straight to LSTM/Transformers/LLMs/RL; training 5+ model zoos simultaneously before confirming baseline signal | Fastest way to prove/disprove edge cleanly on 15 GB RAM without burning trial budgets. **Active Policy `[D]`** |
| `ML-ADR-08` | **Statistical Risk / Vol Stack** | **`EWMA` + `HAR-RV` + Ledoit–Wolf shrinkage + historical quantile ES + ADF/KPSS + Hill tail-index** | Pairwise OU/cointegration across 519 symbols (`134,421` pairs!); `519×519` `DCC-GARCH` (`134,940` fragile correlations); forward-backward HMM/Viterbi (look-ahead); Kalman log-odds double-tuning | Stable under crypto fat tails (`nu <= 4` breaks kurtosis PSR/DSR; `nu <= 2` breaks OLS/Sharpe!). **Planned (`TASK-STA-03`)** |
| `ML-ADR-09` | **Capital-Time Ranking** | Secondary diagnostic (`P1-B`) + conditional **`E06`** challenger using **Fieller-safe duration floor + bootstrapped ratio** | Hard-coded `50/30/15/5` composite scores; copying Polymarket binary payoff formulas to perps (`@RetroValix`); unguarded `EV / tiny_tau` blowing up leverage/turnover | Prevents degenerate micro-hold chasing; compares strictly against matched risk & portfolio return. **Conditional (`E06`)** |
| `ML-ADR-10` | **Foundation Models & GPU Triage** | Restrict **RTX 4060 8 GB** to late **`E07`** (`Kronos-mini/small/base`, `Chronos-Bolt-small`, local `FinBERT`, optional `data.binance.vision` IV ref) on **post-cutoff data (`Dec 2026+`)** only | **`Kronos-large` (499.2M)** full FT (exceeds 8 GB VRAM); `TabFM` (multi-GPU bugs, `2026-06-30` cutoff); testing pretrained models on `Nov 2025 – Nov 2026` (**severe pretraining leakage!**) | Zero fake backtest alpha from memorized history; stays comfortably ≤ 7 GB VRAM. **Deferred (`TASK-ML-07`)** |
| `ML-ADR-11` | **Artifact Serialization** | **LightGBM text/JSON, XGBoost UBJSON, ONNX, `safetensors`** + SHA-256 manifest + `trusted=True` loader (`qlib v0.9.8`) | Raw **`pickle` / `joblib`** served artifacts (arbitrary code execution risk on tampered/external files) | Safe, inspectable, cross-version portable model artifacts. **Mandatory Policy (`TASK-REF-07`)** |
| `ML-ADR-12` | **Safety & Risk Coupling** | Advisory predictions, **abstain on missing features or `E[net_R] <= 0`**, **one-way `CAPITAL_PRESERVATION`** risk halving (`Mimir`), `live_admitted = False` | Autonomous LLM "hedge fund" desks (`@eng_khairallah1`, `@0xZayaaa`, `@nonepcbl`); auto-increasing risk on winning streaks; mixing deterministic surrogates with AI labels (`Mimir` Laya) | Eliminates runaway loss loops & ambiguous provenance. **Mandatory Policy (`TASK-REF-02/04`)** |
| `ML-ADR-13` | **Memory, Retraining & MLOps** | **Append-only DuckDB journal** (`taken = False` skipped setups + Laplace smoothing, `@RuuOnChain`) + **RAFT-style residual-bias check** (`arXiv:1910.05101`, re-check interval coverage!) + **Phase 8 offline champion-challenger** (RAM-pinned swap) | Feast/MLflow daemons; live online gradient updates / unverified background PPO (`Mimir`); mean-only bias updates without variance re-check; rewriting history or backfilling missed shadow intervals | `< 100 ms` local counterfactual queries, full post-mortems, deterministic rollback. **Planned (`TASK-REF-05`)** |
| `ML-ADR-14` | **External Intel & Opsec** | **Official Binance announcements first** (`TASK-ML-06`), free/local `FinBERT` optional, quoted-data isolation + **deterministic post-checks** (`Saguillo et al.`: 3.5% raw LLM precision!), **zero untrusted bot repos** | Paid Grok/LLM APIs, X/Reddit/CryptoPanic scraping (bot spam, rate limits, entity collisions), trusting unverified LLM logical outputs, third-party Solana/wallet skills (`@Principia_X`) | High signal-to-noise (delistings/migrations/funding-interval shifts) with zero credential/injection exposure. **Planned (`TASK-ML-06`, `TASK-REF-07`)** |

---

## 7. Hardware-to-Model Fit Matrix

| Component / Model | AWS `t4g.small` (1.8 GiB) | Local CPU (Ryzen 7840HS, 15.19 GB) | Local GPU (RTX 4060, 8,188 MiB) | Pretraining Cutoff Risk | Verdict |
| --- | --- | --- | --- | --- | --- |
| `E00`–`E02` Rules & Screening | **NO** | `< 1 s` (Polars/NumPy) | N/A | None | **Build Wave 2–3** |
| `E03` Logistic / `E04` Ridge | **NO** | Seconds (scikit-learn) | N/A | None | **Build Wave 3** |
| `E05` LightGBM / XGBoost + `E06` Ranker | **NO** | Minutes (`< 6 GB` RAM target) | Optional (CPU already fast) | None | **Conditional Wave 4** |
| `EWMA` / `HAR-RV` / Ledoit–Wolf / ES | **NO** | `< 5 s` (519×1 yr `4h`) | N/A | None | **Build Wave 3** |
| `Kronos-mini` (4.1M) / `small` (24.7M) / `base` (102.3M) | **NO** | Slow | **Fits** (zero-shot / LoRA) | **HIGH** pre-2026 | **Late `E07` post-cutoff** |
| `Kronos-large` (499.2M) full FT | **NO** | **NO** | **EXCEEDS 8 GB VRAM** | **HIGH** | **Skip** |
| `Chronos-Bolt-small` / `TimesFM 2.5` (small) | **NO** | Slow | **Fits** (tight for larger) | **HIGH** | **Late `E07` post-cutoff** |
| Local `FinBERT` (Binance notices) | **NO** | OK (small batches) | **Fits easily** | Low on new notices | **Optional `E07`** |
| `TabPFN` / `TabFM` | **NO** | Tiny samples only | Multi-GPU bug (`TabFM`) | **HIGH** | **Skip / sanity only** |
| `FinRL-X` / Live PPO RL | **NO** | Offline research only | Small envs only | None (overfits fast) | **Defer post-v1** |
| Paid LLMs / Grok / Cloud FT | Excluded | Excluded | Excluded | High | **Do NOT build** |

---

## 8. Training Loss, Calibration & Abstention Reference

| Head / Task | Training Loss | Calibration / Post-Proc | Output Artifact | Mandatory Abstain Condition |
| --- | --- | --- | --- | --- |
| Binary `P(TP before SL)` (`E03`) | Uniqueness-weighted log-loss (L2 reg) | Platt / sigmoid on disjoint calib fold | JSON/ONNX coefficients | Missing required feature, `E[net_R] <= 0`, stale model |
| Expected net return `E[net_R]` (`E04`) | Weighted Ridge MSE (or **Huber** if `nu <= 4`) | Residual spread / bootstrap CI | JSON/ONNX | Missing feature, CI straddles `<= 0` at stress cost |
| Multiclass `{TP, SL, timeout, liq}` (`E05`) | Weighted cross-entropy (or discrete-time hazard) | Per-class temperature / Platt scaling | LightGBM text / ONNX | Uncalibrated fold, `max_class_prob` degenerate, missing input |
| Downside MAE quantile (`E05` aux) | Pinball loss (e.g., `q = 0.05 / 0.10`) | Conformal / empirical coverage check | LightGBM text / ONNX | Insufficient tail samples |
| Cross-sectional rank (`E06`) | LambdaRank / pairwise loss grouped by `t` | Fieller-safe min duration floor + EV gate | LightGBM text / ONNX | Cohort incomplete or all candidates `E[net_R] <= 0` |
| Event sentiment (`E07` `FinBERT`) | Pretrained / fine-tuned CE on post-cutoff notices | Threshold tuned on dev only | `safetensors` + SHA-256 | Parse error, prompt-injection flag, stale notice |

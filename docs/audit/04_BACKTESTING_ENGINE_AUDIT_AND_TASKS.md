# 04 — Backtesting Engine Audit & Tasks (`TASK-BKT-*`)

Detailed audit of `backtest/` (`models.py`, `engine.py`, `funding.py`, `mark.py`, `data.py`, `metrics.py`, `diagnostics.py`, `universe.py`) and `tools/` (`run_backtest.py`, `backtest_intake.py`, `backtest_report.py`).

---

## 1. Strengths Worth Preserving
- Strictly closed-bar, next-bar-open execution (no same-bar fill look-ahead) `[S]`.
- Pessimistic intrabar ordering (stop/liquidation before target; limit target fills at limit price with trade-through required, no gap price improvement) `[S]`.
- Opening-batch slot & margin reservation (`DAI-19` fix — eliminated the fake `+505.7%` bug!) `[S]`.
- Causal opening sizing in mark mode (`P1-A` D4) + sensitivity checks (`price_only`, `cost_only`, `joint`) + windfall liquidation research block `[S]`.
- Exact funding provenance (`EXACT_SETTLEMENT`, `SNAPSHOT_DERIVED`, `ASSUMED`; `SETTLEMENT_MARK`, `ESTIMATED_BAR_CLOSE`) and strict-mode fail-closed coverage `[S]`.
- Opt-in `P1-B` per-trade diagnostics (MFE/MAE bounds, initial risk vs realized gross/fees/funding, capital-time units, exact equity reconciliation) `[S]`.

---

## 2. Specific Bugs, Edge Cases & Baseline Paradoxes

### 2.1 Code Bugs & Edge Cases (`[S]`)
1. **`backtest/models.py:60-66`** — `BacktestConfig.__post_init__` only validates `isfinite(...)`, `0 <= maintenance_margin < 1/leverage`, `0 <= slippage < 1`, non-negative fees, and positive `funding_interval_ms` when `liquidation_source == "mark"`. Trade mode silently accepts negative fees, `slippage >= 1`, `NaN`, or `maintenance_margin >= 1/leverage`.
2. **`backtest/metrics.py:16,51`** — `sharpe_ratio()` uses population std `pstdev` (`ddof=0`) instead of sample std `stdev` (`ddof=1`), slightly inflating Sharpe for small samples (~1.7% at `n=30`).
3. **`backtest/metrics.py:36-52`** — `daily_equity()` only includes UTC days present in the equity curve; gap days disappear instead of carrying flat 0% returns while still annualizing with $\sqrt{365}$.
4. **`backtest/metrics.py:152`** — `in_market` uses `(entry_time_ms, exit_time_ms)`. For immediate opening liquidations in mark mode, `exit_time_ms` is `bar_end` instead of `exit_boundary_ms == entry_time_ms`, inflating time-in-market.
5. **`backtest/engine.py:567,580`** — In trade mode, a gap-open exit across missed settlements during a data gap passes `bar.close` (future price relative to the open exit!) as the fallback price when `settlement.mark_price is None`.
6. **`backtest/engine.py:541`** — `liq_price` is static from entry (never adjusted for entry fee, cumulative funding, or tiered `(MMR, cum)` brackets).
7. **`backtest/engine.py` hybrid isolated/pooled-equity anomaly (`[D]` `P1-A` Spec L152–171)** — Sizing pools portfolio equity (including other isolated positions' unrealized adverse gaps), yet caps each position's liquidation loss independently at its own `-margin`. Real Binance isolated margin does not shrink wallet balance due to another isolated position's unrealized PnL.
8. **`backtest/funding.py:90`** — `settled_rates()` assumes an 8h interval whenever a gap exceeds 8h (fragile for `4h`/`1h` coins after collector outages).
9. **`backtest/engine.py` sizing vs paper rounding** — `size_position()` output is **not** rounded down to `lot_size` or entry/stop to `tick_size` in backtest (whereas paper does round).
10. **Warmup 27 vs 28 mystery solved (`[S]`):** `EmaCrossStrategy.warmup_bars` is `27`, while `tools/run_backtest.py:258` computes `int(getattr(strategy, "warmup_bars", 0)) + 1` = `28`. (Explains `RUNBOOK.md` L482 vs `BACKTESTING.md` L160!)
11. **`backtest/engine.py` EMA seed drift:** `EmaCrossStrategy` seeds EMA from the first close with only 27–28 bars warmup — `(1 - 2/27)^{27} ≈ 12.5%` weight still depends on the seed bar! Restarted live incremental runs drift from long-history batch runs unless warmup is extended (e.g., 100–120 bars, already used by `paper-warmup`) or matched explicitly.

### 2.2 Mathematical & Baseline Paradoxes in `docs/BACKTESTING.md` (`[D]`)
- **15-symbol 4h zero-cost paradox:** `-1.4%` net return (`-140` on 10k), `PF = 1.00`, **`Sharpe = +0.25`**, yet **`avg R = +0.018`** over 740 trades (naive sum `≈ +13.3 R`). Likely driven by volatility drag ($g \approx \mu - \sigma^2/2$ at 48.7% max DD), dynamic equity weighting, **AND** the zero-cost CLI example in `BACKTESTING.md` L250–251 omits `--assumed-funding 0` (verify whether funding was still charged!).
- **Long/short sign flip between 15-sym and 519-sym:** 15-sym 4h zero-cost: longs `-3,929`, shorts `+3,789`; 519-sym 4h default-cost: longs `+1,496`, shorts `-1,585`. Unexplained (likely altcoin skew/funding/8-day window difference Nov 14→22) — investigate via `P1-B` attribution.
- **Naive "40% break-even / chance" statement:** $2 / (2+3) = 40\%$ holds only for zero-cost, zero-drift continuous Brownian motion with no expiry. It ignores **11.2% expired trades** (142 / 1,269), discrete OHLC stop-first tie-breaking, costs (`+0.05 R` moves break-even to ~42.0% on 4h majors, much higher on 1h), and fat tails.
- **Flat slippage distorts universe selection:** Flat `0.05%` slippage subsidizes wide-ATR% illiquid altcoins (whose real spread + impact is 5–20× larger!) and over-penalizes BTC/ETH majors.
- **Coverage-exclusion survivorship bias:** Excluding an entire symbol if **one** mark bar is missing disproportionately drops volatile/halted/delisted assets during crashes — biasing tail risk downward.

---

## 3. Recommended Realistic Cost Model

Replace flat `slippage = 0.0005` in research screening with a configurable volatility- and liquidity-scaled impact model (with explicit guards for `trailing_dollar_vol == 0` and minimum tick half-spread):

$$\text{adverse\_frac} = \max\!\left(\frac{\text{tick\_size}}{2 \cdot P},\; h_{\text{sym}}\right) + k \cdot \sigma_{\text{bar}} \cdot \sqrt{\frac{\text{order\_notional}}{\max(\text{trailing\_quote\_vol},\; \epsilon)}} + \text{latency\_penalty}$$

- Where $h_{\text{sym}}$ = empirical half-spread proxy (calibrated from `bookTicker` once collected under `TASK-PPR-07`, otherwise liquidity-bucket fallback), $\sigma_{\text{bar}}$ = trailing causal ATR% or realized vol, $k$ = impact constant, and **stress multipliers test `1×`, `1.5×`, `2×`, `3×`, and cascade `10×`** (not just `1.5×`!).
- Never double-count slippage (keep it embedded in fill prices `E, X`, matching `P1-B` attribution bridge).

---

## 4. Task Breakdown (`TASK-BKT-*`)

### `TASK-BKT-01` — Move `BacktestConfig` Parameter Validation Out of `mark`-Only Gate
- **Severity:** `P1-High` | **Machine:** `LOCAL-CPU` | **Effort:** `S` (1 h) | **Evidence:** `[S]`
- **Location:** `backtest/models.py:60-66`.
- **Action:** Validate finite equity/leverage, `0 <= maintenance_margin < 1/leverage`, `0 <= slippage < 1`, non-negative finite fees, and positive integer `funding_interval_ms` in **both** `trade` and `mark` modes.
- **Acceptance Criteria:** Negative fees, `NaN`, `slippage=1.0`, or `mmr >= 1/leverage` raise `ValueError` in trade mode too.

### `TASK-BKT-02` — Upgrade `backtest/metrics.py` (Sample Sharpe, Gap-Safe Calendar, Risk-Adjusted Suite)
- **Severity:** `P1-High` | **Machine:** `LOCAL-CPU` | **Effort:** `S–M` (1 d) | **Evidence:** `[S]`
- **Location:** `backtest/metrics.py:16,36-52,152`.
- **Action:**
  1. Switch `pstdev` → `stdev` (`ddof=1`); fill missing UTC calendar days in `daily_equity()` with prior day's equity (0% return) before $\sqrt{365}$ annualization.
  2. Fix `in_market` to use `exit_boundary_ms` when present (avoiding full-bar credit on immediate open liquidation).
  3. Add: **CAGR**, **Sortino**, **Calmar**, **Ulcer Index**, **max drawdown duration (days)**, **skewness & excess kurtosis**, **expectancy in R (mean, median, SE)**, **risk-weighted R (`Σ net / Σ R0`)**, **PSR / DSR** (with sample skew/kurtosis), **top-10-trade & best-day PnL concentration share**, **two-sided turnover**, and **BTC beta / correlation**.
  4. Guard zero-denominator / flat-equity edge cases cleanly (`None`, never `0.0` or misleading `inf` in JSON).
- **Acceptance Criteria:** Unit tests verify `ddof=1`, gap-day carry, zero-trade `None` outputs, exact PSR/DSR values against reference formula, and strict RFC 8259 JSON serialization.

### `TASK-BKT-03` — Fix Trade-Mode Gap-Open Funding Price Fallback (`bar.close` → `bar.open`)
- **Severity:** `P2-Med` | **Machine:** `LOCAL-CPU` | **Effort:** `S` (1 h) | **Evidence:** `[S]`
- **Location:** `backtest/engine.py:567,580`.
- **Action:** When a gap-open exit triggers and a missed settlement lacks `settlement.mark_price`, use `bar.open` (available at exit) instead of `bar.close` (future post-exit price). Also note exact `ESTIMATED_BAR_OPEN` vs `ESTIMATED_BAR_CLOSE` provenance.
- **Acceptance Criteria:** Test with missing settlement mark during gap-open exit confirms `bar.open` is used and `bar.close` cannot affect exit PnL.

### `TASK-BKT-04` — Add Volatility- & Liquidity-Scaled Slippage Model + Cascade Cost Stress
- **Severity:** `P1-High` | **Machine:** `LOCAL-CPU` | **Effort:** `M` (1–2 d) | **Evidence:** `[S]`, `[D]`
- **Location:** `backtest/models.py`, `backtest/engine.py`, `tools/run_backtest.py`.
- **Action:** Introduce a pluggable `CostModel` protocol keeping `FixedSlippageCost` for backward compatibility and adding `ImpactSlippageCost` (equation in §3 above) using strictly causal trailing `volume * close` and `atr_pct`. Add CLI `--cost-multiplier` to run `1× / 1.5× / 2× / 3× / 10×` stress reports cleanly.
- **Acceptance Criteria:** Deterministic tests confirm zero look-ahead (trailing bars only), `liquidity=0` guard, higher slippage on illiquid alts than BTC, and exact PnL attribution bridge reconciliation.

### `TASK-BKT-05` — Add Optional Tiered `(MMR, cum)`, Dynamic Funding-Adjusted `liq_price` & Surplus Forfeiture
- **Severity:** `P1-High` | **Machine:** `LOCAL-CPU` | **Effort:** `M` (1–2 d) | **Depends on:** `TASK-BIN-01`, `TASK-BIN-03`, `TASK-BIN-04`
- **Location:** `backtest/engine.py:541,682-700`, `backtest/models.py`.
- **Action:** Add opt-in Binance-fidelity liquidation mode:
  1. Per-symbol `liquidation_fee` (default `0.0125`).
  2. Tiered `(MMR, cum)` lookup by notional bracket.
  3. Recalculate `liq_price` when funding debits/credits isolated margin (`WB`).
  4. Forfeit surplus above bankruptcy price (`forfeit_liquidation_surplus=True`) instead of booking windfall profits.
  5. Optional isolated-wallet equity sizing mode (so unrelated isolated position unrealized losses don't artificially shrink free wallet balance).
- **Acceptance Criteria:** Matches hand-calculated Binance FAQ `b3c689c1f50a44cabb3a84e663b81d93` examples to `< 1e-8`; archived v3 compatibility mode unchanged.

### `TASK-BKT-06` — Add Optional `tick_size` / `lot_size` Rounding & Configurable Strategy Registry
- **Severity:** `P2-Med` | **Machine:** `LOCAL-CPU` | **Effort:** `S–M` (1 d) | **Evidence:** `[S]`
- **Location:** `backtest/engine.py`, `tools/run_backtest.py`.
- **Action:** Allow `Backtester` to accept symbol contract specs (`tick_size`, `lot_size`, `min_notional`, `max_leverage`) for exact paper-parity sizing; generalize `tools/run_backtest.py` beyond hardcoded `EmaCrossStrategy` via a small explicit strategy registry (`ema_cross`, later `donchian`, `regime_trend`, `cs_momentum`).
- **Acceptance Criteria:** Paper-parity fixture produces identical rounded quantities and fill prices between `Backtester` and `PaperExchange`.

### `TASK-BKT-07` — Add Coverage-Relaxation Sensitivity Report & Reconcile `BACKTESTING.md` Paradoxes
- **Severity:** `P2-Med` | **Machine:** `LOCAL-CPU` | **Effort:** `S` (0.5 d) | **Depends on:** `TASK-BIN-05`
- **Action:**
  1. Quantify how many symbols (and what return/volatility profile!) get dropped by strict single-missing-bar exclusion vs a relaxed gap-tolerant sensitivity run (never mixing into confirmatory runs, strictly measuring survivorship/outage bias!).
  2. Re-run the 15-symbol 4h zero-cost baseline explicitly passing `--assumed-funding 0` and verify/document the `-1.4%` vs `+0.018 R` vs `+0.25 Sharpe` reconciliation and 15-sym vs 519-sym long/short flip using `P1-B` attribution.
- **Acceptance Criteria:** Sensitivity table and baseline reconciliation added to `docs/BACKTESTING.md`; naive "40% break-even" wording replaced with exact cost- and expiry-adjusted break-even formula.

### `TASK-BKT-08` — Build Fast Vectorized Screening Engine Over Local Parquet (Polars / NumPy)
- **Severity:** `P1-High` | **Machine:** `LOCAL-CPU` | **Effort:** `L` (3–5 d) | **Depends on:** `TASK-CMP-03`
- **Root Cause:** Pure-Python event-loop replay is 8–10× slower than vectorized screening *even after* removing Postgres I/O, making parameter grids, multi-horizon (`15m`/`1h`/`4h`) checks, and placebo runs impractical.
- **Action:** Create a lightweight vectorized screening module (`research/screen.py` or `analytics/screen.py`) consuming local Parquet via Polars/NumPy (strictly closed-bar, causal shifting, next-open fills, fees + funding + impact slippage) for fast `E00`–`E02` hypothesis screening & placebo/power simulations. **Every surviving candidate MUST then pass final confirmation inside the exact `backtest/engine.py` event loop.**
- **Acceptance Criteria:** 519 symbols × 1 yr `4h` executes in **< 1 second** (vs 41–62 s in Postgres+Python) and matches `Backtester` trade signals/equity within documented tolerance on a deterministic fixture.

### `TASK-BKT-09` — Extend Warmup Default & Support Multi-Account / Delisted Forced-Settlement Exits
- **Severity:** `P2-Med` | **Machine:** `LOCAL-CPU` | **Effort:** `S` (0.5 d) | **Evidence:** `[S]`, `[D]`
- **Action:**
  1. Increase `EmaCrossStrategy` default warmup or recommend `--warmup-bars 120` (matching paper's 120-bar lookback so `(1-2/27)^{120} < 0.0001` seed decay instead of 12.5%!).
  2. Add explicit `DELISTED` exit reason (distinct from artificial `END` truncation) when a symbol reaches its known `delivery_date_ms`, so delisted contracts can be replayed honestly instead of excluded.
- **Acceptance Criteria:** Test confirms delisted symbol closes with `DELISTED` at its final tradable bar and is included without `END` distortion; EMA warmup convergence verified `< 1e-4`.

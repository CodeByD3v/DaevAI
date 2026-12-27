# 08 — Risk, Portfolio, Execution Safety & Security Tasks (`TASK-RSK-*`)

Audit of `portfolio/ledger.py`, `risk/engine.py`, `execution/` (`base.py`, `events.py`), `strategy/validate.py`, and Phase 5 / Phase 6 safety readiness.

---

## 1. Critical Worked Bug: `portfolio/ledger.py` Partial-Close Liquidation Cap (`[S]`)

**Locations:** `portfolio/ledger.py:188-197` (`liquidate()`) and `portfolio/ledger.py:215` (`_book_exit()`).

```python
# In liquidate():
net = pos.realized_gross + gross - (pos.fees_paid + fee) - pos.funding_paid
if net < -pos.margin:
    gross += -pos.margin - net   # compares CUMULATIVE realized_gross against SHRUNK pos.margin!
```

**Concrete numerical failure:**
1. Open LONG with **`margin = 100`**, `qty = 2`.
2. Partially close half (`qty = 1`) at a loss: `realized_gross = -50`. `_book_exit()` shrinks `pos.margin` proportionally to **`50`**, while leaving `pos.realized_gross = -50`.
3. Remaining half (`qty = 1`, `margin = 50`) gets liquidated with `gross = -40`, `fees_paid + fee = 3`, `funding_paid = 2` (total remaining loss `-45`, cumulative `-95` vs original margin `100`).
4. **Bug:** `liquidate()` computes `net = -50 + (-40) - 3 - 2 = -95 < -pos.margin (-50)`. It clamps `gross` upward by `+45` → **`gross = +5`**, effectively **losing \$0 of the remaining \$50 margin and refunding the \$5 in fees + funding!**

*(Root fix: track `initial_margin` / `closed_margin` separately, OR prorate cumulative realized PnL/fees/funding to the remaining leg only when capping isolated loss at remaining margin.)*

---

## 2. Current Risk Engine Gaps (`risk/engine.py`, Phase 5 Unbuilt)

`risk/engine.py` is currently a clean Phase 4 MVP: fixed-fractional position sizing (`size_position`), `max_positions` check (incl. `pending_entries`), and min-notional check. **Before any real capital (Phase 6) or serious multi-strategy paper run:**
- **No daily-loss limit or peak-to-trough drawdown circuit breaker** (nor persisted lockout surviving restarts!).
- **No correlated-exposure / BTC-beta cap** — 10 concurrent long altcoins at `1%` risk each is **not** 10 independent `1%` bets; during a BTC cascade it is **one leveraged ~10%+ correlated beta bet** (even worse with gaps + 1.25%–2.00% liquidation fees!).
- **No gross / net notional cap** or **aggregate open stop-risk cap**.
- **No pending-entry reservation for margin, notional, or stop-risk** (`pending_entries` counts *slots only*).
- **Risk-unit mismatch in config docs:** `PAPER_RISK_PER_TRADE = 0.01` (fraction) vs reserved `MAX_RISK_PER_TRADE_PCT = 1.0` (percentage points, `PAPER_TRADING.md` L20–25) — **100× footgun** if someone pastes `1.0` into the fraction field (Wait: `RiskLimits` accepts up to `0.5`, which is 50% equity per trade — dangerously high default cap!).
- **Hardcoded `max_leverage = 20`** (`market/symbols.py`), zero leverage-bracket notional caps, zero `MAX_MARKET_QTY` enforcement, zero live `exchangeInfo` filter checks.
- **No execution-layer kill switch tested under degraded DB/WS** (`Phase 6` prerequisite).
- **No isolated-margin `WB` separation** (see `TASK-BKT-05` hybrid equity note).

---

## 3. Task Breakdown (`TASK-RSK-*`)

### `TASK-RSK-01` — Fix `portfolio/ledger.py` Partial-Close Liquidation Loss Cap Bug
- **Severity:** `P1-High` | **Machine:** `LOCAL-CPU` | **Effort:** `S` (0.5 d) | **Evidence:** `[S]`
- **Location:** `portfolio/ledger.py:188-215`.
- **Fix Design:** Track `remaining_leg` economics cleanly or compare cumulative `net` against **`initial_margin`** (`pos.margin + closed_margin`, properly accounting for previously closed legs' realized PnL/fees/funding — while ensuring the remaining leg alone cannot lose more than its remaining `pos.margin`). Reconcile exact `Decimal` balance invariant (`initial_balance + sum(closed.net_pnl) == balance`).
- **Acceptance Criteria:** Regression test reproduces the exact worked example (`margin=100`, partial close `-50`, liq remaining `-40`, fees `3`, funding `2`) and verifies remaining leg loses at most its remaining `50` margin (never credits fees/funding back!).

### `TASK-RSK-02` — Reserve Pending Margin, Notional & Aggregate Stop-Risk in `RiskEngine`
- **Severity:** `P1-High` | **Machine:** `LOCAL-CPU` | **Effort:** `S–M` (1 d) | **Depends on:** `TASK-PPR-01`
- **Location:** `risk/engine.py`, `paper/service.py`.
- **Action:** Extend `RiskEngine.assess()` to accept pending entry reservations (`pending_slots`, `pending_margin`, `pending_notional`, `pending_stop_risk`, `pending_directions`), enforce `risk_per_trade <= 0.05` (tighten runaway `0.5` sanity bound unless explicitly overridden), and normalize all risk-limit configs to one explicit unit convention (`_frac` vs `_pct`, eliminating the `0.01` vs `1.0` footgun!).
- **Acceptance Criteria:** Burst of 10 simultaneous intents respects slot, margin, notional, AND aggregate stop-risk limits atomically before any order is accepted.

### `TASK-RSK-03` — Implement Persisted Daily-Loss & Max-Drawdown Circuit Breaker (Phase 5 Core)
- **Severity:** `P1-High` | **Machine:** `LOCAL-CPU` | **Effort:** `M` (1–2 d) | **Depends on:** `TASK-PPR-03`, `TASK-RSK-02`
- **Action:** Build composable `CircuitBreakerCheck` tracking: (a) UTC daily realized + mark-to-market loss vs start-of-day equity, (b) peak-to-trough equity drawdown, and (c) consecutive-loss cooldown. **Persist lockout state** in the Option A ledger transaction so restarting the process cannot bypass a triggered lockout! Allow protective/reduce-only exits and manual flatten while locked.
- **Acceptance Criteria:** Tripping daily loss blocks new entries, survives restart, still triggers stops/liquidations/expiries, and resets only at UTC rollover (or explicit operator reset for max-DD lock).

### `TASK-RSK-04` — Add Gross/Net Notional, Aggregate Stop-Risk & Correlation/BTC-Beta Caps
- **Severity:** `P1-High` | **Machine:** `LOCAL-CPU` | **Effort:** `M` (2 d) | **Depends on:** `TASK-RSK-02`, `TASK-STA-03`
- **Action:** Implement composable `ExposureChecker` enforcing:
  1. `max_gross_notional_mult` & `max_net_directional_mult` (e.g., `abs(sum(signed_notional)) / equity`).
  2. `max_aggregate_stop_risk_pct` (e.g., `5%` total open stop risk, distinct from `10 × 1% = 10%`!).
  3. `max_same_direction_positions` and trailing **BTC-beta-adjusted / correlation-cluster cap** (using Ledoit–Wolf / causal rolling correlation; safe fallback to direction cap if correlation matrix stale/unavailable — never relax hard limits on model failure!).
  4. Optional `max_per_symbol_notional` & liquidity participation cap (`order_notional <= p% * trailing_1h_quote_vol`).
- **Acceptance Criteria:** Tests prove 10 correlated long alts are capped by net-directional / beta / stop-risk limits even when individual 1% checks pass; stale covariance falls back conservatively.

### `TASK-RSK-05` — Enforce Real Per-Symbol `exchangeInfo` & Leverage-Bracket Filters
- **Severity:** `P2-Med` | **Machine:** `LOCAL-CPU` | **Effort:** `M` (1 d) | **Depends on:** `TASK-BIN-01`, `TASK-BIN-03`, `TASK-INF-18`
- **Action:** Parse and enforce Binance's `PRICE_FILTER` (`tick_size`, `min/maxPrice`), `LOT_SIZE` (`step_size`, `min/maxQty`), `MARKET_LOT_SIZE` (`maxQty`), `MIN_NOTIONAL`, `PERCENT_PRICE`, and real per-symbol `max_leverage` from leverage brackets (replacing hardcoded `20`).
- **Acceptance Criteria:** Oversized market order splits or rejects cleanly before API call; symbol with 5× bracket max cannot open at 10×.

### `TASK-RSK-06` — Design & Test Independent Kill Switch + Phase 6 Security Checklist
- **Severity:** `P1-High` *(mandatory before Phase 6 live!)* | **Machine:** `LOCAL-CPU` + `AWS` | **Effort:** `M` (2 d) | **Depends on:** `TASK-PPR-03`, `TASK-RSK-03`
- **Action:**
  1. Keep execution Binance keys strictly isolated inside `execution/` (never in collector, AI, research, or dashboard processes), IP-whitelisted, futures-only, **withdrawals disabled**.
  2. Implement independent CLI kill switch (`tools/kill_switch.py`) that operates directly even if the main event bus, DB, or dashboard is degraded/dead: cancel all open orders → reduce-only market flatten → persist locked state → alert.
  3. Add manual order-approval gate ON by default for initial Phase 6 testnet → live transition (`ROADMAP.md` Gap 7).
  4. Test full degraded drill (DB down + WS dropped + kill switch invoked) and verify flat exchange state.
- **Acceptance Criteria:** Drill log proves kill switch flattens all positions & locks restarts under simulated DB failure; security checklist verifies separate keys, no `pickle`, no secrets in logs/manifests.

### `TASK-RSK-07` — Optional Trailing/Break-Even Stop & Volatility-Target Sizing Policies
- **Severity:** `P3-Low` | **Machine:** `LOCAL-CPU` | **Effort:** `S–M` (1 d) | **Depends on:** `TASK-BKT-08`, `TASK-RSK-04`
- **Action:** Implement as optional pluggable risk/exit policies tested **inside `doc 12` trial budgets** (never blindly enabled without matched OOS validation!): ATR trailing stop, volatility-targeted sizing, and portfolio drawdown-throttling scaler.
- **Acceptance Criteria:** Zero change to baseline defaults; clean A/B comparison on identical purged folds.

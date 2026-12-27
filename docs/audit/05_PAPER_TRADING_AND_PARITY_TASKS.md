# 05 — Paper Trading & Backtest Parity Tasks (`TASK-PPR-*`)

Audit of `paper/` (`exchange.py`, `service.py`, `resolver.py`, `store.py`), `storage/paper_store.py`, `tools/resolve_signals.py`, and `main.py` (`_build_paper_service`). Cross-references open findings `F01`, `F02`, `F03`, `F08`, `F09`, `F10`, `F11`, `F14`.

---

## 1. Current Paper-vs-Backtest Parity Matrix (`F10`)

| Dimension | `backtest/engine.py` (Mark Mode) | `paper/exchange.py` + `paper/service.py` | Divergence Impact |
| --- | --- | --- | --- |
| **Entry & Stop/Target Trigger Domain** | Trade OHLC | Live **Mark Price** (`!markPrice@arr`, ~3 s) | Wick divergence during volatility spikes |
| **Entry Fill Reference** | Next `bar.open` + slippage | First mark ≥ `submit + 300 ms` + slippage (~1–60 s later per `BACKTESTING.md`) | Slippage & candle-boundary drift |
| **Liquidation Fill Price** | Trade open / adverse trade extreme proxy | **Exact `liq` price** (`paper/exchange.py:418`, ignores gaps through `liq`!) | Optimistic paper loss on gaps |
| **Expiry Clock** | Close of Nth processed bar | `opened_at_ms + max_bars * bar_ms` on fresh mark ≤ 15 s old | Different holding durations & exit prices |
| **Sizing Reference Price** | Slipped `bar.open` | Signal `bar.close` (`paper/service.py`) | Slightly different qty on gapping opens |
| **Tick / Lot Rounding** | Unrounded floats | Rounded (`ROUND_HALF_UP` price, `ROUND_DOWN` qty) | Small-account drift & `below_minimum_size` rejects |
| **Partial Fills** | None | Optional `fill_chunk_notional` | Queue/avg-entry difference |
| **Funding Source** | `funding_settlements` (exact) | Consecutive in-memory `FundingRateEvent` snapshots at **current** mark/qty! | Missed on downtime/fast close; indicative-vs-settled risk (`TASK-BIN-02`) |
| **Liquidation Fee** | `0.005` (hardcoded default) | `0.005` (hardcoded default in `main.py:75`) | **2.5×–4× below Binance 1.25%–2.00%** |
| **Pending Orders on Restart** | N/A | In-memory only; dropped & marked `LOST` | Unreconciled real-world gap |

> Also note `DESIGN.md §9` specifies **fills on Last, margin/liq on Mark**, directly contradicting `PAPER_TRADING.md` (**fills on Mark**). Pick **one canonical policy** (recommended: **Mark for liquidation & trigger-matched stops, Last/BBO proxy for market fills**) and align both docs and engines.

---

## 2. Task Breakdown (`TASK-PPR-*`)

### `TASK-PPR-01` — Fix `paper/exchange.py` Pending-Entry Margin Reservation & Immediate-Liquidation Guard
- **Severity:** `P1-High` | **Machine:** `LOCAL-CPU` | **Effort:** `S` (0.5 d) | **Evidence:** `[S]`
- **Location:** `paper/exchange.py:385,471-497`.
- **Root Cause:** `_validate_entry()` checks `order.quantity * mark / order.leverage > self.ledger.free_margin(self._marks)` against **filled positions only**, ignoring margin reserved by pending entries AND ignoring `entry_fee`. A burst of simultaneous signals passes validation and cancels at fill time. Separately, fill-time validation checks `stop_loss` against `fill_price` but does **not** check whether `fill_price` already breached `liq_price` on high-leverage slippage.
- **Fix Design:** Track `pending_reserved_margin` (incl. estimated entry fee) across `_pending` non-reduce-only orders inside `_validate_entry()` and expose `pending_margin_used()` to `RiskEngine`; validate `liq_price` clearance on slipped entry when `stop_loss` is set.
- **Acceptance Criteria:** Test submitting 5 concurrent orders requiring 25% margin each accepts 3 (or 4 minus fees) and rejects the rest immediately at order submission with `insufficient_margin` rather than failing at fill.

### `TASK-PPR-02` — Wire Authoritative `/fapi/v1/fundingRate` Reconciliation & Bound `_funding_done` (`F02`, `F14`)
- **Severity:** `P1-High` | **Machine:** `LOCAL-CPU` | **Effort:** `M` (2 d) | **Depends on:** `TASK-BIN-02`, `TASK-PPR-03`
- **Location:** `paper/exchange.py:194-212` (and `_funding_done`).
- **Root Cause:** `on_funding()` relies on consecutive in-memory `FundingRateEvent` snapshots, using **current** live mark price and **current** open quantity, missing any settlement that occurs while the service is down or between polls if a position closes before the next poll. `_funding_done` is an unbounded in-memory set (`F14`) lost on restart.
- **Fix Design:**
  1. On startup (before opening new entries) and on a periodic settlement-reconciliation timer (e.g., +2 min after each UTC hour, accounting for Binance's ±15 s jitter), fetch authoritative `/fapi/v1/fundingRate` records for held/recently closed positions and reconcile against persisted fill timestamps & exact quantities.
  2. Persist applied `(account_id, symbol, settlement_ms)` keys in the ledger/DB journal and prune in-memory cache beyond a bounded rolling window (e.g., 7 days).
  3. Stop charging cash from unverified indicative snapshots once authoritative reconciliation is active (or label snapshot charges provisional and true-up idempotently on exact settlement arrival).
- **Acceptance Criteria:** Simulated 10 h downtime across 2 settlements charges exact funding exactly once upon restart with zero double-charging; closing a position 30 s after settlement still books that settlement; `_funding_done` memory stays bounded across 10,000 simulated settlements.

### `TASK-PPR-03` — Implement Atomic Cross-Store Persistence (`P2-A` Option A, `F01`)
- **Severity:** `P1-High` | **Machine:** `LOCAL-CPU` | **Effort:** `L` (3–4 d) | **Evidence:** `[S]`, `[D]` `03 §3`, `13 F01`
- **Location:** `storage/paper_store.py`, `paper/exchange.py`, `paper/service.py`.
- **Root Cause:** `paper_store.py` opens separate DB sessions for `signals`, `signal_outcomes`, and `paper_state`. `exchange.py` mutates in-memory ledger state and publishes events before committing to DB; the save lock is in-process only. A crash mid-close can persist the ledger balance change while losing the `signal_outcome` row (or vice versa), and two processes can clobber each other's state.
- **Fix Design:** Implement `docs/engineering/03` **Option A**: a single PostgreSQL transaction (unit of work) committing ledger state + fill/outcome + signal status atomically, with optimistic revision/version check (`WHERE version = :expected`) AND a Postgres advisory lock / writer lease per `account_id` so two processes cannot dual-write the same account.
- **Acceptance Criteria:** Fault-injection test killing/raising mid-transaction rolls back all three tables together; dual-writer test refuses the second writer cleanly; restart replays zero duplicate PnL.

### `TASK-PPR-04` — Account/Run Isolation, Strategy Keying & Fix `main.py` Wiring (`F03`)
- **Severity:** `P1-High` | **Machine:** `LOCAL-CPU` | **Effort:** `M` (2 d) | **Depends on:** `TASK-PPR-03`
- **Location:** `main.py:75-106`, `storage/paper_store.py`, `storage/models.py`.
- **Root Cause:**
  1. `main.py:104` passes **`warmup_reload=warmup_loader` but omits `warmup_loader`** — so every symbol starts cold until `on_symbols` triggers reload!
  2. `main.py:75` constructs `PaperConfig` with hardcoded default `taker_fee`, `maker_fee`, `slippage`, `maintenance_margin`, and `liquidation_fee` (ignores env/config and uses stale `0.005` liq fee).
  3. `paper_state` key (`ledger:<net>:<tf>`) does not include `account_id`, strategy name/version, or risk config — changing strategy parameters silently inherits the old ledger & positions!
  4. `signals` / `signal_outcomes` have no `account_id` / `run_id` column, so a second paper portfolio (e.g., challenger vs EMA control) would contaminate `ORDERED` / `LOST` recovery across accounts.
- **Fix Design:** Add additive `account_id` (and `strategy_version`, `run_id`) columns to `signals` / `signal_outcomes` / `paper_state` (with widened key > 32 chars if needed, keeping existing `ledger:mainnet:1h` mapped to `"default"`). Wire `warmup_loader` and all cost parameters from `core/config.py` in `main.py` (guarding restart if strategy signature mismatches saved ledger without explicit override).
- **Acceptance Criteria:** Two independent paper accounts (`ema_control`, `challenger_1`) share one collector process with zero state, signal, or `LOST`-marking cross-contamination; `main.py` boot warms indicators before live candles arrive.

### `TASK-PPR-05` — Fix Signal Resolver Pagination, Invalid-Intent Audit & Cost Disclosure (`F08`, `F09`)
- **Severity:** `P2-Med` | **Machine:** `LOCAL-CPU` | **Effort:** `S–M` (1 d) | **Evidence:** `[S]`, `[D]` `13 F08/F09`
- **Location:** `storage/paper_store.py:55-68`, `tools/resolve_signals.py:57,66`, `paper/resolver.py`, `paper/service.py:642-672`.
- **Root Cause:**
  1. `ordered_unresolved(limit=1000)` orders by `created_ms` only (no tie-breaker, no keyset cursor) — >1,000 rows breaks restart recovery.
  2. `resolve_signals.py` loads all unresolved signals across all accounts/networks, uses `require_contiguous=False`, loads full `[min(created_ms), now]` bars into RAM at once, and calls `upsert_outcome()` (overwrite risk if concurrent). Old permanently undecidable rows starve newer rows.
  3. `paper/service.py:642-672` drops non-storable/unsupported intents before DB insert, losing decision-denominator audit counts.
- **Fix Design:** Add keyset pagination `(created_ms, signal_id)`, per-account/network filter, `INSERT ... ON CONFLICT DO NOTHING` in `resolve_signals.py`, terminal `UNRESOLVABLE_GAP` / max-age cutoff after bounded attempts so old rows stop starving queue, per-symbol chunked bar loading, and sanitized JSON envelope insert for invalid intents (`F09`). Clearly label candle-resolved outcomes `cost_adjusted=false`.
- **Acceptance Criteria:** Test with 2,500 unresolved signals processes every single row across pages without starvation or tie loss; invalid intents (`NaN`, negative expiry) persist sanitized audit rows.

### `TASK-PPR-06` — Fix Paper Liquidation Fill Gap, Durable Pending Orders & Build Parity Harness (`F10`, `F11`)
- **Severity:** `P2-Med` | **Machine:** `LOCAL-CPU` | **Effort:** `M` (2–3 d) | **Depends on:** `TASK-PPR-03`, `TASK-BKT-06`
- **Location:** `paper/exchange.py:418`, `paper/service.py`, `tests/`.
- **Root Cause:** `paper/exchange.py:418` calls `self.ledger.liquidate(pos.symbol, liq, ts_ms)` at exact `liq` even if the mark gapped 5% past `liq`! Pending orders vanish on restart (`F11`). Zero automated recorded-stream replay harness verifies `Backtester` vs `PaperExchange` parity.
- **Fix Design:**
  1. Fill paper liquidations at **triggering mark price** (worse of `liq` and `price`, not optimistic exact `liq`), using per-symbol `liquidation_fee` (`TASK-BIN-01`).
  2. Persist pending orders in the Option A transaction (`F11`) so restart either reconciles them explicitly or marks them `CANCELED_ON_RESTART` (not silently dropped).
  3. Decide & document canonical expiry clock (`bar_close` vs `fill_time + max_bars*tf`) and align trigger domain.
  4. Build deterministic `tests/test_paper_backtest_parity.py` replaying the same recorded bar/mark sequence through both engines and printing exact diff decomposition (latency, rounding, expiry, trigger).
- **Acceptance Criteria:** Gap through `liq` fills at the worse mark price; restart test retains/explicitly cancels pending order; parity harness passes with every remaining difference quantified to `< 1 bps` or explained by declared timing policy.

### `TASK-PPR-07` — Add Lightweight `bookTicker` BBO Logging for Shortlisted Symbols (Optional)
- **Severity:** `P3-Low` | **Machine:** `AWS` (bounded!) | **Effort:** `S–M` (1 d) | **Depends on:** `TASK-INF-16` (`M01` fixed!)
- **Root Cause:** DaevAI dropped full order-book depth (rightly — too heavy for `t4g.small`!), leaving **zero empirical bid-ask spread data** to calibrate `TASK-BKT-04` slippage or distinguish paper fills from live execution costs.
- **Action:** *Only after `M01` is fixed and RAM headroom verified:* subscribe to `!bookTicker` or per-symbol `<sym>@bookTicker` sampled at e.g. **10–60 s** for top 20–30 liquid symbols (tiny bytes/day!) to record real `best_bid`, `best_ask`, `spread_bps`, `bid_qty`, `ask_qty`.
- **Acceptance Criteria:** Storage < 50 MB/day, RSS delta < 15 MiB; empirical median/p95 spread table feeds `TASK-BKT-04` calibration.

# 03 — Live Binance USDⓈ-M Futures Verification & Tasks (`TASK-BIN-*`)

On **2026-12-27**, the audit cross-checked DaevAI's assumptions directly against official live Binance USDⓈ-M Futures documentation (`developers.binance.com` and `binance.com`) via read-only browser inspection (`[E]`). Several **material discrepancies** were uncovered.

---

## 1. Verified Exchange Mechanics vs DaevAI Code & Docs

| Topic | Official Binance Live Rule (`[E]`) | DaevAI Current Code / Docs (`[S]`, `[D]`) | Status / Severity |
| --- | --- | --- | --- |
| **IP Request Weight Limit** | **`2,400 / minute`** (`REQUEST_WEIGHT`); separate `ORDERS` limit `1,200 / minute`; HTTP `429` / `418` | `RUNBOOK.md` L424: `2,400/min` (correct); **`ROADMAP.md` L279: `1,200/min`** (stale!) | Doc drift (`P3-Low`) |
| **`klines` / `markPriceKlines` Weights** | `[1,100)→1`, `[100,500)→2`, `[500,1000]→5`, `(1000,1500]→10` (default `500`, max `1500`) | `PAPER_TRADING.md` L84 omits `>1000 → 10`; **`market_service.py:1373` caps `limit` at `500`** (weight 5 — same cost as `1000`!) | **2× throughput waste (`P1-High`)** |
| **`/fapi/v1/fundingRate` Limits & Fields** | `limit<=200`: **500 / 5 min / IP** (shared w/ `/fapi/v1/fundingInfo`); `limit>200`: **100 / 5 min / IP**; max `1000`; returns `symbol`, `fundingRate`, `fundingTime`, `markPrice`, `rateType` (`Regular`/`Special`); retention **undocumented** in API spec (UI shows multi-year) | `backfill_funding.py` uses page `200`, `300 req / 5 min` (safe conservative margin under 500!), reads `markPrice` and flags `Special` | Aligned (conservative) |
| **VIP 0 USDT-M Maker / Taker Fees** | **`0.0200%` Maker / `0.0500%` Taker** (`0.0180% / 0.0450%` with BNB 10%); USDC/USD1 promo `0.0000% / 0.0400%` *(note: API `/fapi/v1/commissionRate` doc example still prints stale `0.0004`)* | `backtest/models.py:35-36` & `paper/exchange.py`: `0.0002` / `0.0005` | Aligned (VIP 0 baseline; add tier/BNB params later) |
| **Liquidation Clearance Fee** | **`Notional * liquidationFee`** per symbol from `/fapi/v1/exchangeInfo` — **1.25%** (`BTCUSDT`, `ETHUSDT`, `XRPUSDT`, `LTCUSDT`, `ADAUSDT`, `LINKUSDT`, etc.), **1.50%** (`DASHUSDT`), **2.00%** (`XMRUSDT`) | `backtest/models.py:39`, `paper/exchange.py:85`, `portfolio/ledger.py:84` all hardcode **`0.005` (0.50%)** | **2.5×–4× understated (`P1-High`)** |
| **Bankrupt Liquidation Surplus Rule** | Under Smart Liquidation (`IOCO`), if post-liq assets < 0 (or unfilled IOCO), it becomes a **Bankrupt Position** taken by the Futures Insurance Fund: ***"any profit arising from the Bankrupt Position will also be retained by the Futures Insurance Fund"*** (`360033525271`) | `backtest/engine.py` allows raw windfall liquidation profit (P1-A blocks research qualification via `blocked_unverified_liquidation_profit` rather than forfeiting surplus at booking) | Conservative block exists; booking model diverges (`P1-High`) |
| **Isolated Margin Liquidation Formula** | Tiered **`(MMR, cum)`** from `/fapi/v1/leverageBracket` + `isolatedWalletBalance` (`WB`): `Maintenance Margin = Notional * MMR - cum`; `WB` shifts when funding deducts from isolated margin | `backtest/engine.py:541` & `portfolio/ledger.py`: **flat `0.005` MMR**, zero `cum`, **static `liq_price`** frozen at entry (never updated for fees/funding!) | Understates liq risk on alts/large size (`P1-High`) |
| **Dynamic Funding Intervals** | Default `8h` / `4h`; **auto-shifts to `1h`** within ~15 min if settlement hits cap/floor (eff. 2025-05-02); **reverts `1h → 4h`** after 16 consecutive cycles `|rate| <= 0.025%` (eff. 2026-01-02); query live via `/fapi/v1/fundingInfo`. **`2h` is NOT in Binance's automatic rule set** | `backtest/funding.py` treats `VALID_INTERVALS_MIN = (60, 120, 240, 480)` and requires 2 equal intervals on each side to classify gaps (may flag legitimate transitions `ambiguous`) | Subtle coverage false-ambiguous (`P2-Med`) |
| **`fundingTime` Execution Deviation** | FAQ `360033525031` §3: **up to ±15 seconds deviation** in actual funding charge time (e.g., opening at `08:00:05 UTC` may still pay/receive funding) | `paper/exchange.py` & `backtest/funding.py` assume exact millisecond boundary ordering (`opened_at_ms >= previous` excluded) | Boundary ambiguity (`P2-Med`) |
| **`/fapi/v1/premiumIndex` `lastFundingRate`** | Official docs describe `lastFundingRate` as ***"This is the Latest funding rate"*** (current interval live/indicative rate), `nextFundingTime` = upcoming scheduled settlement | `DATABASE.mmd` L147–148 & `paper/exchange.py:189` docstring treat `lastFundingRate` as the **last settled rate** | **CRITICAL semantic check (`P1-High`)** |

---

## 2. Official Source URLs Verified (2026-12-27)
- Rate limits & common definitions:
  - `https://developers.binance.com/en/docs/products/derivatives-trading-usds-futures/common-definition`
  - `https://developers.binance.com/en/docs/products/derivatives-trading-usds-futures/general-info`
- Market data (`klines`, `markPriceKlines`, `fundingRate`, `premiumIndex`, `exchangeInfo`):
  - `https://developers.binance.com/en/docs/catalog/core-trading-derivatives-trading-usd-s-m-futures/api/rest-api/market-data`
  - `https://developers.binance.com/en/docs/products/derivatives-trading-usds-futures/change-log`
- Leverage brackets:
  - `https://developers.binance.com/en/docs/catalog/core-trading-derivatives-trading-usd-s-m-futures/api/rest-api/account`
- Fees & liquidation clearance fees:
  - `https://www.binance.com/en/fee/futureFee`
  - `https://www.binance.com/en/support/faq/detail/360033544231`
  - `https://www.binance.com/en/futures/trading-parameters/perpetual`
- Smart Liquidation, Insurance Fund & ADL:
  - `https://www.binance.com/en/support/faq/detail/360033525271`
  - `https://www.binance.com/en/support/faq/detail/360033525371`
  - `https://www.binance.com/en/support/faq/detail/360033525471`
  - `https://www.binance.com/en/support/faq/detail/98488a516eb84e3eb34605683dffd554`
- Isolated margin liquidation formula:
  - `https://www.binance.com/en/support/faq/detail/b3c689c1f50a44cabb3a84e663b81d93`
- Dynamic funding interval rules & ±15 s execution deviation:
  - `https://www.binance.com/en/support/faq/detail/360033525031`
  - `https://www.binance.com/en/support/announcement/detail/e4445d0389ce4defa6009021fcf6ee46`

---

## 3. Binance Isolated Margin Liquidation Formula (Reference)

From FAQ `b3c689c1f50a44cabb3a84e663b81d93` (one-way mode, `BOTH` terms active, `LONG`/`SHORT` terms zero; `Side = +1` long, `-1` short):

$$LP_1 = \frac{WB - \text{Side} \cdot Q \cdot EP + \text{cum}_B}{Q \cdot MMR_B - \text{Side} \cdot Q}$$

Where:
- $WB$ = `isolatedWalletBalance` (shifted downward by entry fees and any funding debits charged to isolated margin).
- $Q$ = position quantity (base asset), $EP$ = average entry price.
- $MMR_B$, $\text{cum}_B$ = maintenance margin rate and maintenance amount for the notional bracket at $LP_1$ (if computed $LP_1$ crosses into a different notional bracket, iterate once with that bracket's $(MMR, \text{cum})$).
- Note: **Compare this against DaevAI's simplified formula** `entry * (1 - sign * (1/leverage - 0.005))`, which assumes `WB == Q*EP/leverage`, `cum == 0`, constant `MMR == 0.005`, and ignores funding/fees!

---

## 4. Task Breakdown (`TASK-BIN-*`)

### `TASK-BIN-01` — Fix Default `liquidation_fee` (`0.005 → 0.0125+`) & Persist Per-Symbol `exchangeInfo.liquidationFee`
- **Severity:** `P1-High` | **Machine:** `LOCAL-CPU` | **Effort:** `S` (0.5 d) | **Evidence:** `[E]`, `[S]`
- **Location:** `backtest/models.py:39`, `paper/exchange.py:85`, `portfolio/ledger.py:84`, `market/symbols.py`, `storage/models.py`.
- **Action:**
  1. Raise fallback default `liquidation_fee` to `0.0125` (1.25% conservative Binance majors baseline — or better, configurable per symbol with `0.0125` fallback, documenting that alts like `XMRUSDT` reach `2.00%`).
  2. Parse & persist `liquidation_fee` and `market_take_bound` from `/fapi/v1/exchangeInfo` (additive nullable column on `symbols` or snapshot JSON).
  3. Preserve explicit legacy `0.005` only when reproducing archived manifest v2/v3 comparison runs.
- **Acceptance Criteria:** Liquidation tests assert 1.25% default clearance fee (and per-symbol override when provided); archived fixture compatibility test passes with explicit `liquidation_fee=0.005`.

### `TASK-BIN-02` — Empirically Verify Live `lastFundingRate` Semantics Before Trusting `funding_rates`
- **Severity:** `P1-High` | **Machine:** `LOCAL-CPU` | **Effort:** `S` (2 h) | **Evidence:** `[E]`, `[S]`
- **Location:** `paper/exchange.py:194`, `backtest/funding.py` (`settled_rates`), `market/market_service.py:871`.
- **Root Cause:** Binance docs label `/fapi/v1/premiumIndex` `lastFundingRate` as *"the Latest funding rate"* (indicative live rate), **NOT** unambiguously the settled rate. In addition, `market_service.py:871` freezes the very first poll value after `nextFundingTime` rolls over via `ON CONFLICT DO NOTHING`.
- **Action:** Log side-by-side samples across 2 real 4h/8h settlements comparing (a) `!markPrice@arr` WS `r` field, (b) `/fapi/v1/premiumIndex` `lastFundingRate` 1 min before and 1 min after settlement, and (c) authoritative `/fapi/v1/fundingRate` settled record. Attach to `docs/engineering/evidence/`. If indicative ≠ settled, explicitly rename/document `funding_rates` as **indicative-only** and stop deriving cash charges from snapshots in `paper/exchange.py` (`TASK-PPR-02`).
- **Acceptance Criteria:** Recorded empirical comparison across ≥ 10 symbols (incl. ≥ 1 volatile high-funding alt) confirms exact field semantics; `paper/exchange.py` docstring & code updated accordingly.

### `TASK-BIN-03` — Snapshot & Persist `/fapi/v1/fundingInfo` + `/fapi/v1/leverageBracket`
- **Severity:** `P2-Med` | **Machine:** `LOCAL-CPU` → `AWS` | **Effort:** `M` (1 d) | **Evidence:** `[E]`
- **Root Cause:** Dynamic `8h/4h ↔ 1h` interval switches now happen automatically without announcements; `funding.py` relies on heuristic gap corroboration; `symbols` lacks real tiered `(MMR, cum)` brackets and per-symbol `max_leverage`.
- **Action:** Add low-frequency read-only polling (e.g., hourly for `/fapi/v1/fundingInfo` — tiny payload, 1 call; daily for `/fapi/v1/leverageBracket` when execution key exists or cached public trading-parameters snapshot) into append-only point-in-time history tables (`effective_from_ms`) so future replays know exact intervals and MMR brackets as-of `t`.
- **Acceptance Criteria:** Point-in-time lookup returns exact historical interval (`1h`/`4h`/`8h`) and bracket `(MMR, cum)` without overwriting history; `funding.py` uses official interval transitions when known rather than marking valid `8h→1h` shifts `ambiguous`.

### `TASK-BIN-04` — Model ±15 s Settlement Deviation Sensitivity & Bankrupt Surplus Forfeiture
- **Severity:** `P2-Med` | **Machine:** `LOCAL-CPU` | **Effort:** `S` (0.5 d) | **Evidence:** `[E]`, `[S]`
- **Location:** `backtest/engine.py:682-700`, `paper/exchange.py:194-212`.
- **Action:** Add an explicit `forfeit_liquidation_surplus: bool = True` policy (for research runs, cap liquidated trade `net_pnl <= -margin`? **No** — cap **bankrupt** position profit at `0` / bankruptcy fill price: realized loss ≤ `margin`, windfall above bankruptcy credited to insurance fund, never trader!), and flag any entry/exit within **±15 s** of a funding settlement in paper reconciliation diagnostics.
- **Acceptance Criteria:** Unit test replicates P1-A scenarios A33/A41 (`+37.40` / `+38.20` windfall) and verifies trader receives `0` surplus when `forfeit_liquidation_surplus=True` while preserving legacy mode for archived v3 diffs.

### `TASK-BIN-05` — Complete `F06` Full-Universe Settled Funding Backfill (Active + Delisted)
- **Severity:** `P1-High` | **Machine:** `LOCAL-CPU` *(separate IP from collector if possible!)* | **Effort:** `M` (1–2 d) | **Evidence:** `[O]`, `[D]` `13 F06`
- **Root Cause:** Only 3 symbols (`BTCUSDT`, `ETHUSDT`, `SOLUSDT`, 1,095 rows each, 1h) have owner-run strict funding evidence; full 519-symbol universe (especially high-funding alts like `CYBERUSDT` and delisted contracts) remains unbackfilled/unverified.
- **Action:** Run `tools/backfill_funding.py` conservatively (`limit=200`, staying well under `500 / 5 min`, zero retries on `429/418`), **never sharing the AWS collector IP at aggressive rates** (avoid `418` IP ban taking down live WS/REST!), including delisted symbols where Binance serves history. Export verified funding table to local Parquet (`TASK-CMP-03`) and record `F06` evidence checksums.
- **Acceptance Criteria:** Coverage report shows % of active + delisted `usdt-perp-crypto` symbols passing `strict` funding coverage over dev window (`2025-11-15` to `2026-11-30`); zero `418` events; corrected v3 mark-mode baseline published.

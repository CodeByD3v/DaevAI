# 11 — External References, `Scifi-ally/Mimir` Benchmark & Handoff Reconciliation

> [!IMPORTANT]
> **Docs-Only Reference Evaluation (2026-12-27):** Every URL below was inspected read-only without logging in, bypassing any login wall/CAPTCHA, or running untrusted third-party code. Marketing claims, synthetic demo outputs, and affiliate/self-promotion links are explicitly separated from verifiable technical evidence. Zero source code was modified.

This document synthesizes three reference inputs supplied after the initial `docs/audit/` draft:
1. **22 unique external URLs** (13 unique X posts — `51bodila` was submitted twice with different query parameters — 1 `t.co` shortlink, and 8 GitHub/platform URLs), plus accessible nested links inside them.
2. **`Scifi-ally/Mimir` audit** (revision `4e30eb0204db8dee76c89042e0f0dbf645ae7178`, dated `2026-12-03`).
3. **`DaevAI Master Engineering Handoff`** (dated `2026-12-22`, snapshot when `main` was `d076cceb6` and PR #25 was draft at `07ec440`).

---

## 1. Browser Verification Scope & Access Limits

- **No authentication or gate bypass:** Logged-out X browsing exposes post text, visible top 1–3 replies, and inline media-strip carousel slides, but gates deeper reply threads, full photo lightboxes, and full X Articles behind a login modal. `tradl.ai/explore/strategies` redirects to sign-in (`?signed-out=1`). Those gated surfaces were left unopened and are not inferred.
- **Host-confirmed origins** observed across the three read-only browser sessions (no blocked origins):
  - GitHub & platforms: `github.com`, `tradl.ai`, `ml4trading.io`, `docs.ccxt.com`, `qlib.readthedocs.io` *(intermediate sub-doc origins cited in prose below — `ranaroussi.github.io`, `freqtrade.io`, `backtrader.com`, `docs.openbb.co`, `workspace.brightquery.com` — are noted as reported sub-pages rather than step-end host-confirmed origins)*.
  - X & nested links batch A: `x.com`, `github.com`, `horizon.trade`, `t.me` *(app-scheme `tg://join` was blocked as disallowed scheme)*.
  - X & nested links batch B: `x.com`, `github.com`, `pump.fun`.
- **Evidence legend:** Reuses `[S]`/`[D]`/`[E]`/`[H]`/`[O]` from [00_OVERVIEW_AND_INDEX.md](./00_OVERVIEW_AND_INDEX.md). Third-party repo metrics (stars, licenses, releases) reflect GitHub pages observed on `2026-12-27`.

---

## 2. Audit of All 22 Unique Submitted URLs

### 2.1 GitHub Repositories & Platforms (8 URLs)

| # | URL (Final) | Status / Access | License / Stars / Activity | Free vs Paid & Stack | Key Value for DaevAI | Caveats / Red Flags | Verdict |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `https://github.com/stefan-jansen/machine-learning-for-trading` (+ `ml4trading.io` docs) | HTTP 200, full | MIT / **22.8k** / Active (`v3.0.0`, Dec 24, 2026) | Free OSS; 6 modular `ml4t-*` PyPI libs + 27-ch book | **`ml4t-diagnostic`** (DSR, **Rademacher Anti-Serum / RAS**, PBO, FDR, HAC-SE IC, CPCV); **`ml4t-engineer`** (Polars + Numba JIT, triple-barrier, alt bars); **`ml4t-backtest`** (exit-first ordering, quote-aware fills, **crypto perp funding parity vs LEAN exact at `1e-8`**); **`ml4t-live`** (`SafeBroker` 16-param risk + persistent kill switch) | Book meta-repo pins `requires-python = ">=3.14,<3.15"` (check individual subpackage bounds on Python 3.13); Hive Parquet differs from DaevAI Postgres | **Borrow Pattern** (highest priority ref; `TASK-REF-06`, `TASK-STA-02`, `TASK-ML-02`) |
| 2 | `https://github.com/ranaroussi/yfinance` | HTTP 200, full | Apache-2.0 / **26.3k** / Active (`1.9.0`, Dec 17, 2026) | Free OSS; unofficial Yahoo public API | Optional TradFi/macro context only (`SPY`, `DXY`, `^VIX` daily correlation checks) | Explicit *"personal use / educational only"* disclaimer; **no Binance USDⓈ-M funding, mark, index, OI, or liquidation data**; unsuitable for 2 GB AWS collector | **Skip for Core** (optional macro only) |
| 3 | `https://tradl.ai/?signed-out=1&next=%2Fexplore%2Fstrategies` | HTTP 200 landing; `/explore/strategies` **auth-gated** | Closed-source commercial SaaS (Bengaluru, India) | Private-access / paid SaaS; NSE/BSE/MCX equities & F&O | Clean UX principle: LLM translates intent into queries executed by a **deterministic quant engine** over completed candles (avoids numerical hallucination) | No Binance/crypto futures support, no public API docs, no free/local deployment; internal strategy explorer not inspectable while logged out | **Skip** (note UX principle only) |
| 4 | `https://github.com/freqtrade/freqtrade` (+ FreqAI docs reported) | HTTP 200, full | GPL-3.0 / **58.4k** / Active (`2026.11`, Dec 26, 2026) | Free OSS (CCXT + SQLite, Python 3.12–3.15) | **`--timeframe-detail`** intrabar backtest resolution; Binance Futures `liquidation_buffer` & exchange-side stoploss; **FreqAI** background-thread sliding-window retraining + RAM-pinned latest model; `--freqai-backtest-live-models` | **GPL-3.0 copyleft**; SQLite single-bot-per-leveraged-account model; `feature_engineering_expand_all` (10k+ features) risks massive overfitting & 15 GB RAM strain; live RL loop not fully simulated in backtest | **Borrow Pattern** (do NOT adopt wholesale) |
| 5 | `https://github.com/mementum/backtrader` | HTTP 200, full | GPL-3.0 / **24.0k** / **Stale** (last commit Apr 19, 2023; issues disabled) | Free OSS; legacy Python metaclasses | Conceptual broker order checklist (OCO, bracket, `StopTrailLimit`, Cheat-on-Open/Close) | Abandoned since 2023, Python 3.13 risk, no native Binance/crypto perps/funding/async WS, ~17–20× slower than modern engines per `ml4t-backtest` benchmarks | **Skip** (order taxonomy checklist only) |
| 6 | `https://github.com/microsoft/qlib` (+ `qlib.readthedocs.io`) | HTTP 200, full | MIT / **51.5k** / Active (`v0.9.8`, Oct 8, 2026; commit Dec 7, 2026) | Free OSS; custom `.bin` columnar store + model zoo | **Nested Decision Execution** (outer HTF allocation vs inner LTF execution); **`DataHandlerLP`** raw-vs-fit-processor separation; **`check_data_health.py`** anomaly checks; `LightGBM`/`DoubleEnsemble`/`CatBoost` lightweight baselines | Equity-centric (`CSI300`, splits/dividends `$factor`, no perp funding/liq); PyPI classifiers up to **Python 3.12** (3.13 unlisted); `.bin` duplicates Postgres/Parquet; `v0.9.8` hardened `Serializable` loading (`trusted=True`) | **Borrow Pattern** (do NOT adopt `.bin` stack wholesale) |
| 7 | `https://github.com/ccxt/ccxt` (+ `docs.ccxt.com`) | HTTP 200, full (`/binanceusdm` doc page returned 404; class listed in README) | MIT / **45.4k** / Daily releases (`v4.5.99`, Dec 24, 2026) | Free OSS; **CCXT Pro (`watch*` WS) is free** inside CCXT | Reference for `binanceusdm` endpoints/rate limits/sandbox URLs, `triggerPriceType`, `fetchMarkPrices`; optional **Phase 6 (`F13`) multi-exchange adapter** | **Do NOT rip out DaevAI's existing `market/` collector** — multi-symbol WS orderbook caches risk worsening `M01` on 2 GB `t4g.small`; Binance demo/testnet URLs shift periodically | **Optional Ref / Defer to `F13`** (`TASK-REF-08`) |
| 8 | `https://github.com/openbq-org/OpenBB` | HTTP 200 directly (`OpenBB-finance/OpenBB` redirects here) | Apache-2.0 / **77.0k** / Active (`openbb-v5.0.0`, Sep 30, 2026; commit Nov 29, 2026) | Free ODP core; **`pro.openbb.co` → BrightQuery** enterprise transition | Clean FastAPI + MCP server exposure pattern (`openbb-platform-api` + `openbb-mcp-server`); optional `openbb-fred` / `openbb-deribit` macro/IV lookup | Heavy dependency tree for 2 GB AWS collector; V5 core focuses on macro/TradFi/Deribit with **no Binance extension** shown in core reference | **Skip for Core** (MCP/FastAPI pattern only) |

### 2.2 Shortlink (1 URL)

| # | Submitted URL | Resolved Destination | Access & Health | Relevance & Verdict |
| --- | --- | --- | --- | --- |
| 9 | `https://t.co/zQR9T6dsZT` | `https://github.com/AI4Finance-Foundation/FinRL` | HTTP 200; MIT / **17.4k** stars / commit `f99a934` (Dec 15, 2026) | Educational DRL prototyping (`meta` envs, SB3/ElegantRL/RLlib, Binance/CCXT processors). README explicitly points production users to **`FinRL-Trading` (`FinRL-X`, `arXiv:2603.21330`)**. **Verdict: Defer Post-v1** (DaevAI keeps live RL out of v1; `TASK-REF-08`). |

### 2.3 Unique X / Twitter Posts (13 URLs)

*(Note: `https://x.com/51bodila/status/2133717836715655629` appeared twice in the request with different query parameters; counted once below.)*

| # | Post URL (Author, Date) | Access Limits (Logged Out) | Core Content & Nested Links | Claims vs Evidence / Red Flags | Relevance & Verdict |
| --- | --- | --- | --- | --- | --- |
| 10 | `x.com/51bodila/status/2133717836715655629` (`@51bodila`, Dec 18, 2026) | HTTP 200; inline slides 1–8 readable; extra replies/lightbox login-gated | 8-slide US equity options-selling guide on Alpaca Paper (VRP citing Bondarenko, IV rank, worst-case loss, quarter-Kelly capped 1%, drawdown asymmetry `d/(1-d)`, binomial CI `p ± 1.96*sqrt(p(1-p)/n)`, skip >10% spread, 3% daily loss halt). 0 external links | No PnL/paid links; educational only. Title assumes persistent short-vol edge without backtest; **not crypto futures** | **Minor Concept Ref** (binomial CI, `d/(1-d)`, spread gate) |
| 11 | `x.com/nonepcbl/status/2132973521651356159` (`@nonepcbl`, Dec 16, 2026) | HTTP 200; quoted X Article (`@ditherxyz`) gated | Links `Carm1ne6/quant-strategies` (MIT, 505 stars, 3 commits Dec 10–11, 2026, co-authored with `@claude`): 14 strategy scripts (`aqr-tsmom`, `worldquant-101-alphas`, `thorp-kelly-sizing`), 10 free-feed scrapers incl. CFTC/crypto funding, 34 agent skills | **High hype / AI-slop red flag:** 3 commits total, "GPT-6.3 Astra", *"rebuilt Citadel Securities' FastFill"*, zero verified PnL; replies warn *"Overfitting and hallucination factory!"* | **Skip** (do not copy code; skim paper list only) |
| 12 | `x.com/recogard/status/2131119232339542024` (`@recogard`, Dec 11, 2026) | HTTP 200; deeper replies login-gated | "10 free GitHub repos for Polymarket": 10 repos + Telegram invite (`t.me/+JOycC-9mgOIwODFi`, 549 subs). See §3.1 for all 10 | **Self-promo + misrepresentations:** pushes own `recogardtech/AutoPilotPM` #1 undisclosed; misstates `tarpboi` (9/10 unfinished), `lihanyu81` (not an auto MM bot), `PolyWeather` (paid USDC API), `TradingAgents` (needs Tauric key). **3 genuinely strong OSS repos hidden in list** (`Jon-Becker`, `evan-kolberg`, `ent0n29`) | **Cherry-pick §3.1** (ignore thread framing/TG funnel) |
| 13 | `x.com/Shoumya23/status/2133020927143387576` (`@Shoumya23`, Dec 16, 2026) | HTTP 200; extra replies login-gated | 4 repos: **`51bodila/quant-trading-math`** (152 fns, 226 tests, `numpy`+`scipy` only), `RitOnchain/awesome-claude-trading`, `51bodila/awesome-chatgpt-trading`, `philschmidd/veyra-wallet` (**HTTP 404**) | No PnL claims; curator promo + 1 dead link (`404`) | **Borrow Formula Ref** (`quant-trading-math` for `TASK-STA-02`) |
| 14 | `x.com/0xZayaaa/status/2132911701800477158` (`@0xZayaaa`, Dec 16, 2026) | HTTP 200; quoted `@hodlevd` X Article gated | All 8 `t.co` links → **`roan-maverick/grok-bot-trader`** (7 role markdown files + Python `gbt` CLI on synthetic/Alpaca paper) | **Extreme hype mismatch:** claims **\$42 → \$6,151 (146×) in 46 h** on 20× perps, admits the 4 rules aren't in the repo, contradicts repo's own 2% daily halt / 12% vol target, and repo's synthetic demo shows +6.3% / 0.9% DD with explicit *"not a forecast"* disclaimer | **Skip PnL claim**; borrow repo's **1.5× cost Validator** & 2% halt pattern |
| 15 | `x.com/RetroValix/status/2125722897897439651` (`@RetroValix`, Nov 26, 2026) | HTTP 200; **Paid partnership**; quoted Oct 25 Article gated | Claims `pspspsps5` used "Claude Fable 5.1" for +\$285,483.92 Polymarket bot using GBDT log-odds + `Score_s = (\$1*p_s - C_s)/(C_s*τ_s)`. Link → **`horizon.trade/?via=build&dub_id=...`** | **Sponsored affiliate funnel:** sells simulated perp prop challenges (\$71/\$134, 40× lev, 5% static DD). No repo, unverified wallet attribution, replies call it *"SNAKE OIL"* | **Skip** (`EV/(cost*τ)` already tracked conceptually under `E06`; meaningless without calibrated `p_s`) |
| 16 | `x.com/recogard/status/2135105257185173681` (`@recogard`, Dec 22, 2026) | HTTP 200; extra replies login-gated | Recycled 4 repos from #12 + 1 new: `suislanchez/polymarket-kalshi-weather-bot` (891 stars, Open-Meteo + 1m BTC signals, 15% fractional Kelly, Brier score) | Same self-promo/misrepresentation as #12; `suislanchez` *"\$1.8k profit"* claim unverified; 1m TA composite vulnerable to adverse selection on 5m binary markets | **Minor Ref** (Brier-score calibration UI idea) |
| 17 | `x.com/eng_khairallah1/status/2135393548413608194` (`@eng_khairallah1`, Dec 22, 2026) | HTTP 200; quoted Article & slides 6–8 gated/unloaded | Slides 1–5: paper-only blueprint, UTC OHLCV + 70/30 holdout, funding fetch, plain-Python Risk Guard, rolling WF, locked Auditor thresholds (`>=100` OOS trades, Sharpe `>=1.0`, PF `>=1.2`, DD `<=15%`, single holdout test) | **Heavy marketing hype:** *"Claude Opus 5.6 ... trading AGI ... autonomous personal hedge fund"*; unverified branding, zero code/repo/PnL | **Skip hype** (slides merely echo DaevAI's existing `doc 12` discipline) |
| 18 | `x.com/godofquant/status/2135147570133684729` (`@godofquant`, Dec 22, 2026) | HTTP 200; slides 3–4 unloaded | Slides 1–2: backtest vs 1-month unchanged demo forward test; momentum vs mean reversion | Clickbait (*"get disgustingly rich"*); slide footer literally says *"Schematic drawings, not real data"* | **Skip** (introductory only) |
| 19 | `x.com/RuuOnChain/status/2135034476338274665` (`@RuuOnChain`, Dec 21, 2026) | HTTP 200; slides 1–2, 5–6, 8 readable (3/4/7 partial) | **CoALA/FinMem-style DuckDB trade journal**: append-only `R_multiple`, MAE/MFE, **skipped setups (`taken = FALSE`)**, 4-float regime vector (`vol`, `trend`, `vol_ratio`, `spread_bps`), **Laplace smoothing `(wins+1)/(trades+2)`**, **paired paper-twin A/B test**, **ticker/date blinding**, **indirect prompt-injection defense** (quoted data only, never issues orders) | No companion GitHub repo; latency/cost tables are illustrative (claims 1M-row DuckDB scan ~25 ms). No exaggerated PnL claims or paid funnel | **Borrow Pattern** (high-signal low-compute journal design; `TASK-REF-05`, `TASK-REF-07`) |
| 20 | `x.com/codewithimanshu/status/2134831963353886791` (`@codewithimanshu`, Dec 21, 2026) | HTTP 200; slides 1–3 readable | US equity options selling / VRP (Bondarenko 2019 Cboe: 19.3% VIX vs 15.1% realized), theta `sqrt(T)` decay, tail-risk caveat | *"Consistent Income"* framing, though slides warn of tail losses. Not crypto futures; no repo/code | **Skip** |
| 21 | `x.com/JasonL_Capital/status/2134292137743155498` (`@JasonL_Capital`, Dec 19, 2026) | HTTP 200; slides 1–2, 4–5 readable | Retail 7-indicator listicle (200MA, 21EMA, RSI, MACD, BB, Fib, Anchored VWAP); claims SPY 1-mo forward hit rates (warns only 17 oversold signals above 200MA) | Unverified summary stats (no script, ignores SPY drift/fees/DD); *"Not financial advice"* | **Skip** |
| 22 | `x.com/Principia_X/status/2133998618285683058` (`@Principia_X`, Dec 19, 2026) | HTTP 200; **all 21 `t.co` links opened** | 20 GitHub repos + `pump.fun` (see §3.2) + **critical opsec warning:** *"11 bot repos in my searches were created on one day with ~100 stars each. never paste a private key into one"* | Exceptionally cautious curation; no PnL promises. Most repos (14/20) are Solana memecoin/DEX tooling outside DaevAI's Binance futures scope | **Adopt Opsec Rule** (`TASK-REF-07`); skip Solana repos |

---

## 3. Nested Links Index (Key Links Inside Links)

### 3.1 From `@recogard` (`#12` & `#16`)
- **`Jon-Becker/prediction-market-analysis`** (`github.com`, HTTP 200) — **High-signal data pattern:** 36 GiB ZSTD Parquet (>72M Polymarket/Kalshi trades) + Python analysis framework. Confirms DaevAI's `TASK-CMP-03` ZSTD Parquet choice.
- **`evan-kolberg/prediction-market-backtesting`** (`github.com`, HTTP 200, 1.3k stars) — **High-signal engine ref:** Built on **NautilusTrader v1.226.0** (Rust core), L2 delta + trade-tick replay, Optuna TPE, Brier-advantage diagnostics. Reference if DaevAI ever benchmarks a Rust-backed engine post-Wave-3.
- **`ent0n29/polybot`** (`github.com`, HTTP 200, 1.1k stars) — Java 21 + ClickHouse + Python research stack (heavy for DaevAI's current single-owner scale; skip ClickHouse).
- **`suislanchez/polymarket-kalshi-weather-bot`** (`github.com`, HTTP 200, 891 stars) — Open-Meteo + 1m crypto candles, 15% fractional Kelly, Brier calibration (`$1.8k` profit unverified).
- **`recogardtech/AutoPilotPM`** (author's own project, undisclosed self-promo), **`tarpboi/Prediction-Markets-Trading-Bot-Toolkits`** (only Copy Trading prod-ready; 9/10 in dev), **`lihanyu81/polymarket_lp_tool`** (explicitly NOT an automated MM bot), **`caiovicentino/polymarket-mcp-server`** (45-tool Claude MCP), **`yangyuan-zhen/PolyWeather`** (AGPL-3.0, **paid USDC entitlement API** at `api.polyweather.top`), **`TauricResearch/TradingAgents`** (equity/macro CLI needing Tauric API key), **`aarora4/Awesome-Prediction-Market-Tools`** (directory), **`t.me/+JOycC-9mgOIwODFi`** (Telegram preview, 549 subs).

### 3.2 From `@Principia_X` (`#22`, 21 `t.co` Links)
- **Relevant CEX / Quant Infrastructure (6 repos):** `freqtrade/freqtrade` (already audited in §2.1), `freqtrade/freqtrade-strategies` (3.7k stars, educational), `iterativv/NostalgiaForInfinity` (3.5k stars, multi-indicator Freqtrade example), `hummingbot/hummingbot` (21.7k stars, Apache-2.0 — market-making/HFT, out of DaevAI v1 scope), `Drakkar-Software/OctoBot` (7.0k stars, Python grid/DCA/demo), `ccxt/ccxt` (already audited in §2.1).
- **Out-of-Scope Solana / Memecoin / DEX Tools (14 repos + `pump.fun`):** `GMGNAI/gmgn-skills`, `coinpaprika/dexpaprika-mcp`, `vybenetwork/solana-top-traders-api`, `vybenetwork/solana-top-holders-api`, `helius-labs/helius-sdk` *(note USDC auto-pay signup helpers)*, `0xfnzero/solana-streamer`, `nirholas/pump-fun-sdk`, `chainstacklabs/pumpfun-bonkfun-bot`, `chainstacklabs/pumpfun-cli`, `chainstacklabs/pumpclaw`, `0xfnzero/sol-trade-sdk`, `raydium-io/raydium-sdk-V2`, `solana-dad/terminal`, `solanabr/ai-kit`, and `pump.fun` (age/terms gate). **Do NOT install or grant keys to any third-party DEX/wallet skill inside DaevAI.**

### 3.3 Other Resolved Nested Links
- **`51bodila/quant-trading-math`** (`#13`) — 10 submodules, 152 pure `numpy`+`scipy` functions, 226 tests (`sharpe_t_stat`, `prob_at_least_one_false_win`, `expected_max_sharpe`, `kelly_fraction`, `parametric_var`). Great compact formula cross-check for `TASK-STA-02`.
- **`RitOnchain/awesome-claude-trading`** & **`51bodila/awesome-chatgpt-trading`** (`#13`) — free 44-strategy / 13-backtest educational curricula; **`philschmidd/veyra-wallet`** returned **HTTP 404**.
- **`roan-maverick/grok-bot-trader`** (`#14`) — Python CLI + 7 role docs; borrow `1.5×` cost-stress Validator + `2%` daily halt concept only (ignore tweet's 146× claim).
- **`Carm1ne6/quant-strategies`** (`#11`) — 3-commit Claude-generated collection; skip.
- **`horizon.trade/?via=build&dub_id=...`** (`#15`) — paid prop-firm challenge affiliate; skip.

---

## 4. `Scifi-ally/Mimir` Benchmark Comparison (`4e30eb02`, 2026-12-03)

Mimir is an Indian equities/cash-delivery research & trading system (TypeScript/Node + Drizzle/Postgres + Redis + Python FastAPI AI service). Its strongest engineering ideas are **validation, paper-microstructure, and promotion-safety controls** — NOT its legacy strategy sweep or optional AI integrations.

### 4.1 High-Value Patterns to Borrow

| Mimir Pattern (Source) | Why It Beats Current DaevAI Gap | DaevAI Integration Target |
| --- | --- | --- |
| **Hash-chained, non-backfilling prospective forward shadow journal** (`strategy_forward.py:70-123`) | Refuses to backfill missed sessions; recomputes portfolio from frozen rows; labels `daily_bar_simulation_not_broker_fills` | **`TASK-REF-02`** (prospective paper cohort proof) |
| **Hard-coded `order_execution_authorized = False` / `live_admitted = False`** (`strategy_promotion.py:13-17,93-99`) | Separates signal admission from order authorization — even a passing strategy cannot auto-trade live | **`TASK-REF-02`** (promotion gate invariant) |
| **Total-loss-budget sizing** (`portfolio_research.py:34-41,227-385`) | Includes planned **fees + adverse slippage** in stop loss *before* accepting quantity (DaevAI's `risk/engine.py` sizes before costs!) | **`TASK-REF-01`** (augments `TASK-RSK-02`) |
| **1-minute outcome ambiguity verifier** (`outcome_verifier.ts`) | Resolves ambiguous 4h/1h stop-vs-target collisions using 1m candles where available (cf. Freqtrade `--timeframe-detail`) | **`TASK-REF-03`** (augments `TASK-BKT-08` / `F10`) |
| **Duplicate-session truncation** (`extract_training_data.ts:93-128`) | Truncates at the first ambiguous vendor bar rather than silently picking one | **`TASK-REF-03`** (data-quality guard) |
| **Paper microstructure & concurrency guards** (`paper_engine.ts:347-522`, `position_tracker.ts:42-209`) | Counterparty-quote check (long exit needs bid, short needs ask), 0.5% half-spread cap, >2% blowout reject, >1% adverse missed-fill reject, `SELECT ... FOR UPDATE` row-locked margin reservation, SQL `GREATEST`/`LEAST` monotonic stops | **`TASK-REF-04`** (complements `TASK-PPR-03`, `TASK-PPR-07`) |
| **One-way `CAPITAL_PRESERVATION` risk halving** (`learning_engine.ts:401-479`) | Auto-halves risk (1% → 0.5%) and raises min R:R on negative diagnostic PnL; **never auto-increases risk** | **`TASK-REF-04`** (augments `TASK-RSK-03`) |
| **Refuse trade-level Sharpe on overlapping trades** (`validation_metrics.py:1-65`) + **online↔offline key parity test** (`ranker_contract.ts`, `ranker_parity.test.ts`) | Prevents fake `sqrt(N)` annualization; enforces zero feature-key drift between live TS/Py and offline training | **`TASK-REF-05`**, **`TASK-REF-06`** |

*(Also retain Mimir's own critical warnings: **`AUC >= 0.53` is NOT profit**, and **`TIMEOUT = 0` is NOT expected return** — always track realized net expectancy alongside binary target-before-stop probability!)*

### 4.2 Anti-Patterns NOT to Copy from Mimir
1. **1,000-strategy matrix sweep** (`matrix_1000_strategy_sweep.ts`): massive multiple-testing bias, trade-level `sqrt(50)` fake Sharpe, non-marked trade-sequence drawdown, and `totalSignals == executedTrades` mislabeling.
2. **PPO without committed artifact/reward spec** (`learning_engine.ts:119-126`): no frozen env, reward/cost spec, episode split, seed stability, or artifact hash.
3. **Laya deterministic surrogate alongside AI labels**: risks confusing rule-based fallbacks with learned model output.
4. **Equities cash-delivery cost model** (`upstox-cash-delivery-2026-10`): no perp funding, short borrowing, tiered MMR, or liquidation clearance fee.

---

## 5. Reconciliation: 2026-12-22 DaevAI Master Handoff vs Live `main`

The uploaded 2026-12-22 handoff doc is preserved as a **historical context snapshot**, NOT current state:

| Item | 2026-12-22 Handoff Snapshot | Live Repository State (`[S]`, 2026-12-27) |
| --- | --- | --- |
| `main` commit | `d076cceb6ab38268f739bb61ca225272976d398e` (PR #24) | **`803247334741b919ddedb011ec29e726bec4b1fa`** (**PR #25 merged**) |
| PR #25 (`P1-C`) | Draft open at `07ec440`, blocked on `R03-A` & `R03-B` | **Merged** on `main` (includes `R03-A`–`R03-F` commits: `867cf86`/`f5df389` `R03-E`, `6e8f013`/`feb4e67`/`bddcf7b` `R03-F`) |
| `P1C_CAUSAL_FEATURE_ENGINEERING_ACCEPTANCE.md:3` | Describes draft open | **Stale line still present on `main`** (`"Draft PR #25 ... pending final independent review."`) — logged in [09](./09_DOCUMENTATION_RECONCILIATION_AND_CLEANUP.md) (`TASK-DOC-04`) |
| Spec-first governance & PR #1–#25 history | Complete PR #1–#25 register, owner rules: spec → review → approval → red regression → minimal fix → traceability → independent review → owner merge; no invented `P0-E`/`P6`/`P7`; 1h EMA control unchanged; 4h initial research; free/local-only | **Retain unchanged** — all `TASK-*` IDs in `docs/audit/` map cleanly onto existing `P0–P5`, `F01–F15`, `M01`, `Q01–Q04`, and `E00–E07` ownership |

*(Raw server evidence requested in §8.4 of the 2026-12-22 handoff — `rss_daevai.csv`, `daevai-status`, backup/restore logs, `F06` command budgets & checksums — remains PENDING under `TASK-INF-16`, `TASK-INF-17`, and `TASK-BIN-05`.)*

---

## 6. Actionable Additive Tasks (`TASK-REF-*`)

All 8 tasks below are **additive, docs-scoped proposals** extending Waves 1–4 without reopening closed P0 work or adding paid/cloud dependencies.

### `TASK-REF-01` — Total-Loss-Budget Sizing (Include Fees & Slippage Pre-Quantity)
- **Severity:** `P1-High` | **Machine:** `LOCAL-CPU` | **Effort:** `S` (0.5 d) | **Source:** `Mimir` `portfolio_research.py`
- **Action:** Extend `risk/engine.py` sizing (alongside `TASK-RSK-02`) so planned per-trade stop loss includes expected entry+exit taker fees and adverse slippage *before* accepting quantity; return `0` if 1 minimum lot exceeds the budget rather than forcing a trade.
- **Done When:** Unit tests prove exact loss-budget compliance at `1×` and `1.5×` cost stress across long/short and tiny-account cases.

### `TASK-REF-02` — Hash-Chained Non-Backfilling Shadow Journal & `live_admitted=False` Guard
- **Severity:** `P1-High` | **Machine:** `LOCAL-CPU` | **Effort:** `M` (1–2 d) | **Source:** `Mimir` `strategy_forward.py`, `strategy_promotion.py`
- **Action:** Add a prospective-only forward shadow journal that refuses to backfill missed intervals, hash-chains consecutive entries, recomputes equity from frozen rows, labels output `paper_bar_simulation_not_exchange_fills`, and enforces hard-coded `order_execution_authorized = False` and `live_admitted = False` in promotion artifacts.
- **Done When:** Tamper test, missed-session test, and promotion-revocation test all pass; no promotion output can authorize live execution.

### `TASK-REF-03` — 1-Minute Ambiguity Verifier & Duplicate-Session Truncation
- **Severity:** `P2-Med` | **Machine:** `LOCAL-CPU` | **Effort:** `S–M` (1 d) | **Source:** `Mimir` `outcome_verifier.ts`, `extract_training_data.ts`; `Freqtrade` `--timeframe-detail`
- **Action:** Add an optional 1m-candle verification pass for ambiguous 4h/1h stop-vs-target collisions (flagging remaining intrabar ambiguities explicitly rather than guessing), and truncate exploratory/training series at the first ambiguous duplicate timestamp when provenance cannot resolve it.
- **Done When:** Diagnostic report separates `1m_resolved` vs `bar_ambiguous` outcomes and tests confirm duplicate-bar truncation fails closed.

### `TASK-REF-04` — Paper Microstructure & One-Way `CAPITAL_PRESERVATION` Guards
- **Severity:** `P2-Med` | **Machine:** `LOCAL-CPU` | **Effort:** `M` (1–2 d) | **Source:** `Mimir` `paper_engine.ts`, `position_tracker.ts`, `learning_engine.ts`
- **Action:** Once sampled BBO (`TASK-PPR-07`) or live quote feeds exist, require counterparty quotes for exits (bid for long, ask for short), cap simulated half-spread at `0.5%`, reject spread blowouts `>2%`, reject stale missed entries moved `>1%` adversely, use `GREATEST`/`LEAST` monotonic stop ratchets in SQL, and implement a one-way `CAPITAL_PRESERVATION` throttle that only halves risk on negative diagnostic PnL (never auto-increases).
- **Done When:** Unit + PG concurrency tests verify spread blowout, missing counterparty quote, missed-fill rejection, monotonic stop invariant, and one-way risk halving.

### `TASK-REF-05` — Append-Only DuckDB Trade/Skipped-Setup Journal & Feature-Key Parity Test
- **Severity:** `P2-Med` | **Machine:** `LOCAL-CPU` | **Effort:** `S–M` (1 d) | **Source:** `@RuuOnChain` (`#19`), `Mimir` `ranker_contract.ts` / `ranker_parity.test.ts`
- **Action:** Build a local DuckDB append-only journal logging both executed trades (`R_multiple`, `MAE_R`/`MFE_R`, 4-float regime vector `[vol, trend, vol_ratio, spread_bps]`) and skipped setups (`taken = False`) with Laplace-smoothed small-sample diagnostics `(wins+1)/(trades+2)` (advisory only), plus an automated parity test asserting exact feature-key & order match between online and offline pipelines.
- **Done When:** Querying skipped counterfactuals works offline in `<100 ms` on synthetic 1M-row scale, and mutating any feature key fails CI.

### `TASK-REF-06` — `ml4t-diagnostic`-Style Overfitting Guards & Perp-Funding Parity Tests
- **Severity:** `P1-High` | **Machine:** `LOCAL-CPU` | **Effort:** `M` (1–2 d) | **Source:** `stefan-jansen/machine-learning-for-trading` v3.0.0 (`ml4t-diagnostic`/`ml4t-backtest`), `51bodila/quant-trading-math`, `Mimir` `validation_metrics.py`, `grok-bot-trader` Validator
- **Action:** Augment `TASK-STA-02` (`analytics/validation.py`) with **Rademacher Anti-Serum (RAS)**, **PBO**, **FDR**, HAC-SE IC, `prob_at_least_one_false_win`, `expected_max_sharpe`, hard refusal of trade-level Sharpe/drawdown when only overlapping trade rows exist, and mandatory `1.5×` cost-stress re-testing on fresh data. Add exit-first & perpetual-funding settlement parity test vectors modeled on `ml4t-backtest`'s LEAN parity check (`1e-8` tolerance on synthetic inputs).
- **Done When:** Synthetic null-edge tests confirm controlled false-positive rate and overlapping-trade inputs return `None` with explicit reason for portfolio Sharpe.

### `TASK-REF-07` — Third-Party Supply-Chain & Indirect Prompt-Injection Opsec Policy
- **Severity:** `P2-Med` | **Machine:** `DOCS`+`LOCAL-CPU` | **Effort:** `S` (0.5 d) | **Source:** `@Principia_X` (`#22`), `@RuuOnChain` (`#19`), `qlib v0.9.8`
- **Action:** Document and enforce: (a) never install or supply API/private keys to unverified social-media trading bots, Solana/wallet skills, or astroturfed repos; (b) require `trusted=True`/hash-pinned loading for any serialized model/artifact (never raw `pickle` from untrusted sources); (c) for future `E07` external news/announcements, isolate raw text as quoted untrusted data with zero direct order or config-edit authority.
- **Done When:** Policy added to security checklist (`TASK-RSK-06`) and pickle/artifact-load check wired into CI lint/tests.

### `TASK-REF-08` — Deferred `ccxt`, `NautilusTrader` & `FinRL-X` Evaluation Memo
- **Severity:** `P3-Low` | **Machine:** `DOCS` | **Effort:** `S` (0.5 d) | **Source:** `ccxt/ccxt`, `evan-kolberg` (NautilusTrader), `AI4Finance-Foundation/FinRL` (`t.co/zQR9T6dsZT`)
- **Action:** **Do not execute before Wave 3 completes.** Write a short build-vs-adopt memo comparing (a) keeping DaevAI's custom `market/` vs wrapping `ccxt` (`binanceusdm`) behind `F13` for Phase 6 multi-exchange, (b) `BKT-08` Polars/Numba screening vs NautilusTrader Rust engine, and (c) whether post-v1 `FinRL-X` (`arXiv:2603.21330`) warrants an isolated offline RL experiment.
- **Done When:** Written decision memo committed before introducing any of those three dependencies.

### `TASK-REF-09` — Vectorize PR #27 `research/robustness.py` `infer()` Loop & Mirror/Cluster SE Hygiene
- **Severity:** `P1-High` | **Machine:** `LOCAL-CPU` | **Effort:** `S` (0.5 d) | **Source:** Draft PR #27 (`p1d_ir27_final_resources.json`, `research/robustness.py`), Bürgi, Deng & Whelan (2026)
- **Action:** Replace per-replicate `PCG64(seed_for(...))` instantiation + per-replicate SHA-256 index digesting inside `research/robustness.py` with batched NumPy RNG draws (keeping a deterministic seed schedule and compact fixture tests; ~86% of PR #27's 14.98 s pilot was inside `infer()` vs ~77 ms replay on `ema-stress`). Run full 600-rep control calibration **once per pinned engine/inference version** on a compact fixture (20–50 rep smoke runs for routine PRs). In panel regressions / validation diagnostics, drop perfectly mirrored complementary legs (avoid doubling `n`) and apply **two-way clustered SEs** (event/timestamp + contract/symbol).
- **Done When:** 1-rep pilot `infer()` drops from `~1.44 s` to `< 100 ms` with matched p-values/bounds on the exact oracle fixture, and mirrored-leg / cluster-SE tests pass.

---

## 7. Follow-Up Literature Audit (7 Full-Text Papers/Docs & `yesnomath.org` Triage, 2026-12-29)

All 7 open public papers/docs below were downloaded and read completely (146 PDF pages + both HTML pages; CEPR DP `21615` abstract page only). **`yesnomath.org/mistakes/`** sits behind a full-screen social-engagement unlock gate — it was **not** bypassed; only the 6 occluded category titles (`Fake edges`, `Whale traps`, `FOMO`, `Psychology`, `Sizing`, `Rules`) and pasted text were reviewed. *(Note: pasted `yesnomath.org` category links carry Polymarket affiliate tags `?via=mahera777`.)*

| Source (Pages Read) | Verified Key Findings (Corrected From Snippets) | Relevance to DaevAI |
| --- | --- | --- |
| **Portnaya (`arXiv:2606.19517`, 22 pp, June 2026)** | Inverts BS IV from **single** Binance `EOHSummary` calls (`data.binance.vision`), compares `P_poly` vs `e⁻ʳᵀΦ(d₂)` with delta-method `SE(P_fair)` + `TF_t` band. Sep 2023 BTC \$27k (`n=214` h): **+5.58 pp** (half-life **4.2 h**); pooled Binance **+6.33 pp**; Deribit **+11.05 pp** (`n=2,585`); **ETH mixed +1.29 pp** (`[-0.000, 0.026]`). Delta-hedged arb proxy had only **16 trades**, HAC 95% CI **`[-0.008, 0.143]`** (straddles zero!). | Notes free **`data.binance.vision`** options archive for optional `E07` IV / expected-move checks (`S·σ·√(days/365)`); reinforces why `n=16` fails HAC rigor. |
| **Schuhen, Thorarinsdottir & Lenkoski (`arXiv:1910.05101`, 22 pp, Oct 2019 — RAFT)** | 150 stations, 7.02M train / 11.32M test. Updating an older forecast using the **single newest realized error** (`ê = α̂ + β̂·e_{l-k}`; multi-lag did not help) beat a brand-new run for ~2 h and cut 32 h RMSE **>40%**. *Caveat:* mean-only updates flipped interval coverage from `79.3%` to **overdispersive `87.3%`** (`84.6%` nominal). | Cheap causal residual-bias adjustment between slower `E05` batch retrains (alternative to constant live retraining); always re-check interval coverage after updating the mean. |
| **Gneiting, Raftery, Westveld & Goldman (2005, *MWR* 133:1098–1118, 21 pp — EMOS)** | **Minimum-CRPS** (linear `|z|` penalty) beat **MLE/log-loss** (quadratic `z²/2`, overdispersive `72.7%` vs `66.7%`). **`EMOS+`** iteratively zeroes negative weights on collinear members (`r=0.93–0.97`) and recomputes spread from survivors only. 40-day rolling window hit the sweet spot (`<30 d` underdispersive; `>45 d` drift). | **High value:** under crypto fat tails ($\nu \le 4$), prefer **CRPS/Huber/pinball** over raw log-loss/MLE, and use **nonnegative constrained blending (`EMOS+`)** for correlated model ensembles. |
| **Bürgi, Deng & Whelan (2026, GWU WP `2026-001`, 45 pp — Kalshi)** | 46,282 contracts (`313,972` Yes+No, excludes hourly crypto); median contract vol **\$8,982** (median trade **\$35**). Pre-fee avg **−20%**; **Makers −9.64%** (`+2.6%` at `>=50¢`, **SD = 33%**) vs **Takers −31.46%**. **Crypto had steepest favorite–longshot slope (`ψ=0.058`, `n=8,150`)**; high volume/tx size did not erase bias; structural `β=0.09` probability overweighting needed. | Drop mirrored legs (`No` = `1 − Yes`) so `n` isn't doubled, and use **two-way clustered SEs** (event + contract) in `TASK-STA-02` / `TASK-REF-09`. |
| **Akey, Grégoire, Harvie & Martineau (2026, CEPR DP `21615`, abstract page)** | 588M trades / **\$67B**. Top 1% **of users with positive PnL** capture **76.5%** of profits. Makers (limit orders) win, takers (market orders) lose; monthly persistence *may reflect sample selection, not skill*; "insider" trading unlikely to explain top winners. | Confirms spread + taker-fee drag crushes thin retail edges; audit selection bias before trusting persistence. |
| **Polymarket Docs (`docs.polymarket.com/concepts/prices-orderbook`)** | Displayed price is midpoint, **except when spread > \$0.10, where it switches to last traded price**. Hybrid CLOB, `1 pUSD` split/merge, no size limits. | Reinforces `TASK-PPR-07` / `TASK-REF-04`: never trust headline last/mid prices — always price fills at bid/ask VWAP. |
| **Saguillo et al. (`arXiv:2508.03474`, 36 pp, Aug 2025)** | 86.6M Polygon bids (median **\$8.29**), **zero-fee assumption**. **\$39.59M** extracted (`\$10.58M` single-cond, `\$29.02M` NegRisk — buying `NO` = **\$17.31M**, cross-market combinatorial **only \$95,157!**); top 1 account **\$2.01M**. **LLM failure:** `DeepSeek-R1-Distill-Qwen-32B` hit 81.45% single-market accuracy and **only 3.5% precision (`13/374`, 96.5% false positives!)** on combinatorial pairs. | **Critical `E07` rule:** always place deterministic code verification behind any LLM output; multi-leg orders carry non-atomic leg risk. |

**Transferable `yesnomath.org` math vs skip list:** Keep EV/break-even-before-win-rate, book-walking VWAP (`Σpᵢsᵢ/Σsᵢ`), Brier/log-loss/calibration z-score, log-odds blending (`logit q = w·logit a + (1−w)·logit b`), Laplace smoothing `(k+1)/(n+2)`, correlated joint-loss math (`ab + ρ√(a(1−a)b(1−b))`), and `n=(zσ/edge)²` (adjusted to `N_eff`). **Skip** binary fee curve `C·r·p·(1−p)` (Binance charges linear % on notional + funding + 1.25%–2.00% liq fee), zero-drift `d₂` for altcoin stops, non-crypto verticals, and Polymarket affiliate links.

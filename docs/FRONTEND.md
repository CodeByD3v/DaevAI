# Frontend (web dashboard and Tauri desktop) — specification

**Implemented:** the React dashboard starter and the Tauri 2 Windows shell in
`web/src-tauri` share the same UI and run on mock data by default. The shell
includes the Windows packaging targets, tray, and a notification permission bridge.
See [DESKTOP.md](DESKTOP.md) for build and runtime details. The FastAPI dashboard,
database-backed views and trading-event notifications below are planned work in
ROADMAP Phase 9. This specification covers the proposed data and deployment contracts.

Read §1–§3 for the shape, §5–§6 for the contract and pages, §15 for the build order.

---

## 1. Purpose and principles

The roadmap's v1 definition says the dashboard must be "the only touchpoint needed to answer *what is DaevAI doing right
now and why*" without reading logs or querying the database. The concrete questions it has to answer today:

1. Is the collector alive and is the data complete? (freshness, gaps, disk, memory, backfill progress)
2. What does the market data look like? (candles, funding, open interest, liquidations, mark vs last price)
3. How did a strategy do in a backtest, and can I trust the number? (metrics, equity, trades, assumptions)
4. What is the paper account doing right now? (equity, open positions, signals, outcomes, costs)
5. Later: what is risk doing, which models contribute to decisions, and can I stop everything?

Principles (these are requirements, not preferences):

- **Read-only first.** Phases F0–F3 have no way to change anything. Control actions (kill switch) are a separate,
  deliberately gated phase (§9).
- **Honest status.** From `MODELING.md` §9: the UI never claims more than is true. No "AI mode on" because a rule engine
  runs; fallbacks are labelled as fallbacks; every figure says where it came from (paper exchange vs candles; stored
  funding vs assumed funding; last price vs mark price).
- **Show staleness, never hide it.** Every panel shows the age of its data. A stale number is displayed as stale, not as
  current. A failed request shows an error, never a silently empty chart.
- **Cheap for the database.** The database is >100 GB and the collector writes to it continuously on a 2 GB machine.
  The UI must never be able to hurt collection (§5.1, §13).
- **No secrets in the browser.** The browser never sees Binance keys, database credentials or anything from `.env`.
- **Simple to use.** A first-time visitor understands each page in seconds, without jargon or training. §20 makes this
  concrete and is binding on every page.
- **Boring technology.** Mainstream, well-documented tools you can debug at 2 a.m.

Non-goals (v1): trading from the UI (placing/modifying orders), a public website, multi-user accounts, a mobile app,
and strategy editing in the browser. The React dashboard remains usable in a browser; an optional Tauri desktop shell
packages the same UI as a native Windows workstation. See [`DESKTOP.md`](DESKTOP.md). This shell does not change the
backend or execute trades.

---

## 2. Decisions recorded here (change them in this file, not silently in code)

| # | Decision | Why |
|---|---|---|
| D1 | Two directories: **`dashboard/`** = Python FastAPI backend (read-only API), **`web/`** = React frontend. | The README already reserves `dashboard/` for FastAPI + React; splitting makes each deployable and testable alone. `dashboard/__init__.py` exists today and stays the backend package. |
| D2 | The API is a **separate process** from the collector (`main.py`). | A UI bug, slow query or restart must never interrupt data collection. |
| D3 | The API connects with a **read-only Postgres role** (`daevai_ro`). | Even a bug or a stolen session cannot write or delete data. |
| D4 | v1 live updates use **polling** (1–5 s depending on panel), upgradeable to Server-Sent Events later. | Simplest thing that works across a process boundary; no changes to the collector. |
| D5 | **React 19 + TypeScript + Vite.** | Matches the README; fastest dev loop; static build output. |
| D6 | Access in F0–F3 is by **SSH tunnel only**; the server exposes no new public port. | Zero attack surface while there is no authentication. Real auth arrives before any public exposure (§8). |
| D7 | Money and quantities cross the API as **strings** (Decimal), times as **UTC epoch milliseconds**. | Avoids float rounding and timezone bugs; matches the database. |
| D8 | Types for the frontend are **generated from the API's OpenAPI schema**. | One source of truth; a backend change that breaks the UI fails the build. |

Open questions the owner must answer are collected in §17.

---

## 3. Architecture

```
                         AWS server (Mumbai, t4g.small, 2 GB)                       your laptop
 ┌───────────────────────────────────────────────────────────────┐             ┌────────────────┐
 │  daevai.service  (main.py)  ──writes──►  PostgreSQL 16        │             │  browser       │
 │   collector, storage, paper trader        ▲  (114 GB, local)  │             │  http://       │
 │                                           │ read-only role    │   SSH       │  localhost:8000│
 │  daevai-api.service (dashboard/)  ────────┘                   │◄══tunnel═══►│                │
 │   FastAPI on 127.0.0.1:8000, serves /api/v1 and web/dist      │             └────────────────┘
 └───────────────────────────────────────────────────────────────┘
```

- **Collector / paper trader** (existing): unchanged. Writes candles, funding, mark prices, signals, outcomes,
  `paper_state`, run heartbeats.
- **Dashboard API** (`dashboard/`, new): stateless, read-only, binds to `127.0.0.1` only. Reads Postgres, reads report
  files (backtests, §16), reads host metrics (`psutil`, `systemctl`). Also serves the built frontend as static files, so
  there is **one** process and **one** port to tunnel.
- **Web app** (`web/`, new): a single-page app. In development it runs on Vite's dev server and proxies `/api` to the
  API; in production it is the static `web/dist` folder served by the API.

The diagram shows the planned server-hosted API topology. Once the API exists,
the browser or Tauri shell can instead talk to an API bound to loopback on the
laptop. Hosting it locally moves the API process and UI resource use off the
collector instance. With a remote database tunnel, PostgreSQL still performs the
queries on the server and uses its CPU, memory, disk I/O and connections. Apply the
same read-only role, bounded queries, timeouts and polling limits in both setups.
A local database copy keeps the query load local and has the freshness of that copy.

### 3.1 Process and resource budget (server)

| Item | Budget |
|---|---|
| API memory | ≤ 150 MB resident (1 uvicorn worker) |
| API CPU | idle ≈ 0; bursts only while a page is open |
| DB connections | ≤ 4 (pool), `statement_timeout = 5 s`, `default_transaction_read_only = on` |
| Frontend on the server | static files only; **no Node on the server** (build on the laptop) |
| Disk | `web/dist` ≈ a few MB |

The server already runs the collector, Postgres and (until the backfill ends) a backfill. The API is deliberately
light. Do not install Node, a bundler or heavy dependencies on the server.

### 3.2 Live-update strategy

The API process cannot subscribe to the collector's in-memory event bus. It therefore reads state from Postgres:

- Market data tables are written continuously, so "latest" is a cheap indexed query.
- `mark_prices` may be thinned by the collector (`MARK_PRICE_SAMPLE_SECONDS`; 0 stores every update), which is fine for a dashboard.
- Paper state comes from `paper_state` (saved after every change), `signals` and `signal_outcomes`.
- Polling intervals are per panel (§6). The client pauses polling when the tab is hidden and backs off after errors.
- Upgrade path (only if polling proves insufficient): Postgres `LISTEN/NOTIFY` from the collector → API → browser over
  Server-Sent Events. Not needed for v1.

---

## 4. Repository layout

```
dashboard/                    # Python backend package (exists, empty today)
  __init__.py
  app.py                      # FastAPI app factory, middleware, static mount, lifespan (DB pool)
  settings.py                 # DASHBOARD_* env settings (pydantic-settings)
  db.py                       # read-only engine/session, statement timeout, helpers
  schemas.py                  # Pydantic response models (the API contract; drives OpenAPI)
  routers/
    health.py                 # /health, /system
    data_health.py            # freshness, gaps, runs, backfill
    market.py                 # symbols, candles, funding, open interest, liquidations
    backtests.py              # report index and detail
    paper.py                  # account, positions, signals, outcomes, funnel
    risk.py                   # (later) limits, exposure
    models.py                 # (later) model status
    control.py                # (later, §9) kill switch; absent until F5
  services/                   # query logic, kept out of routers so it is unit-testable
  security.py                 # (F4) auth/session, CSRF, rate limit
web/                          # React frontend (new)
  src-tauri/                  # optional Tauri 2 desktop host and Windows bundling config
  package.json  tsconfig.json  vite.config.ts  index.html  .env.example
  src/
    main.tsx  App.tsx  routes.tsx
    api/                      # client.ts, queries (TanStack Query hooks), generated/ (OpenAPI types)
    components/               # shared UI: StatCard, StaleBadge, DataTable, Chart wrappers, Money, TimeStamp ...
    features/
      overview/  data-health/  market/  backtests/  paper/  risk/  models/  settings/
    lib/                      # format.ts (numbers/time), decimal.ts, theme.ts, config.ts
    mocks/                    # fixtures + mock server for development without a database
    styles/
  tests/                      # unit (Vitest) and end-to-end (Playwright)
deploy/
  daevai-api.service          # systemd unit for the API (added in F0)
  build_web.ps1               # Windows helper: build and copy web/dist (optional)
docs/FRONTEND.md             # this file
```

Both directories are top level, as the README shows. `tests/` (Python) gets `tests/test_dashboard_*.py` for the API.

---

## 5. Backend API contract

### 5.1 Conventions and query-safety rules

- Base path `/api/v1`. JSON only. Versioned so the UI and API can evolve separately.
- Times: UTC epoch **milliseconds** (integers). The UI formats them (UTC by default, IST toggle).
- Decimals (prices, quantities, PnL, fees): **strings**. The UI parses with a decimal library for arithmetic and only
  rounds for display (§7.5).
- Lists use **cursor pagination** (`limit` ≤ 500, `cursor`), never offsets over large tables.
- Errors: `{ "error": { "code": "...", "message": "..." } }` with the right HTTP status. 4xx for client errors, 503 when
  the database is unreachable or a query times out. The UI shows the message and a retry button.
- `Cache-Control` is set per endpoint (short TTLs for live panels, longer for static reference data). A small in-process
  TTL cache (5–30 s) protects the database from many open tabs.
- **Query safety (non-negotiable, because the DB is >100 GB and live):**
  1. Every query on `candles`, `trades`, `mark_prices`, `mark_price_klines`, `liquidations` has a mandatory **symbol and
     time window** and a **row cap**. Requests without them are rejected (422).
  2. **Never** query `trades` from the UI except bounded recent windows per symbol (≤ 1 hour, ≤ 5,000 rows).
  3. Chart endpoints **downsample on the server**: the client asks for a range and a target number of points; the
     server aggregates from the smallest timeframe that gives ≤ N points (e.g. 4h for a year, 1m for a day).
  4. `statement_timeout` 5 s and `default_transaction_read_only = on` on the role; `max rows` enforced in code too.
  5. No `SELECT count(*)` on big tables; use the catalog estimate (`pg_class.reltuples`) where a count is shown.
  6. The status endpoints reuse the cheap queries from `deploy/daevai-status.sh` (bounded `max(open_time_ms)` over the
     last 24 h, not full scans).

### 5.2 Endpoints

"Source" = where the data comes from. All are `GET` in v1.

**System and data health**

| Endpoint | Returns | Source |
|---|---|---|
| `/health` | API up, DB reachable, API version | trivial `SELECT 1` |
| `/system` | collector service state (`active`, restarts, since), memory/swap, disk used %, DB size, load | `systemctl show daevai`, `psutil`, `pg_database_size` (cached 30 s) |
| `/data/runs` | last N collector runs: network, environment, started, last heartbeat, ended, end_reason, "heartbeat age" | `collection_runs` |
| `/data/freshness` | per timeframe: latest closed candle open time and age; per stream: latest tick | bounded `max(open_time_ms)` per timeframe (last 24 h) |
| `/data/gaps` | stream disconnect periods (stream, started, ended, seconds, reason) in a window | `stream_gaps` |
| `/data/coverage` | per timeframe and symbol: first and last candle, expected vs stored count in a window (completeness %) | bounded aggregates; heavy, so cached and window-limited; same logic as `tools/audit_gaps.py` |
| `/data/tables` | per table size and estimated rows | `pg_total_relation_size`, `reltuples` (cached 5 min) |
| `/data/backfill` | stage list with START/DONE/FAILED times and current stage | parse `~/backfill.log` (path in settings); read-only |

**Market data**

| Endpoint | Returns | Source |
|---|---|---|
| `/market/symbols` | symbol, base/quote, contract type, status, underlying type, onboard/delivery dates, tradable flag, universe membership (`usdt-perp-crypto` rule from `backtest/universe.py`) | `symbols` |
| `/market/candles` | `symbol, timeframe, from, to, points` → OHLCV (+ taker-buy volume if present); downsampled | `candles` |
| `/market/mark-candles` | same shape, **mark price** OHLC | `mark_price_klines` |
| `/market/funding` | funding rate history (`funding_time_ms`, `funding_rate`, next time) | `funding_rates` |
| `/market/open-interest` | OI and OI value over time | `open_interest` |
| `/market/liquidations` | recent forced liquidations (side, price, qty, status), plus per-hour aggregates | `liquidations` (note: a lower-bound feed, Binance sends only the latest per symbol per second; UI must say so) |
| `/market/last-vs-mark` | latest last price vs mark/index and the basis | `candles` (1m) + `mark_prices` |
| `/market/movers` | top gainers/losers/volume over 1h/24h across the universe | bounded aggregate on 1h candles |

**Backtests** (§16 covers how results are stored)

| Endpoint | Returns | Source |
|---|---|---|
| `/backtests` | list of saved runs: id, created, strategy + params, timeframe, window, universe, headline metrics | report directory index |
| `/backtests/{id}` | full metrics, config and assumptions (fees, slippage, funding, universe, warm-up), buy-and-hold line | `metrics.json` |
| `/backtests/{id}/equity` | equity curve (downsampled) | `equity.csv` |
| `/backtests/{id}/trades` | paginated trades (symbol, side, entry/exit, reason, fees, funding, net PnL, R) | `trades.csv` |
| `/backtests/compare?ids=a,b` | side-by-side metrics + overlaid equity | as above |

**Paper trading**

| Endpoint | Returns | Source |
|---|---|---|
| `/paper/account` | balance, equity, used margin, free margin, unrealized PnL, realized PnL, fees paid, funding paid, drawdown, as-of time and **age** | `paper_state` (JSON ledger) + latest marks |
| `/paper/positions` | open positions: symbol, side, qty, entry, mark, leverage, margin, stop, target, liquidation price, unrealized PnL, bars held / max bars, opened time | `paper_state` + `mark_prices` |
| `/paper/signals` | recent signals with status (NEW / ORDERED / REJECTED / SKIPPED / LOST) and reason | `signals` |
| `/paper/outcomes` | closed trades/outcomes with `verification_source` (`paper_exchange` or `candles`), reason (TARGET/STOP/EXPIRED/LIQUIDATED/…), PnL, R multiple | `signal_outcomes` ⨝ `signals` |
| `/paper/funnel` | counts: signals → risk-approved → ordered → closed, and rejection reasons (position_open, max_positions, below_minimum_size, …) | `signals` aggregates |
| `/paper/summary` | win rate, average R, profit factor, expectancy, costs split (fees, funding, slippage proxy), by outcome reason and by symbol, over a window | `signal_outcomes` aggregates |
| `/paper/equity` | equity curve over time (needs a snapshot table, see §16.2) | snapshot table (new, F3) |
| `/paper/vs-backtest` | the same window run through the backtester vs paper results (parity check) | backtest report for the matching window |

**Risk, models, config (later phases)**

| Endpoint | Returns | Phase |
|---|---|---|
| `/risk/limits` | configured limits (risk per trade, leverage, max positions, later daily loss) and current usage | F4 |
| `/risk/exposure` | gross/net exposure, per-symbol and per-group | F4 |
| `/models` | each model: loaded / inactive / fallback, validation record, hash, whether it contributes to decisions | F6 |
| `/config` | the **non-secret** config summary (same data as `loaded_summary()`) | F0 |
| `/alerts` | recent alert events | F4 |

Responses and field names are defined by the Pydantic models in `dashboard/schemas.py`; the OpenAPI document at
`/api/v1/openapi.json` is the contract the frontend generates types from (D8).

---

## 6. Pages

Every page lists: purpose, data, refresh, contents, and states. Common to all pages: top bar with environment badge
(`LOCAL`/`PAPER`/`TESTNET`/`LIVE`), network (`mainnet`/`testnet`), global "data as of" clock, UTC/IST toggle, theme
toggle; left navigation; every panel has a title, a "last updated N s ago" badge, and loading / empty / error states.

### 6.1 Overview (home)

Purpose: the 10-second answer to "is everything OK?"

- **Status strip:** collector (active / down / restarting), last heartbeat age, API/DB reachable, paper trading
  (on/off), environment.
- **Data health summary:** freshness per timeframe (green if within 2 bars, amber 2–5, red beyond), open stream gaps in
  the last 24 h, last flush failures (from `/system`).
- **Machine:** memory (used/available, swap), disk % with trend, DB size. Thresholds: swap > 500 MB amber, disk > 85 % red.
- **Paper account card:** equity, today's change, open positions count, last signal time. Shows "paper trading is off"
  when `paper_state` is absent, not zeros.
- **Recent events:** last 20 of: run started/ended, stream gap, paper trade closed, signal rejected, backfill stage change.
- Refresh: 5 s for status, 15 s for the rest.

### 6.2 Data health

Purpose: replace `daevai-status` and `tools/audit_gaps.py` with a page.

- **Runs timeline:** each collector run as a bar from start to end/heartbeat, coloured by `end_reason`
  (clean / crashed / running); tooltip with host, version.
- **Freshness table:** per timeframe latest candle and lag, with sparkline of lag over the last 24 h.
- **Gaps:** stream gaps list and a timeline strip; click to see the affected window.
- **Coverage:** heatmap, symbols × days, cell = completeness % for a chosen timeframe (the audit_gaps result); click a
  cell to list the missing bars. Window-limited and cached (§5.1).
- **Backfill progress:** stage list from the log (candles 4h → 1h → mark price 1h → … ), current stage, elapsed, ETA
  derived from past stage durations, and a banner "backfill running" while active.
- **Storage:** table sizes (bar chart), growth per day (derived from stored snapshots, F1 adds a daily size snapshot),
  disk projection to 85 %.
- Refresh: 10 s (freshness/runs), on demand (coverage).

### 6.3 Market explorer

Purpose: look at the data the models will learn from.

- **Symbol picker:** search, filter by universe (`all` / `usdt-perp-crypto`), status; shows delisted symbols labelled.
- **Price chart:** candlesticks (last price) with volume; toggle overlay of **mark-price** candles and the
  last-vs-mark basis; timeframe selector 1m/5m/15m/1h/4h; range selector 1d … 1y; crosshair with OHLCV; optional EMA 12/26
  overlay so the baseline strategy's inputs are visible.
- **Panels under the chart (time-aligned):** funding rate (with next funding time), open interest, taker-buy ratio,
  liquidations (bars by side, with the "lower bound" note).
- **Markers:** paper/backtest trade entries and exits can be overlaid when a run is selected (F3).
- **Movers table:** top by 1h/24h change and volume; click to open the chart.
- Refresh: the latest candle every 5 s when viewing 1m–1h; history is fetched once per range.

### 6.4 Backtests

Purpose: inspect results with all assumptions visible.

- **Runs list:** sortable table (strategy, timeframe, window, universe, return, max drawdown, Sharpe, win rate,
  profit factor, trades, **buy-and-hold** return). A badge marks runs made before the Nov 15 target-gap change.
- **Run detail:**
  - Headline metrics and the **assumptions block**: fees, slippage, funding (stored vs assumed share), leverage,
    risk per trade, max positions, warm-up bars, universe, intrabar ordering, fill rules, and the "Known limits" list from
    `docs/BACKTESTING.md`.
  - **Equity curve** with drawdown underneath, and the buy-and-hold line.
  - **Cost breakdown:** gross PnL vs fees vs funding vs slippage ("costs decide" is the lesson of the baseline).
  - **Break-even panel:** required win rate for the observed payoff ratio vs actual win rate.
  - **Distributions:** R multiple histogram, trade duration, PnL by symbol, by weekday/hour, by exit reason.
  - **Trades table:** paginated, filter by symbol/side/reason; click a trade to see it on the market chart.
- **Compare:** two or more runs side by side (the zero-cost vs with-cost comparison that proved "no gross edge").
- Read-only: running a backtest stays a CLI action (`tools/run_backtest.py`); the UI lists what it wrote (§16).

### 6.5 Paper trading

Purpose: watch the simulated account and judge the plumbing and (later) the strategy.

- **Account header:** equity, balance, free/used margin, unrealized and realized PnL, fees, funding, max drawdown,
  "state saved N s ago". A red banner if the paper service reports a failing state save (health from the service).
- **Open positions table:** as in §5.2, with distance-to-stop, distance-to-target and distance-to-liquidation, a small
  progress bar, bars held vs expiry.
- **Equity curve** with trade markers.
- **Signal pipeline (funnel):** signals → approved → ordered → closed, with the rejection reasons as a bar chart.
  This answers "why didn't it trade?" without reading logs.
- **Signals table:** every signal with status and reason; `LOST` (lost in a restart) and `REJECTED` are filterable.
- **Outcomes table + summary:** by exit reason, win rate, average R, profit factor, expectancy; **verification source
  badge** on every row (`paper_exchange` = traded in simulation; `candles` = scored from price history only, R multiple
  only, no PnL).
- **Paper vs backtest:** the same window through the backtester next to paper results; a difference beyond the documented
  tolerances is flagged (it points to a bug, not to the market).
- **Health:** whether the service is running, last candle processed, last mark price update seen.
- Refresh: 3 s for positions and header, 15 s for tables.

### 6.6 Risk (arrives with Phase 5)

Configured limits vs current usage (risk per trade, leverage, max positions, max daily loss, per-group exposure),
exposure charts, breach history, circuit-breaker state. Read-only until §9.

### 6.7 Models (arrives with Phase 7–8)

A table of models with the honest status from `MODELING.md` §9: loaded / inactive / fallback, validation record,
integrity hash, "contributes to decisions: yes/no". Feature manifest viewer, prediction vs outcome calibration plots,
shadow-mode comparison against the live model. The UI **must not** show an "AI" indicator unless a model is actually
contributing.

### 6.8 Settings / About

Read-only: non-secret config summary (`/config`), versions (API, code version from `collection_runs`), database
migration revision, environment. Client-side preferences only: timezone (UTC/IST), theme, density, default symbol and
timeframe (stored in `localStorage`, wrapped in try/catch).

### 6.9 Alerts (arrives with Phase 9's alerting item)

A feed of alert events (execution errors, risk breaches, disconnects, stale data) and the Telegram/Discord delivery
status. Acknowledge buttons come only with the control phase.

---

## 7. Frontend technical design

### 7.1 Stack

| Concern | Choice |
|---|---|
| Language / build | TypeScript (strict), Vite |
| UI framework | React 19 |
| Routing | React Router (nested routes, lazy-loaded per feature) |
| Server state | TanStack Query (polling, caching, retries, background refresh) |
| Client state | React state + a small store (Zustand) only for UI preferences |
| Styling | Tailwind CSS with design tokens (CSS variables) for light/dark themes |
| Components | headless primitives (Radix UI) for tables, dialogs, tabs, tooltips; own thin wrappers |
| Tables | TanStack Table (sorting, filtering, virtualization via TanStack Virtual for long lists) |
| Charts | **TradingView Lightweight Charts** for candlesticks/time series (fast, small); **uPlot** or Recharts for histograms, bars, equity (choose one in F0 and stay with it) |
| Decimal math | a decimal library (`decimal.js`) for any arithmetic on string decimals |
| Runtime validation | `zod` on API responses (defence against a backend/frontend mismatch) |
| API types | `openapi-typescript` generated from `/api/v1/openapi.json` (D8) |
| Lint / format | ESLint (typescript-eslint, react-hooks, jsx-a11y), Prettier |
| Unit tests | Vitest + Testing Library |
| E2E tests | Playwright (against the mock server) |
| Package manager | npm (Node 20 or 22 LTS); lockfile committed |

### 7.2 Data fetching

- One typed client (`api/client.ts`); every call validated with zod and tagged with the endpoint name for error reports.
- Query keys are `[endpoint, params]`. Polling via `refetchInterval` per panel (§6); `refetchIntervalInBackground: false`.
- Retries: 2 with exponential backoff for idempotent GETs; on repeated failure the panel shows an error state and the
  top bar shows "API unreachable" once.
- The "data as of" time comes from the **server's** response (`asOfMs`), not the browser clock; the UI shows the
  difference to browser time if it exceeds 2 s (clock-skew warning).

### 7.3 Charts

- Candles from `/market/candles` (server-downsampled). The chart never loads more than ~5,000 points; zooming out asks
  the server for a coarser timeframe, zooming in for a finer one.
- Time axis is UTC with an IST option; crosshair and tooltip always show the exact bar open time in UTC.
- Series colours must not rely on red/green alone (shape, labels and a colour-blind-safe palette are required, §7.7).
- Large histograms and heatmaps are drawn on canvas, not SVG.

### 7.4 Time

- All timestamps are UTC ms from the API. One `formatTime(ms, mode)` function, used everywhere. UI shows relative age
  ("12 s ago") with the absolute time in a tooltip.
- Candle bars are labelled by **open time**; "closed" status is explicit for the newest bar.

### 7.5 Numbers and money

- Prices: keep the symbol's tick-size precision (from `/market/symbols`); never show more or fewer decimals than the
  exchange does. Quantities: lot-size precision.
- Money: 2 decimals for USDT equity/PnL, 4–6 for tiny fees; thousands separators; explicit sign on PnL; units always
  shown (USDT, %, R).
- Percentages and ratios: say what they are relative to ("of equity", "of margin").
- No floating-point accumulation in the UI: sums and averages of money are computed on the server or with `decimal.js`.
- Missing values show "—" with a tooltip reason, never `0`, `NaN` or `null`.

### 7.6 Theming

Dark is the default (long sessions, monitoring); light is available. Tokens are CSS variables; charts read them so they
follow the theme. Respect `prefers-color-scheme` on first load, then the saved preference.

### 7.7 Accessibility

- Keyboard reachable everywhere; visible focus; tables navigable by keyboard; dialogs trap focus.
- Colour is never the only carrier of meaning (status badges have text/icons; charts have patterns/labels).
- Contrast ≥ WCAG AA. `jsx-a11y` lint rules enforced in CI.
- Charts get a text alternative: a "view as table" toggle for the data shown.

### 7.8 Responsive behaviour

Desktop-first, but every page must be usable on a phone for **monitoring** (Overview, Data health, Paper): single
column, collapsible navigation, tables become cards or scroll horizontally inside their container (no horizontal page
scroll), touch targets ≥ 40 px. Heavy analysis pages (Backtests detail, Market explorer) may be desktop-optimised but
must not break on small screens.

### 7.9 Error handling and states

- Each panel has four states: loading (skeleton, not spinner-only), empty (says *why* it is empty), error (message +
  retry), stale (data older than its threshold: amber badge with age).
- A top-level error boundary per route; an unhandled error shows a recoverable message and logs to the console and, in
  production, to `POST /api/v1/client-log` (rate-limited, F1).
- Network offline or API restart: banner "reconnecting…", automatic recovery.

### 7.10 Configuration

`web/.env.example`: `VITE_API_BASE=/api/v1` (relative, so the tunnel and the production build need no change),
`VITE_MOCK=false`. No secrets ever live in `VITE_*` variables (they are public in the bundle).

---

## 8. Security

Threat model: a single owner, the server holds exchange-related data and (later) trading keys. The dashboard must never
be the weak point.

| Phase | Access model | Controls |
|---|---|---|
| F0–F3 | **SSH tunnel only.** API binds `127.0.0.1`; the AWS security group gets **no new inbound rule**. | read-only DB role; no auth needed because only an SSH-authenticated user can reach it; CORS disabled (same origin); no write endpoints exist |
| F4+ (before any public exposure) | Authenticated access | see below |

Requirements before the API is ever reachable from the internet (or before any control action exists):

1. **TLS** (a reverse proxy such as Caddy with automatic certificates, or a private network such as Tailscale/WireGuard
   instead of public exposure — preferred for a single user).
2. **Authentication:** single owner account, strong password plus TOTP (or the private-network option above). Session in an
   `HttpOnly`, `Secure`, `SameSite=Strict` cookie; short idle timeout; rate-limited login with lockout.
3. **CSRF protection** on every non-GET route; strict `Content-Security-Policy` (no inline scripts, no third-party
   origins), `X-Content-Type-Options`, `Referrer-Policy`, `frame-ancestors 'none'`.
4. **Authorisation tiers:** *viewer* (everything read-only) vs *operator* (control actions, §9). Operator actions require
   re-authentication (password/TOTP) within the last few minutes.
5. **Audit log:** every authenticated request that changes anything (and every login) is written to an append-only table
   with time, user, source IP and action.
6. **Least privilege:** the API's Postgres role is read-only. It has no access to `.env`, Binance keys or the execution
   config. It runs as its own system user under systemd with `NoNewPrivileges`, `ProtectSystem=strict`,
   `PrivateTmp`, read-only access to the report directory and the backfill log only.
7. **Input validation** (Pydantic) on every parameter; whitelist symbol and timeframe values; no string-built SQL.
8. **Dependencies:** lockfiles committed; `npm audit` and `pip-audit` in CI; Dependabot or a monthly manual bump.
9. **No secrets in the bundle or in logs.** Log request metadata, never headers or bodies that could hold credentials.

The existing rule stands: Binance API keys exist only inside the execution scope (`docs/ARCHITECTURE.md` §9). The
dashboard process never loads them.

---

## 9. Control actions and the kill switch (later, F5)

Not built until Phase 6 (live execution) exists and the owner decides. Requirements are recorded now so nothing is
designed in a way that blocks them.

- The **kill switch** ("flatten everything and stop trading") must work **even if the dashboard, the API or another
  service is degraded** (ARCHITECTURE §8). Therefore the UI button is only a *convenience front-end* for a path that also
  exists independently (a CLI command and an on-server script).
- The API cannot call into the trading process directly (separate process). Two candidate designs (decision D9 in §17):
  1. a `control_commands` table that the trading process polls every second (simple, auditable, survives restarts);
  2. a loopback-only admin socket/endpoint inside the trading process that the API calls.
  Either way the command is **idempotent**, recorded before it is acted on, and acknowledged by the trading process.
- UI behaviour: red button in a dedicated "Control" area (not on Overview), confirmation dialog stating exactly what
  will happen (open positions listed), typed confirmation ("FLATTEN"), re-authentication, then a live status of the
  command (requested → acknowledged → positions closing → done / failed). Every step audited.
- Other control candidates (each opt-in, each audited): pause/resume new entries, change `max_positions` or risk per trade
  within hard-coded bounds, enable/disable a strategy. **Never** in scope: editing code, arbitrary orders, withdrawing.
- The paper kill switch (`flatten_all` on the paper exchange) can be exposed first, as a safe rehearsal of the whole path.

---

## 10. Development workflow (Windows, PowerShell)

Prerequisites: Node 20 or 22 LTS, and the project's existing Python environment.
Run `npm install` and `npm run dev` in `web` for browser mock mode, or follow
[DESKTOP.md](DESKTOP.md) for the Tauri development command. With mock mode disabled,
Tauri defaults to `http://127.0.0.1:8000/api/v1` and uses `VITE_API_BASE` if set.
The API commands and database modes below apply once the backend is implemented.

```
# one time
cd C:\Users\LENOVO\Documents\BigPicture\DaevAI\web
npm install

# terminal 1: API against the LOCAL database (the 24 h dump of Nov 5-6)
cd C:\Users\LENOVO\Documents\BigPicture\DaevAI
python -m uvicorn dashboard.app:create_app --factory --port 8000 --reload

# terminal 2: frontend dev server (proxies /api to :8000)
cd web
npm run dev          # http://localhost:5173
```

Three data modes, switchable without code changes:

1. **Mock mode** (`VITE_MOCK=true`): the frontend serves fixtures from `src/mocks/` — no backend, no database. Used for
   UI work, Playwright tests and screenshots. Fixtures must include the awkward cases: stale data, empty tables, a
   failed request, huge symbol lists, a `LOST` signal, a run with `crashed` end reason.
2. **Local database mode:** the API reads your local Postgres. Only Nov 5–6 data exists, so "freshness" will show as
   stale (correct behaviour, useful for testing that state).
3. **Remote database mode (read-only):** with an approved tunnel for PostgreSQL,
   point `DASHBOARD_DATABASE_URL` at the local forwarded port as `daevai_ro`.
   The API runs locally and the queries still execute on the server. Keep sessions
   short and queries bounded (§5.1).

Backend tests need no browser: `pytest tests/test_dashboard_*.py`. Frontend: `npm run lint`, `npm run typecheck`,
`npm test`, `npm run e2e`.

Regenerating API types after a backend change: `npm run gen:api` (reads the running API's OpenAPI JSON, writes
`src/api/generated/`); CI fails if the generated files are out of date.

---

## 11. Build and deployment

This section describes the planned server-hosted API. See [DESKTOP.md](DESKTOP.md)
for the existing Windows build.

One-time server setup (done once, by a script in `deploy/`):

1. Create the read-only role: `CREATE ROLE daevai_ro LOGIN PASSWORD '…'; GRANT CONNECT ON DATABASE daevai TO daevai_ro;
   GRANT USAGE ON SCHEMA public TO daevai_ro; GRANT SELECT ON ALL TABLES IN SCHEMA public TO daevai_ro;
   ALTER DEFAULT PRIVILEGES … GRANT SELECT …; ALTER ROLE daevai_ro SET default_transaction_read_only = on;
   ALTER ROLE daevai_ro SET statement_timeout = '5s';`
   (The paper tables are new, so the default-privileges line matters: future tables stay readable.)
2. Install the API dependencies into the existing virtualenv (FastAPI and uvicorn are already in `requirements.txt`;
   the collector's slim `deploy/requirements-collector.txt` does not include them, so add a small
   `deploy/requirements-dashboard.txt`).
3. Install `deploy/daevai-api.service` (systemd): runs `uvicorn dashboard.app:create_app --factory --host 127.0.0.1
   --port 8000 --workers 1`, `Restart=on-failure`, `MemoryMax=200M`, `Nice=10`, its own user, hardening flags (§8.6).
4. Add `daevai-status` lines for the API unit.

Each release:

```
cd web
npm ci
npm run lint && npm run typecheck && npm test
npm run build                      # -> web/dist
# copy web/dist and dashboard/ to the server, restart only the API:
scp -i <key> -r dist ubuntu@3.107.162.62:~/DaevAI/web/
sudo systemctl restart daevai-api   # the collector is untouched
```

Use it from your laptop: `ssh -i <key> -L 8000:localhost:8000 ubuntu@3.107.162.62`, then open
`http://localhost:8000`.

Rules: never restart `daevai.service` for a dashboard change; the API can be restarted any time. Roll back by keeping
the previous `web/dist` as `dist.prev`. Versions: the API reports its version and git revision at `/health`; the UI
footer shows both and warns when they differ (a stale browser cache).

---

## 12. Testing strategy

| Layer | What | Tool |
|---|---|---|
| API unit | each service function against a throwaway Postgres (same pattern as the existing DB tests, behind `DAEVAI_RUN_DB_TESTS=1`) | pytest |
| API contract | OpenAPI snapshot test; every endpoint rejects unbounded queries (422); read-only role cannot write | pytest |
| API safety | statement timeout enforced; row caps enforced; no endpoint touches `trades` unbounded | pytest |
| Frontend unit | formatters (numbers, time, decimals), reducers, status thresholds | Vitest |
| Component | tables, stale badge, empty/error states, chart wrappers (render without crashing for empty/huge input) | Testing Library |
| E2E | main flows against the mock server: Overview, Data health, Market chart, Backtest detail, Paper page, theme/timezone toggles | Playwright |
| Visual | screenshots of key pages in light/dark and phone width (reviewed manually at first) | Playwright |
| Accessibility | axe checks in E2E | `@axe-core/playwright` |
| Parity | UI numbers equal the CLI report for the same run (`tools/run_backtest.py` vs `/backtests/{id}`) | pytest |

CI (when a CI service is added): Python lint/type/tests, frontend lint/typecheck/unit/e2e, `npm audit`, `pip-audit`,
generated-types-up-to-date check.

Definition of done for any page: has loading/empty/error/stale states, works in dark and light, works at phone width,
has a fixture for each state, passes axe, and its numbers are tested against a known case.

---

## 13. Performance and reliability

- Budgets: first load ≤ 300 KB gzipped JS for the shell (route-level code splitting; charts load lazily); interaction
  latency ≤ 100 ms; typical API response ≤ 300 ms, hard cap 5 s (statement timeout).
- A page's total polling load is bounded (≤ 6 requests/s per open tab); hidden tabs stop polling.
- Cache layers: HTTP cache headers, in-process TTL cache, TanStack Query cache. Expensive endpoints (coverage, tables,
  movers) are computed at most once per TTL regardless of how many tabs are open.
- If the database is slow, the API sheds load: it returns 503 with `Retry-After` rather than queueing. The collector is
  never affected (separate role and pool; the API pool is capped at 4).
- Heavy analytical work (coverage heatmaps over a year of 1m data) is precomputed by a small scheduled job into a summary
  table (F1) instead of being scanned on demand.
- The API's own health is monitored: `/health` is probed by `daevai-status`, and a down API never affects the collector.

---

## 14. Observability

- API: structured logs (the project already uses structlog) with request id, route, duration, row count, cache hit;
  slow-query log above 1 s; counters exposed on `/system` (requests, errors, p95 latency).
- Frontend: console errors in development; in production `POST /api/v1/client-log` (rate-limited) records unhandled
  errors with route, build version and a stack trace.
- A "Diagnostics" drawer in Settings shows API version, build time, last request timings and the last errors seen by this
  browser — the first place to look when something seems wrong.

---

## 15. Build order (phases)

These map onto ROADMAP Phase 9 and run alongside the other phases; each ends in something usable.

| Phase | Deliverable | Needs | Exit criteria |
|---|---|---|---|
| **F0 Skeleton** | `dashboard/` FastAPI app (`/health`, `/system`, `/config`), `web/` scaffold (Vite, routing, theme, API client, generated types, mock mode), systemd unit, read-only role script | nothing new | Overview shows real service/machine status through an SSH tunnel; mock mode renders; CI-style checks pass |
| **F1 Data health** | runs, freshness, gaps, tables, backfill progress, coverage (with summary table) | Phase 2 data | Data-health page replaces `daevai-status` and `audit_gaps` for day-to-day use |
| **F2 Market explorer** | symbols, candles (server-downsampled), mark candles, funding, OI, liquidations, last-vs-mark | F1 | any symbol/timeframe/range chart loads in < 1 s without stressing the DB |
| **F3 Backtests** | report index and viewer, compare, assumptions block, cost breakdown (§16.1) | Phase 3 outputs | the Nov 14 baseline (4h, 1h) is viewable with its assumptions and matches the CLI numbers |
| **F4 Paper trading** | account, positions, signals funnel, outcomes, equity snapshots (§16.2), paper-vs-backtest | Phase 4 running on the server | after a multi-day paper run, every question in §1.4 is answered on one page |
| **F5 Auth, alerts, risk** | TLS or private network, login + TOTP, audit log, alert feed (Telegram/Discord), risk limits page | Phase 5 | safe to reach from outside the tunnel; breaches and disconnects raise alerts |
| **F6 Control** | kill switch and other gated actions (§9) | Phase 6 | kill switch tested end-to-end, also with the API down (CLI path) |
| **F7 Models** | honest model status, calibration, shadow mode | Phase 7–8 | no "AI" claim without a contributing model |

Suggested first slice (about the smallest thing that is useful): **F0 + the Paper page's header and positions + Data
health freshness**, because the paper run is the next real event and the collector is already live.

---

## 16. Supporting data the frontend needs

### 16.1 Backtest results

`tools/run_backtest.py --out DIR` writes `manifest.json`, `metrics.json`,
`coverage.json`, `trades.csv` and `equity.csv`. The viewer needs a stable home and an index:

- Convention: `reports/backtests/<YYYYMMDD-HHMMSS>_<strategy>_<timeframe>/` (path configurable via
  `DASHBOARD_REPORTS_DIR`). Read the run parameters and code revision from `manifest.json`.
- The API builds the index by scanning the folder (cached) and validates each `metrics.json` against a schema; invalid
  folders are listed as "unreadable" rather than hidden.
- Later (optional): a `backtest_runs` table so results are queryable together with paper results.
- Label reports without recorded engine provenance as legacy and show the recorded revision when it is available.

### 16.2 Paper equity history

`paper_state` holds only the latest ledger, so an equity *curve* needs history. Add (F4) a tiny table
`paper_equity_snapshots(ts_ms PK, equity, balance, used_margin, unrealized, open_positions)` written by the paper
service once a minute (and on every fill). It is a few rows per minute — negligible — and it is also useful for
drawdown and the paper-vs-backtest comparison.

### 16.3 Daily size/coverage summaries

A small scheduled job (systemd timer, daily) writes `db_size_daily` (table sizes) and `coverage_daily` (per symbol,
timeframe, day: stored vs expected bars). This makes the Storage and Coverage panels instant and keeps dashboard queries
off the big tables.

### 16.4 Collector facts not in the database today

Service state and flush-failure counts currently come from `systemctl`/`journalctl`. The API reads `systemctl show` (cheap)
and exposes counts from a small periodic status file or table written by the collector once its health logger runs
(`daevai.health_check` already fires periodically). A tiny `service_status` row (service name, healthy, detail, ts) written
by the health logger would remove log parsing entirely. Optional improvement, not a blocker for F0.

---

## 17. Decisions and answers needed from the owner

| # | Question | Default if unanswered |
|---|---|---|
| D9 | Kill-switch transport: `control_commands` table (recommended) or loopback admin endpoint? | table, decided at F6 |
| D10 | Remote access: SSH tunnel only for now, then **Tailscale/WireGuard** (recommended) or public HTTPS + login? | tunnel now; private network at F5 |
| D11 | Is mobile *monitoring* needed from day one? | yes (responsive layout in F0) |
| D12 | Chart libraries: Lightweight Charts + uPlot (recommended, small and fast) or Lightweight Charts + Recharts (easier to style)? | Lightweight Charts + uPlot |
| D13 | OK to add `reports/` (backtest outputs) and a `daevai_ro` DB role? | yes |
| D14 | Do you want the backend API to also be usable by future tools (e.g. alerts, research notebooks)? That would argue for keeping it stable and documented from the start. | yes, versioned `/api/v1` |
| D15 | Telegram or Discord for alerts first? | Telegram |

---

## 18. Glossary of data meanings the UI must get right

- **Last price vs mark price:** `candles`/`trades` carry last traded price; `mark_prices`/`mark_price_klines` carry mark
  price (used by Binance for liquidation and unrealized PnL). They are separate series; the UI always says which one a
  chart shows.
- **Closed vs forming candle:** only closed candles are stored for strategy use; the newest bar in a live chart is marked
  "forming".
- **Funding:** stored rates are real; where none is stored the backtester *assumes* a rate (the UI shows the share of
  assumed funding on each run).
- **Liquidation feed:** a lower-bound snapshot (Binance sends the latest per symbol per second); gaps in that stream are
  unknown data and are listed in `stream_gaps`.
- **`verification_source`:** `paper_exchange` = the paper exchange executed it (PnL, fees, funding are simulated numbers
  with costs); `candles` = scored from price history only (R multiple only).
- **Signal status:** NEW (recorded), ORDERED (sent to the exchange), REJECTED (risk or exchange refused, reason given),
  SKIPPED (not acted on, e.g. position already open), LOST (was ORDERED but the order vanished in a restart).
- **Outcome reason:** TARGET, STOP, EXPIRED (closed after `max_bars`), LIQUIDATED, MANUAL, KILL_SWITCH; candle scoring
  adds NO_ENTRY.
- **R multiple:** profit or loss divided by the initial risk (distance to stop × quantity).
- **Environment:** `local → paper → testnet → live`; the UI shows it permanently and a `LIVE` environment uses a
  distinct, unmissable colour and requires extra confirmation for any control action.

---

## 19. Design notes from reference material and mockups

Two mockups and one reference write-up (another project's trading-terminal frontend) were reviewed. This section records
what is adopted, what is deliberately not, and the corrections to the mockups. The mockups are visual references only;
this spec wins wherever they differ.

### 19.1 Adopted from the reference write-up

| Idea | How it applies here |
|---|---|
| Query defaults: data fresh 10 s, cache 5 min, **no retry on permanent 4xx**, one retry otherwise, **no refetch on window focus** | Set once in the `QueryClient` (F0). A dashboard should not re-query the database because a tab got focus. |
| Runtime validation (Zod) of key responses | Already §7.1; applies to every endpoint, not only the important ones. |
| **Stale flag:** a price with no fresh update for N seconds is shown as stale, never as live | "Live" is derived from **data freshness**, not from the browser being connected. Mark-price staleness threshold: 3× the sampling interval (default 30 s). The Overview's live dot follows this. |
| Separate connection indicators per data path | Collector heartbeat, API reachability and data freshness are three separate indicators; none implies another. |
| Hold a neutral splash until the backend's status has arrived | The environment badge and any account figure render only after `/system` and `/config` answer, so the UI can never flash a default (for example "PAPER") before the truth is known. |
| Chart-data hygiene: sort, drop duplicate times, drop non-positive or malformed OHLC | Applied in the chart data layer. **Not adopted:** clamping extreme wicks toward the candle body. In a research platform that silently alters data. Suspicious bars are instead *flagged* with a marker and shown as stored. |
| Command palette (Cmd/Ctrl+K, type-to-search symbols and pages) | Added to the Market explorer and global navigation (also in mockup 2). |
| Lazy-load heavy panels; manual vendor chunks; error boundary per panel | Already §7 and §13; the per-panel boundary is now explicit: one failing panel never blanks the page. |
| Tests for stale-state behaviour | Added to the component tests (§12): a panel with old data must render the stale state. |
| Batch high-frequency events before rendering | Not needed with polling. If SSE is added later (§3.2), events are coalesced and flushed on `requestAnimationFrame`. |
| Soft-fail for optional data sources | Adopted with one change: an unavailable optional panel shows an explicit **"unavailable"** state with the reason, never a silent empty chart or a zero. |

### 19.2 Deliberately not adopted

- **Credentials in browser storage** (saved PIN, mobile number, admin token read from `localStorage`). Never. Our access is
  a server-side session cookie (`HttpOnly`) and, before auth exists, the SSH tunnel. The browser holds display
  preferences only.
- **Broker/exchange connection and authorization flows in the UI**, and manual order entry. Keys live only in the
  execution scope; trading actions arrive only with the control phase (§9).
- **Single-screen, panel-driven navigation.** DaevAI needs real routes (deep links, browser back button, a URL per
  symbol/run), because pages such as Data health and Backtests are long-lived views, not overlays.
- **PWA.** Deferred. Browser access and the existing Tauri shell are documented above.
- **Web Worker tick pipeline.** Our rates (sampled mark prices, one-minute bars) do not need it.
- **"Dynamic island" style notifications.** Cosmetic; alerts use the plain feed and bell in §6.9.

### 19.3 Corrections to the mockups

Mockup 1 (monitoring overview) is the basis for the **Overview** page; mockup 2 (chart-first terminal) is the basis for
the **Market explorer** page. Changes required:

1. The environment badge is **read-only** (shows what the backend is running); it is never a switch.
2. The paper equity sparkline is real equity history (needs `paper_equity_snapshots`, §16.2); with no trades it is flat.
3. Freshness tiles cover only stored timeframes (1m, 5m, 15m, 1h, 4h). A 1D view, if wanted, is derived on the server from
   1h candles and labelled as derived. Tile colour depends on **missed bars**, not on raw seconds.
4. Every chart states symbol, timeframe and price type (last or mark), for example "BTCUSDT · 1h · last price".
5. Percent changes state their period (24 h) and prices use the symbol's tick precision, with a consistent currency format.
6. Severity colours: amber for warnings, red only for failures, always with a text or icon label.
7. System resources include swap (the early warning on the 2 GB server) and the backfill state when it is running.
8. The logo's red dot and the green "Live" dot have defined meanings: "active alert" and "data fresh".
9. No user menu or avatar until authentication exists (F5).
10. Remove from mockup 2: "New Trade", exchange "Connect", the "AI strategies" wording, invented strategy names with
    green return sparklines, play/pause on strategies, and "Strategy Builder". The Active Strategies panel shows the real
    strategy (EMA cross), its status ("running in paper"), and R/PnL **with the trade count behind it**.
11. One status area, not three "System Online / Operational / All systems online" labels.
12. Navigation set: Overview, Data health, Market explorer, Backtests, Paper trading, Risk, Models, Settings. Later:
    Alerts. (Mockup 2's "Execution" arrives with Phase 6; "Research lab" is covered by Backtests until it needs its own page.)


---

## 20. Simplicity and interaction design

Requirement from the owner: the interface must be **very easy to use and must not look complicated.** A reference UX report
on a dense trading terminal (small type, abbreviations, everything on one screen, many icon-only controls) was reviewed.
Its engineering ideas are useful; its density is exactly what DaevAI must **not** copy. Where this section conflicts with
§6 or the mockups, this section wins: remove or hide things rather than add them.

### 20.1 Rules

1. **Answer first, details second.** Each page opens with one plain-language sentence that answers its question, then the
   supporting panels. Overview: "Everything is working" or "2 things need attention" (with the two items listed and a
   next step for each). Paper page: "No trades yet" / "3 open positions, equity 10,042 USDT (+0.4 %)".
2. **Three-second test.** Someone seeing a page for the first time must be able to say whether it is healthy or not within
   three seconds. If a page fails that test in review, it is simplified before it ships.
3. **Few things per screen.** Overview ≤ 6 panels; any panel shows ≤ 5 rows by default with "View all". One primary
   action per page at most. No page needs horizontal scrolling or a tour.
4. **Progressive disclosure.** Advanced numbers sit behind a "Details" expander or a second tab, never in the way. A global
   **Simple / Detailed** switch (default Simple) controls how much is visible. Simple shows headline numbers and status;
   Detailed adds the extra metrics, tables and chart overlays.
5. **Plain words.** Labels say what the thing is: "Open positions", "Data is fresh", "Money at risk per trade", not
   "OPEN POS", "FRSH", "RPT". Every unavoidable term (R multiple, funding, liquidation, drawdown, Sharpe, mark price) has
   a one-line "what is this?" tooltip that works on keyboard and touch, with the full definitions in one Glossary page
   (§18). No all-caps abbreviation soup, no cryptic 3-letter statuses.
6. **Readable by default.** Body text ≥ 14 px, labels ≥ 12 px, never 9–11 px. Generous spacing. Browser zoom is never
   disabled. Tap targets ≥ 44 px on touch. Numbers use tabular figures so they do not jump.
7. **Few, consistent controls.** One navigation dock at the bottom, with up to 8 text links and a shortcut to search. Same
   layout on every page: title, one-line summary, then panels. Icon-only buttons are avoided; where used they have a visible
   text label on hover **and** an accessible name.
8. **Defaults that work.** Opening the app lands on Overview with sensible selections (BTCUSDT, 1h, last 7 days). Nothing
   has to be configured before the first useful view. Remembered choices (timezone, density, symbol) persist quietly.
9. **Never a dead end.** Every empty or failed state says *why* and offers *the next step* ("Paper trading is off. Turn
   it on in the server settings" with a link to the doc, not a blank card).
10. **Read-only means safe to click.** Until the control phase, nothing in the UI changes anything, so users can explore
    freely. When control actions arrive they live in one clearly separate area with confirmation (§9).
11. **Calm motion.** No decorative animation. Motion is used only to show a change of state, and respects the
    reduced-motion setting. Nothing flashes or moves while the user is reading.
12. **Colour is never the only cue.** Every status has a word or icon as well as a colour (also required for colour-blind
    users). Red is reserved for real failures.

### 20.2 One status vocabulary (used everywhere)

The same eight states, with the same words, colours and icons on every page, chart and badge. Implemented once as a
`StatusBadge` / `DataFreshnessBadge` component so wording can never drift.

| State | Meaning (shown as the tooltip) | Tone |
|---|---|---|
| **Fresh** | Data arrived within its expected time. | green |
| **Delayed** | Data exists but is later than expected. | amber |
| **Cached** | Showing the last known value; no live source right now. | grey |
| **Loading** | Request in progress (skeleton, not a spinner alone). | neutral |
| **Unavailable** | The source could not be reached. | amber |
| **Off** | Intentionally not running (for example paper trading disabled). | grey |
| **Needs setup** | A feature needs configuration before it can work. | blue |
| **Problem** | The last operation failed and needs attention. | red |

(The reference report proposed LIVE / DELAYED / CACHED / LOADING / UNAVAILABLE / NOT CONFIGURED / STOPPED / ERROR; the
words above are the same idea in plainer language.) Every badge shows the age of the data on hover ("updated 12 s ago").

### 20.3 Simplified page designs (what Simple mode shows)

| Page | Simple mode shows | Behind "Details" |
|---|---|---|
| Overview | One status sentence; 3 health tiles (Collector, Data, Server); paper account headline; last 5 events | freshness per timeframe, memory/swap/disk gauges, backfill progress, runs |
| Data health | "Data is complete up to <time>" or the list of problems | coverage heatmap, gaps timeline, table sizes |
| Market | Chart + symbol search + timeframe buttons (4 choices) | funding, open interest, liquidations panels, overlays, mark-price layer |
| Backtests | Result card per run: return, worst drop, "beat buy-and-hold? yes/no", costs verdict | full metrics, distributions, trades table, assumptions |
| Paper trading | Equity, open positions (≤ 5 rows), "why no trades?" sentence | signal funnel, outcomes table, R statistics, parity check |

"Beat buy-and-hold? / Costs decide" style verdict lines are generated from the numbers (never hand-written) so the simple
view stays honest.

### 20.4 Interaction patterns taken from the reference report

- **Command palette** (Cmd/Ctrl+K): search symbols and pages. Shows a hint row when empty ("Type a symbol, or a page
  name"). Arrow-key navigation, Escape closes, focus returns to the trigger. Kept to two modes only (symbols, pages).
- **Persistent errors:** an error message stays until dismissed and is kept in an "Alerts" history; it never auto-vanishes
  while the user is reading it.
- **Confirmation dialogs** use `role="alertdialog"`, a labelled title and plain-language consequence text, focus trap and
  Escape (for the later control phase).
- **Chart legend and text summary:** every chart has a visible legend and a "view as table" / one-sentence text summary for
  keyboard and screen-reader users.
- **Density setting:** Simple (default) / Detailed, plus Compact/Comfortable spacing in Settings.
- **Mobile focus mode:** on a phone, one panel at a time with simple tabs, not everything compressed into one screen.
- **Sort and filter controls are visible** (not hidden behind gestures); no remapping of the mouse wheel; vertical lists by
  default.
- **Pin the selected row** in live-updating lists so rows do not jump under the cursor.
- **Test viewports:** 320, 375, 390 px, landscape phone, tablet portrait, 1366×768 and 1920×1080.

### 20.5 Deliberately not copied from the reference

Single-screen "terminal" density, 9–11 px type, uppercase abbreviated labels, a top bar crowded with icon-only actions,
a no-scroll detail panel, wheel-to-horizontal-scroll, disabling browser zoom, a multi-purpose overlay host that mixes
notifications, search and confirmations, and bottom-bar LED codes that need explaining.

### 20.6 Acceptance checklist (every page, before it is called done)

- [ ] A new person can say "healthy or not" in three seconds.
- [ ] Opens with a one-sentence answer; advanced content is behind Details.
- [ ] No jargon without a tooltip; no abbreviation a non-trader would not know.
- [ ] Text ≥ 14 px (labels ≥ 12 px); tap targets ≥ 44 px; zoom works.
- [ ] Every status uses the shared vocabulary with a word or icon, not colour alone.
- [ ] Empty, error, stale and loading states each explain what happened and what to do next.
- [ ] Works with keyboard only and with a screen reader (chart has a text alternative).
- [ ] Works at phone width in focus mode; no horizontal page scroll.
- [ ] Reduced-motion respected; no decorative animation.
- [ ] Numbers carry their unit, period and source; no unavailable value shown as zero.

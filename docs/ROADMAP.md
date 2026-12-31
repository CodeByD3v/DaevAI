# DaevAI — Roadmap

Infrastructure before intelligence. Each phase should be genuinely working and tested
before the next one starts — resist the urge to jump ahead to AI.

---

## Phase 0 — Platform Runtime
**Goal:** Build the operating system DaevAI runs on. No Binance, no AI, no market
data — just the foundation every later phase assumes exists.

- [x] Config loading + validation (pydantic-settings, layered base → env → secrets)
- [x] Structured logging (structlog, JSON output, correlation IDs)
- [x] Event bus: typed, async, in-process pub/sub (`core/events.py`)
- [x] Database connection + first Alembic migration (baseline revision in
      `storage/migrations/versions/`; real tables land in Phase 2)
- [x] Domain models (`shared/`): `Symbol`, `Candle`, `Trade`, `Position`, `Portfolio`,
      `Signal`, `Prediction`, `RiskDecision`, `Order`, `Execution`, `FeatureVector`
- [x] Service lifecycle protocol (`start`/`stop`/`health`/`ready`) — see
      `ARCHITECTURE.md` §2.2
- [x] `main.py` composition root: boot config → DB → event bus → (nothing else yet) →
      clean shutdown
- [x] Basic health check

**Exit criteria:** `main.py` boots, connects to Postgres, starts the event bus, and
shuts down cleanly with zero unhandled errors — before a single line of Binance code
exists. Explicitly *not* in scope for Phase 0: a CLI, telemetry/tracing, a dependency
container, HTTP health endpoints — add these only when a later phase actually needs
them (see `ARCHITECTURE.md` §10 and §2.3).

**Verified:** ran `main.py` end to end (config → logging → DB → event bus → SIGTERM →
reverse-order clean shutdown, exit code 0) and unit-tested each piece individually,
including the failure-unwind path (one service failing to start correctly rolls back
services already started). Tested against SQLite locally since this environment has
no Postgres; the code path is DB-agnostic through SQLAlchemy, but **run it once
against real Postgres via `docker compose up`** before treating Phase 0 as fully
closed.

## Phase 1 — Market Scanner
**Goal:** Stream and normalize data from every Binance USDT-M Futures symbol.

- [x] REST client with rate-limit awareness, retry, circuit breaker
- [x] WebSocket manager with reconnect/heartbeat, multiplexed across all symbols
- [x] Symbol registry (active/delisted pairs, contract specs), periodically refreshed
- [x] Normalize raw payloads into internal event schema
- [x] Publish `MarketTickEvent`, `CandleClosedEvent`, `FundingRateEvent`, `OpenInterestEvent`

**Exit criteria:** can run for 24h unattended against Binance Testnet without a dropped
symbol stream or unhandled disconnect. Use `tools/monitor_run.py` alongside the run
(`python main.py > daevai.log 2>&1` in one terminal, `python tools/monitor_run.py
--log daevai.log --out monitor_report.csv` in another) to get a timestamped CSV of
memory usage, reconnect/circuit-breaker behavior, and periodic health checks, rather
than having to eyeball 24 hours of raw logs afterward. See that script's docstring for
what "pass" and "fail" look like in the data.

## Phase 2 — Historical Data Store
**Goal:** Persist everything needed for research, so nothing has to be re-collected later.

- [x] Postgres schema: `candles`, `trades`, `funding_rates`, `open_interest`
      (`storage/models.py`)
- [x] Alembic migration from the first table onward
      (`storage/migrations/versions/9b6a9467dc07_phase2_market_data_tables.py`)
- [x] Backfill job for historical klines from Binance (`tools/backfill_history.py`,
      resumable per-symbol via `repository.get_latest_candle_time`)
- [x] Partitioning strategy for high-volume tables (`candles` partitioned monthly,
      `trades` daily (since migration `f2c6e8b1d493`), both by RANGE in Postgres -- see `storage/partitions.py`; `funding_rates`/
      `open_interest` stay plain, low-volume tables)
- [x] Live persistence path: `storage/persistence_service.py`'s `StorageService`
      subscribes to `CandleClosedEvent`/`MarketTickEvent`/`FundingRateEvent`/
      `OpenInterestEvent` and batches writes, wired into `main.py`'s `Runtime`
      ahead of `MarketService` so subscriptions exist before anything publishes
- [x] Mark Price collection (`DESIGN.md` §9): `MarkPriceUpdateEvent` from the
      `premiumIndex` poll (renamed `_poll_premium_index`; one call now yields funding
      rate *and* mark/index price) plus a dedicated `!markPrice@arr` WebSocket stream
      (`market/websocket.py::_MarkPriceStream`); `mark_prices` and `mark_price_klines`
      tables (migration `ad4f9623a602`); `--data-type mark_price` backfill mode

**Exit criteria:** can reconstruct the full market state for any symbol at any past
timestamp from the DB alone.

**Verified:** 344 tests passing (+5 opt-in live-DB tests; 349 with them on) (incl. mark price, overflow, symbols-table and tooling regression tests), mypy clean, ruff clean on new code. All of
this was tested against SQLite and via mocked repository calls -- consistent with the
Phase 0 pattern, **this environment has no Postgres**, so nothing here has been run
against a real database yet. Specifically still unverified:
- `alembic upgrade head` actually applying the partitioned-table DDL to real Postgres
- The `ON CONFLICT DO NOTHING` upsert behavior in `storage/repository.py` (compiled
  and asserted on, never executed -- Postgres-only, can't run on SQLite)
- `storage/partitions.py`'s `ensure_future_partitions()` against a live DB
  (and the new `ensure_partitions_covering()` the backfill calls so history older than the
  migration's "now"-centred partition window doesn't fail on insert)
- The `/fapi/v1/markPriceKlines` fetch path (could not be reached from the development
  sandbox)
- `tools/backfill_history.py`'s actual Binance fetch path (only its pure parsing
  logic, `_parse_klines`/`_parse_date`, is unit-tested -- same gap pattern as
  `tools/smoke_test_binance.py` and `tests/test_dynamic_subscription.py`)

**Verified on a real testnet run (user, not the sandbox):** the `!markPrice@arr` stream
connects on the `/market` route and rows land in all tables.

**Bug found by that run, fixed:** `NUMERIC(24, 10)` (14 integer digits) overflowed on
high-supply tokens (DOGE open interest ~2.6e14 -> "numeric field overflow"), and because
`flush()` used one transaction for all tables, the one bad table aborted the whole batch and
silently dropped trades/candles/mark prices for that window too. Fixes:
- price/quantity columns widened to `NUMERIC(38, 10)`; existing DBs need migration
  `c3e8a1f5d927` (`alembic upgrade head`; metadata-only, brief lock -- stop `main.py` first)
- `StorageService.flush()` now writes each table in its own transaction, logs
  `storage_service.flush_failed` with `table=` / `rows_dropped=`, and `health()` names the
  failing table
- `tests/test_numeric_precision.py` fails if the migration's column list drifts from the ORM
Rows dropped by the earlier failed flushes are not recoverable from the live path (candles
and mark-price klines can be backfilled).

**Verified against a real Postgres 16.15 (sandbox, 2026-10-22):** `alembic upgrade head`
through all four migrations; `ON CONFLICT DO NOTHING` upserts (a duplicate write leaves one
row); inserts routed into the monthly partitions; `ensure_future_partitions` /
`ensure_partitions_covering` (old and future months, idempotent); the original
`numeric field overflow` reproduced on `NUMERIC(24,10)` and gone after migration
`c3e8a1f5d927`; setup with a non-superuser role that owns the database. Still not run
against *your* machine's native install, and `markPriceKlines` / the backfill's Binance
fetch path remain unexercised.

**Database setup is native-first** (Docker optional, see README "Database setup"): a
laptop crash (Windows `BugCheck 1001`, cause not yet established) happened while only
Docker was running, so the recommended path avoids the Docker/WSL2 layer for 24/7
collection. This is a precaution, not a confirmed diagnosis. `tools/check_database.py`
verifies either setup (connect, version, migrations at head, partitions, rolled-back
write/read round-trip); `tests/test_check_database.py` has opt-in real-DB tests
(`DAEVAI_RUN_DB_TESTS=1`).

**Verified on a real mainnet run (user, 2026-10-23, 35 minutes):** `main.py` with
`BINANCE_TESTNET=false` against native Postgres -- 931 symbols (794 active), 1,588 streams over
27 connections, mark-price stream connected, no `flush_failed`, no disconnects, health OK
throughout. Found and fixed from that run: `smoke_test_binance.py` ignored `BINANCE_TESTNET`
(hardcoded testnet URLs); `monitor_run.py` left memory columns empty on Windows venvs
(launcher + child both match `main.py`); `check_database.py` now also requires a UTF-8
database (the universe includes Chinese symbol names). Open question: 48 of the 794 are not
USDT perpetuals (38 USDC, 3 USD1, 4 dated delivery contracts, 3 others) -- decide whether to
filter to `PERPETUAL` + `USDT`.

**Measured on the user's native Postgres after a ~134-minute mainnet run** (duration inferred
from 106,396 one-minute candles = 794 symbols x 134 bars): `trades` 7.86M rows / 1,291 MB
(~980 ticks/s), `mark_prices` 2.10M / 274 MB, `candles` 106k / 17 MB, `funding_rates` 97k / 10 MB,
`open_interest` 4.5k / 0.6 MB; database 1,602 MB, UTF8. **Projection: ~17 GB/day (~520 GB/month),
about 80% of it `trades`.** That is the real bottleneck and needs a decision before leaving the
collector running unattended -- see "Volume decision" below. (Extrapolated linearly from one
2-hour window; market activity varies across the day.)

**Bugs found from those numbers, fixed:**
- `funding_rates` wrote one row per symbol per poll (97k rows instead of ~1 per symbol per funding
  period): premiumIndex's `time` is the response timestamp, not a funding time. The key is now the
  period's `nextFundingTime`. `funding_rate` is Binance's `lastFundingRate` (the previous period's
  settled rate); for exact per-settlement history, backfill `/fapi/v1/fundingRate`. Existing
  duplicate rows can be collapsed with the cleanup SQL in docs/RUNBOOK.md "Upgrading an existing
  database" (run it BEFORE restarting the app on the new code).
- Open-interest poll failures were debug-only (a third of the expected rows were missing and the
  log said nothing). A failing cycle now logs `market_service.oi_poll_errors` at WARNING with the
  first error. Also fixed: with fewer than 50 active symbols the rotating window polled each
  symbol twice per cycle.

**New: `symbols` reference table** (migration `d5f2b7a9c314`; `storage/models.py::SymbolRecord`).
One row per symbol ever seen in `exchangeInfo`: base/quote/margin asset, contract type, status,
underlying type, listing and delivery dates, `first_seen_ms` (set once) and `last_seen_ms`
(advances every refresh; frozen once a symbol is delisted -- this is what lets training avoid
survivorship bias). Populated from `SymbolsRefreshedEvent`, published by `MarketService` after every
registry refresh (~15 min) and persisted by `StorageService`. All 794+ symbols are still collected
(USDC, USD1 and dated contracts included, by decision); the table is how research filters them
afterwards, e.g. `quote_asset = 'USDT' AND contract_type = 'PERPETUAL'`.
Verified on real Postgres 16: migration up/down path, 1,204-row chunked upsert, status change with
`first_seen_ms` preserved, a Chinese-named symbol, delisting visible as frozen `last_seen_ms`.

**New: `collection_runs` run log** (migration `e7a4c9d2b581`; `storage/run_log.py`). One row per
`main.py` run: network (mainnet/testnet), environment, git code version, host, start, last
heartbeat (every 60 s) and end. A clean Ctrl+C sets `end_reason='clean'`; a run found still open at
the next start (power loss, laptop crash) is closed at its last heartbeat with
`end_reason='crashed'`. Use it to tell an outage (gap between runs) from a real data hole (gap
inside a run), and to keep testnet rows from being mistaken for mainnet. It never raises into the
app: with the table missing it logs `run_log.start_failed` and collection carries on. Rows written
before this migration have no run record. Verified on real Postgres 16 (migration up/down, crash
closure, clean stop).

**Volume decision (decided Oct 2026): option B now, option A only if a bottleneck appears.**
- **B -- trade retention (built):** `TRADES_RETENTION_DAYS=N` in `.env` (default `0` = keep everything,
  i.e. behaviour unchanged). An hourly job in `StorageService` drops whole daily `trades` partitions that lie
  entirely older than N days, so the table holds between N and N+1 days of ticks. Dropping a partition is
  instant and returns the disk to the OS; deleting rows would not. This needed `trades` to move from monthly to
  daily partitions (migration `f2c6e8b1d493`: it shrinks the partition holding today to end at the next UTC
  midnight, drops empty future month partitions, creates a week of daily ones; older month partitions are
  untouched and expire as a whole). It only ever touches `trades` -- candles, funding, open interest, mark
  prices, mark price klines and symbols are kept. Logs `storage_service.retention_dropped` with the partition
  names and bytes freed. Verified on real Postgres 16: migration on a populated table, drop with a simulated
  clock, a future cutoff refused.
- **A -- deferred until needed (not built):** sample `mark_prices` to 1 row/symbol/min (~2.9 GB/day -> ~0.1)
  and/or store trade ticks for the top ~30 symbols only while keeping `kline_1m` for all. Before building,
  measure how much of the trade rows the top 30 symbols hold (query in `docs/RUNBOOK.md`). Note `mark_prices`
  (~2.9 GB/day, ~17% of volume) is NOT covered by B: it is a plain table that keeps growing until sampled or
  partitioned.
- **Measured Oct 2026, mainnet, ~41 min of collection (two runs: 6.2 + 35.0 min), 795 active symbols:**
  `trades` 1,574,385 rows / 249 MB (~158 B/row, ~8.7 GB/day this window; the earlier 134-min window gave
  ~13.9 GB/day, so plan for 9-14 GB/day depending on market activity); `mark_prices` 844,534 rows / 109 MB
  (~3.8 GB/day); `candles` 44,631 rows / 7.3 MB; `funding_rates` 4,390; `open_interest` 1,850 rows covering
  all 795 symbols; `symbols` 936. In this window trades were ~68% of stored bytes and `mark_prices` ~30%.
  The top 30 symbols hold 46.7% of trade rows (46.9% in a 5-min sample), so the top-30 trade filter would
  save about 53% of trades (~4.6 GB/day), not the ~80% first assumed.
- **Consequence:** with `TRADES_RETENTION_DAYS=14`, `trades` is capped at roughly 120-190 GB, but
  `mark_prices` is not capped and grows ~3.8 GB/day (~115 GB per month). Sampling `mark_prices` to one row per
  symbol per minute (~0.13 GB/day) is the next volume step -- BUILT: `MARK_PRICE_SAMPLE_SECONDS` in `.env`
  (default `0` = store every update; `60` = first update per symbol per wall-clock minute). Verified on real
  Postgres 16 (2 symbols x 2 minutes of 3 s updates -> 4 rows stored, 76 skipped). Recommended before any
  multi-week run.
- Open interest: `_MAX_OI_SYMBOLS = 50` symbols per minute, so each symbol is sampled about every 16 minutes
  (795/50). 1,850 rows over ~41 min is ~90% of the 50/min ceiling and no `oi_poll_errors` were logged.
- (3) keeping everything on a bigger or separate disk remains available (`TRADES_RETENTION_DAYS=0`).

**Next step before treating Phase 2 as closed:** `python tools/smoke_test_binance.py`
(now also probes the Mark Price REST fields and the `!markPrice@arr` route, and says which
route to use if `/market` is wrong), then set up Postgres (README "Database setup"),
`alembic upgrade head`, `python tools/check_database.py`, then a real `python tools/backfill_history.py --symbols
BTCUSDT --timeframe 1h --days-back 7` run, then confirm `main.py` boots with
`StorageService` healthy and rows actually land in `candles`/`trades`/`mark_prices` during a short
live run.

**Deferred Phase 2 follow-ups** (decided Oct 2026 after reviewing an open-source NSE collector's schema; recorded
so they are scheduled, not forgotten). In order:
1. **Trade-volume plan:** option B (trade retention) is built -- see "Volume decision" above; set
   `TRADES_RETENTION_DAYS` before a long run. Option A (mark price sampling / top-N trades) waits for a real
   bottleneck. Raw mark price ticks cannot be re-fetched from Binance later (only mark price klines can);
   open interest history is only about 30 days.
2. **Backfill -- database-first sync (code done Oct 2026; live Binance run still pending):**
   `tools/backfill_history.py` now asks the database for the earliest/latest stored bar, fetches only the
   missing stretch before the earliest and after the latest, upserts, then re-counts the stored bars in the
   window and prints coverage (exit status 1 if any page fetch failed). Two bugs fixed on the way: after the
   live collector had stored candles, the old "resume after the latest" logic skipped all earlier history, and
   the bar still in progress was stored as if closed (and never corrected, because the upsert keeps the first
   row). Holes strictly inside the stored range are reported by the coverage check but not refetched --
   that is `tools/audit_gaps.py` below. Verified against a fake Binance and real Postgres; the real Binance
   fetch path (`/fapi/v1/klines`, `/fapi/v1/markPriceKlines`) has still not been exercised.
3. **`tools/audit_gaps.py`:** interior candle-gap detection (and repair through the backfill). Built after the
   first real data exists (the 30-minute trial or first long run); use `collection_runs` to tell an app outage
   from a real data hole.
4. **Market-context collection -- decided Oct 2026:** the liquidations stream is BUILT (below); the polled
   long/short-ratio, taker-ratio and basis endpoints, the order-book measurement and the Deribit/macro feeds
   are deliberately dropped for now (owner's call; revisit when a strategy needs them). Known cost of waiting:
   Binance serves only the latest 30 days of the ratio/basis history, so anything not collected live cannot
   be recovered later.

**New: `liquidations` (migration `a9d3f5b7c126`; `market/websocket.py::_LiquidationStream`,
`storage/models.py::LiquidationRecord`).** One dedicated connection to `!forceOrder@arr` (`/market` route;
single-object payload, not an array). Key `(symbol, trade_time_ms, side)`; BUY = a short was liquidated,
SELL = a long. It is a snapshot feed -- Binance pushes only the latest liquidation per symbol per 1000 ms --
so counts are a LOWER BOUND on forced flow. `COLLECT_LIQUIDATIONS=false` turns it off; connection state is part
of `MarketService.health()`, but silence is not treated as unhealthy (no liquidations is normal). Deliberately
NO foreign key to `symbols` (true of every table, and now guarded by a test): a brand-new listing can liquidate
before the next symbols refresh (every ~15 min), and a violation would drop the whole batch during a volatile
market. Verified on real Postgres 16 with a local fake Binance server: unlisted and Chinese-named symbols
stored, duplicates absorbed, a garbage message logged without stopping the stream, a 10-digit quantity stored.
`tools/smoke_test_binance.py` now also probes the stream (a connection with no liquidation in 45 s passes).
The real mainnet payload was confirmed on Oct 28 2026 (447 rows in 27 minutes, `LIMIT`/`IOC`/`FILLED`, every row's
`quantity` equal to `filled_qty`; a quiet market, so counts were modest).

**New: `stream_gaps` and liquidation counters (migration `b4e8d1f6a237`; `StreamGapEvent`).** Binance never replays
liquidations, so each disconnect of the liquidation stream is recorded as a row `(stream, started_ms, ended_ms, reason)`
when it reconnects (a clean server-side close counts too; repeated failed retries extend one gap). `StorageService`
counts liquidations received / stored / dropped / duplicate (stored = rows really inserted, from the driver's
rowcount) and logs them every 5 minutes. The table is generic (`stream` column) so the trade and mark-price streams
can be added later; only liquidations are tracked now. Verified on real Postgres 16 with a fake server that closes
the connection: gap row written, counters add up. Also fixed lint items: `asyncio.TimeoutError` -> `TimeoutError`
and a stale `type: ignore` code in `market/symbols.py`.

### Known gaps and decisions (recorded Oct 31 2026)

Found while preparing the first full backfill, and when comparing DaevAI with a retail "AI trading assistant"
feature list. None blocks Phase 3; each is listed so it is decided, not forgotten.

**Data gaps (Phase 2)**

1. **Taker-buy volume is not stored in candles -- decide BEFORE the big backfill.** Binance klines (REST and
   websocket) carry taker buy base and quote volume (buy-minus-sell pressure at minute resolution for every
   symbol). The `candles` table has no columns for it, so a year of backfill would discard it, and adding it later
   means refetching everything (about 1.5 days of requests at our 1,200/min budget). Live trades give order flow only
   for the retention window (14 days). Needed: two columns on `candles` (partitioned table migration), the event
   fields, both parsers, the aggregator (sums them) and the backfill. **Status: built Nov 12 2026** (migration
   `c7a2e9f4b158`; columns are nullable, NULL = unknown; an aggregated bar is NULL if any 1m constituent is unknown).
   Rows stored earlier keep NULL until refetched with `backfill_history.py --overwrite --start ...`.
2. **Partial higher-timeframe candles after a restart.** `CandleAggregator` emits (and storage keeps) a bar built
   from fewer 1m candles than expected, e.g. a restart at 10:37 stores a 1h bar for 10:00 from 10:37-10:59 only. Stored
   rows are never overwritten (`ON CONFLICT DO NOTHING`), so a later backfill does not correct them. Needed: a
   backfill repair option that refetches a window and overwrites (Binance closed bars are authoritative), used after
   any interruption. **Built Nov 12 2026** as `backfill_history.py --overwrite --start ...`; run it over the window
   around any restart.
3. **Interior candle holes are reported, not refetched.** The backfill fills only the front and tail of the stored
   range; after an outage the hole is in the middle. Workaround: rerun with an explicit `--start`. Proper fix:
   `tools/audit_gaps.py`, **built Nov 12 2026** (read-only; uses `collection_runs` to tell outages from real holes and
   prints the repair command; see RUNBOOK "Checking candles for holes").
4. **Live-only tables have permanent holes while `main.py` is off** (trades, liquidations, mark ticks, open
   interest). Not recoverable; `collection_runs` records every outage. Run continuously when possible.
5. **Gap log covers only the liquidation stream.** `stream_gaps` is generic; trade and mark-price streams are not
   wired to it yet.
6. **Dropped by decision (30-day history only):** long/short ratios, taker ratio and basis polling. Revisit only if
   a model needs them.

**Platform gaps (from the feature comparison)**

7. **Manual order approval.** The roadmap has a kill switch but no confirm-before-sending mode. Add a setting that
   requires approval of every real order, ON by default, relaxed only after a long paper-trading record (Phase 6).
8. **Alerts earlier than Phase 9.** Price, stop and signal alerts through Telegram/Discord are cheap and useful as
   soon as signals exist (config keys already present); pull them forward to Phase 4.
9. **Stop, target and expiry are mandatory on every signal.** Enforce as a validation that rejects a signal
   missing any of them (Phase 4 `signals` record).
10. **Exchange announcements watcher (not a general news reader).** Binance listing/delisting and maintenance
    notices move prices and `symbols` already tracks status changes. A small watcher is the useful version; the full
    news/sentiment service stays under Future Directions.
11. **Not planned:** whale/on-chain flow tracking (separate data source, large effort) and anything stock-specific
    (earnings, congressional filings).

## Phase 3 — Backtesting Engine
**Goal:** Replay historical data and evaluate strategies realistically.

- [x] Deterministic replay of stored candles (bar-by-bar, all symbols in time order; same inputs give the same result).
      Replay of raw trade/mark-price events through the live pipeline is deferred to Phase 4 (paper trading).
- [x] Strategy interface (`strategy/base.py`: `Bar`, `TradeIntent`, `Strategy`; closed bars only, fill at next open)
- [x] Performance metrics: PnL, Sharpe ratio, max drawdown, win rate, profit factor (`backtest/metrics.py`)
- [x] Fees, funding payments and slippage (stored funding where known, assumed elsewhere, both counted in the report)
- [x] Mark-price-based liquidation check. P1-A and the tested F04 remediation are merged and locally verified. PR #22 merged at `7ff76f0b06ee9a71fb6ca880b85ca29a7ff90550` on 2026-12-17 at 13:17 UTC. The reported post-merge checks show 882 passed, zero skipped, Ruff clean and MyPy clean across 138 source files. Venue-history, economic research and production qualification remain open. [P1-A acceptance report](engineering/P1A_MARK_PRICE_LIQUIDATION_ACCEPTANCE.md)
- [x] P1-B / W06 opt-in per-trade diagnostics merged on 2026-12-20 at `d076cceb6ab38268f739bb61ca225272976d398e`. Manifest v3 retains independently versioned diagnostic sidecars. Local verification is retained by tested revision. [P1-B acceptance report](engineering/P1B_PER_TRADE_DIAGNOSTICS_ACCEPTANCE.md#repository-merge)
- [x] P1-C / W09 causal feature engineering merged on 2026-12-26 at `803247334741b919ddedb011ec29e726bec4b1fa`. The 11-feature provider and historical adapter passed local correctness and resource verification on the recorded source revision. [P1-C acceptance report](engineering/P1C_CAUSAL_FEATURE_ENGINEERING_ACCEPTANCE.md#repository-merge)
- [ ] P1-D / W10 walk-forward runner and robustness. Draft PR #27 adds scoped crash recovery, bound restricted CLI admission, atomic report publication and recovery, as-of coverage reconciliation and registered fixed-path funding-price sensitivity. W10-12 and W10-48 passed local synthetic and disposable checks. The official programme, integrated deployment-bound qualification, F07/F12 sign-off and independent merge review remain open. [Specification](engineering/P1D_WALK_FORWARD_ROBUSTNESS_SPECIFICATION.md) · [Acceptance evidence](engineering/P1D_WALK_FORWARD_ROBUSTNESS_ACCEPTANCE.md)
  - 2026-12-31: registered fit/calibration, joined coverage/funding evidence and scoped report recovery ran locally. W10 has 23 passed, 23 partial, two blocked and one downstream. Native host qualification and official execution remain open. [Evidence](engineering/evidence/p1d_mandatory_acceptance_38bb119.md)
  - The final mandate keeps incomplete changes local. Native qualification, independent review and official programme results remain open. [Local evidence](engineering/evidence/p1d_nopush_acceptance_9c5cf53.md)
- [ ] P1-E full-universe joint replay prerequisite. Whole-universe execution stays blocked pending benchmarked and approved replay capacity for the registered window and warmup. Preserve the separate liquid-subset requirement. [W10 handoff](engineering/11_RECONCILED_IMPLEMENTATION_PLAN.md#full-universe-replay-prerequisite-for-p1-e)
- [x] Run the baseline on the full-year candle backfill and record the result (Nov 14 2026, `docs/BACKTESTING.md`): 4h -36.0%
      with costs, -7.3% with zero costs (no gross edge); 1h -96.6%. A model must show a positive after-cost result, not just beat this.
      *Historical record; superseded.* Corrected reruns (Nov 24 2026, after the position-cap and target-fill fixes), 15 majors: 4h -30.9%,
      1h -96.9%, 4h zero-cost -1.4%; whole 519-symbol COIN universe 4h -0.9%. See `docs/BACKTESTING.md` history and `engineering/11` §1

**Exit criteria:** a trivial baseline strategy (e.g. EMA crossover) runs end-to-end
through backtest and produces a metrics report. **Status: built Nov 13 2026** (`tools/run_backtest.py`,
`docs/BACKTESTING.md`). The recorded historical baseline uses trade-price compatibility.

The last documented server revision is the owner-reported `d20e82d84e3b85446ea87f8e49685213eb8c305b`, activated on 2026-12-11 at 16:05 UTC. The 1h EMA remains the paper control. F06, F07, F12, ASTSUSDT, prospective and economic qualification, F10 / P3-A and production qualification remain open. [Server evidence](engineering/evidence/2026-12-14_f05_server_operational_evidence.md)

## Phase 4 — Paper Trading Engine
**Goal:** Simulate live trading through the exact same interfaces used for real execution.

- [x] Fake exchange implementing the same interface as the real Execution Service (`execution/base.py` `Exchange`, `paper/exchange.py`)
- [x] Realistic order handling (partial fills via `fill_chunk_notional`, latency, slippage, maker/taker fees, stop/target/liquidation, funding)
- [x] Portfolio tracking (balance, equity, margin, PnL) identical to live path (`portfolio/ledger.py`, Decimal, saved to `paper_state`)
- [x] Signals and outcomes records: each signal stores entry reference, target, stop and expiry; a later outcome row stores result, exit price and verification source (`signals`, `signal_outcomes`, migration `d8b3f6a1c492`; `paper/resolver.py` scores never-traded signals from candles)
- [ ] Run it on the server for a few days and read the results (`docs/PAPER_TRADING.md`)

**Exit criteria:** the Strategy → Risk → Execution chain runs unmodified against the
paper exchange instead of Binance. **Status: built Nov 15 2026** (default off, `PAPER_TRADING_ENABLED`);
the remaining item is a multi-day run on the server.

### Phase 4.1 — Paper-data correctness (P0-A)

- [x] Persist explicit candle quality, constituent counts and provenance; migrated legacy candles remain `UNKNOWN` until checked against Binance.
- [x] Deduplicate 1m constituents by open time, order OHLC by timestamp, and emit missing-minute bars as `INCOMPLETE` only after the late-arrival grace period.
- [x] Gate paper decisions and backtests to `COMPLETE` candles; replay recovered bars for indicator warmup and held-bar accounting without creating retroactive entries.
- [x] Recover a bounded recent 1m window, then perform a post-socket handoff inside the same 1,000 request-weight cap; reserve 250 units for handoff and degrade readiness when coverage is partial.
- [x] Keep runtime kline outages `UNRESOLVED` until verified repair advances their status; mark trade, mark-price and liquidation outages `NOT_RECOVERABLE`.
- [x] Keep existing positions monitored by mark price and count their candle expiry even when their symbol is outside the current allowed-entry universe.
- [x] Persist a separate per-position held-bar cursor; suppress stale entry intents and require a fresh post-deadline mark for time expiry.
- [x] Fail closed on internal gaps in research inputs and leave signal resolution unresolved across missing entry/holding bars.
- [x] Provide resumable, request-budgeted historical verification with dry-run estimates, explicit coverage, and paper-warmup/4h-research profiles.
- [x] Gate new paper entries per symbol until startup handoff and verified live coverage are complete; existing-position protection remains active while a limited symbol is reconciled.
- [x] Make paper-warmup use 120 closed `PAPER_TIMEFRAME` bars and report insufficient trailing strategy warmup rather than treating 1m restart reconstruction as strategy history.
- [x] Report requested/actual research coverage, known listing and delivery boundaries, missing intervals, and explicit symbol exclusions; do not label a delivery-truncated run as a verified complete run.
- [x] Add bounded candle-quality, per-symbol freshness, recovery and stream-gap diagnostics to `deploy/daevai-status.sh`.
- [ ] Apply migration `f4a1c9d2e730`, restart at a planned 4h boundary, and verify the first live recovery report and status output on the deployed host.

**Status (2026-11-27):** P0-A implementation and corrective files are merged through `6418e00`; the owner reports 559 passed, 0 failed/skipped on isolated PostgreSQL 18.6 (`daevai_p0a_test`, head `f4a1c9d2e730`). Production backup, restore rehearsal, ARM/Linux resource qualification, complete rollback qualification (startup, restored-position protection, entry behaviour) and AWS deployment remain pending; no AWS/database migration or service restart has been performed. Record two separate timestamps at deployment: the *deployment activation time* and, later, the *evaluation epoch start* (after rehabilitation and verified warm-up readiness); the paper ledger and carried positions are not reset (see `RUNBOOK.md`).

### Phase 4.1 funding and release follow-ups

- [x] **P0-B** merged (fail-closed ledger persistence, shared entry validation, protective exits kept, automatic retry); see the [P0-B report](engineering/P0B_FINANCIAL_SAFETY.md). Cross-store atomicity is not part of P0-B and remains P2-A.
- [x] **P0-C** merged through PRs #10 and #11. Stored settlements, funding issue evidence and strict research coverage are implemented. Update 2026-12-14: a 3-symbol venue-history backfill and a strict 1h baseline have run (pipeline check only); full-universe qualification remains open.
- [x] **P0-D** merged. Merge history: PR #12 (P0-D implementation); PR #15 (RUNBOOK command name correction); PR #16 (Ruff and MyPy cleanup, no behaviour change); PR #17 (paper close trigger-mark logging); PR #18 (later frontend/docs changes; audited revision `d3745d2`). Historical results kept: **723 tests** at first review and **744 passed, 0 skipped** at final acceptance (earlier revisions). Reported on exact main `d3745d2` (2026-12-14, scratch Python 3.13 / PostgreSQL 16): 725 passed / 20 skipped standard, 745 passed with `DAEVAI_RUN_DB_TESTS=1`; see [evidence](engineering/evidence/2026-12-14_q01_exact_head_d3745d2.md). The server has run `d20e82d` (not `d3745d2`; Python is identical between them) since 2026-12-11 16:05 UTC, per owner-reported observations. **Production qualification is NOT complete:** restore rehearsal, rollback qualification, ARM resource evidence and the collector memory investigation (doc 13, M01) remain open.

## Phase 5 — Risk & Portfolio Engine
**Goal:** The gatekeeper that makes autonomous trading survivable.

- [ ] Position sizing (e.g. Kelly-inspired or fixed-fractional, configurable)
- [ ] Leverage limits, per-symbol and per-correlated-group exposure limits
- [ ] Max daily loss / circuit breaker
- [ ] Stop-loss / take-profit / trailing-stop calculation
- [ ] Portfolio state: balance, equity, margin, open positions

**Exit criteria:** a deliberately bad strategy cannot blow past the configured max
daily loss in either backtest or paper trading.

## Phase 6 — Execution Engine
**Goal:** Place real orders reliably, starting on testnet.

- [ ] Binance Futures **Testnet** integration first
- [ ] Idempotency keys, retry logic, order state reconciliation
- [ ] Fill tracking, partial fill handling
- [ ] Global kill switch (flatten all positions, stop trading) independent of normal flow
- [ ] Only after testnet is proven stable: production API integration, small size

**Exit criteria:** a week of unattended testnet trading with zero unhandled execution
errors and an audit trail that fully explains every order.

## Phase 7 — AI Layer
**Goal:** Establish whether a reproducible net trading edge exists, then integrate only evidence-qualified models.

Full plan, decisions and rules: [`MODELING.md`](MODELING.md) (scope decided Nov 2 2026: all horizons,
all active symbols, long and short; tradability decided by a liquidity-based cost model, not a symbol list).

- [ ] Mandatory causal feature/label infrastructure: minimal candle trend, momentum, volatility, volume and cost/eligibility features; additional funding, OI, liquidation, relative-strength and order-flow families only with coverage and an approved hypothesis. Order-book imbalance conditional on an approved collection design (not collected today)
- [ ] Optional candidate structure features (order blocks, fair value gaps, liquidity sweeps), tested in the backtester,
      adopted only on evidence
- [ ] Label replay: P(target before stop) per horizon and side with fees, slippage and funding; timeouts count as
      losses; realised return kept for expectancy
- [ ] Pre-registered E00–E04 programme: corrected EMA, single-factor, transparent strategies, logistic/ridge and purged, embargoed walk-forward validation (3+ folds, cost stress); trial cap, primary metric, multiplicity and holdout rules in [engineering/12](engineering/12_RESEARCH_PREREGISTRATION_PROTOCOL.md)
- [ ] Conditional E05/E06: one boosted challenger and/or bounded opportunity ranking only if simpler development evidence and a registered incremental hypothesis warrant it; net return/risk-matched utility primary, capital-time a secondary challenger
- [ ] Mandatory positive net-edge rejection for model entries and independent risk/reservation checks; conditional duration/capital-time estimates and capital recycling only if E06 is approved
- [ ] Optional E07 filtering and additional feature experiments (causal Kalman versus EMA/EWMA/raw, OI reset, reference distance) only for a documented residual need
- [ ] Decision trace for all candidates (including rejected/counterfactual), probability/return/duration, costs, rank, reservations and outcome; capital utilization and profit per margin-hour
- [ ] Initial direction/probability baseline (E03); more complex prediction heads conditional
- [ ] Optional regime classifier beyond causal rule baseline
- [ ] Optional statistical risk/volatility sizing challenger; deterministic Phase 5 constraints mandatory
- [ ] Optional foundation-model bake-off as extra features (Kronos, Chronos-Bolt, TimesFM, TabFM, TabPFN), evaluated only
      on data after each model's training cutoff
- [ ] Ship gate: a model enters the approved serving registry only if it beats no-trade, the take-all baseline and the Phase 3 baseline strategy
      with a positive cost-stressed confidence interval
- [ ] Model governance: feature manifest contract, no zero-filling, abstain-never-fabricate, SHA-256 verified
      artifacts, honest per-model health report
- [ ] Model registry + versioning (`models/` — track what's deployed, when, and why)
- [ ] Shadow mode: new models score alongside the live one before replacing it

**Phase 7 research policy (2026-11-27):** free/local statistical and ML models only; no paid model inference or paid data dependencies. Initial research 4h, existing paper control 1h. Capital-turnover is a conditional allocation challenger, not the organizing objective or a promise of profit; see [`MODELING.md`](MODELING.md) §7.1 and [engineering/08](engineering/08_AI_ML_INTELLIGENCE_ARCHITECTURE.md). All new items are unimplemented research work; conditional/optional items can be formally rejected or deferred and are not exit requirements. No demonstrated edge yet. No new phases or live authorization.

**Exit criteria:** mandatory research/governance gates pass and a model beats no-trade, take-every-trade and Phase 3 controls on matched out-of-sample data with a positive cost-stressed confidence interval, and continues to hold up in isolated approved paper trading (not just backtest).

## Phase 8 — Learning Loop (later)
**Goal:** Close the loop — the system improves from its own trade history.

- [ ] Decision-audit trail supplies timestamped training evidence (see `DESIGN.md` §2.5); distinguish actual execution from counterfactual outcomes; monitor probability calibration, return/duration errors, ranking and capital-time efficiency
- [ ] Strategy/model performance tracking and ensemble re-weighting
- [ ] Scheduled retraining pipeline
- [ ] (Only after the above is trusted) explore RL for sizing/strategy selection

## Phase 9 — Dashboard & Monitoring
Can start in parallel once Phase 2–3 exist, since it's mostly read-only.

Full specification: `docs/FRONTEND.md` (backend in `dashboard/`, frontend in `web/`, phases F0–F7).

- [ ] FastAPI backend exposing positions, PnL, signals, risk state (read-only, separate process, read-only DB role)
- [ ] React dashboard: balance, open positions, PnL, current strategy, last trade (plus data health, market explorer, backtest viewer)
- [ ] Alerting via Telegram/Discord for execution errors, risk breaches, disconnects

---

## Sequencing Rule

Don't start a phase's "fun" parts (e.g. training a prediction model) until the
previous phase's exit criteria are actually met. Skipping ahead here is the single
most common reason these projects fail — a great model trained on an unproven data
pipeline is not actually great, it's untested. Offline exploratory baseline ML may begin after the applicable corrected data, label and validation gates pass; deterministic profitability is not a prerequisite. Integration and deployment still require their separate gates. A negative research result is valid, not permission to advance an unqualified model.

---

## Definition of Done (v1)

DaevAI v1 is complete when all of the following are true simultaneously — not when
Phase 9's checkboxes are ticked in isolation:

- [ ] Running against Binance (testnet or live, small size) **unattended** for at
      least 7 consecutive days without an unhandled execution error.
- [ ] Every trade has a complete decision-audit record (features → prediction →
      risk → result) queryable after the fact — no gaps.
- [ ] The kill switch has been manually tested and verified to flatten positions and
      halt trading even with another service degraded.
- [ ] Realized risk limits (max daily loss, max concurrent positions) have never been
      exceeded, including during the worst drawdown observed in testing.
- [ ] At least one AI model in the live path has been validated to outperform the
      Phase 3 baseline strategy in both backtest and paper trading, not backtest alone.
- [ ] The dashboard (Phase 9) is the only touchpoint needed to answer "what is DaevAI
      doing right now and why" — no need to read logs or query the DB directly.

If any of these isn't true, the system isn't done — it's a phase further along, which
is fine, but it should be described that way rather than as "finished."

## Future Directions (post-v1, explicitly out of scope for now)

Recorded so they're considered-and-deferred rather than forgotten. None of these
block v1, and starting them early is the most likely way to never reach v1:

- **Multi-agent coordination** — replacing the event-bus topology with agents
  negotiating through a Coordinator (Market/Strategy/News/Risk/Portfolio/Execution/
  Learning Agents). See `ARCHITECTURE.md` §11.
- **Standalone News/Sentiment Service** — promoting sentiment from "one feature" to
  its own first-class service, once the feature is proven to help.
- **Multi-exchange support** beyond Binance.
- **Market making / arbitrage** strategies (different latency and infra needs).
- **Reinforcement learning** in the live trading path.
- Kubernetes, Kafka/NATS, Redis, a dependency-injection container — add only when a
  concrete, observed bottleneck justifies the operational cost.

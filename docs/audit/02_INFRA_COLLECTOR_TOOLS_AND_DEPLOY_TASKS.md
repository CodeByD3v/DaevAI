# 02 — Infrastructure, Collector, Tools, Deploy & Web Tasks (`TASK-INF-*`)

Concrete bug fixes and operational hardening tickets across `market/`, `core/`, `storage/`, `tools/`, `deploy/`, `web/`, and `tests/`. None of these overlap `docs/engineering/01`–`13` except where explicitly cross-referenced (`M01`, `F05`).

---

## Summary Table

| ID | Severity | Location | One-Line Summary | Effort |
| --- | --- | --- | --- | --- |
| `TASK-INF-01` | `P0-Crit` | `tools/backfill_history.py:548` | Passes `args.timeframe` (`None`) instead of `timeframe` for mark-price backfill | S |
| `TASK-INF-02` | `P0-Crit` | `deploy/*.sh`, `deploy/requirements-collector.txt` | CRLF line endings break `setup_ec2.sh:52` and pollute Linux scripts | S |
| `TASK-INF-03` | `P0-Crit` | `market/websocket.py:1514,1246,1381` | `group_id` reuse after unsubscribe corrupts `StreamGapEvent` dedup keys | S–M |
| `TASK-INF-04` | `P0-Crit` | `core/resilience.py:124`, `market/rest_client.py:110-111` | `CircuitBreaker` wedges in `HALF_OPEN` forever on cancel or uncaught exception | S |
| `TASK-INF-05` | `P0-Crit` | `storage/persistence_service.py:293-300,355-373` | Inline threshold flush stalls WS loops + concurrent flush race | M |
| `TASK-INF-06` | `P1-High` | `market/websocket.py:1375,1421` | `health()` returns `healthy=True` even when 19/20 WS groups are dead | S |
| `TASK-INF-07` | `P1-High` | `tools/audit_gaps.py:101,129,197,212` | Omits `quality='COMPLETE'`, false outages on overlap, mixes networks | S |
| `TASK-INF-08` | `P1-High` | `market/market_service.py:1342,1373` | Recovery caps klines at `500` (same weight `5` as `1000` — 2× slower) | S |
| `TASK-INF-09` | `P1-High` | `market/websocket.py:878`, `market/market_service.py:907` | 1 ms clock lag drops all live mark prices; REST poll skips validation | S |
| `TASK-INF-10` | `P1-High` | `market/websocket.py:534-556`, `market/candles.py:254,298` | Missing WS OHLC validation; future timestamp poisons global `_expiry_heap` | M |
| `TASK-INF-11` | `P1-High` | `market/rest_client.py:125,182` | Uncapped `Retry-After`, HTTP-date crash, unlocked `_sync_weight_from_headers` | S |
| `TASK-INF-12` | `P1-High` | `market/market_service.py:346,994-999,1241,1282` | Handoff race, OI timestamp skew, stale quality-blind gap check | S–M |
| `TASK-INF-13` | `P1-High` | `storage/run_log.py:130`, `storage/repository.py` | Multi-collector crash-marking; intra-batch funding dedup; rowcount semantics | M |
| `TASK-INF-14` | `P1-High` | `core/config.py`, `core/scheduler.py:158`, `core/database.py`, `main.py:157` | Missing config validators, `quote_plus(user)`, dead-job health, missing `try/finally` | S–M |
| `TASK-INF-15` | `P1-High` | `web/src/api/hooks.ts:38`, `client.ts`, uncommitted `web/` | Missing `encodeURIComponent`, fetch timeout/validation, `Number()` on decimals | S |
| `TASK-INF-16` | `P0-Crit` | Collector runtime (`M01`) | Diagnose & fix ~13 MB/h RSS memory growth on 2 GB `t4g.small` | M |
| `TASK-INF-17` | `P0-Crit` | Production host (`F05`) | Backup verification, off-host restore rehearsal, rollback & ARM64 qual | M |
| `TASK-INF-18` | `P2-Med` | `market/symbols.py`, `websocket.py` `remove_streams` | Empty-refresh wipeout, hardcoded `max_leverage=20`, delist reconnect storm | S–M |
| `TASK-INF-19` | `P2-Med` | `tools/backtest_report.py`, `check_database.py`, `monitor_run.py`, `deploy/daevai-status.sh` | Non-standard JSON NaN/Inf, branched Alembic crash, rotation/filter bugs | S |
| `TASK-INF-20` | `P3-Low` | `core/events.py`, `storage/partitions.py`, `tests/test_dynamic_subscription.py` | Stdlib logger mismatch, hardcoded `public.`, misnamed manual script, duplicate maps | S |

---

## Detailed Task Tickets

### `TASK-INF-01` — Fix `timeframe=None` Bug & Validation Gaps in `tools/backfill_history.py`
- **Severity:** `P0-Crit` | **Machine:** `LOCAL-CPU` | **Effort:** `S` (0.5 d) | **Evidence:** `[S]`
- **Location:** `tools/backfill_history.py:548` (plus `_parse_klines`, `_parse_mark_price_klines`, `_parse_date`, `--estimate`).
- **Root Cause:** Line 548 passes `timeframe=args.timeframe` instead of the resolved local variable `timeframe` to `get_mark_price_kline_time_range()`. Without explicit `--timeframe`, `args.timeframe` is `None`, querying `timeframe = NULL` instead of `"1h"`. Separately: `_parse_klines()` and `_parse_mark_price_klines()` omit OHLC sanity invariants (`low <= min(o,c) <= max(o,c) <= high`, positive finite), `_parse_mark_price_klines()` skips timeframe alignment checks, Binance `endTime` (inclusive) mismatches `expected_bar_count()` (exclusive), `--symbols all` uses `registry.active()` only (skipping delisted symbols — survivorship bias!), and `database.start()` runs before `--estimate`.
- **Fix Design:** Change line 548 to `timeframe=timeframe`; add shared OHLC & alignment validator; subtract 1 ms from inclusive Binance `endTime` (or filter `< end_ms`); add `--include-delisted` flag reading historical `symbols` table; short-circuit `--estimate` before DB connect.
- **Acceptance Criteria:** Unit test calling mark-price backfill with default timeframe verifies `"1h"` query parameter; malformed OHLC and off-grid mark bars rejected; `--estimate` runs with no DB running.

### `TASK-INF-02` — Enforce LF Line Endings in `deploy/` & Fix `daevai-status.sh`
- **Severity:** `P0-Crit` | **Machine:** `LOCAL-CPU` | **Effort:** `S` (2 h) | **Evidence:** `[S]`
- **Location:** `deploy/run_backfill.sh` (139 CRLF), `deploy/daevai-status.sh` (84 CRLF), `deploy/requirements-collector.txt` (13 CRLF), `deploy/setup_ec2.sh:52,128,168`.
- **Root Cause:** Windows CRLF endings committed/present in shell scripts and requirements. `setup_ec2.sh:52` aborts on CRLF in `requirements-collector.txt` and fails to check `daevai-status.sh`. Also `setup_ec2.sh:128,168` parses `POSTGRES_PASSWORD` with naive `cut -d= -f2-` (breaks on quotes/`\r`), passes `-v pw="$PG_PASS"` on the `psql` CLI (visible in `/proc/<pid>/cmdline`), and `ALTER ROLE` overwrites password on re-run.
- **Fix Design:** Add `.gitattributes` enforcing `eol=lf` for `*.sh` and `deploy/*`; convert files to LF; check all deployed scripts in `setup_ec2.sh`; pass DB password via stdin/temp `0600` `.pgpass` file instead of CLI argv. Also add optional `funding_settlements` stage awareness to `run_backfill.sh`.
- **Acceptance Criteria:** Zero `\r` bytes in `deploy/`; `bash -n` passes on all scripts; test validates `*.sh` line endings in CI/pytest.

### `TASK-INF-03` — Fix `WebSocketManager` `group_id` Collision & Drift
- **Severity:** `P0-Crit` | **Machine:** `LOCAL-CPU` | **Effort:** `S–M` (0.5 d) | **Evidence:** `[S]`
- **Location:** `market/websocket.py:1514,1246,1381`.
- **Root Cause:** `_spawn_groups()` computes `start_id = len(self._groups)`, while `unsubscribe()` removes empty groups from `self._groups`. New groups subsequently reuse old `group_id` numbers, colliding on `StreamGapEvent.connection_id` (`group-{id}`) and corrupting `MarketService`'s `(connection_id, started_ms)` dedup keys. Meanwhile `connection_details()` reports list index `idx` instead of `g.group_id`.
- **Fix Design:** Use a monotonic `self._next_group_id` counter (never `len(self._groups)`) and report `g.group_id` consistently in `connection_details()`.
- **Acceptance Criteria:** Regression test: spawn groups 0/1 → empty & remove group 0 → spawn new group → assert new `group_id == 2`, distinct `connection_id`, and matching `connection_details()`.

### `TASK-INF-04` — Fix `CircuitBreaker` `HALF_OPEN` Permanent Wedge
- **Severity:** `P0-Crit` | **Machine:** `LOCAL-CPU` | **Effort:** `S` (0.5 d) | **Evidence:** `[S]`
- **Location:** `core/resilience.py:124`, `market/rest_client.py:110-111`.
- **Root Cause:** `before_call()` sets `_half_open_trial_claimed = True` before `rate_limiter.acquire(weight)` and HTTP I/O. If the coroutine is cancelled (`CancelledError`) or hits an uncaught exception (e.g., `json.JSONDecodeError`), neither `record_success()` nor `record_failure()` runs — permanently wedging the breaker in `HALF_OPEN`.
- **Fix Design:** Provide an `async with breaker.call():` context manager (or `try / except BaseException` releasing the trial claim on cancel/unexpected error) and claim the trial **after** acquiring rate-limiter tokens. Do not count every 429/418 retry attempt as an independent breaker failure (`max_retries=3` currently burns 4/5 of the failure threshold on a single HTTP request).
- **Acceptance Criteria:** Tests covering `CancelledError` during token wait, `CancelledError` during HTTP GET, and `JSONDecodeError` all verify breaker recovers cleanly and never wedges.

### `TASK-INF-05` — Decouple `StorageService` Flush From WS Event Loop & Serialize Writes
- **Severity:** `P0-Crit` | **Machine:** `LOCAL-CPU` | **Effort:** `M` (1–2 d) | **Evidence:** `[S]`
- **Location:** `storage/persistence_service.py:293-300,347-386,440`.
- **Root Cause:** Five interacting defects:
  1. `_append()` calls `await self.flush()` inline inside `EventBus.publish()` when any buffer hits 2,000 rows — stalling WS readers for 15 s+ on DB retry sleeps (also worsening loop lag & memory spikes).
  2. `flush()` releases `_buffer_lock` before executing DB writes, letting concurrent flushes race on connections, `_table_errors`, and `_last_flush_counts` (one succeeding flush can clear errors while another drops rows).
  3. One transaction wraps all 500-row chunks of a table, so one poison row drops all 2,000 rows.
  4. `_ensure_partitions()` runs on a 6 h jittered scheduler job, **not** synchronously in `start()` (starting near/after UTC rollover can drop early writes).
  5. `health()` stays stuck `healthy=False` forever on a sparse table (e.g., `stream_gaps`) after a single failure until another event arrives.
  6. `stop()` logs `liquidation_stats()` but omits `stream_gap_stats()`.
- **Fix Design:** Signal an async flush `asyncio.Event` from `_append()` (single background writer loop, never inline in `publish()`); serialize DB writes with `_write_lock` (with bounded max-buffer backpressure logging/spill); isolate poison rows via chunk-then-bisect retry; call `_ensure_partitions()` in `start()`; track clearable/time-windowed table health; log `stream_gap_stats()` on stop.
- **Acceptance Criteria:** Simulated 5 s DB stall does not block WS ingestion callback latency; concurrent `flush()` calls serialize with zero lost error flags; single poison row drops only that row (with logged detail), preserving 1,999 valid rows; `start()` creates current + next partitions synchronously.

### `TASK-INF-06` — Fix `WebSocketManager.health()` Degraded-Group Blind Spot
- **Severity:** `P1-High` | **Machine:** `LOCAL-CPU` | **Effort:** `S` (2 h) | **Evidence:** `[S]`
- **Location:** `market/websocket.py:1375,1421`.
- **Root Cause:** Returns `healthy=True` whenever `status == "degraded" and connected_groups > 0` — meaning 19 out of 20 WS groups can be disconnected or silently stale while health reports green.
- **Fix Design:** Mark unhealthy (or explicitly surface `degraded_unhealthy` threshold) when any group exceeds a grace window disconnected/stale, and include `connected_groups`, `total_groups`, and `stale_groups` in health diagnostics.
- **Acceptance Criteria:** Test with 1/20 connected groups reports `healthy=False`; transient single-group reconnect within grace stays distinguishable from prolonged outage.

### `TASK-INF-07` — Fix `tools/audit_gaps.py` Quality, Overlap & Network Bugs
- **Severity:** `P1-High` | **Machine:** `LOCAL-CPU` | **Effort:** `S` (0.5 d) | **Evidence:** `[S]`
- **Location:** `tools/audit_gaps.py:101,129,178,197,212`.
- **Root Cause:** Line 101 `lag(open_time_ms)` omits `quality = 'COMPLETE'` (so `INCOMPLETE`/`UNKNOWN` bars hide holes); line 129 `find_outages()` uses `pairwise(ordered)` without tracking running `max(prev_end)` (overlapping runs create false outages); line 197 `_count_symbols()` ignores `--symbols`; line 212 `_load_runs()` lacks a `network` filter (mixes mainnet/testnet); line 178 `_parse_day()` doesn't validate `start_ms < end_ms`. Also chunk audits by symbol batches to avoid spilling `work_mem=4MB` on `t4g.small` (or run against local Parquet!).
- **Fix Design:** Add `AND quality = 'COMPLETE'`, running max end in `find_outages()`, `--network` filter (default mainnet), `--symbols` scoping in `_count_symbols()`, and strict date-range validation.
- **Acceptance Criteria:** Unit tests cover `INCOMPLETE` bar hole visibility, overlapping `collection_runs`, mixed networks, and inverted date range.

### `TASK-INF-08` — Raise Kline Recovery Page Cap `500 → 1000` (2× Weight Efficiency)
- **Severity:** `P1-High` | **Machine:** `LOCAL-CPU` | **Effort:** `S` (2 h) | **Evidence:** `[S]`, `[E]`
- **Location:** `market/market_service.py:1342,1373`.
- **Root Cause:** Caps `limit = min(500, request_limit)` while charging `_kline_request_weight(request_limit)` (potentially weight 10 for 500 bars!). Verified against live `developers.binance.com` (`[E]`): `limit=500` and `limit=1000` **both cost weight 5**, and `1500` costs weight `10` (150 bars/weight vs 100 bars/weight at 500).
- **Fix Design:** Raise cap to `1000` (or `1500` when `request_limit > 1000`) and charge weight using the **actual capped `limit`** passed to REST, cutting recovery/backfill API weight in half.
- **Acceptance Criteria:** Test asserts `request_limit=800` sends `limit=800` at weight `5`, `request_limit=1200` sends `limit=1200` at weight `10` (or `1000` at weight `5` with exact remaining cursor).

### `TASK-INF-09` — Tolerate Small Clock Skew on `!markPrice@arr` & Validate REST Fallback
- **Severity:** `P1-High` | **Machine:** `LOCAL-CPU` | **Effort:** `S` (0.5 d) | **Evidence:** `[S]`
- **Location:** `market/websocket.py:878`, `market/market_service.py:907`.
- **Root Cause:** `0 <= now_ms - event.timestamp_ms <= 15_000` drops **every** live mark price if host clock lags Binance by even 1 ms. Conversely, REST `_poll_premium_index()` performs zero freshness, positivity, or finiteness checks, and `persistence_service.py:270-273` overwrites `_mark_last_bucket` unconditionally (an older REST poll can regress the bucket backward and double-sample).
- **Fix Design:** Allow small configurable negative skew tolerance (e.g., `-2_000 <= age_ms <= 15_000`), verify NTP sync (`timedatectl`) in `daevai-status.sh`, validate finiteness/positivity/freshness on REST premium index, and only advance `_mark_last_bucket` monotonically (`bucket > prev`).
- **Acceptance Criteria:** Unit test with `-500 ms` skew accepts mark and logs skew metric; `-5_000 ms` rejects; REST `NaN`/`0`/negative mark rejected; out-of-order REST poll cannot regress `_mark_last_bucket`.

### `TASK-INF-10` — Validate Live WS Payloads & Bound Global `_expiry_heap` Advance
- **Severity:** `P1-High` | **Machine:** `LOCAL-CPU` | **Effort:** `M` (1 d) | **Evidence:** `[S]`
- **Location:** `market/websocket.py:534-556,495,1098`, `market/candles.py:254,298`.
- **Root Cause:** Live `_parse_kline()` skips OHLC invariants, finiteness/positivity, `volume >= 0`, and `k["T"] == open_time_ms + interval_ms - 1` checks, tagging bars `COMPLETE` purely on timestamp alignment; `StorageService` persists raw invalid bars even if `CandleAggregator` rejects them. `_parse_agg_trade()` and `_parse_order()` skip sign/finiteness checks. In `candles.py`, `seed()` skips OHLC checks, and a single bogus future `timestamp_ms` advances the global `_expiry_heap` across **all** symbols, finalizing valid forming bars as `INCOMPLETE`.
- **Fix Design:** Reuse one shared strict OHLCV validator across live WS, `seed()`, and backfill; clamp event-time clock advances against wall-clock + configurable tolerance (e.g., `<= now_ms + 30_000`) while logging anomalies; prevent invalid bars from bypassing validation into `candles` with `quality='COMPLETE'`.
- **Acceptance Criteria:** Fuzzed future timestamp (`+1 hour`) does not finalize unrelated forming candles; inverted `high < low` WS kline is never persisted as `COMPLETE`.

### `TASK-INF-11` — Harden `BinanceRestClient` (`Retry-After`, Weight Sync, API Key Hygiene)
- **Severity:** `P1-High` | **Machine:** `LOCAL-CPU` | **Effort:** `S` (0.5 d) | **Evidence:** `[S]`
- **Location:** `market/rest_client.py:125,182` (and public GET header).
- **Root Cause:** `float(Retry-After)` crashes on HTTP-date format and has no upper cap (a `418` ban sleeps for hours); `_sync_weight_from_headers()` mutates `_rate_limiter._tokens` without `_lock` or `_refill()`, so stale `_last_refill` adds phantom tokens on next `acquire()`; retries do not re-consume local bucket tokens; `X-MBX-APIKEY` is attached to unauthenticated public GET endpoints unnecessarily.
- **Fix Design:** Parse both numeric and RFC 7231 HTTP-date `Retry-After` capped at a configurable max (abort/circuit-open on long `418` ban instead of sleeping 24 h); add a thread/task-safe `sync_used_weight()` method on `TokenBucketRateLimiter` that acquires `_lock` and updates `_last_refill` (and consider FIFO queueing to prevent large-weight starvation); omit `X-MBX-APIKEY` on public endpoints.
- **Acceptance Criteria:** Unit tests cover HTTP-date `Retry-After`, capped `418`, concurrent `_sync_weight_from_headers` + `acquire`, and header omission on public kline GETs.

### `TASK-INF-12` — Fix `MarketService` Handoff Race, OI Skew & Quality-Blind Gap Check
- **Severity:** `P1-High` | **Machine:** `LOCAL-CPU` | **Effort:** `S–M` (1 d) | **Evidence:** `[S]`
- **Location:** `market/market_service.py:346,994-999,1241,1251,1282,1514`, `storage/repository.py:454`.
- **Root Cause:** (a) `_entry_handoff_started = True` is set *after* `await self._ws_manager.start()`, risking missed early 1m closes; (b) `_poll_open_interest()` hardcodes `open_interest_value = Decimal(0)` (violating "no zero-filling") and stamps all 50 sequential symbols with one pre-loop `now_ms`; (c) `get_latest_candle_time()` doesn't filter `quality = 'COMPLETE'`, hiding older holes; (d) `_recover_recent_candles(phase="runtime")` without `window_end_ms` resets `_recovery_weight_used = 0`; (e) `_recover_committed_page()` opens 3 separate DB sessions per symbol (~1,600+ sessions on startup before live sockets open!).
- **Fix Design:** Set handoff flag before socket start; store `NULL` (or fetch quote value if available) instead of `0` for unknown `open_interest_value` and stamp per-symbol response time; filter `quality = 'COMPLETE'` in `get_latest_candle_time()`; guard `window_end_ms is not None` explicitly; reuse 1 DB session per symbol batch in startup recovery.
- **Acceptance Criteria:** Regression tests verify handoff flag timing, `NULL`/per-symbol OI timestamp, `INCOMPLETE`-bar gap detection, and batched DB session count.

### `TASK-INF-13` — Fix `RunLog`, `store_funding_settlements` & `upsert_stream_gaps` Semantics
- **Severity:** `P1-High` | **Machine:** `LOCAL-CPU` | **Effort:** `M` (1 d) | **Evidence:** `[S]`
- **Location:** `storage/run_log.py:130`, `storage/repository.py:198-237,538-576`, `tools/backfill_funding.py:200,210,426`.
- **Root Cause:** (a) `RunLog.start()` marks *all* `ended_ms IS NULL` rows as `crashed`, colliding if two collectors (or mainnet+testnet) share a DB; (b) `store_funding_settlements()` does no intra-batch dedup on `settlement_ms` before `on_conflict_do_nothing()`, silently dropping conflicting duplicates inside a batch if called outside `backfill_funding.py`, and reuses `rows[0]["observed_ms"]`; (c) `upsert_stream_gaps()` uses `ON CONFLICT DO UPDATE` so Postgres `rowcount` miscounts status upgrades as inserts; (d) `backfill_funding.py:426` skips delisted symbols (survivorship bias) and docstring mentions `identical_duplicates` while rejecting them.
- **Fix Design:** Scope `RunLog` crash-marking by `(network, environment, host/instance_id)`; add intra-batch conflict detection + per-row `observed_ms` in `store_funding_settlements()`; use `RETURNING (xmax = 0) AS inserted` in `upsert_stream_gaps()` for accurate insert/update counts; add `--include-delisted` to `backfill_funding.py` and align docstring.
- **Acceptance Criteria:** Unit/PG tests cover concurrent mainnet/testnet `RunLog`, conflicting intra-batch funding rows, accurate insert vs update counts in `stream_gap_stats()`, and delisted symbol selection.

### `TASK-INF-14` — Harden Config Validators, URL Encoding, Scheduler Health & Shutdown
- **Severity:** `P1-High` | **Machine:** `LOCAL-CPU` | **Effort:** `S–M` (0.5 d) | **Evidence:** `[S]`
- **Location:** `core/config.py:242`, `core/scheduler.py:158`, `core/database.py`, `core/lifecycle.py`, `main.py:157,180`.
- **Root Cause:** (a) No validators on `paper_timeframe` (invalid value throws `KeyError` at `main.py:87`), `paper_initial_balance`, `paper_risk_per_trade`, `paper_leverage`, `paper_max_positions`, `paper_latency_ms`, `log_level`/`log_format`; (b) no guard stopping `ENVIRONMENT=paper`/`testnet` from pairing with `BINANCE_TESTNET=false` unexpectedly (require explicit opt-in flag when reading mainnet data in paper mode!); (c) `resolved_database_url` encodes `password` with `quote_plus()` but **not `user`**; (d) `loaded_summary()` omits `binance_testnet`, `paper_universe`, `paper_symbols`, `postgres_host`; (e) `Scheduler.health()` returns `healthy=True` even when a job task crashed (`active < len(self._jobs)`); (f) `Database.health()` lacks timeout; (g) `main.py:157` does not wrap post-`start_all()` runtime in `try...finally: await runtime.stop_all()`, and Windows misses `SIGTERM`; (h) `lifecycle.py` drops `exc_info=True`.
- **Fix Design:** Add strict Pydantic validators (`Literal`, finite positive bounds), encode both `user` and `password`, require explicit `ALLOW_MAINNET_MARKET_DATA=true` in paper/testnet envs, add `Database.health()` 5 s timeout, mark `Scheduler.health()` unhealthy on crashed job, wrap `main.py` in `try/finally`.
- **Acceptance Criteria:** Invalid config fails fast at boot with clear message; crashed scheduled job turns health red; special characters in `POSTGRES_USER` connect cleanly; `core/database.py` and `core/lifecycle.py` gain unit tests.

### `TASK-INF-15` — Fix `web/` URL Injection Risk, Timeout & Decimal Coercion
- **Severity:** `P1-High` | **Machine:** `LOCAL-CPU` | **Effort:** `S` (0.5 d) | **Evidence:** `[S]`
- **Location:** `web/src/api/hooks.ts:38`, `web/src/api/client.ts`, `web/src-tauri/tauri.conf.json`, plus uncommitted `web/src/components/ContractActivity.tsx:12-13` and `PaperDesk.tsx:53`.
- **Root Cause:** Raw interpolation `/market/candles?symbol=${symbol}&timeframe=${timeframe}` lacks `encodeURIComponent()` (breaks non-ASCII Binance tickers like `币安人生USDT` and allows query-param injection from URL search params). `client.ts` lacks `AbortSignal` timeout and runtime `zod` validation. Uncommitted UI files coerce decimal money strings with `Number(...)` (contrary to `web/README.md`) and guess quote asset via `.endsWith("USDT")`. `tauri.conf.json` enables `"withGlobalTauri": true` unnecessarily and hardcodes port `8000` in CSP.
- **Fix Design:** Wrap query parameters via `URLSearchParams` / `encodeURIComponent()`; add 5 s timeout + `zod` schemas in `client.ts`; format decimal strings via `decimal.js` (or string-safe formatter); key quote asset from symbol metadata; remove `withGlobalTauri` if unused.
- **Acceptance Criteria:** Vitest tests cover non-ASCII symbol encoding, query-injection strings, fetch timeout, and precision-preserving decimal display. *(Note: do in a separate frontend PR after current uncommitted `web/` edits land.)*

### `TASK-INF-16` — Isolate & Fix `M01` Collector Memory Growth (~13 MB/h)
- **Severity:** `P0-Crit` | **Machine:** `AWS` (diag) + `LOCAL-CPU` (repro) | **Effort:** `M` (2–3 d) | **Evidence:** `[O]`, `[D]` `13 §4`
- **Root Cause:** Live `main.py` RSS grew **~100 MB → 682 MB in ~45.5 h** on a 2 GB host (**428 MB avail, 362 MB swap**). At linear growth (+2.18 GB/7d), host hits swap-thrash/OOM within days unless restarted. *(Note: `_funding_done` grows unboundedly [`F14`] but is too small alone; likely suspects include recovery/aggregator dict retention, Pydantic/event task retention across reconnects, `glibc` arena fragmentation, or WS buffering.)*
- **Action Plan:**
  1. **Safe live AWS collection (NO `tracemalloc` in prod!):** Attach `/home/ubuntu/backups/rss_daevai.csv`, sample `/proc/<pid>/smaps_rollup` (`Rss`, `Pss`, `Anon`, `Swap`) + open FDs + DB conns + WS reconnect counts hourly for 24–48 h. Keep interim rule: planned restart at 4h UTC boundary if `MemAvailable < ~200 MB`.
  2. **Local repro (`LOCAL-CPU`):** Run collector with mock WS reconnect storm + 817-symbol `CandleAggregator` under `tracemalloc` top-20 diff snapshots (and compare `MALLOC_ARENA_MAX=2` on Linux scratch container / Docker).
  3. **Targeted fix:** Cap/evict any unbounded dict/set/queue found, test 24 h soak with flat RSS plateau.
- **Acceptance Criteria:** Confirmed root cause + attached CSV/evidence record under `docs/engineering/evidence/` + flat RSS plateau over ≥ 48 h post-fix.

### `TASK-INF-17` — Complete `F05` Backup, Off-Host Restore Rehearsal & ARM64 Qualification
- **Severity:** `P0-Crit` | **Machine:** `AWS` + scratch ARM64/Linux | **Effort:** `M` (1–2 d) | **Evidence:** `[O]`, `[D]` `13 F05`, `RUNBOOK.md`
- **Root Cause:** Prod runs `d20e82d` (pre-P1-A) with ~396 GB DB, yet raw F05 artifacts, backup readability, off-host restore rehearsal, rollback drill (startup + restored position protection + entry decision), and ARM64 resource qualification are all **pending**.
- **Action Plan:** Take EBS snapshot or `pg_dump -Fd -j 2` to `/mnt/backup`, verify `pg_restore --list` AND execute an actual restore test on a temporary volume/instance, confirm deployed commit + Alembic head + cron/disk guard + NTP sync, rehearse rollback patch compatibility, attach redacted checksums/logs to `docs/engineering/evidence/`.
- **Acceptance Criteria:** All `Q02` / `F05` rollout rows in `RUNBOOK.md` move from `Pending` to `Verified` with attached evidence files.

### `TASK-INF-18` — Harden `market/symbols.py` & Delisting Reconnect Blast Radius
- **Severity:** `P2-Med` | **Machine:** `LOCAL-CPU` | **Effort:** `S–M` (0.5 d) | **Evidence:** `[S]`
- **Location:** `market/symbols.py`, `market/websocket.py` (`remove_streams`).
- **Root Cause:** `parse_symbols()` accepts `tick_size <= 0` / `lot_size <= 0`, hardcodes `max_leverage = 20`, includes delivery/non-USDT symbols in `active()`, and `refresh()` replaces `self._symbols` wholesale (an anomalous empty API payload wipes every active symbol). `remove_streams()` triggers `force_reconnect()`, opening a `StreamGapEvent` and REST recovery storm for all ~59 unaffected symbols in that group when 1 symbol delists.
- **Fix Design:** Validate `tick_size > 0` and `lot_size > 0`; refuse anomalous empty refresh (or >50% sudden drop without override); use dynamic `UNSUBSCRIBE` WS frame instead of `force_reconnect()` when removing symbols; fetch real leverage brackets via `/fapi/v1/leverageBracket` (see `TASK-RSK-05`).
- **Acceptance Criteria:** Empty `exchangeInfo` preserves previous symbol list and alerts; delisting 1 symbol triggers 0 reconnects for siblings.

### `TASK-INF-19` — Fix Tooling Bugs (`backtest_report.py`, `check_database.py`, `monitor_run.py`, `daevai-status.sh`)
- **Severity:** `P2-Med` | **Machine:** `LOCAL-CPU` | **Effort:** `S` (0.5 d) | **Evidence:** `[S]`
- **Locations & Fixes:**
  - `tools/backtest_report.py:251-252`: Enforce `allow_nan=False` (serialize `inf` profit factor as string/`null` explicitly) so `metrics.json`/`coverage.json` stay strict RFC 8259 JSON; consider optional `--no-git-probe` or async call for line 152.
  - `tools/check_database.py:190,276`: Handle branched Alembic heads cleanly (`.scalars().all()` instead of `.scalar_one_or_none()`); reuse `storage/partitions.py::parse_partition_bound()`; add write/read round-trip checks for `candles`, `mark_prices`, `funding_settlements`, `signals`.
  - `tools/monitor_run.py:152,193`: Match exact script path/PID instead of `"main.py" in part`; detect log truncation/rotation (`st_size < pos`); count `storage_service.flush_failed`, `flush_retry`, and `candle_aggregator.incomplete_bar`.
  - `deploy/daevai-status.sh:48,62,76`: Add `contract_type = 'PERPETUAL'` filter to freshness check; fix `"last 24h"` heading over `liquidations_last_hour` (1 h) query; add `timedatectl` NTP check.
- **Acceptance Criteria:** Unit tests cover each tool fix; `metrics.json` parses cleanly under strict JSON parsers when `profit_factor == inf`.

### `TASK-INF-20` — Hygiene (`core/events.py`, `storage/partitions.py`, `tests/`, Timeframe Maps)
- **Severity:** `P3-Low` | **Machine:** `LOCAL-CPU` | **Effort:** `S` (0.5 d) | **Evidence:** `[S]`
- **Items:**
  - `core/events.py`: Switch stdlib `logging` to `structlog` for JSON log uniformity; add duplicate-subscribe guard & `unsubscribe()`.
  - `storage/partitions.py`: Use `current_schema()` instead of hardcoded `public.`.
  - `storage/persistence_service.py:442`: Pass `days_ahead` explicitly for `trades`.
  - Move `tests/test_dynamic_subscription.py` (0 pytest functions; manual live testnet script) to `tools/manual_dynamic_subscription.py`.
  - Consolidate duplicated `TIMEFRAME_MS` dicts (`main.py`, `paper/service.py`, `audit_gaps.py`, `resolve_signals.py`, `backfill_history.py`, `websocket.py`) into `shared/timeframes.py` (single source of truth).
  - Add pytest coverage for `main.py` composition root, `core/database.py`, `core/lifecycle.py`, `tools/resolve_signals.py`, `storage/paper_store.py`.
- **Acceptance Criteria:** Zero duplicate timeframe maps; `pytest --collect-only` contains only real tests.

# DaevAI — Phase 1 Runbook: Setup Through the 24h Run

Follow this top to bottom. Every command is PowerShell, run from the project root
(`C:\Users\LEGION\Documents\BigPicture\DaevAI` or wherever you extracted it).

---

## 0. One-time decision

Pick where Postgres runs. **Native Windows PostgreSQL on port 5432 is recommended**
for the long run (no Docker/WSL2 layer). Docker on port 5433 is the optional
alternative -- fine for development. Steps 3 and 4 below cover both; do one.

---

## 1. Get the latest code in place

Make sure every file from our recent fixes is actually present:
`core/resilience.py`, `core/scheduler.py`, `market/events.py`, `market/websocket.py`,
`market/market_service.py`, `market/candles.py`, `market/rest_client.py`, `main.py`,
`tools/monitor_run.py`, `tools/smoke_test_binance.py`, `docker-compose.yml`,
`.env.example`, and the full `tests/` directory.

If you're not sure everything landed correctly, safest is re-extracting the last full
zip cleanly over the project folder rather than tracking every individual file by hand.

---

## 2. Python environment

```powershell
python --version                          # confirm 3.13+
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
pip install psutil                        # needed by tools/monitor_run.py, not in requirements.txt on purpose
```

---

## 3. Configure `.env`

```powershell
Copy-Item .env.example .env -Force        # only if you don't already have one; don't overwrite an existing .env
notepad .env
```

Set at minimum:

```
ENVIRONMENT=local
BINANCE_API_KEY=<your Demo Trading API key>
BINANCE_API_SECRET=<your Demo Trading API secret>
BINANCE_TESTNET=true

POSTGRES_HOST=localhost
POSTGRES_PORT=5432                  # native default; use 5433 if you chose Docker
POSTGRES_DB=daevai
POSTGRES_USER=daevai
POSTGRES_PASSWORD=<make up a password>

LOG_LEVEL=INFO
LOG_FORMAT=json
```

`LOG_FORMAT=json` is required — `tools/monitor_run.py` can't parse console-formatted
logs. Get Binance keys at https://demo.binance.com/en/my/settings/api-management.

---

## 4. Start Postgres

**4a. Native (recommended).** Install PostgreSQL 15+ from the official installer, then in
"SQL Shell (psql)" as the `postgres` user (use the same password you put in `.env`):

```sql
CREATE ROLE daevai LOGIN PASSWORD '<same password as .env>';
CREATE DATABASE daevai OWNER daevai;
```

The installer registers a Windows service that starts on boot -- nothing else to run.

**4b. Docker (optional).**

```powershell
docker compose down -v                    # wipe any old container/volume from earlier mismatched credentials
docker compose up -d
docker compose ps                         # confirm it shows "healthy", not "starting" or restarting
```

If `docker compose ps` doesn't settle to healthy within ~30s, check `docker compose logs postgres`.

**Then, for either option -- create the tables and verify:**

```powershell
alembic upgrade head
python tools/check_database.py            # every line should say [ OK ]; a [FAIL] prints an ACTION to follow
```

---

## 5. Verify the code itself is clean before trusting it with 24 hours

```powershell
$env:BINANCE_API_KEY="test"; $env:BINANCE_API_SECRET="test"
$env:POSTGRES_USER="test"; $env:POSTGRES_PASSWORD="test"

ruff check market/candles.py market/events.py market/market_service.py market/websocket.py paper/service.py storage/models.py storage/persistence_service.py storage/repository.py tools/backfill_history.py backtest/data.py main.py tests/test_candles.py tests/test_market_service.py tests/test_paper_service.py tests/test_stream_gaps.py tests/test_taker_buyer.py tests/test_backfill_history.py tests/test_backtest_data_quality.py tests/test_candle_quality.py storage/migrations/versions/f4a1c9d2e730_candle_quality_and_stream_recovery.py
mypy --explicit-package-bases market/candles.py market/events.py market/market_service.py market/websocket.py paper/service.py storage/models.py storage/persistence_service.py storage/repository.py tools/backfill_history.py backtest/data.py main.py
python -m pytest tests/ -v
```

Opt-in PostgreSQL integration tests (release gate) need an isolated, already-migrated
database. Never point them at production, and do not reuse the dummy `test`
credentials above. In PowerShell:

```powershell
$env:DATABASE_URL = "postgresql+asyncpg://<user>:<password>@localhost:<port>/<isolated_db>"
$env:DAEVAI_RUN_DB_TESTS = "1"
python -m pytest tests/ -v
Remove-Item Env:DAEVAI_RUN_DB_TESTS
Remove-Item Env:DATABASE_URL
```

Targeted regression for the review fixes:

```powershell
python -m pytest tests/test_p0a_review_fixes.py -v
```

The candle-quality upsert precedence is enforced in SQL and is verified only by the
opt-in PostgreSQL tests, so the release gate must run them. Those tests also expect
the current day's `trades` partition to exist (see "Partition coverage" below).

### Test evidence (historical records)

Each entry is a point-in-time record from the environment named. Counts differ
because the suites, test files, databases and PostgreSQL versions differ; they are
not comparable with one another and none supersedes another.

| Record | Environment | Result |
|---|---|---|
| 2026-11-26, P0-A implementation as first reported in this Runbook | Author's local run | Scoped lint/type checks passed; full suite 515 passed, 6 skipped |
| Independent review of the supplied tree | Linux, PostgreSQL 16 scratch database | 543 passed, 8 skipped (database URL set); 550 passed, 1 skipped with `DAEVAI_RUN_DB_TESTS=1` |
| After review fixes (guard order, guarded downgrade, rollback tests) | Linux, PostgreSQL 16 scratch database | 546 passed, 9 skipped; 554 passed, 1 skipped with `DAEVAI_RUN_DB_TESTS=1` |
| Rollback release (pre-P0-A tree plus compatibility patch) | Linux, PostgreSQL 16 scratch database at head `f4a1c9d2e730` | 504 passed, 8 skipped; 511 passed, 1 skipped with `DAEVAI_RUN_DB_TESTS=1` |
| Latest verified local run (owner) | Local PostgreSQL 18.6, UTF8, Alembic head `f4a1c9d2e730`, imported database `daevai_aws_import` | Targeted regression: 3 passed, 1 skipped. Full standard suite: 551 passed, 8 skipped. PostgreSQL-enabled suite: 558 passed, 1 failed, 0 skipped |

The one failure in the latest PostgreSQL-enabled run was missing current-day `trades`
partition coverage in the local imported database `daevai_aws_import`, whose
collector is inactive. This is an environmental readiness issue, not an observed
P0-A regression. A successful rerun against a prepared database (current-day
partitions present) remains pending and is recorded as such until it is run.

The broader `ruff check .` and
`mypy --explicit-package-bases market/ core/ shared/ tests/ tools/` commands still
report findings in unrelated legacy files; counts and the affected file groups are
recorded in `docs/engineering/11_RECONCILED_IMPLEMENTATION_PLAN.md` §12. Do not
describe the repository-wide checks as clean until that backlog is resolved.

### Partition coverage is independent of the Alembic revision

Daily `trades` partitions (and monthly `candles` partitions) are created by
partition maintenance, not by migrations. A database can be at the Alembic head and
still lack today's `trades` partition, for example an imported copy whose collector
is inactive. Running `alembic upgrade head` when the database is already at head
does nothing and does not recreate missing daily partitions.

To prepare an isolated database for the PostgreSQL tests, call the existing helper
`storage.partitions.ensure_future_partitions()`. It is idempotent, creates only missing
partitions and runs no retention. Do not start the full collector just to create
partitions: its storage service also runs retention maintenance (`trades_retention`)
and live collection, neither of which is wanted on a test copy.

```powershell
@'
import asyncio
from core.config import get_config
from core.database import Database
from storage.partitions import ensure_future_partitions

async def main():
    db = Database(get_config().resolved_database_url)
    await db.start()
    try:
        async with db.session() as session:  # commits on exit
            for table in ("candles", "trades"):
                print(table, await ensure_future_partitions(session, table=table, months_ahead=2))
    finally:
        await db.stop()

asyncio.run(main())
'@ | python -
```

Run it only against the isolated database named by `DATABASE_URL`, then rerun the
PostgreSQL-enabled suite. The helper covers today plus its look-ahead window; it does not
backfill past days.

Then unset those test env vars so your real `.env` values take over:
```powershell
Remove-Item Env:\BINANCE_API_KEY, Env:\BINANCE_API_SECRET, Env:\POSTGRES_USER, Env:\POSTGRES_PASSWORD
```

---

## 6. Apply the database migration

```powershell
alembic upgrade head
```

Should complete with no errors. This applies every migration pending for the
configured database. Inspect Alembic's current head before starting the service.

---

## 7. Smoke-test real Binance connectivity — do not skip this

```powershell
python tools\smoke_test_binance.py              # follows BINANCE_TESTNET in .env
python tools\smoke_test_binance.py --mainnet    # or force a target
```

The first output line says which target was tested (`TESTNET` or `MAINNET`) -- make sure it is
the one you intend to collect from. Expect `ALL CHECKS PASSED` within ~10-15 seconds. If this fails, fix it now — it's a
10-second check versus discovering the same problem 6 hours into the real run.

---

## 8. Boot check — does `main.py` itself start and stop cleanly

```powershell
python main.py
```

Watch for `"event": "daevai.ready"` with `"health": "OK (3 services)"`. Then press
**Ctrl+C** and confirm you see `daevai.shutdown_requested` followed by
`daevai.shutdown_complete`, and the process actually exits. If this hangs or crashes,
don't proceed — resolve it first.

---

## 9. Start the real 24h run

**Terminal 1:**
```powershell
python main.py > daevai.log 2>&1
```

**Terminal 2 — start this immediately, not later:**
```powershell
python tools\monitor_run.py --log daevai.log --out monitor_report.csv
```

Starting the monitor late means it misses everything that happened before it
attached — it only counts new log lines from the moment it starts.

Note the start time somewhere. Also disable Windows sleep for this stretch
(Settings → System → Power) — both processes need to survive uninterrupted.

---

## 10. During the run (check in occasionally, doesn't need constant attention)

- `python tools/check_database.py` — confirm the database is still reachable and at the latest migration (Docker users: `docker compose ps` too)
- Watch Terminal 2's live output — each line ending in `-- ok` is good;
  `WATCH:` or `FAIL:` lines are worth noting the timestamp of
- If anything looks wrong, don't kill it — let it keep running and send me the
  relevant `monitor_report.csv` rows or `daevai.log` lines; mid-run data is useful

---

## 11. Ending the run (~24 hours later)

**Terminal 2 first:**
```powershell
Ctrl+C
```
Confirms with "Stopped. Report so far is in monitor_report.csv"

**Terminal 1 second:**
```powershell
Ctrl+C
```
Confirm you see `daevai.shutdown_requested` → `daevai.shutdown_complete` in the log,
and the process actually exits (not hung). This is itself part of the exit criteria —
a clean shutdown even after 24h proves the lifecycle logic held up over time, not
just at boot.

---

## 12. Reviewing results

```powershell
# Any unhandled crash -- should be zero matches
Select-String "Traceback" daevai.log

# Scheduler failures -- should be zero, or rare and non-repeating
Select-String "scheduler.job_error" daevai.log

# Circuit breaker activity -- should be rare, and opened/closed should pair up
Select-String "circuit_breaker" daevai.log

# Mass eviction check -- should NEVER see hundreds evicted at once again
Select-String "stale_bar_evicted" daevai.log | Measure-Object

# Open the CSV and scan the status column
notepad monitor_report.csv
```


**Definition of done** (see `docs/ROADMAP.md`, Phase 1 exit criteria):
- `status` column reads `ok` for the overwhelming majority of ~288 rows
- `memory_mb`: last row close to first row, not still climbing
- Sum of `health_check_healthy_count` ≈ sum of `health_check_count`
- Zero tracebacks, anywhere, ever
- Clean shutdown confirmed in step 11

If all of that holds, Phase 1 is genuinely done — not just "didn't crash," but
proven against real Binance data for a full day. Send me the CSV (or just the
`WATCH`/`FAIL` rows plus corresponding log lines, if any) and we'll either close out
Phase 1 or fix whatever it found.

---

## Upgrading an existing database (after pulling new code)

Stop `main.py` first, then:

```powershell
alembic upgrade head
python tools/check_database.py
```

**One-time cleanup of duplicate `funding_rates` rows** -- only if you collected data before the
funding-key fix (the old code wrote one row per symbol per poll). Run this in psql **before
restarting `main.py`** on the new code; it keeps one row per symbol per funding period and
re-keys it the way the new code does (tested on real Postgres):

```sql
BEGIN;
DELETE FROM funding_rates f USING (
  SELECT symbol, funding_time_ms,
         row_number() OVER (PARTITION BY symbol, next_funding_time_ms ORDER BY funding_time_ms DESC) AS rn
  FROM funding_rates) d
WHERE f.symbol = d.symbol AND f.funding_time_ms = d.funding_time_ms AND d.rn > 1;
UPDATE funding_rates SET funding_time_ms = next_funding_time_ms;
COMMIT;
```

The new `symbols` table fills itself on the first symbol refresh after `main.py` starts (within
seconds of boot, then every ~15 minutes). Check it with:

```sql
SELECT quote_asset, contract_type, status, count(*) FROM symbols GROUP BY 1,2,3 ORDER BY 4 DESC;
```

The `collection_runs` table (added by migration `e7a4c9d2b581`) gets one row per `main.py` run.
After any run, list recent runs and how each ended:

```sql
SELECT left(run_id, 8) AS run, network, code_version,
       to_timestamp(started_ms / 1000) AS started,
       round((COALESCE(ended_ms, last_heartbeat_ms) - started_ms) / 60000.0, 1) AS minutes,
       end_reason
FROM collection_runs ORDER BY started_ms DESC LIMIT 10;
```

An empty `end_reason` means the run is still going (or was killed and not yet followed by a new
start); `crashed` means the next start found it open and closed it at its last heartbeat.

## Keeping disk use in check (trade retention)

Raw trade ticks are about 80% of what the collector stores (roughly 13 GB/day measured on mainnet).
To cap them, set in `.env`:

```
TRADES_RETENTION_DAYS=14
```

`0` (the default) keeps every trade forever. With `N > 0`, an hourly job drops whole daily `trades`
partitions that lie entirely older than N days, so the table holds between N and N+1 days of ticks. It
only touches `trades`: candles, funding, open interest, mark prices and the `symbols` table are kept.
`main.py` logs the setting at start (`trades_retention`) and each drop as `storage_service.retention_dropped`
(partition names and bytes freed). Rough size: N days x ~13 GB/day, plus the other tables.

Upgrading an existing database: run `alembic upgrade head` (migration `f2c6e8b1d493` converts `trades` to
daily partitions; rows stay where they are). Do not run older code against the upgraded database. The
partition holding the day you upgrade, and any older month partitions, only expire once their whole range
is older than the cutoff -- so a legacy month partition is kept until it is entirely outside the window.

`mark_prices` (about 3.8 GB/day) is a plain table and is not touched by the retention setting; reduce it with
`MARK_PRICE_SAMPLE_SECONDS` below. Before deciding on option A, measure how much of the trade rows the
top 30 symbols hold (run before truncating or while you still have data):

```sql
WITH c AS (SELECT symbol, count(*) AS n FROM trades GROUP BY 1)
SELECT round(100.0 * sum(n) FILTER (WHERE rk <= 30) / sum(n), 1) AS top30_share_pct
FROM (SELECT n, rank() OVER (ORDER BY n DESC) AS rk FROM c) x;
```

Check which `trades` partitions exist:

```sql
SELECT c.relname, pg_get_expr(c.relpartbound, c.oid) AS bounds
FROM pg_inherits i JOIN pg_class c ON c.oid = i.inhrelid
WHERE i.inhparent = 'trades'::regclass ORDER BY 1;
```

## Backfilling history

```
python tools/backfill_history.py --symbols BTCUSDT,ETHUSDT --timeframe 1m --days-back 7
python tools/backfill_history.py --symbols BTCUSDT --timeframe 1h --data-type mark_price --days-back 30
```

Without `--start` it is database-first: it fetches only what is missing before the earliest and after the
latest stored bar, so it is safe to run while `main.py` is collecting, and to re-run. Only closed bars are
stored. At the end it prints coverage of the window (symbols complete / with missing bars) and exits with
status 1 if any page fetch failed -- re-run to retry. A symbol listed inside the window legitimately has
fewer bars. `--start YYYY-MM-DD` forces a refetch of the whole window (existing rows are kept as they are).

Request budget: one page (1500 bars) costs weight 10 and the Binance limit is 2400 per minute, so 7 days of
1m bars (7 pages) for all ~794 active symbols is about 55,000 weight, i.e. roughly 25 minutes at the limit.
Start with one symbol (`--symbols BTCUSDT --days-back 1`) to see it work against live Binance first.

### Sampling mark prices

Binance sends a mark price for every symbol about every 3 seconds, and by default every update is stored
(about 3.8 GB/day for ~800 symbols). To store fewer, set in `.env`:

```
MARK_PRICE_SAMPLE_SECONDS=60
```

`0` (default) stores every update. With `N > 0` the first update each symbol sends in every wall-clock
N-second window is stored and the rest are dropped (60 -> one row per symbol per minute, about 0.13 GB/day).
`main.py` logs the setting at start, and `storage_service.stopped` reports how many updates were skipped.
The 3-second detail cannot be re-fetched from Binance later; minute-level mark price history can:
`python tools/backfill_history.py --symbols BTCUSDT --timeframe 1m --data-type mark_price --days-back 7`.
The setting only affects `mark_prices`; the `mark_price_klines` table and all other tables are unchanged.

## P1-A historical replay on a research database

Run from the repository root on an authorized research workstation against its approved database copy. Use the original
data snapshot, code and settings for a historical comparison. The fill model and report layouts are described separately.
[Backtesting guide](BACKTESTING.md#mark-price-mode-and-evidence-intake)

### Reproduce the historical trade baseline

Fill in the PowerShell placeholders from the archived run. Match its universe, timeframe, dates, symbols, warmup,
strategy and cost flags. Omit `--no-warmup` when the archived run used warmup. Select its actual funding policy.
Trade compatibility uses trade candles for liquidation and does not use the mark evidence registry. A byte-for-byte
version 2 replay requires the archived writer revision as well as the original inputs.

```powershell
$start = '<START_YYYY-MM-DD>'
$end = '<EXCLUSIVE_END_YYYY-MM-DD>'
$timeframe = '<1m_OR_5m_OR_15m_OR_1h_OR_4h>'
$symbols = '<APPROVED_COMMA_SEPARATED_SYMBOLS>'
$universe = '<all_OR_usdt-perp-crypto>'
$window = @('--start', $start, '--end', $end, '--timeframe', $timeframe,
            '--symbols', $symbols, '--universe', $universe)
$baselineFunding = '<compat_OR_strict_FROM_BASELINE>'
python tools/run_backtest.py @window --liquidation-source trade --funding-mode $baselineFunding --out './reports/<UNUSED-TRADE-RUN>'
```

### Bind, review and run a mark replay

1. **Confirm scope and provenance.** Use an owner-managed absolute `DAEVAI_P1A_EVIDENCE_DIR` and select its
   `<ID>.json` via `--history-evidence <ID>`. The record binds `dataset_id`, `source_kind`, `network`,
   `host`, `port`, `database`, `server_ip`, `timeframe`, `universe`, `symbols`, `authorized_start_ms`,
   `authorized_end_ms_exclusive`, `closed_through_ms` and `attestation_ref`. Mainnet development replay
   requires `source_kind=mainnet`, a `venue_verification_ref`, an approved source and mainnet settings.
   A synthetic record uses loopback and yields engineering-only evidence. Registry IDs use letters, digits,
   underscores or hyphens and start with a letter or digit. The approved record stays under owner control.
2. **Check the complete read window.** Use fixed UTC dates and explicit approved symbols. The start is inclusive and
   the end is exclusive. Keep the requested end at or before the approved closed-data watermark and the current UTC
   time. Authorize the earlier of the trade warmup start and nine hours before replay start. The funding loader can
   read through nine hours after replay end, so the exclusive authorization bound must be later than that instant.
   Default EMA settings require 28 trade-only warmup bars. Match any approved changes to strategy settings or warmup
   in both commands. Use `--no-warmup` only for an approved window without warmup.
3. **Use TCP and check both database identities.** Configure the research connection as `postgresql+asyncpg`
   with explicit TCP host, port and database and no URL query options. Keep credentials in the approved local settings.
   The configured host, effective port and database must match the record. Within a read-only transaction the
   runner also compares the connected database name, numeric server IP and TCP port. A Unix-socket connection
   returns null network identity fields and fails admission.

```sql
SELECT current_database(), host(inet_server_addr()), inet_server_port();
```

4. **Run intake.** Reuse `$window` after setting it from the approved mark scope. Use strict funding for this
   qualification workflow. Intake reads the admitted history and proposes two digests without calling the strategy
   or producing performance results. A successful intake produces only the intake manifest.

```powershell
$env:DAEVAI_P1A_EVIDENCE_DIR = '<ABSOLUTE_OWNER_REGISTRY_PATH>'
$evidenceId = '<APPROVED_EVIDENCE_ID>'
$markReplay = $window + @('--liquidation-source', 'mark', '--history-network', 'mainnet',
                          '--history-evidence', $evidenceId, '--funding-mode', 'strict')
python tools/run_backtest.py @markReplay --intake --out './reports/<UNUSED-INTAKE-RUN>'
```

5. **Review before pinning.** Check that the intake manifest says `intake_only`. Review the independent source
   evidence and attestation against the database identity, approved dates, requested symbols, closed watermark,
   trade and mark coverage, funding coverage, and each exclusion. Check that the retained cohort is fit for the
   intended use. A successful intake can still report unsupported funding coverage. An authorized owner records
   both `inputs_sha256` and `intake_scope_sha256` in the registry only after that review. Strict funding excludes
   symbols without supported exact-settlement rate evidence. A missing settlement mark can still use a disclosed
   estimated bar-close price. Inspect rate and price provenance separately.
6. **Replay with the reviewed parameters and a fresh directory.** Preserve the agreed dataset, dates, scope and
   funding policy. Use a different path from intake and every earlier attempt.

```powershell
python tools/run_backtest.py @markReplay --out './reports/<UNUSED-MARK-REPLAY>'
```

### Check the result before using it

- On a completed replay, expect `metrics.json`, `coverage.json`, `trades.csv` and `equity.csv`, followed by
  `manifest.json`. Check `schema_version=3`, `outcome`, `dataset_pins_matched=true`, code and database schema
  provenance, input, configuration and scope hashes, and the artifact sizes and SHA-256 entries. Compare the actual
  replayed symbols and coverage with the intake review. Check liquidation trigger and simulated execution fields,
  funding provenance, and the sensitivity and research screen.
- Reconcile final minus starting equity with the sum of trade net PnL within rounding tolerance. Reconcile gross
  PnL less fees and signed funding with net PnL, using the recorded capped gross values where applicable.
  Compare settlement counts and amounts by rate and price source. Keep the sensitivity variants separate from
  the booked trade and equity ledger. [Accounting and reporting contract](engineering/P1A_MARK_PRICE_LIQUIDATION_SPECIFICATION.md#5-price-timing-and-accounting-contract)
- Identity or digest mismatches, out-of-scope windows, missing or malformed mark coverage, and unsupported strict
  funding can reject the attempt or exclude complete symbols. Mark replay caps expected mark rows at 2,000,000 and
  funding candidates at 256 per position per funding window, and uses a 30-second PostgreSQL statement timeout.
  A rejected or insufficient-data mark attempt can produce only a manifest. Check the exit status and reason.
  Common reasons include `mark_source_unverified`, `insufficient_mark_coverage`, `strict_funding_coverage`,
  `mark_row_limit_exceeded` and `funding_history_unavailable`.
  A directory without a final manifest is incomplete. Diagnose the cause and obtain fresh intake review if the
  data or scope changes.

## Liquidations

`main.py` collects forced liquidations from `!forceOrder@arr` (set `COLLECT_LIQUIDATIONS=false` in `.env`
to turn it off). Binance sends only the latest liquidation per symbol per second, so these counts are a
**lower bound** during heavy cascades. Useful queries:

```sql
-- latest liquidations
SELECT symbol, side, quantity, avg_price, to_timestamp(trade_time_ms/1000) AS at
FROM liquidations ORDER BY trade_time_ms DESC LIMIT 20;

-- notional liquidated per hour, longs (SELL) vs shorts (BUY)
SELECT date_trunc('hour', to_timestamp(trade_time_ms/1000)) AS hour, side,
       count(*) AS orders, round(sum(avg_price * filled_qty)) AS notional
FROM liquidations GROUP BY 1, 2 ORDER BY 1 DESC, 2;
```

### Is the liquidation data complete?

Every disconnect of the liquidation stream is written to `stream_gaps` when it reconnects, and the log shows
`storage_service.liquidation_stats` every 5 minutes (and once at shutdown):

```
received = stored + duplicates + dropped + waiting
```

`duplicates` are rows Binance sent twice for the same symbol, side and millisecond (the primary key absorbs them),
`dropped` are rows lost to a failed database write (the line becomes a warning), `waiting` is what is still in
the buffer. Binance's own one-per-second throttle cannot be measured from our side.

```sql
-- every disconnect, newest first (local time)
SELECT stream, to_timestamp(started_ms/1000) AS from_time,
       round((ended_ms - started_ms)/1000.0, 1) AS seconds, reason
FROM stream_gaps ORDER BY started_ms DESC LIMIT 20;

-- liquidations per minute, with a flag for minutes that overlap a gap
SELECT date_trunc('minute', to_timestamp(l.trade_time_ms/1000)) AS minute, count(*) AS rows,
       bool_or(g.stream IS NOT NULL) AS touches_gap
FROM liquidations l
LEFT JOIN stream_gaps g ON g.stream = 'liquidations'
     AND l.trade_time_ms BETWEEN g.started_ms - 60000 AND g.ended_ms + 60000
GROUP BY 1 ORDER BY 1 DESC LIMIT 60;
```

For signals and backtests, treat a window inside a `stream_gaps` row as unknown, not quiet. A gap still open
when the app is closed is not written; `collection_runs` shows that outage. Only the liquidation stream is
tracked today.

An empty table right after start is normal -- liquidations are sporadic. If the log shows
`liquidation_stream.disconnected` repeatedly, run `python tools/smoke_test_binance.py` and look at `[LIQ-WS]`.
`liquidations` has no foreign key to `symbols` on purpose: a symbol listed minutes ago can liquidate before
the next symbols refresh.


## Running on a cloud server (Ubuntu 24.04)

`deploy/setup_ec2.sh` sets up a fresh Ubuntu server (written for an AWS t4g.small) in one run: PostgreSQL 16
tuned for a small machine and reachable only from the server itself, swap, a Python 3.13 environment with only the
collector's packages (`deploy/requirements-collector.txt`), `.env`, migrations, `check_database.py`, the Binance
smoke test, and a systemd service (`daevai`) that restarts after a crash and shuts down cleanly on stop.

Sizing: 2 GiB RAM minimum and a 60 GB disk for 48 hours (defaults: `TRADES_RETENTION_DAYS=2`,
`MARK_PRICE_SAMPLE_SECONDS=60`, about 35 GB). A guard stops the collector cleanly at 92% disk.

Build the approved commit locally with `python tools/build_release.py --revision <commit>`.
It packages tracked files into `reports/releases/daevai-<full-commit>.tar.gz`, stamps
the full commit into `VERSION` and writes a matching `.sha256` file. Local edits,
untracked configuration and Git metadata stay out of the artifact. Keep the
archive and checksum together. For updates, retain a complete backup of the
previous installed application release, record its commit and follow the
database backup and rollback checks in the rollout section below.

For an approved fresh install, transfer both files and verify the received
archive before extracting it. Stop if the checksum fails or `VERSION` differs
from the approved commit. Replace `<commit>` with the full commit in these commands.

```bash
sha256sum --check daevai-<commit>.tar.gz.sha256
mkdir DaevAI
tar -xzf daevai-<commit>.tar.gz -C DaevAI
cd DaevAI
cat VERSION
bash deploy/setup_ec2.sh
```

Day to day: `daevai-status` (one-page health report installed from `deploy/daevai-status.sh`), `sudo journalctl -u daevai -f` (live log),
`sudo systemctl stop daevai` (clean stop), `sudo systemctl start daevai`. Binance blocks some regions (HTTP 451),
which is why the script runs the smoke test before starting. Stop the instance when you are done; a stopped
instance still bills for its disk.

### Updates and database restarts on the server

Ubuntu installs security updates every night (around 06:20 UTC). Once this restarted Postgres for 3 seconds and one
batch of 2,000 trades was lost. Two protections now exist:

- The collector retries a write that fails on a connection-level error (server restarting, connection dropped) at
  1, 2, 4 and 8 seconds before giving up, so a restart of a few seconds loses nothing. The log shows
  `storage_service.flush_retry` and then `storage_service.flush_recovered`. Anything else (a bad row, a missing
  partition) or an outage longer than about 15 seconds is still dropped and logged as `storage_service.flush_failed`.
- `deploy/setup_ec2.sh` excludes Postgres from automatic upgrades and tells `needrestart` to list services instead
  of restarting them. On a server set up earlier, apply the same by hand:

```
echo 'Unattended-Upgrade::Package-Blacklist:: "postgresql.*";' | sudo tee /etc/apt/apt.conf.d/52daevai-no-db-upgrade
sudo mkdir -p /etc/needrestart/conf.d
echo '$nrconf{restart} = "l";' | sudo tee /etc/needrestart/conf.d/90-daevai.conf
```

Postgres updates then wait for you: stop the collector, `sudo apt-get upgrade`, start it again, ideally just after a
4h boundary. Services that need a restart after other updates are listed by `sudo needrestart`; a reboot now and then
(collector stopped first) clears them.

### Checking candles for holes

`python tools/audit_gaps.py` (read-only) lists holes inside the stored candle range, grouped into incidents
("218 symbols missing the 06:44 bar"), says whether each fell between two collector runs (an outage in
`collection_runs`) or inside a run (a failed write), counts bars that still have no taker-buy volume, and prints the
repair command. Options: `--days N` (default 7), `--start/--end YYYY-MM-DD`, `--timeframe 1m`, `--symbols A,B`,
`--strict` (exit 1 if any hole). A full year of 1m data can take a minute or two per timeframe, so narrow it with
`--days`. Run it after any restart or backfill; it does not check the edges (before the first and after the last
stored bar), which the normal backfill handles.

### Full historical backfill on the server

`deploy/run_backfill.sh` runs the whole backfill as one queue, one command at a time (they share Binance's request
limit), while the collector keeps running:

```
setsid nohup bash deploy/run_backfill.sh >/dev/null 2>&1 &
tail -f ~/backfill.log
```

Default queue: candles 4h, 1h; mark-price 1h; candles 15m; mark-price 15m; candles 5m; candles 1m; mark-price 1m,
365 days, all symbols, about 4 days in total. It checks free disk before each stage (4h/1h 5 GB, 15m 10 GB,
5m 25 GB, 1m 75 GB) and skips a stage that will not fit; the 1m stages realistically need a 150 GB volume. It
continues after a failed stage and prints done / failed / skipped at the end; rerun it to fill anything missing
(finished stages are quick no-ops). Only one queue can run at a time. `STAGES="candles:4h candles:1h"` replaces
the queue, `DAYS_BACK` changes the window, `IGNORE_DISK=1` skips the disk check.

Candles now carry taker-buy volume (base and quote; `candles.taker_buy_volume`, `taker_buy_quote_volume`; ROADMAP
gap 1). NULL means unknown, never zero. To deploy on a server that already has data: copy the changed files, run
`python -m alembic upgrade head` (instant, nothing is rewritten), run `python tools/check_database.py`, then
restart the collector, ideally just after a 4h boundary (00, 04, 08, 12, 16, 20 UTC). Candles stored before the
deploy keep NULL until refetched.

Repairing a window (fills taker-buy on old rows, fixes partial bars after a restart, fills an interior hole):

```
python tools/backfill_history.py --symbols all --timeframe 1m --start 2026-11-05 --overwrite
```

`--overwrite` needs `--start` and `--data-type candles`. It replaces the stored rows in that window with Binance's
closed bars (the bar still forming is never stored). Without `--overwrite` an explicit `--start` still refetches the
window but keeps existing rows and only inserts the missing ones. Do not run it together with the queue (shared
request limit).

Enlarging an EC2 disk without downtime: raise the volume size in the AWS console, then on the server run
`lsblk`, `sudo growpart /dev/nvme0n1 1` and `sudo resize2fs /dev/nvme0n1p1` (check the device names first).
The collector's disk guard (92% full) does not stop a running backfill, so the queue has its own watchdog: while a
stage runs it checks free disk every 30 seconds and stops the queue cleanly below 8 GB (`MIN_FREE_STOP_GB`,
`CHECK_SECONDS`), and it logs free disk, available memory and swap in use every 10 minutes. Exit codes: 0 all done,
1 a stage failed, 2 stopped for low disk. On a 2 GB machine, if swap in use stays large in those lines, stop the
queue and restart it later; finished work is kept.

## Phase 4.1 P0-A rollout

### Deployment status

| Gate | Status |
|---|---|
| Production backup (verified readable) | Pending |
| Restore rehearsal on an isolated instance | Pending |
| ARM/Linux resource qualification on a representative host | Pending |
| Complete rollback qualification (startup, restored-position protection, entry behaviour) | Pending |
| Successful PostgreSQL-enabled suite on a prepared database | Pending |
| AWS deployment | Pending (not authorised) |

### Readiness terms

Four different conditions are used below; all follow the configured
`PAPER_TIMEFRAME` (currently `1h`; check the deployed `.env`, do not assume).

- **Minimum warm-up:** 27 contiguous `COMPLETE` bars on `PAPER_TIMEFRAME` (the EMA baseline minimum).
- **Target warm-up:** 120 closed `PAPER_TIMEFRAME` bars, which `--profile paper-warmup` requests.
- **Startup live 1m readiness gate:** per-symbol, cleared only after the startup handoff
  completes and that symbol has a verified live 1m candle. It concerns the 1m stream, not
  strategy history.
- **Historical strategy warm-up readiness:** the symbol has at least the minimum trailing
  contiguous `COMPLETE` strategy bars. `UNKNOWN` and `INCOMPLETE` bars break the run.

A symbol takes new paper entries only when both the live 1m gate and historical warm-up
readiness hold.

### Order of operations

Schema first, then data repair. The backfill writes the new columns, so it cannot run
before the migration, and paper warm-up is read only at service start.

1. Verified backup, restore rehearsal and ARM/Linux resource qualification (below). All pending.
2. **Deployment activation** at a planned 4h boundary (+5 min): stop the service, apply the
   migration, start the service. Record this UTC time as the *deployment activation time*.
   Every stored candle is `UNKNOWN`, so entries stay blocked and open positions stay
   protected. Startup recovery will probably report `candle_recovery_partial` (the REST
   budget is about 2 units per symbol); each symbol's live 1m gate clears on a verified live
   1m close.
3. **Rehabilitation.** Choose the cutoff at deployment time: the most recent completed
   `PAPER_TIMEFRAME` boundary in UTC at or before the moment the job starts. Keep that
   `--end` fixed for every resumption of the same checkpoint. If the cutoff would have to
   change, start a new checkpoint. Run the paper-warmup backfill with the collector running,
   `--max-request-weight` and a checkpoint; repeat the same command to resume.
4. **Verify current trailing coverage.** After the backfill, check the report's
   insufficient-warm-up list and `daevai-status`: each symbol intended to trade needs the
   minimum trailing contiguous `COMPLETE` bars, running through the latest closed bar (the
   live collector supplies bars after the cutoff). Live collection also rebuilds this
   history on its own: once a running symbol has accumulated the minimum clean bars its
   strategy state is ready without a restart.
5. **Second restart: conditional.** Restart only if step 4 shows verified coverage that a
   restart would load and the running service would not already have, and only at a planned
   4h boundary (+5 min). If coverage is not verified, do not restart: resume the backfill
   with a new cutoff and checkpoint, or wait for live bars.
6. Verify with `daevai-status` and the first recovery report.

A runtime socket gap leaves that symbol's `PAPER_TIMEFRAME` bar `INCOMPLETE`, and there
is no live repair. The symbol's entries resume after a repair backfill plus the restart
described above, or after the minimum number of new clean bars (27 hours at the `1h`
default; 4.5 days if the deployment uses `4h`). Before the migration, do not look for
`quality` values: the column does not exist yet. Use `tools/audit_gaps.py` and the existing
`stream_gaps` rows (liquidation-stream disconnects only before P0-A) for pre-migration
reconnect evidence. After activation, count `INCOMPLETE` bars per day from the new
`quality` column or `daevai-status`. Mark-freshness checks (15 s) assume server clock
sync; confirm `timedatectl` reports NTP synchronized.

### Deployment activation time and the evaluation epoch

These are two separate timestamps and must not be conflated.

- **Deployment activation time:** when the P0-A release started against the migrated
  schema (step 2). Record it in `docs/ROADMAP.md`.
- **Evaluation epoch start:** when post-rehabilitation paper evaluation begins, recorded
  once historical warm-up readiness is verified for the evaluated universe and entry
  decisions are eligible. Outcomes are compared only from this time onward; the existing
  epoch filter (`created_ms >= epoch_start`) applies.

Carried paper positions and the existing financial state are preserved across both:
the ledger, balance and open positions are not reset, `paper_state` is not edited, and
nothing is deleted. Positions opened before activation keep being managed by stops,
targets, liquidation checks and fresh-mark expiry, and their outcomes stay in `signal_outcomes`.
They are excluded from the new epoch's evaluation by the epoch filter, not removed.

P0-A adds candle-quality and recovery columns plus a `connection_id` component to
the `stream_gaps` primary key. Existing candles become `UNKNOWN`; only an
authoritative backfill can mark them `COMPLETE`. Run the migration against a
restored copy first. The local implementation was validated on a fresh PostgreSQL
cluster and with legacy rows; that does not replace a restore rehearsal against a
copy of the deployed schema and data.

### Back up without stopping collection for the dump

Recorded database sizes differ (about 173 GB and about 196 GB); measure it with
`SELECT pg_size_pretty(pg_database_size('daevai'))` before sizing the backup volume. A logical `pg_dump` takes a
consistent snapshot while writes continue and does not block readers or writers,
but a full dump can still add substantial disk and I/O load. Start it before the
short migration window, write it to a separate durable volume with enough free
space, use a low parallel-job count, and monitor database latency and free disk.
For directory-format parallel dumps:

```bash
BACKUP_DIR=/mnt/backup                 # separate durable volume; verify free space first
sudo -u postgres pg_dump -Fd -j 2 -f "$BACKUP_DIR/daevai-before-p0-a-$(date -u +%Y%m%dT%H%M%SZ)" daevai
sudo -u postgres pg_restore --list "$BACKUP_DIR/daevai-before-p0-a-<timestamp>" > /dev/null
```

`pg_restore --list` checks that the archive is readable, but is not a restore
test. Restore to an isolated PostgreSQL instance and verify schema, representative
candle ranges, `stream_gaps`, `signals`, `signal_outcomes`, and `paper_state`
before relying on the backup. PostgreSQL documents that `pg_dump` represents a
consistent snapshot while concurrent access continues ([backup documentation](https://www.postgresql.org/docs/current/app-pgdump.html)).

For self-managed EC2, also evaluate an online `pg_basebackup` with WAL or an
EBS snapshot recovery path. A plain EBS snapshot is crash-consistent; use a
PostgreSQL-aware flush/quiesce procedure or a verified WAL recovery plan. If the
database and WAL live on multiple volumes, coordinate a multi-volume snapshot.
Restore the snapshot or base backup to an isolated instance and run PostgreSQL
recovery checks before calling it a valid rollback point ([AWS PostgreSQL backup guidance](https://docs.aws.amazon.com/whitepapers/latest/optimizing-postgresql-on-ec2-using-ebs/postgresql-backups.html), [EBS snapshot consistency](https://docs.aws.amazon.com/ebs/latest/userguide/ebs-copying-volume.html)).

### Historical candle rehabilitation

Set the cutoff at deployment time (see the order of operations): a completed UTC
boundary of the profile's timeframe. The value below is a placeholder, not a date to reuse.

```bash
CUTOFF=<UTC-boundary, e.g. YYYY-MM-DDTHH:00:00+00:00>
```

Start with estimates; these commands do not create partitions or change candles:

```bash
python tools/backfill_history.py --symbols all --profile paper-warmup --end "$CUTOFF" --estimate
python tools/backfill_history.py --symbols all --profile research-4h --end "$CUTOFF" --estimate
```

`paper-warmup` selects the prior 120 closed `PAPER_TIMEFRAME` bars (target warm-up;
`PAPER_TIMEFRAME` is currently `1h`), not the short 1m restart-reconstruction window. It
reports symbols with fewer than the 27-bar minimum of trailing contiguous verified
strategy bars. `research-4h` selects the preceding
365 days of 4h candles for the active exchange universe. Use the latter as the
first research rehabilitation window; it does not include delisted symbols and
therefore does not remove survivorship bias. Estimates report bars and an upper
bound on kline request weight. They do not predict compressed database growth;
check free disk and table growth while staging the work. At the historical
817-symbol universe, the windows represent up to about 98,040 default-1h paper
bars or 1.79 million 4h rows, before excluding already verified or unavailable bars.

Run each approved window with a fixed `--end` (the cutoff chosen at deployment, unchanged across
resumptions of that checkpoint), a request cap, and a checkpoint:

```bash
python tools/backfill_history.py --symbols all --profile paper-warmup --end "$CUTOFF" --max-request-weight 1000 --checkpoint reports/paper-warmup.json
python tools/backfill_history.py --symbols all --profile research-4h --end "$CUTOFF" --max-request-weight 1000 --checkpoint reports/research-4h.json
```

Repeat the same command, cutoff and checkpoint to resume after a budget stop or process
restart. Each page is committed before its cursor advances. Use a new checkpoint
to restart a window. The tool prints complete-row coverage;
`python tools/audit_gaps.py --timeframe 4h --days 365` reports interior holes. Run only
one repair job at a time and watch storage, I/O, and the request budget. This
runbook does not authorize a large repair on AWS.

Runtime kline disconnect records stay `UNRESOLVED` because the socket's symbol
set is not persisted with each gap. Reconcile the affected window with the gap
audit and authoritative backfill. After independently verifying the repaired
coverage, an operator may advance the specific row:

```sql
UPDATE stream_gaps
SET recovery_status = 'MANUALLY_VERIFIED'
WHERE stream = 'kline_1m' AND connection_id = '<connection-id>'
  AND started_ms = <started-ms> AND recovery_status IN ('UNRESOLVED', 'PARTIAL');
```

Do not mark a gap recovered from reconnection alone. Trade, mark-price and
liquidation gaps remain `NOT_RECOVERABLE` because those observations cannot be
replayed by the candle endpoint.

### Resource gate for the existing host

The recorded host is a t4g.small with about 1.8 GiB usable RAM and historically
about 0.9 GiB available alongside PostgreSQL and collection. Those are historical
observations, not a fresh AWS capacity check. The matched local 817-symbol fixture
near the end of a 4h bucket uses about 842 MiB process RSS during aggregation and
509 MiB during isolated recovery. These are separate stages, not additive memory.
The Windows synthetic process excludes live socket buffers, PostgreSQL, paper
warmup, production storage queues and other services; it cannot certify ARM/Linux
headroom. The 214/503 MiB historical samples are not capacity limits.

For deployment planning, reserve at least 1.1 GiB for the collector (the larger
measured synthetic peak plus 25%), then account for measured PostgreSQL and other
resident services separately. Require at least 512 MiB `MemAvailable` at the
observed combined startup peak, without sustained swapping or OOM pressure. These
are conservative release gates, to be checked on a representative ARM/Linux
rehearsal across the full 4h cycle; increase capacity if the gates cannot be met.
The old 0.9 GiB available observation alone does not establish sufficient headroom.
Record loop lag and actual mark-observation age under that load, including database
I/O and real WebSocket connections. Production restore rehearsal, migration,
resource validation and service restart remain separate deployment gates.

### Apply the schema change

Take the verified backup while collection is running. For the migration itself,
stop the collector briefly so its final buffers flush and the schema lock is
predictable. Apply at a planned 4h boundary and record the UTC time as the deployment activation time.
Paper evaluation resumes under a new evaluation epoch only after rehabilitation and verified
warm-up readiness (see "Deployment activation time and the evaluation epoch"); the ledger and
carried positions are not reset.

On the Linux collector host, from the project root:

```bash
sudo systemctl stop daevai
.venv/bin/alembic current
PGOPTIONS='-c lock_timeout=5s' .venv/bin/alembic upgrade head
.venv/bin/alembic current
sudo systemctl start daevai
sudo systemctl status daevai --no-pager
sudo journalctl -u daevai --since '-30 min' --no-pager | grep -E 'candle_recovery|daevai.ready'
sudo /usr/local/bin/daevai-status
```

Expected startup logs include `market_service.candle_recovery_complete` or
`market_service.candle_recovery_partial`. A partial result means the REST budget,
venue response, or stored coverage left at least one explicit gap; check
`daevai-status` for per-symbol freshness and recent gap recovery states. Missing and
legacy `UNKNOWN` candles remain unusable for paper decisions and backtests. The
startup recovery cap is 1,000 Binance request-weight units, with 250 reserved for
the post-socket handoff and the remainder shared with the initial pass. New paper
entries are independently gated per symbol until handoff completes and that symbol
has a verified live 1m candle. Stops, targets, liquidation checks and fresh-mark
expiry for restored positions use an independent mark-price socket started before
candle reconciliation. Until current valid marks arrive, stream health is degraded;
paper health identifies held symbols without current marks. Startup failure or
cancellation closes this early socket through the normal manager shutdown path.
Later verified live coverage can release a symbol's operational entry gate, but
the historical `PARTIAL` status and original missing/failure counts remain intact.
Do not mark a persisted runtime kline gap repaired without verified manual repair.

### Application rollback with the P0-A schema

The schema is retained on rollback: nothing is dropped and no unique index is
added. The pre-P0-A application's `upsert_stream_gaps()` targets
`ON CONFLICT (stream, started_ms)`, which PostgreSQL rejects at head
`f4a1c9d2e730` (SQLSTATE `42P10`: no matching unique constraint), and a
two-column unique index would wrongly reject gaps from different connections that
start in the same millisecond. The rollback release therefore changes one thing in
the pre-P0-A code: the conflict target names the primary-key constraint
(`ON CONFLICT ON CONSTRAINT stream_gaps_pkey DO NOTHING`), which is valid at both
`d8b3f6a1c492` and `f4a1c9d2e730`.

**Artifact.** `deploy/rollback/pre-p0a-stream-gaps-compat.patch` applies to the
pre-P0-A revision (`patch -p1` from its project root) and contains exactly three files:

- `storage/repository.py`: the writer change above;
- `storage/migrations/versions/f4a1c9d2e730_candle_quality_and_stream_recovery.py`:
  byte-identical to the P0-A migration (not a new migration), so the rollback tree's
  Alembic head, `alembic upgrade head` and `tools/check_database.py` agree with the
  upgraded database instead of reporting a false "run `alembic upgrade head`";
- `tests/test_stream_gap_schema_compat.py`: the qualification tests below.

Regenerate the patch whenever the P0-A migration changes. Record SHA-256 values
for the patch and the migration in the release manifest (values for this revision
are listed at the end of this section).

**Authorization.** The legacy rollback application lacks the P0-A entry-quality safeguards:
it does not gate paper entries on bar completeness, quality or the per-symbol live 1m
readiness gate. Its use is not authorised until startup, protection of restored positions
and entry behaviour have been qualified (step 6 below) and the owner approves. The gap-writer
probe qualifies gap persistence only.

**What the rollback release does and does not do.** It restores the pre-P0-A
collector and paper service. It has none of the P0-A candle-quality or paper
safeguards: its candle writes get the schema defaults (`UNKNOWN`, `UNKNOWN`,
`recovered = false`), its gap rows get an empty `connection_id`, `recoverable =
false` and `NOT_RECOVERABLE`, and it does not gate paper entries on bar
completeness. Treat paper results from that window as outside the P0-A evidence
epoch. Do not run `backfill_history.py --overwrite` on it: the old overwrite path
changes candle values without updating quality.

**Qualification (isolated PostgreSQL restored to head `f4a1c9d2e730`; never production):**

1. Apply the patch to a clean checkout of the pre-P0-A revision and verify it
   reproduces the three files byte for byte.
2. Run the full suite there with `DAEVAI_RUN_DB_TESTS=1`. The probe
   `test_legacy_writer_against_p0a_schema` seeds two gaps with the same stream and
   start time, different connection IDs and recovery statuses, plus a paper-state
   sentinel; writes one legacy-shaped event twice through the real writer; and
   asserts one insert, an idempotent retry, preserved existing rows and metadata,
   an unchanged paper-state row and an unchanged Alembic head.
3. Confirm the negative control: the same probe against the unpatched pre-P0-A
   writer fails with "no unique or exclusion constraint matching the ON CONFLICT
   specification".
4. Return to the P0-A release on the same data and run its suite with
   `DAEVAI_RUN_DB_TESTS=1`; `TestReturnToP0AAfterRollback` checks that rows written
   by the rollback release coexist with P0-A rows and are idempotent.
5. Rehearse startup and health checks of both releases, including
   `tools/check_database.py`, on the restored copy.
6. Qualify the parts the gap probe does not cover, on the restored copy: clean startup of
   the rollback release against the migrated schema; restored positions still protected by
   stops, targets and expiry; and entry behaviour (new entries are either deliberately
   disabled for the rollback window or explicitly accepted without the P0-A safeguards).
   Record the decision. This step is pending.

**Rollback procedure.** Stop the failed release; keep the database at head and keep
paper state; check out the qualified rollback release; verify
`alembic current` reports `f4a1c9d2e730 (head)`; start it at a planned 4h boundary
if possible; verify gap persistence, candle and mark health, and protection of
restored positions. Returning to P0-A afterwards is a restart of the P0-A release:
candles written during the rollback window are `UNKNOWN` and need the
`paper-warmup` backfill and a second restart (see the rollout order). If no
qualified artifact exists, keep the service stopped and escalate. Identify both
releases by commit and retain full application-release backups.

Results recorded for this revision (local PostgreSQL 16 scratch database, not AWS):
rollback release 511 passed, 1 skipped with the PostgreSQL tests enabled (the skip
is the optional `psutil` test); P0-A release 554 passed, 1 skipped on the same
database; negative control failed as expected. Patch SHA-256
`d4afae65673da301a2bed383e9d4ab8a11780a92d81a4013584cf72f2aab50c4`; P0-A
migration SHA-256 `6a4da9e533caf0884f5d3ce6f9347268b81c2c88a6bf461f7a1589732673e05b`.
These measure local behaviour only; the restore rehearsal above remains a deployment gate.

A schema downgrade to `d8b3f6a1c492` drops candle quality and recovery metadata
and is refused (nothing is deleted) if two `stream_gaps` rows differ only by
`connection_id`; export or merge those rows first. It requires separate
approval and a verified backup. Keep that backup until the release is accepted.

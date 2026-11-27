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

For the 2026-11-26 P0-A implementation, those scoped lint/type checks passed and
the full suite reported 515 passed, 6 skipped. The broader `ruff check .` and
`mypy --explicit-package-bases market/ core/ shared/ tests/ tools/` commands still
report findings in unrelated legacy files; counts and the affected file groups are
recorded in `docs/engineering/11_RECONCILED_IMPLEMENTATION_PLAN.md` §12. Do not
describe the repository-wide checks as clean until that backlog is resolved.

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

```
# from your PC, in the project folder (PowerShell), without .env / .venv / .git
tar --exclude=.venv --exclude=.git --exclude=.env --exclude=__pycache__ -czf daevai.tgz .
scp -i your-key.pem daevai.tgz ubuntu@<server-ip>:~
# on the server
mkdir DaevAI && tar -xzf daevai.tgz -C DaevAI && cd DaevAI
sed -i 's/\r$//' deploy/*.sh deploy/*.txt     # only if the files came from Windows
bash deploy/setup_ec2.sh
```

Day to day: `daevai-status` (one-page health report), `sudo journalctl -u daevai -f` (live log),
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

P0-A adds candle-quality and recovery columns plus a `connection_id` component to
the `stream_gaps` primary key. Existing candles become `UNKNOWN`; only an
authoritative backfill can mark them `COMPLETE`. Run the migration against a
restored copy first. The local implementation was validated on a fresh PostgreSQL
cluster and with legacy rows; that does not replace a restore rehearsal against a
copy of the deployed schema and data.

### Back up without stopping collection for the dump

The historical database size was about 196 GB. A logical `pg_dump` takes a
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

Start with estimates; these commands do not create partitions or change candles:

```bash
python tools/backfill_history.py --symbols all --profile paper-warmup --end 2026-11-26T12:00:00+00:00 --estimate
python tools/backfill_history.py --symbols all --profile research-4h --end 2026-11-26T12:00:00+00:00 --estimate
```

`paper-warmup` selects the prior 120 closed `PAPER_TIMEFRAME` bars (1h by default),
not the short 1m restart-reconstruction window. It reports symbols with fewer than
27 trailing contiguous verified strategy bars. `research-4h` selects the preceding
365 days of 4h candles for the active exchange universe. Use the latter as the
first research rehabilitation window; it does not include delisted symbols and
therefore does not remove survivorship bias. Estimates report bars and an upper
bound on kline request weight. They do not predict compressed database growth;
check free disk and table growth while staging the work. At the historical
817-symbol universe, the windows represent up to about 98,040 default-1h paper
bars or 1.79 million 4h rows, before excluding already verified or unavailable bars.

Run each approved window with a fixed `--end`, a request cap, and a checkpoint:

```bash
python tools/backfill_history.py --symbols all --profile paper-warmup --end 2026-11-26T12:00:00+00:00 --max-request-weight 1000 --checkpoint reports/paper-warmup.json
python tools/backfill_history.py --symbols all --profile research-4h --end 2026-11-26T12:00:00+00:00 --max-request-weight 1000 --checkpoint reports/research-4h.json
```

Repeat the same command and checkpoint to resume after a budget stop or process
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
predictable. Apply at a planned 4h boundary and verify readiness before resuming
paper evaluation. The first post-deploy paper bar starts a new evidence epoch;
record its UTC time.

On the Linux collector host, from the project root:

```bash
sudo systemctl stop daevai
.venv/bin/alembic current
PGOPTIONS='-c lock_timeout=5s' .venv/bin/alembic upgrade head
.venv/bin/alembic current
sudo systemctl start daevai
sudo systemctl status daevai --no-pager
sudo journalctl -u daevai --since '-30 min' --no-pager | grep -E 'candle_recovery|daevai.ready'
sudo /usr/local/bin/deavai-status
```

Expected startup logs include `market_service.candle_recovery_complete` or
`market_service.candle_recovery_partial`. A partial result means the REST budget,
venue response, or stored coverage left at least one explicit gap; check
`deavai-status` for per-symbol freshness and recent gap recovery states. Missing and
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

Before deployment, qualify a rollback release against an isolated restore at
Alembic head `f4a1c9d2e730`. The pre-P0-A application's `upsert_stream_gaps()`
targets `ON CONFLICT (stream, started_ms)`, which PostgreSQL rejects at that
head with SQLSTATE `42P10`. Adding a two-column unique index would prevent
retaining gaps from different connections that start in the same millisecond.

1. Build the rollback release from the chosen application revision with the
   compatible writer targeting `(stream, connection_id, started_ms)`. Keep
   current P0-A writers and paper safeguards where the rollback permits. A
   pre-P0-A producer lacks connection metadata, so its compatibility writer
   relies on the schema's empty connection ID and conservative recovery defaults.
   Qualify the entire release, including candle quality and paper protection,
   before allowing paper entries. The writer probe qualifies only gap persistence.
2. On isolated PostgreSQL, seed two gaps with the same stream and start time,
   different connection IDs and recovery statuses, and a paper-state sentinel.
   Exercise the rollback release's actual writer twice with one legacy-shaped
   event. Verify one insert, an idempotent retry, preserved existing rows and
   metadata, unchanged paper state and unchanged Alembic head. Rehearse startup,
   health checks and a return to the P0-A release against the same restored data.
3. Identify both releases by commit, verify a SHA-256 manifest for each versioned
   artifact, and retain complete application-release backups. Align the permanent
   manifest workflow with P0-D.
4. If rollback is needed, stop the failed release before selecting the qualified
   artifact. Keep the database at the current head, retain paper state, then start
   the qualified release and verify gap persistence, candle and mark health, and
   protection of restored positions. If no compatible artifact is qualified,
   keep the service stopped and escalate.

A schema downgrade to `d8b3f6a1c492` drops candle quality and recovery metadata
and can delete gap rows the old key cannot represent. It requires separate
approval and a verified backup. Keep that backup until the release is accepted.

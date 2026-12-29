# 01 — Compute & Storage Reality Check (`TASK-CMP-*`)

This document anchors every backtesting, data-engineering, statistical, and ML decision in **measured hardware reality** across both the production collector host and the local research workstation.

---

## 1. Hardware Inventory

| Resource | Production AWS EC2 (`t4g.small`, ARM64) | Local Workstation (Windows, audited 2026-12-27) |
| --- | --- | --- |
| **OS / Python** | Ubuntu 24.04, Python 3.13 (`[D]` `RUNBOOK.md`) | Windows (build 26300), Python 3.11.9 in benchmark logs (`[D]`) |
| **CPU** | `t4g.small` (burstable ARM64; vCPU/credit budget unprofiled `[D]`) | AMD Ryzen 7 7840HS, **8 cores / 16 threads** (`[H]`) |
| **RAM** | **~1.8 GiB usable** (2 GB class), **2 GB swap** (`[D]` `setup_ec2.sh`) | **15.19 GB total** *(only **1.02 GB free** during audit with desktop apps open `[H]`)* |
| **GPU** | None (`[D]`) | **NVIDIA GeForce RTX 4060 Laptop GPU, 8,188 MiB VRAM** (7,957 MiB free `[H]`); Radeon 780M iGPU |
| **Disk / DB** | **774 GB disk**, **~404 GB used (53%)**, **~396 GB PostgreSQL DB** (`[O]` 2026-12-13) | **643.5 GB free** on `C:` (309.3 GB used `[H]`) |
| **Observed Memory Pressure** | Collector RSS: **~100 MB → 682 MB in ~45.5 h (~13 MB/h, M01)**; **428 MB avail, 362 MB swap used** (`[O]`) | Plan **4–8 GB** usable RAM while working interactively, or **10–12 GB** during dedicated headless runs |

> [!WARNING]
> **Hard boundary:** The `t4g.small` production host **cannot** host full-universe backtests, feature materialization, block bootstraps, GBDT training, foundation models, or even safe unthrottled SQL `lag()` audits over `1m` tables (`work_mem = 4MB` spills heavily to disk). Its sole job is **reliable 24/7 ingestion, Postgres storage, and lightweight paper trading**.

> [!NOTE]
> The Python version split (`3.11.9` local benchmark logs vs `3.13.18` Q01 Linux vs `3.13` prod) and architecture split (`x86_64` Windows vs `ARM64` Linux) remain unqualified (`F05`). Pin one reproducible research Python minor version locally when building the Parquet/ML environment.

---

## 2. Measured Codebase Benchmarks & Extrapolations

### 2.1 Collector & Recovery (`[D]` `phase41_review3_benchmark.json`, `P0A_OPERATIONAL_STABILIZATION.md`)
- Fixture: **817 symbols × 479 1m bars** (391,343 observations), Windows host, simulated DB/REST.
- Interpreter baseline: **~69 MiB RSS**.
- Isolated aggregation peak: **841.7–842.9 MiB RSS** (~773 MiB incremental, ~2.07 KiB/candle).
- Isolated startup recovery peak: **508.6–510.3 MiB RSS** (817 DB sessions, 0 REST weight; 9.76–18.12 s).
- Event-loop lag: **256–505 ms** max lag during aggregation bursts.
- `P0-A` planning floor (`11 §12`, `RUNBOOK.md`): **≥ 1.1 GiB collector allowance** + PostgreSQL + **≥ 512 MiB `MemAvailable` at peak** = **more headroom than a 1.8 GiB `t4g.small` reliably provides** before counting the **M01** leak.

### 2.2 Backtest Engine (`[D]` `p1a_followup_benchmark.json`, `p1a_final_phase_profile.json`, `p1b_review_benchmark_matrix.json`)
- **Mark-mode scaling (Windows 8C/16T, PG 18.6, 4h bars, 1 yr = 2,190 bars/symbol):**
  - `120 × 2,190` (262,800 marks): **11.2 s** median, **301.4 MiB** RSS.
  - `519 × 2,190` (1,136,610 marks): **41.1 s** median (range **30.9–61.9 s**!), **860.3 MiB** RSS (**+274.6 MiB** vs trade mode).
  - `817 × 2,190` (1,789,230 marks): **69.4 s** median, **1,272.4 MiB** RSS (**+427.2 MiB** vs trade mode).
- **Phase profile (`p1a_final_phase_profile.json`, single run, 519 × 2,190, total 31.16 s):**
  - SQL + Python row normalization (trade + mark + funding): **19.57 s (62.8%)**.
  - Canonical JSON SHA-256 input hashing: **6.39 s (20.5%)** (`_hash_mark_rows`: 2.69 s).
  - **Actual strategy replay + metrics + sensitivity: 2.56 s (8.2%).**
  - Manifest + publish: **0.21 s (0.7%)**.
- **Row-cap wall:** `MAX_MARK_ROWS = 2,000,000` (`backtest/mark.py`).
  - `519 × 8,760` (1 yr 1h) = **4,546,440 marks** (**2.27× over cap — rejected!**).
  - `817 × 8,760` (1 yr 1h) = **7,156,920 marks** (**3.58× over cap**).
  - Max symbols allowed for 1 yr of `1h` = **228 symbols**; for 1 yr of `15m` = **57 symbols**.
- **P1-B diagnostics overhead:** Negligible (< 0.1 s write/finish for 430–470 trades; ~1.55–1.58 KiB/trade retained at 20k high-churn). Note `diagnostics.json` scales with symbol count (~487 B/symbol; 706 KB at 817 symbols) — high-turnover × 817-symbol combined run has not been benchmarked.

### 2.3 P1-C Causal Feature Engine (`[D]` `p1c_r03f_resource_matrix.json`, `6e8f013`)
- Single-threaded pure-Python throughput on **in-memory synthetic inputs** (no DB/network I/O!):
  - Representative `519 × 2,190` (1.14M decisions): **17.7k decs/s compute (64.2 s)** / **8.9k decs/s encoded+hashed (128.1 s)**.
  - Stress `817 × 2,190` (1.79M decisions): **16.6k decs/s compute (108.1 s)** / **8.5k decs/s encoded+hashed (209.8 s)**.
  - **Canonical JSON + SHA-256 nearly doubles runtime (+94% to +99%).**
  - Superlinear key scaling: `400 → 800` keys took `2.194×` time; at `2,000` keys incremental rate fell to `13.8k decs/s` with `p99 = 258 ms`.
- **Extrapolated P1-C wall time (excluding DB I/O):**

| Dataset | Symbol-Decisions | Compute-Only (~16.6k/s) | Encoded + Hashed (~8.5k/s) |
| --- | ---: | ---: | ---: |
| 100 sym × 1 yr 15m | 3,504,000 | ~3.5 min | ~6.8 min |
| 500 sym × 1 yr 15m | 17,520,000 | ~17.6 min | ~34.2 min |
| 500 sym × 3 yr 15m | 52,560,000 | ~52.9 min | ~1.71 hr |
| 100 sym × 1 yr 1m | 52,560,000 | ~52.9 min | ~1.71 hr |
| **500 sym × 1 yr 1m** | **262,800,000** | **~4.41 hr** | **~8.56 hr** |
| **500 sym × 3 yr 1m** | **788,400,000** | **~13.23 hr** | **~25.68 hr** |

### 2.4 Storage Growth & Missing Indexes (`[D]`, `[S]`)
- **EC2 Postgres sizing (`deploy/setup_ec2.sh`):** `max_connections=40`, `shared_buffers≈256MB`, `effective_cache_size≈800MB`, `work_mem=4MB`, `maintenance_work_mem=64MB`, `synchronous_commit=off`, disk guard stops collector at **92%**.
- **Measured growth snapshots (`ROADMAP.md`, `RUNBOOK.md`):**
  - Raw `trades`: ~8.7–13.9 GB/day (retention `TRADES_RETENTION_DAYS=2` on EC2).
  - Unsampled `mark_prices`: **~3.8 GB/day (~115 GB/month)**; sampled at 60 s: **~0.13 GB/day**.
  - **Reported DB progression:** 114 GB → 173 GB → 196 GB → **~396 GB** (`[O]` 2026-12-13, raw breakdown pending — *must verify which tables dominate the jump from 173/196 GB to 396 GB!*).
- **Missing partitioning / indexes (`[S]` `storage/migrations/`):**
  - `mark_prices` and `open_interest`: **plain unpartitioned tables, no timestamp index, no retention drop policy**.
  - `candles`: has `(open_time_ms)` only — **no `(timeframe, open_time_ms)` composite index** (audits scan all timeframes).
  - `signals`: **no index on `status`** (queries for unresolved / `ORDERED` scan broadly).
- **Local Parquet footprint estimate:** Compressed ZSTD Parquet for **500 symbols × 1 yr of `4h`/`1h`/`15m`/`5m`/`1m` OHLCV + taker-buy + mark OHLC + funding settlements** takes only **~1–5 GB** on the 643 GB free SSD (vs ~173–396 GB in Postgres B-trees + MVCC + WAL + raw trades).

---

## 3. Recommended Compute Topology

```mermaid
flowchart LR
    subgraph AWS["AWS t4g.small (1.8 GiB RAM) - Collection Only"]
        COL["MarketService + StorageService"] --> PG["Postgres 16 (Retained Hot Data)"]
        COL --> PAP["PaperTradingService (1-2 Light Portfolios)"]
    end
    PG -- "Periodic Incremental Export (Low-Priority Read-Only)" --> PQ["Local Parquet Store (ZSTD, Partitioned by tf/month)"]
    subgraph LOCAL["Local Workstation (Ryzen 7840HS + 15 GB RAM + RTX 4060 8 GB)"]
        PQ --> DUCK["DuckDB / Polars Vectorized Research + Features"]
        DUCK --> GBDT["LightGBM / XGBoost / Scikit-Learn / Fast Bootstrap (CPU)"]
        DUCK --> VER["Event-Loop Backtester (Final Candidate Confirmation Only)"]
        PQ --> GPU["Optional E07 GPU Ablations (Kronos-mini/small/base, Chronos-Bolt, FinBERT)"]
    end
```

### What Runs Where
- **AWS `t4g.small`:** Collector, PostgreSQL, minimal paper trading, read-only health/status API (`MemoryMax=200M`, `Nice=10` once built). **Never** ML, research sweeps, or full-table `audit_gaps`.
- **Local CPU (`Ryzen 7840HS`, cap worker RSS ≤ 6 GB interactive / ≤ 10 GB dedicated):** DuckDB/Polars ETL, vectorized features, `E00`–`E05` training, CPCV/SPA/block bootstrap on return matrices, final Python `Backtester` confirmation.
- **Local GPU (`RTX 4060 8 GB VRAM`):** Strictly late-stage `E07` experiments (`Kronos-mini 4.1M`, `Kronos-small 24.7M`, `Kronos-base 102.3M` zero-shot or LoRA; `Chronos-Bolt-small`; local `FinBERT`). **Out of scope:** Kronos-large (499.2M) full fine-tuning, self-hosted large LLMs, multi-GPU TabFM, raw full-depth order books across 500+ symbols.
- **Cloud Burst (Optional, only if `E00`–`E05` prove edge):** Short-lived spot CPU/GPU only for confirmed heavy training runs — never always-on infrastructure.

---

## 4. Task Breakdown (`TASK-CMP-*`)

### `TASK-CMP-01` — Measure Actual 396 GB Table Breakdown & Disk Runway
- **Severity:** `P0-Crit` | **Machine:** `AWS` | **Effort:** `S` (1 h) | **Depends on:** None
- **Evidence:** `[O]` 396 GB DB / 404 GB disk used (53%) vs earlier 173–196 GB reports.
- **Root Cause:** Unexplained ~200 GB growth; `mark_prices` and `open_interest` have no retention policy, and `trades` partition dropping may be lagging or misconfigured.
- **Action:** Run read-only `pg_total_relation_size()` report (grouped by parent table for partitioned tables, with `statement_timeout = '5s'`), verify `TRADES_RETENTION_DAYS`, `MARK_PRICE_SAMPLE_SECONDS`, `autovacuum` dead tuples, and WAL size. Save redacted output to `docs/engineering/evidence/`.
- **Acceptance Criteria:** Exact per-table byte totals attached; GB/day growth rate computed; projected date to hit 85% (dashboard red) and 92% (collector stop guard) recorded.

### `TASK-CMP-02` — Add Retention/Partitioning Design for `mark_prices` & `open_interest` + Missing Indexes
- **Severity:** `P1-High` | **Machine:** `LOCAL-CPU` → `AWS` | **Effort:** `M` (1–2 d) | **Depends on:** `TASK-CMP-01`
- **Location:** `storage/migrations/`, `storage/models.py`, `storage/partitions.py`.
- **Root Cause:** `mark_prices` (~3.8 GB/day unsampled) and `open_interest` are plain unpartitioned tables with no timestamp index or retention; `candles` lacks `(timeframe, open_time_ms)`; `signals` lacks `(status)`.
- **Action:**
  1. Design Alembic migration adding `candles (timeframe, open_time_ms)` index (`CREATE INDEX CONCURRENTLY` to avoid locking live ingestion!) and partial index on `signals(created_ms, signal_id) WHERE status <> 'INVALID'`.
  2. Plan time-based retention or monthly partitioning + archival-to-Parquet for `mark_prices` (retaining `mark_price_klines` permanently for replay) and `open_interest`.
  3. Update `storage/models.py` so declared indexes match migrations.
- **Acceptance Criteria:** Tested on a scratch PG 16 instance (not prod directly) with `EXPLAIN ANALYZE` proving index use on `1m` freshness, unresolved signal fetch, and mark retention cleanup.

### `TASK-CMP-03` — Build Local Parquet + DuckDB/Polars Research Export Layer
- **Severity:** `P1-High` | **Machine:** `LOCAL-CPU` | **Effort:** `M` (2–3 d) | **Depends on:** `TASK-INF-01` (`backfill_history.py` fix), `TASK-CMP-01`
- **Root Cause:** 83.3% of replay wall time is Postgres row normalization + canonical JSON SHA-256 hashing; pure-Python mark replay OOMs/rejects 1 yr of `1h` across 519 symbols (`4.55M > 2M` cap).
- **Action:**
  1. Write a read-only chunked exporter (`symbol`/`month` batches, `REPEATABLE READ`, `statement_timeout='30s'`, `yield_per=5000`, **never** competing with collector peak hours) that dumps `candles`, `mark_price_klines`, `funding_settlements`, `funding_settlement_issues`, `open_interest`, and `symbols` into ZSTD-compressed local Parquet partitioned by `table/timeframe/year_month`.
  2. Emit a lightweight immutable snapshot manifest (file list, byte sizes, SHA-256 per Parquet file — solving `F12` cleanly without re-hashing every Python tuple on every run!).
  3. Expose a DuckDB/Polars query helper honoring `development_end_ms` holdout gating (`doc 12`).
- **Acceptance Criteria:** Export of 1 yr × 519 symbols × `4h`+`1h` completes on local disk < 5 GB; DuckDB/Polars feature load < 2 s (vs 23–45 s Postgres load); repeated runs reuse the cached Parquet manifest with zero DB queries.

### `TASK-CMP-04` — Raise/Stream `backtest` 2M Mark-Row Cap Without Loading Whole Universe Into RAM
- **Severity:** `P2-Med` | **Machine:** `LOCAL-CPU` | **Effort:** `M` (2 d) | **Depends on:** `TASK-CMP-03`
- **Location:** `backtest/mark.py`, `backtest/data.py`, `backtest/engine.py`.
- **Root Cause:** `MAX_MARK_ROWS = 2,000,000` blocks 1 yr of `1h` across 519 symbols (4.55M rows) because all `Bar` and `MarkBar` dataclass objects are held simultaneously in memory (~757 MiB RSS per 1M mark rows!).
- **Action:** Stream window-by-window (e.g., monthly chunks with warm-up/carryover state) OR read compact NumPy/Arrow columnar arrays from Parquet instead of Python dataclass dicts. Keep deterministic bit-identical results against current `Backtester`.
- **Acceptance Criteria:** Full 519-symbol × 1 yr `1h` mark-mode replay completes locally under **2 GB peak RSS** and matches existing `4h` fixtures byte-for-byte.

### `TASK-CMP-05` — Right-Size Production Collector Host (After Fixing M01)
- **Severity:** `P2-Med` | **Machine:** `AWS` | **Effort:** `S` (decision + optional resize) | **Depends on:** `TASK-INF-16` (`M01` root cause)
- **Action:** After isolating/fixing `M01` and running an ARM64 Linux resource trace, compare actual steady-state + startup-peak RSS (collector + PG + future 200 MB API) against `t4g.small` (1.8 GiB usable). If `MemAvailable < 512 MiB` at peak, budget upgrade to `t4g.medium` (4 GiB RAM) rather than gambling on swap thrashing.
- **Acceptance Criteria:** Documented ARM64 peak RSS + CPU + EBS IOPS trace proving ≥ 512 MiB peak headroom with zero sustained swap activity.

### `TASK-CMP-06` — Add Dedicated Local Research Environment (`requirements-research.txt`)
- **Severity:** `P3-Low` | **Machine:** `LOCAL-CPU` | **Effort:** `S` (0.5 d) | **Depends on:** None
- **Root Cause:** `deploy/requirements-collector.txt` properly excludes ML libs, while root `requirements.txt` mixes collector, dev, `torch`, `xgboost`, `lightgbm`, and lacks `polars`, `duckdb`, `pyarrow`, `scipy`, `statsmodels`, `arch`.
- **Action:** Split into `deploy/requirements-collector.txt` (minimal AWS), `requirements-dev.txt` (core + pytest/mypy/ruff), and `requirements-research.txt` (`polars`, `duckdb`, `pyarrow`, `scipy`, `statsmodels`, `lightgbm`, optional `xgboost`/`optuna`, optional `torch` CUDA wheel note for RTX 4060).
- **Acceptance Criteria:** Clean reproducible venv install locally without inflating EC2 disk; `deploy/` remains untouched by ML dependencies.

### `TASK-CMP-07` — Investigate Extra Mark-Mode SQL Statements & Windows Benchmark Jitter
- **Severity:** `P3-Low` | **Machine:** `LOCAL-CPU` | **Effort:** `S` (0.5 d) | **Depends on:** None
- **Evidence:** `[D]` `p1a_followup_benchmark.json` shows total SQL statements jumping `7→25` (15 syms), `37→151` (519 syms), `59→241` (817 syms) while `mark_selects` is only `1 / 13 / 21` — leaving `18 / 114 / 182` unexplained extra queries; 4h mark SQL plan uses Bitmap Heap Scan + Sort + Limit; Windows mark wall times swung 2× (30.9–61.9 s).
- **Action:** Profile query origins (likely per-chunk session setup / `BEGIN` / savepoints / `SET LOCAL` inside `BoundRead`), document them, and switch CI/perf regression checks to deterministic CPU/op-count or isolated pinned benchmarks.
- **Acceptance Criteria:** Every SQL statement accounted for; unnecessary round-trips removed where safe.

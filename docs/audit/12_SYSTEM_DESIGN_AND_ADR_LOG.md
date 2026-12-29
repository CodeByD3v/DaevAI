# 12 — System Design & Architecture Decision Log (ADRs)

> [!IMPORTANT]
> **Docs-Only Architecture Reference (2026-12-27):** Consolidates **every major system-design decision** taken across DaevAI's history — what was built, **why it was chosen**, **what alternatives were rejected or deferred, and why** — grounded in baseline `main` `803247334741b919ddedb011ec29e726bec4b1fa` (post-PR #25 merge). *(Note: `origin/main` has since advanced to `36cc63f` via PR #26 merging the `P1-D` spec and `P1-C` post-merge reconciliation, and draft PR #27 `codex/p1d-walk-forward-robustness` is open — this doc notes that boundary without altering code.)*

For the ML, statistical modeling, and AI-specific architecture, see [13_ML_AND_AI_ARCHITECTURE.md](./13_ML_AND_AI_ARCHITECTURE.md). For concrete bug tickets and hardware numbers, see [01](./01_COMPUTE_AND_STORAGE_REALITY.md)–[11](./11_EXTERNAL_REFERENCES_AND_MIMIR_BENCHMARK.md).

---

## 1. System Design Philosophy

DaevAI is built as an **event-driven modular monolith and quantitative research platform**, not a single-script trading bot and not a distributed microservices stack:
1. **Infrastructure before intelligence:** reliable market data, partitioned storage, causal replay, and deterministic risk come *before* any trained ML model.
2. **Single responsibility per package:** `market/` only observes and normalizes; `storage/` persists; `strategy/` emits intents; `risk/` gates exposure independently; `paper/` / `execution/` simulate or submit; `analytics/` & `models/` (currently placeholders) advise offline only.
3. **Fail-closed over silent guessing:** missing data is `NULL` or `UNKNOWN` (never `0`), persistence failure halts new exposure while protecting open positions, and model promotion never authorizes live orders by itself.
4. **Reproducibility & provenance first:** every decision, backfill, backtest run, and release carries explicit scope, schema revision, config, code `VERSION`, and deterministic checksums.
5. **Free/local-only & right-sized:** zero paid market data, zero paid LLM inference, and zero premature cloud/cluster infrastructure.

---

## 2. High-Level Runtime Architecture

```mermaid
flowchart TD
    subgraph EXT["External Venue (Binance USD-M Futures)"]
        WS["Public WS Streams (kline, aggTrade, markPrice, forceOrder)"]
        REST["Public REST API (2400 weight/min, fundingRate, exchangeInfo)"]
        ANN["Public Announcements Feed (Future TASK-ML-06)"]
    end

    subgraph CORE["Platform Layer (core/ + shared/)"]
        CFG["core/config.py (Pydantic Settings)"]
        BUS["core/events.py (Typed Async In-Process EventBus)"]
        DB["core/database.py (SQLAlchemy Async Engine)"]
        LIFE["core/lifecycle.py + health.py + resilience.py"]
        DOM["shared/ (Immutable Domain Vocabulary)"]
    end

    subgraph APP["Application Services (Wired Explicitly in main.py)"]
        MKT["market/ (REST Client, WS Groups, Candles, Symbols)"]
        STR["storage/ (PersistenceService, Repository, PaperStore)"]
        STG["strategy/ (EmaCross Control + validate.py)"]
        RSK["risk/ (RiskEngine - Independent Hard Gates)"]
        PRT["portfolio/ (Decimal Ledger, Margin, Funding)"]
        PPR["paper/ (PaperService, PaperExchange, Resolver)"]
        EXE["execution/ (base.py Protocol - Phase 6 F13 Deferred)"]
    end

    subgraph PG["PostgreSQL 16 (15 Tables, Daily trades Partitions)"]
        T1["Market Tables (candles, trades, mark_prices, mark_price_klines, open_interest, liquidations, symbols)"]
        T2["Funding & Ops Tables (funding_rates, funding_settlements, funding_settlement_issues, collection_runs, stream_gaps)"]
        T3["Paper Tables (signals, signal_outcomes, paper_state)"]
    end

    subgraph OFF["Offline Research & UI (Never Blocks Live Collector)"]
        BKT["backtest/ (Event-Loop Engine, Mark Liq, P1-B Sidecars)"]
        FEAT["features/ (P1-C Causal v1 Contract + Future Vectorized Polars)"]
        PQ["Local ZSTD Parquet + DuckDB/Polars (Planned TASK-CMP-03)"]
        WEB["web/ (React + TS + Vite + Tauri Shell - Mock Today)"]
    end

    WS --> MKT
    REST --> MKT
    ANN -.-> FEAT
    MKT --> BUS
    BUS --> STR
    BUS --> STG
    STG --> RSK
    RSK --> PPR
    PPR --> PRT
    PPR --> STR
    PPR -.->|"Phase 6 Swap"| EXE
    STR --> DB
    DB --> T1
    DB --> T2
    DB --> T3
    T1 -- "Read-Only Export" --> PQ
    T2 -- "Read-Only Export" --> PQ
    PQ --> BKT
    PQ --> FEAT
    BKT -.->|"P0-D Manifests"| WEB
    T3 -.->|"Future Read-Only API (P5)"| WEB
```

### Key Package Inventory (`[S]`)
- **Active production/runtime packages:** `core/`, `shared/`, `market/`, `storage/` (15 ORM tables), `strategy/`, `risk/`, `portfolio/`, `paper/`, `backtest/`, `features/` (merged `P1-C`), `execution/` (protocol/events), `tools/`, `deploy/`, `web/` (UI scaffold + mock data).
- **Empty 0-byte placeholders (intentional until Waves 2–4):** `analytics/`, `models/`, `dashboard/`.

### Actual 15 PostgreSQL Tables (`storage/models.py`)
`candles`, `trades` *(daily-partitioned, 2-day retention on EC2)*, `funding_rates`, `funding_settlements` *(PK: `symbol, settlement_ms, source`)*, `funding_settlement_issues`, `open_interest`, `mark_prices`, `mark_price_klines`, `symbols`, `collection_runs`, `liquidations`, `stream_gaps`, `signals`, `signal_outcomes`, `paper_state`.

---

## 3. Dual-Machine Deployment & Storage Topology

```mermaid
flowchart LR
    subgraph AWS["AWS t4g.small (ARM64, 1.8 GiB RAM, 2 GB Swap, 774 GB Disk)"]
        COL["Collector main.py (MarketService + StorageService)"]
        PAPER["PaperTradingService (1h EMA Control)"]
        PGP["PostgreSQL 16 (~396 GB Reported DB, work_mem 4MB)"]
        GUARD["Disk Guard (92% Stop) + RSS Cron (M01 ~13 MB/h)"]
        COL --> PGP
        PAPER --> PGP
        GUARD -.->|"Monitors"| COL
        GUARD -.->|"Monitors"| PGP
    end

    PGP -- "Low-Priority Read-Only Incremental Export (No Backtests on AWS)" --> PQ

    subgraph LOCAL["Local Workstation (Ryzen 7 7840HS 8C/16T, 15.19 GB RAM, RTX 4060 8 GB, 643 GB Free SSD)"]
        PQ["ZSTD Parquet + Snapshot Manifest (~1-5 GB per yr 500 syms)"]
        DUCK["DuckDB + Polars + NumPy (TASK-CMP-03 / BKT-08 / ML-02)"]
        CPU["LightGBM / XGBoost / CPCV / SPA / Block Bootstrap (CPU)"]
        REPLAY["Event-Loop backtest/engine.py (Final Confirmation)"]
        GPU["RTX 4060 8 GB (Optional E07 Post-Cutoff Only)"]
        PQ --> DUCK
        DUCK --> CPU
        DUCK --> REPLAY
        PQ --> GPU
    end
```

**Hard operational rule:** zero ML training, zero full-universe backtests, and zero unthrottled SQL `lag()` audits run on the `t4g.small` collector host.

---

## 4. Closed-Candle Paper Execution Flow & `P2-A` Atomicity Target

```mermaid
sequenceDiagram
    participant WS as Binance WS
    participant MKT as MarketService
    participant BUS as EventBus
    participant PAP as PaperService
    participant RSK as RiskEngine
    participant EX as PaperExchange
    participant DB as PostgreSQL

    WS->>MKT: Kline close + markPrice updates
    MKT->>MKT: Deduplicate, OHLC check, quality=COMPLETE
    MKT->>BUS: CandleClosedEvent
    BUS->>PAP: Deliver closed candle
    PAP->>PAP: Check symbol active + live-ready + contiguous warmup
    PAP->>PAP: Generate TradeIntent (stop, target, expiry mandatory)
    PAP->>RSK: Validate slots, pending margin, risk caps
    alt Risk Rejected or Persistence Degraded
        RSK-->>PAP: Reject (log reason; durable F09 planned)
    else Risk Approved
        RSK-->>PAP: Approved Qty
        PAP->>EX: Submit Pending Entry Order (latency + mark fill)
        EX->>EX: Next eligible mark >= submit + 300ms (slippage, fees)
        Note over EX,DB: CURRENT GAP (F01): ledger snapshot and signal/outcome save separately
        Note over EX,DB: TARGET (P2-A Option A): ONE atomic DB transaction + advisory writer lease
        EX->>DB: Atomic Commit (fill + ledger rev + order + signal + outcome)
        DB-->>EX: Commit OK (or flip persistence_degraded on failure)
    end
```

---

## 5. Safety, Candle-Quality & Failure-Isolation State Machine

```mermaid
stateDiagram-v2
    [*] --> Booting
    Booting --> StartupRecovery: Load config, DB, restore ledger
    StartupRecovery --> Operational: Recovery budget done (per-symbol ready flags)
    StartupRecovery --> DegradedReadiness: Partial history or rate limit hit
    DegradedReadiness --> Operational: Bounded runtime repair (4 passes, 60s cooldown)

    Operational --> PersistenceDegraded: Any DB save failure / timeout (P0-B)
    PersistenceDegraded --> PersistenceDegraded: Cancel pending entries; block new risk; KEEP stops/liq/expiry active
    PersistenceDegraded --> Operational: Retries (15s to 120s) persist latest ledger revision

    Operational --> DailyLossLocked: Daily loss or max-DD hit (Planned TASK-RSK-03)
    DailyLossLocked --> Operational: UTC rollover (daily) or explicit operator reset (max-DD)

    Operational --> KillSwitchHalted: Independent CLI kill switch (Planned TASK-RSK-06)
    PersistenceDegraded --> KillSwitchHalted: Works even if DB/WS/Bus degraded
    DailyLossLocked --> KillSwitchHalted: Cancel all + reduce-only flatten
    KillSwitchHalted --> [*]: Manual investigation & restart only
```

---

## 6. Architecture Decision Log (`ADR-01` – `ADR-18`)

Every major decision below records **what was chosen**, **what was rejected (and why)**, **trade-offs**, and **current status**.

| ID | Decision Area | Chosen Approach | Rejected Alternatives & Why | Trade-Offs / Status |
| --- | --- | --- | --- | --- |
| `ADR-01` | **Application Style** | **Event-driven modular monolith** with flat `core/` and explicit constructor wiring in `main.py` | Microservices / K8s (huge ops overhead for 1 owner & 2 GB RAM); DI container (unnecessary indirection over Python constructors); multi-agent coordinator replacing bus (non-deterministic, hard to debug) | Fast iteration, single-process debugging; event boundaries keep future split possible. **Active `[S]`** |
| `ADR-02` | **Messaging Substrate** | **Typed async in-process `EventBus`** (`core/events.py`); v1 keeps DLQ/replay/tracing minimal | Kafka / NATS / RabbitMQ / Redis Streams (cannot justify RAM/ops footprint on `t4g.small` before measuring a real bottleneck) | Zero extra daemon; downside is no built-in durable queue if handlers stall (`TASK-INF-05` moves DB flush off WS loop). **Active `[S]`** |
| `ADR-03` | **Primary Database** | **Single PostgreSQL 16** + SQLAlchemy async + Alembic; **15 tables**; daily partitions for `trades` | TimescaleDB / ClickHouse (extra runtime/memory/extension cost on 2 GB ARM); MongoDB (poor financial transactions); SQLite (no concurrent writer/row locking for PG-backed ops) | Strong ACID transactions & familiarity; downside is heavy MVCC/B-tree size (~396 GB reported; needs `TASK-CMP-02` retention on `mark_prices`/`open_interest`). **Active `[S]`** |
| `ADR-04` | **Offline Research Storage** | **Local ZSTD Parquet + DuckDB / Polars** (`TASK-CMP-03`) fed by read-only incremental export | Running backtests/SQL audits directly on AWS `t4g.small` (OOM/swap thrash); Feast / MLflow / Qlib `.bin` (redundant complexity for single-owner SSD workflow) | 1 yr × 500 syms shrinks from hundreds of GB to ~1–5 GB; feature/screen speed jumps 100×. **Planned (Wave 2)** |
| `ADR-05` | **Exchange Connectivity** | **Custom native Binance USDⓈ-M REST + WS client** (`market/rest_client.py`, `market/websocket.py`) | `ccxt` wholesale (heavy multi-symbol WS orderbook caches risk worsening `M01` on 2 GB host; loses fine control over P0-A recovery budgets); `yfinance` (no perp funding/mark/OI/liq); Backtrader (abandoned 2023) | Tight control over rate budgets & candle provenance; downside is owning reconnect/bug fixes ourselves (`TASK-INF-03/06/08/11`). Keep `ccxt` as deferred `F13` adapter ref. **Active `[S]`** |
| `ADR-06` | **Market, Universe & Horizons** | **Binance USDⓈ-M**, all active `PERPETUAL / USDT / COIN` (`usdt-perp-crypto`, incl. delisted in history), **long + short**; `4h` initial research, `1h` EMA paper control unchanged | Top-15 cherry-picked majors (survivorship/selection bias); keeping TradFi/non-COIN in paper universe (fixed after leaking into paper); spot-only long-only (misses perp funding & shorts) | Honest survivorship posture & clean cost-filtered tradability; downside is 519+ symbols amplifying compute & BTC-beta correlation. **Active `[S]`** |
| `ADR-07` | **Order-Book Depth** | **Drop raw L2 order-book depth**; defer optional sampled `bookTicker` BBO (top 20–30 syms, `TASK-PPR-07`) | Full L2 depth across 500+ symbols (massive bandwidth, disk, and RAM explosion; HFT order-flow edge decays in ms–s where retail latency cannot compete) | Huge disk/RAM savings; blind to live spread/queue depth until sampled BBO ships. **Active `[D]`** |
| `ADR-08` | **Data Quality & Missingness** | Explicit **`COMPLETE` / `INCOMPLETE` / `UNKNOWN`** states + nullable taker-buy volume (`P0-A`); `NULL` over zero | Zero-filling missing volume/OI/funding (corrupts indicators & models silently); allowing REST repair to downgrade `COMPLETE` candles; trading on unverified legacy rows | Trustworthy training/replay gates; more operational complexity for legacy rows & gap audits. **Active `[S]`** |
| `ADR-09` | **Recovery vs Backfill Split** | Split **operational recovery (≤48 h horizon, bounded 1,000 weight, 250 reserved)** from **historical backfill (`tools/backfill_history.py`)** (`P0-A` #8/#9) | Unbounded auto-repair on startup (blows Binance IP limits & starves live WS handoff); letting historical gaps flip live collector health red | Live trading stays bounded & responsive; historical coverage inventory (`F07`) still needs durable persistence. **Active `[S]`** |
| `ADR-10` | **Funding & Liquidation Truth** | Separate **`funding_settlements` + `funding_settlement_issues`** (`P0-C`, strict mode) and **mark-price liquidation trigger** (`P1-A`, PR #22) | Indicative `/premiumIndex` snapshots as historical truth; assumed zero funding; Last-price liquidation (false cascade wicks vs Binance rules) | Much higher financial realism; real mainnet `F06` coverage & 1.25%–2.00% clearance fee (`TASK-BIN-01`) still pending. **Active `[S]`** |
| `ADR-11` | **Ledger & Persistence Atomicity** | **`Decimal` accounting**, fail-closed `persistence_degraded` (`P0-B`), and **`P2-A` Option A** (single DB transaction + advisory writer lease) | Floating-point ledger (rounding drift); continuing to open new risk when DB writes fail; full event sourcing / distributed 2PC (over-engineered for 1 account / 1 DB) | Minimal, auditable ACID path; `F01` atomicity & `F02`/`F03`/`F11` are still **open** until `TASK-PPR-03..06` land. **Partial `[S]` / Planned** |
| `ADR-12` | **Provenance & Diagnostics** | **`P0-D` manifests** (`VERSION` + SHA-256, manifest written last) + **`P1-B` opt-in sidecars** (`trade_diagnostics.csv`, `diagnostics.json`) | Mutating core `TradeRecord` / base artifacts (breaks reproducibility); silent overwrites of report dirs; treating checksums as immutable snapshots (`F12` still separate) | Clean byte-identical compatibility & forensic auditability; canonical JSON hashing adds 20.5% to replay (`p1a_final_phase_profile.json`). **Active `[S]`** |
| `ADR-13` | **Risk & Order Authority** | **Independent deterministic `risk/engine.py`** + hard-coded **`live_admitted = False` / `order_execution_authorized = False`** promotion guard (`TASK-REF-02`) | Letting ML/LLM agents size or fire exchange orders directly; soft advisory warnings that strategies can ignore | Prevents hallucinated/runaway orders; Phase 5 portfolio caps (daily-loss breaker, BTC-beta, pending margin) still unbuilt (`TASK-RSK-02..06`). **Partial `[S]` / Planned** |
| `ADR-14` | **Backtesting Engine Strategy** | Keep **custom `backtest/engine.py`** for authoritative confirmation + add **fast vectorized Polars/NumPy screening** (`TASK-BKT-08`) | `Backtrader` (abandoned 2023, ~17–20× slower, GPL-3.0); `Freqtrade` (GPL-3.0, SQLite, single-bot-per-account); `Qlib` (equity-centric, `.bin`); `Mimir` 1,000-strategy sweep (massive multiple-testing bias) | Exact Binance perp semantics + sub-second exploration once `BKT-08` ships; currently hits `MAX_MARK_ROWS=2M` on 1 yr × 519 × `1h`. **Active + Planned** |
| `ADR-15` | **Execution Abstraction & Kill Switch** | Minimal **`execution/base.py` protocol (`F13` deferred to Phase 6)** + **independent CLI kill switch** (`tools/kill_switch.py`, `TASK-RSK-06`) | Coupling `main.py` permanently to `PaperExchange`; relying on a dashboard button that dies when the DB/WS dies; premature multi-exchange rewrite | Safe testnet/live migration path when justified; zero premature abstraction tax today. **Deferred to Phase 6** |
| `ADR-16` | **Frontend & Desktop Shell** | **React + TypeScript + Vite + Tauri** read-only terminal (`web/`, mock today; P5 API later) | Streamlit / Gradio (weak multi-pane real-time UX); Jupyter notebooks as operator UI; live manual/override buttons before Phase 6 auth & security | Native lightweight desktop footprint, clean security separation; real DB-backed API still unbuilt. **Scaffold `[S]`** |
| `ADR-17` | **Engineering Governance** | **Spec-first PR workflow** (spec → independent review → owner approval → red regression → minimal fix → traceability → independent review → merge) + **no-edge is valid** | Ad-hoc "vibe-coding" changes straight into money paths; forcing strategy tweaks until historical PnL looks green | Dramatically reduced silent bugs (`P0-A`–`P1-C`, PR #1–#26); trade-off is slower feature velocity (and over-churn risk, as seen in `P1-C` `R03-A`–`F`). **Active `[D]`** |
| `ADR-18` | **Data, Model & Cost Policy** | **100% free/open data & local compute only** (Binance public feeds, announcements, open-weight local libs) | Paid tick vendors, paid Grok/LLM inference, paid news/X/Reddit scraping, cloud GPU clusters, prop-firm challenges (`horizon.trade`) | Zero recurring burn besides EC2 host; limits access to proprietary L3/order-flow/institutional feeds. **Active `[D]`** |

---

## 7. External Systems Evaluated & Rejected / Deferred

| System / Source | Decision | Core Reason |
| --- | --- | --- |
| **`Scifi-ally/Mimir` (anti-patterns)** | Borrow 8 safety patterns; **reject** sweep, PPO, surrogate, equity cost model | 1,000-strategy sweep inflates selection bias; PPO has no artifact/reward spec; no perp funding/liquidation |
| **`mementum/backtrader`** | **Reject** | Unmaintained since Apr 2023, GPL-3.0, issues disabled, ~17–20× slower, no Binance perps |
| **`freqtrade/freqtrade`** | Borrow patterns only; **reject** wholesale | GPL-3.0 copyleft, SQLite, assumes exclusive leveraged account, unpruned 10k+ feature bloat |
| **`microsoft/qlib`** | Borrow patterns only; **reject** `.bin` stack | Equity-centric (`CSI300`, `$factor`), Python `<=3.12` classifiers, duplicates Postgres/Parquet |
| **`ccxt/ccxt`** | **Defer** to `F13` multi-exchange memo (`TASK-REF-08`) | Existing custom `market/` works; `ccxt.pro` WS caches risk worsening `M01` on 2 GB host |
| **`ranaroussi/yfinance`** | **Reject** for core (macro context only) | No Binance perp funding/mark/OI/liq; unofficial Yahoo API (*"personal use only"*) |
| **`openbq-org/OpenBB` V5** | **Reject** for core (MCP/API pattern only) | Heavy deps; macro/TradFi/Deribit focus, no Binance ext; `pro.openbb.co` → BrightQuery |
| **`tradl.ai`** | **Reject** | Closed-source auth-gated Indian equities SaaS; only echo deterministic-engine UX idea |
| **`AI4Finance/FinRL` / `FinRL-X`** | **Defer** post-v1 (`TASK-REF-08`) | Live RL explicitly out of v1 scope; tiny effective sample size on `4h` |
| **NautilusTrader (`evan-kolberg`)** | **Defer** post-Wave-3 benchmark memo | Rust core promising, but avoid rewrite before Polars/Numba screening (`TASK-BKT-08`) |
| **`Carm1ne6/quant-strategies`, `@0xZayaaa`, `@RetroValix`, Solana DEX repos** | **Reject** | 3-commit AI hype, 146× unverified paper mismatch, paid prop-firm affiliate, off-scope Solana bots / key-drainer risk |

---

## 8. Open Architectural Decisions Awaiting Owner Approval

1. **Reconcile PR #26 (`36cc63f`) & draft PR #27 (`codex/p1d-walk-forward-robustness`):** decide rebase/merge sequencing with PR #28 (`docs/audit/`).
2. **`TASK-CMP-05` EC2 sizing:** stay on `t4g.small` after fixing `M01` (`TASK-INF-16`), or upgrade to `t4g.medium` (4 GiB RAM) for headroom during peak 4h bursts.
3. **`P2-A` design sign-off (`TASK-PPR-03..06`):** atomic transaction schema, `F02` funding exposure boundary, `F03` `account_id` migration, and `F11` pending-order restart policy (cancel vs recover).
4. **Exchange realism defaults:** raise `liquidation_fee` (`0.005 → 0.0125+`, `TASK-BIN-01`), verify `lastFundingRate` (`TASK-BIN-02`), decide whether to add lightweight sampled `bookTicker` BBO (`TASK-PPR-07`).
5. **Phase 5 risk limits (`TASK-RSK-02..05`):** daily-loss %, max-DD %, aggregate stop-risk %, BTC-beta/direction cap, and unified config unit convention (`_frac` vs `_pct`).
6. **Dashboard API security (`P5`):** bind `127.0.0.1` + auth/tunnel model before exposing any read/control endpoints off-host.

# DaevAI

**An AI-powered quantitative trading research platform for Binance USDT-M Futures.**

DaevAI continuously scans the entire Binance Futures market, ranks opportunities using
quantitative features and machine learning, validates candidate trades through a risk
engine, and — once proven safe in paper trading — executes autonomously.

This is a **research platform**, not a plug-and-play "get rich" bot. It's built to be
backtested, paper-traded, audited, and extended for years, not just run once.

> ⚠️ **Disclaimer**: Trading futures with leverage carries substantial risk of loss.
> DaevAI is a research and engineering project. Nothing it produces is financial advice.
> Always start on Binance Testnet, then paper trade with real market data before
> risking real capital.

---

## Design Philosophy

1. **Infrastructure before intelligence.** The backend (data ingestion, storage,
   backtesting, risk, execution) is built and hardened *before* any model is trained.
2. **Event-driven, not call-driven.** Services never call each other directly — they
   publish and subscribe to events. This keeps everything replayable and loosely coupled.
3. **AI never touches Binance.** The AI Service only ever sees a feature vector and
   returns a prediction. It has no API keys and no execution power.
4. **Every decision is reproducible.** Every trade stores its full decision context —
   features, prediction, risk sizing, and outcome — as structured, queryable data.
5. **Free/open data sources only.** No paid market data or news providers. See
   [`docs/API_KEYS.md`](docs/API_KEYS.md) for what's used and where to get keys.

See [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) for the full system design and
[`docs/DESIGN.md`](docs/DESIGN.md) for product/design decisions and the AI/ML approach.

---

## Project Structure

```
daevai/
├── core/          # config, logging, event bus, scheduler, exceptions, lifecycle
├── market/        # Binance data ingestion (REST + WebSocket), symbol registry
├── features/      # feature engineering (technical, microstructure, on-chain-free)
├── strategy/      # candidate trade generation
├── risk/          # position sizing, exposure limits, trade validation
├── execution/      # order placement, fill tracking, retries (only module with API keys)
├── portfolio/      # balance, equity, margin, open positions
├── storage/       # DB models, repositories, migrations
├── backtest/      # historical replay + strategy evaluation engine
├── paper/         # simulated exchange for paper trading
├── analytics/     # trade journal, performance metrics, decision audit trail
├── models/        # trained ML models, training scripts, model registry
├── dashboard/     # FastAPI read-only API for the web UI (planned, docs/FRONTEND.md)
├── web/           # React + TypeScript frontend and Tauri desktop host
│   └── src-tauri/ # Native Windows shell, tray, notifications, installer config
├── shared/        # cross-cutting types/schemas used by multiple services
├── tests/         # unit + integration tests
└── docs/          # ARCHITECTURE.md, BACKTESTING.md, DESIGN.md, PAPER_TRADING.md, FRONTEND.md, MODELING.md, ROADMAP.md, RUNBOOK.md, API_KEYS.md
```

---

## Prerequisites

- Python 3.13+
- PostgreSQL 15+ -- installed natively (recommended) or via the optional Docker setup below
- Binance account with **Futures Demo Trading** (formerly "Testnet") API key/secret
  to start — https://demo.binance.com/en/my/settings/api-management
  (see `docs/API_KEYS.md` for details on this 2026 rename)
- Free-tier accounts for any optional sentiment sources (see `docs/API_KEYS.md`)

## Getting Started

```bash
# 1. Clone and enter the project
git clone <your-repo-url> daevai && cd daevai

# 2. Create a virtual environment
python3.13 -m venv .venv && source .venv/bin/activate

# 3. Install dependencies
pip install -r requirements.txt

# 4. Copy env template and fill in your keys
cp .env.example .env

# 5. Set up Postgres -- pick ONE of the two options in "Database setup" below

# 6. Create the tables, then confirm the database is ready
alembic upgrade head
python tools/check_database.py

# 7. Run the market data ingestion service (first working component)
python -m market.market_service
```

## Database setup

Pick one. Both end the same way: `alembic upgrade head`, then
`python tools/check_database.py` (it prints `[ OK ]` / `[FAIL]` per check with an
`ACTION:` line telling you what to fix).

### Option A -- native PostgreSQL (recommended for long-running data collection)

Fewest moving parts: Postgres runs as a normal OS service, with no Docker/WSL2 layer
underneath. Install PostgreSQL 15 or newer from the official installer
(https://www.postgresql.org/download/), then create a role and database once.
Use `psql` (on Windows: "SQL Shell (psql)" from the Start menu), connected as the
`postgres` superuser:

```sql
CREATE ROLE daevai LOGIN PASSWORD 'choose-a-password';
CREATE DATABASE daevai OWNER daevai;
```

Then in `.env` (native Postgres listens on **5432** by default):

```
POSTGRES_HOST=localhost
POSTGRES_PORT=5432
POSTGRES_DB=daevai
POSTGRES_USER=daevai
POSTGRES_PASSWORD=choose-a-password
```

Optional: for heavy 24/7 collection, put the data directory on a drive other than your
boot drive (choose it in the installer's "Data Directory" step).

### Option B -- Docker (convenient for development and for contributors)

```bash
docker compose up -d          # reads POSTGRES_USER / POSTGRES_PASSWORD / POSTGRES_PORT from .env
docker compose ps             # wait until it shows "healthy"
```

Set the same `POSTGRES_*` values in `.env`. The compose file maps the container to host
port **5433** unless you set `POSTGRES_PORT`, so it won't collide with a native Postgres
on 5432 -- set `POSTGRES_PORT=5433` in `.env` to match. Don't run both on the same port.

### Check your setup

```bash
python tools/check_database.py
```

Checks, in order: config -> connection and Postgres version -> migrations at latest ->
all tables present with partitions covering the current period (a day for `trades`, a month for `candles`) -> a real write/read
round-trip (rolled back, nothing left behind). Exit code is 0 only if everything passed.

To also run the database integration tests against your Postgres (opt-in; they roll
back everything they write):

```bash
DAEVAI_RUN_DB_TESTS=1 pytest tests/test_check_database.py          # bash
$env:DAEVAI_RUN_DB_TESTS=1; pytest tests/test_check_database.py    # PowerShell
```

## Roadmap (short version)

`Market Scanner → Historical Data Store → Backtesting Engine → Paper Trading →
Risk & Portfolio Engine → Execution Engine (testnet → live) → AI Layer`

Full detail in [`docs/ROADMAP.md`](docs/ROADMAP.md).

## Tech Stack

| Layer         | Technology                                  |
|---------------|----------------------------------------------|
| Language      | Python 3.13+                                  |
| Async runtime | asyncio                                       |
| Exchange      | Binance USDT-M Futures API (testnet → live)   |
| ORM           | SQLAlchemy 2.x                                |
| Database      | PostgreSQL                                    |
| Validation    | Pydantic v2                                   |
| Event bus     | In-process asyncio pub/sub (upgradeable later)|
| Logging       | structlog                                     |
| Config        | pydantic-settings                             |
| Migrations    | Alembic                                       |
| AI/ML         | scikit-learn, XGBoost/LightGBM, PyTorch       |
| Backtesting   | Custom engine                                 |
| Dashboard     | FastAPI + React (later phase)                 |
| Desktop shell | Tauri 2 (optional Windows workstation)          |

## License

Private research project — license TBD.

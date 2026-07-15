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
├── dashboard/     # FastAPI + React monitoring UI (later phase)
├── shared/        # cross-cutting types/schemas used by multiple services
├── tests/         # unit + integration tests
└── docs/          # ARCHITECTURE.md, DESIGN.md, ROADMAP.md, API_KEYS.md
```

---

## Prerequisites

- Python 3.13+
- PostgreSQL 15+ (local via Docker is fine)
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

# 5. Start Postgres locally
docker compose up -d

# 6. Run database migrations
alembic upgrade head

# 7. Run the market data ingestion service (first working component)
python -m market.market_service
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

## License

Private research project — license TBD.
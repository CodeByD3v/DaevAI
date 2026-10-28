# DaevAI — Architecture

## 1. Philosophy

DaevAI is designed as an **event-driven modular monolith**, not a trading bot and not
(yet) a microservices system. Every functional area is a self-contained "service"
(really: a Python module/package) that:

- has exactly one responsibility,
- consumes events and/or produces events,
- never calls another service's internals directly,
- can be tested and replaced in isolation.

We deliberately avoid distributed-systems complexity (Kafka, Kubernetes, multiple
databases, microservices) until there's a proven need for it. A well-structured
monolith is far easier to build, debug, and reason about at this stage — and it can be
split into real services later without a rewrite, because the event boundaries are
already in place.

Application services (Market, Feature, Strategy, Risk, Execution, …) don't run in a
vacuum — they run on top of a **Platform Layer** that owns configuration, the event
bus, the database connection, and process lifecycle. That layer is built first, in
Phase 0, before any Binance connection exists. See §2.

## 2. Platform Layer

The platform layer is DaevAI's "operating system" — the substrate every application
service runs on. It has no trading knowledge whatsoever.

Kept as a **flat `core/` package**, not a nested `platform/` directory tree — each
concern gets one file, and only gets split into a subpackage if that file actually
grows large enough to justify it. Depth is a cost paid on every import; it's not
added speculatively.

- `core/config.py` — pydantic-settings, layered (base → env → secrets), validated at
  startup so a bad config fails fast instead of crashing mid-trade.
- `core/logging.py` — structlog, JSON output, correlation ID per event chain.
- `core/events.py` — the event bus interface + event schemas.
- `core/database.py` — SQLAlchemy async engine/session management.
- `core/scheduler.py` — periodic jobs (symbol refresh, funding rate polling, daily
  rollups) separate from the real-time event flow.
- `core/exceptions.py` — exception hierarchy (`MarketDataError`, `RiskViolation`,
  `ExecutionError`, …) so failures are handled by severity, not generically caught.
- `core/lifecycle.py` — the service lifecycle protocol (§2.2) and the startup/shutdown
  sequence for the whole runtime.
- `core/health.py` — per-service health/readiness checks.

### 2.1 Composition, not a DI container

Services are wired together explicitly in a single composition root (`main.py`):

```python
event_bus = EventBus()
db = Database(config.database_url)
market_service = MarketService(event_bus, config)
feature_service = FeatureService(event_bus)
# ...
```

No dependency-injection framework. Python's constructor injection already gives loose
coupling; a container would add indirection without solving a problem this project
actually has at its current scale.

### 2.2 Service Lifecycle Protocol

Every application service implements the same small interface, so the runtime can
boot and shut down deterministically instead of each service inventing its own
startup logic:

```python
class Service(Protocol):
    async def start(self) -> None: ...
    async def stop(self) -> None: ...
    async def health(self) -> HealthStatus: ...
    async def ready(self) -> bool: ...
```

Boot sequence:

```
Load Config → Connect Database → Start Event Bus →
Market Service → Feature Service → Strategy Service →
Risk Service → Portfolio Service → Execution Service → Analytics Service
```

Shutdown runs the same list in reverse, so nothing is torn down while something
downstream still depends on it.

### 2.3 Event Bus

Treated as the system's nervous system, not just a `publish()`/`subscribe()` pair:

```
MarketTickEvent → Event Bus → Feature Service → FeatureVectorEvent → Event Bus → ...
```

**v1 scope:** a typed, async, in-process pub/sub implementation — nothing more.
Middleware, event replay tooling, dead-letter queues, metrics, tracing, and event
versioning are real, valuable capabilities, but they're designed *after* a real event
is actually flowing end-to-end through the system, not before. Building them against
an imagined failure mode tends to produce the wrong abstraction; building them against
one you've actually hit doesn't.

## 3. Domain Models

Services communicate using a shared, immutable vocabulary — not raw Binance payloads
and not ad-hoc dicts. This lives in `shared/` and is imported by every service:

```
Symbol      Candle       OrderBook     Trade
Position    Portfolio    Signal        Prediction
RiskDecision   Order     Execution     FeatureVector
```

Defining this early is cheap. Retrofitting it once five services have each grown
their own slightly-different notion of "a trade" is not — this is the one platform
piece that's genuinely expensive to defer, so it's built in Phase 0 alongside the
event bus, not added later.

## 4. High-Level System Diagram

```
                    Platform Runtime
              (config, event bus, database,
                 lifecycle, health)
                        │
                       Binance USDT-M Futures
                                │
                     WebSocket  │  REST API
                                │
                    ┌───────────▼───────────┐
                    │     Market Service     │
                    └───────────┬───────────┘
                                │
                        Internal Event Bus
                                │
     ┌───────────┬─────────────┼─────────────┬───────────┐
     ▼            ▼             ▼             ▼           ▼
 Features     Strategy         AI          Analytics   (future:
 Service      Service        Service        Service     News/
     │            │             │                        Sentiment)
     └─────┬──────┴──────┬──────┘
           ▼              ▼
       Risk Service   Portfolio Service
           │
           ▼
     Execution Service
           │
           ▼
   Binance USDT-M Futures
```

**Rule of thumb:** if you find yourself wanting Service A to call Service B's method
directly, that's a sign the interaction should be an event instead.

## 5. Services

Each service below is an **orchestration layer**: it subscribes to events, calls into
plain business logic, and publishes results. Where a service's logic is non-trivial
(Strategy, Risk), that logic lives in a separate **Engine** underneath it —
`strategy/engine.py` holding pluggable strategies (`EMAStrategy`, `BreakoutStrategy`,
…), `risk/engine.py` holding composable checks (`PositionSizer`, `ExposureChecker`,
`StopLossCalculator`). This keeps orchestration testable without mocking the event
bus, and keeps business logic testable without spinning up a service.

### 5.1 Market Service
**Only** responsibility: talk to Binance and normalize data. Never makes decisions.

- `rest_client.py` — wrapped REST client with Binance weight-based rate-limit
  awareness, retry with jitter, circuit breaker.
- `websocket.py` — auto-reconnecting WS manager, heartbeat monitoring, subscription
  batching across many symbol streams within Binance's connection limits. Also owns
  one dedicated, ungrouped connection to the all-symbols Mark Price array stream
  (`!markPrice@arr`) — kept separate from the per-symbol `aggTrade`/`kline_1m`
  groups because it is not symbol-scoped and its payload is a JSON array.
- `symbols.py` — registry of active/delisted futures pairs and contract specs (tick
  size, lot size, leverage tiers), refreshed periodically, never hardcoded.
- `orderbook.py` — depth snapshot + diff reconciliation.
- `candles.py` — OHLCV aggregation across timeframes.

**Publishes:** `MarketTickEvent`, `CandleClosedEvent`, `FundingRateEvent`,
`OpenInterestEvent`, `MarkPriceUpdateEvent`, `OrderBookUpdateEvent`.

**Two price series, never interchangeable.** `MarketTickEvent`/`CandleClosedEvent`
carry **Last Price** (what trades executed at). `MarkPriceUpdateEvent` carries
**Mark Price** (+ Index Price) — the value Binance itself uses for margin ratio,
unrealized PnL and liquidation. Mark Price arrives from two sources feeding the same
event type: the 60s `/fapi/v1/premiumIndex` poll (which also yields funding rate, one
call, two events) and the ~3s `!markPrice@arr` WebSocket stream. See `DESIGN.md` §9
for which downstream service must use which.

### 5.2 Feature Service
Consumes market events, computes and publishes feature vectors. Knows nothing about
trading decisions or strategies.

Feature families: trend, momentum, volatility, volume anomaly, liquidity, funding
rate, open interest change, order book imbalance.

**Publishes:** `FeatureVectorEvent` (per symbol, per timeframe).

### 5.3 Strategy Service
Consumes feature vectors, produces *candidate* trades via the Strategy Engine. Does
not place orders.

**Publishes:** `CandidateSignalEvent` (symbol, direction, confidence, rationale).

### 5.4 AI Service
Deliberately the smallest service. Pure function: features in, prediction out.

```
FeatureVectorEvent → AI Service → PredictionEvent
```

No API keys. No knowledge of orders, risk, or portfolio state. This boundary is
architectural, not just a convention — it means models can be retrained, swapped, or
run in shadow mode without touching any other service.

### 5.5 Risk Service
The gatekeeper. Every candidate signal must pass through the Risk Engine before
execution.

```
CandidateSignalEvent → Position Size → Leverage → Exposure Check → Approved/Rejected
```

Owns: max risk per trade, max daily loss, max concurrent positions, stop-loss/
take-profit calculation, exposure limits per symbol and per correlated group.

Margin health and distance-to-liquidation are evaluated on **Mark Price**, not Last
Price (`DESIGN.md` §9).

**Publishes:** `ApprovedOrderEvent` or `RejectedSignalEvent` (with reason, for audit).

### 5.6 Portfolio Service
Tracks balance, equity, margin, open positions, realized/unrealized PnL. Read model
for Risk Service and Analytics/Dashboard. Margin-relevant PnL is computed on Mark
Price (`DESIGN.md` §9).

### 5.7 Execution Service
**The only service allowed to hold Binance API keys and place orders.**

```
ApprovedOrderEvent → Binance API → Track Fill Status → Update Position → Emit Result
```

Handles idempotency (dedupe retries), partial fills, and order state reconciliation.
Stop-loss/take-profit triggers should use Binance's mark-price working type rather
than last price, so a transient wick can't stop out a position the exchange itself
considers safe (`DESIGN.md` §9).

**Publishes:** `OrderPlacedEvent`, `OrderFilledEvent`, `OrderFailedEvent`,
`PositionClosedEvent`.

### 5.8 Analytics Service
Subscribes to *everything*. Writes the full decision-audit trail, computes performance
metrics (Sharpe, drawdown, win rate, profit factor), and powers the dashboard/journal.

### 5.9 Learning Service (later phase)
Consumes closed-trade decision context as training data, tracks which
models/strategies are performing, and eventually re-weights an ensemble or triggers
retraining. Built once there's enough paper/live trade history to learn from.

## 6. Event Flow

```
MarketTickEvent
      ↓
FeatureVectorEvent
      ↓
CandidateSignalEvent ──── PredictionEvent (from AI Service, merged in)
      ↓
ApprovedOrderEvent / RejectedSignalEvent
      ↓
OrderPlacedEvent → OrderFilledEvent
      ↓
PositionClosedEvent
      ↓
(Analytics records the full chain, keyed by a correlation ID)
```

Every event is persisted. This gives two things for free:

1. **Audit trail** — you can always answer "why did DaevAI do this?"
2. **Deterministic replay** — you can replay a day's events through the pipeline in a
   test environment and get identical output, which is the primary debugging tool for
   an event-driven system.

## 7. Database

Single PostgreSQL database to start. No Redis, no ClickHouse/TimescaleDB until there's
a proven need (typically once tick-level data volume becomes a bottleneck — at that
point TimescaleDB is the natural upgrade since it's a Postgres extension, not a
migration to a new system).

Core tables (see `storage/` for SQLAlchemy models):

```
candles          trades            funding_rates
open_interest    mark_prices       mark_price_klines
symbols          signals          predictions       features
orders           positions         executions
decision_audit   model_registry
```

The first seven are implemented (Phase 2), plus `liquidations` (forced-liquidation orders from `!forceOrder@arr`, a lower-bound snapshot feed) `collection_runs` (one row per collector run: network, code version, start/end, heartbeat -- tells an outage from a real data hole) and `stream_gaps` (one row per period the liquidation stream was disconnected -- unknown data, since Binance does not replay it); `symbols` is the reference table (quote asset, contract type, status, listing date) that labels every other table's `symbol` column and keeps delisted symbols identifiable. `candles`/`trades` carry **Last Price**;
`mark_prices` (live snapshots, REST + WebSocket sources) and `mark_price_klines`
(historical OHLC backfilled from `/fapi/v1/markPriceKlines`) carry **Mark Price**.
They are deliberately separate tables, not columns on `candles`, so the two series
stay independently queryable.

Design notes:
- Partition high-volume tables (`candles`, `trades`) by symbol/date from day one so a
  future migration to a time-series store is a data-movement problem, not a schema
  rewrite.
- Orders and positions are written *before* being considered "acted on" (write-ahead
  pattern), so a crash mid-execution can't silently lose state.

## 8. Reliability

- **Idempotency keys** on every order request (Binance retries can otherwise double-fill).
- **Circuit breakers** per external dependency (Binance REST, Binance WS, DB).
- **Dead-letter handling** for events that fail processing — nothing vanishes silently.
- **Kill switch** — a global "flatten everything, stop trading" path that works
  independently of normal event flow, so it functions even if other services are
  degraded.

## 9. Security Boundaries

- Binance API keys exist **only** inside the Execution Service's config scope.
- Separate keys for market-data (read-only) vs trading, IP-whitelisted on Binance's side.
- Environment separation (`local → paper → testnet → live`) is enforced structurally —
  it should be architecturally impossible for a paper-trading run to reach a live-money
  key.
- Secrets via `.env` locally; structured so a future move to a secrets manager is a
  config change, not a rewrite.

## 10. What We're Deliberately Not Building Yet (v1)

Microservices, Kubernetes, Kafka/NATS, Redis, multiple databases, multi-exchange
support, distributed workers, GPU inference infrastructure, a dependency-injection
container. All of these are valid future upgrades, but adding them now would add
operational complexity without a corresponding need — the modular monolith with clean
event boundaries can evolve into any of these later.

## 11. Future Directions (post-v1, explicitly deferred)

Recorded here so they're considered-and-deferred, not forgotten:

- **Multi-agent coordination.** Replacing the current event-driven service topology
  with agents (Market Agent, Strategy Agent, News Agent, Risk Agent, Portfolio Agent,
  Execution Agent, Learning Agent) negotiating through a Coordinator. This is an
  architectural upgrade to *how* services communicate, not a missing capability — the
  current design already gets modularity and replaceability without it. Worth
  revisiting once there's a concrete reason the event-bus topology isn't enough.
- **Standalone News/Sentiment Service.** Currently sentiment is scoped as a single
  feature in the Feature Service's output (see `DESIGN.md` §4). Promoting it to its
  own first-class service is a v2 decision, made once that feature is proven to
  actually improve predictions.
- **Multi-exchange support**, **market-making/arbitrage strategies**, and
  **reinforcement learning in the live trading path** — see `DESIGN.md` §7 for why
  each is out of scope for now.

## 12. Tech Stack

See the table in the root [`README.md`](../README.md).
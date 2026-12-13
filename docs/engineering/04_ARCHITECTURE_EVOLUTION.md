# DaevAI — Architecture Evolution Specification

**Date:** 2026-11-24 | **Status:** proposed incremental target architecture

**Basis:** uploaded repository and docs `ARCHITECTURE.md`, `ROADMAP.md`, `MODELING.md`, `BACKTESTING.md`, `PAPER_TRADING.md`; original code review 01 and proposed specifications 02–03. Owner reports working AWS deployment; no independent runtime access. Keep existing architecture and interfaces where possible. New modules, events and tables below are proposals, not existing code. Confirm names against deployed revision before implementation.

## 1. Architecture problem map

| ID | Problem | Design response |
|---|---|---|
| AR-01 | Data transport and trading intelligence not connected via validated features | Separate feature/context and scanner services |
| AR-02 | In-process bus isolates subscriber failures without durable financial delivery | Critical-event transaction/journal; quality and loss telemetry |
| AR-03 | Live and historical computations may diverge | Shared pure features, execution policies and strategy adapter |
| AR-04 | No strategy/experiment/account scope sufficient for concurrent runs | Stable identity and registry |
| AR-05 | Research tasks may compete with 24/7 ingestion | Workload separation, bounded buffers and read workloads |
| AR-06 | Missing portfolio-level risk controls | Phase 5 policy layer, independent of strategy/model |
| AR-07 | Dashboard frontend uses mock data; no operational API | Read-only API with provenance and freshness |
| AR-08 | Data quality not uniformly enforced at decision boundary | Quality flags, watermark, readiness gate |
| AR-09 | ML planned but not operational | Model registry, shadow and promotion pipeline |

AR-06 and AR-09 are deferred roadmap functionality, not current defects. AR-02 and AR-08 refer to mechanisms described in 01; runtime occurrence unknown. AR-07 is integration gap outside core Phase 0–4.

## 2. Logical target architecture

```mermaid
flowchart TD
    B[Binance USD-M] --> C[Existing market collector]
    C --> E[Existing async event bus]
    E --> S[Storage and data quality]
    S --> DB[(PostgreSQL canonical history)]
    DB --> F[Shared feature computation]
    E --> F
    F --> Q[Market context and candidate scanner]
    Q --> ST[Strategy registry and orchestrator]
    ST --> R[Independent risk / allocation]
    R --> X[Exchange interface]
    X --> P[Paper exchange]
    X -. future .-> L[Live adapter]
    P --> J[Durable account journal and projections]
    L --> J
    DB --> H[Historical replay using shared policies]
    H --> A[Research runner and attribution]
    J --> A
    A --> G[Validation and promotion registry]
    G --> ST
    DB --> API[Read-only dashboard API]
    J --> API
    A --> API
    API --> UI[React / Tauri workstation]
```

Historical replay is separate from live event processing; arrows are logical dependencies, not mandatory synchronous network hops. Do not introduce a distributed broker or microservices solely for this diagram. Existing Python runtime can host modular services; split workloads only when fault isolation or resource measurements justify it. Critical account transitions must be durable even if the in-process bus remains nondurable.

## 3. Existing components and proposed boundaries

| Module | Retain / extend | Responsibility |
|---|---|---|
| `core/`, `main.py` | retain, extend health/readiness | settings, lifecycle, typed events, database, scheduler, logging |
| `market/` | retain, improve gaps and freshness | exchange transport, symbol metadata, market observations, complete bars |
| `storage/` | extend | canonical records, provenance, partitions, retention, durable state |
| `features/` | implement | versioned batch/incremental causal features; no execution |
| `strategy/` | extend | existing `Bar`, `TradeIntent`, `Strategy`; registry and context adapters |
| `analytics/` or `research/` | implement | attribution, experiments, validation, model/strategy selection |
| `backtest/` | extend | deterministic historical execution; shared policy helpers |
| `risk/` | extend | intent validation, sizing, independent capital/exposure policy |
| `execution/`, `paper/` | extend | execution contracts, simulated fill state machine, recovery |
| `portfolio/` | extend | Decimal accounting, portfolio identities, projections |
| `models/` | later | training/inference adapters, registry and drift |
| `dashboard/` | implement read-only API | authenticated reporting from validated projections |
| `web/` | extend | real data UI, explicit stale/mock statuses |

Prefer current packages over duplicate engines. Suggested submodules: `features/{registry,engine,validation,store}.py`, `features/{technical,derivatives,microstructure,cross_sectional}/`, `strategy/{registry,orchestrator,context}.py`, strategy families under `strategy/`, `analytics/{attribution,regimes}.py`, `research/{manifest,runner,folds,robustness,promotion}.py`, `execution/{policy,costs}.py`, `portfolio/{journal,reconciliation}.py`. Names illustrative; use code-agent review to avoid overlap.

## 4. Contract evolution

Preserve `Strategy.on_bar(symbol, bar)` with an adapter. New context-aware protocol can accept immutable decision snapshots. No strategy reads unbounded future DB history or directly places orders.

```python
# Proposed contract (illustrative)
from dataclasses import dataclass
from typing import Protocol, Mapping
from strategy.base import Bar, TradeIntent
@dataclass(frozen=True)
class DecisionContext:
    symbol: str
    timeframe: str
    decision_ms: int
    bar: Bar
    features: Mapping[str, float | None]
    feature_version: str
    quality_flags: tuple[str, ...]
    regime: str
    universe_version: str
class ContextStrategy(Protocol):
    name: str
    version: str
    def decide(self, context: DecisionContext) -> TradeIntent | None: ...
```

Legacy adapter forwards complete bar only; context strategies get a point-in-time feature snapshot. Independent state per account/run/symbol; no mutable shared strategy instance. Strategy output is an intent, not an order. Shared validator ensures direction, finite prices, stop, target, positive expiry and geometry after sizing/fill reference; risk engine owns exposure decision. Proposed confidence field semantics must remain explicit (score vs calibrated probability). Tie-breaking deterministic and versioned. Use immutable IDs for order/signal/outcome links, correlation ID across logs.

### Proposed event contracts

Common envelope: `event_id`, `event_type`, `schema_version`, `source`, `event_ms`, `observed_ms`, `correlation_id`, optional `account_id`, `symbol`, sequence/watermark. Preserve existing `core/events.py`/shared event definitions, evolve compatibly rather than creating competing bus.

| Event | Payload / consumer | Durability policy |
|---|---|---|
| ValidatedBar | symbol, timeframe, open/close, completeness, provenance | canonical storage and deduplication |
| DataQualityChanged | stream, interval, gap/stale reason, severity | persisted quality audit |
| FeatureReady | snapshot ID/version, decision timestamp, validity | reproducible snapshot or derivation manifest |
| CandidateScored | strategy/version, score, costs, regime, reasons | experiment/decision audit |
| IntentCreated | signal ID, intent, context, account | durable before order request |
| RiskDecision | accepted/rejected, sized qty, limits snapshot | durable decision record |
| OrderTransition | order ID, status, qty, fill ID, prices/fees | durable financial journal |
| FundingSettled | position, settlement ID, signed amount | exactly-once effect via idempotency |
| PortfolioUpdated | account, sequence, equity/margin | projection from durable state |
| OutcomeRecorded | signal, outcome, verification source | durable linked outcome |

Market events tolerate explicit loss reporting and bounded retry/backfill according to stream capabilities; financial transitions cannot silently drop. Use backpressure and separate queues so storage errors don't create unbounded memory. Handle out-of-order arrivals using event time and arrival time; don't discard late corrections silently. Readiness is per stream/account, not just process health. Pause new risk when data or persistence degraded; keep safe reconciliation/risk-reduction path.

## 5. Data model evolution

Existing `symbols`, `candles`, `trades`, `funding_rates`, `open_interest`, `mark_prices`, `mark_price_klines`, `liquidations`, `stream_gaps`, `collection_runs`, `signals`, `signal_outcomes`, `paper_state` retained. Add only what is necessary for validated requirements; actual SQLAlchemy/Alembic design after schema inspection. Logical proposed entities:

| Entity | Keys / fields | Why |
|---|---|---|
| `data_quality_intervals` | source, symbol, timeframe/stream, start/end, reason, completeness, revision | distinguish absent from zero and track repair |
| `funding_settlements` | symbol, settlement_ms unique, rate, observed_ms, reference, provenance | authoritative settled data separate from indicative |
| `feature_snapshots` (optional cache) | symbol, timeframe, decision_ms, feature_version, input revision, payload/quality | reproducibility; compute on demand where cheaper |
| `strategy_versions` | strategy_id/version, code/config hash, status | immutable strategy identity |
| `research_runs` | run_id, manifest hash, dataset version, strategy/version, status, artifact URI | all experiments, not only successful |
| `paper_accounts` | account_id, network, initial capital, strategy version, status | independent portfolios |
| `account_journal` | account_id, seq unique, event_id unique, type, payload, event_ms | durable financial replay |
| `order_fills` | account_id, fill_id unique, order_id, signal_id, qty, price, fee, event_ms | audit and settlement exposure |
| `trade_diagnostics` | account/run/position identity, execution refs, excursions, attribution, quality | loss attribution |
| `promotion_decisions` | strategy/model version, evidence run IDs, gate result, reviewer/time | audit approved/rejected promotions |
| `model_versions` (future) | model_id/version, feature schema, data hash, artifact, validation, state | controlled model deployment |

Scope existing signal/outcome/state access by account and run. Don't assume a table name above is free on deployed revision. Monetary fields Numeric/Decimal, analytical features float, time UTC epoch ms, unique constraints and indexed query paths. Partition high-volume history; no per-tick feature JSON materialization across entire universe without budget. Separate raw immutable observations from corrected canonical history; version dataset references and correction provenance. Retention policy must preserve enough data to reproduce experiments (snapshot export with manifests/checksums before expiry). Avoid massive table rewrites, long locks and destructive downgrade. Use additive migration and copy validation.

## 6. Operational topology and AWS budgets

Keep collection as highest priority. Existing deployment docs mention 2 GB server; actual capacity not confirmed. Measure CPU/RSS/swap, DB storage and IOPS, ingestion lag, event loop lag, buffer occupancy, query durations, data loss and restart behavior before selecting new services. Proposed initial topology: existing collector + paper service; separate bounded research worker/process on copied data or separate instance; PostgreSQL with read-only research role; read-only reporting API. No assumption of EC2/RDS configuration. Do not run all-symbol hyperparameter grids against live database concurrently. Limit DB sessions, statement timeouts, worker concurrency and batch sizes. Use point-in-time incremental rolling windows and cached shared features rather than duplicate calculations per portfolio. Profile per-symbol feature cost and active accounts; scale from one challenger. Optional Parquet snapshots/object storage only when needed; no new cloud service required just for design.

Monitoring: source freshness and coverage; collector and per-stream reconnects; discarded/retried batch counts; event queue lag; strategy latency/rejections; journal/outcome lag; account reconciliation failures; funding coverage; research resource consumption; API staleness. Alert on unresolved financial invariants and new-risk gate state. Set thresholds based on measured deployment and owner risk budget, not invented current SLOs. Structured log keys and correlation ID, no credentials. Readiness transitions visible in dashboard.

## 7. Risk and UI boundaries

Phase 5 owns maximum daily loss (UTC boundary or explicitly defined reset), drawdown, correlated exposures, gross/net notional, leverage/margin, symbol concentration, position caps, liquidity and stale-data gates. Define limits in account-equity terms with pending orders included; make checks atomic with reservations. Model and strategy cannot override. Phase 6 live adapter requires testnet/reconciliation, credential isolation, kill switch and operator approval. No automatic live promotion.

Dashboard integration in parallel: proposed authenticated endpoints `GET /health`, `/markets`, `/data-quality`, `/paper/accounts`, `/paper/accounts/{id}/positions`, `/signals`, `/outcomes`, `/research/runs` with pagination, time ranges, provenance and freshness. No trading write endpoints in first rollout. Mock data visibly labeled or disabled when real data expected. Avoid direct DB credentials in browser/Tauri shell. Use account-scoped authorization and sanitized diagnostics. Existing UI/desktop remains intact. Frontend integration is not profitability improvement by itself.

## 8. Migration and tests

1. Confirm actual deployed revision and schema, establish versioned baseline and read-only evidence. Review 01 findings. No production changes yet.
2. Extract shared deterministic policies with fixtures; introduce quality flags and funding provenance; preserve public contracts.
3. Add durable journal/account identity and reconciliation; migration on copy; isolate one canary account.
4. Build feature service and historical replay adapter; test batch/live parity and causal availability.
5. Build experiment runner and registry; add strategy candidates; compare results.
6. Enable isolated paper challengers after research and accounting gates. Advance Phase 5 risk in parallel once trusted state contract defined.
7. Add read-only UI integration; later model registry and live adapter only under separate approvals.

Acceptance: module dependency boundaries, no cyclic service imports, shared calculation fixtures, idempotent events, deterministic replay, no future feature leakage, scoped accounts, migration compatibility, recovery after forced termination in staging, bounded resource use, no collector throughput regression, complete metrics/report provenance. No production migrations, restarts or trades without authorization. The proposed architecture is intentionally incremental and may be simplified after profiling.

---

## 9. HEAD integration: durable boundaries and scoped ownership (2026-12-13)

[11 §6A](11_RECONCILED_IMPLEMENTATION_PLAN.md#6a-head-audit-integration--canonical-work-ownership-2026-12-13) owns package order; [13 F01/F03/F07/F09/F11/F12/F13](13_PHASE_4_1_HEAD_AUDIT_AND_REMEDIATION.md#3-finding-register) is evidence. Existing P0-A–D components are the baseline, not candidates for replacement.

| Boundary | Owner | Invariant / verification |
|---|---|---|
| Financial transaction | P2-A | Doc 03 Option A; shared unit of work, durable revision and unique event identity, one writer per account; atomic fault tests |
| Account/run identity | P2-A | Immutable account and separate run/epoch, scoped joins/keys, additive legacy mapping, no state-key truncation collisions; two-account restart tests |
| Invalid decisions and order state | P2-A | Typed financial rows stay valid; sanitized decision envelope and recoverable/terminal order evidence; no retroactive fills |
| Historical coverage | P1 data qualification | Durable interval evidence or equivalent persisted audit; distinguish operational 48h readiness, unknown and historical coverage; bounded reads, restart/repair tests |
| Research snapshot | P1-D | Consistent bounded extraction, input bytes/checksums and retention; no unbounded transaction on collector; doc 12 access control |
| Risk reservation | P2-C | Atomic independent account limits including pending exposure; persistent daily-loss/drawdown locks; release once on cancel/fill/expiry/restart |
| Exchange boundary | Phase 6 (F13 deferred) | Inventory common versus simulation-specific capabilities before extracting minimal protocols; contract tests, durable remote identity and reconciliation, testnet only pending approval |
| Dashboard | P5 | Read-only DB role/API, account scope, stale/unknown/mock labels; no direct financial writes, no automatic controls |

Additive migrations: inventory actual schema and sizes, avoid long locks and destructive downgrades, prove legacy row/equity preservation with isolated PostgreSQL and rollback-compatible retained schema. Do not introduce an independent event-sourcing platform, extra service or broad refactor unless existing design cannot meet measured requirements. No new infrastructure for P2-B telemetry. Phase 6 may reuse P2-A identities but must not assume local exactly-once equals remote exactly-once. Owner decisions and operational qualifications remain open.

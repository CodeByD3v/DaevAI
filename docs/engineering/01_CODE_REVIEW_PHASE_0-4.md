# DaevAI — Engineering Code Review & Phase 4.1 Hardening Plan

> **2026-12-13 historical-review notice:** This review describes the November snapshot, not current HEAD. Preserve its original DAI IDs, reproduction evidence and conclusions as historical records. P0-A–D implementation is now merged at `d3745d2`; production qualification and later-package limitations remain open. See [13 — HEAD audit](13_PHASE_4_1_HEAD_AUDIT_AND_REMEDIATION.md) for current pinned evidence and [11 §6A](11_RECONCILED_IMPLEMENTATION_PLAN.md#6a-head-audit-integration--canonical-work-ownership-2026-12-13) for closure owners. Earlier priority labels and rollout order are superseded by doc 11; DAI-04/05/12/15/18 remain P2-A financial work, DAI-01 belongs to P1-A, DAI-10's November rerun is historical (new strict-funding qualification F06 is open). Do not infer a reproduced failure or current server state from this historical review.

**Review date:** 2026-11-24  
**Source:** `DaevAI-main (3).zip` (uploaded repository snapshot)  
**Scope:** Phases 0–4, with dependencies and interfaces relevant to Phase 5  
**Status:** Source review; AWS operation and validation reported by owner, not independently inspected  
**Suggested repository location:** `docs/CODE_REVIEW_PHASE_4.md`

## 1. Executive assessment

DaevAI has an implemented event-driven runtime, Binance USD-M futures market collector, historical PostgreSQL store, deterministic backtester and live-market paper trading engine. The owner reports that collection through validation is operational on AWS. The source snapshot still contains documented correctness limitations and failure-recovery risks. These do not justify rebuilding the platform. Address them in a focused hardening milestone before relying on the system for portfolio-wide risk management, live execution or model labels.

**Recommendation:** Continue Phase 5 design in parallel, but require closure of the high-priority accounting and data-quality findings before accepting a production-grade research or execution baseline. Do not enable real-money execution based on this review.

### Evidence and review boundaries

- **Confirmed:** behavior or contract directly visible in the uploaded source or its documentation.
- **Conditional:** failure mechanism visible in code; actual occurrence on AWS has not been demonstrated.
- **Limitation:** intentional approximation or exchange/data constraint, not necessarily a bug.
- **Deferred:** subsequent phase functionality, not a defect against current scope.
- Severity: **P1** high (material correctness, durability or safety); **P2** medium (observability, robustness or realism); **P3** low (documentation or maintainability). No independently demonstrated critical production incident.
- Paths and line references are relative to the uploaded snapshot; check deployed revision before editing. Recommendations are proposed changes, not changes already applied. No AWS access, database mutation, deployment, trading or service restart was performed.

## 2. Architecture and phase inventory

```mermaid
flowchart TD
    B[Binance USD-M market data] --> M[REST / WebSocket / symbol registry]
    M --> E[Async event bus]
    E --> A[Candle aggregator]
    A --> E
    E --> S[Storage service]
    S --> DB[(PostgreSQL)]
    DB --> BT[Historical backtester]
    BT --> R[Metrics / reports]
    E --> PS[Paper trading service]
    PS --> ST[Strategy / TradeIntent]
    ST --> RK[Risk engine]
    RK --> EX[PaperExchange]
    E --> EX
    EX --> L[Portfolio ledger]
    PS --> DB
    L --> DB
    DB --> RS[Signal resolver]
```

The diagram is logical, not a deployment topology. Historical replay and live-market paper trading are separate paths. The event bus is in-process, not a durable broker.

| Phase | Implemented capabilities | Remaining concerns |
|---|---|---|
| 0 Runtime | Configuration, logging, database sessions, migrations, scheduler, lifecycle, health, resilience, typed events | Failure isolation vs durability, critical-event handling |
| 1 Scanner | REST, WebSockets, dynamic symbols, trades, candles, mark/index prices, funding, OI, liquidations | Per-stream gap visibility, event ordering and freshness |
| 2 Storage | Batched persistence, partitioning, retention, backfill, gap audit, collection runs | Partial candles, funding semantics, dropped batches, irrecoverable observations |
| 3 Backtest | Closed-bar replay, next-open entry, EMA strategy, costs, metrics, universe filters | Mark-price liquidation, funding assumptions, stale reports, simplified execution |
| 4 Paper | Exchange interface, risk sizing, simulated fills, positions, stops/targets, funding, persisted state, signals/outcomes | Restart reconciliation, transactional consistency, protection contract, fill realism |

### Components to retain

- `core/`: centralized configuration, service lifecycle, structured logs and resilience primitives.
- `market/`: separate transport, symbol discovery and aggregation concerns.
- `storage/`: PostgreSQL schema, partition maintenance and table-isolated writes.
- `strategy/base.py`: reusable strategy interface; EMA is a plumbing/reference strategy.
- `backtest/`: deterministic replay and explicit cost accounting.
- `execution/base.py`, `paper/`, `risk/`, `portfolio/`: exchange abstraction, risk separation, Decimal ledger and persistence interfaces.
- `tools/`: operational scripts for smoke testing, backfill, gap audits, reporting and outcome resolution.
- `tests/`: existing regression coverage; extend it rather than replacing it.

## 3. Findings register

| ID | Priority | Phase | Classification | Finding |
|---|---|---|---|---|
| DAI-01 | P1 | 3 | Confirmed | Liquidation determined from trade-price OHLC |
| DAI-02 | P1 | 2–3 | Confirmed approximation | Funding snapshot semantics and assumed schedules |
| DAI-03 | P1 | 1–4 | Confirmed | Partial aggregated bars indistinguishable from complete bars |
| DAI-04 | P1 | 4 | Confirmed | Funding settlements missed during downtime |
| DAI-05 | P1 | 4 | Conditional | Ledger save failure allows continued trading; separate outcome transaction |
| DAI-06 | P1 | 4 | Confirmed contract gap | Target and expiry optional despite roadmap |
| DAI-07 | P1 | 2 | Confirmed failure policy | Failed storage batches discarded after retry policy |
| DAI-08 | P2 | 1–2 | Confirmed | Gap logging limited to liquidation stream |
| DAI-09 | P2 | 1–2 | Limitation | Live-only data not completely recoverable |
| DAI-10 | P1 | 3 | Confirmed documentation gap | Historical baseline predates fill-model correction |
| DAI-11 | P2 | 3–4 | Limitation | Fixed slippage, mark-based fills, simplified margin |
| DAI-12 | P1 | 4 | Conditional | Startup reconciliation limited to first 1,000 ordered unresolved signals |
| DAI-13 | P2 | 0–4 | Conditional | Event subscriber failures isolated without durable delivery |
| DAI-14 | P2 | 1–2 | Conditional | Duplicate/out-of-order constituent bars can distort aggregation |
| DAI-15 | P2 | 4 | Conditional | Funding processing depends on current position and next-time transition |
| DAI-16 | P3 | 0 | Confirmed | README entry point differs from runtime entry point |
| DAI-17 | P2 | 3–4 | Limitation | Baseline has no demonstrated trading edge |
| DAI-18 | P2 | 4 | Conditional | State keys and signal scopes may conflict across deployments |

## 4. Detailed review and remediation

### DAI-01 — Mark-price liquidation in historical replay (P1)

**Evidence:** `backtest/engine.py:277–325` (`_process`, `_exit_level`), `backtest/data.py`, `docs/ROADMAP.md:323`, `docs/BACKTESTING.md:112`. The exit function combines stop and liquidation levels and checks the trade candle's open/high/low. Mark-price storage exists, but the historical loader supplies trade-price bars and funding only.

**Impact:** Liquidation can be falsely triggered or missed when trade price and mark price diverge. PnL, drawdown, tail risk and future training labels can be incorrect. This is a documented unfinished Phase 3 item, not evidence of a failed AWS process.

**Remediation:** Load aligned mark-price candles for the same symbols and intervals. Check liquidation against mark prices independently of stop/target trigger prices. Specify trigger source and fill source separately. Define a conservative policy when both types of exit are possible within one bar. Missing mark-price data must be counted and explicitly reported; strict mode should reject inadequate coverage rather than silently mixing price sources. Keep the old mode only as an explicitly labeled comparison.

**Acceptance:** Synthetic long/short cases where only mark or only trade price crosses liquidation; gap opening; simultaneous stop/target/liquidation; missing mark bars; deterministic repeated replay. Report coverage and liquidation count by mode.

### DAI-02 — Funding data semantics (P1)

**Evidence:** `market/market_service.py:453–459`, `storage/repository.py:130–155`, `backtest/data.py::load_funding`, `backtest/funding.py::settled_rates`, `FundingSchedule.settlements`. The collector persists the last settled rate keyed by upcoming settlement time. The backtester already compensates using previous observations or an eight-hour inference; it also inserts assumed funding on a fixed time grid. This is not a simple uncorrected timestamp bug.

**Impact:** Missing observations and nonstandard or changing funding intervals may misassign rates or create assumed settlements that did not occur. Backtest costs use bar close as notional reference (`backtest/engine.py:283–290`), another approximation.

**Remediation:** Preserve the snapshot table semantics. Add a distinct authoritative settlement dataset keyed by symbol and actual settlement time, with provenance and available settlement mark price. Determine endpoint history availability and rate limits before scheduling backfill; do not assume a full year is available. Do not insert actual settlement timestamps into the existing snapshot schema without changing loaders. Use per-symbol schedules, clearly mark inferred data, and separate realized vs assumed counts and amounts.

**Acceptance:** Exact 1h/4h/8h schedules; interval changes; missing snapshots; positive and negative rates; long/short signs; no duplicate settlement; boundary timestamps; partial coverage reporting. Compare a bounded sample to authoritative exchange settlement records.

### DAI-03 — Partial candles treated as complete (P1)

**Evidence:** `market/candles.py:299–341`; `paper/service.py:167–182`; `docs/ROADMAP.md:284–294`. Aggregator emits a `CandleClosedEvent` on time-driven or stale close even if constituent candles are missing. It logs counts but does not expose completeness to consumers. Paper service feeds accepted timeframe events directly into strategy. Historical repair utilities already exist (`tools/backfill_history.py --overwrite`, `tools/audit_gaps.py`).

**Impact:** Restart at 10:37 can yield a nominal 10:00 hourly bar built from 23 minutes. Indicators, volume and signals may be wrong. A later repair of database rows does not undo signals already produced.

**Remediation:** Add quality metadata (`expected_count`, `received_unique_count`, completeness, provenance). Quarantine partial bars or mark them non-tradable. Restore constituent context or fetch authoritative closed candles before resuming affected symbols. Reconcile stored bars over interruption windows; keep repair audit trail. Rewarm indicators after corrections where required. Do not overwrite historical research datasets silently.

**Acceptance:** Restart mid-hour and mid-four-hour; one-minute gaps; stale eviction; repaired bar matches authoritative OHLCV; no signal on partial input; replay reproducibility after repair.

### DAI-04 — Funding reconciliation after restart (P1)

**Evidence:** `paper/exchange.py:168–205`, `docs/PAPER_TRADING.md:52–53`. Restore loads ledger; funding processing observes changes in upcoming funding time. Documentation explicitly states offline settlements are not charged.

**Impact:** Persisted balance and funding PnL may diverge from a continuously running paper account.

**Remediation:** Persist funding application records with a unique account/symbol/settlement key. At startup reconcile every missed settlement against position exposure at that time, using authoritative history where available. Apply funding and checkpoint atomically; unresolved inputs must flag accounting as incomplete. Block new entries until reconciliation finishes if account equity is uncertain.

**Acceptance:** Restart across one and multiple settlements; repeat startup; long and short; position opened after settlement; failure before/after commit; missing settlement history surfaced without inventing charges.

### DAI-05 — Paper state and outcomes are not one atomic durable transition (P1)

**Evidence:** `paper/exchange.py:329–349,498–506`; `paper/service.py:200–211`; `storage/paper_store.py:41–54,82–100`; `core/events.py::EventBus.publish`. Fill mutates ledger, publishes events and then persists. Outcomes and ledger are stored via separate sessions. `_persist` catches exceptions, sets `persist_ok=False`, and trading continues (also documented in paper guide).

**Failure scenario:** Outcome commits, then ledger save fails and process restarts; previous ledger may restore a position whose close is already recorded. Conversely an outcome subscriber failure can leave a closed position without an outcome. This is a conditional crash-consistency concern, not a verified AWS incident.

**Remediation:** Define atomic account transitions or transactional outbox/event journal with idempotent consumers; version state, enforce one writer per account, and reconcile journal vs snapshots at boot. Fail closed for new entries on durability errors; keep protective exits possible under a defined degraded-mode policy. Do not treat a red health flag alone as a durability guarantee.

**Acceptance:** Fault injection before and after each write/publication; DB unavailable; duplicate close event; concurrent symbols; restart; verify exactly-once logical financial effects, no orphan or resurrected positions and no silent loss of outcomes.

### DAI-06 — Signal protection contract (P1)

**Evidence:** `strategy/base.py::TradeIntent`, `risk/engine.py::RiskEngine.assess`, `paper/service.py:226–274`, `docs/ROADMAP.md:307`. Stop is required by the dataclass, but target and `max_bars` are optional. Risk only validates target direction if provided. Roadmap requires all three. EMA already supplies them.

**Impact:** A future strategy can submit an unbounded holding period or no target without violating current API. Invalid numeric values are also worth testing rather than assuming typed fields guarantee validity.

**Remediation:** Define a shared intent validator used in paper and backtest. Require finite positive prices, directionally valid stop and target, positive integer holding period, valid confidence and symbol filters. Record rejection reasons. If stop-only strategies are intentionally permitted, formally amend the roadmap and define a named policy instead of silently weakening validation. Check actual execution price after slippage/gaps against the approved risk assumptions.

**Acceptance:** Missing target/expiry, zero/negative expiry, NaN/infinity, wrong-side levels, tick rounding collapsing levels, gap across protection, valid long/short. Invalid intents must not reach exchange placement.

### DAI-07 — Storage retry exhaustion causes data loss (P1)

**Evidence:** `storage/persistence_service.py:294–383`. Buffers are drained under lock, writes isolated per table, transient errors retried, exhausted/nontransient failures logged with `rows_dropped` and batch discarded. This is intentional existing policy.

**Impact:** DB outage can produce gaps even while market sockets are healthy. A single invalid row can lose a table batch. Irrecoverable feeds make this more material than ordinary warning logs.

**Remediation:** Add per-table cumulative accepted/persisted/duplicate/dropped counters and durable loss intervals. For critical streams consider bounded disk spool or queue with explicit retention and replay. Quarantine poison rows with bounded batch splitting. Preserve per-table isolation and bounded memory; avoid unlimited retries or blocking all market handling. Backfill recoverable intervals after recovery.

**Acceptance:** DB disconnect/reconnect, retry exhaustion, invalid row amid valid rows, disk full, crash during flush, repeated replay. Account for every accepted event as durable, pending, duplicate or explicitly lost; load test under bounded resources.

### DAI-08 — Stream-gap coverage (P2)

**Evidence:** `market/websocket.py:786,882`, `storage/persistence_service.py:175,271`, `docs/ROADMAP.md:260–266,296`. Dedicated gap events currently cover liquidation disconnects only; collection runs track process-level outages.

**Impact:** Individual trade/mark streams can be interrupted while process uptime appears healthy. Observability is incomplete, not proof that streams currently lose data.

**Remediation:** Extend gap records to connection groups and relevant symbol subscriptions, recording reason, start/end and recovery status. Distinguish intentional resubscription, socket silence, scheduled maintenance and process death. Add freshness metrics and durable open-gap tracking where feasible. Do not infer liquidation feed failure merely from lack of liquidation events.

**Acceptance:** Clean close, abrupt close, retry loop, dynamic symbol changes, shutdown while disconnected and recovery; gap records cover affected streams without duplicate overlapping outage accounting.

### DAI-09 — Irrecoverable observations (P2)

**Evidence:** `docs/ROADMAP.md:246–250,294–299`. Liquidation stream is a snapshot feed, not a complete forced-order tape; raw mark updates and high-resolution OI observations during downtime cannot be fully reconstructed. Trade history recovery depends on API access and retention.

**Impact:** A missing liquidation observation is not equivalent to zero liquidations. Future features may suffer coverage-dependent bias.

**Remediation:** Define dataset quality tiers, observation coverage, missingness masks and provenance. Backfill only supported data; never synthesize exact ticks from aggregate bars. Exclude or flag insufficient-quality windows in model training and research.

**Acceptance:** Feature windows spanning outages produce explicit missingness; reports distinguish snapshot counts from total market liquidations; recoverable vs unrecoverable gaps documented.

### DAI-10 — Baseline needs rerun (P1 research gate)

**Evidence:** `docs/BACKTESTING.md:75–104`; `backtest/engine.py:314–317`. Nov 15 target gap-fill correction postdates Nov 14 baseline. Owner may have newer AWS results; snapshot does not contain them.

**Remediation:** Rerun the documented 4h and 1h experiments using corrected engine and versioned inputs; separately run after mark-price and funding changes. Record source revision, date range, symbol selection, dataset fingerprint, costs, funding assumptions, equity curve, trade list and output hashes. Retain old results as superseded, not deleted.

**Acceptance:** Repeat runs identical within documented numeric tolerance; report differences attributable to code/data/config; publish the updated baseline and avoid optimization on the evaluation window.

### DAI-11 — Execution and margin realism (P2)

**Evidence:** `paper/exchange.py:184–185,287–349`; `docs/PAPER_TRADING.md:49–50`; `docs/BACKTESTING.md:110–118`. Paper market fills use mark-price events after latency and fixed slippage, optional chunked fills; no actual depth or queue. Backtest uses flat fees and flat maintenance margin.

**Impact:** Simulated fills may be unattainable, particularly in thin markets, large orders or volatile periods. Mark price is useful for liquidation but not necessarily executable bid/ask. Partial fill chunking is synthetic.

**Remediation:** Preserve existing simulator as baseline. Introduce explicit fill/trigger/margin models, bid/ask or trade-price reference where available, liquidity-aware cost stress and exchange-specific margin tiers before live execution. Do not collect full depth for every symbol without capacity planning.

**Acceptance:** Bid/ask spread, latency, partial entry/exit, gap, insufficient margin, cost stress and different liquidity regimes; document residual discrepancies against observed market conditions.

### DAI-12 — Startup unresolved-order pagination (P1)

**Evidence:** `paper/service.py:119–125`; `paper/store.py::SignalStore.ordered_unresolved`; `storage/paper_store.py:58–71`. Startup queries unresolved ordered signals once; default limit is 1,000. Orders are in-memory; pending orders are deliberately classified LOST on restart.

**Impact:** More than 1,000 historical unresolved records can leave stale orders behind. Current open-position IDs can also consume the first page. No evidence that AWS currently has this backlog.

**Remediation:** Paginate by stable `(created_ms, signal_id)` cursor or use a scoped transactional reconciliation query. Exclude actual live position IDs; scope by account/network/strategy deployment. Differentiate never-filled, partially filled and fully closed records using durable evidence.

**Acceptance:** 2,500 unresolved records including live IDs, equal timestamps, repeated startup and concurrent new signals; all eligible records processed once, live positions untouched.

### DAI-13 — Event bus delivery semantics (P2)

**Evidence:** `core/events.py::EventBus.publish` gathers subscriber calls, logs exceptions and returns. No durable retry or global order guarantee is provided by this bus.

**Impact:** Publisher success does not imply all critical subscribers succeeded. Slow handlers may delay publisher completion; concurrent publishers may overlap. The isolation is useful for telemetry, but not sufficient for financial state durability.

**Remediation:** Classify events by criticality. Add handler failure counters, latency metrics, correlation IDs and explicit delivery semantics. Use durable journal/outbox only where correctness requires it; do not replace the entire bus with Kafka without evidence of need. Define per-symbol/account serialization boundaries.

**Acceptance:** Failing/slow subscriber, concurrent publications, duplicate delivery, shutdown draining, critical transition retry and recovery. Verify telemetry failures do not block unrelated paths.

### DAI-14 — Constituent candle uniqueness/order (P2)

**Evidence:** `market/candles.py:148–178` increments `received` and sums volume per input, sets close to most recently received event. Completeness is count-based. The helper itself does not enforce unique timestamps or event-time order.

**Impact:** If duplicate or out-of-order inputs reach the aggregator, counts/volume/open/close may be wrong and completeness may be declared early. Upstream behavior must be verified before claiming this has happened.

**Remediation:** Deduplicate by `(symbol, timeframe, open_time_ms)` before aggregation; maintain constituent timestamps, derive open/close by event time, reject or reconcile late updates. Bound retained state.

**Acceptance:** Duplicate minute, shuffled minutes, missing minute plus duplicate, late correction, boundary transition; expected unique count and OHLCV remain correct.

### DAI-15 — Funding transition timing (P2)

**Evidence:** `paper/exchange.py:187–205`. It uses the currently open position and current mark on observing a changed next funding time; skips if no position or position opened after previous boundary.

**Impact:** A position held at settlement but closed before the next poll can escape charge; multiple skipped periods are not reconstructed by one transition. Current mark may differ from settlement mark. These are conditional timing scenarios.

**Remediation:** Use settlement-time exposure history and a durable settlement ledger (shared with DAI-04), not only current position. Preserve fee/funding attribution for partial exits and closed trades. Reconcile outcome PnL if a late charge applies.

**Acceptance:** Close between settlement and poll; partially reduce after settlement; delayed poll across multiple boundaries; stale/out-of-order funding snapshots; no duplicate or omitted charges.

### DAI-16 — Startup documentation (P3)

**Evidence:** `README.md:94` uses `python -m market.market_service`; `main.py` is the orchestrated runtime entry point.

**Remediation:** Align README, deployment scripts and runbook; document environment activation and actual service unit command. Verify using a non-production environment. Do not change the running AWS service solely on this finding.

### DAI-17 — Quantitative baseline has no demonstrated edge (P2 research limitation)

**Evidence:** `docs/BACKTESTING.md:79–96`. EMA 12/26, ATR stop 2x, target 3x, expiry 48 bars; 15 liquid symbols selected from currently listed assets, 2025-11-15 to 2026-11-14. 3x leverage, 1% risk per trade, up to 10 positions. Approximately 6,100 of 6,200 funding settlements assumed.

| Run | Return | Trades | Win rate | Profit factor | Max drawdown | Sharpe |
|---|---:|---:|---:|---:|---:|---:|
| 4h, default costs | -36.0% | 739 | 40.7% | 0.88 | 56.7% | -0.53 |
| 1h, default costs | -96.6% | 2,583 | 39.1% | 0.73 | 96.7% | -3.59 |
| 4h, zero costs | -7.3% | 739 | 40.9% | 0.98 | 49.5% | 0.14 |

These are historical documented figures before the fill correction, not current AWS results. The baseline is intentionally a floor and plumbing test. Do not require EMA profitability to accept Phase 4 engineering. Do require positive after-cost, out-of-sample evidence and uncertainty estimates before promoting a future strategy, including comparison with doing nothing and take-all baseline. Control survivorship and selection bias, walk-forward leakage and repeated tuning.

### DAI-18 — Account and signal scope (P2)

**Evidence:** `docs/PAPER_TRADING.md:54–55`, `storage/paper_store.py:58–71,82–100`. Ledger key names network/timeframe (truncated to 32 chars in store); unresolved signal query has status filter but no explicit account scope.

**Impact:** Concurrent configurations sharing the same network/timeframe/database may restore or overwrite common account state or reconcile another deployment's signals. Single-instance operation may avoid the issue today.

**Remediation:** Introduce explicit durable account/run/strategy version identity; include scope in signal queries and state keys; enforce unique writer/lease where appropriate. Migration must preserve current ledger and historical signal references. Do not reset existing account to solve key collisions.

**Acceptance:** Two accounts same timeframe/network, different strategy configurations, long identifiers, independent restores and signal reconciliation, simultaneous writer rejection.

## 5. Additional architecture and operational review

### Phase 0 — Runtime

Keep the lifecycle abstraction and typed events. Verify startup order, readiness of storage before paper decisions, cancellation and shutdown flushes, task exceptions, monotonic duration measurements and clean restart behavior. The current audit did not profile resource usage or inspect service configuration. Avoid adding infrastructure dependencies purely for architectural aesthetics.

### Phase 1 — Market ingestion

Measure per-stream event age, symbol subscription counts, reconnect frequency, throttling and duplicate events. Test stale vs genuinely quiet streams separately. Confirm REST limits and retry behavior in the deployed configuration; do not assume multiple API keys increase IP-based capacity. Verify symbol listing/delisting transitions and symbol filters before paper execution.

### Phase 2 — Database

Retain partitioned trade/candle storage and retention policy. Verify partition creation ahead of rollover, indexes against actual query patterns, autovacuum, disk headroom, backup/restore and migration revision. Compare logical completeness with database row counts: counts alone cannot detect partial candle values. Add bounded monitoring, avoid unrestricted scans of raw trades on the production server.

### Phase 3 — Research

Keep deterministic bar replay, conservative ambiguous-bar ordering and explicit costs. Extend experiment manifests, mark/funding coverage, gap exclusions and reproducibility. Current historical replay is not identical to live event execution; use parity fixtures and report intentional differences rather than promise exact parity.

### Phase 4 — Paper trading

Keep exchange contract, signal-first persistence, risk sizing and Decimal accounting. Distinguish candle-derived hypothetical outcomes (`verification_source=candles`, no PnL) from executed simulated outcomes (`paper_exchange`). Track pending, partial, filled, rejected and lost orders; record account exposure and financial transitions durably. Validate exact ledger equations using its documented balance/margin convention rather than assuming margin itself is an expense.

### Not Phase 4 defects

Portfolio-wide daily loss, correlated exposures, risk budgets and drawdown lockouts belong to Phase 5. Real Binance execution, reconciliation against exchange accounts, manual approval and live kill switch belong to Phase 6. Feature pipelines, model registry/training and learning loop belong to later phases. The dashboard's mock-data integration is a separate frontend workstream. Their absence is not a reason to rebuild Phases 0–4. Roadmap items for early alerts and exchange announcements should be explicitly scheduled if still desired.

## 6. Verification performed

Executed in the local audit environment:

```bash
python -m pytest -q tests/test_backtest_engine.py tests/test_backtest_metrics.py tests/test_backtest_universe.py
```

**Result: 45 passed in 0.43s.** This establishes passing selected regression tests only, not production correctness or profitability.

```bash
python -m pytest -q tests/test_paper_exchange.py tests/test_paper_service.py tests/test_paper_resolver.py tests/test_position_cap.py
```

**Result: collection interrupted with two import errors (`ModuleNotFoundError: No module named 'structlog'`).** No pass/fail conclusion for this group. This is an audit-environment dependency blocker, not a demonstrated application defect. Run in the project's dependency-complete environment or isolated CI; do not install packages into the running AWS service for this audit.

Existing relevant tests include `test_candles.py`, `test_stream_gaps.py`, `test_flush_retry.py`, `test_persistence_service.py`, `test_backfill_history.py`, `test_audit_gaps.py`, `test_paper_exchange.py`, `test_paper_service.py`, `test_paper_resolver.py` and `test_position_cap.py`. Existing tests cover normal operation and several failures, but the proposed acceptance cases require explicit evidence; this review does not claim every case is currently missing from tests.

## 7. AWS operational evidence request (read-only)

Owner reports the entire pipeline through validation is working. Accept this as reported status; reconcile deployed code with the snapshot before classifying each finding as open or fixed. Use existing runbook commands or a read-only account. Never share `.env`, API keys, database credentials, full connection URLs, tokens or private keys.

### Evidence packet

| Evidence | Purpose |
|---|---|
| Deployed revision (`git rev-parse HEAD`, `git status --short`) | Determine source drift; ZIP may lack Git metadata |
| Service uptime and recent restart history | Validate lifecycle and interruption windows |
| CPU, memory, swap, disk, database size | Assess capacity and resource headroom |
| Sanitized collector logs and freshness counters | Check dropped events, stale connections, flush failures |
| Collection runs, stream gaps, candle audit | Establish coverage and repair status |
| Migration revision, partition inventory, backup restore evidence | Storage correctness and resilience |
| Latest backtest manifests and reports | Verify corrected baseline and assumptions |
| Paper signal/outcome counts, state checkpoints, restart evidence | Validate decision chain and accounting |
| Test summary from matching deployment revision | Confirm regression suite |

Example bounded diagnostics (run only in the intended deployment context):

```bash
git rev-parse HEAD
git status --short
uptime
free -h
df -h
# Use the actual service unit name from your deployment:
# systemctl status <service-unit> --no-pager
# journalctl -u <service-unit> --since '24 hours ago' --no-pager
```

Review logs for secrets before exporting; commands are suggestions and were not run on AWS. Do not run migration upgrades, overwrite backfills or restart services during read-only audit. Existing `tools/audit_gaps.py` is documented as read-only, but select bounded scope and inspect help before running against a large database.

Example PostgreSQL queries based on paper store schema (use a read-only role, bounded timeout and a suitable reporting window on the server):

```sql
BEGIN READ ONLY;
SET LOCAL statement_timeout = '5s';
SELECT s.status, count(*)
FROM signals s
WHERE s.created_ms >= extract(epoch FROM now() - interval '7 days') * 1000
GROUP BY s.status;

SELECT o.verification_source, o.outcome, count(*), sum(o.net_pnl) AS net_pnl
FROM signal_outcomes o
WHERE o.exit_ms >= extract(epoch FROM now() - interval '7 days') * 1000
GROUP BY o.verification_source, o.outcome;

SELECT key, updated_ms FROM paper_state ORDER BY updated_ms DESC LIMIT 20;
ROLLBACK;
```

These are diagnostic aggregates, not a complete accounting proof. Avoid exporting raw ledger JSON unless sanitized. Confirm column and schema compatibility on deployed revision. Backtest tools should run on a suitable research instance or bounded workload, not compete with production ingestion.

## 8. Phase 4.1 implementation plan

| Work package | Findings | Dependencies | Deliverable |
|---|---|---|---|
| A: Data quality | 03, 07, 08, 09, 14 | Event/schema compatibility | Complete-bar gate, loss telemetry and repair process |
| B: Funding truth | 02, 04, 15 | Authoritative history availability, durable exposure records | Settlement provenance and idempotent reconciliation |
| C: Financial durability | 05, 12, 13, 18 | Account identity, DB transaction strategy | Journal or atomic transitions, restart repair |
| D: Signal contract | 06 | Shared validation policy | Consistent strategy/backtest/paper rejection rules |
| E: Research baseline | 01, 10, 17 | A/B quality evidence | Mark liquidation, updated versioned reports |
| F: Execution fidelity | 11 | Data and performance budget | Explicit simulation modes, cost stress |
| G: Documentation | 16 | Confirm runtime command | Correct README/runbook |

Suggested order: establish deployed revision and baseline evidence first; implement A, B, C and D with backward-compatible migrations and regression tests; complete E against clean versioned data; scope F based on intended strategy horizon and size; close G alongside changes. Phase 5 risk design may proceed in parallel but must consume trustworthy equity, exposure and lifecycle state.

### Deployment procedure (proposed, not executed)

1. Capture current deployment revision, database migration head and sanitized metrics; take verified backup before schema changes.
2. Create small reviewable branches, preserve existing interface contracts or version them explicitly.
3. Add regression fixtures that reproduce each failure mode before fixing it.
4. Run full dependency-complete tests plus isolated PostgreSQL integration and fault injection.
5. Validate migration on a copy, including upgrade/rollback or documented forward recovery; do not silently reinterpret existing funding rows.
6. Deploy to staging or independent paper account; compare against the old baseline without duplicate collector/trader writers.
7. Schedule approved production changes around collection boundaries with repair windows and rollback criteria.
8. Reconcile state, funding and candles after deployment; inspect evidence before closing findings.

## 9. Acceptance gates and checklist

- [ ] Reconcile AWS deployed revision against this review; mark each finding fixed/open/not applicable with evidence.
- [ ] Complete-candle signals only; repair and provenance recorded.
- [ ] Storage loss accounted for by stream/table; resource bounds established.
- [ ] Mark-price liquidation replay passes long/short and ambiguity tests.
- [ ] Funding data provenance, interval semantics and restart reconciliation validated.
- [ ] Financial state/outcome crash recovery is idempotent and consistent.
- [ ] Stop/target/expiry policy explicitly enforced in both engines.
- [ ] Startup reconciliation processes all eligible account-scoped orders.
- [ ] Full test suite passes in dependency-complete environment, including database integration.
- [ ] Updated versioned baseline reports produced and limitations disclosed.
- [ ] Paper multi-day evidence and controlled restart/failure tests recorded (owner reports existing validation; reuse matching evidence).
- [ ] Runbook, README and roadmap updated to reflect actual deployed behavior.
- [ ] Phase 5 risk interfaces designed around reconciled equity and exposure.

Suggested numerical tolerances, uptime targets and latency SLOs should be agreed from actual AWS capacity and strategy requirements. This review does not invent production measurements or impose arbitrary performance thresholds.

## 10. Definition of done / handoff to coding agent

Use this document as a review backlog, not authorization to modify production. For each finding: inspect cited code and deployed revision, reproduce or verify, propose minimal change, add regression tests, document migration and rollback implications, and return a diff with test evidence. Do not implement later-phase features opportunistically. Do not delete historical data, reset paper balances or expose credentials. If a finding is already fixed, attach the commit and verification rather than duplicate work.

**Final verdict:** Phases 0–4 provide a credible engineering foundation, and AWS operation is reported by the owner. The most consequential remaining source-level concerns are data completeness, liquidation/funding accuracy, and durable paper-account reconciliation. Phase 4.1 is a proposed targeted hardening milestone, not an existing roadmap phase. No direct production failure has been established, no source code was changed, and no AWS runtime results were independently collected. This review is focused, not an exhaustive line-by-line security, performance or formal verification audit.

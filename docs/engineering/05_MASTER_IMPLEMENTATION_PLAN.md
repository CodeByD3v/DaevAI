# DaevAI — Master Implementation Plan & Engineering Handoff

> **2026-12-13 sequencing reconciliation:** This is the original W-ID register and historical handoff, not the current execution schedule. [11 §6A](11_RECONCILED_IMPLEMENTATION_PLAN.md#6a-head-audit-integration--canonical-work-ownership-2026-12-13) is canonical for P0–P5 and Phase 6 ownership, dependencies and gates; [13](13_PHASE_4_1_HEAD_AUDIT_AND_REMEDIATION.md) preserves audit evidence. P0-A–D code is merged, qualification remains open. Tickets A–F and W IDs are retained, not reopened wholesale. Ticket B's paper settlement accounting and Ticket C financial atomicity/pagination belong to P2-A; mark liquidation and diagnostics to P1-A/B, research to P1-C/D/E. Offline research can proceed after its own data/label gates, without financial migration. Ticket F requires P2-A durability and account isolation, P2-C risk, P3-A parity and owner approval. Doc 12 governs trial budget/holdout. No additional remediation phase or production authorization.

**Date:** 2026-11-24 | **Status:** proposed backlog; requires owner approval and deployed revision verification

## 1. Executive decision

Retain Phases 0–4. The owner reports that collection through paper validation works on AWS. The uploaded snapshot shows documented simulation/accounting limitations, conditional durability risks and an intentionally weak EMA reference strategy. No direct AWS failure or current paper loss has been independently established. Do not equate profitability with process health. Do not rewrite working services or tune the EMA baseline until the research report is green. Build a reproducible research process, not a guaranteed-profit bot.

Read these documents in order:

1. `01_CODE_REVIEW_PHASE_0-4.md` — original 18 source findings with exact paths, line references, failure scenarios and tests. Preserved unchanged.
2. `02_QUANTITATIVE_RESEARCH_ENGINE.md` — research problems, loss attribution, features, scanner, regimes, hypotheses, walk-forward, robustness, model progression.
3. `03_BACKTEST_AND_PAPER_TRADING_V2.md` — execution fidelity, funding, financial durability, parity, independent paper accounts and AWS evidence.
4. `04_ARCHITECTURE_EVOLUTION.md` — target contracts, modules, schemas, operational boundaries and migration.
5. This file — work sequence, dependencies, acceptance gates and coding-agent instructions.

The original review uses P1/P2/P3 (high/medium/low). New specifications use P0/P1/P2 for proposed work urgency (correctness prerequisite / core capability / later enhancement). P0 below is an engineering dependency, not an assertion of an ongoing critical incident. IDs remain stable; overlapping findings are one work item, not duplicated fixes.

## 2. Consolidated problem register

| Work ID | Original references | Problem | Action | Priority |
|---|---|---|---|---|
| W01 | DAI-03,07,08,09,14; QR-03; EX-04; AR-08 | Partial/duplicate/out-of-order candles, discarded batches, incomplete stream gaps, irrecoverable history | Complete-bar gate, durable or explicitly accounted loss, repair/provenance | P0 |
| W02 | DAI-02,04,15; EX-02 | Indicative vs settled funding, assumed schedule, downtime and poll timing | Authoritative events and idempotent exposure reconciliation | P0 |
| W03 | DAI-05,12,13,18; EX-03,06,10; AR-02,04 | Non-atomic ledger/outcomes, persistence failure, recovery limit, account scoping | Atomic financial journal, pause new exposure, scoped pagination and recovery | P0 |
| W04 | DAI-06; EX-05 | Mandatory protection contract gap | Shared validation and expiry semantics | P0 |
| W05 | DAI-01,10; EX-01,12 | Trade-price liquidation and outdated baseline | Mark-price replay and corrected versioned reruns | P0 |
| W06 | DAI-17; QR-01,02; EX-11,14 | No demonstrated strategy edge and incomplete loss attribution | Export AWS results; gross/net, MFE/MAE, costs, regime and counterfactual separation | P0 |
| W07 | DAI-11; QR-09; EX-07,08,09; AR-03 | Simplified fills, fixed costs, mismatched engine assumptions | Shared execution semantics, parity harness, liquidity-aware stress | P1 |
| W08 | DAI-16 | README runtime command mismatch | Confirm entrypoint and update docs | P2 |
| W09 | QR-04,05,08; AR-01 | No usable feature/context/scanner layer | Point-in-time features, regime experiments, eligibility and ranking | P1 |
| W10 | QR-06,07,10 | Single strategy, weak experiment automation and selection bias | Registry, hypothesis suite, chronological validation, experiment lineage | P1 |
| W11 | EX-10; AR-04 | Single paper portfolio and isolation limitations | Independent account/strategy state with safe migration | P1 (after W03) |
| W12 | EX-13; AR-06 | Missing Phase 5 portfolio safeguards | Exposure, allocation, correlated risk, daily loss, drawdown | P1, safety gate |
| W13 | AR-05 | AWS research workload contention | Profiling, bounded workers, data snapshots, ingestion priority | P1 |
| W14 | AR-07 | Mock UI and no integrated reporting API | Authenticated read-only reporting and explicit freshness | P2, parallel |
| W15 | QR-11; AR-09 | ML not implemented | Classical baselines, model validation and shadow deployment | Later, Phase 7 |

W08 documentation can be fixed alongside any approved branch. W14 is not required to establish profitability. W12/W15 are deliberately deferred capabilities, not missed Phase 4 scope. All 18 original findings appear in this mapping; new proposals supplement rather than replace them.

## 3. Stage 0 — Verify the deployment before editing

Owner or AWS-connected coding agent: collect deployed commit, clean/dirty state, migration head, service unit name, process uptime, sanitized strategy config, current paper account start/identity and current source files. Verify all 18 findings against deployed revision, classify `confirmed`, `fixed`, `conditional`, `limitation`, `deferred`, `not applicable` with source and runtime evidence. If already fixed, attach commit/test evidence and skip duplicate implementation. Do not output `.env`, AWS credentials, API keys, DB passwords or raw sensitive ledger data. Do not restart/upgrade/modify production.

Deliver `verification_register.md` with columns `finding_id`, `deployed_commit`, `status`, `evidence`, `severity`, `proposed_change`, `tests`, `migration`, `owner_approval`. Use read-only bounded queries from 01/03, export `metrics.json`, `trades.csv`, `equity.csv`, actual paper-exchange outcomes and signal rejection aggregates. Inspect resource usage and database coverage before choosing workload. A lack of runtime evidence is not a failed test.

## 4. Work packages and dependency order

| Milestone | Work | Dependencies | Definition of done |
|---|---|---|---|
| 4.1A Data integrity | W01, initial W13 | Stage 0 | complete candles only, repair and loss telemetry, bounded buffers and resource baseline |
| 4.1B Financial integrity | W02, W03, W04 | Stage 0, agreed data/identity contracts | authoritative funding and crash-consistent account, no duplicate financial effects |
| 4.1C Simulation baseline | W05, W06 initial, W08 | 4.1A/B where relevant | corrected backtest, versioned reports, actual paper export and quantified limitations |
| 4.2 Features and diagnostics | W09, W06 expanded | 4.1A, shared execution reference | causal feature parity, attribution reconciliation and regime labels |
| 4.3 Research engine | W10, W07, W13 | 4.1C, 4.2 | frozen hypotheses, multiple folds, matched controls, cost/parameter stress and uncertainty |
| 4.4 Strategy expansion | W10 candidate implementations | 4.3 | EMA control + three candidates, all trials registered; rejection is valid result |
| 4.5 Paper benchmarking | W11, W07 forward parity | 4.1B, 4.3/4.4 | isolated control/challenger, measured parity and stable reconciliation |
| 5 Risk & allocation | W12 | trustworthy account state | independently enforced limits, concurrent reservations, fail-safe tests |
| 6 Live infrastructure | existing roadmap | Phase 5 and execution safety tests | testnet and reconciliation only until explicit live gate approved |
| 7 ML | W15 | 4.2/4.3 data and research foundation | calibrated baselines, model registry, holdout and shadow evaluation |
| 8 Learning | existing roadmap | 7 | drift monitoring, controlled retraining and rollback |
| 9 UI/monitoring | W14 | stable read models | actual API, explicit data status, no mock/live confusion |

Phase labels 4.1–4.5 are proposals, not existing roadmap entries. Phase 5 design can proceed in parallel with research; do not postpone safety until a profitable candidate emerges. Phase 9 read-only UI can proceed in parallel. Phase 6 adapter development is distinct from real-money deployment; no live trading without separate explicit approval, operational safety and validated economic case.

Research sequencing amendment (2026-11-27): [12](12_RESEARCH_PREREGISTRATION_PROTOCOL.md) governs W09/W10/W15 experimental work. Mandatory research infrastructure and E00–E04 come first; E05/E06 are conditional and E07 optional. A catalogue of possible models does not create implementation obligations. No additional work-package identifiers or deployment authorization.

## 5. First implementation tickets

### Ticket A — Quality and completeness

Reproduce restart partial-bar and duplicate constituent failures with fixtures. Define expected constituent count and timestamp alignment for each timeframe. Reject missing/duplicate/out-of-order constituents or rebuild canonical aggregate deterministically. Mark invalid/partial bars and prevent strategy ingestion. Add bounded repair after restart, loss counters and stream gap provenance. Track unrecoverable intervals instead of fabricating data. Test gaps, duplicates, repair idempotency and collector backpressure. Completion: complete-only signals and explicit unresolved coverage report.

### Ticket B — Funding truth

Reproduce snapshot timestamp mismatch and offline settlement cases. Add authoritative settlement history with provenance, actual intervals and idempotent position/account charges. Reconstruct exposure from fills and reconcile delayed settlements even after position closes. Test restart, positive/negative rates, partial fills, duplicates, variable intervals and missing reference price. Migration preserves old observations. Completion: reference ledger and replay agree; assumed settlement fraction reported.

### Ticket C — Durable financial state

Reproduce a DB failure between ledger and outcome, restart with >1000 unresolved orders, and account collision. Introduce transaction/journal design, scoped account identifiers and cursor-based recovery. On failure pause new exposure, retain risk-reducing path and report health. Test kill/crash injection, idempotent recovery, concurrent accounts and preserved balances. Completion: no unaccounted financial effect or unresolved state hidden by green health.

### Ticket D — Simulation and diagnostics

Add aligned mark-price liquidation, explicit trigger/fill policy, strict missing-data behavior and shared protection validation. Extend existing tests for stop/target/liquidation ambiguity, gaps, actual entry geometry and expiry. Add per-trade reference/executed PnL, costs, MFE/MAE and coverage. Rerun 1h/4h baselines under identical declared assumptions; no assumption of positive result. Export matched paper data and report deviations. Completion: arithmetic reconciles and corrected reports are reproducible.

### Ticket E — Research MVP

Implement first causal candle features (returns, ATR%, EMA slope, ADX, volume/taker imbalance with missingness) and point-in-time universe. Add regime baseline, registry and walk-forward runner. Test the EMA control and only the approved initial transparent hypotheses, single-factor, logistic and ridge experiments under protocol 12. Register all runs, use train/calibration/validation separation and fresh holdout/prospective data. Cost stress, block uncertainty, sensitivity and exposure. Completion: decision report explaining why each candidate accepted/rejected; no forced profitable result.

### Ticket F — Forward paper benchmark

Use independent account IDs and shared feature cache. Start one challenger next to existing EMA account after accounting gates. Compare matched risk, data quality, actual vs modeled costs, rejections, equity and drawdown. Set sample requirement based on dependence and uncertainty, not arbitrary number of days. No automatic promotion. Completion: scoped restart and load tests pass; live collector unaffected; forward evidence reviewed.

## 6. Test and validation matrix

| Layer | Test class | Acceptance evidence |
|---|---|---|
| Runtime | unit + subscriber fault injection | bounded failures, correct health and readiness |
| Data | aggregation/gap fixtures, integration DB | complete-bar invariant, repair reproducibility, loss accounting |
| Funding | unit and historical settlement integration | signed charges once, offline replay, provenance |
| Backtest | deterministic fixtures + regression | no lookahead, aligned mark liquidation, conservative ambiguity, repeatable artifacts |
| Paper | tick replay + parity + crash recovery | account/fill/outcome reconciliation, scoped restart |
| Risk | concurrent reservations, limits and rejects | no bypass, no extra exposure on stale/failed state |
| Features | prefix invariance, batch/incremental, nulls | causal equality and explicit missingness |
| Research | split and leakage tests, bootstrap, manifest | no overlap contamination, all trials traceable |
| Multi-account | integration and concurrency | no cross-account state contamination |
| AWS | bounded load, controlled staging restart | collector metrics stable relative to approved baseline |
| UI/API | contract, auth, stale/mock behavior | account-scoped read-only actual values |

Original review recorded 45 backtest tests passed and paper test collection blocked by missing `structlog`; these are historical review results, not a new full-suite run. Re-run all tests with project's declared dependencies on isolated environment. Use `pytest -q` only after reviewing test config and ensuring no production credentials or database endpoints. Add integration PostgreSQL and fault injection rather than relying on mocks only. Capture exact commands, commit and test output. Avoid fake pass claims.

## 7. Release gates and rollback

**Gate A — Engineering:** quality, settlement, financial invariants and crash recovery proven; no silent data loss; critical findings disposition with evidence. **Gate B — Research:** causal data and reproducible net economics, chronological validation, uncertainty, cost stress, independent holdout, predefined drawdown/portfolio limits. **Gate C — Paper:** independently scoped forward execution, matched expectations and no material unexplained divergence; adequate effective sample. **Gate D — Live:** Phase 5 controls and Phase 6 testnet, kill switch, security, operator approval and explicit capital/risk budget. Passing one gate does not imply next gate passes. No performance guarantee.

Use small branches and reviewable commits. Before schema migration verify backup/recovery and test on copy. Deploy additive schema changes before readers/writers require them; plan forward recovery rather than destructive rollback. Feature flags for new strategies and account activation, default off. One writer per account. Canary isolated paper account before production configuration changes. Rollback by disabling new entries/features and reconciling journal; never erase financial events or reset old account to make rollback easy. AWS changes require owner approval. Document migration, resource constraints and rollback per PR.

## 8. Coding-agent handoff prompt

Copy the following into Claude Code/Codex on the AWS-connected profile:

> Read all five documents in this engineering pack and the current repository docs, especially ROADMAP, MODELING, BACKTESTING, PAPER_TRADING and ARCHITECTURE. Treat all recommendations as hypotheses or proposed designs until independently verified. Start in read-only mode. Compare the actual deployed commit and configuration with the reviewed snapshot. Produce a verified findings register for DAI-01–18, QR, EX and AR items, distinguishing already-fixed, confirmed, conditional, limitation and deferred. Capture sanitized runtime and trade evidence using bounded read-only queries. Do not print secrets, restart services, change database records, enable live trading or deploy changes. Then propose a dependency-ordered implementation plan mapped to W01–W15, with exact file changes, regression tests, migrations, compatibility, resource budget and rollback. Keep the current architecture and reuse existing code. Do not implement multiple overlapping engines. Present the first small work package for owner approval before edits. After approval, implement incrementally, reproduce each defect before fixing, run tests in isolation, and attach evidence. Preserve EMA as a control, never optimize on the holdout or promise profitability. Close findings only when acceptance evidence exists.

## 9. Progress tracking template

```markdown
| Work ID | Status | Owner | Branch/commit | Evidence | Tests | Migration/rollback | Next decision |
|---|---|---|---|---|---|---|---|
| W01 | Unverified on deployed revision | TBD | | | | | Verify |
```

Use `unverified`, `verified-open`, `in progress`, `blocked`, `fixed-tested`, `deployed-validated`, `accepted limitation`, `not applicable`. A code change is not deployed validation. Retain original source references and update ROADMAP only when acceptance gates are met.

## 10. Final scope and limitations

This package consolidates previously discussed issues and proposed improvements; it is not an exhaustive formal verification or security penetration test. Exact causes of current AWS paper performance require exports. Historical returns predate the documented fill correction. No new strategy has been tested, no production data retrieved, no source code modified and no test suite newly run for this package. Proposed architecture, priorities, schemas and numerical research gates require owner review. The aim is to fix correctness first, then build scientifically valid research and compare strategies; loss remains possible even after all engineering work is complete.

## 11. Model and statistical extension — work breakdown (2026-11-26)

Read 06–10 in addition to 01–05. Existing W IDs remain authoritative; these subpackages are not duplicate tickets. The repository MODELING.md governs baseline comparisons, causal inputs and ship gate.

| Subpackage | Parent | Dependencies | Acceptance evidence |
|---|---|---|---|
| W10.a Statistical robustness | W10/W06 | Corrected baseline and attribution | 07 bootstrap/scenarios, uncertainty, trial history and chronological folds |
| W09.a Statistical context | W09 | Causal features and quality | 07/08 simple EWMA/regime baseline when needed; optional GARCH/HMM only with residual-problem evidence |
| W07.a Execution calibration | W07 | Verified execution observations | 07 conditional cost/latency; documented data limits, parity |
| W12.a Statistical risk | W12 | Reliable portfolio and deterministic limits | 07 ES/covariance/downside, stress and independent enforcement |
| W15.a Classical predictions | W15 | W09/W10, approved research data | 08 logistic/ridge and applicable calibration; boosting and extra prediction heads conditional on protocol 12 |
| W15.b Ranking and forecast | W15 | W15.a and resource profiling | 08 conditional cross-sectional rank and capital-time allocation; net economics primary; optional duration/Kronos/other challengers only with incremental evidence |
| W15.c External intelligence | W15/W09 | Numerical baseline and provider approval | 09 official events, optional local FinBERT/free public data, provenance/security and ablation; paid providers excluded |
| W15.d Governance and learning | W15 / Phase 8 | All applicable model gates | 10 registry, shadow, independent paper, drift/retrain/rollback |

Apply G0–G7 in document 10. Start W10.a alongside corrected Phase 3 reruns, W09.a with feature engine, and W12.a with Phase 5 design. Do not delay deterministic risk for ML. Research candidates can be rejected. Open-source/provider evaluation is read-only until dependency, licensing, cost and security approval. No real trading authorization or AWS modifications follow from the pack.

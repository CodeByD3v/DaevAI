# DaevAI Full-System Audit & Task Breakdown (2026-12-27)

> [!IMPORTANT]
> **Docs-Only Draft PR:** Zero source code, configuration, schema, test, or frontend files were modified. This folder (`docs/audit/`) documents findings from a read-only audit of DaevAI at commit `803247334741b919ddedb011ec29e726bec4b1fa` (post-PR #25 merge) and decomposes every finding and recommendation into independently executable, compute-aware task tickets.

---

## 1. Executive Summary

DaevAI has unusually strong engineering discipline for provenance, determinism, and fail-closed safety (`P0-A` through `P0-D`, `P1-A`, `P1-B`, `P1-C`). However, reviewing **every markdown file in `docs/` and `docs/engineering/`**, the **entire active codebase**, **hardware capacity on both machines**, and **live official Binance USDⓈ-M Futures documentation** surfaced four overarching risks:

1. **Immediate production & data-integrity bugs** — including an active collector memory leak (**M01**: ~100 MB → 682 MB RSS in ~45.5 h on a 2 GB `t4g.small`), `tools/backfill_history.py:548` querying `timeframe = NULL` for default mark-price backfills, `market/websocket.py` `group_id` reuse after unsubscribe and degraded-health blind spots, a `CircuitBreaker` `HALF_OPEN` wedge on cancellation/JSON errors, inline `StorageService` flushes stalling WebSocket ingestion, `tools/audit_gaps.py` masking gaps and inventing false outages, and CRLF line endings breaking `deploy/setup_ec2.sh`.
2. **Financial, exchange-mechanics & parity gaps** — default `liquidation_fee = 0.005` (0.5%) is **2.5×–4× lower** than live Binance USDⓈ-M Liquidation Clearance Fees (**1.25%–2.00%**); `portfolio/ledger.py:188-215` over-caps liquidation losses after a partial loss-taking close; `paper/exchange.py:497` ignores pending-entry margin; `main.py` omits `warmup_loader` and uses hardcoded `PaperConfig` cost defaults; backtest and paper diverge on fill price domain (Last vs Mark), liquidation fill price, expiry clock, sizing price, and tick/lot rounding; and `P2-A` (atomic transactions + durable funding reconciliation) remains open.
3. **Severe compute misallocation & over-engineering** — `P1-C` spent six review cycles (`R03`–`R03-F`) hardening cryptographic hash chains and 2,106-bit exact volume accumulators for 11 textbook indicators while **current PostgreSQL tables lack availability clocks and revision history** and JSON + SHA-256 **doubles** runtime to ~8.5k decisions/s (projecting **4.4–8.6 hours** for 500 symbols × 1 year of 1m bars before DB I/O). Similarly, `p1a_final_phase_profile.json` shows **83.3%** of replay wall time is SQL/Python normalization and canonical JSON hashing, and the 2M mark-row cap rejects 1 year of 1h data (`519 × 8,760 = 4.55M`). Meanwhile, `analytics/`, `models/`, and `dashboard/` remain empty 0-byte placeholders.
4. **Unfilled statistical & risk foundations** — `docs/engineering/12_RESEARCH_PREREGISTRATION_PROTOCOL.md` still has every numerical budget (`alpha`, `MDE`, `power`, trial cap, placebo replications, holdout end) set to `null`; `4h` with 48-bar holds and BTC-beta cross-asset correlation severely limits effective sample size; `07`–`13` omit Purged K-Fold/CPCV, White's Reality Check, Hansen's SPA, and uniqueness weighting; `08` omits explicit training loss formulas; and Phase 5 risk controls (daily-loss breaker, correlated-exposure/beta caps, gross notional cap, live `exchangeInfo` constraints, tested kill switch) are not built yet.

---

## 2. Audit Scope & Evidence Legend

### 2.1 Reviewed Inputs
- **Baseline commit:** `803247334741b919ddedb011ec29e726bec4b1fa` (`main`, PR #25 merged).
- **Top-level `docs/` (12 files, read in full):** `API_KEYS.md`, `ARCHITECTURE.md`, `BACKTESTING.md`, `DATABASE.mmd`, `DESIGN.md`, `DESKTOP.md`, `FRONTEND.md`, `MEMORY.md`, `MODELING.md`, `PAPER_TRADING.md`, `ROADMAP.md`, `RUNBOOK.md`.
- **`docs/engineering/` (25 markdown files, read in full):** `01`–`13`, `P0A`–`P0D`, `P1A` (3 files), `P1B` (3 files), `P1C` (2 files).
- **`docs/engineering/evidence/` (6 markdown files read in full + JSON/TXT summaries):** all `.md` reports, `p1a_final_phase_profile.json`, `p1a_replay_benchmark.json`, `p1a_followup_benchmark.json`, `p1b_high_churn.json`, `p1b_review_high_churn.json`, `p1b_review_benchmark_matrix.json`, `p1c_r03_paired_compute.json`, `p1c_r03f_resource_matrix.json`, `phase41_review3_benchmark.json`, and `p1c_r03*_verification.txt` / `reproduction.txt`.
- **Active source code:** `main.py`, `requirements.txt`, `docker-compose.yml`, `backtest/`, `paper/`, `features/`, `portfolio/`, `risk/`, `strategy/`, `execution/`, `shared/`, `core/`, `market/`, `storage/` (+ migrations), `tools/`, `deploy/`, `web/` (including uncommitted working-tree diff summary), empty placeholder check (`analytics/`, `dashboard/`, `models/`), and `tests/` coverage inventory.
- **Not modified / not inspected:** `.env` was never read; no secrets were inspected or printed; no tests or migrations were executed; uncommitted `web/` edits were left untouched and excluded from this PR.
- **External verification (read-only browser check, 2026-12-27):** Official Binance USDⓈ-M Futures docs at `https://developers.binance.com` and `https://www.binance.com`, plus 22 user-submitted X/GitHub/platform URLs (and nested links), the `Scifi-ally/Mimir` audit (`4e30eb02`), and the 2026-12-22 DaevAI Master Handoff snapshot — see [11_EXTERNAL_REFERENCES_AND_MIMIR_BENCHMARK.md](./11_EXTERNAL_REFERENCES_AND_MIMIR_BENCHMARK.md).

### 2.2 Evidence Tags
Every claim across `docs/audit/` carries one or more evidence tags:

| Tag | Meaning |
| --- | --- |
| **`[S]`** | Directly verified in repository source code or `git` state at `8032473`. |
| **`[D]`** | Documented in `docs/`, `docs/engineering/`, or retained benchmark/verification files. |
| **`[E]`** | Verified live against official Binance documentation (`developers.binance.com` / `binance.com`) on 2026-12-27. |
| **`[H]`** | Directly measured on the local Windows workstation via read-only hardware queries on 2026-12-27. |
| **`[O]`** | Owner-reported operational state (e.g., EC2 disk/DB/RSS) with raw server artifacts still pending attachment. |

### 2.3 Severity Rubric & Target Machine Labels

| Severity | Definition |
| --- | --- |
| **`P0-Crit`** | Active production crash/OOM/data-loss risk, silent data corruption, or broken deploy/safety mechanism. |
| **`P1-High`** | Financial accounting error, material exchange-mechanics mismatch, blocking research flaw, or major reliability bug. |
| **`P2-Med`** | Parity gap, missing statistical/ML rigor, compute bottleneck, or operational blind spot. |
| **`P3-Low`** | Hygiene, documentation drift, cosmetic improvement, or deferred post-MVP enhancement. |

| Target Machine | Meaning |
| --- | --- |
| **`AWS`** | Production `t4g.small` collector host (~1.8 GiB usable RAM, ARM64) — operational/monitoring/migration only. |
| **`LOCAL-CPU`** | Local Ryzen 7 7840HS (8C/16T, 15.19 GB RAM, 643.5 GB free SSD) — code, tests, Parquet/DuckDB/Polars, GBDT, stats. |
| **`LOCAL-GPU`** | Local RTX 4060 Laptop (8,188 MiB VRAM) — optional late-stage neural/foundation/FinBERT ablations only. |
| **`DOCS`** | Documentation/protocol updates only; no runtime compute needed. |

---

## 3. Navigation Index

| File | Domain & Task Prefix | Focus |
| --- | --- | --- |
| [00_OVERVIEW_AND_INDEX.md](./00_OVERVIEW_AND_INDEX.md) | Index | Executive summary, scope, evidence tags, architecture diagram |
| [01_COMPUTE_AND_STORAGE_REALITY.md](./01_COMPUTE_AND_STORAGE_REALITY.md) | `TASK-CMP-*` | AWS & local hardware budgets, P1-A/B/C benchmarks, Parquet+DuckDB/Polars architecture, DB indexing/partitioning |
| [02_INFRA_COLLECTOR_TOOLS_AND_DEPLOY_TASKS.md](./02_INFRA_COLLECTOR_TOOLS_AND_DEPLOY_TASKS.md) | `TASK-INF-*` | Bugs in `market/`, `core/`, `storage/`, `tools/`, `deploy/`, `web/`, `tests/`, plus `M01` & `F05` plans |
| [03_BINANCE_EXCHANGE_VERIFICATION.md](./03_BINANCE_EXCHANGE_VERIFICATION.md) | `TASK-BIN-*` | Live Binance USDⓈ-M doc verification vs DaevAI code/docs (weights, fees, MMR, liquidation surplus, funding) |
| [04_BACKTESTING_ENGINE_AUDIT_AND_TASKS.md](./04_BACKTESTING_ENGINE_AUDIT_AND_TASKS.md) | `TASK-BKT-*` | `backtest/` bugs, baseline paradoxes, cost model, metrics, survivorship bias, fast screening layer |
| [05_PAPER_TRADING_AND_PARITY_TASKS.md](./05_PAPER_TRADING_AND_PARITY_TASKS.md) | `TASK-PPR-*` | `paper/`, `storage/paper_store.py`, `main.py`, `F01`/`F02`/`F03`/`F08`/`F09`/`F10`/`F11`/`F14`, BBO logging |
| [06_STATISTICAL_MODELING_AND_PREREGISTRATION.md](./06_STATISTICAL_MODELING_AND_PREREGISTRATION.md) | `TASK-STA-*` | `07`/`12`/`MODELING.md` audit, power/MDE, CPCV/SPA/RC, bootstrap trap, labeling, `doc 12` template skeleton |
| [07_ML_ARCHITECTURE_FEATURES_AND_P1C.md](./07_ML_ARCHITECTURE_FEATURES_AND_P1C.md) | `TASK-ML-*` | `P1-C` freeze decision, `features/` bugs, vectorized research features, `E00`–`E07`, GPU triage, external intel |
| [08_RISK_PORTFOLIO_AND_SAFETY_TASKS.md](./08_RISK_PORTFOLIO_AND_SAFETY_TASKS.md) | `TASK-RSK-*` | `portfolio/ledger.py` bug, `risk/engine.py`, Phase 5 portfolio limits, `exchangeInfo` filters, kill switch, security |
| [09_DOCUMENTATION_RECONCILIATION_AND_CLEANUP.md](./09_DOCUMENTATION_RECONCILIATION_AND_CLEANUP.md) | `TASK-DOC-*` | Full ledger of ~20 cross-doc contradictions, stale status tables, and canonical source-of-truth rules |
| [10_MASTER_TASK_BOARD_AND_EXECUTION_SEQUENCE.md](./10_MASTER_TASK_BOARD_AND_EXECUTION_SEQUENCE.md) | Master Board | All `TASK-*` IDs ordered into Waves 0–5 with critical path, dependencies, effort, and "Do NOT Build Yet" list |
| [11_EXTERNAL_REFERENCES_AND_MIMIR_BENCHMARK.md](./11_EXTERNAL_REFERENCES_AND_MIMIR_BENCHMARK.md) | `TASK-REF-*` | Audit of 22 external URLs (+ nested links), `Scifi-ally/Mimir` benchmark, 2026-12-22 handoff reconciliation |
| [12_SYSTEM_DESIGN_AND_ADR_LOG.md](./12_SYSTEM_DESIGN_AND_ADR_LOG.md) | System Design | Runtime/deployment/sequence/state Mermaid diagrams + `ADR-01`–`ADR-18` (why chosen vs rejected/deferred) |
| [13_ML_AND_AI_ARCHITECTURE.md](./13_ML_AND_AI_ARCHITECTURE.md) | ML & AI Arch | Pipeline, causal clock, `E00`–`E07` tree & AI safety diagrams + `ML-ADR-01`–`ML-ADR-14`, GPU matrix, loss table |

---

## 4. High-Level Workstream Dependency Graph

```mermaid
flowchart TD
    W0["Wave 0: Stability and Bugs (TASK-INF, M01, F05)"] --> W1["Wave 1: Financial and Exchange Truth (TASK-BIN, TASK-RSK-01..03, TASK-PPR-01..06)"]
    W0 --> W2["Wave 2: Compute Unlock (Freeze P1-C, Local Parquet + DuckDB/Polars)"]
    W1 --> W3["Wave 3: Preregistration and Lean Alpha (doc 12, E00-E04, CPCV/SPA)"]
    W2 --> W3
    W3 --> W4["Wave 4: Phase 5 Risk + Conditional ML (E05-E06, GPU E07)"]
    W1 --> W4
    W0 --> W5["Wave 5: Doc Reconciliation and Cleanup (TASK-DOC)"]
    W4 --> LIVE["Phase 6 Testnet / Small Live Gate (Owner Auth Required)"]
```

---

## 5. Key Relationship to Existing `docs/engineering/` Plans

This audit **does not discard** `docs/engineering/11_RECONCILED_IMPLEMENTATION_PLAN.md`, `12_RESEARCH_PREREGISTRATION_PROTOCOL.md`, or `13_PHASE_4_1_HEAD_AUDIT_AND_REMEDIATION.md`. It **augments** them by:
- Cross-referencing existing open IDs (`M01`, `F01`–`F15`, `P2-A`, `P2-C`, `P3-A`, `E00`–`E07`) rather than inventing duplicate program names.
- Adding newly discovered concrete source bugs that were **not** in `01` or `13` (e.g., `backfill_history.py:548`, `websocket.py` `group_id` collision, `CircuitBreaker` wedge, `ledger.py` partial-close liquidation cap, `persistence_service.py` inline flush blocking, `audit_gaps.py` filters, `deploy/` CRLF, `features/inputs.py` 2-due-key trap, `features/indicators.py` ADX reset, `web/src/api/hooks.ts` URL encoding).
- Reconciling assumptions against **live Binance USDⓈ-M documentation** (`[E]`) and **actual hardware capacity** (`[H]` + `[O]`).
- Providing concrete task tickets so an engineer or coding agent can pick up any single `TASK-*` item cleanly without re-reading 1+ MB of documentation.

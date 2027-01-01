# DaevAI project memory

Last updated **2026-12-30 (Asia/Kolkata)**. P0-A to P0-D and P1-A through P1-C are merged on main. The last documented server revision is owner-reported `d20e82d84e3b85446ea87f8e49685213eb8c305b`, activated on 2026-12-11 at 16:05 UTC. [Server evidence](engineering/evidence/2026-12-14_f05_server_operational_evidence.md)

This is the persistent project handoff: the purpose, development history, current
implementation, operating workflow, decisions and remaining work. It summarizes
tracked code, Git history and repository documentation; it does not reconstruct
unavailable conversations or certify the current AWS runtime. Recheck the code
and dated evidence before treating a historical statement as current.

## Current development checkpoint

**2026-12-20 P1-B merge.** PR #24 merged at `d076cceb6ab38268f739bb61ca225272976d398e` at 13:45:36 UTC.
Opt-in diagnostics use version 1 sidecars with the existing manifest v3. The test evidence, including 950
PostgreSQL-enabled passes and all four frozen differential projections at `6fbd5d6`, remains on its original
revision. [P1-B acceptance](engineering/P1B_PER_TRADE_DIAGNOSTICS_ACCEPTANCE.md#repository-merge)

**2026-12-26 P1-C / W09 merge.** PR #25 merged at `803247334741b919ddedb011ec29e726bec4b1fa`
at 16:29:13 UTC. The owner-approved 11-feature provider and historical adapter are merged and locally
verified. The final tested implementation `6e8f013` passed 1,043 standard tests with 24 PostgreSQL-only
skips and 1,067 tests on disposable PostgreSQL with zero skips. All seven resource workloads passed.
The repository merge and local checks are recorded separately from deployment. [P1-C specification](engineering/P1C_CAUSAL_FEATURE_ENGINEERING_SPECIFICATION.md) · [Merge and evidence](engineering/P1C_CAUSAL_FEATURE_ENGINEERING_ACCEPTANCE.md#repository-merge)

**P1-D / W10 specification review.** The 4h research runner, durable coverage, immutable retention
and holdout enforcement are proposed. Independent review and explicit owner approval precede
implementation. Experiment and protected-data access require separate approval under protocol 12.
[P1-D specification](engineering/P1D_WALK_FORWARD_ROBUSTNESS_SPECIFICATION.md) · [Proposed acceptance matrix](engineering/P1D_WALK_FORWARD_ROBUSTNESS_TRACEABILITY.md)

**P1-D independent-review follow-up.** Draft PR #26 recorded amendments separating
causal strategy inputs from adjudicated outcomes, and acquisition identity from retained content.
The alternate placebo count gate awaits explicit approval of the protocol 12 §5A amendment.
Whole-universe P1-E execution has an open joint-replay capacity prerequisite. [Control policy proposal](engineering/12_RESEARCH_PREREGISTRATION_PROTOCOL.md#proposed-p1-d-placebo-amendment-awaiting-owner-approval) · [W10 handoff](engineering/11_RECONCILED_IMPLEMENTATION_PLAN.md#full-universe-replay-prerequisite-for-p1-e)

**P1-D implementation checkpoint.** PR #26 merged at `36cc63f08977904231fa20e8ab5689dd532b64f9`.
The owner approved D1–D7 and the §5A count policy. Draft PR #27 tracks implementation and
synthetic/disposable-database evidence. The fixed control programme awaits separate
aggregate compute-budget approval. P1-E replay scalability is still open.
[W10 acceptance](engineering/P1D_WALK_FORWARD_ROBUSTNESS_ACCEPTANCE.md)

**PR #27 implementation review.** IR27 repaired complete run-manifest commitments,
family-specific fold authorization, source-version scope and cross-segment revision
reconciliation. The full frozen fixture now runs on private synthetic inputs, and
the engineering control pilot accounts for actual work. The full stochastic control
programme, OS isolation and independent implementation acceptance remain open.
[IR27 evidence](engineering/P1D_IR27_REMEDIATION.md)

**2026-12-30 PR #27 qualification checkpoint.** Application `f4cc8c4`
passed 1,195 standard and 1,221 disposable SCRAM PostgreSQL tests.
The actual restricted local worker completed a synthetic frozen release
through an ordinary database role. Independent tests confirmed
realized-sample power, coverage and runtime evidence admission, and a
durable funding-ledger error. The official host, protected deployment,
integrated acceptance and F07/F12 sign-offs remain open. [Exact candidate evidence](engineering/evidence/p1d_readiness_candidate.md)

**Local final mandate.** PR #27 remains in draft under the no-push gate.
The local branch carries focused report, coverage, canonical ordering and
provenance corrections. Native qualification, independent final acceptance
and official results remain open. [Local evidence](engineering/evidence/p1d_nopush_acceptance_9c5cf53.md)

**2026-12-31 PR #27 follow-up.**
Six registered synthetic fit/calibration units, joined cohort and funding verification,
and scoped report/workspace recovery ran locally. The Ubuntu VM guide prepares
a synthetic preflight. No host is qualified. Official execution is at 0 of 5,400,
and F07/F12 and real prospective/economic qualification remain open.
[Evidence](engineering/evidence/p1d_mandatory_acceptance_38bb119.md)

**2026-12-30 PR #27 closure checkpoint.** At application `376819d` the
restricted SCRAM CLI can attest owner enrollment and admit one synthetic
worker. Report promotion is atomic, and interrupted reports can be retired
without replay or refund. Unsupported fold evidence is retained and the
prior development source class is enforced. Exact native hard admission,
integrated acceptance, official screening and F07/F12 sign-offs remain open.
[Closure evidence](engineering/evidence/p1d_closure_376819d.md)

**PR #27 final engineering follow-up.** Local source accounting now distinguishes
received, validated, rejected, duplicate and written records. Unauthorized returns
consume the frozen grant and block release. Aggregate decoded-input work is
bounded before duplicate elimination. The nine stochastic mechanisms use metered
synthetic replay, fit and inference and a durable terminal ledger. The official
5,400-replication programme requires separate approval. The restricted-process
and database-login probes cover disposable local resources. Independent
acceptance and deployment-bound isolation remain open.
[Final remediation](engineering/P1D_IR27_FINAL_REMEDIATION.md)

**PR #27 statistical follow-up.** IR27-08 replaces the invariant periodic
score with a causal slope fit on permuted whole label blocks. IR27-09
uses a separate availability seed and preserves the active opportunity law.
Two bounded v2 pilots reproduced all nine artifacts. Official admission
requires a qualified supervisor and separate compute approval. No official
seed schedule has been opened. [Current budget proposal](engineering/P1D_CONTROL_COMPUTE_PROPOSAL.md)

**2026-12-28 PR #27 walk-forward integrity follow-up.** The v3 synthetic
generator uses one immutable dataset per replication, with typed
semantic validation before durable publication. The registry blocks
official reservations before opening seeds. Two bounded pilots matched
all nine canonical artifacts. Exact host quotas and the 14,400-second
budget remain open. The W10 matrix is 15 passed, 31 partial, two blocked
and one downstream. F07 and F12 remain open.
[Review evidence](engineering/P1D_IR27_FINAL_REMEDIATION.md)

**2026-12-29 PR #27 implementation checkpoint.** Bounded synthetic
pilots use one durable engineering enrollment. The exact official
admission transaction was tested in isolation without opening a seed.
Research power now reads a pinned prior development report. The
coordinator separates hard errors from unsupported evidence and
retains binding block sensitivity. PostgreSQL relation identity and
funding/generation coverage were strengthened. Engineering acceptance,
the selected host's hard limits, explicit compute approval and official
statistical qualification remain open. [Current evidence](engineering/P1D_IR27_FINAL_REMEDIATION.md)

**2026-12-29 PR #27 inference follow-up.** Application `5e5cdea`
retains the approved draw schedule, exact index commitments and inference
results. The median cold engineering pilot fell from 19.546 to 15.359 s.
Hard host limits, official calibration, startup recovery, F07, F12 and
independent acceptance remain open. [Inference evidence](engineering/evidence/p1d_inference_optimization.md) ·
[Operational dependencies](engineering/evidence/p1d_operational_dependency_assessment.md)

**PR #27 recovery and qualification follow-up.** The candidate replaces
stranded acquisition reservations with scoped development recovery and
separately charged incomplete staging. Historical qualification now
reconciles actual audited coverage across arms. The fixed-path funding-price
sensitivity accepts a preregistered source pin and retains each cost-arm
accounting witness. Exact host enforcement, positive
official admission and restricted release remain open.
[Readiness evidence](engineering/evidence/p1d_readiness_candidate.md)

**2026-12-18 P1-A closeout.** PR #22 merged on 2026-12-17 at 13:17 UTC as `7ff76f0b06ee9a71fb6ca880b85ca29a7ff90550`. P1-A and the tested F04 remediation are merged and locally verified. The owner reports 882 tests passed, zero skipped, Ruff clean and MyPy clean across 138 source files on the merge revision. The mark replay workflow uses independently reviewed dataset and scope pins on an authorized research database. [P1-A acceptance](engineering/P1A_MARK_PRICE_LIQUIDATION_ACCEPTANCE.md) · [Runbook](RUNBOOK.md#p1-a-historical-replay-on-a-research-database)

F06 full funding and venue qualification, F07 historical coverage, F12 immutable snapshots, F03 full account isolation, M01 collector memory, F05 production restore, rollback and ARM qualification, ASTSUSDT venue coverage, prospective holdout and economic qualification, and F10 / P3-A paper and backtest parity remain open. The other unresolved findings remain with their assigned packages. [Finding register](engineering/13_PHASE_4_1_HEAD_AUDIT_AND_REMEDIATION.md#3-finding-register)

**2026-12-13 checkpoint (evidence classes labelled; updated with PR #20).** Three revisions are kept apart:
the audited revision `d3745d2` (main after PR #18), the reported deployed revision `d20e82d` (Python code is
identical between the two), and the latest repository revision at the time of writing, `3e9332d` (main after the
docs-only PR #19, which adds engineering doc 13). Operational claims below are not independently established
until the raw artifacts are attached; the evidence records are
[Q01](engineering/evidence/2026-12-14_q01_exact_head_d3745d2.md),
[F05](engineering/evidence/2026-12-14_f05_server_operational_evidence.md),
[F06](engineering/evidence/2026-12-14_f06_funding_pipeline_qualification.md) and
[memory M01](engineering/evidence/2026-12-14_collector_memory_investigation.md).

1. **Repository-confirmed implementation.** P0-A to P0-D are merged on main. The paper exchange fails closed on
   ledger-save failure, closes log `paper_exchange.position_closed` with the trigger mark (PR #17), and the release
   stamp and manifest schema 2 exist (P0-D). `PostgresStateStore` rejects empty or over-32-character keys instead of
   truncating them (PR #20). A key separates network and timeframe only; it is not account isolation (P2-A, F03).
2. **Reported local test results** (author's scratch environment, Python 3.13.18, PostgreSQL 16.15; scope is
   source and tests only). On `d3745d2`: 745 collected; standard run 725 passed / 20 skipped; `DAEVAI_RUN_DB_TESTS=1`
   run 745 passed / 0 skipped; Ruff and MyPy clean. PR #20's branch adds one test (746 collected); its reported
   PostgreSQL-enabled run was 746 passed. Older results (723, 744) are historical and not re-stated for these revisions.
3. **Owner-reported operational observations** (command output pasted into the working session; raw artifacts and
   checksums not attached): the server runs `d20e82d` since 2026-12-11 16:05 UTC; service active, 0 restarts, health OK,
   0 error-level log lines after the restart; the ledger was restored on boot; funding settlements for BTCUSDT, ETHUSDT
   and SOLUSDT backfilled (1,095 rows each, 0 issues); their 1h candles re-verified (9,434 `COMPLETE` bars each, a few
   old partial bars corrected, originals saved in a server backup CSV); a strict-funding 3-symbol 1-year replay ran with
   exact-settlement charges and a stamped manifest (a bounded pipeline check, not full-universe research qualification
   and not a strategy or profitability claim); collector memory grew about 13 MB/h (about 100 MB after restart, 682 MB
   after about 45.5 h), recorded by a 10-minute cron CSV.
4. **Missing operational evidence.** Raw command outputs, archive and artifact checksums, request budgets, the memory
   CSV, backup readability, restore rehearsal, representative migration rehearsal, rollback qualification, ARM/Linux
   resource trace, a live `paper_exchange.position_closed` line (no paper exit since the restart), a multi-day paper
   evaluation, frontend build/qualification.
5. **Remaining work.** Collector memory investigation M01, disk recheck about 2026-12-23, full-universe funding and
   historical coverage, and the P2-A items (cross-store exit atomicity, durable funding idempotency, paged signal
   resolution, invalid-intent persistence, pending-order restart durability, account isolation).

Recorded **2026-12-09 (Asia/Calcutta)**.

**Merged P0-C:** Settled funding history and the correctness follow-up
(C-R01 to C-R09) are on main through PRs #10 and #11. The implementation adds
`funding_settlements` (key: symbol, settlement time, source) and the small `funding_settlement_issues` table
for conflicting or `Special` evidence, a bounded, validated, resumable backfill with its own no-retry client,
and a backtest that charges side x rate x quantity x settlement mark price with per-charge provenance
(exact, snapshot-derived, assumed). `--funding-mode strict` excludes symbols whose exact-settlement coverage
is unsupported and reports only the symbols actually replayed; all-excluded returns an explicit
insufficient-data result. See the [P0-C report](engineering/P0C_FUNDING_SETTLEMENTS.md).

**P0-C follow-up (2026-12-06):** `funding_settlement_issues` now ships as its own additive revision
`d7e2b4f9a601` after the merged `c5d9a3e7f128`, which is unchanged. An isolated longer valid interval between
shorter ones (0 h, 1 h, 3 h, 4 h) is classified ambiguous, and a conflicting duplicate inside one API page is
persisted as an issue (neither observation stored) so strict research excludes the interval.
The [P0-C report](engineering/P0C_FUNDING_SETTLEMENTS.md) records the earlier
PostgreSQL 16 upgrade and downgrade checks, 716 passing tests with one skip
for missing `psutil`, and scoped Ruff, MyPy and whitespace checks. Venue-history
qualification and the corrected funding baseline rerun remain open.

**Main verification (2026-12-06):** On `af29b8d`, the full Alembic chain
reached `d7e2b4f9a601` on a fresh, disposable PostgreSQL 18.6 database with
UTF-8 encoding. With `DAEVAI_RUN_DB_TESTS=1`, the full suite
(`python -m pytest tests -q --tb=short`) passed **721 tests in 55.40 s**
with no failures or skips. `python tools/check_database.py` passed all
eight checks, including all 15 tables, current candle and trade partition
coverage, and the write/read round trip, which rolled back its writes.
These results apply to the local database.

**Initial P0-D verification (2026-12-09):** Explicit collection confirmed the reported
721-test baseline at `f7d6ee8`. Default discovery collected 723 tests entirely
under `tests/`, with archived tests present under `reports/`. The full run on
disposable PostgreSQL 18.6 at `d7e2b4f9a601` passed **723 tests in 39.53 s** with
zero failures or skips. Scoped Ruff, MyPy, Bash syntax and `git diff --check`
passed. Local checks exercised release packaging, checksum and `VERSION` fallback,
and verified that candle corrections change the backtest input hash.

P0-D adds commit-stamped release archives with SHA-256 checksums and backtest
manifests. The installed `daevai-status` name is retained. Configuration docs
identify the effective `PAPER_*` values and the reserved Phase 5 `MAX_*` values.
Frontend docs describe the existing Tauri shell and the planned local API option.

**P0-D final acceptance corrections:** PR #12 is canonical on
`codex/phase-4-1-p0-d`. From the reviewed `42d5ab4` baseline, default collection
rose from 723 to 744 tests. The full disposable PostgreSQL 18.6 suite at
`d7e2b4f9a601` passed **744 tests in 40.63 s**, with zero failures or skips. Scoped Ruff,
MyPy, Bash syntax and `git diff --check` passed. Manifest schema 2 records
version provenance, effective configuration and research scope, explicit
outcomes and artifact hashes. Every report attempt uses a fresh output path and
publishes its manifest last. The [P0-D verification report](engineering/P0D_PROVENANCE_AND_REPRODUCIBILITY.md)
records the coverage and reproducibility limits. Production package
installation, rollback and host resource qualification remain open.

**Last production status reported by the owner during P0-A:**

- Market service is healthy.
- Paper trading remains unhealthy.
- Exact paper health degradation reasons require further verification.

**Verified P0-A handoff:** The stabilization and V3 recovery follow-up are
merged to main through PRs #5 and #6. See the [stabilization report](engineering/P0A_OPERATIONAL_STABILIZATION.md).

- Periodic health logs include bounded per-service diagnostics. Paper entry
  eligibility follows the active exchange universe and `PAPER_SYMBOLS`.
  Existing positions retain independent protection.
- Degraded paper strategies can reload verified contiguous history. Committed
  minute recovery does not grant entry readiness while the strategy timeframe
  is incomplete or still warming up.
- R14 periodically verifies bounded startup deficiencies against committed
  PostgreSQL coverage, including external repairs. Priority health reflects
  current eligibility and historical recovery evidence is preserved.
- R17 automatically continues partial runtime repair after cooldown and
  exposes gaps that exhaust the retry limit.
- The final V3 PostgreSQL-enabled suite passed **595 tests**. Scoped Ruff, MyPy
  and `git diff --check` passed.

**Merged historical recovery:** PR #8 keeps full known gap bounds and splits older
gaps at the fixed 48-hour horizon immediately before the startup recovery
window. Known historical ranges have separate diagnostics and do not drive
operational health. The bounded recheck subtracts committed COMPLETE coverage
from both interval sets as repairs arrive. Unknown boundaries remain unresolved.
The intervals and cursors are process-local. PR #8 passed **640 tests** with
disposable PostgreSQL enabled. PR #9 merged at `51b4f17` and makes rechecks
serve operational and paper-eligible symbols first. It reserves up to four
of 20 reads per cycle for history and keeps separate cursors. The full PR #9
suite passed **642 tests** with disposable PostgreSQL enabled. Scoped Ruff,
MyPy, and `git diff --check` passed. See the [stabilization report](engineering/P0A_OPERATIONAL_STABILIZATION.md#recheck-scheduling-historical-vs-operational).

**P0-B contract:** PR #7 merged financial safety at `bb7b535`. New strategy
entries require a valid direction, stop, target
and expiry. A failed ledger save cancels unfilled exposure and leaves protective
execution available. Entries reopen after the current ledger revision commits.
Structurally invalid new intents are excluded from candle scoring. Legacy
position protection and historical outcomes are preserved.
The final B-R05 PostgreSQL-enabled suite passed **637 tests**. Scoped Ruff,
MyPy and `git diff --check` passed.

**Next work package after P0-D acceptance:** P1 research engine work in the
[reconciled implementation plan](engineering/11_RECONCILED_IMPLEMENTATION_PLAN.md).

**Development boundaries:**

- Local development and testing before deployment.
- AWS operations remain under the owner's direct control.
- Preserve existing historical data, paper balances and open positions.
- No live trading, paid model inference or paid data dependencies.
- No unnecessary architectural expansion.
- Research model promotion requires independent validation and owner approval.

This section records current direction and reported observations, not production
qualification or authorization to deploy. The implementation descriptions below
refer to the last verified baseline, not unverified work in progress.

## 1. Purpose and boundaries

DaevAI is a quantitative trading research platform for Binance USDT-M Futures.
The intended progression is market collection, historical storage, reproducible
backtesting, paper trading, independent risk and execution, then validated models.
There is **no demonstrated net trading edge** in the recorded research evidence.
EMA is a control strategy, not a proven profitable strategy.

- Keep infrastructure and evidence correct before promoting intelligence.
- Services communicate through the event bus; `main.py` composes their lifecycle.
- Models are advisory and must never have exchange credentials or order authority.
- Preserve reproducible decisions, including rejected candidates and costs.
- Use free/open data and free/local research tools. Paid data/models and training
  on the existing collector host are outside the approved research direction.
- Missing or unknown data must remain explicit; do not turn it into a measured zero.
- A code merge, a local test pass and a production deployment are separate facts.

## 2. Reading order and resolving stale documentation

1. Read this file for orientation, then inspect current code for implementation facts.
2. Use [the reconciled implementation plan](engineering/11_RECONCILED_IMPLEMENTATION_PLAN.md)
   for the active backlog, dependencies and reconciliation of earlier proposals.
3. Use [the research pre-registration protocol](engineering/12_RESEARCH_PREREGISTRATION_PROTOCOL.md)
   for experiment priority, registration, validation and stopping requirements.
4. Use [the runbook](RUNBOOK.md) for operational procedures and deployment gates,
   [the roadmap](ROADMAP.md) for phase history, and [modeling](MODELING.md) for research context.
5. Consult [architecture](ARCHITECTURE.md), [design](DESIGN.md),
   [backtesting](BACKTESTING.md), [paper trading](PAPER_TRADING.md),
   [frontend](FRONTEND.md), [desktop](DESKTOP.md) and [API keys](API_KEYS.md)
   for the relevant subsystem.

Engineering documents 01-10 contain useful designs and historical findings, but
their catalogues are not commitments to build every component. The reconciled
plan and pre-registration protocol narrow that scope. Some README/roadmap text
predates implemented changes: the application entry point is `python main.py`,
and the dashboard UI exists even though its backend API does not.

## 3. Development history, from the beginning to the current baseline

Dates and commits below come from local Git history; deployment claims require
separate runtime evidence.

| Period | Milestone | Representative commits |
| --- | --- | --- |
| July 12-13, 2026 | Initial repository, event bus, configuration, lifecycle, domain models, database foundations and Windows shutdown support | `a8690a5`, `ae60ee0`, `9d0684e` |
| July 14-August 11 | Market scanner, multi-timeframe candle aggregation, REST/WebSocket tests, monitoring, reconnect/staleness handling, rate-limit and circuit-breaker fixes | `682c3b1`, `9fe516f`, `14c1a33`, `49faab6` |
| October 21-28 | Historical store, mark prices, database checks, symbol reference data, collection-run logs, daily trade partitions/retention, resumable backfill, liquidation collection and gap records | `119fa25`, `f0ee46d`, `fc14a79`, `bc8b3c7`, `5870380` |
| November 2-12 | Modeling direction, deployment tooling, taker-buy candle fields, gap audit and transient storage retry improvements | `2f2b583`, `95321b4`, `0a86dc4`, `2f045d7` |
| November 14-17 | Deterministic backtester and EMA baseline, universe filtering, warm-up, paper exchange, risk sizing, signal audit, offline resolution and restart recovery | `e2dc76b`, `92eaaa7`, `ad962ab`, `1c633f1` |
| November 17-24 | Frontend specification and React starter, terminal UI, Tauri desktop foundation, position-cap corrections, corrected baselines and engineering reviews | `d8c1dc9`, `d4a2dd1`, `d522802`, `46b1cd6` |
| November 26-27 | Phase 4.1 P0-A candle quality, continuity and recovery hardening; review fixes; migration/rollback compatibility; research protocol | `9a80a39`, `47294c0`, `123bdc3`, `c00c485`, `6ba1367`, `6418e00`, `8f78d01` |
| November 28-29 | Recovery priority handling, expanded tests, and runtime kline reconnect reconciliation | `8d48f7d`, `9b8b92d` |
| December 1 | P0-A operational stabilization and final-review corrections on PR #5 | `95f962a`, `f0e9af2` |
| December 1–2 | V3 recovery integration and P0-B intent validation, ledger safety and research audit corrections | `2cf0053`, `b5cb088`, `479feb1` and the P0-B review branch |
| December 2 | P0-B merged through PR #7, followed by local historical recovery integration and verification | `bb7b535` and the historical recovery review branch |
| December 2–3 | Historical recovery and scheduling merged through PRs #8 and #9. P0-C settled funding history pushed for review, then revised after correctness review (C-R01 to C-R09) | `c2f9796`, `51b4f17`, `4517fa9` |
| December 6 | P0-C settled funding history and final follow-up merged through PRs #10 and #11 | `ad33159`, `af29b8d` |

## 4. What is implemented now

| Area | Current implementation and limits |
| --- | --- |
| `core/`, `shared/`, `main.py` | Async event bus, settings, logging, scheduler, lifecycle and application composition. Python 3.13+ is the documented target. |
| `market/` | Binance REST/WebSocket ingestion, symbol registry, candle aggregation, mark/funding/open-interest data, liquidations, health and recovery. |
| `storage/` | Async SQLAlchemy/PostgreSQL persistence, repositories, partitioning, migrations, run provenance and paper state. |
| `strategy/`, `backtest/` | Strategy interface and EMA control; deterministic multi-symbol replay, costs, metrics and universe filtering. Mark-price liquidation and settled-funding completeness remain backlog items. |
| `risk/`, `portfolio/`, `execution/`, `paper/` | Risk/position accounting and execution interfaces supporting the simulated exchange, paper service, ledger and restart recovery. Full Phase 5 risk and real exchange order execution are not complete. |
| `tools/` | Database/connectivity checks, monitoring, historical repair, gap audit, backtest runner, signal resolver and Phase 4.1 benchmark. |
| `features/`, `analytics/`, `models/`, `dashboard/` | Source packages contain only `__init__.py` at this baseline; planned services are not implemented. Existing metrics and audit functionality live elsewhere. |
| `web/` | React/TypeScript/Vite UI with sample data, shared components and planned pages. It is not connected to an implemented dashboard API. |
| `web/src-tauri/` | Optional Tauri 2 Windows shell, tray, notification bridge and installer configuration. No bundled Python service manager or active trading-event notification feed. |

The application defaults to paper trading disabled. Current settings define `1h`
paper candles, the `usdt-perp-crypto` universe, 1% risk per trade, 3x leverage and
10 positions; these are configuration defaults, not verified deployed values or
recommendations. The universe rule selects PERPETUAL/USDT/COIN instruments, not
every collected instrument. Historical universe counts are not fixed constants.

## 5. Correctness lessons and recovery contracts

- **Position capacity:** previous backtests inflated performance by recycling
  same-bar capacity incorrectly. Paper pending entries also consume capacity.
  Preserve the regression coverage in `tests/test_position_cap.py`.
- **Candle quality:** distinguish `UNKNOWN`, `INCOMPLETE` and `COMPLETE`.
  Deduplicate minute constituents; preserve authoritative provenance and avoid
  downgrading complete stored data. Historical rows do not become complete just
  because a migration has run.
- **Continuity and entry:** bad-quality bars break strategy continuity. New paper
  entries need both per-symbol live readiness after startup handoff and contiguous
  complete strategy history. The documented EMA minimum is 27 bars; the repair
  profile targets 120. Recovered candles can warm state, but cannot create stale
  retroactive entries.
- **Existing positions:** retain protection across recovery and restarts. Persist
  held-bar accounting independently; expiry waits for fresh eligible mark data
  and usable symbol metadata rather than fabricating a historical fill.
- **Priority recovery:** held positions and eligible paper symbols get startup
  recovery priority, with a reserve for the post-socket handoff. Periodic
  committed-coverage checks reconcile current bounded deficiencies without
  rewriting the startup report. Current entry eligibility determines the
  operational priority health scope.
- **Runtime reconnects:** the worker batches unresolved `kline_1m` gaps after
  handoff, scopes them to known WebSocket group members, and checks committed
  COMPLETE minute coverage before reporting `RECOVERED`. A finalized aggregate
  can be repaired in storage when every constituent is verified. Separate
  strategy warmup still governs entries. Partial repair resumes after a
  60-second cooldown for up to four passes total. Checkpoints are process-local,
  terminal gaps appear in health diagnostics, and shutdown cancels pending work.
- **Irrecoverable streams:** historical REST candles do not reconstruct missed raw
  trades, liquidation snapshots, mark ticks or open-interest observations.
- **Migration safety:** P0-A head is `f4a1c9d2e730`. The guarded downgrade refuses
  conflicting gap rows rather than deleting evidence. Application rollback against
  this schema needs the compatibility procedure in the runbook; schema reversal
  is not a substitute for a qualified rollback release.

## 6. Evidence to preserve

Corrected November 24 backtests recorded in [BACKTESTING.md](BACKTESTING.md):

| Historical sample | Recorded return |
| --- | --- |
| 15 majors, 4h, with costs | -30.9% |
| 15 majors, 1h, with costs | -96.9% |
| 15 majors, 4h, zero costs | -1.4% |
| 519-symbol COIN universe, 4h | -0.9% |

The earlier +506% result was invalidated by position-cap defects. Do not cite it
as an edge. The corrected results still have documented replay/funding limitations.

The [stabilization report](engineering/P0A_OPERATIONAL_STABILIZATION.md) records
**590 passing tests** for `f0e9af2` on disposable PostgreSQL 18.6 at migration
`f4a1c9d2e730`. Earlier counts belong to their recorded revisions and environments.
Production qualification remains separate.

The documented post-cap-fix paper evidence epoch starts at
`1795453200000` (2026-11-23 17:00 UTC). Later paper-affecting deployments require
their own activation/evaluation records; do not assume this is still the active
server epoch. Preserve carried positions and distinguish pre-epoch outcomes.

## 7. Setup, validation and operating workflow

Use [RUNBOOK.md](RUNBOOK.md) for the full procedure. These are reference commands,
not a record that setup, migrations or services were executed for this file.

For a fresh Windows checkout with Python and PostgreSQL installed:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Copy the template only when `.env` does not already exist. Configure it locally;
never commit credentials or paste their values into this file. Native PostgreSQL
normally uses port 5432; the optional Docker mapping defaults to 5433. Match the
actual configuration, and avoid running both on the same host port.

For a prepared development database:

```powershell
python -m alembic upgrade head
python tools/check_database.py
python -m pytest tests/ -v
```

PostgreSQL integration tests are opt-in with `DAEVAI_RUN_DB_TESTS=1`; point them at
an appropriately prepared isolated test database. Migration head alone does not
prove current-day trade or current-month candle partition coverage. Use scoped
Ruff/MyPy checks from the runbook for affected Python code; broad lint/type debt
is documented and must not be confused with new regressions.

Connectivity and service entry points, when an operational run is intended:

```powershell
python tools/smoke_test_binance.py
python main.py
```

Read tool options before repair or research work:
`python tools/backfill_history.py --help`, `python tools/audit_gaps.py --help`,
`python tools/run_backtest.py --help` and `python tools/resolve_signals.py --help`.
Specify the intended universe explicitly for backtests; its CLI defaults to `all`,
unlike the paper configuration. Keep collection and offline research workloads separate.

For the web starter, run `npm install` in `web/`, then `npm run dev`.
Checks are `npm run typecheck`, `npm test` and `npm run build`.
The default `VITE_MOCK=true` displays sample data. Setting it false does not create
the missing API. Desktop development/build uses `npm run desktop:dev` and
`npm run desktop:build` after installing the prerequisites in [DESKTOP.md](DESKTOP.md).

## 8. Remaining work, in the reconciled plan's order

1. **P0-A: release qualification.** Stabilization and historical recovery
   are merged through PRs #5, #6, #8, and #9. WebSocket disconnect diagnostics
   and the owner-reported paper health reason still need production evidence.
   Release qualification requires verified production backup and
   isolated restore, complete rollback startup/protection qualification,
   representative ARM/Linux capacity evidence and current release checks.
   Recorded local passes do not close host-specific gates; AWS operations remain
   under the owner's direct control. This update does not qualify production.
2. **P0-B: merged in PR #7.** The mandatory protection contract and local
   ledger failure handling are verified. Full ledger/outcome atomicity remains P2-A.
3. **P0-C: merged in PRs #10 and #11.** Venue-history qualification and the
   corrected funding baseline rerun remain open.
4. **P0-D: locally verified for review.** Release and run provenance and the audit
   supplement are implemented. Host-side verification remains part of release qualification.
5. **P1:** corrected mark-price liquidation, per-trade diagnostics, causal features,
   chronological walk-forward/robustness tooling and registered candidate research.
6. **P2/P3:** financial durability, offline funding reconciliation, account/run
   isolation, stronger risk controls and execution realism/parity. Isolation is
   required before forward-testing a challenger beside the existing EMA account.
7. **P4/P5:** evidence-gated model research and the read-only dashboard API. Dashboard
   work can proceed when convenient; model complexity is conditional on evidence.

This records a backlog, not approval to execute every item. Consult the active
task and the detailed plan's acceptance criteria before changing scope.

## 9. Research decisions that must survive future sessions

- Start offline research at 4h; preserve the existing 1h EMA paper control.
- E00 reproduces controls; E01 tests causal single features; E02 tests transparent
  rules; E03 logistic classification and E04 ridge regression are initial simple
  ML research. Deterministic profitability is not a prerequisite for offline ML.
- E05 boosting and E06 allocation/capital-time ranking need specific incremental
  hypotheses and credible simpler development evidence. Advanced E07 models,
  foundation forecasts, external intelligence and RL are optional, not scheduled
  merely because they appear in a catalogue or social-media claim.
- Register datasets, features, costs, hypotheses, trial budgets, folds, inference,
  power, placebo controls and stopping rules before research runs. The protocol
  template is unfilled; no numerical experiment budget or candidate is approved
  by its presence in the repository.
- The inspected November 2025-November 2026 history is development data. December
  2026 onward is only prospective evidence where observations remain unseen until
  after candidate/protocol freeze and satisfy quality/funding requirements.
- Enforce holdout access in the research loader, use chronological validation with
  appropriate purge/embargo, and preserve all trials and negative results.
- Evaluate matched net portfolio economics under costs and risk constraints.
  Faster turnover or a higher prediction score alone does not establish an edge.
- Conclude PASS, FAIL or INSUFFICIENT under the registered rule. Do not tune on
  exposed holdouts or automatically promote candidates to paper/live execution.
- Keep research off the documented small collector/PostgreSQL AWS host; historical
  resource measurements do not establish current capacity.

## 10. Maintaining this memory

Update the review date and source baseline when behavior or decisions change.
Record tests with their revision, environment and whether observed or reported.
Record deployment timestamps separately from commits. Replace superseded current
claims while retaining useful history and source links. Keep credentials, private
configuration values, database dumps and generated runtime logs out of this file.

This file was created at the owner's request for an end-to-end project memory,
with the requested delivery directly to `main`. That instruction applies to this
change; future delivery should follow the then-current task instructions.

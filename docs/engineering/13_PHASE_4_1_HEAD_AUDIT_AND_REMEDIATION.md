# 13 — Phase 4.1 HEAD audit and remediation specification

**Audit date:** 2026-12-13 (Asia/Kolkata)  
**Repository:** CodeByD3v/DaevAI  
**Audited branch:** main  
**Immutable audited revision:** [d3745d213dcad788c1bea340b1862cf635a07861](https://github.com/CodeByD3v/DaevAI/tree/d3745d213dcad788c1bea340b1862cf635a07861) (merge PR #18, 2026-12-11)  
**Original Phase 4 baseline:** [ad962ab](https://github.com/CodeByD3v/DaevAI/commit/ad962ab23c88d6ac23619cb2fa47938512050884)  
**Comparison:** [ad962ab...d3745d2](https://github.com/CodeByD3v/DaevAI/compare/ad962ab...d3745d2), 68 commits ahead, zero behind.  
**Status:** OPEN — remediation specification, not implementation or production authorization.

## 1. Purpose and evidence rules

This is the actionable follow-up to the Phase 4 and Phase 4.1 review. It records what must be corrected, what is already implemented and must be preserved, how to reproduce or verify each issue, and the observable outcome required to close it. It supplements, not replaces, [11_RECONCILED_IMPLEMENTATION_PLAN.md](11_RECONCILED_IMPLEMENTATION_PLAN.md), [12_RESEARCH_PREREGISTRATION_PROTOCOL.md](12_RESEARCH_PREREGISTRATION_PROTOCOL.md), and the P0 acceptance reports. F01–F15 below are local audit labels, not new DAI tickets or roadmap phases. Keep existing DAI/work-package mappings canonical.

Evidence classification:
- **S (source-confirmed):** behaviour or limitation visible in retrieved source at the immutable revision. This does not establish a reproduced runtime failure.
- **D (documented):** explicit limitation or test result in a repository report or supplied review. A historical report is not fresh execution evidence.
- **I (inferred):** plausible failure scenario derived from source; reproduce before changing code.
- **O (operational):** requires database, exchange, host or deployment evidence not available in the source review.
- **P (planned):** intentionally deferred scope or prerequisite; not automatically a P0 regression.

Inputs: original owner-supplied `phase4-review.md` (Nov 15–16 baseline; lines 1–359) and `phase4-differences-and-pending.md` (Dec 11 HEAD; lines 1–148); GitHub compare metadata; targeted implementation, migration, regression-test and documentation reads. These two supplied review files are external to this repository audit; their claims are secondary evidence unless corroborated below. Source links are pinned to the audited commit. No full local checkout, pytest execution, database migration, frontend build, Binance API exercise, or AWS access was performed by the author of this specification. No test failure is represented as reproduced here. A later implementer must recheck main and rebase evidence before changes.

Severity below is proposed engineering triage, not an owner-approved change to the existing plan. High = blocks applicable financial/research/operational gate; Medium = correctness or observability limitation requiring explicit handling; Low = bounded maintenance/deferred architecture. A High research gate does not imply production outage or require implementing all future packages before offline research.

## 2. Baseline: what must not regress

| Package | Accepted implementation scope | Remaining qualification |
|---|---|---|
| P0-A | Candle quality/provenance, precedence, bounded recovery, live entry readiness, continuity and position accounting | Host/DB rollout, resource and rollback evidence, live recovery |
| P0-B | Shared validation, serialized revisioned ledger persistence, entry cancellation, protective exits, automatic retry | Transactional cross-store durability remains P2-A |
| P0-C | Settled funding ingestion, evidence issues, exact-rate replay, strict/compat coverage | Real venue-history qualification and corrected baseline; paper funding replay remains P2-A |
| P0-D | Release provenance, manifests and fingerprints, staged publication, tests | Verified host installation, runtime provenance, retained consistent research inputs |

Canonical reports: [P0-A](P0A_OPERATIONAL_STABILIZATION.md), [P0-B](P0B_FINANCIAL_SAFETY.md), [P0-C](P0C_FUNDING_SETTLEMENTS.md), [P0-D](P0D_PROVENANCE_AND_REPRODUCIBILITY.md).

Preserve these invariants:
1. COMPLETE candles are never downgraded; REST repair obeys source precedence. Legacy data remains UNKNOWN until verified. Missing data never becomes fabricated data.
2. Existing-position protection stays active while entries are blocked by startup, bad data, stale intent, missing metadata or persistence failure. Recovered bars must not generate retroactive entries.
3. Recovery is bounded: shared startup weight 1,000 (250 handoff reserve); runtime pages <=4h, six pages/pass, four passes, 60s continuation cooldown, 150s debounce capped at 300s; proof is committed COMPLETE minute coverage, not API success. Aggregate completeness is independent. Preserve operational/historical distinction and existing bounded workload unless measured evidence justifies a change.
4. New strategy entries require finite positive prices, valid direction, correct-side stop and target, and integer expiry 1..2147483647. Legacy restored positions keep their original optional-field semantics. Do not change the contract without owner approval.
5. Failed ledger writes block/cancel non-reduce-only exposure; protection and reduce-only exits continue; successful stale writes do not clear the gate. Retry 15–120s with 10s retry timeout. Preserve B-R01–B-R05 tests.
6. Strict funding rejects unsupported exact-rate evidence and excludes unsupported symbols consistently across replay and reporting. Missing settlement mark can still be an explicitly estimated price; never describe that as exact cash accounting.
7. Releases are commit-stamped; manifest schema 2 records input/config/scope/universe fingerprints; final manifest is published last. A dirty checkout or missing Git evidence cannot masquerade as a clean release.
8. Preserve legacy rows, balances, positions, signals, outcomes and funding history. No balance reset, destructive cleanup, retrospective reclassification by reason-string guesswork, or silent migration downgrade. No production writes or live execution under this document.

### 2.1 Test evidence baseline

> **Update 2026-12-14 / 2026-12-17 (verification ledger; the table rows below are kept as originally written and each result applies only to its own revision and environment).**
>
> | Result | Revision and scope | Status |
> |---|---|---|
> | 723 passed | P0-D initial verification, disposable PostgreSQL 18.6 | historical |
> | 744 passed, 0 skipped | earlier P0-D final acceptance, PostgreSQL 18.6 | historical; not evidence for later revisions |
> | 725 passed, 20 skipped (745 collected) | audited revision `d3745d2`, standard run; reproduced in the 2026-12-13 scratch run (Python 3.13.18, PostgreSQL 16.15) | current for `d3745d2` |
> | 745 passed, 0 skipped | `d3745d2`, `DAEVAI_RUN_DB_TESTS=1`, same scratch environment; Ruff, MyPy (127 files) and `git diff --check` clean | current for `d3745d2` |
> | 746 passed, 0 skipped (standard run 725 passed / 21 skipped) | PR #20 branch commit `d3bc4f3` (the tested code was then merged as cd9be51), scratch environment | current for that revision; the added test is the state-key guard |
> | 882 passed, 0 skipped, Ruff clean, MyPy clean across 138 source files | PR #22 merge `7ff76f0b06ee9a71fb6ca880b85ca29a7ff90550`, owner-reported post-merge local verification | applies to the merge revision |
>
> The statements "Fresh exact-HEAD PG-enabled run: NOT EXECUTED" and "745 is collected/reported total, not passing" (here, in doc 10 and in doc 11) were true on 2026-12-13 and are **superseded** by the 745-passed row for `d3745d2` only. They are kept as history, and nothing here extends the results to any newer revision. Scope of every row above is source and tests in a disposable database: not production, not ARM, no frontend build. One first attempt failed only because the scratch database lacked today's `trades` partitions; see the [Q01 evidence record](evidence/2026-12-14_q01_exact_head_d3745d2.md).

| Evidence | Result | Limitation |
|---|---|---|
| Original supplied Phase 4 review | 489 passed, 6 skipped; 42 Phase 4 cases | Historical, not current HEAD |
| P0-A initial roadmap | 559 passed, 0 skipped | Isolated PG18.6 at f4a1c9d2e730 |
| P0-A follow-ups | 584 / 590 / 595; historical follow-up 640; memory scheduling follow-up 642 | Different revisions and environments |
| P0-B final | 637 passed | PG18.6 at f4a1c9d2e730 |
| P0-C follow-up | 716 passed, 1 skipped reported | PG16; report also says 716 collected; reconcile count inconsistency from raw logs if needed |
| P0-D initial | 723 passed | PG18.6 at d7e2b4f9a601 |
| P0-D final canonical acceptance | 744 passed, 0 skipped (40.63s) | Earlier accepted revision, not proof for exact HEAD |
| Supplied exact-HEAD local report | 725 passed, 20 skipped, 0 failures (30.92s) | 20 opt-in PostgreSQL cases not run; 745 total reported |
| Fresh exact-HEAD PG-enabled run | NOT EXECUTED | Required evidence before claiming all cases pass |

See [P0-D verification](P0D_PROVENANCE_AND_REPRODUCIBILITY.md#verification) and [MEMORY.md](../MEMORY.md). Do not claim 745 passing from 725+20. Do not require the count to stay 745 after adding regressions: require full collection accounting and explain any skip/removal.

## 3. Finding register

| ID | Evidence | Severity | Existing package / closure gate | Status |
|---|---|---|---|---|
| F01 | S+D | High | P2-A / integrated paper, live | Open |
| F02 | S+D | High | P2-A / integrated paper, live | Open |
| F03 | S+D | High for parallel accounts | P2-A / before independent challenger | Open |
| F04 | S+D | High for research | P1-A / corrected liquidation replay | Tested remediation merged and locally verified |
| F05 | S+D+O | High | Operational / release rollout | Open |
| F06 | D+O | High for research | P0-C / funding-qualified baseline | Open |
| F07 | S+D | Medium | Data recovery / durable evidence decision | Open |
| F08 | S+I | Medium | P2-A / cursor recovery | Open |
| F09 | S+D | Medium | Decision audit / P2-A, P4 | Open |
| F10 | S+D | Medium | P3-A / parity | Open |
| F11 | S+D | Medium | P2-A, P3, Phase 6 / execution durability | Open |
| F12 | S+D | Medium | P1-D / retained research evidence | Open |
| F13 | S+D | Low now | Phase 6 / exchange interface | Deferred |
| F14 | S+I | Low now | P2-A / funding replay dedup | Open |
| F15 | S+D | Medium for operations | Documentation / immediate | Open |

### F01 — Cross-store financial atomicity (P2-A)

**Evidence:** [storage/paper_store.py:20–101](https://github.com/CodeByD3v/DaevAI/blob/d3745d2/storage/paper_store.py#L20-L101) opens distinct sessions for signal insert/status, outcome upsert and state save. [paper/exchange.py:445–468](https://github.com/CodeByD3v/DaevAI/blob/d3745d2/paper/exchange.py#L445-L468) applies the exit in memory, publishes fill/close, then persists. [paper/exchange.py:594–627](https://github.com/CodeByD3v/DaevAI/blob/d3745d2/paper/exchange.py#L594-L627) serializes ledger saves inside one exchange. P0-B report explicitly excludes cross-store atomicity and independent process coordination.

**Failure model (I):** an exit outcome can commit before the ledger snapshot; a crash between commits restores a position already reported closed. Conversely, a committed ledger with no matching outcome creates missing evidence. Replaying a closure after restart may duplicate financial effects. A lock within one process cannot close a database transaction gap.

**Required design:** adopt doc 11 P2-A / doc 03 Option A: one transaction for the financial transition, fill identity/exposure record, ledger snapshot, associated signal transition and outcome where applicable. Determine a durable idempotency key and account-scoped unique constraint before coding. Stores must support a shared unit of work rather than independently committing each operation. Maintain one authorized writer per account and a monotonic durable state version; reject stale writers rather than last-writer-wins. Design the in-memory mutation/commit boundary explicitly: protective actions remain active under degraded persistence; distinguish provisional state from committed state; block new exposure until reconciled. Notifications must not be emitted as durable success before commit; do not await arbitrary event handlers while holding the state lock. Post-commit delivery/retry must be idempotent; decide whether a bounded outbox is needed rather than adding one automatically.

**Files:** paper/exchange.py, paper/service.py, paper/store.py, storage/paper_store.py, portfolio/ledger.py, execution/events.py, storage/models.py, additive migration, tests. Preserve public contracts unless migration plan explicitly updates them.

**Regression/acceptance:** inject a database failure and process interruption before/after every write and immediately after commit but before notification; verify full rollback or complete transition, never mixed state. Retry identical fill/close multiple times, restart, run a concurrent stale writer, partial entry and exit, stop/target/liquidation/expiry, funding and manual close. Verify ledger balances, positions, quantities, fees/funding, outcome and signal state against expected values; one durable financial effect per identity. Keep original P0-B lock/retry/degraded-protection regressions. Existing snapshots and legacy rows must survive additive migration. Evidence: fault matrix, PostgreSQL transaction logs or redacted state assertions, migration before/after counts and financial reconciliation. **Expected outcome:** durable, auditable account transitions; no claim of exactly-once external exchange execution (Phase 6 remains separate).

### F02 — Funding lost across downtime and between polls (P2-A)

**Evidence:** [paper/exchange.py:180–212](https://github.com/CodeByD3v/DaevAI/blob/d3745d2/paper/exchange.py#L180-L212) restores the ledger, then uses consecutive in-memory funding snapshots, current position quantity and last mark (entry-price fallback). [docs/PAPER_TRADING.md:70–76](https://github.com/CodeByD3v/DaevAI/blob/d3745d2/docs/PAPER_TRADING.md#L70-L76) acknowledges missed settlements. P0-C stores exact historical settlements but does not wire them into durable paper accounting.

**Failure model:** position held through a settlement during downtime; first post-restart observation has no previous in-memory settlement. Position closed or reduced before a later poll can be absent or smaller than actual historical exposure. An approximate mark can be used as if it were the settlement mark unless clearly attributed.

**Required design:** depend on F01 and durable fill/exposure history. Replay stored authoritative settlement records against exposure as of each raw settlement timestamp, including partial fills and closed positions. Define and test boundary convention for fills exactly at settlement time. Use source/network/account/instrument/time identity for deduplication in the same transaction as booking. Distinguish exact and estimated marks; if exposure or settlement evidence is missing, record unresolved reconciliation and degrade financial readiness, never synthesize exact history. Reconcile legacy positions conservatively from available records and explicitly list irrecoverable history; no retroactive guessed debits or resets. Resume replay on startup and after data repair; decide bounded work and whether to gate entries until backlog resolved. Keep separate mainnet/testnet history.

**Tests:** downtime covering one/multiple settlements; partial fill before and after settlement; close before poll; long/short and positive/negative rates; repeated replay and restart; failure after booking attempt; unresolved conflict or Special funding evidence; missing mark; legacy unknown exposure. Compare Decimal funding totals and balance against hand-calculated fixtures. **Expected outcome:** every supported settlement is booked once against actual historical quantity, unsupported intervals remain explicitly unresolved, and funding amounts reconcile with fills and account equity. Not an assertion that exchange history is available; F06 is prerequisite evidence.

### F03 — Account/run isolation is incomplete (P2-A)

> **Update 2026-12-14:** PR #20 (merged) makes `PostgresStateStore` raise `ValueError` for a key longer than 32 characters (or empty) instead of silently truncating it, with a test. The current key (`ledger:mainnet:1h`, 17 characters) is unaffected. Account/run isolation (signal, outcome and fill scoping, one writer per account) is NOT done and stays open under P2-A.

> | Component | Status |
> |---|---|
> | Reject oversized state keys | Fixed (merged) |
> | Reject empty state keys | Fixed (merged) |
> | Prevent silent key truncation | Fixed (merged) |
> | Account-scoped signals | Pending (P2-A) |
> | Account-scoped outcomes | Pending (P2-A) |
> | Account/run isolation | Pending (P2-A) |
> | One writer per account | Pending (P2-A) |
>
> PR #20 was merged on 2026-12-17 (merge commit `cd9be51265cf1f6106be879f5cd32d91dd4c5e9f`). The overall F03 finding stays OPEN under P2-A.

**Evidence:** [main.py:60–110](https://github.com/CodeByD3v/DaevAI/blob/d3745d2/main.py#L60-L110) creates a ledger key by network and timeframe, and instantiates a global PostgresSignalStore. [storage/paper_store.py:20–101](https://github.com/CodeByD3v/DaevAI/blob/d3745d2/storage/paper_store.py#L20-L101) uses signal ID and status queries without account/run predicates; state keys are truncated to 32 characters. Doc 11 requires isolation before a separate forward candidate.

**Risk:** two accounts/strategies at the same network/timeframe can load the same state and process each other's unresolved signals. Restart may mark unrelated ORDERED rows LOST. Separate ledger keys alone do not isolate evidence.

**Required design:** define immutable account ID and run/epoch ID, independent of display names, with explicit network/timeframe/strategy identity. Add account/run scope to signal, outcome, state, fill/funding transition identities, reads, joins and writes. Use a collision-resistant identity, not truncation of user-chosen names. Establish one writer per account; explicit legacy account mapping with non-destructive backfill and constraints validated before enforcement. Preserve historical signal IDs and outcome links. Distinguish continuous account from evaluation epoch; a new epoch does not reset balance or close positions. Do not deploy a second paper account until this gate passes.

**Tests:** two accounts same network/timeframe and symbol; independent balances, position limits, signals, outcomes, funding and restart reconciliation; identical local event/order identifiers do not collide across accounts; wrong-account query returns no data; migration preserves legacy state and outcomes. Test concurrent writer refusal. **Expected outcome:** independent control and challenger runs with no cross-account mutations or evidence contamination. Multi-account implementation may be deferred until needed, but F01/F02 financial durability are required even for integrated single-account model paper.

### F04 — Backtest liquidation uses trade OHLC (P1-A)

**Evidence at the audited revision.** The stop and liquidation derive from the same trade bar open, low and high. The roadmap at that revision listed mark-price liquidation as unfinished. Doc 11 P1-A called for aligned `mark_price_klines` and a trade-price comparison mode. [Audited engine](https://github.com/CodeByD3v/DaevAI/blob/d3745d2/backtest/engine.py#L390-L417) · [Audited roadmap](https://github.com/CodeByD3v/DaevAI/blob/d3745d2/docs/ROADMAP.md#phase-3--backtesting-engine)

**Risk:** trade-only crossing can cause a simulated liquidation that would not occur on mark price; mark-only crossing can be missed. Simultaneous stop/target/mark liquidation within an OHLC interval has unknown ordering.

**Required design:** qualify and load closed aligned mark-price candles for the exact replay symbols/window; record coverage and source in manifests. Strict mode rejects or excludes unsupported coverage (no forward fill). Preserve an explicitly named trade-price compatibility mode for historical comparisons. Define stop/target trigger domain per doc 11 (trade bars for that replay mode; paper currently uses mark events), conservative simultaneous-event ordering, gap-open handling, entry-bar semantics and execution price independently from trigger price. Do not silently change fee, slippage or funding logic. Document remaining mismatch with paper and resolve via F10.

**Tests:** mark-only crossing, trade-only crossing, long/short symmetry, gap open, stop plus liquidation/target same bar, missing or misaligned mark bar, listing boundary, entry bar. Assert recorded liquidation trigger source and price. Test manifests and exclusions use replayed universe. Qualify previously failed ASTSUSDT mark-price fetch if still applicable; failure remains visible. **Expected outcome:** strict replay liquidations use valid aligned mark evidence, incomplete inputs are excluded explicitly, and compatibility results remain reproducible.

**Local implementation evidence, 2026-12-15.** P1-A passed 778 tests on disposable PostgreSQL and met the approved local resource limits. The 519-symbol workload used 13 mark SELECTs and completed in 50.46 s median. Explicit trade-mode input and equity hashes matched the approved application base on that fixture. This resolves the tested F04 code behavior for final owner review. ASTSUSDT venue-history, economic research, paper parity and production qualification remain open. [P1-A acceptance report](P1A_MARK_PRICE_LIQUIDATION_ACCEPTANCE.md)

**Final P1-A integration evidence.** PR #22 incorporated main through PR #21. Its local verification includes combined listing and delivery PostgreSQL coverage, an archived v2 report and a v3 dispatch test, and the retained D7 benchmark evidence. [Exact-revision verification](P1A_MARK_PRICE_LIQUIDATION_ACCEPTANCE.md#final-integrated-verification)

**Post-merge closeout, 2026-12-18.** P1-A and the tested F04 remediation are merged and locally verified. PR #22 merged at `7ff76f0b06ee9a71fb6ca880b85ca29a7ff90550` on 2026-12-17 at 13:17 UTC. The reported post-merge suite had 882 passed and zero skipped, with Ruff clean and MyPy clean across 138 source files. The last documented server revision is owner-reported `d20e82d84e3b85446ea87f8e49685213eb8c305b`. ASTSUSDT, F06, F07, F12, F03, M01, F05 restore, rollback and ARM, prospective holdout and economic qualification, and F10 / P3-A remain open. [P1-A acceptance](P1A_MARK_PRICE_LIQUIDATION_ACCEPTANCE.md#post-merge-verification) · [Server evidence](evidence/2026-12-14_f05_server_operational_evidence.md)

### F05 — Production migration, rollback and host qualification (operational)

> **Update 2026-12-14 (owner-reported operational observation, command output pasted in the working session; not independently verified by the author of this note; see [F05 evidence record](evidence/2026-12-14_f05_server_operational_evidence.md), artifacts pending):** the server has run main `d20e82d` since 2026-12-11 16:05 UTC from a commit-stamped archive (checksum verified; `VERSION` and `collection_runs.code_version` carry the full commit). Service active, 0 restarts, health OK, 0 error-level logs after the restart. Backup readability, restore rehearsal, rollback test and ARM resource qualification remain OPEN; the owner deferred the restore rehearsal. The original text below is kept as written on 2026-12-13.

**Evidence:** [migration f4a1c9d2e730:21–75](https://github.com/CodeByD3v/DaevAI/blob/d3745d2/storage/migrations/versions/f4a1c9d2e730_candle_quality_and_stream_recovery.py#L21-L75) adds metadata and replaces stream_gaps PK (stream, started_ms) with (stream, connection_id, started_ms). The downgrade refuses duplicate old-key groups, then removes metadata columns if permitted. [rollback patch](https://github.com/CodeByD3v/DaevAI/blob/d3745d2/deploy/rollback/pre-p0a-stream-gaps-compat.patch) exists. [RUNBOOK](../RUNBOOK.md), [P0-A](P0A_OPERATIONAL_STABILIZATION.md), [P0-D](P0D_PROVENANCE_AND_REPRODUCIBILITY.md#production-qualification) keep qualification open. Historical reported DB size ~173–196 GB is not a current measurement.

**Risk:** old ON CONFLICT target no longer matches the new unique key. Unqualified restart, schema lock, disk shortage or recovery load can interrupt collection or protection. Downgrading columns discards metadata; guarded downgrade is not equivalent to a routine rollback.

**Required steps:** read-only inventory first: current deployed SHA and service settings (redact secrets), DB size/free disk, PostgreSQL version and current Alembic revision, table/partition coverage, current gaps and carried positions, collector and paper health reasons. Verify backup is readable with checksum and restore rehearsal in isolated database; quantify restore duration, free disk/peak space and recovery point. Rehearse migration chain d8b3f6a1c492 → f4a1c9d2e730 → c5d9a3e7f128 → d7e2b4f9a601 on representative copy, validate counts, schema/ORM alignment and financial invariants. Test old-code rollback with compatibility patch against retained upgraded schema, including startup, position protection, entries and actual stream-gap upsert; no routine schema downgrade or deletion. Qualify actual ARM/Linux resource consumption under representative collector+PG workload (RSS, available memory, CPU, event-loop lag, query/write times, disk growth, reconnect backlog, OOM/restarts); set host-specific pass limits before run. Windows 817-symbol synthetic benchmark is application evidence, not ARM qualification.

**Release/activation:** build commit-stamped archive; verify SHA-256 and expected VERSION; confirm actual installed release and runtime provenance. Owner must approve production window and rollback criteria. At planned 4h UTC boundary +5 minutes per runbook, preserve balances and positions; record activation UTC and separate evaluation epoch after warmup and readiness. Abort/revert code on pre-agreed failures; retain schema/evidence unless a separately approved recovery plan demands otherwise.

**Acceptance evidence:** backup checksum, restore log, migration heads/current, table/key/invariant comparisons, host resource trace, rollback test matrix, runtime logs, first live recovery report, daevai-status output, timestamps and explicit owner approval. Correlate WebSocket connection/group IDs, close reasons and persisted gaps before concluding root cause. **Expected outcome:** repeatable deployment and rollback without data destruction, verified protection and bounded resource load. No AWS action authorized by this specification.

### F06 — Funding venue coverage and corrected baseline (P0-C research gate)

> **Update 2026-12-14 (owner-run commands on the server, output pasted in the working session; not independently verified; see [F06 evidence record](evidence/2026-12-14_f06_funding_pipeline_qualification.md), artifact checksums pending):** A bounded 3-symbol qualification has been run on the server: BTCUSDT, ETHUSDT and SOLUSDT each have 1,095 stored settlements (2025-12-12 08:00 to 2026-12-12 00:00 UTC, 0 issues) and 9,434 `COMPLETE` 1h candles (a few old partial bars were corrected; originals backed up). A strict 1h baseline replayed 3/3 symbols with 1,298 exact-settlement charges at settlement marks and 0 assumed (manifest `code_version` = `d20e82d`). This is a pipeline check, not a strategy claim. The full active-universe qualification, the 4h research profile and the F04 liquidation-source limitation remain OPEN. The original text below is kept as written on 2026-12-13.

**Evidence:** [P0-C verification](P0C_FUNDING_SETTLEMENTS.md#verification-record) explicitly leaves venue history and baseline rerun open. [tools/backfill_funding.py](https://github.com/CodeByD3v/DaevAI/blob/d3745d2/tools/backfill_funding.py), [backtest/funding.py](https://github.com/CodeByD3v/DaevAI/blob/d3745d2/backtest/funding.py) and [backtest/data.py](https://github.com/CodeByD3v/DaevAI/blob/d3745d2/backtest/data.py) implement request control, stored exact evidence and strict coverage. The Nov 24 baseline is pre-settled-funding qualification.

**Required work:** on local or separately approved research host, qualify real endpoint depth for a small explicit symbol set via dry-run; log network, request window, actual earliest/latest/count and status without secrets. Estimate full active USDT COIN perpetual scope, use request caps and explicit dates, stop on 429/418, resume/repair bounded intervals. Do not classify pagination completion as coverage proof. Keep conflicts/Special issue evidence, distinguish listing/delivery truncation, delisted-history and survivorship limitations. Do not drop evidence to make strict pass. Verify contiguous COMPLETE 4h candles, warmup and required exact funding exposure window; record all exclusions. Strict permits estimated settlement price when mark absent; report rate and price source counts and cash amounts separately. Prefer exact settlement marks or register a price-quality sensitivity criterion. If all symbols excluded, record INSUFFICIENT DATA and exit 2.

**Baseline:** rerun frozen EMA control using same registered scope, configuration, costs and universe policy; preserve Nov 14/24 historical records (do not overwrite). If F04 is pending, explicitly identify liquidation-source limitation and rerun after it lands. Compare strict/compat only as labelled separate experiments, no unregistered tuning on prospective holdout. Save manifest schema 2, artifacts and checksums, coverage summary, per-symbol excluded reasons, actual replayed universe and funding reconciliation. Compare fees/funding/net PnL and equity change. **Expected outcome:** a defensible funding-qualified baseline or an explicit insufficient-data report, not a target return or promise of profitability.

> **Clarification, 2026-12-18.** For new replays on the merged runner, retain the schema version 3 manifest, report artifacts and checksums, coverage and exclusions, actual replayed cohort, and funding and equity reconciliation. This supersedes the schema version 2 instruction above for new runs. Keep existing version 2 reports and their checksums with their historical evidence.
>
> **F04 status.** The tested local remediation merged in PR #22 at `7ff76f0b06ee9a71fb6ca880b85ca29a7ff90550` and is locally verified. For a new mark-mode research baseline, use strict funding and the reviewed intake and pinned-replay workflow. Use explicit `--liquidation-source trade` for a labelled historical comparison. F06 empirical qualification remains **OPEN** for full active-universe funding and venue coverage and the 4h research baseline. The earlier three-symbol 1h pipeline check retains its original scope. [P1-A acceptance](P1A_MARK_PRICE_LIQUIDATION_ACCEPTANCE.md#post-merge-verification) · [Replay runbook](../RUNBOOK.md#p1-a-historical-replay-on-a-research-database)

### F07 — Historical gap inventory is process-local (data recovery)

**Local final mandate.** F07 remains open. New synthetic and disposable verification is retained. [Local evidence](evidence/p1d_nopush_acceptance_9c5cf53.md)

**2026-12-31 synthetic follow-up.** The joined registered study inventories two markets before and after repair and independently reconciles coverage, generations, funding and 36 replay arms. F07 and real venue qualification remain open. [Evidence](evidence/p1d_mandatory_acceptance_38bb119.md)

**Later 2026-12-30 checkpoint.** Exact application `376819d` adds
verified synthetic coverage and bound coordinator evidence. F07
closure, deployment and actual data qualification remain open.
[F07 evidence](evidence/p1d_f07_engineering_acceptance.md)

**2026-12-29 engineering checkpoint.** The P1-D coverage audit retains
funding schedule evidence, price provenance and instrument generations
in addition to immutable gap and repair history. Joined exclusion and
availability acceptance and owner sign-off are open. Actual venue
coverage remains separately qualified. [F07 engineering record](evidence/p1d_f07_engineering_acceptance.md)

**2026-12-26 checkpoint.** P1-C merged at `803247334741b919ddedb011ec29e726bec4b1fa`.
Feature-level gap handling and availability checks are locally verified. Historical coverage
qualification and prospective availability evidence remain open. P1-D proposes the persisted,
reproducible coverage-audit option for authorized research scope. [P1-C merge](P1C_CAUSAL_FEATURE_ENGINEERING_ACCEPTANCE.md#repository-merge) · [P1-D coverage proposal](P1D_WALK_FORWARD_ROBUSTNESS_SPECIFICATION.md#4-f07-coverage)

**Evidence:** [market/market_service.py:621–702](https://github.com/CodeByD3v/DaevAI/blob/d3745d2/market/market_service.py#L621-L702) explicitly describes process-local windows/cursors and 48h operational horizon. P0-A report acknowledges historical tracking lost on restart. The existing scheduler reserves up to four reads for history, max twenty reads and eight hours/read.

**Risk:** after restart an older known interval may no longer be present in current process diagnostics; green operational health is misinterpreted as historical completeness. Existing stream_gaps records do not constitute a complete historical candle coverage catalog.

**Required decision/design:** preserve present bounded operational scheduler; do not make every historical hole block live entry. Before broad research, either implement a durable bounded interval inventory or use a separately persisted reproducible coverage audit/snapshot that gives equivalent historical evidence. If adding durable inventory, use network/symbol/timeframe and half-open UTC intervals, distinguish unknown boundaries, discovery source/time, verification state and last checked; merge/split intervals without deleting audit history. Reuse existing storage where suitable; no new large scanning service without measured budget. Only committed aligned COMPLETE coverage clears a deficiency. Reconcile after restart and operator repairs. Document which health indicator is operational vs historical.

**Tests:** known gap older than 48h survives restart or is rediscovered by documented durable audit; partial repair clears only proven range; UNKNOWN/INCOMPLETE do not clear; unknown bounds remain unresolved; repeated gap notifications and concurrent writes; rotation and workload bounds remain intact. **Expected outcome:** historical integrity is independently demonstrable across restarts, without starving current recovery. No blanket assertion of complete history.

### F08 — Unresolved-signal pagination and starvation (P2-A)

**Evidence:** [storage/paper_store.py:56–81](https://github.com/CodeByD3v/DaevAI/blob/d3745d2/storage/paper_store.py#L56-L81) selects oldest unresolved rows by created_ms with LIMIT; default store limit 1000. [paper/service.py:165–171](https://github.com/CodeByD3v/DaevAI/blob/d3745d2/paper/service.py#L165-L171) uses one ordered_unresolved() call during restore. [tools/resolve_signals.py:36–77](https://github.com/CodeByD3v/DaevAI/blob/d3745d2/tools/resolve_signals.py#L36-L77) resolves a single batch (CLI default 5000).

**Reproduction (I, not run):** create >2500 ORDERED rows, with a mix of restored and lost IDs; restart and observe only first page processed. For candle scoring, put >=limit permanently undecidable old records ahead of a resolvable newer record; rerun CLI and observe potential starvation. Include equal created_ms values; ordering by time alone is not a stable total order.

**Required design:** use scoped keyset pagination by (created_ms, signal_id) and deterministic cursor/snapshot upper bound, not offset while statuses change. Iterate pages under a documented time/row budget with progress/checkpoint; resume without skipping or duplicating. Exclude active restored IDs correctly across all pages. For resolver keep undecidable rows eligible for later recheck without repeatedly blocking newer rows; explicit defer reason/retry schedule or bounded fair rotation; no false outcome for missing candle. Keep dry-run read-only and report scanned/resolved/deferred/skipped/remaining. Coordinate with F03 account scope and F01 outcome write idempotency. Add suitable index based on EXPLAIN and test representative size.

**Tests:** >2500 rows, >CLI limit, ties, concurrent inserts/status changes, permanently missing history, later repaired history, interrupted/resumed pass, wrong account, INVALID/ORDERED exclusion. **Expected outcome:** eventual traversal of all eligible rows within bounded workload; no starvation, false scoring or cross-account LOST transitions.

### F09 — Log-only invalid intents (decision audit)

**Evidence:** [paper/service.py:642–672](https://github.com/CodeByD3v/DaevAI/blob/d3745d2/paper/service.py#L642-L672) creates an ID then returns before insert for unsupported direction or non-storable numeric/expiry values; [strategy/validate.py](https://github.com/CodeByD3v/DaevAI/blob/d3745d2/strategy/validate.py) enforces contract. P0-B explicitly logs non-storable input rather than coercing it into the typed signal table.

**Risk:** aggregate audit queries over signals omit some rejected decisions; log retention or crash may erase that evidence. This is not evidence that invalid intents execute.

**Required design:** retain strict validation. Define a bounded durable invalid-decision envelope (reuse a planned decision audit store if appropriate): ID, UTC decision/bar time, account/run, strategy/version, symbol, normalized rejection code, safe type/category and sanitized bounded payload summary. Do not coerce NaN/Inf into zero, create fake prices, persist arbitrary object repr/secrets, or make it eligible for counterfactual scoring. Decide failure handling consistent with financial/data gates. Historical invalid rows remain intact; do not infer invalidity from old rejection strings.

**Tests:** invalid enum, strings/objects, NaN/Inf, bool and out-of-range expiry, rounding collapse, valid short; storable invalid stays INVALID; non-storable invalid durable audit exists; no order/fill or resolver outcome; bounded payload and redaction; DB audit failure observable. **Expected outcome:** counts of all decisions reconcile to accepted/rejected/invalid/skipped evidence without corrupting typed financial records.

### F10 — Paper/backtest expiry and execution parity (P3-A)

**Evidence:** [paper/service.py:578–598](https://github.com/CodeByD3v/DaevAI/blob/d3745d2/paper/service.py#L578-L598) schedules expiry using fill time + max_bars * timeframe and fresh post-deadline mark; [backtest/engine.py:350–369](https://github.com/CodeByD3v/DaevAI/blob/d3745d2/backtest/engine.py#L350-L369) expires at Nth processed bar close; [paper/resolver.py:9–78](https://github.com/CodeByD3v/DaevAI/blob/d3745d2/paper/resolver.py#L9-L78) uses candle rules. Paper docs acknowledge difference. Current parity test covers STOP/TARGET under tolerances, not universal equivalence.

**Risk:** different holding times, costs, funding boundary and exit prices make research-to-paper comparison misleading. Sampled mark data may not reproduce exact execution observation. Paper must not fabricate an expiry fill when no fresh mark exists.

**Required design:** define explicit trigger clock, observed mark time, order latency, fill time/price, trade-vs-mark trigger domain and settlement boundary conventions for each engine. Keep existing protective expiry semantics unless owner approves change. Build deterministic recorded-stream/fixture parity harness with aligned bars, marks and specs; compare signal IDs/cohort, entry, quantity, exit reason/time, gross/fees/funding/net and risk. Document intended differences and tolerance per dimension; no blanket assertion that candle OHLC reconstructs intrabar order. Add ambiguity reporting and optional bounded finer-grain replay; measure actual latency/spread from eligible data, no orderbook expansion without storage budget. Coordinate F04 and P1-B diagnostics.

**Tests:** long/short, delayed fill, stale/missing/out-of-order marks, gap-open stop, target touch/through, liquidation, expiry, funding on boundary, missing metadata, partial fills, capacity bursts, restart. Assert no retroactive entries. **Expected outcome:** measured, reproducible parity within explicitly registered tolerances; mismatches attributed rather than hidden. Not required to make fundamentally different simulators identical.

### F11 — Pending-order restart durability (P2-A / P3 / Phase 6)

**Evidence:** [paper/service.py:154–171](https://github.com/CodeByD3v/DaevAI/blob/d3745d2/paper/service.py#L154-L171) restores tracked positions from ledger and marks unmatched ORDERED signals LOST; [paper/exchange.py:140–160](https://github.com/CodeByD3v/DaevAI/blob/d3745d2/paper/exchange.py#L140-L160) pending orders live in memory. Original and updated reviews acknowledge restart drops pending orders.

**Risk:** pending intent disappears at restart. Partial fills require distinguishing filled exposure from unfilled remainder. Current conservative cancellation may be acceptable for paper, but not a reconciliation contract for live exchange orders.

**Required design decision:** for paper choose and document either durable pending state with explicit restart reconciliation, or durable cancellation-on-restart with reason and per-order evidence. Never blindly resubmit or create retroactive orders. Preserve filled portions and protective exits; cancel/release pending reservations exactly once. F01/F03/F08 apply. For Phase 6, require exchange-side order identity and reconciliation with remote state before allowing new orders; separate live authorization.

**Tests:** never-filled, partial entry, reduce-only/expiry pending, duplicate restart, crash around fill/commit, unknown remote state (testnet later), reserved capacity release. **Expected outcome:** every order has an auditable terminal or recoverable state; restored exposure remains protected and no duplicate fills occur. Pending paper order restoration itself is not mandatory if durable cancellation is chosen.

### F12 — Fingerprints are not immutable input snapshots (P1-D)

**Local final mandate.** F12 remains open. New synthetic and disposable verification is retained. [Local evidence](evidence/p1d_nopush_acceptance_9c5cf53.md)

**2026-12-31 synthetic follow-up.** Durable custody binds new report and workspace files to the attempt. Recovery denies unowned or substituted paths. F12 sign-off and restricted physical-path combinations remain open. [Evidence](evidence/p1d_mandatory_acceptance_38bb119.md)

**Later 2026-12-30 checkpoint.** Exact application `376819d` adds
verified synthetic coverage and bound coordinator evidence. F12
closure, deployment and actual data qualification remain open.
[F12 evidence](evidence/p1d_f12_engineering_acceptance.md)

**2026-12-30 engineering checkpoint.** Fresh-process recovery covers
durable scoped cleanup and preservation of the exact published inputs.
A restricted Windows process and ordinary SCRAM role completed the
approved synthetic frozen release. Production or prospective authorization,
remaining restricted fault combinations and F12 sign-off are open.
[Recovery and release evidence](evidence/p1d_readiness_candidate.md)

**2026-12-29 engineering checkpoint.** The retained-input path now
verifies the enrolled PostgreSQL schema-qualified relation and principal
before family payload reads. Full cross-family and restricted-worker
fault acceptance and owner sign-off are open. [F12 engineering record](evidence/p1d_f12_engineering_acceptance.md)

**2026-12-26 checkpoint.** P1-A verifies P0-D input fingerprints in bound mark intake and
P1-C commits dependencies in individual feature snapshots. F12 remains open. P1-D proposes retaining
exact inputs and bounding export and replay access. Latest-row history still requires independent
availability evidence for an earlier as-of claim. [P1-D snapshot proposal](P1D_WALK_FORWARD_ROBUSTNESS_SPECIFICATION.md#5-f12-snapshot-format-and-consistency)

**Evidence:** [tools/backtest_report.py:48–176](https://github.com/CodeByD3v/DaevAI/blob/d3745d2/tools/backtest_report.py#L48-L176) fingerprints normalized research inputs/config/scope. [P0-D report](P0D_PROVENANCE_AND_REPRODUCIBILITY.md#manifest-and-fingerprints) explicitly notes DB reads may span transactions and hashes do not reconstruct original rows.

**Risk:** historical repairs between separate reads yield a mixed research snapshot; a later rerun cannot recover original inputs by hash alone.

**Required design:** for registered experiments retain a bounded consistent read-only snapshot or export (e.g. PostgreSQL repeatable-read snapshot with controlled lifetime or versioned local columnar export, after resource evaluation). Include candle, funding, mark, metadata and coverage inputs actually used, schema version, extraction UTC, normalized formats, source network, stable ordering, checksums, and storage/retention policy. Keep extraction off constrained collector where practical; never hold an unbounded transaction on production. Record source revision, dependencies and resolved config. Preserve existing fingerprint and manifest scheme; version only when contract changes. Do not inspect protected prospective holdout during export development; use synthetic/dev fixtures and loader-enforced access per doc 12.

**Tests:** concurrent repair during extraction; stable rerun from retained snapshot; altered row changes fingerprint; artifact corruption detected; unavailable input fails explicitly; secrets excluded. Verify manifest-last publication and fresh output directories still work. **Expected outcome:** authorized reviewers can rerun the same retained normalized inputs and compare results; no immutable-snapshot claim without actual evidence.

### F13 — Concrete exchange coupling (Phase 6, deferred)

**Evidence:** [paper/service.py](https://github.com/CodeByD3v/DaevAI/blob/d3745d2/paper/service.py) accepts PaperExchange and accesses simulation-specific ledger, persistence, mark and symbol operations. [execution/base.py](https://github.com/CodeByD3v/DaevAI/blob/d3745d2/execution/base.py) defines the smaller Exchange protocol. Original claim that a live exchange can be swapped with zero upstream changes is overstated.

**Required design:** before live adapter work, inventory required capabilities; separate common execution/portfolio interfaces from simulation-specific state/retry/metadata capabilities. Prefer minimal protocols/adapters and dependency injection, not a speculative rewrite now. Keep Binance live integration disabled and testnet-only until gate approval. **Tests:** contract tests for fake adapter and future testnet adapter, event ordering and errors, no direct simulator dependency in shared orchestration, existing paper regressions. **Expected outcome:** well-defined exchange boundary; not an assertion of live readiness. Defer until Phase 6 unless required by F01.

### F14 — In-memory funding dedup grows without bound (P2-A)

> **Update 2026-12-14:** Based on its cardinality (keys are added only when a funding charge occurs, a few dozen per day for the current positions) and insertion frequency, `_funding_done` is unlikely to account for the observed collector memory growth by itself. Its actual contribution has not been independently quantified through memory profiling; see Investigation M01 in section 4. Durable funding idempotency and bounded deduplication remain assigned to P2-A. The original text below is kept as written on 2026-12-13.

**Evidence:** [paper/exchange.py:148–155](https://github.com/CodeByD3v/DaevAI/blob/d3745d2/paper/exchange.py#L148-L155) defines _funding_done as set; [lines 196–212](https://github.com/CodeByD3v/DaevAI/blob/d3745d2/paper/exchange.py#L196-L212) adds keys on funding charges. No pruning shown in the inspected funding path. Actual growth depends on held positions and settlements, not all listed symbols; the original review's ~2400/day whole-universe estimate is not an observed rate.

**Required design:** replace or bound cache as part of F02 durable idempotency. Persistent uniqueness is authoritative; memory cache is an optimization. Only evict when replay cannot double charge (durable identity/watermark proven); do not prune merely by wall-clock age. Measure memory on synthetic long-run workload and test late/duplicate data. **Expected outcome:** bounded in-process memory and durable dedup across restart; no additional financial exposure due to eviction.

### F15 — Documentation drift (immediate docs-only follow-up)

> **Update 2026-12-17 (F15 reconciliation after PR #20, merge commit `cd9be51265cf1f6106be879f5cd32d91dd4c5e9f`):** checked against the merged source and docs.
>
> | F15 requirement | Status |
> |---|---|
> | `PAPER_TRADING.md` warm-up/readiness text (old line 34) | COMPLETE: real log names and health strings (15 of 15 grep-verified in source); startup, ledger restore, strategy warm-up, entry readiness, persistence and metadata distinguished |
> | `PAPER_TRADING.md` persistence text (old line 76) | COMPLETE: fail-closed behaviour, backoff 15-120 s, 10 s timeout, reopening rule, no atomicity claim |
> | `paper/service.py` expiry docstring | COMPLETE: deadline, fresh mark, reduce-only close, distinct trigger/submit/fill/price, backtest difference; no runtime change |
> | `MEMORY.md` checkpoint | COMPLETE: evidence classes labelled; its links to the four evidence records resolve only after PR #21 merges |
> | `ROADMAP.md` P0-B/P0-D status | COMPLETE in PR #21 (adds the P0-B line and the P0-D merge history; historical 723/744 kept) |
> | Document limitations (log-only invalid intents, separate transactions, single-account limit, unresolved history, paper/backtest mismatch, mock frontend) | COMPLETE for the operator doc (`PAPER_TRADING.md` Known limitations table). Mock data is also stated in `docs/FRONTEND.md`. |
> | Check stale executable/command references in docs | COMPLETE: a scripted check of backticked repository paths and relative links in `docs/` and the README found three items. `deploy/daevai-api.service` in `FRONTEND.md` is a planned F0 file, not drift. `tests/test_stream_gap_schema_compat.py` in `RUNBOOK.md` is intentionally absent from main: it is created only by applying `deploy/rollback/pre-p0a-stream-gaps-compat.patch` to the old code, as the RUNBOOK context says, so it is not drift. The dynamic-subscription live-verification script was referenced as `tools/test_dynamic_subscriptions.py` in `ROADMAP.md`, in the script's own usage docstring and in `tests/test_backfill_history.py`; the file is `tests/test_dynamic_subscription.py`. All three references are corrected (docstring/doc text only), and its usage line now reads `python -m tests.test_dynamic_subscription` from the repository root (`python tests/test_dynamic_subscription.py` fails with `ModuleNotFoundError: core`). The live run itself was not executed (it needs Binance testnet access). |
>
> All F15 documentation items are COMPLETE, so **F15 (documentation drift) is CLOSED as a documentation finding** with PR #21. This closes documentation drift only, not the runtime issues those documents describe: F01-F14 remain open, and a docs-only change does not change that.

**Confirmed evidence and required changes:**
- [PAPER_TRADING.md:34](https://github.com/CodeByD3v/DaevAI/blob/d3745d2/docs/PAPER_TRADING.md#L34): references removed paper_trading.warmed_up; document actual warmup_reload behaviour and current readiness logs after checking emitted event names.
- [PAPER_TRADING.md:76](https://github.com/CodeByD3v/DaevAI/blob/d3745d2/docs/PAPER_TRADING.md#L76): says trade continues after persist_failed. Replace with precise P0-B entry cancellation/blocking, ongoing protective exits, current revision and retry semantics.
- [paper/service.py:15–17](https://github.com/CodeByD3v/DaevAI/blob/d3745d2/paper/service.py#L15-L17): describes expiry on Nth bar close. Correct to actual fill timestamp + duration, fresh post-deadline mark, reduce-only close subject to fill clock/metadata; distinguish backtester.
- [ROADMAP.md:342–368](https://github.com/CodeByD3v/DaevAI/blob/d3745d2/docs/ROADMAP.md#L342-L368): preserve historical test milestones and add P0-B completion/reference and P0-D final acceptance/merged status, operational gates and current reported 725/20 (not independently rerun). Do not replace 723 historical result with an unlabeled new number.
- [MEMORY.md:3–64](https://github.com/CodeByD3v/DaevAI/blob/d3745d2/docs/MEMORY.md#L3-L64): update current HEAD/PR #18 state while retaining historical verification evidence. Check any stale executable/command references in RUNBOOK, BACKTESTING, README, doc 11 and docstrings against actual files before changing; avoid rewriting historical reviews as if written later.
- Document log-only invalid intents, separate transactions, single-account limitation, unresolved history, current paper/backtest mismatch and mock frontend. Original external Phase 4 review is historical evidence; record supersession here rather than modifying original.

**Tests/acceptance:** compare docs to actual HEAD source and CLI --help, verify internal links/anchors, search obsolete names and old claims; allow historical quotations with explicit context. Diff is docs/docstrings only and does not change execution. **Expected outcome:** an operator can accurately distinguish entry blocks, exit protection, warmup, deployment and verification status.

## 4. Additional guardrails and targeted investigation

These are candidate checks, not independently reproduced defects. Do not expand P0 indiscriminately.

| Check | Evidence / why | Expected verification |
|---|---|---|
| Position capacity vs actual reservations | [risk/engine.py:72–99](https://github.com/CodeByD3v/DaevAI/blob/d3745d2/risk/engine.py#L72-L99) counts pending entry slots; not full pending margin/stop-risk reservation | P2-C burst tests across symbols, partial fills, cancel/expiry/restart; no aggregate overcommit |
| Financial failure observability | P0-B retry and structured close log in [paper/exchange.py:555–627](https://github.com/CodeByD3v/DaevAI/blob/d3745d2/paper/exchange.py#L555-L627) | P2-B accepted/persisted/dropped and bus handler failure counters; counters reconcile; log is not journal |
| Mark expiry timing | paper/service.py checks raw event freshness; exchange tracks accepted mark timestamp separately | Add targeted out-of-order-but-fresh mark, future/stale mark, and reduce-only execution timing tests; do not assert regression until reproduced |
| Existing funding interval tracking | on_funding updates _funding_next before comparing old/new timestamp | Test out-of-order snapshot, repeated settlement, corrected history and late event; coordinate F02; no claimed reproduction |
| Concurrent funding ingestion | storage/repository.py::store_funding_settlements uses comparison and conflict handling | Exercise concurrent writers with different rate/mark values in isolated PG; ensure no conflicting offer silently escapes issue evidence; only patch if reproduced |
| Release integrity vs authenticity | P0-D SHA-256 checksums and VERSION | Verify archive against trusted expected checksum/source; no claim of cryptographic signing or remote attestation |

### Investigation M01 - collector memory growth (registered 2026-12-14; owner: F05 operational qualification, with P2-B telemetry)

**Reported observation (owner-run, not independently verified):** collector `main.py` RSS about 100 MB shortly after the 2026-12-11 16:05 UTC restart and 682 MB after about 45.5 h, roughly 13 MB/h on average; the 2 GB host reported about 428 MB available and 362 MB swap in use at that time. The behaviour predates the `d20e82d` deploy. A cron job records RSS every 10 minutes to a CSV on the server (the file is the primary evidence; not yet attached).

Linear extrapolation at a constant 13 MB/h (illustration only, not measured future consumption): +78 MB in 6 h, +156 MB in 12 h, +312 MB in 24 h, +624 MB in 48 h, +2,184 MB in 7 days. The real curve may plateau (bounded cache, allocator retention) or accelerate; the CSV will show which.

**Investigation checklist (all open):** process RSS, PSS and USS measurements; Python heap growth with `tracemalloc` where practical; object counts and GC behaviour; asyncio task accumulation; event-bus queue sizes and backpressure; WebSocket reconnect and subscription lifecycle; candle aggregator and recovery-window cardinalities; mark-price, funding and symbol caches; database connection-pool behaviour; native allocation and allocator retention; correlation with active positions and market-data workload.

**Expected outcome:** classify the growth as a genuine leak, bounded cache growth, queued workload or allocator retention, and demonstrate stable memory under a representative workload before operational qualification is declared. Interim operational fallback (owner-decided): restart at a planned 4h window if available memory falls below about 200 MB. Diagnostics must stay bounded and must not add load to the collector without the owner's approval. This does not block merging documentation changes; it blocks declaring operational qualification complete. Evidence record: [memory investigation](evidence/2026-12-14_collector_memory_investigation.md) (pending).

**M01 diagnostic plan (design only; nothing here is installed on the production collector by PR #21).** Run it locally or on a separate non-production host first; any production sampling needs the owner's approval and a reviewed, separate change.
- **Existing CSV:** analyse `rss_daevai.csv` (RSS every 10 minutes): growth rate per hour, steps versus a smooth slope, correlation with 4h boundaries, reconnects, restarts and market load. Report the fit and its uncertainty, not a single slope.
- **Process and host memory:** RSS, PSS and USS (`/proc/<pid>/smaps_rollup`), swap, available memory, and allocator counters; correlate with host memory to separate process growth from page cache.
- **Python heap and objects:** `tracemalloc` snapshots (top allocation sites, diffs between snapshots) and `gc` object-type counts (`gc.get_objects` grouped by type) in a local replay or soak run, not on the live process.
- **Asyncio and queues:** number of tasks by name over time, event-bus queue sizes and handler backlog.
- **WebSocket lifecycle:** connect and reconnect counts, subscription counts, per-connection buffers; check that closed connections release their state.
- **Aggregator and recovery state:** per-symbol constituent buffers, recovery windows and cursors (cardinality against the active symbol count).
- **Caches:** funding (`_funding_done`, `_funding_next`), mark-price, symbol-spec and other per-symbol maps (cardinality over time).
- **Native memory and allocator retention:** compare Python-level growth with RSS; test `MALLOC_ARENA_MAX` and `malloc_trim` effects only in a local replica.
- **Diagnostic resource budgets:** the diagnostic may add at most a small fraction of the collector's CPU and memory, writes to a bounded local file, runs for a fixed duration, and stops on any health degradation. `tracemalloc` is not enabled on the live collector.
- **Hypotheses (none confirmed):** H1 bounded cache growth that plateaus; H2 queued or backlogged work; H3 task or subscription accumulation across reconnects; H4 allocator retention without live objects; H5 a genuine leak in a specific container. Each has a predicted signature in the measurements above.
- **Acceptance:** the growth is attributed to one or more hypotheses with supporting measurements, and memory is shown stable (or bounded with a known ceiling) under a representative workload for a pre-agreed period.
- **Stopping conditions:** stop and report if the diagnostic itself raises memory, latency or error rates, or if evidence is sufficient to classify the growth; no root cause is claimed without it.

## 5. Immediate verification and operational/data work orders

These are separate from implementation changes. Owner must approve production access, backfills and resource-consuming jobs. Run database tests on disposable databases only; no production URL.

### Q01 — Exact HEAD test and static-analysis qualification
1. Record UTC, git rev-parse HEAD, git status --short, Python/OS/architecture/dependency versions, PostgreSQL server version and test DB identity (redact URLs). Clean exact checkout separate from uncommitted web work. Capture collection command and count; pytest.ini restricts discovery to tests.
2. Provision isolated disposable PG with required current-day partitions using existing partition helper, not collector startup/retention. Apply migrations to d7e2b4f9a601 and record alembic heads/current. Verify separate migration upgrade-from-legacy paths with sentinel rows.
3. Run standard suite and PG-enabled suite, record exit codes and full skip reasons. Uploaded report's 20 skips include backfill history (1), check database (2), funding settlements (2), liquidations (1), P0A fixes (1), P0B safety (3), recovery priority (7), stream gaps (1), taker buyer (1), trades retention (1). Reconcile actual collection, no expected skip allowed to masquerade as passing.
4. Run repository-wide Ruff and MyPy with explicit package bases, git diff --check, bash syntax for deploy scripts, and actual frontend test/build on separate environment if claiming frontend acceptance. Confirm earlier reported 63 Ruff/76 MyPy cleanup from source/commit and fresh commands; don't claim clean based on scoped historical checks.

Suggested commands (adapt to project venv/platform; never use production DB):
```bash
git rev-parse HEAD
git status --short
python -m alembic heads
python -m alembic current
python -m pytest tests/ --collect-only -q
python -m pytest tests/ -rs -q --tb=short
# On POSIX, after verifying disposable DB configuration:
DAEVAI_RUN_DB_TESTS=1 python -m pytest tests/ -rs -q --tb=short
ruff check .
mypy --explicit-package-bases market/ core/ shared/ tests/ tools/ execution/ paper/ portfolio/ risk/ strategy/ storage/ backtest/ main.py
git diff --check
```
PowerShell: set `$env:DAEVAI_RUN_DB_TESTS = "1"` before the PG-enabled command. Record exact command/env names and versions used; do not paste database credentials. **Acceptance:** all collected cases accounted for, zero unexplained failures/skips, static results recorded; failures get independent reproduction IDs. Never fabricate a clean run.

### Q02 — Backup/restore, rollback and host qualification
Execute F05 gates before production migration. Test f4a1c9d2e730 PK compatibility, populated funding-table downgrade guards, old and new schema paths and carried ledger invariants. Record production DB size at inspection rather than relying on historical estimate. Production activation is separate owner-approved work.

### Q03 — Data qualification
Perform bounded `tools/backfill_history.py` estimate, paper-warmup and research-4h profiles with explicit windows and request budget per RUNBOOK. Verify 120 closed strategy-timeframe bars (default paper 1h) and contiguous 4h research input, not only 1m recovery. Check aggregate completeness and funding source/coverage per F06. Record active universe, listing/delivery/exclusions and delisted survivorship caveat. Use local verified snapshots. No unregistered prospective holdout access.

### Q04 — Multi-day paper evidence
After approved release activation, wait for verified warmup/readiness before marking a distinct UTC evaluation epoch. Keep carried positions, balance and legacy outcomes. Capture service health/recovery, signal funnel, persisted vs provisional state, PnL/fees/funding, closure trigger logs and unresolved outcomes; distinguish pre-epoch carried exposure from new decisions. Report exact observed duration and sample size, not arbitrary success after N days. Current 1h EMA remains control, not profitable model. G2 sample/reconciliation and P2-A/P2-C/P3 gates remain before model/live promotion.

## 6. Dependency order and scope control

Recommended order (proposal, not change to doc 11):
1. Immediate: F15 docs, Q01 exact-head qualification, read-only production diagnostics. Reproduce inferred issues in isolated fixtures; add evidence before opening fixes.
2. Q02/Q03/F06 as authorized; P1-A/F04 and P1-B/D/F12 on local research host with data and holdout gates. Offline research may proceed independently of financial account migration when its own prerequisites pass.
3. P2-A: F01 and F02 financial durability, F08 cursor recovery; F03 account isolation before challenger; F09/F11/F14 integrate where appropriate. P2-B telemetry and P2-C risk (persistent daily loss/drawdown lock, aggregate stop-risk/notional, correlated exposure, trailing and sizing; pending reservations included).
4. P3-A/F10 measured parity; F13 and Phase 6 testnet only after applicable prerequisites, owner approval and remote reconciliation. No live authorization.
5. P1-C/D/E, P4 statistical/ML work per registered protocol; P5 read-only dashboard can proceed in parallel. Do not change EMA control, hand-weight scores, zero-fill unknown data, tune on holdout, buy paid data/inference, or equate passing tests with economic edge.

Frontend scope: [web/src/App.tsx](https://github.com/CodeByD3v/DaevAI/blob/d3745d2/web/src/App.tsx) has Overview/Market/Settings and Planned F1/F3/F4/F5/F7 routes; [API client](https://github.com/CodeByD3v/DaevAI/blob/d3745d2/web/src/api/client.ts) serves mock samples when configured. Backend F0, real data health/backtest/paper/risk/models, control/kill switch, alerts and Tauri lifecycle are planned, not P0 bugs. Clearly label mock data, enforce read-only API/DB role, distinguish freshness and authorization. Review local uncommitted web changes separately; not visible in audited HEAD. Never interpret mock equity or PnL as actual account evidence.

Open owner decisions: production approval and window; local vs dedicated research compute; frozen prospective holdout interval and candidate/protocol before access; retain mandatory stop/target/expiry or separately approve named stop-only policy; F07 inventory approach; F10 expiry/trigger contract; F11 pending-order policy; independent challenger account timing. No decision is silently taken here.

## 7. Evidence retention and closure contract

For each fix, open a scoped implementation PR referencing the finding and canonical package. Before patch: recheck HEAD, capture failing regression or demonstrate documented limitation; if unable to reproduce, report NOT REPRODUCED with precise conditions, not FIXED. After patch: capture targeted test, full suite with applicable PG integration, migration/rollback evidence if relevant, static checks, measured performance changes and residual limitations. Keep one immutable evidence record per revision and environment. Do not commit credentials, raw customer/account secrets, production dumps, giant datasets or unredacted logs. Preserve earlier reports. Store small redacted summaries under docs/engineering/evidence/ and retain large approved artifacts externally with checksum/reference.

Suggested evidence record (template; all fields PENDING until actual run):
```yaml
finding: Fxx
canonical_package: P2-A
status: OPEN
base_sha: d3745d213dcad788c1bea340b1862cf635a07861
fix_sha: null
pr: null
utc_started: null
utc_finished: null
environment: null
db_revision: null
data_scope: null
commands: []
before:
  reproduction: NOT_RUN
  expected_failure: null
  observed: null
  artifact_sha256: null
after:
  targeted_tests: NOT_RUN
  full_suite: NOT_RUN
  passed: null
  skipped: null
  failed: null
  skip_reasons: []
  lint: NOT_RUN
  typecheck: NOT_RUN
  migration: NOT_APPLICABLE_UNLESS_REQUIRED
  rollback: NOT_APPLICABLE_UNLESS_REQUIRED
  financial_reconciliation: NOT_RUN
  artifact_sha256: null
acceptance_criteria: []
residual_limits: []
reviewer: null
owner_approval: null
```

Closure statuses: OPEN → REPRODUCED / SPEC_CONFIRMED → IMPLEMENTED → LOCALLY_VERIFIED → MERGED → OPERATIONALLY_QUALIFIED (only when applicable). DEFERRED requires rationale and dependency; NOT_REPRODUCED requires evidence; INSUFFICIENT_DATA is valid research result. A docs-only change can close documentation drift after review, not the runtime issue it describes. Do not conflate source audit, local execution, production qualification and research profitability.

## 8. Definition of done for this document

The document itself is complete when committed, reviewed and linked from the canonical plan as a follow-up; implementation remains OPEN. A remediation package is complete only when its own expected outcomes and regression/operational acceptance criteria are satisfied with reproducible evidence. No new roadmap numbering beyond document 13 is introduced. No P0 gate is waived by this document.

**Bottom line:** current HEAD contains accepted P0-A–D code. The remaining defects are mostly explicit boundaries of those packages, empirical qualification, and a small set of documentation/audit gaps. Preserve P0 behaviour; correct each issue with evidence and bounded scope rather than reopening everything or claiming readiness prematurely.

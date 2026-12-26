# P1-D / W10 — Walk-forward runner and robustness

**2026-12-26 · Proposed for independent review and explicit owner approval**

## 1. Checkpoint and scope

GitHub PR #25 merged at `803247334741b919ddedb011ec29e726bec4b1fa` at 16:29:13 UTC.
Fetched `origin/main` resolves to that commit. Its tree matches PR head
`bddcf7b36196fca878edfe803fd7d9dc921da595`. The tested application revision is
`6e8f01368b36d6ed8e32c66442d7807e8deb247b`. The standard suite passed 1,043 tests with 24
PostgreSQL-only skips, and the disposable PostgreSQL suite passed 1,067 with zero skips.
The historical results, all four P1-B differential projections, artifact comparisons and the
seven resource workloads are retained with their tested revisions. The last documented server
revision is owner-reported `d20e82d84e3b85446ea87f8e49685213eb8c305b`. [PR #25](https://github.com/CodeByD3v/DaevAI/pull/25) · [Acceptance](P1C_CAUSAL_FEATURE_ENGINEERING_ACCEPTANCE.md#repository-merge)

W10 delivers an offline research evidence and evaluation harness. Initial research uses UTC 4h
bars. The existing 1h EMA paper control and its code, parameters, account and financial state
remain intact. P1-D proposes an authorized durable coverage audit for F07 and retained,
consistent research inputs for F12. Closure of either finding requires the acceptance evidence
and owner sign-off. A local engineering pass cannot certify an actual venue, market interval,
candidate or production system.

Implementation acceptance uses synthetic fixtures and separately authorized development evidence.
There is no authorized prospective interval, registered candidate, trial budget or real release
in this document. The inspected November 2025–November 2026 baseline is development evidence.
December 2026 onward supplies only a possible eligibility boundary. Any final interval must be
fixed, demonstrably unseen, and start at or after the approved freeze, with enforceable access.
No candidate development, model training, profitability tuning, data backfill, migration, paper,
AWS or production work is included. F06, ASTSUSDT, F03, M01, F05, F10/P3-A, prospective and economic
qualification, and all other assigned audit findings remain open.

## 2. Source audit at the merge revision

| Governing requirement | Source finding and implementation consequence |
| --- | --- |
| Research engine 02 §§5–6, 9 and plan 11 W10 | `Backtester` owns the bar-clock portfolio, mark liquidation, strict funding and terminal closure. It receives materialized bars, invokes a stateful strategy on closes and performs next-open entries. `tools.run_backtest._replay` passes qualified marks to the same financial engine. There is no registered fold or frozen-candidate entry point. Build a bounded adapter around this engine, with independent strategy instances and pinned semantic parity. [Engine](../../backtest/engine.py) · [CLI adapter](../../tools/run_backtest.py) · [Research design](02_QUANTITATIVE_RESEARCH_ENGINE.md#6-experiment-runner-and-validation) · [Plan](11_RECONCILED_IMPLEMENTATION_PLAN.md) |
| Audit 13 F07 and 02 §9 | `market_service` documents a process-local historical recovery cursor and a 48h operational horizon. `tools.audit_gaps` is an operator audit, with diagnostic and repair suggestions. `backtest.data` checks candle grids and coverage, while `backtest.universe` uses stored metadata. Neither the live health flag nor current symbol metadata establishes scoped historical completeness or an as-of universe. Persist an independent audit tied to a snapshot and keep recovery policy intact. [Recovery](../../market/market_service.py) · [Gap audit](../../tools/audit_gaps.py) · [Coverage](../../backtest/data.py) · [Universe](../../backtest/universe.py) · [F07](13_PHASE_4_1_HEAD_AUDIT_AND_REMEDIATION.md#f07--historical-gap-inventory-is-process-local-data-recovery) |
| Audit 13 F12, protocol 12 §9 and P1-A | `tools.backtest_intake.BoundRead` verifies TCP database identity and uses repeatable-read/read-only for bound mark intake. `tools.backtest_report` hashes normalized inputs/configuration/scope and publishes manifest v3. The hash cannot recover rows after a repair. Reuse the admission semantics and reporting contracts while retaining all exact inputs in a separately versioned bundle. Apply one transaction to every database family in that bundle. [Intake](../../tools/backtest_intake.py) · [Reports](../../tools/backtest_report.py) · [F12](13_PHASE_4_1_HEAD_AUDIT_AND_REMEDIATION.md#f12--fingerprints-are-not-immutable-input-snapshots-p1-d) |
| P1-C C01–C05 and protocol 12 §5A | `features.inputs.admit` validates scope and complete candle windows; `features.engine.replay` consumes bounded observations and emits sealed snapshots. The evidence class, dependency and profile contracts support as-of computation once real availability is proved. The core receives a supplied callback and has no one-shot holdout gate, transaction or credential boundary. Storage upserts overwrite latest rows. A retained copy preserves that version without establishing earlier visibility. [Contracts](../../features/contracts.py) · [Admission](../../features/inputs.py) · [Provider](../../features/engine.py) · [Storage](../../storage/repository.py) · [P1-C C01](P1C_CAUSAL_FEATURE_ENGINEERING_SPECIFICATION.md#c01-historical-availability-and-research-qualification) |
| Protocol 12 §§3–7 and plan W10 | Existing metrics are a single-replay summary. There is no trial ledger, cross-arm time alignment, fold fit cutoff or registered inference/power implementation. Reuse financial metrics and P1-B attribution, and add aligned returns, bounded controls and the registered decision record in `research/`. [Metrics](../../backtest/metrics.py) · [Diagnostic accounting](../../backtest/diagnostics.py) · [Protocol](12_RESEARCH_PREREGISTRATION_PROTOCOL.md) |

## 3. Architecture and entry points

Implement interfaces in `research/`. Names below describe the proposed contract. Public
`backtest`, `features`, storage, paper interfaces and the existing CLI defaults stay compatible.
No research database credentials reach a strategy, trial worker or report renderer.

| Module | Interface and responsibility |
| --- | --- |
| `contracts.py`, `manifest.py` | Frozen `ScopeGrant`, `ReadPlan`, `SnapshotManifest`, `Registration`, `Freeze`, `TrialPlan`, `TrialResult` and `Reason`. Strict versioned validation and canonical bytes. Register typed, immutable records by digest; use separate human IDs for lookup. |
| `access.py`, `registry.py` | `authorize(request, active_policy, operation) -> ReadLease`; derive immutable per-family windows before any dataset callback. Local transactional registry records registrations, budgets, attempt states, freeze/grant use, redacted access and contamination. Only trusted coordinator creates leases. |
| `datasets.py`, `coverage.py` | `extract(lease, source, destination) -> SnapshotRef`, `open_snapshot(lease, pinned_ref) -> VerifiedSnapshot`, `audit(snapshot, policy) -> CoverageReport`. The approved source accepts bounded typed predicates. Retained loader validates only authorized shard envelopes. |
| `folds.py` | `plan_folds(registration, metadata) -> FoldPlan`, `admit_labels(plan, indexed_labels) -> SplitMembership`. Validate partitions and execution footprints before reads. Training/calibration see only admitted labels; record sample exclusions and their reasons. |
| `runner.py`, `replay.py` | `run_development(registration_id, trial_id, snapshot_id, out)`, `evaluate_frozen(freeze_id, out)`; zip authorized slices, P1-C evidence, pinned strategy factory and existing financial engine. Use an audited common path with the P1-A verified mark admission. Any needed narrow internal extraction must preserve all current caller contracts and artifact projections. The worker accepts bounded verified input only. No `_run` bypass taking arbitrary unqualified marks. |
| `robustness.py`, `reports.py` | `plan_power(development_returns, spec)`, `infer(paired_returns, spec)`, `validate_controls(spec, synthetic_inputs)` and `publish(result, out)`. Consume aligned returns and retained replay artifacts. Publish experiment artifacts atomically with manifest last. |

Proposed CLI surface uses registry IDs and a fresh output directory. Only the trusted coordinator
may offer these commands. This is syntax for review, with placeholders and pending implementation.

```text
python -m research.runner plan --registration <registration-id>
python -m research.runner snapshot --grant <development-grant-id> --out <fresh-snapshot-directory>
python -m research.runner run-development --registration <registration-id> --trial <trial-id> --snapshot <snapshot-id> --out <fresh-run-directory>
python -m research.runner evaluate-frozen --freeze <freeze-id> --out <fresh-run-directory>
python -m research.runner verify --registration <registration-id> --run <run-id>
```

`plan` operates only on registration, policy and authorized catalogue descriptors. `snapshot`
is development-only. `verify` can rerun an authorized development snapshot offline; for frozen
results it verifies authorized report bytes and provenance without reopening protected input.
Worker callables are source-pinned allowlisted strategies/hooks, with no arbitrary Python imports,
serialized code or evaluation callbacks from a manifest. P1-D accepts deterministic fixture
strategies and the EMA reference adapter. Candidate strategies, live eligibility feeds, calibration
models and fitted estimators are downstream. A registered fit/calibrate protocol and test doubles
exercise the boundary without training a model in W10.

P1-C v1 recognizes synthetic, qualified development and exploratory development. For the
protected evaluation path propose an additive `qualified_prospective` evidence class delivered
only through the coordinator's verified evaluation adapter. Bind it to a separate feature
manifest schema version on that path. Keep the existing v1 manifest bytes, contract and
snapshot projections identical for all three current classes. Reuse the exact 11-feature
registry, cutoffs and kernels. The effective feature scope covers only approved prospective
and independently authorized warmup slices and retains all other protection bounds.
The class labels provenance. Enforcement remains in the coordinator, lease and storage
credentials. Owner approval of this additive contract is part of D3/D7. If review declines
it, prospective feature-dependent evaluation remains unavailable pending an approved adapter.

### Access and freeze

1. Fail closed without the owner-controlled active policy, approved registry, known requester and
   an exact grant. Bind requester, purpose, operation, source/venue/network, TCP DB identity or
   retained root identity, selected markets, timeframe, allowed families, closed-data watermark,
   development cutoff, protected interval set, and all padded intervals to the pinned record. A
   consumer-supplied hash alone cannot authorize anything. Expired/revoked policy and config,
   connected database or grant substitution reject. Resolve identity and bounds before family
   reads. Recheck active authorization before opening each family or shard and before publication.
2. Use UTC integer milliseconds and half-open intervals. Authorize the full union of warmup,
   training/calibration/validation, execution, funding schedule padding, label/settlement and
   revision/availability reads. A candle occupies `[open, close)`. Require aligned open and
   `close <= min(end, closed_through)` in SQL/source predicates, before iteration, even at a
   non-grid boundary. Funding events require `start <= due < end`, plus scoped source and evidence
   bounds. Read metadata and revision history by independently time-bounded, justified evidence
   predicates. Query predicates constrain original event and admitted evidence-version ranges
   before materializing payloads. Event-key point reads use exclusive ends. An inclusive
   decision-time equality applies only to evidence whose point timestamps are independently
   inside the grant and outside protection. A later repair receipt, including one after the
   development cutoff, is not a development observation. Pinned static descriptors and proved prior
   announcements can describe future scheduled coverage without reading future observations.
3. Reject a requested protected intersection before opening a database provider or reading any
   relevant snapshot file, including checksum reads, counts, metadata enumeration, previews
   and iterator lookahead. A trusted descriptor predeclares every physical shard's complete
   read footprint. Segregate development and protected shards, even if their logical keys match.
   Reject caller file paths, aliases, symlinks/reparse points, unknown files and mismatched
   descriptors. A narrower fold may read an authorized source shard or memory view wholly
   inside the lease. Pass only its cutoff-filtered rows to the feature, label or strategy
   consumer. Off-grid overlap may exclude a fully outside boundary bar at planning time;
   it cannot silently shrink a fixed evaluation window. Unauthorized source return is a
   fatal contract violation and is logged as possible contamination.
4. Keep read-capable database credentials and protected storage on the owner-controlled
   coordinator account or isolated evaluation worker. Ordinary research processes receive
   development artifacts with read-only access and cannot open protected storage using the
   P1-D account setup. The guarantee applies to the enrolled loader/export and configured
   permissions. It cannot govern separately privileged DB, filesystem, raw venue or personal
   access. Require explicit owner separation and deny tests. Existing collector, operator
   tools and P1-A CLI retain behavior and their separate access controls.
5. The only enrolled prospective path is `evaluate-frozen`. Independently authenticate the
   approved freeze before source access. It binds exact registration, candidate and controls,
   evaluation source and artifacts, source code/environment, fold/portfolio policy, fixed
   start/end, sample/power, comparison family, block lengths, thresholds, release policy and
   authorization. Require evidence that all protected observations are unseen since freeze.
   Eligible pre-start warmup uses a separately authorized development slice contiguous with
   the evaluation boundary when the profile requires continuity. Any interval between
   development and evaluation without a grant stays unread. Missing warmup, strict
   funding/quality or source evidence yields INSUFFICIENT or a pre-read denial. No interim
   economic query or opportunistic extension.
6. Before protected bytes, persist a durable intent and atomically consume the one-shot freeze
   grant. Concurrent, previously consumed, unknown or contaminated grants deny. A crash or
   partial read after consumption makes the attempt auditable and non-retryable under that
   freeze. Log requester, operation, registration/freeze and scope digests, UTC, allowed
   families, rows/bytes by family, completion status and denial/contamination reason. Record
   partial counts honestly, including an unknown final count on crash. If the journal write
   fails, do not access data. Use authorized in-scope extraction within that single evaluation
   if needed. Release only the registered final report through the same gate. Record any known
   bypass and require an independently approved unseen interval for a new confirmation.

## 4. F07 coverage

Choose a **persisted, reproducible research audit** paired with retained snapshot bytes. Keep
the bounded process-local operational recovery scheduler and health signals. The audit uses
committed data and can be reproduced after restart from a snapshot without any venue calls.
It cannot certify scope beyond that snapshot. Later repaired snapshots receive separate IDs and
audit records with a parent link. They preserve each previous interval and claim.

For every requested `(venue, network, symbol, timeframe, family)`, enumerate expected trade and
mark opens on the full UTC grid within the authorized, watermarked window and a proved
listing/delivery interval. Keep expected count null where lifetime bounds or completeness
cannot be established. A proved outside-lifetime range is distinct from an unknown boundary.
Retain requested, padded, proved eligible and actual replay scopes and their digests. For each
canonical half-open interval report state
`verified_complete | missing | incomplete | unknown_quality | unknown_boundary | conflict |
out_of_lifetime`, source proof IDs/digest, first discovery UTC, last verification UTC, counts
and reason. List eligible-symbol exclusions by fold and arm. No silent fill or substitution.
Adjacent intervals may coalesce within one audit when states/proof policies match and their
counts and proof commitments remain verifiable. Different audit IDs remain immutable.

Only committed, aligned, structurally valid `COMPLETE` trade bars with required provenance clear
a hole. Extraction keeps the scoped trade quality rows before applying COMPLETE-only
replay admission so that missing and unqualified bars can be counted independently.
Native mark coverage uses P1-A admission rules. Separately inventory exact settled
funding schedules, actual rates, conflict/Special evidence, and estimated price provenance.
Never count an estimated price as an exact price or a compatibility funding value as an
exact rate. Expected schedule comes from proved evidence. F06 and prospective visibility
qualification require their own empirical evidence. Source conflicts and missing required
features stay visible. A repair clears only its proved range in a new audit. Duplicate
operational notices cannot manufacture coverage. Bounded diagnostics keep reason totals and
the first 20 examples per reason, even when an audit fails.

## 5. F12 snapshot format and consistency

| Option | Advantages and constraints |
| --- | --- |
| PostgreSQL transaction or exported snapshot alone | Gives a consistent current view, with existing identity and transaction semantics. Needs live connections for the transaction lifetime, cannot reopen archived inputs after commit, and must have strict lifetime limits. Use as the extraction mechanism. [Repeatable Read](https://www.postgresql.org/docs/18/transaction-iso.html#XACT-REPEATABLE-READ) |
| CSV | Portable and easy to inspect. Nested evidence, null versus empty string, normalized types and quoting require companion schema and round-trip rules for many streams. Existing report CSV stays compatible. |
| SQLite bundle | Typed indexed reads and single-file distribution. A whole-file digest depends on storage layout, writer version and maintenance; content-level identity would still need canonical row framing. Use stdlib SQLite for the mutable local registry only. |
| Arrow/Parquet | Typed columnar projections and compression suit larger scans. Require an extra runtime dependency and writer/options protocol for deterministic bytes and bounded decompression. Evaluate later if measured limits justify it. [Parquet format](https://parquet.apache.org/docs/file-format/) |
| Sharded canonical JSON Lines | Explicit nulls and evidence records, bounded line streaming, exact checksums and reviewable without a new dependency. Larger files and sequential decoding are acceptable only if the resource fixtures pass. **Proposed v1 retention format.** |

`daevai.research.snapshot.v1` uses UTF-8, no BOM, LF after every object, no blank lines and no
compression. Use the repository canonical JSON encoder convention (sorted keys, compact
separators, no non-finite literals) and pin implementation/runtime. Numeric fields are typed
in a versioned schema. Financial and feature inputs that the current engine receives as
binary64 round-trip to the identical bit pattern after normalization, including the engine's
existing signed-zero convention where it applies. Preserve exact source decimal values as
canonical decimal strings when source precision is needed, and specify typed conversion to
the replay projection. Integers and booleans are distinct. Duplicate keys, unknown fields,
invalid UTF-8, noncanonical lines, ordering violations, mismatches and unknown versions fail.
Use explicit null with reason for missing evidence. This is a project codec using JSON syntax.
[JSON syntax](https://www.rfc-editor.org/rfc/rfc8259.html)

Each line is `{"v":[...]}`, with ordered fields selected by its pinned family schema. The common
header is `market_id:int, event_key_ms:int, kind_id:int, record_id:str, observed_ms:int|null,
received_ms:int|null, available_ms:int|null, availability_ref:str|null`. Market and kind IDs
are zero-based indices of ordered, typed manifest dictionaries. A family schema declares the
rest of each row. Missing evidence and unsupported optional columns use explicit null with a
typed reason in the family extension. Source/network/scope are bound by the manifest and
validated against the adapter. Evidence used in P1-C reproduces its original ID, clocks,
reference and payload.

Partition v1 by authorization segment, family and consecutive 7-day UTC buckets anchored
at Unix epoch. Split a bucket at a grant or protection boundary and before a hard shard cap.
Use generated names and canonical manifest order by segment, family, time bucket and part.
Within a family order by `(event_key_ms, symbol UTF-8, timeframe_width, record_type,
available_ms with null first, record_id UTF-8, canonical_payload_bytes)`. Validate unique
logical versions using family identity rules. Bytes-equal copies deduplicate; distinct proved
conflicts and revisions stay present for the applicable resolver. Each family declares its
event key, so candle and mark use open, funding uses due, and lifetime/quality/metadata
evidence uses its evidence event. Build a private availability index over verified references
when necessary for P1-C delivery, ordered by `(market, stream_family, available_ms, record_id,
event_key_ms, shard_ordinal, row_offset)`. Stream a checked cursor to existing cutoffs. Every
pointer must refer to a verified row in the same lease. Cap the spill index at 512 MiB on
the private research volume and reserve temporary storage before source opens. Unavailable
historic versions have no eligible index entry in the strictly qualified feature adapter.

Required families and projections follow the registration. An explicit supported absence
must have a reason and cannot pass a dependent qualification gate.

| Family | Required retained fields |
| --- | --- |
| Trade and mark | Symbol and timeframe, interval, OHLC, and for trade base and quote volume, nullable taker-buy volumes, count, completeness, contributing counts, provenance and recovery metadata. Record per-version evidence and native mark-source proof where applicable. |
| Funding | Due/settlement/rate, scheduled coverage, scope and source, rate/price provenance, actual and estimated price inputs, conflict/Special facts and version lineage. Include exact registered padding. |
| Universe and quality | Instrument type/source, listing, delivery and generation, eligibility facts and their applicable clocks, all consumed quality/gap evidence, exclusions, retained summary and closed-data watermark. |
| Evidence clocks | Stable record ID, event, observation, receipt and consumer-visible times or explicit null/absence, source reference, source revision/lineage, availability policy and any documented uncertainty. Indicate as-of eligibility conservatively, with actual verified P1-C envelope fields. |

One bounded read-only, repeatable-read PostgreSQL transaction on a verified TCP endpoint captures
all selected DB families, including eligible metadata and proof records, and calculates counts
and coverage from that same view. Set isolation before the first data statement, use explicit
SQL columns and ordered keyset pagination or one bounded cursor, and forbid unbounded/extra
sentinel reads beyond the authorized predicate. Optional-table absence can be classified inside
a savepoint only where the declared policy allows it. Required absence is explicit. A
non-database proof bundle may be combined only if independently immutable, pinned, scoped,
and verified before use. No second mutable source or mixed transactions in one snapshot.
Synthetic sources implement the same bounded session contract. Extraction rollback or query
failure discards staged output.

`snapshot-manifest.json` contains format and family schema versions, snapshot ID/content digest,
extraction UTC, source and source/schema revisions, authorization and scope pins, source
evidence class, normalized window and watermark, family inventory, shard lengths, counts,
min/max keys and SHA-256 digests, the coverage report digest, parent if any, and
codec/runtime identity. Compute the content ID from canonical format/schema, source, scope,
family order and shard descriptors/digests, excluding extraction UTC, paths and derived IDs.
Bind the full manifest digest separately in the approved registry. Changing an input byte
changes its bundle commitment. SHA-256 checks integrity against trusted pins. It does not
prove who approved or sourced the evidence. No credentials, URLs with secrets or raw host
configuration in artifacts. DB identity evidence uses the approved redacted source ID.

Stage in a fresh same-volume private directory, write and flush validated shards and coverage,
validate caps and the entire inventory, then flush manifest last and atomically publish under a
fresh ID with no overwrite. Ignore incomplete staging directories. On replay, resolve the
owner-pinned manifest first, verify each selected shard's bounds and hash before dispatching
any feature/strategy callbacks, validate row count, ordering and content in bounded passes,
and use trusted immutable file handles or a private verified copy throughout consumption.
Missing/corrupt input is an integrity error with no DB fallback. The registry controls access
and retention. Retain approved bundles, failed attempt evidence and run artifacts on an
owner-managed local research volume through review and any registered retention horizon.
Actual retention period, quota and archival owner require approval. Protect embargoed bundles
and raw audit logs with owner-only ACLs; record any approved deletion as a tombstone, with pins
and decision record preserved. Raw data does not enter Git.

## 6. Registration and trial accounting

Version `daevai.research.registration.v1` uses strict JSON. It carries the fields in protocol
12 §3 plus typed groups below. Canonical content is committed before results. An approved
record is immutable. Amendments have a new digest with parent, reason and UTC. Changing a
hypothesis, budget, endpoint or stopping rule after seeing results creates a new exploratory
registration. A consumed holdout cannot be used for selection or a new registration.

| Group | Required content |
| --- | --- |
| Identity and authority | Experiment ID, protocol version, study question/null, stage, registered UTC, owner approval reference, independent reviewer, authorization and dataset/scope pins, evidence class, development cutoff. |
| Replay and comparison | Source/code and dependency lock, declared 4h horizon, as-of eligibility and coverage thresholds, actual market set policy, decisions and lag, required feature mask and manifest, label/availability and terminal convention, artifact factories and exact controls, capital/risk/sizing/exits, cost scenarios and source evidence. |
| Plan and budgets | Explicit fold boundaries and purge/embargo, optional nested development selection and calibration, search space, selection/tie rule, registered seeds, caps on candidate configurations, fits, evaluations and infrastructure retries, per-run hard limits, stopping deadline and approved retention. |
| Inference | Fixed return endpoint and unit, economically material improvement, mandatory comparisons and family IDs, alpha and power target, block lengths and support, MDE floor and method, control generators, counts and criteria, cost and risk thresholds, missingness/coverage policy. |
| Freeze and release | Separate `freeze.v1` with hashes of selected candidate, full registered rules, evaluation code, source/grant, access policy, proof of unseen period, dates, planned sample, release fields, and signed-off decision reference. Separate synthesis/frozen artifacts are allowed only as pinned data. |

Registry semantics use local stdlib SQLite with foreign keys, unique IDs, atomic write
transactions, durable commit settings, bounded wait and restart tests. Prefer an append-only
application ledger of transitions over editable statuses. Separate immutable canonical
registration bytes and generated metadata. SQLite is local to the coordinator and contains
no market rows. Atomically reserve configuration/fit/evaluation units before execution,
record attempt intent, then close every attempt with status. Budget covers manual candidates,
seeds and feature subsets used for selection, folds, fits/calibrations and scored cost/arm
replays as declared. A fixed baseline or formal placebo is tagged control, accounted
separately from candidate selection, and still consumes its registered control budget and
hard caps. No refund for result-exposing attempts. A verified infrastructure failure can retry
within its separate cap only before any result is exposed. Failed, abandoned, rejected and
crashed attempts remain in history. Treatment of an uncertain recovered attempt is conservative.
No automatic search starts from a registration file.

## 7. Chronology, replay and labels

Use at least three disjoint chronological validation windows in UTC. Every fold registers
`train=[T0,T1)`, `calibrate=[C0,C1)` when needed, and `validate=[V0,V1)`, with
`T1 <= C0 < C1 <= V0` or `T1 <= V0` without calibration. Validation windows cannot overlap.
Expanding or rolling training is frozen, including which prior validation history can
qualify for a later development fold. Group same decision timestamp across all symbols
before membership. No cross-fold carry of replay cash, positions, pending orders or mutable
strategy state. Warmup may feed admitted earlier bars to a fresh strategy, with no fills,
fit, use of labels, or booked returns before the trading boundary. Validation selection is
development-only. If selection tunes against validation, use chronological inner folds or an
explicit independent evaluation after that choice. Fit transformations and thresholds using
training only, with calibration on a separate admitted slice and frozen parameters before
validation. Hook inputs are constrained to their typed slice and are audited.

For a labelled decision with decision time `d`, execution or first relevant observation
`e >= d`, exclusive economic endpoint `h`, and actual consumer-visible outcome
`a >= h` in the identity/receipt contract, the conservative footprint for membership is
`[d, h)` plus an availability test. If an intrabar event has uncertain timing, use the end of
its bar as `h`; do not infer a precise exit time. A row is eligible only when its decision
belongs to the split, its full footprint fits in that split, and its label is visible by
the corresponding fit/calibration cutoff. Define distinct inclusive-clock equality and
half-open sample-membership tests. A label can end exactly at a split end if availability
is proven by the inclusive cutoff. Reject missing/unresolved availability, unresolved out-of-scope
tails and ambiguous labels under their registered policy. Preserve raw outcome, execution
clock and net R. A target-before-stop label and timeout-negative convention only apply
under a registered definition using existing replay semantics. Terminal boundary closure
does not manufacture a resolved strategy label.

Embargo `E` is an explicit nonnegative multiple of 4h, justified using maximum holding,
label delay and dependence in development. Exclude decisions in `[B,B+E)` immediately
after a previous train/calibration endpoint before the next scored or fitted split.
Also bar post-validation decisions `[V1,V1+E)` from later fitted samples when that fold
enters the training history. Purge label footprints intersecting embargo or crossing the
admitted partition. Register exact exclusions and counts. An unbounded strategy horizon
requires a frozen censoring or finite maximum research label rule; an unknown tail cannot be
assumed zero. Scope padding for any allowed tail must be authorized before reading. Warmup
features may use prior causally known information across embargo, while embargoed decisions,
labels and PnL are excluded from the affected split.

Use a fresh `Backtester` and strategy per arm/fold, common eligible market scope, same
cash, leverage, sizing, position caps, target/stop/expiry semantics and execution priority.
Initial 4h EMA reference keeps EMA 12/26, ATR stop/target and expiry identity pinned to the
existing control implementation. Take-all consumes the same preregistered valid intent cohort
before candidate selection, in deterministic engine order, with the same risk/capacity gates.
If there is no predeclared common cohort, leave the comparison unavailable. No-trade holds
matched capital in cash and emits zero return each aligned period. Report abstentions and
skipped opportunities. Freeze whether each arm needs a given feature; enforce required-feature
mask before intent generation. Distinguish optional data absence from an unavailable required
input. If a market fails required shared replay coverage, the registered policy applies the
same exclusion across arms or declares insufficient.

The positive lag contract must fit the existing bar engine. Synthetic zero lag can release
an eligible close-time intent at that same grid boundary for the engine's next-open rule.
For a positive lag, schedule the admitted decision at the first 4h close boundary at or
after the proved decision cutoff. Only the earlier sealed inputs and their authorized
lagged decisions reach the strategy. The engine may fill at the open following that release
bar, which starts at that release boundary. Record decision, release, fill and skipped
times. Never backdate a fill to an earlier open or reselect an intent from later information.
If a reference or strategy contract cannot be replayed with this timing and shared risk rules,
mark it unavailable and review the adapter before accepting the comparison. Existing
unregistered backtest/paper timing stays unchanged.

Every validation fold starts flat with the same equity and ends at its exclusive end
timestamp. Include the normal terminal close and its fees/funding in the last period;
drop pending intents with no allowed next bar. Record terminal count, PnL and a predefined
max fraction or sensitivity before qualification. Hold to the original repeatable evaluation
cutoff. Unavailable periods, liquidation/capital failure, and nonpositive return denominators
receive explicit statuses. A valid, supported no-fill fold has zeros and zero trades.

## 8. Economic endpoint, inference and power

For each complete 4h period ending at `t` use net portfolio return
`r_t = E_t/E_(t-1) - 1` on verified matched equity clocks, with initial equity as the first
denominator. Cash periods are retained. Duplicate, missing, contradictory interval clocks
or nonpositive equity invalidate the affected required comparison with an explicit reason.
No timestamp inner join that silently drops a gap. The primary endpoint is mean paired
4h net return difference `D_t = r_candidate,t - r_control,t`, with the registered economically
material improvement `delta > 0`, measured as a return fraction per 4h. Record both arms,
raw and adjusted estimates, compounding and terminal treatment by fold. Fold summaries use
their own start capital. Aggregate matched period returns with period weighting, while
preserving fold boundaries for resampling. Compute compounded scenario return separately
from the primary mean. Report net expectancy, net R, drawdown, PF, Sharpe, exposure, turnover,
concentration and support as secondary diagnostics. Zero variance Sharpe or undefined PF
uses null with reason. No independent per-trade or per-symbol significance count.

**Paired moving-block bootstrap.** Freeze primary block length `L`, smaller or larger
sensitivity lengths, period count and `B` before evaluating. Use contiguous whole portfolio
rows, all arms on the same selected indices. Within each evaluation fold (or the sole
prospective segment) choose starts uniformly from `0..n_fold-L` with replacement, concatenate
until `n_fold` rows and trim the final block. Never cross fold boundaries, calendar gaps,
or wrap. Preserve original segment weights. For the one-sided null of no positive mean
difference, center the bootstrap mean at its exact conditional sampling expectation.
For each fold with `q,r = divmod(n_fold,L)`, use
`(q * avg(sum(full_block)) + avg(sum(first_r_items_of_block)))/n_fold` over all admissible
starts, with the residual term zero when `r=0`. Subtract the period-weighted sum of those
expectations from each bootstrap estimate. Edge periods and truncated blocks otherwise
have unequal selection weights. Use
`p=(1+count(centered_stat* >= observed_mean))/(B+1)`. Compute a basic one-sided lower bound
`observed_mean - q_(1-alpha/m)(centered_stat*)`, with sorted rank
`ceil((B+1)*(1-alpha/m))`, and symmetric upper-tail counterpart with negative centered
replicates. An out-of-range rank or p-value granularity inconsistent with the smallest
planned threshold yields INSUFFICIENT. Percentile portfolio drawdown/loss summaries are
descriptive and use jointly sampled paths, with fold boundaries retained. No asymptotic
claim on a single short or structurally unstable segment. [Moving-block bootstrap](https://doi.org/10.1214/aos/1176347265)

Proposed minimum support is four full blocks per fold/segment, at least 20 pooled blocks,
and an approved variance/stationarity plausibility assessment on development. All predeclared
primary/sensitivity lengths must have support. If the primary pass direction or significance
fails to survive a binding sensitivity length, report INSUFFICIENT with results. Pin binary64
and existing NumPy PCG64, derive independent streams by a typed hash of master seed, registered
domain and replicate ID, then record seed schedule and runtime version. Use the same random
indices across arms and hypotheses for that segment. Retain exact small index fixtures and
run digests. A block bootstrap is an approximation under dependence/stability assumptions.
Adequacy and successful controls are independent gates.

**Family.** Register every selectable candidate/endpoint/control/cost claim. Proposed initial
family is one candidate, one endpoint, no-trade/EMA/take-all comparisons at base and 1.5×,
`m=6`. Apply Holm at registered family-wise alpha (default proposal 0.05). Sort by
`(raw_p, hypothesis_id)`, compute adjusted p-values as the capped cumulative maximum of
`(m-rank+1)*raw_p`, with one-based ranks. Declare required comparisons missing as
INSUFFICIENT and keep the frozen family size; no silently shortened family. Use conservative
one-sided Bonferroni lower bounds at `alpha/m` for simultaneous cost-stressed gate evidence.
Any independently selectable claim from an extra endpoint, scenario or sensitivity must
enter the registered family before access. Sensitivities used solely as mandatory vetoes
cannot create a success claim. [Holm procedure](https://www.ime.usp.br/~abe/lista/pdf4R8xPVzCnX.pdf#page=2)

**Power plan.** Estimate variance and design effect from authorized development portfolio
differences only for every binding comparison and length. With contiguous segment-mean
detrended deviations, compute pooled autocovariances `gamma_j` using denominator total
periods; omit cross-segment products. Use
`V = gamma_0 + 2*sum((1-j/L)*gamma_j for j=1..L-1)`,
`V_plan = max(gamma_0, V)`. Positive finite `gamma_0,V_plan` and supported blocks are
required. Let `n_eff = n*gamma_0/V_plan`, bounded above by `n`. With one-sided conservative
`alpha/m` and planned power `pwr`, approximate
`MDE = (z_(1-alpha/m) + z_pwr)*sqrt(V_plan/n)`.
Compute required `n = ceil(V_plan*((z_(1-alpha/m)+z_pwr)/delta)^2)` and increase it to the
strict block/support minima. Use the largest supported binding requirement, a conservative
registered period-retention assumption, six scheduled periods per UTC day and exact half-open
grid boundaries to compute earliest attainable end. Record both scheduled and usable counts.
If the fixed deadline cannot support the material effect under that plan, flag underpowered
before freeze. Register a justified conservatism and check method on synthetic injected edge
controls. The asymptotic planning approximation cannot guarantee realized power. Holdout
observations can invalidate support, but cannot change the approved power, cutoff or deadline.

## 9. Placebo controls and execution stress

Before any confirmatory E01–E04 access, require a retained development/synthetic control
record for the exact pipeline version: fixed features/labels, folds, replay and inference.
Each control uses independently derived replication seeds and the same attempt logging.

| Control | Proposed test contract |
| --- | --- |
| Random entry | Sample predeclared feasible ordered opportunities within fold/symbol/side strata, preserving intent counts, sizing rules, funding and fees. Replay with shared risk/capacity. Publish requested and realized fill frequency. Do not redraw because of realized PnL. An unsupported or mismatched frequency under the preregistered tolerance invalidates the placebo. |
| Block-permuted labels | Permute full disjoint label time blocks jointly across all symbols inside each admitted chronological split, with a pinned tail policy and seed. Preserve within-block structure and availability masks; never exchange labels across split/cutoff. No empirical label refit on holdout. |
| Synthetic no edge and known edge | Generate seeded autocorrelated portfolio-scale noise, shared cross-symbol shocks, realistic missingness and cash periods, then inject a predeclared controllable MDE-sized net effect under a fixed opportunity path. Exercise the same workflow and separately verify the exact injected effect with an independent oracle. |

For each null family, record total replicates, invalid/insufficient and false successes;
count false success as any family rejection that would yield a positive claim. Proposed
screen is at least 400 independent replications, empirical false-success rate `<= alpha`,
and one-sided 95% exact binomial upper bound `<= alpha+0.025`. Require all scheduled
replications to reach the registered supported-control endpoint or block confirmation.
For injected edge require observed detection `>=` planned power (proposed 0.80) and a
one-sided 95% exact lower bound at least planned power minus a registered Monte Carlo
allowance (proposed ≤0.05). Use preregistered counts and binomial tail
inversion, with no sequential search for a passing seed or replication count. A failed
control blocks the programme pending correction and a new documented verification.
[Exact binomial limits](https://www.itl.nist.gov/div898/software/dataplot/refman2/auxillar/exacbici.htm)

**Costs.** Run a new portfolio replay for each cost arm because fill price, sizing,
capacity and downstream exposure can change. Base and 1.5× are binding; propose 2× as
reported sensitivity. Multiply registered maker and taker fees and adverse slippage by
the factor, and keep exact funding rates/settlement conventions, leverage, margin and
liquidation fees fixed in the primary fee/slippage stress. Record which costs are changed
and conventional cases (including maker takes and liquidation). If a separate registered
liquidation-fee, funding price, latency, gap/liquidity or margin sensitivity is required,
identify its methodology, inputs and financial projections. Unsupported sensitivities
stay explicit, and binding unsupported scenarios block qualification. Reuse P1-A conservative
mark trigger and settlement price disclosure and P1-B accounting. Never synthesize an
exact price. Present estimated settlement-price counts/amounts, disclosed scope exclusions
and the separately frozen tolerance/sensitivity guard. Do not deduct slippage again
from executed PnL. Trade compatibility is an explicitly labelled historical control, with
zero mark-file/row reads. Strict research requires qualified native mark and exact funding
rates. Use identical qualified windows and cost assumptions across comparable controls.

## 10. Failure, artifacts and reproducibility

| State | Meaning and durable output |
| --- | --- |
| `REJECTED` | Invalid contract, authorization, grant, budget, path, or pin before eligible execution. Write a bounded non-sensitive reason and counters permitted by the policy. No feature, strategy, fit or protected callbacks after rejection. Examples `scope_denied`, `protected_overlap`, `grant_consumed`, `budget_exhausted`. |
| `ERROR` | Missing/corrupt or substituted retained bytes, inconsistent source response, statement/wall/RSS cap, or failed execution/publication. Record bounded typed reason, lifecycle and actual counts. Preserve approved prior output. No complete dataset/results manifest for partial output. |
| `INSUFFICIENT` | Valid planned/replayed scope with inadequate qualified history, labels, support, proof, power, comparison or controls. Express reason and unavailable fields. A pre-freeze known blocker can have zero eligible runs. Never fill gaps or shrink a fixed evaluation to salvage the result. |
| `RECORDED` | Completed synthetic or development evidence, including explicitly non-confirmatory exploratory results. Retain metrics and limitations. |
| `PASS` / `FAIL` | Available only through a valid frozen confirmation. PASS requires all mandatory comparisons at both binding cost scenarios, family rejection and positive simultaneous lower bounds, observed effect at least the economic threshold and adequate planned/realized support, no veto, and all risk/coverage gates. FAIL records a registered risk veto on otherwise evaluable data or adverse economics (simultaneous upper bound at most zero with absolute adverse estimate at least MDE); unsupported or subdetectable effects are INSUFFICIENT. Outcomes stay gated by all registered evidence/quality controls. |

Scheduled-but-unstarted, abandoned and interrupted attempt states stay visible in ledger.
Missing authorized input is distinguished from changed/corrupt input and from verified empty,
untraded cash. Integrity/hard-limit failures invalidate the whole attempt; an expected
qualification exclusion stays local until a registered coverage/support gate fails.
Capture denied accesses or known contamination separately. A lost protected-read count cannot
be represented as zero. Failure records include at most 20 bounded examples per reason and
no raw prices/labels/identities from undisclosed scope. Owner review applies to any final
decision. No automatic promotion.

Publish a new `run-manifest.json` (research schema v1) with registration, parent, exact code
revision and dependency hashes, config/profile and feature registry, snapshot/content/scope
pins, fold and trial IDs with times/seeds/limits, actual evidence class and scopes, statuses
and complete artifact inventory (name, bytes, hash). Existing per-replay manifest v3 and
P1-B opt-in v1 sidecars retain schema and financial semantics. Retain admitted membership
and exclusions, fold metrics, paired 4h equity/returns, trades and optional attribution,
cost/price sensitivity, `coverage.json`, inference/power/placebo details, authorized ledger
and access references, and a decision record including actual validations and unresolved
gates. Do not publish partial collateral as complete. Internal manifest writes and outer
publication are manifest-last inside fresh output directories. Keep diagnostic sidecar
isolation when base publication is still valid under the registered requirements.

Given same authorized data, config, runtime, code and seeds, independent development
replay reproduces canonical financial projections, statistical values, membership, ordering,
deterministic report digests and decisions. Operational envelopes (new run IDs, UTC,
host/path, timing, attempted access) stay recorded separately and are excluded only from
the reproducibility projection. Pin the projection schema. Compare canonical bytes on the
same pinned runtime, with explicit numerical comparison tolerances for independently written
oracles. Cross-runtime compatibility must be measured before claiming it. Protected
provenance verification can check authorized evidence and digests without new raw access.

## 11. Proposed v1 resource limits

Enforce absolute caps as well as per-registration narrower budgets before resource
acquisition. A worker runs one fold/control/cost arm at a time and releases it before the
next. Charge aggregate decoded rows and actual fits/evaluations to prevent repeated
small work from bypassing whole-run caps. Research host only, with no shared live collector
workload. Fail explicitly when a compliant run cannot fit. These are proposed gates.

| Surface | Limit and verification |
| --- | --- |
| Read envelope | One source connection and active cursor per export, pages at most 4,096 rows, one 30 s statement timeout and 180 s snapshot transaction/export deadline. Enforce wall time independently of per-statement timeout. Preflight market/padded bounds and deadline; no concurrent export using the same coordinator. |
| Snapshot | At most 519 markets, 2,190 decision periods per snapshot and 4,000,000 normalized records including padding. ≤1 GiB total bundle, ≤16 MiB and 65,536 rows per shard, ≤16 KiB per record and ≤8 MiB manifest. Approved warmup ≤256 bars and funding padding ≤7 days; verify stricter source requirements before reading. Reject overflow on decoded bytes and row counts, even with a forged small descriptor. Free capacity must cover both staging and published quota; check before extraction. |
| Coverage and replay | Audit is streaming with bounded per-market state and counters. Cap retained intervals at 250,000, with overflow a typed failure. At most 250,000 combined trade+mark bars materialized per arm (including warmup), 2 GiB RSS for the isolated worker and 180 s per arm. Test a limit-edge replay at 57 markets × 2,190 bars × two domains = 249,660 without warmup, and a larger metadata-only planning/audit workload. Scope that cannot fit a single scored joint portfolio is unsupported; never split the portfolio into independent shards for inference. |
| Registry and inference | ≤1 MiB registration and ≤4 KiB per diagnostic example, 3–12 folds, at most 48 named family hypotheses, 3 block lengths, 999–9,999 bootstrap draws subject to the resolution check, and ≤1 billion total resampled period-column contributions per inference run. No oversized dense tensor. Cap engineering control replicates at 2,000 per control and preflight whole-programme replay budget. Actual candidate/control budgets require registration and cannot be inferred from maxima. |
| Qualification workloads | Synthetic representative export/verify and coverage for 519 markets across 2,190 periods with two candle domains and bounded evidence, fit within 1 GiB bundle, 2 GiB RSS and 180 s export envelope. Synthetic two-domain replay at the arm cap, a 3-fold paired inference fixture with B=4,999 and six hypotheses, and a 400-replication small seeded placebo programme. Inference fixture ≤60 s and ≤512 MiB peak worker RSS. Run a timeout/overflow matrix and identical-input reprobe. Report raw timings/RSS/bytes, source/runtime, cold and warm runs, and any interruption. |

The snapshot and per-arm caps are intentionally distinct. A complete broad coverage inventory
can exceed the largest joint portfolio workload the legacy in-memory engine can replay.
Record that limitation and stop at the hard cap. If measurements require changes to format
or budget, return the failed evidence for owner approval before amending the contract.

## 12. Owner decisions and implementation order

The implementation depends on accepted P0-A COMPLETE/continuity and P0-C settlement semantics,
P0-D replay fingerprints, P1-A native mark qualification, P1-B accounting and P1-C evidence
contracts. Use existing Python/SQLAlchemy/PostgreSQL tooling, NumPy already declared in the
repository, and stdlib JSON, file I/O and SQLite. Real qualified research further depends on
authorized point-in-time universe and consumer visibility evidence, F06 strict venue history
and an approved local research host. A snapshot and successful synthetic tests leave those
data dependencies open.

| Decision | Proposed approval and open choices |
| --- | --- |
| D1 · F07 | Approve durable snapshot-bound coverage audit over an operational inventory. Owner confirms evidence/review scope, review retention and acceptable coverage/exclusion thresholds per later experiment. |
| D2 · F12 | Approve bounded repeatable-read extraction and canonical sharded JSON Lines, retention and quota gates, and no new dependency. Owner establishes authorized development source, trust roots and retention horizon. |
| D3 · Holdout | Approve pre-read gate, separate credentials/files, fail-closed one-shot registry, prospective feature provenance class and provenance-only review. Owner designates policy operator, access/release reviewer and separate study approval. Freeze dates, candidate and access remain unset. |
| D4 · Replay and splits | Approve 4h, shared Backtester, lag release rule, half-open purged/embargoed folds and flat terminal convention. Justify real lag, label policy, intent cohort, expiry and eligibility per registration. Do not change the 1h paper control. |
| D5 · Statistics | Approve paired moving-block design, family/interval adjustments, development-only power planning and placebo gates. Actual alpha, economic effect, sample, block lengths, power, prior evidence and candidate/control budgets require registration. |
| D6 · Costs and qualification | Approve full-path 1.5× stress, proposed 2× sensitivity, matched controls and estimated-price disclosure. Register binding price/coverage/risk tolerances and contingencies before any experiment. |
| D7 · Compatibility and resources | Approve caps, synthetic and authorized development engineering evidence, separate research manifest and acceptance gates. A material architecture, dependency, budget or financial behavior change requires a revised approval. |

After independent review and explicit owner approval, pin this specification and the baseline.
Retain independent oracles and failing assertions first. Implement registry/access and bounded
coverage/snapshots, then folds and a frozen replay adapter, then inference/controls/reporting.
Run all planned acceptance scenarios, regression/PostgreSQL suites, frozen projections, prior
P1-C feature and resource checks for affected paths, and new resource gates. Report failures,
rejected attempts and exact revisions. See the [requirement-to-test plan](P1D_WALK_FORWARD_ROBUSTNESS_TRACEABILITY.md).
Preserve P0–P1-C and existing user entry points. Acceptance requires independent evidence review.
Real experiments, protected access, P1-E and all production work require later, separate approval.

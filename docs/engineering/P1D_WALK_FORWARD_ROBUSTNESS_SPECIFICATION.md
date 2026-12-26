# P1-D / W10 — Walk-forward runner and robustness

**2026-12-26 · Proposed for independent review and explicit owner approval**

Independent-review remediation R01–R05 is proposed against PR #26 head
`6fd140b7c7874f7384360cffa114c2439b52cc9b` and base
`803247334741b919ddedb011ec29e726bec4b1fa`. Review accepted the overall architecture in
principle. The amendments below and D1–D7 await independent re-review and explicit
owner approval. W10 implementation and acceptance tests remain unexecuted.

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
| Research engine 02 §§5–6, 9 and plan 11 W10 | `Backtester` owns the bar-clock portfolio, mark liquidation, strict funding and terminal closure. Both its warmup and normal branches pass materialized trade bars to the strategy callback. Its normal branch validates against the callback bar's close before queuing, and `_open` validates the open and slipped entry. The EMA control computes recursive EMA/ATR directly from OHLC. An unwrapped strategy can see later repairs despite a causal feature adapter. Use the two projections in §7. [Engine](../../backtest/engine.py) · [EMA](../../strategy/ema_cross.py) · [Intent validation](../../strategy/validate.py) · [CLI adapter](../../tools/run_backtest.py) · [Plan](11_RECONCILED_IMPLEMENTATION_PLAN.md) |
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
| `datasets.py`, `coverage.py` | `extract(lease, source, destination) -> SnapshotRef`, `open_snapshot(lease, pinned_ref) -> VerifiedSnapshot`, `audit(snapshot, policy) -> CoverageReport`. `SnapshotRef` binds acquisition ID, content ID and complete manifest digest. The approved source accepts bounded typed predicates. Retained loader validates only authorized shard envelopes. |
| `folds.py` | `plan_folds(registration, metadata) -> FoldPlan`, `admit_labels(plan, indexed_labels) -> SplitMembership`. Validate partitions and execution footprints before reads. Training/calibration see only admitted labels; record sample exclusions and their reasons. |
| `runner.py`, `replay.py` | `run_development(registration_id, trial_id, acquisition_id, out)`, `evaluate_frozen(freeze_id, out)`. Build `SealedDecisionInput` records from authorized P1-C evidence, and hand independently qualified execution bars and a release-only strategy bridge to `Backtester`. Use the P1-A verified mark-admission path. Any needed narrow internal extraction must preserve current callers and artifact projections. No `_run` bypass taking arbitrary unqualified marks. |
| `robustness.py`, `reports.py` | `plan_power(development_returns, spec)`, `infer(paired_returns, spec)`, `validate_controls(spec, synthetic_inputs)` and `publish(result, out)`. Consume aligned returns and retained replay artifacts. Publish experiment artifacts atomically with manifest last. |

Proposed CLI surface uses registry IDs and a fresh output directory. Only the trusted coordinator
may offer these commands. This is syntax for review, with placeholders and pending implementation.

```text
python -m research.runner plan --registration <registration-id>
python -m research.runner snapshot --grant <development-grant-id> --out <fresh-snapshot-directory>
python -m research.runner run-development --registration <registration-id> --trial <trial-id> --snapshot <acquisition-id> --out <fresh-run-directory>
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

### R05. Content, acquisition and manifest identities

| Identity | Exact commitment and role |
| --- | --- |
| `content_id` | SHA-256 of canonical `daevai.research.content.v1` descriptor. Include family schemas and codec version, source identity/network/schema and evidence class, normalized read footprint and watermark, market/kind dictionaries, ordered family/shard coordinates (segment, family, bucket, part), bounds, counts, byte lengths and raw shard digests. The normalized footprint includes the authorized effective data scope. Exclude grant instance ID, extraction time, runtime build, acquisition/parent ID, file path and audit ID/administrative time. An input revision, evidence-byte change, schema or scope change affects this commitment. Equal normalized bytes under the same descriptor give equal content IDs. |
| `acquisition_id` | A unique registry-issued ID reserved before source opening for that extraction attempt. Associate requester, grant and access event, UTC start/finish, effective authorized footprint, redacted source/runtime metadata, result state and optional parent. A new source read always gets a new ID, including an identical rerun. |
| `manifest_sha256` | SHA-256 of the exact canonical UTF-8 bytes of the complete `snapshot-manifest.json`, omitting any self-digest. It binds both identities, all content and operational fields above, artifact names/lengths/digests, embedded coverage report commitment, source and runtime revisions, authorization pin and optional exact parent reference. The trusted registry stores this digest separately. A different acquisition ID or time changes this digest even when content matches. |

V1 stores independent immutable bundles under acquisition IDs. Content IDs can be indexed for
integrity comparison and reporting. There is no byte deduplication, hard-link, content-address
lookup or access reuse between acquisitions. Count both copies against quota. Resolve the
exact `(acquisition_id, content_id, manifest_sha256)` and active lease before touching
its manifest or shards. Equal content confers no grant or right to inspect the other
acquisition's bytes, audit, lineage or access records. Integrity hashes verify against trusted
pins. Authority comes from independently approved registry/grant records. Keep credentials,
secret URLs and raw runtime configuration out of all artifacts.

A repair creates a new acquisition and a new content commitment when normalized rows change.
An approved child may name a parent's exact triple and a reason such as repair or re-acquisition;
parent references never inherit access. Preserve both generations of evidence. The original
coverage report is bound to the acquisition and content, and its artifact digest is inside the
manifest. Subsequent coverage audits receive new registry audit IDs and cite the exact acquired
manifest plus the audit policy. Compare coverage projections separately from discovery/check
times. Repeated audits leave the embedded report, older audit records and snapshot intact.
An independent registry binding attaches the initial audit to the final manifest digest,
avoiding a circular manifest/report link.

Stage in a fresh same-volume private directory. Write and flush validated shards and coverage,
validate caps and inventory, then write and flush the manifest last. Persist the expected
manifest digest in the publication journal before a no-clobber directory promotion under an
exclusive per-acquisition reservation. Only the registry's committed `published` entry is
visible to readers. Two distinct acquisitions can both publish equal content. Two workers
claiming one acquisition ID get one publication winner. A duplicate development completion
for an already published attempt can return the same reference after authorization and
bounded verification against the existing pin. A frozen attempt can disclose only metadata
authorized by its release policy on a duplicate request. It cannot reread protected payloads.
A different manifest, corrupt bytes or unexplained directory is a
typed integrity failure. Leave it untouched and inaccessible and log the collision. Never
overwrite an acquisition, manifest, shard or audit, even to repair corruption.

An interrupted development publication stays undiscoverable. With renewed authorization, the
coordinator may reconcile and complete that same journaled publication only if the original,
sealed staged/promoted bundle metadata and all pinned bytes verify under the original
attempt identity. Discard or quarantine incomplete private staging under retention rules.
Re-extraction uses a new acquisition ID. A crashed one-shot protected evaluation cannot
reopen raw bytes for reconciliation or retry under that freeze. Record incomplete status
using permitted journal metadata. On replay, resolve the owner-pinned manifest first, verify
each selected shard's bounds and hash before dispatching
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
| Replay and comparison | Source/code and dependency lock, declared 4h horizon, as-of eligibility and coverage thresholds, independently pinned decision and execution projections and version/adjudication cutoff, actual market set policy, decision lag and release boundary rule, required feature mask and manifest, label/availability and terminal convention, artifact factories and exact controls, capital/risk/sizing/exits, cost scenarios and source evidence. |
| Plan and budgets | Explicit fold boundaries and purge/embargo, optional nested development selection and calibration, search space, selection/tie rule, registered seeds, caps on candidate configurations, fits, evaluations and infrastructure retries, per-run hard limits, stopping deadline and approved retention. |
| Inference | Fixed return endpoint/units, economic thresholds, individual inferential alternatives and MDE/power targets, mandatory comparisons and family IDs, block lengths and support, outer control replication/error budgets, exact count gates and generators, cost and risk thresholds, missingness/coverage policy. Any optional joint power claim pins its own data-generating assumptions and target. |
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
strategy state. Warmup may feed earlier sealed decision inputs to a fresh strategy, with no fills,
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

### R01. Decision-time projection and execution/outcome projection

| Projection | Inputs, version policy and allowed consumers |
| --- | --- |
| Decision-time | For the current candle with close `C`, use its P1-C seal at `D=C+lag`, where `0<=lag<W`. Require qualified event and consumer availability at or before that fixed cutoff. Use the P1-C same-key resolver and lifetime/generation evidence for the selected raw OHLCV version as well as the sealed features and mask. Identical eligible histories drive raw OHLC, EMA/ATR and other strategy state, eligibility, ranking, and intent generation for candidate, EMA and take-all. The cash arm uses the same clock and has no intent. Transport or extraction clocks never extend historical eligibility. |
| Execution and outcomes | Use the same registered and pinned cutoff `A` for financial adjudication across comparable arms and costs. `A` is a fixed UTC evidence-as-of endpoint pinned with source, coverage and version policy. Within the authorized acquired data, use qualified trade, mark, funding and outcome evidence documented by `A`, with applicable family identity, attestation and revision chains. A later-corrected bar may inform realized financial replay or label accounting only when independently qualified by `A`, recorded in provenance and admitted by the frozen policy. Conflicting/unproved source versions cannot qualify. Latest-row output with no required adjudication evidence stays explicitly non-confirmatory or insufficient. P1-A mark trigger, financial sequencing and strict rate qualification, and P1-B diagnostics continue to run on this projection. Label availability is its actual evidence clock, so corrected labels cannot enter earlier fits. |

The adjudication cutoff remains inside the independently authorized evidence bounds. For
each execution key retain the one highest version in the admitted, evidenced supersession
chain at `A`. Collapse equivalent copies by earliest proved evidence time and stable ID.
If distinct admitted versions have no unique chain terminal or approved selection evidence,
classify the key as conflicting. Never choose by extraction order or fill from another source.
Preserve strict funding conflict and special-issue handling. An explicit later-adjudicated
version remains distinguishable in provenance from the version available at the decision.

At each P1-C seal, a narrow research-only observer of the **existing** selected input emits an
immutable `SealedDecisionInput(market, close_ms, cutoff_ms, selected_bar|null, feature_snapshot,
eligibility, evidence_ids, reason)`. It reuses the resolver's revision, lifetime and failure
decisions. It cannot pass a different copy chosen by a separate latest-row lookup. The observer
leaves existing feature manifests, snapshots, kernels and ordinary callers untouched. A
separate strategy worker receives only these records, its fixed configuration, and the
approved fit/calibration artifacts. No execution histories, current fills, PnL, release-time
bars or outcomes can feed back into this decision path. Execution coverage discovered later
may make the required common comparison insufficient. It cannot retroactively select the
strategy's as-of universe or alter an emitted intent. Scope/authentication failure denies or
aborts the affected evaluation before any unqualified payload can be consumed.

Replay decision inputs in availability/seal order for each registered stream, grouping a
same-cutoff cohort before selection. Equivalent duplicate deliveries collapse; an eligible
explicit supersession can replace an unsealed candle. Unresolved conflict, unavailable raw
OHLC, missing required features or unproved lifetime where required emit a named abstention.
A gap or generation break resets that market's affected state, with fresh verified rewarm and
no fill-forward. The EMA reference is exactly the existing implementation fed one selected
decision bar per usable slot, with the existing initialization, ATR rules and reset behavior;
its 1h paper configuration is untouched. Warmup runs this same sealed clock at each historic
slot, updates only eligible state and generates no executable order, fitting input or
outcome-dependent initialization. Missing warmup support or shared required coverage can
make the arm or fold INSUFFICIENT. Non-finite/malformed evidence follows the applicable P1-C
local or fatal semantics.

The ordinary P1-C late-candle rule still applies. A repair proven after that candle's
`C+lag` neither changes the sealed decision nor splices that old candle into later EMA/ATR
state in the same stream. It can affect a later decision only if its own key is then eligible
under the registered resolution rule, such as a **separately preregistered** later cutoff for
that candle with the repair visible by that cutoff. The comparison is a separate stream and
never replaces the original record. A supersession for a new current candle may qualify at
that new candle's seal. Later corrections retained solely for outcome adjudication cannot
rehydrate decision warmup or regenerate a past intent.

**Bridge to the existing engine.** The trusted replay coordinator supplies `Backtester`
the qualified execution projection and a release-only `Strategy.on_bar` bridge. On each
callback its only use of the engine's bar is `(symbol, open_time_ms)` to identify the slot.
The bridge advances a bounded causal decision cursor through complete cohorts due by that
release and yields an immutable prevalidated `TradeIntent` planned for that symbol and slot.
It passes no engine price object or outcome handle to the decision worker. Prevalidate the
intent with the existing validation helper against the **selected decision trade close**;
the EMA stop and target are derived from that close and causal ATR. Keep exact intent bytes
and reference price. The engine subsequently applies its unchanged queue-side validation
against the **execution release bar's trade close**, followed by its entry checks at the
**next trade open and slipped entry**. Any disagreement produces the applicable engine
rejection or skip. Do not reprice barriers, regenerate the intent, expose feedback, or bypass
the engine. Later qualified outcomes can change admission to the financial portfolio or its
ledger, while identical causal histories produce identical decision-intent bytes. The
bridge keeps the existing financial engine and its shared risk, position limits and priority.

**Release and boundary.** Use the first 4h grid close `R>=D` and never retry or move a missed
release to a later slot. For validation `[V0,V1)`, the bridge can return an executable
intent only when `D` belongs to the trading split and `V0+W<=R<V1`. The callback for the bar
closing at `V0` has open `V0-W`, so the existing warmup branch discards its returned value.
At zero lag the eligible decision at `D=V0` therefore updates state only, with
`fold_start_warmup_only` recorded. First possible release and entry are `V0+W`. At positive
lag, evidence for the candle closing at `V0` may seal at `V0+lag` and release at `V0+W`, if
all decision and warmup evidence qualifies. The next executable bar opens at that release
boundary. A release at the exclusive end has no in-scope next bar. Record decision cutoff,
planned release, actual queue/fill or reason for suppression, and both decision and financial
reference domains. This convention applies identically across arms. A strategy that cannot
work within it is unavailable for that comparison.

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
4h net return difference `D_t = r_candidate,t - r_control,t`, measured as a return fraction
per 4h. Record both arms,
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

### R03. Inferential power and economic qualification

| Quantity | Registered meaning |
| --- | --- |
| `theta_j`, `H0_j: theta_j<=0` | True mean paired net return difference for binding comparison `j` and its one-sided statistical null. Holm operates on the registered family of these comparisons. |
| `theta_alt_j>0` | Alternative true effect fixed for planning or for an inferential known-edge control. Measure the effect on the same net endpoint and scenario. |
| `MDE_j(n)`, `pwr_j` | Planning approximation to the alternative detectable at the registered per-comparison power. A known-edge inferential control records rejection of its designated false null after multiplicity, regardless of whether the estimated effect clears the economic threshold. |
| `delta_j>0` | Economically material 4h return difference. PASS requires the observed estimate to meet this floor, in addition to the existing statistical and qualification gates. |
| `P_qual(theta_vector, assumptions)` | Joint probability of satisfying all required statistical, economic, base/stressed cost, risk, support and data-quality conditions under a specified joint process. The default plan makes no numerical claim about this probability. |

**Power plan.** Estimate variance and design effect from authorized development portfolio
differences only for every binding comparison and length. With contiguous segment-mean
detrended deviations, compute pooled autocovariances `gamma_j` using denominator total
periods; omit cross-segment products. Use
`V = gamma_0 + 2*sum((1-j/L)*gamma_j for j=1..L-1)`,
`V_plan = max(gamma_0, V)`. Positive finite `gamma_0,V_plan` and supported blocks are
required. Let `n_eff = n*gamma_0/V_plan`, bounded above by `n`. With one-sided conservative
`alpha/m` and planned power `pwr_j`, approximate
`MDE_j = (z_(1-alpha/m) + z_pwr_j)*sqrt(V_plan_j/n)`.
For planning at `theta_alt_j=delta_j`, compute required
`n = ceil(V_plan_j*((z_(1-alpha/m)+z_pwr_j)/delta_j)^2)` and increase it to the
strict block/support minima. Use the largest supported binding requirement, a conservative
registered period-retention assumption, six scheduled periods per UTC day and exact half-open
grid boundaries to compute earliest attainable end. Record both scheduled and usable counts.
If the fixed deadline cannot support the material effect under that plan, flag underpowered
before freeze. The Bonferroni threshold is conservative for each binding comparison and the largest
sample requirement is a per-comparison plan across all gates. Neither gives 80% joint power for
six comparisons or for PASS. Register a justified conservatism and check with the inferential
known-edge control below. Holdout observations can invalidate support, but cannot change the
approved power, cutoff or deadline.

**Independent numerical example.** With `n=100`, `V_plan=0.000225`, `m=6`, `alpha=.05`
and `pwr=.80`, the Gaussian planning standard error is `.0015` and the conservative
one-sided rejection threshold is `.003590969700`. The per-comparison MDE is `.004853401550`.
With `delta=.005`, the normal illustration gives:

| True effect | Pr(reject at alpha/6) | Pr(estimate ≥ .005) |
| --- | --- | --- |
| 0 | .008333 | .000429 |
| .004 | .607453 | .252493 |
| .004853401550 (MDE) | .800000 | .461072 |
| .005 (economic floor) | .826225 | .500000 |
| .007 | .988477 | .908789 |

The columns use `Phi((theta-threshold)/SE)`, with separate thresholds and no assumption
of independence. At the economic floor a symmetric unbiased estimate clears it about half
the time. That single inequality bounds joint qualification from above. The figures
illustrate the planning approximation, not measured bootstrap power.

Three fixtures serve different purposes. Use an inferential synthetic alternative with
the designated binding effect at its registered MDE and all other hypotheses frozen, using
the complete inference family and ordinary Holm decisions. Check the threshold independently
with fixed estimates just below, exactly at, and just above `delta_j` and valid all-arm
evidence. For a strong full-gate fixture, supply an independently justified joint synthetic
alternative whose weakest cost-stressed comparison has margin above the economic and
statistical floors, with data/risk support separately proved. In the illustrative Gaussian
family, `theta_Q=.008590969700` in each binding arm gives materiality headroom
`z_(1-.05/6)*.0015` above `.005`. Each point-estimate gate holds with probability
`1-.05/6`. Their intersection has a union-bound lower bound of 95% under those marginals,
without assuming independent arms. In this toy model the statistical cutoff is below the
materiality cutoff and the other gates are fixed by construction. The W10 full-gate test uses
deterministic synthetic replay evidence, including failed stressed-arm and risk cases. Any
later empirical joint power claim needs a separately registered joint generator and gate
probability target. It does not alter the MDE or the inferential control.

## 9. Placebo controls and execution stress

Before any confirmatory E01–E04 access, require a retained development/synthetic control
record for the exact pipeline version: fixed features/labels, folds, replay and inference.
Each control uses independently derived replication seeds and the same attempt logging.

| Control | Proposed test contract |
| --- | --- |
| Random entry | Sample predeclared feasible ordered opportunities within fold/symbol/side strata, preserving intent counts, sizing rules, funding and fees. Replay with shared risk/capacity. Publish requested and realized fill frequency. Do not redraw because of realized PnL. An unsupported or mismatched frequency under the preregistered tolerance invalidates the placebo. |
| Block-permuted labels | Permute full disjoint label time blocks jointly across all symbols inside each admitted chronological split, with a pinned tail policy and seed. Preserve within-block structure and availability masks; never exchange labels across split/cutoff. No empirical label refit on holdout. |
| Synthetic no edge and known edge | Generate seeded autocorrelated portfolio-scale noise, shared cross-symbol shocks, realistic missingness and cash periods. A null generator contains no true positive comparison. Under a separately registered alternative, inject a known net effect for each designated binding comparison under fixed opportunity/cost assumptions. Verify the injected effect independently; count only its inferential rejection after Holm. |

### R02. Exact Monte Carlo acceptance proposal

**Owner approval required.** Protocol 12 §5A still requires that the empirical false-positive
rate does not exceed nominal alpha. At `alpha=.05`, a well-calibrated null with 400 independent
replications meets the literal `X<=20` rule only 55.9112% of the time. A true detection
probability of `.80` meets the literal `Y>=320` rule 52.9873% of the time. Additional
confidence-bound requirements cannot improve those probabilities. Propose replacing the
empirical-rate pass/fail rule with the prespecified operating characteristics below. Continue
to report the observed fractions and uncertainty without relabeling them as the nominal level.
Statistical significance still uses the frozen family-wise `alpha=.05`. A finite control can
screen against a specified degree of miscalibration. It cannot establish an exact true error rate.
Until approval, the existing protocol remains operative and this proposal cannot authorize
confirmation. [Proposed protocol amendment](12_RESEARCH_PREREGISTRATION_PROTOCOL.md#proposed-p1-d-placebo-amendment-awaiting-owner-approval)

Each registered control scenario uses independent identically generated replicates. Time
and cross-symbol dependence inside a replicate remain intact. For each of the three
complete-null generators (random entries, block-permuted labels and synthetic null), count
`X`, the number of replicates with at least one true null rejected in the registered family.
For each of six designated binding alternative scenarios, count `Y`, the number of
replicates in which that comparison's false null is rejected after Holm. These inferential
events are defined before economic, stress-survival and risk approval. Run both cost
scenarios with the full family inside each replicate, and retain the decision ledger and
all comparable evidence. Verify the null truth or designated alternative independently
for each generator. An invalid or incomplete replicate blocks the relevant control.

| Per-control criterion | Null false-rejection rate | Known-edge detection rate |
| --- | --- | --- |
| Acceptable true rate | `p<=.05` | `p>=.80` at the registered inferential alternative |
| Unacceptable true rate | `p>=.10` | `p<=.70` at that same alternative |
| Design error bounds | Pr(block acceptable) ≤ .008 and Pr(accept unacceptable) ≤ .025 | Same |
| Sample and exact acceptance rule | 600 valid planned replications, accept if `X<=44` | 600 valid planned replications, accept if `Y>=454` |
| Pr(accept) at acceptable boundary | .994892952852 at .05 | .995935506035 at .80 |
| Pr(accept) at intermediate rate | .477845218339 at .075 | .373378820701 at .75 |
| Pr(accept) at unacceptable boundary | .014581628261 at .10 | .001192844905 at .70 |
| Further examples | .999999965936 at .03 and .000122247796 at .12 | .000000011301 at .65 and .999999999196 at .85 |

Compute the probabilities with exact binomial sums, lower tail `Pr(X<=44)` and upper
tail `Pr(Y>=454)`. Monotonicity supplies the composite-rate bounds. At 400 replications
the null rule would require a cutoff at least 31 to meet the acceptable-pipeline blocking
bound and at most 28 to meet the unacceptable-pipeline acceptance bound. Thus 400 is
inadequate for this proposed design. The nine-screen programme has a union-bound
probability of statistically blocking an acceptable pipeline, with all replications valid, of at most
`3*.005107047148 + 6*.004064493965 = .039708105234` under the planned marginal assumptions.
It accepts a programme with at least one unacceptable screen with probability at most
`.014581628261` under the proposed design, because all screens must pass. These programme
bounds do not require independence between screens. Within each screen, fixed independent
replicates are required for the binomial model. A different alpha, set of binding comparisons,
acceptable/unacceptable rates or control family needs a preregistered exact design and risk
allocation before seeds are opened. The indifference bands carry no stronger promise.
[Binomial operating characteristics](https://www.itl.nist.gov/div898/handbook/pmc/section2/pmc232.htm)

Report observed counts/fractions and both one-sided 95% exact binomial endpoints from
tail inversion (Clopper–Pearson). At the acceptance cutoffs the null upper endpoint is
`.093289150314` and the detection lower endpoint is `.726112166310`. These descriptive
limits are not a second acceptance gate. `control_screen_not_met` blocks confirmation
and requires investigation. A prespecified stronger diagnosis may be recorded when a
one-sided lower bound for the null rate exceeds .10, or an upper bound for detection
is below .70, using `.05/9` one-sided tail error across the named directions. Report
the diagnosis independently of the admission decision and verify suspected causes with
a separate oracle. Missing, invalid, interrupted or non-comparable replications yield
`control_incomplete` and block confirmation. Preserve every planned seed, attempt,
reason, count and bound, including unfavorable runs. No seed shopping, replacement,
omission or opportunistic extension. A revised programme needs a new approved
registration with retained history. [Exact binomial limits](https://www.itl.nist.gov/div898/software/dataplot/refman2/auxillar/exacbici.htm)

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

R03 leaves these outcomes intact. An otherwise valid statistical rejection below economic
materiality, missing mandatory control comparison, insufficient joint support, or a
base-cost pass with only inconclusive stressed-cost evidence yields `INSUFFICIENT`.
An adequately supported adverse stressed or mandatory comparison meets `FAIL` only under
the existing simultaneous upper-bound and MDE rule. A registered risk veto on otherwise
evaluable data can yield `FAIL` despite positive economics. A complete control screening
run can be `RECORDED` with a failing result. Its failure or incompleteness blocks
confirmation as insufficient control evidence. An invalid request is still `REJECTED`
and an actual integrity, runtime or publication fault is still `ERROR`. Only a qualified
frozen study can reach `PASS` or an economic `FAIL`. Hypothetical frozen fixtures exercise
those transitions without changing the status of synthetic engineering evidence.

Scheduled-but-unstarted, abandoned and interrupted attempt states stay visible in ledger.
Missing authorized input is distinguished from changed/corrupt input and from verified empty,
untraded cash. Integrity/hard-limit failures invalidate the whole attempt; an expected
qualification exclusion stays local until a registered coverage/support gate fails.
Capture denied accesses or known contamination separately. A lost protected-read count cannot
be represented as zero. Failure records include at most 20 bounded examples per reason and
no raw prices/labels/identities from undisclosed scope. Owner review applies to any final
decision. No automatic promotion.

Publish a new `run-manifest.json` (research schema v1) with registration, parent, exact code
revision and dependency hashes, config/profile and feature registry, acquired snapshot triple
and scope pins, both replay projection commitments, fold and trial IDs with times/seeds/limits,
actual evidence class and scopes, statuses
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
host/path, acquisition ID/full manifest digest, timing, attempted access) stay recorded
separately and are excluded only from the reproducibility projection. Exact P1-C bytes
are comparable under the same P1-C scope and authorization binding. Across independent
grants, retain and check both provenance envelopes and compare invariant decision/financial
projections without equating grant-bound fingerprints. Pin the projection schema. Compare canonical bytes on the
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
| Registry, inference and whole programme | ≤1 MiB registration and ≤4 KiB per diagnostic example, 3–12 folds, at most 48 named hypotheses, 3 block lengths, 999–9,999 bootstrap draws subject to resolution, and ≤1 billion resampled period-column contributions per inference run. No oversized dense tensor. The hard engineering cap remains 2,000 replications per control scenario. Preflight aggregate attempts, arms, fits, inference, wall time and retained bytes under separately approved programme budgets. Actual budgets are registered below hard limits. |
| Qualification workloads | Synthetic 519×2,190 two-domain export/verify and coverage with bounded evidence within 1 GiB bundle, 2 GiB RSS and the 180 s export envelope. A two-domain replay at the arm cap and a 3-fold, B=4,999 six-hypothesis inference fixture within 60 s and 512 MiB. R02 proposes increasing the small seeded control workload to 600 per scenario, nine scenarios or 5,400 replicates for the initial programme. Each replicate's actual arm/fold and inference work is budgeted before a run. The 2,000 per-scenario hard cap remains intact. Changes to the planned workload and aggregate compute budget require D5/D7 approval. Retain raw timings/RSS/bytes, source/runtime, cold and warm runs, and interrupted attempts. |

### R04. Full-universe replay prerequisite for P1-E

Storage capacity is the authorized on-disk snapshot envelope. Coverage capacity is the
streamed rows and persisted interval budget. A successful export or coverage audit gives
no replay-capacity approval. One **joint replay arm** means one portfolio, fold, strategy/
control and cost scenario with all participating markets together. Its cap is 250,000
materialized trade plus mark candles, including warmup and any extra execution candle
padding. Use `sum(trade_rows + mark_rows)` for admission. For identical two-domain grids
this is `2*markets*(scored_periods + warmup_periods + candle_padding_periods)`. Funding and
revision padding also count against their own event, snapshot, index, RSS and time
budgets. Smaller replay row counts can still exceed those bounds.

| Workload | Row-only ceiling or requirement |
| --- | --- |
| 519 markets × 2,190 periods × two domains | 2,273,220 candles before warmup, or 9.09288× the arm cap. |
| Same 519-market year with 256 warmup bars in both domains | 2,538,948 candles before any additional candle padding. |
| 2,190 scored periods | At most 57 markets without warmup (249,660 rows), or 51 markets with 256 warmup bars (249,492 rows), before other limits or padding. |
| 519 markets simultaneously | At most 240 combined scored, warmup and candle-padding periods per domain (249,120 rows). That is 40 days without padding, or 36 days with 24 warmup periods. With 256 warmup periods the requested arm already exceeds the cap. |

Full-programme capacity additionally budgets every separate fold, strategy, cost scenario
and control evaluation, with one replay worker per coordinator and separate aggregate
wall time, compute and retention limits. A full snapshot or a small successful arm does
not qualify the registered programme. Validate every arm and the programme budget from
metadata before payload reads. Reject an over-cap plan or stop on typed resource overflow.
For example, a three-fold 5,400-replicate programme using candidate, EMA and take-all
with two binding costs would schedule 97,200 engine fold-arm calls before optional
sensitivity runs, even with the no-trade control supplied as a cash projection. W10's
control matrix uses small synthetic fixtures. The aggregate work cannot be inferred from
the per-arm and per-scenario caps and must fit a separately approved budget before execution.

**Open W10 handoff.** P1-E must retain whole-universe and liquid-subset evaluation. Before
whole-universe P1-E execution, independently qualify the full joint replay workload required
by its registered dates, markets and padding. If fold lengths can fit but the frozen final
whole-universe interval cannot, full P1-E execution and qualification remain blocked.
Do not divide a portfolio into independent symbol batches, relabel a subset as the whole
universe, or shorten a registered window after results. No replay limit is raised by
this proposal. [Tracked plan dependency](11_RECONCILED_IMPLEMENTATION_PLAN.md#full-universe-replay-prerequisite-for-p1-e)

Before approving any future scalability change, benchmark a 519×2,190 two-domain joint
arm with registered warmup and worst authorized padding, plus repeated base/stress runs
and the registered full fold/control workload. Measure peak worker RSS, runtime, disk/index
bytes, retained state, throughput, timeout/overflow behavior and publication/replay
determinism on the intended local host. Prove financial parity on fit-in-cap fixtures and
independent joint-portfolio invariants at scale: shared cash, exposure and position caps,
cross-symbol priority, strict funding, transaction and liquidation costs, and aligned net
returns. Retain raw successes and failures and submit any revised limits or architecture
for independent review and separate owner approval. No scalability work is claimed here.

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
| D2 · F12 | Approve bounded repeatable-read extraction and canonical sharded JSON Lines, separate content/acquisition/full manifest identities and non-deduplicated acquisition storage. Owner establishes quota/retention, authorized source, trust roots and retention horizon. |
| D3 · Holdout | Approve pre-read gate, separate credentials/files, fail-closed one-shot registry, prospective feature provenance class and provenance-only review. Owner designates policy operator, access/release reviewer and separate study approval. Freeze dates, candidate and access remain unset. |
| D4 · Replay and splits | Approve 4h, sealed decision inputs separate from the execution projection, shared Backtester bridge, independent decision/financial validation references and exact first-fold release convention. Approve half-open purged/embargoed folds and flat terminal closure. Justify real lag, adjudication cutoff, label policy, intent cohort, expiry and eligibility per registration. Preserve the 1h paper control. |
| D5 · Statistics | Approve paired moving-block design, family/interval adjustments and per-comparison development-only power beside separate economic qualification. Explicitly approve or decline the protocol 12 §5A amendment, operating-characteristic risk/rate choices, 600-replication thresholds and outer programme requirements. Actual inferential alternatives, alpha, materiality, support, block lengths and budgets require registration. |
| D6 · Costs and qualification | Approve full-path 1.5× stress, proposed 2× sensitivity, matched controls and estimated-price disclosure. Register binding price/coverage/risk tolerances and contingencies before any experiment. |
| D7 · Compatibility and resources | Approve unchanged hard caps, the proposed 600×9 control workload and its separate preflight aggregate budget, and the open whole-universe P1-E scalability prerequisite. Approve synthetic/authorized development engineering evidence and separate manifest and acceptance gates. Future scalability design/resource changes require separate approval with benchmark and parity evidence. |

After independent review and explicit owner approval, pin this specification and the baseline.
Retain independent oracles and failing assertions first. Implement registry/access and bounded
coverage/snapshots, then folds and a frozen replay adapter, then inference/controls/reporting.
Run all planned acceptance scenarios, regression/PostgreSQL suites, frozen projections, prior
P1-C feature and resource checks for affected paths, and new resource gates. Report failures,
rejected attempts and exact revisions. See the [requirement-to-test plan](P1D_WALK_FORWARD_ROBUSTNESS_TRACEABILITY.md).
Preserve P0–P1-C and existing user entry points. Acceptance requires independent evidence review.
Real experiments, protected access, P1-E and all production work require later, separate approval.

# P1-D final implementation gap register

## Pinned baseline

The clean fetched PR #27 branch was `93c71ac9c3fef36c03e327489ee5485cf2b3e79b`.
There were no additional commits after the supplied head. Fetched main was
`36cc63f08977904231fa20e8ab5689dd532b64f9`, the approved PR #26 specification.
This is a baseline audit. Later candidate evidence is identified separately.
[Specification](P1D_WALK_FORWARD_ROBUSTNESS_SPECIFICATION.md) ·
[Approved scenario assertions](P1D_WALK_FORWARD_ROBUSTNESS_TRACEABILITY.md) ·
[Protocol 12](12_RESEARCH_PREREGISTRATION_PROTOCOL.md) ·
[Published results and prior pins](P1D_WALK_FORWARD_ROBUSTNESS_RESULTS.md)

The Claude review of `0f3f11f` found nonportable Windows bindings,
unrestricted pilot enrollment and structural-only terminal artifact checks.
The baseline contains platform-specific bindings, exact engineering
enrollment and cumulative reservations, one immutable dataset per
replication, and semantic artifact re-derivation. The official host
admission issue remained open. The earlier Codex findings and remediation
records are retained. [Claude review](https://github.com/CodeByD3v/DaevAI/pull/27#issuecomment-8158537202) ·
[Implementation review](P1D_IR27_REMEDIATION.md) ·
[Later checks](P1D_IR27_FINAL_REMEDIATION.md) ·
[Inference evidence](evidence/p1d_inference_optimization.md)

The audit reran `python -B -m docs.engineering.evidence.p1d_snapshot_publication_probe`
on a fresh `git archive` of `93c71ac`, CPython 3.11.9 and Windows build
26300. Exit 0 means the probe reproduced the expected baseline defects.
Child exit 91 before preparation left `STARTED` without a sealed
reference. Exit 91 before promotion left `PREPARED`. Recovery returned
`snapshot_integrity` and a new authorized destination returned
`acquisition_in_progress`. The caught rename error behaved the same way.
The distinct rollback after promotion recovered `PUBLISHED` with one
source open. [Probe](evidence/p1d_snapshot_publication_probe.py) ·
[Matching retained output](evidence/p1d_snapshot_publication_probe.json)

The audit separately executed the Python block from the approved arithmetic
record with CPython 3.11.9 and exit 0. It reproduced a 0.039708105234
programme bound on blocking acceptable scenarios and 0.014581628261 on
accepting an unacceptable rate. This verifies the count-rule arithmetic.
The six-test Holm family, registered lengths, exact PCG64 schedule and
original 600 × 9 design stay in force. No protected data or official seeds
were used. [Arithmetic](evidence/p1d_specification_remediation_math.md) ·
[Inference commitments](evidence/p1d_inference_comparison.json)

## Confirmed baseline implementation gaps

| Finding | W10 | Source observation and action |
| --- | --- | --- |
| Unrecoverable acquisition reservations | 12, 48 | `extract` only finalizes a failed unprepared attempt when the worker unwinds. Legacy recovery requires a prepared reference and rejects the empty destination left by a failed rename. Add durable terminal recovery and original-byte verification under serialized publication. |
| Hard official host qualification absent | 25, 29, 30, 39, 40 | `require_official_host` always declines at the baseline. Private commit and sampled limits are engineering evidence. Require native hard memory and total transient-storage enforcement bound to the approved execution, registry and supervisor. |
| Coverage qualification does not use verified coverage facts | 08, 26, 27, 43 | `_run_study` sets coverage from mark mode and presence of a qualification object. The coverage report is a separate output. Bind market eligibility, schedule and arm/fold reconciliation to the immutable audit and registered policy. |
| Alternative funding-price replay absent | 26, 27 | Estimated settlement prices are counted and qualification is blocked when required sensitivity is missing. Wire an independently registered alternative-price projection and both binding cost replays. |
| Restricted frozen execution incomplete | 04, 24, 27, 28, 36, 43, 49 | The coordinator accepts named synthetic release fixtures. The restricted Windows and PostgreSQL probes run separately. Join the actual restricted worker and principal, immutable evaluation code and release policy. A real unseen interval and separate owner grant remain external. |

The published baseline had **17 passed, 29 partial, 2 blocked and 1 downstream**.
Passed rows refer to their published fixture scope. W10-42/43 cover
mechanics and synthetic evidence. W10-27 covers the actual integrated
qualification gate. A dash means no additional baseline gap or dependency
was found in that column. Existing evidence references are scoped to their
named row and prior revision in the [published results](P1D_WALK_FORWARD_ROBUSTNESS_RESULTS.md#requirement-results).
Current implementation references describe the pinned baseline source.

## 2026-12-31 closure status

The table preserves the baseline findings. Synthetic fitting and the joined
funding-price/cost comparison now close W10-17 and W10-26 in their tested
scope. The broad-audit and registered admission comparison closes W10-44.
Cohort inventory, availability and report custody narrow the
remaining requirements. The [executed matrix](P1D_WALK_FORWARD_ROBUSTNESS_RESULTS.md)
lists the current outstanding assertions. Official admission remains closed.
[Exact follow-up](evidence/p1d_mandatory_acceptance_38bb119.md)

## Local final mandate

The [local checklist](P1D_FINAL_MANDATE_LOCAL_CHECKLIST.md) lists the
implementation, integration, independent review and external action
remaining for each open row. The baseline findings below remain
historical. [Local evidence](evidence/p1d_nopush_acceptance_9c5cf53.md)

## Requirement-level reconciliation

| Requirement and baseline status | Specification | Implementation | Existing evidence | Implementation gap | Verification gap | External dependency | Corrective action and acceptance |
| --- | --- | --- | --- | --- | --- | --- | --- |
| W10-01 · Partial | §§3,10, D3, 12 §§5A/9 | `access.authorize`, coordinator and SQL lease gates | Access spies, poisoned callbacks and individual filesystem/SQL denials | Restricted launch integration also needed by W10-04/36 | One trace across actual provider and callback boundaries | Restricted synthetic worker | Drive invalid, expired, revoked, mismatched and overlapping scopes through plan/export/replay/verify. Deny before protected DB, iterator, file, hash or callback activity. |
| W10-02 · Partial | §§3,7, D3, 12 §5A | Complete-interval read guards in access, folds, PostgreSQL and snapshots | Off-grid SQL sentinel, bounded clocks, denied funding padding and fatal source overrun | — | Join physical prefetch and retained-provider rounding/cutoff | — | Test exact close equality, 06:00 deny boundary, lag, warmup, funding padding, repaired version and overflow on both providers. |
| W10-03 · Partial | §§3,5, D2/D3, F12 | `PostgresSource.open` checks TCP, relation, catalogue and principal before cursor | Disposable TCP/role/schema and socket denials | Deployment-bound registry/worker integration | Shadow registry and allowed enrolled reader through actual restricted coordinator | Restricted worker and disposable DB | Reject config, connected identity and scope substitutions before any payload. Confirm approved reader and both providers under pinned registry identity. |
| W10-04 · Partial | §3, D3, 12 §§5/5A | One-shot consumption/release ledger, synthetic coordinator releases | Concurrent denial, frozen no-source-reopen, separate restricted process/role probes | Actual restricted launch and deployment pins | Join exporter, loader, worker, one-shot race and exact release/provenance | Restricted fixture host. Separate real unseen scope and grant | One valid synthetic reader wins and emits only approved fields. Other workers cannot read. Verify existing feature bytes and distinct prospective provenance. |
| W10-05 · Partial | §§3,10, D3, 12 §5A | `frozen_access`, contamination and interrupted metadata | Actual child kill after synthetic read and durable STARTED/INTERRUPTED with unknown counts | Reconcile all interrupted accounting and release paths | Kill around consumption, journaling, contamination and release | Fresh owner authority after real contamination | Keep redacted deny, use and cancel evidence, record honest incomplete/unknown counts and never retry a consumed or contaminated grant. |
| W10-06 · Partial | §§3,5, D2/D3, 12 §9 | Registry scope, safe-stat and private verified copies | Hard-link/junction, seven family substitutions and retained-scope probe | Close any joined descriptor/handle flaw found | Same-byte unauthorized symlink and combined descriptor, coverage pin and callback spy | Symlink-capable fixture permissions for that variant | Deny unauthorized artifact identity before hash or read; no fallback, alias reuse or callback exposure. |
| W10-07 · Passed | §4, D1, F07 | Coverage builder, retained audits and repair lineage | Disposable SQL repair/restart, duplicate and UNKNOWN/INCOMPLETE rows | — | Regression after changes | F07 owner sign-off separately | Only the repaired gap narrows, original audit stays immutable, unknown lifetime keeps expected count null. |
| W10-08 · Partial | §§4,9, D1/D6, F07/F06 | Schedule/generation inventory and requested/replayed reports; gate detached | Interval oracle, uncovered spans, price source disclosure | Bind audited market eligibility and fold/arm exclusions to qualification | Joined multi-market changed schedule/generation, conflict/Special, native mark and independently enumerated exclusions | F07 sign-off and qualified real scope if applicable | Reconcile exact market IDs/reasons and trade, mark, lifetime and funding eligibility at both binding costs; unsupported coverage blocks. |
| W10-09 · Partial | §§4,7, D1/D2, P1-C C01–C03 | SQL evidence clocks, source quality and causal seals | Late repair and proved receipt without proved consumer visibility | — | Join retained coverage, late repair and optional/required feature gates | Qualified historical availability evidence for a real claim | Preserve immutable earlier decisions and abstain only for required missing availability. Never invent a receipt/revision proof. |
| W10-10 · Passed | §5, D2, 12 §9, F12 | Enrolled relation/principal, read-only same-view transaction and timeout | Disposable SQL inter-query writer, schema/role denials and timeout | — | Repeat affected transaction/cleanup cases | F12 owner sign-off separately | Initial view stays coherent despite repair, next acquisition hashes differently, no write and connection closes on timeout. |
| W10-11 · Partial | §5, D2, F12 | Typed codec, canonical ordering, dedup and revision chain | Independent byte oracle, exact decimal, null, signed zero and duplicates | — | Full equal-time legitimate/conflicting revision permutations in a disposable view | — | Match golden bytes for allowed reordering and exact duplicates, keep legitimate revisions, reject malformed/nonfinite/oversize inputs. |
| W10-12 · Partial | §§5,10, D2/D3, F12 | Bounded shard verification and prepared publish; stranded reservations | 28 mutations, invalid index, post-hash isolation and baseline child-exit reproduction | Durable cleanup/termination and exact prepared recovery | Source, shard/coverage/manifest append/flush, promotion and registry interruption | — | Preserve validated snapshot and audit IDs, never expose partial output, retain journal and admit unrelated work within quota. Joint with W10-48. |
| W10-13 · Passed | §§5,10, D2/D7, F12 | Deterministic verified retained replay and artifact commitments | Two source-poisoned processes match semantic artifacts and expose family/clock changes | — | Repeat on final candidate | — | Match exact commitments for one pin and keep distinct acquisitions/audits for equal content. |
| W10-14 · Partial | §6, D3/D5, 12 §3 | Registry immutable registration, study design and trial enrollments | Immutability and unenrolled/altered programme denials | Fix any stage-specific validation gaps found | Complete missing-field and amendment/evidence-stage combinations | Real owner references for a real registration | Reject invalid ownership, effect/risk, family, seed, cost, budget, freeze and cutoff before use; preserve amendments. |
| W10-15 · Passed | §6, D5, 12 §§3/7 | Exact per-trial and engineering reservations and retries | Fresh-process contention, exposed interruption, last-budget winner and unlisted-ID denial | — | Regression after registry changes | — | Charge exact fit/eval/control work and retain failed, exposed, cancelled and killed attempts without refund. |
| W10-16 · Passed | §§6,7, D4, 12 §4 | `plan_folds`, return clock alignment and immutable fold slices | Independent expanding/rolling oracle and wrong-grid/overlap/reversal denials | — | Regression after planning changes | — | Match expected membership including simultaneous symbols; reject contaminated/duplicate/overlapping clocks. |
| W10-17 · Partial | §7, D4, 12 §4 | `admit_labels` and immutable engineering fit; general coordinator uses fixture policy | Late and censored labels, exact split and overlapping training histories | Registered study fit integration outside paired-control path | Ambiguous stop/target, timeout and terminal cases through actual study fit | — | Fit receives only exact authorized eligible purged/embargoed tuples and admits correct clock equality. |
| W10-18 · Partial | §7, D4, P1-C C02 | Causal sealed decisions, masks, release bridge and state reset | Boundary/mask tests and shared warmup history | Complete registered study orchestration shared with W10-17 | Combine positive lag, warmup, fit and per-market optional/required masks | — | Prove no warmup or future fill/fit, reset and stable cohort ordering with independent per-market abstention. |
| W10-19 · Partial | §§7,9, D4/D6, 12 §§4/5 | `execution_projection`, strict Backtester arms and costs | Release bridge, fee stress and coordinator replay fixtures | Fix cohort/parity issues found in W10-08/26 | Joined direct-engine STOP/TARGET, liquidation, terminal, stale pending, zero-fill cases | — | Compare hand and direct-engine trade/portfolio output with identical capital, caps, scope and aligned grid across controls. |
| W10-20 · Passed | D7, P0–P1-C | Legacy CLI, engine and artifact interfaces retained | Four frozen P1-B, twenty audited-main and legacy/P1-C checks | — | Repeat full compatibility on final source | — | Preserve exact legacy artifacts and zero mark SQL/file reads in trade compatibility. |
| W10-21 · Passed | §8, D4/D5, 12 §4 | Aligned return and common cash grid | Independent terminal/cash, flat undefined Sharpe and malformed-grid oracle | — | Affected replay regression | — | Preserve every fixed period and terminal fees; reject duplicate, nonpositive or missing denominators. |
| W10-22 · Passed | §8, D5, 12 §4 | Exact dependent block bootstrap with bounded batching | 27 index commitments, nine centered distributions, ragged and paired-market oracles | — | Reproduce after final source changes | — | Preserve exact seed, shared draws, canonical ordering, no gaps/wrap mix, conditional residual centering and finite work. |
| W10-23 · Passed | §8, D5, 12 §4 | Holm, adjusted bounds and binding length sensitivity | Ties, quantile support and .050/.051 veto | — | Retest joined evidence in qualification | — | Fixed complete six-test family; binding sensitivity vetoes a primary rejection. |
| W10-24 · Partial | §8, D5, 12 §5A | Prior development artifact, clock, provenance, stationarity and power checks | Development-only planning oracle and pre-read rejection | Deployment-bound isolation and joined support verifier | Combine every protected callback spy with aligned market/dependence/support/deadline cases | Genuine prior development grant for real evidence | Only immutable reviewed development returns before cutoff can feed power; veto underpowered, unsupported or nonstationary result. |
| W10-25 · Blocked | §9/R02, D5, 12 §5A | Metered nine scenarios and semantic terminal screen | Deterministic enrolled pilots and independent truth/inference checks | Genuine hard official host admission | Official original nine-by-600 runs and artifact retention | Qualified host, independent admission and explicit owner compute authorization | Preserve fixed schedules and counts. Null passes at ≤44, designated alternative at ≥454. Missing/invalid/interrupted work blocks confirmation. |
| W10-26 · Partial | §9, D6, 12 §5, P1-A/F06 | Strict rates, cost stress and estimate disclosure; no alternate registered price replay | Fixed and sized funding/fee/terminal equity arithmetic | Independently enrolled price projection and binding support policy | Reported/estimated/missing cases, changed schedules and two cost arms with actual replay | Real admitted price observations for real use | Reconcile fee, funding and final equity. Unregistered or unsuccessful price sensitivity cannot qualify attractive economics. |
| W10-27 · Partial | §§8–10, D5/D6, 12 §§5/7 | Gate algebra, drawdown and synthetic-only frozen release; coverage not audit-bound | Synthetic risk, stress, binding block veto, ERROR and INSUFFICIENT fixtures | Join actual audit evidence, risk, both sensitivities and protected release | Inject missing, stale, mismatched, failed controls, unsupported support and adverse risk with real coordinator | Official screens; qualified history and separate real grant | All required evidence must be present and valid. Synthetic/development remain nonconfirmatory. Preserve exact REJECTED/ERROR/INSUFFICIENT/FAIL/PASS semantics. |
| W10-28 · Partial | §10, D2/D7, 12 §§7/9, F12 | Fresh output, manifest-last verify and release ledger | Offline source-poisoned verify and guarded publication/contamination errors | Complete terminal output cleanup plus optional-diagnostic handling | Kill process at required-report/manifest/release boundaries and simulate optional diagnostic failure | — | Durable ERROR on required failure, no premature release or overwrite; optional diagnostic failure preserves booked results. |
| W10-29 · Partial | §§5,10,11, D1/D2/D7, F07/F12 | Provider/index/cap/timeout guards, sampled monitoring plus private commit | Disposable SQL timeout, overflow, native Job and interrupted journal probes | Hard whole-tree memory, transient storage and cleanup attestation | Real child-limit, storage, deadline and restart matrix | Supported native local enforcement | Bind actual configuration and limits before official seeds; record resource consumption and failure cleanup under each hard boundary. |
| W10-30 · Blocked | §11, D7 | Resource matrix and official typed preflight | Local workload repeats and provisional 9,318.6 seconds | Positive hard-limited supervisor and exact deployment | Exact cold/warm and interrupted runs on selected qualified host | Qualified host, independent preflight and aggregate authorization | Reproduce all approved workloads and demonstrate enforcement and cap fit on sealed candidate, not just sampled projections. |
| W10-31 · Passed | §12, D7 | Regression, compatibility and resource checks | 1,167 standard and 1,193 SCRAM passes, 4 frozen and 20 audited artifacts, 2 × 7 workloads at `5e5cdea` | — | Full final fresh revision suite plus compatibility/resource gates | Disposable PostgreSQL for DB gate | Record commands, pinned revision, exact statuses, skips, duration and environment. Keep all original tests and prior failures. |
| W10-32 · Partial | §7/R01 | Causal version selection and distinct outcome rows | Repair crossing cutoff and conflict-order fixtures separately | — | Recursive state and reversed conflict inputs with exact intent digest | — | Late append never changes recursive history. An independently admitted +1ms cutoff may use repair. Conflicting equal IDs fail deterministically. |
| W10-33 · Partial | §7/R01 | Sealed EMA reference, gap reset and candidate inputs | Independent 98/113 knowledge, delayed repair and gap rewarm | — | Both consumers with UNKNOWN/conflict warmup and per-row provenance | — | Candidate and EMA receive exact same selected IDs/times; require rewarm and no raw fallback. |
| W10-34 · Partial | §7/R01 | Isolated financial adjudication and causal release bridge | Authorized correction and separate release-price safeguards | — | Subsequent open/fill/slippage and unqualified provenance cases in one actual replay | — | Intent bytes are stable across outcome changes; only admissible adjudicated version by cutoff may affect execution. |
| W10-35 · Passed | §7/R01 | Boundary-checked release and engine queue adapter | Actual zero-lag warmup, 1ms delayed first fill and STOP/TARGET outcome oracle | — | Regression after release changes | — | Keep exact clock boundary, immutable sealed decision and no terminal queue. |
| W10-36 · Partial | §7/R01 | Slot-only release and separate financial/causal projections | Poisoned callbacks and separate Windows/SQL principals | Deployment-bound restricted coordinator launch | Multi-market permutations and exact independent outcome/provenance spies | Restricted synthetic worker infrastructure | Unrelated outcome changes cannot alter eligible decisions or select another causal universe. Poisoned execution inputs never reach strategy. |
| W10-37 · Passed | §9/R02 | Fixed thresholds and exact binomial confidence | Independent rational 400/600 examples and boundary counts 44/45 and 453/454 | — | Arithmetic regression if wiring changes | — | Reproduce original risk bounds and endpoints without treating engineering counts as empirical calibration. |
| W10-38 · Passed | §9/R02 | Independent inference detection, exact screens and terminal definitions | Fixed-count oracle, nine joined Holm/detection results | — | Official empirical gate is W10-25 | Separate official budget only for empirical calibration | Null counts every family rejection, alternative only designated rejection. Keep distinctions between blocked, failure and systematic miscalibration. |
| W10-39 · Partial | §9/R02 | Fixed schedule, per-rep durable consumption and semantic terminal checks | Fault and interruption of enrolled pilot, invalid and incomplete result denials | Genuine qualified official supervision | Full original authorized attempt ledger plus interruption and duplicate checks in engineering | Host and aggregate official authorization | Preserve all scheduled and started draws, reasons and failures. No replacement, retry or omission of official replications. |
| W10-40 · Partial | §§9,11/R02 | Enrolled policy, host and programme pins; permanent host rejection | Admission denials and injected positive reservation without seed work | Real native admission and continued supervision | Positive actual supervisor as well as child, deadline, quota and identity failures | Supported host and explicit approval | Enforce registered 97,200 replays, 5,400 inferences, 1,800 fits and exact policy. No seed before authorized durable reservation. |
| W10-41 · Partial | §8/R03 | Development-only power/MDE and six comparison checks | Normal oracle, actual designated events and runtime profile artifacts | Complete per-comparison support adjudication path | Joint aligned support/deadline/stress fixture and official empirical evidence | Official approval for empirical evidence | Reject subdetectable or unsupported cases. Report designated power separately from joint power and retain complete family support. |
| W10-42 · Passed | §8/R03 | `reports.qualify` gate logic | Independent six-column table for risk, adverse, below/equal/above thresholds | Actual integration remains W10-27 | Repeat joined after source changes | — | Preserve thresholds and simultaneous bounds. Supported adverse evidence fails; missing support remains insufficient. |
| W10-43 · Passed | §§8,10/R03 | Synthetic strong/adverse gate and financial fixtures | Independent Gaussian and hand-cost equity oracle; nonconfirmatory release | Actual owner-granted linked coordinator remains W10-27 | Repeat joined qualification fixture with immutable evidence | Official screens and separate prospective authorization for real confirmation | Preserve synthetic RECORDED and exact strong/adverse calculations. No real PASS without all qualified frozen evidence. |
| W10-44 · Partial | §11/R04 | Distinct scope and padded arm admission caps | Exact volumes and asymmetric test; 249,660-row arm | — | Combine market-scale, warmup and funding padding permutations with no-read spy | — | Admit authorized broad coverage within cap and reject corresponding excess joint arm before payload. Verify independent cap arithmetic. |
| W10-45 · Downstream | §11/R04, P1-E | Existing capped joint-arm preflight | Bounded joint-engine evidence and volume oracle | Separately approved full-universe replay scalability | Future full scope/cost/fold parity and resource measurement | Separate P1-E approval | Verify target universe, exact padded windows, shared cash/cap/positions and portfolio parity. Subset and symbol batching cannot satisfy it. |
| W10-46 · Passed | §5/R05 | Content/acquisition/manifest and audit identities | Equal-content distinct physical acquisitions, grants and audit IDs across restart | — | Regression after publisher changes | — | Equal normalized bytes share only normalized content identity; exact acquisition and audit remain distinct. |
| W10-47 · Passed | §5/R05 | Immutable parent, new repair/child and distinct manifest | Disposable SQL repair, original audit plus tampered shard denial | — | Repeat after recovery changes | F12 owner sign-off separately | Normalized change alters child commitment, preserves parent and exact prior audit, refuses corruption before reads reach consumers. |
| W10-48 · Partial | §5/R05, §§10–11 | Two-phase registry/filesystem publication; actual stalled STARTED/PREPARED | Concurrent publish, registry rollback and independent baseline real child exits | Crash-safe authorized recovery, terminal abandonment and physical cleanup | Real kills at every phase under fresh process/connection, concurrency and repeat recovery | — | Publish once after exact pinned verification or remain unreadable with terminal audit. Unrelated authorized work can proceed and frozen grants stay consumed. |
| W10-49 · Partial | §§3,5/R05 | Registry scope before snapshot/audit paths and separate quota | Same-content acquisition/audit substitutions and hard-link/junction denials | Deployment-bound restricted integration | Parent/audit/direct path probes plus exact matching authorized bundle | Restricted synthetic worker | Require exact identity before lookups, checksums and reads. Equal bytes cannot transfer access or share quota. |

## Independent snapshot implementation review

On the in-progress shared worktree, `python -B -m pytest -p
no:cacheprovider -q tests/test_p1d_acquisition_recovery.py
tests/test_p1d_snapshots.py` gave 28 passed in 61.36 seconds.
This run began before subsequent worktree changes. It is provisional
evidence, with no claim of a final revision. The suite uses real
subprocess termination at producer and cleanup boundaries and starts a
fresh interpreter and registry connection for each recovery.
A later targeted run of the renewal, cleanup, scratch and collision cases
gave 5 passed and 12 deselected in 14.29 seconds. The complete acquisition
recovery file then gave 18 passed in 64.61 seconds after the durable
zero-payload marker and two-principal regression were added. These
worktree runs do not substitute for final candidate evidence.

The review also examined recovery as a process that can itself be interrupted.
The following are findings against the in-progress implementation when
observed. Use the final verification record to adjudicate corrective changes.

| Finding | Evidence in the in-progress review | Acceptance follow-up |
| --- | --- | --- |
| Ambiguous staging wrappers can violate repeat recovery | Initially, a synthetic prepared bundle with the new .staged layout and a competing empty legacy .promotion directory returned `PUBLISHED` on the first attempt and `snapshot_integrity` on the second. After the guard changed, the same independent probe returned `snapshot_integrity` twice, recorded `STARTED` → `PREPARED` → `ERROR`, and preserved both paths. | Retain this case in the final pinned regression. Recognize only the necessary legacy conversion states and preserve unexpected directories for audit. |
| Cleanup failure can exceed the physical root quota | With a quota of 2,283 bytes, a synthetic failure before manifest creation retained 846 staged bytes. An injected cleanup PermissionError left the staged bytes outstanding. A new authorized 2,283-byte publication succeeded, leaving a measured total of 3,129 payload bytes. | Bound physical pending cleanup, including failure to stat or remove abandoned staging. Release size reservation only after cleanup or a separate verified charged quarantine. |
| Recovery can leave its own verification scratch after a hard kill | Source inspection identified a temporary `recovery-*` directory outside the stage cleanup accounting. Copy/hash verification populates it before the promotion. Ordinary unwinding deletes it, but no durable recovery stage owns it. | Kill a separate recoverer during verified copies and inspect the next fresh process. Prove stale scratch is safely reconciled and remains within the configured storage boundary. |
| Legacy empty destination is distinct from a normal legacy staging conversion | The baseline subprocess probe produced an empty destination alongside a valid sealed legacy staged bundle. The in-progress legacy test stages a bundle with no destination so it has a different physical state. Refusal to overwrite an unexplained directory is still required. | Retain the old shape as a regression fixture and document when it is rejected and terminalized versus safely recovered. |
| A different authorized principal can inherit a full quota charge for a zero-byte interrupted stage | The interim conservative cleanup implementation recorded `INTERRUPTED` and returned `snapshot_quota` to a different valid principal even when a killed worker left no staging. The later implementation adds a durable marker before provider opening and a two-principal real-termination regression. | Verify that zero possible payload releases the storage charge without probing another grant's paths. Keep possibly populated old or post-write staging charged until authorized cleanup completes. |

This Windows review did not qualify sudden power loss, native Linux
promotion on the eventual host filesystem, quota recovery without an
active matching scope for possibly populated staging, or permanent
promotion errors from a filesystem without the required rename semantics.
Authorization and durable failed-attempt retention still govern those
cases. They cannot be cleared with an unconditional reset.

## Closure candidate disposition

The reviewed `2e6361a` baseline and exact `376819d` application
follow-up are recorded without replacing earlier failures. The latter
includes restricted CLI, publication and recovery, coverage and prior
evidence-class remediation, and a separate disposition for each partial
scenario. [Exact closure evidence](evidence/p1d_closure_376819d.md)

## Acceptance sequence

1. Resolve snapshot durability and recoverability with real terminated
   workers, then rerun W10-12/48 and affected retention regressions.
2. Establish positively verified local native supervision and fail closed
   elsewhere. Keep host limits distinct from programme authorization.
3. Join F07/F12, power, coverage, funding sensitivity, risk and the restricted
   synthetic coordinator. Execute the outstanding integrated cases.
4. Run full checks and independent review at the exact final candidate. Update
   the executed matrix with evidence and exact pins, preserving past outcomes.
5. Only after hard host qualification and independent preflight, obtain
   explicit owner compute approval before official seed opening. Final
   acceptance requires all nine original screens and separate F07/F12
   sign-offs. P1-E, real qualification and merge approval remain separate.

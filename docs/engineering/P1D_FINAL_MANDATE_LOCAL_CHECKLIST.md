# P1-D final mandate local checklist

Reviewed baseline `8a27ce7ce48cdd85a5dda7acfba5f59e19264958` and approved
main `36cc63f08977904231fa20e8ab5689dd532b64f9`. The local implementation
candidate is `9c5cf536d32827078aa68284b1171bf18bf6d467`. The no-push
gate remains closed. This checklist retains the 25 unresolved applicable
rows from the reviewed baseline. The 23 baseline passes and W10-45 stay in
the [executed matrix](P1D_WALK_FORWARD_ROBUSTNESS_RESULTS.md).

For each row, retain the exact revision and red/green witnesses, obtain
independent verification of the integrated application path, and update
the executed matrix only after each objective criterion has actual evidence.
Use the approved [specification](P1D_WALK_FORWARD_ROBUSTNESS_SPECIFICATION.md)
and [traceability](P1D_WALK_FORWARD_ROBUSTNESS_TRACEABILITY.md) for the
complete test assertions.

| Open row | Approved reference | Implementation work from baseline | Integration and verification from baseline | Independent check still required | External dependency | Objective acceptance |
| --- | --- | --- | --- | --- | --- | --- |
| W10-01 | §§3,10, D3, 12 §§5A/9 | Restricted launch integration also needed by W10-04/36 | One trace across actual provider and callback boundaries | Separate reviewer must run the named end-to-end requirement on the exact candidate. | Restricted synthetic worker | Drive invalid, expired, revoked, mismatched and overlapping scopes through plan/export/replay/verify. Deny before protected DB, iterator, file, hash or callback activity. |
| W10-02 | §§3,7, D3, 12 §5A | — | Join physical prefetch and retained-provider rounding/cutoff | Separate reviewer must run the named end-to-end requirement on the exact candidate. | — | Test exact close equality, 06:00 deny boundary, lag, warmup, funding padding, repaired version and overflow on both providers. |
| W10-04 | §3, D3, 12 §§5/5A | Actual restricted launch and deployment pins | Join exporter, loader, worker, one-shot race and exact release/provenance | Separate reviewer must run the named end-to-end requirement on the exact candidate. | Restricted fixture host. Separate real unseen scope and grant | One valid synthetic reader wins and emits only approved fields. Other workers cannot read. Verify existing feature bytes and distinct prospective provenance. |
| W10-05 | §§3,10, D3, 12 §5A | Reconcile all interrupted accounting and release paths | Kill around consumption, journaling, contamination and release | Separate reviewer must run the named end-to-end requirement on the exact candidate. | Fresh owner authority after real contamination | Keep redacted deny, use and cancel evidence, record honest incomplete/unknown counts and never retry a consumed or contaminated grant. |
| W10-06 | §§3,5, D2/D3, 12 §9 | Close any joined descriptor/handle flaw found | Same-byte unauthorized symlink and combined descriptor, coverage pin and callback spy | Separate reviewer must run the named end-to-end requirement on the exact candidate. | Symlink-capable fixture permissions for that variant | Deny unauthorized artifact identity before hash or read; no fallback, alias reuse or callback exposure. |
| W10-08 | §§4,9, D1/D6, F07/F06 | Bind audited market eligibility and fold/arm exclusions to qualification Local candidate: Joined pending/missing classification and immutable audit reconstruction run locally. | Joined multi-market changed schedule/generation, conflict/Special, native mark and independently enumerated exclusions | Independently reproduce the watermark case and retest registered fold exclusions. | F07 sign-off and qualified real scope if applicable | Reconcile exact market IDs/reasons and trade, mark, lifetime and funding eligibility at both binding costs; unsupported coverage blocks. |
| W10-09 | §§4,7, D1/D2, P1-C C01–C03 | — Local candidate: Two acquisitions and extended transport preserve exact causal content under distinct approved scope commitments. | Join retained coverage, late repair and optional/required feature gates | Independent exact-revision availability/optional feature review remains open. | Qualified historical availability evidence for a real claim | Preserve immutable earlier decisions and abstain only for required missing availability. Never invent a receipt/revision proof. |
| W10-11 | §5, D2, F12 | — Local candidate: Disposable SCRAM cases cover equal-prefix PostgreSQL clocks, escaped references and decimal representations with reordered insertion and repeated versions. | Full equal-time legitimate/conflicting revision permutations in a disposable view | Independently rerun the corrected archive and verify other planned families and caps. | — | Match golden bytes for allowed reordering and exact duplicates, keep legitimate revisions, reject malformed/nonfinite/oversize inputs. |
| W10-14 | §6, D3/D5, 12 §3 | Fix any stage-specific validation gaps found | Complete missing-field and amendment/evidence-stage combinations | Separate reviewer must run the named end-to-end requirement on the exact candidate. | Real owner references for a real registration | Reject invalid ownership, effect/risk, family, seed, cost, budget, freeze and cutoff before use; preserve amendments. |
| W10-18 | §7, D4, P1-C C02 | Complete registered study orchestration shared with W10-17 Local candidate: Registered two-market fitting exercises both zero and one millisecond decision lags with identical selected candidate/EMA inputs. | Combine positive lag, warmup, fit and per-market optional/required masks | The 35-bar warmup oracle verifies an UNKNOWN/reset/rewarm path at both lags. Conflict and poisoned future callback integration and independent review remain open. | — | Prove no warmup or future fill/fit, reset and stable cohort ordering with independent per-market abstention. |
| W10-19 | §§7,9, D4/D6, 12 §§4/5 | Fix cohort/parity issues found in W10-08/26 Local candidate: Registered fixtures compare direct financial replay in both lag cases. | Joined direct-engine STOP/TARGET, liquidation, terminal, stale pending, zero-fill cases | Need integrated dropped-pending and carry-free reset evidence with exact execution selections. | — | Compare hand and direct-engine trade/portfolio output with identical capital, caps, scope and aligned grid across controls. |
| W10-24 | §8, D5, 12 §5A | Deployment-bound isolation and joined support verifier | Combine every protected callback spy with aligned market/dependence/support/deadline cases | Separate reviewer must run the named end-to-end requirement on the exact candidate. | Genuine prior development grant for real evidence | Only immutable reviewed development returns before cutoff can feed power; veto underpowered, unsupported or nonstationary result. |
| W10-25 | §9/R02, D5, 12 §5A | Genuine hard official host admission | Official original nine-by-600 runs and artifact retention | Separate reviewer must run the named end-to-end requirement on the exact candidate. | Qualified host, independent admission and explicit owner compute authorization | Preserve fixed schedules and counts. Null passes at ≤44, designated alternative at ≥454. Missing/invalid/interrupted work blocks confirmation. |
| W10-27 | §§8–10, D5/D6, 12 §§5/7 | Join actual audit evidence, risk, both sensitivities and protected release | Inject missing, stale, mismatched, failed controls, unsupported support and adverse risk with real coordinator | Separate reviewer must run the named end-to-end requirement on the exact candidate. | Official screens; qualified history and separate real grant | All required evidence must be present and valid. Synthetic/development remain nonconfirmatory. Preserve exact REJECTED/ERROR/INSUFFICIENT/FAIL/PASS semantics. |
| W10-28 | §10, D2/D7, 12 §§7/9, F12 | Complete terminal output cleanup plus optional-diagnostic handling Local candidate: Journal validation, revocation, charged legacy reports, workspace/stage prebind interruption and interrupted release are implemented and exercised. | Kill process at required-report/manifest/release boundaries and simulate optional diagnostic failure | Independent complete failure-boundary audit and the unowned nonempty/manual reconciliation boundary remain open. | — | Durable ERROR on required failure, no premature release or overwrite; optional diagnostic failure preserves booked results. |
| W10-29 | §§5,10,11, D1/D2/D7, F07/F12 | Hard whole-tree memory, transient storage and cleanup attestation | Real child-limit, storage, deadline and restart matrix | Separate reviewer must run the named end-to-end requirement on the exact candidate. | Supported native local enforcement | Bind actual configuration and limits before official seeds; record resource consumption and failure cleanup under each hard boundary. |
| W10-30 | §11, D7 | Positive hard-limited supervisor and exact deployment | Exact cold/warm and interrupted runs on selected qualified host | Separate reviewer must run the named end-to-end requirement on the exact candidate. | Qualified host, independent preflight and aggregate authorization | Reproduce all approved workloads and demonstrate enforcement and cap fit on sealed candidate, not just sampled projections. |
| W10-32 | §7/R01 | — | Recursive state and reversed conflict inputs with exact intent digest | Separate reviewer must run the named end-to-end requirement on the exact candidate. | — | Late append never changes recursive history. An independently admitted +1ms cutoff may use repair. Conflicting equal IDs fail deterministically. |
| W10-33 | §7/R01 | — | Both consumers with UNKNOWN/conflict warmup and per-row provenance | Separate reviewer must run the named end-to-end requirement on the exact candidate. | — | Candidate and EMA receive exact same selected IDs/times; require rewarm and no raw fallback. |
| W10-34 | §7/R01 | — Local candidate: Registered reports commit selected execution rows and causal selections separately. A lawful amendment is adjudicated at both lags and only visible at the eligible decision lag. | Subsequent open/fill/slippage and unqualified provenance cases in one actual replay | Independent fill and callback provenance oracles remain open. | — | Intent bytes are stable across outcome changes; only admissible adjudicated version by cutoff may affect execution. |
| W10-36 | §7/R01 | Deployment-bound restricted coordinator launch | Multi-market permutations and exact independent outcome/provenance spies | Separate reviewer must run the named end-to-end requirement on the exact candidate. | Restricted synthetic worker infrastructure | Unrelated outcome changes cannot alter eligible decisions or select another causal universe. Poisoned execution inputs never reach strategy. |
| W10-39 | §9/R02 | Genuine qualified official supervision | Full original authorized attempt ledger plus interruption and duplicate checks in engineering | Separate reviewer must run the named end-to-end requirement on the exact candidate. | Host and aggregate official authorization | Preserve all scheduled and started draws, reasons and failures. No replacement, retry or omission of official replications. |
| W10-40 | §§9,11/R02 | Real native admission and continued supervision | Positive actual supervisor as well as child, deadline, quota and identity failures | Separate reviewer must run the named end-to-end requirement on the exact candidate. | Supported host and explicit approval | Enforce registered 97,200 replays, 5,400 inferences, 1,800 fits and exact policy. No seed before authorized durable reservation. |
| W10-41 | §8/R03 | Complete per-comparison support adjudication path | Joint aligned support/deadline/stress fixture and official empirical evidence | Separate reviewer must run the named end-to-end requirement on the exact candidate. | Official approval for empirical evidence | Reject subdetectable or unsupported cases. Report designated power separately from joint power and retain complete family support. |
| W10-49 | §§3,5/R05 | Deployment-bound restricted integration | Parent/audit/direct path probes plus exact matching authorized bundle | Separate reviewer must run the named end-to-end requirement on the exact candidate. | Restricted synthetic worker | Require exact identity before lookups, checksums and reads. Equal bytes cannot transfer access or share quota. |


## Workstream F · Matched performance evidence

The prior 9,271.8-second comparison used the outer worker boundary.
Its actual internal projection was 8,232.6 seconds. The later
12,156.6-second internal and 13,284.0-second outer figures used the
same workload but came from different dates. A fresh-archive ABBA
pairing on one Windows host measured 14.132 and 14.138 seconds internally
at the older revision and 14.607 and 14.072 seconds at the newer one.
All nine inference objects and all 27 bootstrap index commitments
agreed. The paired observations did not reproduce the large historical
increase. A code regression is unsubstantiated by these measurements.
Retain both historical runs and fresh paired results. Recheck sustained
runtime only under a genuinely qualified host. [Raw paired evidence](evidence/p1d_nopush_matched_performance.json)

## Final gate

The final push gate is closed while any applicable acceptance scenario,
native host qualification, official prior authorization, completed
5,400-replication programme, independent audit, or F07/F12 sign-off is
open. No remote metadata or branch has changed. The approved native
contract is unchanged. Provision and authorize administrator access to
the isolated Ubuntu guest and dedicated XFS volume for actual native
validation. The guest guide provides the required setup and commands.
No official seeds were opened. [Ubuntu procedure](P1D_UBUNTU_SUPERVISOR_SETUP.md)

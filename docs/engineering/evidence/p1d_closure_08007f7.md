# P1-D closure checkpoint at 08007f7

Reviewed branch `2e6361ae379b790a0d9e0777daf58a4e1b3c5ac7`.
Approved specification on main `36cc63f08977904231fa20e8ab5689dd532b64f9`.
Tested application `08007f70191634b7785339e034cf266b08c36d71`.
[Approved traceability](../P1D_WALK_FORWARD_ROBUSTNESS_TRACEABILITY.md) ·
[Executed 49-scenario matrix](../P1D_WALK_FORWARD_ROBUSTNESS_RESULTS.md)

## Reproduced defects and implemented corrections

| W10 | Reviewed or reproduced behavior | Candidate behavior and exercised scope |
| --- | --- | --- |
| 02 | A trade event at 1 ms entered the permitted SQL result and was rejected only after its payload reached the row validator. The reviewed disposable SCRAM fixture failed with `source_outside_read_window`. | A candle-only SQL alignment predicate excludes the event before the payload cursor can yield it. The existing off-grid authorization end, protected overlap sentinel, connected identity, unavailable receipt, transaction and timeout assertions were retained. |
| 03, 04, 49 | Independent startup probe used an empty synthetic policy and observed that the CLI accepted an unrelated registry and created a missing registry. | The trusted launcher independently pins an owner-enrolled deployment record binding paths, stable root and SQLite file identities, logical root and quota. Existing files are opened with SQLite `mode=rw`. Tests refuse a copied registry, missing registry, hard link, and in-place file or root substitution. This establishes fixture-level defensive admission. The separately restricted replay still constructs its own disposable coordinator, so the joined restricted launcher/deployment trace remains open. |
| 08, 09, 11 | An absent mark reached the strategy callback before the engine diagnosed missing data. An unresolved equal-time trade revision raised `execution_conflict`, and the open Windows shard handle masked the original error with WinError 32. | An actual registered two-market coordinator replay retains all three fold audits under the original acquisition and marks the affected trade or mark evidence unavailable. The first affected fold reaches no strategy callback or result publication. Conflicts and missing native marks receive durable `INSUFFICIENT`. A closed iterator releases verified scratch on error. Invalid financial prices and revision-resource overflow remain integrity or resource errors. |
| 24, 27, 41 | A known underpowered frozen plan consumed authorization and reached source construction. | A registered unsupported power plan records a zero-read denial before access consumption or opening the source. A test injects the typed preflight result into the complete registered synthetic coordinator. The base frozen engineering fixture without power registration continues to release `RECORDED`. |
| 28 | A real subprocess exit at manifest promotion left a partial public directory. A SQLite terminal-insert failure left the release and its attempt terminal in different transactions. | Manifest-last artifacts are flushed in a private directory and atomically promoted together. The development release pin and terminal transition share a transaction. Recovery uses the existing replay lock and authorized metadata only. Tests kill a development process inside SQLite finalization and a frozen process before directory promotion. Verification denies an unregistered output, repeated recovery is idempotent, and a consumed frozen grant remains consumed. |

[Startup baseline probe](p1d_reviewed_registry_admission_probe.py) ·
[Startup baseline output](p1d_reviewed_registry_admission.json) ·
[Deployment tests](../../../tests/test_p1d_deployment.py) ·
[Coordinator tests](../../../tests/test_p1d_runner.py) ·
[Atomic publication tests](../../../tests/test_p1d_reports.py) ·
[Disposable SQL test](../../../tests/test_p1d_postgres.py)

## Remaining obligations at 08007f7

The later closure revision satisfies W10-03 in the joined synthetic and
disposable scope and leaves 26 partial rows. Its [exact report](p1d_closure_376819d.md)
and the executed matrix give the current state.

At this earlier checkpoint the 27 partial rows each retained an executable gap. This table records the
dominant next dependency. Several cases also require independent review.

| Scenario | Remaining prerequisite and category |
| --- | --- |
| W10-01 | One restricted-worker trace joining invalid, revoked, expired and overlapping grants with both provider and consumer callback denial. Integration and independent evidence. |
| W10-02 | Full dual-provider lookahead, positive lag and warmup/padding matrix. Integration evidence beyond the new SQL grid case. |
| W10-03 | Launch the restricted disposable SCRAM exercise using the same physical registry enrollment and exact CLI launcher. Integration and OS deployment evidence. |
| W10-04 | Joined restricted multi-worker one-shot race and immutable deployment policy. Integration and separate real authorization. |
| W10-05 | Exact source counts and contamination at all intermediate accounting and finalization boundaries. Remaining process-level evidence. |
| W10-06 | Same-byte symlink and parent substitution under restricted identity, with descriptor and pre-hash spies. Host fixture permissions and integration. |
| W10-08 | Combined adverse and repaired acquisitions across actual financial arms and cost scopes with verified funding schedules. Remaining engineering integration and F07 sign-off. |
| W10-09 | Required-feature abstention and optional-feature independence on the same retained late-repair dataset across markets. Integration and independent evidence. |
| W10-11 | Full equal-time alias/revision permutations in one disposable same-view acquisition. Integration evidence. |
| W10-14 | Complete amendment, freeze and stage-specific negative lineage cases. Implementation and verification. |
| W10-17 | Registered study fitting for ambiguous, timed-out and terminal labels. Implementation and independent evidence. |
| W10-18 | Positive lag, common warmup, per-profile masks and actual fit in one registered study. Implementation and integration. |
| W10-19 | Direct shared-engine parity across pending orders, ambiguous exits, native mark liquidation and terminal protection. Independent integration evidence. |
| W10-24 | Complete planned/realized support and protected callback matrix with a genuine registered prior basis. Integration and separate real evidence authorization. |
| W10-26 | Joined frozen qualification with actual reported and estimated funding, schedule changes, sizing and all financial reconciliations. Integration and real qualified evidence remain separate. |
| W10-27 | Deployment-bound candidate and actual control, power, risk and funding gates across exact release statuses. Implementation, integration and owner authorization. |
| W10-28 | Private stage cleanup after worker death and additional optional diagnostic, publication and frozen registry fault boundaries. Implementation and process-level evidence. |
| W10-29 | Exact hard memory and transient-storage enforcement, lifecycle and owner-provisioned host evidence. Implementation and infrastructure. |
| W10-32 | Recursive multi-market decision history with reversed equal-time conflict delivery and pinned outcome repair. Independent integration evidence. |
| W10-33 | Rewarm after UNKNOWN and conflicting observations through both candidate and EMA with exact intent/provenance checks. Independent integration evidence. |
| W10-34 | Actual fill and adjudication parity with revised OHLC provenance and matched fee/slippage witnesses. Independent integration evidence. |
| W10-36 | Restricted deployment-bound launcher with simultaneous multiple markets and denied adverse provenance permutations. Integration and deployment. |
| W10-39 | Original official ledger, interruption handling and screening under the real hard-limited supervisor. Infrastructure, implementation and owner compute approval. |
| W10-40 | Positive native supervisor admission and full refusal/cleanup matrix. Implementation, infrastructure and authorization. |
| W10-41 | Joint supported and underpowered aligned results with economics through the actual workflow. Integration and separate official detection evidence. |
| W10-44 | Market-scale asymmetric funding padding combined with positive lag and pre-read parity. Integration evidence. |
| W10-49 | Restricted shadow-registry, same-byte symlink, parent and digest substitution in the same actual coordinator trace. Integration and host fixture permissions. |

W10-25 and W10-30 remain blocked. W10-45 remains a P1-E downstream
prerequisite. F07 and F12 scoped sign-offs and real empirical qualification
remain open. No actual protected data or official seed was opened.

## Native resource gate

The independent reviewed-head probe exercised the registered 128 MiB working
set and a 32 MiB control. A fresh candidate run repeated three suspended,
job-attached workers at the approved 128 MiB cap. Sampled current memory in
all three reached exactly 134,217,728 bytes. Kernel lifetime peaks were
134,221,824, 134,225,920 and 134,225,920 bytes. All three exceeded the exact
ceiling. The 32 MiB control also exceeded its ceiling by one 4 KiB page in
the candidate run. A current-memory poll alone misses these violations.

The non-administrative host denied `fsutil quota query C:`, WSL returned
access denied, and the Docker Linux engine was unavailable. The benchmark
private-commit and scratch measurements cannot establish exact hard quotas.
The Linux cgroup memory controller accounts a wider set of memory charges
and has documented transient overshoot behavior. An alternate interpretation
of the approved resident/commit metrics requires explicit review.
[Windows hard-working-set API](https://learn.microsoft.com/en-us/windows/win32/api/memoryapi/nf-memoryapi-setprocessworkingsetsizeex) ·
[Linux cgroup v2 memory controller](https://docs.kernel.org/admin-guide/cgroup-v2.html#memory-interface-files)

The trusted operator can run the following read-only Windows preflight on a
candidate isolated volume and verify permissions before proposing changes.
The first command checks status without modifying quotas. The second runs a
short synthetic allocation probe with no data or official work.

```powershell
fsutil quota query '<isolated-volume-letter>:'
python -B -m docs.engineering.evidence.p1d_host_working_set_boundary
```

Provisioning hard registry and transient quotas, including the SQLite
journal, requires an owner-controlled dedicated research volume and
permission boundaries that account for both owners and all paths.
Working-set enforcement must first demonstrate a real exact ceiling under
the current approved metric. Any host or resource-contract change needs
approval before provisioning or official execution. The official native
positive path remains unimplemented and fail-closed.
[Probe](p1d_host_working_set_boundary.py) ·
[Independent baseline samples](p1d_host_working_set_boundary.jsonl) ·
[Candidate samples](p1d_closure_08007f7_host.json)

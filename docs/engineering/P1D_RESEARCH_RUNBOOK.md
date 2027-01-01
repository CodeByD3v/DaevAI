# P1-D synthetic engineering runbook

P1-D uses 4h UTC folds. For historical replay and the existing 1h EMA control,
use the existing [backtesting guide](../BACKTESTING.md). This procedure is for a
local synthetic fixture with an enrolled coordinator.

## Reproduce the synthetic lifecycle

From the repository root, use the project's existing virtual environment.

```powershell
python -B -m pytest -p no:cacheprovider -q tests/test_p1d_runner.py tests/test_p1d_snapshots.py
python -B -m research.runner --help
```

The fixture registers a study, enrolls an immutable policy, acquires and verifies a
snapshot, runs three chronological folds, compares candidate/EMA/take-all and cash,
applies preregistered costs, and repeats against the same retained data with the live
source disabled. The two report projection digests must match. Fixture data, database
and outputs are temporary. [Fixture source](../../tests/test_p1d_runner.py)

For an explicitly enrolled disposable PostgreSQL development source, set
`DAEVAI_RESEARCH_DATABASE_URL` and `DAEVAI_RESEARCH_SOURCE_REVISION` under the
trusted coordinator account. The grant must pin the database, TCP endpoint,
principal, schema, evidence relation and catalogue digest. The CLI uses
the PostgreSQL adapter only on the enrolled snapshot path. The retained
`run-development` command needs no SQL credentials. These settings apply
to fixture or separately authorized research sources.

## Use existing synthetic enrollments

The trusted coordinator launcher supplies absolute paths and independent
SHA-256 pins for the canonical policy and deployment enrollment. Initialize or
upgrade the local SQLite schema with the existing trusted `Registry` enrollment
path before starting runtime workers. The existing registry must contain the
registration, enrolled design, trial plans and acquisition grant. Each replay
trial needs its own enrolled ID and a fresh output directory. Keep the registry and
policy under the coordinator's filesystem permissions.

```powershell
$env:DAEVAI_RESEARCH_ROOT = '<absolute-private-synthetic-root>'
$env:DAEVAI_RESEARCH_ROOT_ID = '<enrolled-root-id>'
$env:DAEVAI_RESEARCH_REGISTRY = '<absolute-registry.sqlite>'
$env:DAEVAI_RESEARCH_POLICY = '<absolute-active-policy.json>'
$env:DAEVAI_RESEARCH_POLICY_SHA256 = '<independent-policy-digest>'
$env:DAEVAI_RESEARCH_QUOTA_BYTES = '<approved-quota-in-bytes>'
$env:DAEVAI_RESEARCH_DEPLOYMENT = '<absolute-owner-enrolled-deployment.json>'
$env:DAEVAI_RESEARCH_DEPLOYMENT_SHA256 = '<independently-enrolled-deployment-digest>'

python -B -m research.runner plan --registration '<registration-id>'
python -B -m research.runner snapshot --grant '<synthetic-extraction-grant>' --out (Join-Path $env:DAEVAI_RESEARCH_ROOT 'fixture-snapshot')
python -B -m research.runner run-development --registration '<registered-replay-id>' --trial '<trial-id>' --snapshot '<acquisition-id>' --out (Join-Path $env:DAEVAI_RESEARCH_ROOT 'fixture-run')
python -B -m research.runner verify --registration '<registered-replay-id>' --run '<returned-run-id>'
```

Generate deployment enrollment once as the trusted owner, after confirming
the physical registry and retained root. Run this in the owner enrollment shell
with the paths above. The exclusive create refuses an existing enrollment.
Record the printed digest in the restricted launcher configuration.

```powershell
python -B -c 'from os import environ as e; from pathlib import Path; from research.deployment import deployment_record; from research.manifest import digest; record = deployment_record(Path(e["DAEVAI_RESEARCH_REGISTRY"]), Path(e["DAEVAI_RESEARCH_ROOT"]), e["DAEVAI_RESEARCH_ROOT_ID"], int(e["DAEVAI_RESEARCH_QUOTA_BYTES"])); f = Path(e["DAEVAI_RESEARCH_DEPLOYMENT"]).open("xb"); f.write(record); f.close(); print(digest(record))'
```

Keep launcher settings, the enrollment file, and the registry and root parent
names under owner-controlled permissions. Enroll again after an authorized
physical move, restore or replacement. The runtime opens an existing admitted
registry and treats aliases and identity changes as `deployment_identity_mismatch`.

Register the exact acquisition, content and manifest pins in the replay policy and
registration before executing the replay. Equal content from another acquisition
needs its own authorization. Verify checks the registered report release and its artifact
hashes. Snapshot coverage is bound to the retained data. The local `DatasetStore.audit`
API can recompute coverage after restart, using a scoped development lease and a fresh
audit ID. Repeating an audit leaves the original coverage and snapshot unchanged.

Each coordinator registry allows one active replay. A concurrent request returns
`replay_worker_busy` before opening inputs or consuming its enrolled trial.

For the separately enrolled full synthetic prospective fixture, the owner pins the
registration and freeze, exact synthetic content commitment, replay code, candidate,
and release policy. The approved command consumes the freeze once.

```powershell
python -B -m research.runner evaluate-frozen --freeze '<enrolled-synthetic-freeze-id>' --out (Join-Path $env:DAEVAI_RESEARCH_ROOT 'fixture-frozen')
python -B -m research.runner verify --registration '<registered-synthetic-freeze-study-id>' --run '<returned-run-id>'
```

The full fixture returns `RECORDED` and releases only `decision.json` and its
manifest. The retained metadata-only fixture still reports `INSUFFICIENT`.
A consumed or contaminated freeze requires a new approval and interval. The verifier
checks both registry commitments and requires an exact complete manifest digest.
Historical reports without that digest require independent evidence before reuse.
Actual prospective replay requires a separately approved source and tested OS
permissions. Current latest-row tables cannot supply missing point-in-time evidence.
Economic and venue qualification remain open.

For an interrupted frozen attempt, consult the event state and the versioned
`frozen_input_accounting` record under the coordinator principal. A denied
request has zero reads. An interrupted iterator can report observed counts
with incomplete status. An absent final journal has unknown counters.
Possible contamination or incomplete clean accounting prevents release.

An authorized operator can recover an interrupted development run or
consumed freeze after its worker exits. The coordinator takes the live
replay lock, checks the enrolled registration and verifies the physical
identity of journaled staging, scratch and any prepared report before
removing owned bytes. A recovered unregistered report never becomes an
authorized release.

```powershell
python -B -m research.runner recover-report --registration '<registered-study-id>' --trial '<interrupted-development-trial-id>'
python -B -m research.runner recover-report --registration '<registered-study-id>' --run '<interrupted-run-or-freeze-id>'
```

Supply exactly one selector. Repeat recovery preserves the terminal
disposition, trial charges and consumed-grant state. Verification
requires a committed release. The logical quota reserves report bytes
and workspace before an attempt opens inputs. It retains the charge
until owned work is removed or a committed release is verified.
A substitute, inaccessible directory or unbound nonempty path is
left in place with the charge retained. Legacy
unjournaled output requires separate operator reconciliation. This
ledger covers new attempt payloads. Native quota enforcement is a
separate qualification step.

Registered synthetic development can request optional diagnostics
through `StudyDesign.trade_diagnostics`. An optional error is
recorded as `partial` or `unavailable`. Required reports retain
the booked financial results when the process can finish publication.
A killed worker leaves no eligible release.

For a local Linux qualification candidate, use the
[Ubuntu VM supervisor setup](P1D_UBUNTU_SUPERVISOR_SETUP.md).
The guide runs a synthetic feasibility preflight. Official execution
also requires native hard-limit qualification, independent preflight
and separate owner compute authorization.


For legacy reports registered before publication journaling, an authorized
coordinator can check the exact manifest and bytes and add an immutable
local quota entry. Use the original registration, run, bound storage root
and current authorized principal. Verify both output and receipt before
enrolling further quota-bearing work.

```powershell
python -B -m research.runner account-legacy-report --registration '<registered-study-id>' --run '<legacy-released-run-id>'
```

Repeat accounting verifies the same bytes and charge. Unpinned or changed
material requires an authorized investigation. Newly registered releases
require the prepared publication journal and exact live verification.
Process death before inode binding leaves an empty placeholder intact.
Recovery records the observed identity, retires the consumed attempt,
and frees the reserved payload capacity. Nonempty, inaccessible or
substituted paths remain subject to trusted inspection.
[Local verification](evidence/p1d_nopush_acceptance_9c5cf53.md)

## Run a bounded engineering control pilot

```powershell
python -B -m tools.benchmark_p1d --out '<fresh-synthetic-output-directory>' --workloads stochastic-controls-pilot --repeats 2
python -B -m docs.engineering.evidence.p1d_ir27_integrity_probe --pilots '<same-output-directory>' --archive '<fresh-archive.json.gz>'
```

The pilot executes one replication per scenario with pilot-only seed domains.
The matrix coordinator enrolls exact programme names and commitments in
one bounded engineering ledger before starting workers. A failed or
interrupted reservation still consumes its enrolled allocation.
Its output includes a summary and a SQLite ledger with exact artifacts.
The current v3 fixture uses master seed `20261229`, one immutable
replication history, independently seeded missingness and fold-local
label permutation. The second command opens the two pilot ledgers
read-only, verifies completed engineering status and compares exact
canonical artifacts. On Windows the supervisor assigns a
Job before starting the worker and pins BLAS threads to one. The result
separately reports committed memory, observed working set, SQLite, journal
and scratch high-water marks. Check the supervisor state and terminal
ledger before treating a pilot as completed.

An invalid artifact prevents terminal publication and records
`control_artifact_integrity` against the affected attempt and programme.
The ledger retains raw attempts for inspection after failure or
interruption. Run a new engineering fixture with a fresh output
directory when reproducing evidence.

Official admission is controlled by the registry. Without a matching
host envelope it returns `control_host_unqualified`. Matching local
envelope fixtures still return `control_supervisor_unqualified`.
A qualified supervisor must demonstrate exact process-tree working-set
and hard transient storage enforcement under the independently reviewed
execution configuration. The latest pilot projects below the provisional
wall-time cap on the engineering workstation. Official execution also
requires separate owner approval. Pilot timings and outcomes remain
engineering evidence. [Measured budget and host requirements](P1D_CONTROL_COMPUTE_PROPOSAL.md)

See the [implementation acceptance record](P1D_WALK_FORWARD_ROBUSTNESS_ACCEPTANCE.md)
and [executed traceability](P1D_WALK_FORWARD_ROBUSTNESS_RESULTS.md) for the status
of the resource, security and statistical checks.
## Recover a development snapshot publication

Use the existing owner-controlled replay root and registry. Resolve the
interrupted acquisition ID from that registry's acquisition journal. Use an
active snapshot grant with the original requester, source, read windows,
markets, evaluation, and parent pin. A renewed grant can change its grant
identifier and validity while preserving that exact footprint.

```powershell
python -B -m research.runner recover-snapshot --grant '<active-snapshot-grant>' --acquisition '<journal-acquisition-id>'
```

A successfully verified prepared acquisition returns its original
acquisition, content and manifest reference. Repeating this command returns
the same reference after verification. `acquisition_in_progress` means a
live worker still holds the lock. A pre-seal interruption returns
`acquisition_interrupted` and preserves the known source accounting. A
corrupt or conflicting publication returns `snapshot_integrity` and
retains the rejected journal and bytes. Use a fresh destination if an
authorized re-extraction is required. A possibly populated unsealed stage
retains its reservation while scoped cleanup is pending. Recovery does
not open an upstream provider or a consumed frozen access.
[Exact restart fixtures](../../tests/test_p1d_acquisition_recovery.py)

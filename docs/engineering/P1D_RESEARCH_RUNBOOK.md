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

## Use existing synthetic enrollments

The coordinator operator supplies the absolute paths and the independently pinned
SHA-256 of the canonical policy. The SQLite registry must already contain the
registration and enrolled design, trial plans and acquisition grant. Each replay
trial needs its own enrolled ID and a fresh output directory. Keep the registry and
policy under the coordinator's filesystem permissions.

```powershell
$env:DAEVAI_RESEARCH_ROOT = '<absolute-private-synthetic-root>'
$env:DAEVAI_RESEARCH_ROOT_ID = '<enrolled-root-id>'
$env:DAEVAI_RESEARCH_REGISTRY = '<absolute-registry.sqlite>'
$env:DAEVAI_RESEARCH_POLICY = '<absolute-active-policy.json>'
$env:DAEVAI_RESEARCH_POLICY_SHA256 = '<independent-policy-digest>'
$env:DAEVAI_RESEARCH_QUOTA_BYTES = '<approved-quota-in-bytes>'

python -B -m research.runner plan --registration '<registration-id>'
python -B -m research.runner snapshot --grant '<synthetic-extraction-grant>' --out (Join-Path $env:DAEVAI_RESEARCH_ROOT 'fixture-snapshot')
python -B -m research.runner run-development --registration '<registered-replay-id>' --trial '<trial-id>' --snapshot '<acquisition-id>' --out (Join-Path $env:DAEVAI_RESEARCH_ROOT 'fixture-run')
python -B -m research.runner verify --registration '<registered-replay-id>' --run '<returned-run-id>'
```

Register the exact acquisition, content and manifest pins in the replay policy and
registration before executing the replay. Equal content from another acquisition
needs its own authorization. Verify checks the registered report release and its artifact
hashes. Snapshot coverage is bound to the retained data. The local `DatasetStore.audit`
API can recompute coverage after restart, using a scoped development lease and a fresh
audit ID. Repeating an audit leaves the original coverage and snapshot unchanged.

Each coordinator registry allows one active replay. A concurrent request returns
`replay_worker_busy` before opening inputs or consuming its enrolled trial.

The `evaluate-frozen` entry point currently releases only the registered synthetic
metadata fixture. It consumes the freeze once and reports `INSUFFICIENT`. Actual
prospective replay requires a separately approved source, isolated permissions and release
workflow. Current latest-row tables cannot supply missing point-in-time evidence.
Economic and venue qualification remain open.

See the [implementation acceptance record](P1D_WALK_FORWARD_ROBUSTNESS_ACCEPTANCE.md)
and [executed traceability](P1D_WALK_FORWARD_ROBUSTNESS_RESULTS.md) for the status
of the resource, security and statistical checks.

# P1-D / W10 implementation and acceptance

**Status** Implementation in progress. Independent acceptance and owner sign-off remain open.

## Baseline and authorization

Fetched main `36cc63f08977904231fa20e8ab5689dd532b64f9` is the PR #26 merge. Its tree is
identical to the independently reviewed head `e4c39afb41fead829a39d82d731c6df253eae58a`.
PR #25 merged at `803247334741b919ddedb011ec29e726bec4b1fa`. The implementation branch
is `codex/p1d-walk-forward-robustness`, created in a separate worktree.

The owner explicitly approved D1–D7 and the §5A control policy in the P1-D implementation
directive, §1. The 600-replication per-scenario design is approved subject to a separate
aggregate compute budget and preflight. Current engineering evidence is limited to synthetic
inputs and disposable PostgreSQL. Development market data, prospective evaluation, real
experiments, production access and deployment each require their own approval.
[Pinned specification](https://github.com/CodeByD3v/DaevAI/blob/36cc63f08977904231fa20e8ab5689dd532b64f9/docs/engineering/P1D_WALK_FORWARD_ROBUSTNESS_SPECIFICATION.md) · [Scenario traceability](P1D_WALK_FORWARD_ROBUSTNESS_TRACEABILITY.md)

## Stage 0 integration plan

| Planned implementation | Scenarios and expected test locations | Reuse and trust boundary |
| --- | --- | --- |
| `research/contracts.py`, `manifest.py`, `access.py`, `registry.py` | W10-01–06 and W10-14–15 in `tests/test_p1d_access.py` and `tests/test_p1d_registry.py` | Bind coordinator-owned policy, authenticated requester, exact grant and acquisition pins before opening any data source. No policy bypass through candidate or CLI arguments. Local durable registry journals freeze consumption and reserves trial work atomically. |
| `research/datasets.py`, `coverage.py` | W10-07–13 and W10-46–49 in `tests/test_p1d_coverage.py` and `tests/test_p1d_snapshots.py` | Follow P1-A TCP identity, read-only repeatable-read and native mark qualifications. Reject unauthorized physical shard bounds even before checksum reads. Preserve independently verified immutable pins and qualified family-specific versions. Existing collector remains separate. |
| `research/folds.py`, `replay.py`, `runner.py` | W10-16–21 and W10-32–36 in `tests/test_p1d_folds.py` and `tests/test_p1d_replay.py` | Use P1-C sealed selections for worker inputs and the existing Backtester for financial state. The engine callback bridge reads only slot identity and releases already fixed intents. Worker receives no execution prices, database credential or protected file handle. |
| `research/robustness.py`, `reports.py` | W10-22–28 and W10-37–43 in `tests/test_p1d_robustness.py`, `tests/test_p1d_controls.py`, `tests/test_p1d_reports.py` | Align fixed portfolio rows from existing accounting, independently check inference and power, pin policy and seeds, then publish authorized deterministic results manifest-last. Frozen verification is provenance/report-only. |
| Resource enforcement and `tools/benchmark_p1d.py` | W10-29–31 and W10-44–45 in `tests/test_p1d_limits.py`, benchmark records and regression transcripts | Metadata preflight precedes reads; verify decoded limits at runtime. Keep the 250,000-candle joint arm cap. Full-universe P1-E capacity is a separate open prerequisite. |

The traceability document retains the individual W10-01–49 fixtures and independent oracles.
This plan does not mark any scenario as executed.

### Executed baseline checks

Both baseline collections used the application tree at `36cc63f08977904231fa20e8ab5689dd532b64f9`
on Windows, CPython 3.11.9, with `python -B -m pytest -p no:cacheprovider -q -rs`.

| Run | Actual outcome |
| --- | --- |
| Standard, `DAEVAI_RUN_DB_TESTS=0` | 1,043 passed, 24 skipped in 100.37 s. Each skip required opt-in PostgreSQL integration. |
| Local database, first setup | Alembic configuration refused startup because the isolated worktree had no required venue settings. PostgreSQL was stopped; no tests were attributed to this attempt. |
| Local database, fresh loopback PostgreSQL 18 with dummy venue settings, `DAEVAI_RUN_DB_TESTS=1` | 1,067 passed in 101.33 s, zero skips, migration head `d7e2b4f9a601`. The disposable server stopped after verification. |

### Stage 1 test-first checkpoint

The newly authored `tests/test_p1d_access.py` and `tests/test_p1d_registry.py` were run
with the same pytest options before adding the `research` package. Both failed
collection with `ModuleNotFoundError: No module named 'research'` (exit 2).

`73719c969d58587f359724b41c25f4dcd107b32e` adds the coordinator foundation.
The focused access and registry run passed 12 tests in 0.88 s, scoped Ruff and MyPy
passed, and the standard suite passed 1,055 tests with 24 PostgreSQL-only skips
in 79.75 s. A separate retry-denial assertion reproduced the missing denial
journal entry before the fix. These checks do not exercise the database exporter,
physical shard admission, real permissions isolation or later-stage release gating.

### Stage 2 verification

At `a53e989e261bb7421ca97fbeef390d70e7aa8b8c` the focused standard checks
passed 17 cases and skipped one opt-in database case. The PostgreSQL 18
fixture passed on loopback at application head `d7e2b4f9a601`. It committed
a later mark repair in a separate connection and observed the old mark
in the enrolled read-only transaction, then the new mark in a new view.
The synthetic tests cover byte equality, content/acquisition distinction,
unauthorized reuse, corrupted bytes, an interrupted publication, and scoped
recovery. The coverage fixture independently counts missing and unknown bars.

The first full standard attempt stopped making progress after 792 results
and was interrupted. Three nearby existing paper checks passed in isolation.
The full retry used `python -B -m pytest -p no:cacheprovider -v -rs -o faulthandler_timeout=25`
with the next-stage test file excluded. It passed 1,060 tests with 25
PostgreSQL-only skips in 72.59 s. The database fixture uses a typed evidence
relation created only in the disposable test database. Existing latest-row
application tables cannot serve as an implicit as-of source.

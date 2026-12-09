# P0-D provenance and reproducibility

**Final acceptance review, 2026-12-09.** Canonical review is
[PR #12](https://github.com/CodeByD3v/DaevAI/pull/12) from
`codex/phase-4-1-p0-d`. The reviewed implementation was
`42d5ab48da553ef26a0f7646bc094ef06d11e03a` on main base
`f7d6ee8b68fe16724d032289c9b1ee475a6d307d`.

## Version provenance

At the reviewed commit, a checkout with an unavailable Git executable returned
its stale `VERSION` stamp. A checkout now obtains its revision and dirty state
from Git. A failed revision probe yields `source=unknown`. If the revision is
known but the status probe fails, the manifest keeps the Git revision with
`dirty=null` and the printable version has an `-unknown` suffix. Revisions with
verified edits have a `-dirty` suffix. A directory without Git metadata may
report a valid `VERSION` as `source=release_stamp` with `dirty=null`. A missing or
invalid stamp yields unknown provenance. The collector performs the bounded
Git probes off the event loop and logs source and dirty status without a schema
change. The existing release builder and archive checksum still apply.

## Manifest and fingerprints

Manifest schema 2 records the run UUID, UTC start time, code provenance, Python
and relevant package versions, and the Alembic revisions when the bounded
read-only probe succeeds. It records every `BacktestConfig` field, the EMA
strategy identifier and its resolved parameters, and the effective warmup and
funding policies. The configuration identifies when strict mode disables
snapshot fallback and assumed funding. The scope records the source and
availability of loaded funding evidence. A run that reaches the engine records
actual charge counts by rate and price source. The manifest is built from
explicit research fields and omits database URLs, environment settings and raw
CLI namespaces.

| Fingerprint | SHA-256 input |
| --- | --- |
| `inputs_sha256` | Existing streaming format. Each compact JSON record ends with LF. Records are grouped by kind, with symbols sorted within each kind and each symbol's loader order retained. Candle records include open time, OHLC, volume and taker-buy volume for every coverage-qualified candle, including warmup and symbols later excluded by strict funding. Funding records include normalized settlement time, rate, rate source and settlement mark price. Unresolved funding issue timestamps are separate records. |
| `configuration_sha256` | Canonical JSON of the complete resolved backtest configuration, strategy identifier and parameters, warmup policy and effective funding policy. |
| `research_scope_sha256` | Canonical JSON of the resolved UTC millisecond window, warmup load floor and count, universe rule, sorted requested/candidate/selected/qualified/replayed symbols, universe exclusions, per-symbol coverage and candle/funding exclusions, funding source and table availability, and unresolved issue timestamps. A null requested-symbol list represents automatic selection from stored candles. |
| `universe_symbols_sha256` | The existing hash of the sorted unique selected symbol list. |

The JSON object hashes use sorted keys, compact separators and UTF-8 encoding.
The UUID, start time, source identity, runtime versions, schema probe result and
artifact bytes are recorded separately from these deterministic fingerprints.
Hashes let reviewers compare normalized inputs and settings. Reproduction also
requires retaining the data, code and compatible runtime. Database reads can
span multiple transactions, so these hashes do not certify an immutable
snapshot or reconstruct original rows.

## Publication and outcomes

The reviewed writer could leave a generation-one manifest alongside
generation-two metrics after an interrupted rewrite. The CLI now reserves a
new output directory before loading data and rejects any existing path before
starting a run. It stages the artifacts on the same filesystem, records each
file's SHA-256 and byte size from the completed bytes, and renames the final
manifest into place after the artifacts. The four existing artifact formats
are unchanged.

| Outcome | Exit code | Published output |
| --- | --- | --- |
| Replay completed | 0 | Manifest and the four existing artifacts |
| Universe selection has no eligible symbols | 1 | Insufficient-data manifest with no artifacts |
| Candle coverage fails or required funding history is unavailable | 2 | Insufficient-data manifest with no artifacts |
| Strict funding excludes all coverage-qualified symbols | 2 | Insufficient-data manifest and the four existing artifacts |
| Output path already exists | 1 | Existing contents are preserved and the CLI reports that no run started |
| Interrupted write or unexpected failure after reservation | Error or interruption | The final manifest is absent and the directory is incomplete |

One output directory identifies one attempt. A failure after reservation can
leave staged or partial files. Consumers should use `manifest.json` as the
completion marker and verify the listed hashes before using the artifacts.
Retries use a fresh output path. Argument parsing failures occur before
reservation.

## Verification

Explicit baseline collection at the reviewed commit found **723 tests**. The
final default discovery found **744 tests**, an increase of 21. Eight new
cases replace one provenance fallback case, one case checks collector thread
placement, and 13 new report cases exercise fingerprints, coverage metadata,
early outcomes, reuse and interruption, secret exclusion, and financial
parity. Existing CLI cases also verify byte sizes and hashes for all four
artifacts, stable fingerprints across symbol ordering, and strict funding
exclusions. The real PostgreSQL coverage verifies the Alembic revision probe.

The full suite passed **744 tests in 40.63 s** with **zero failures or skips** on an
isolated disposable PostgreSQL 18.6 database migrated to `d7e2b4f9a601`, with
`DAEVAI_RUN_DB_TESTS=1`. Scoped Ruff and MyPy `--explicit-package-bases`, Bash
syntax checks for the three `deploy/*.sh` scripts, and `git diff --check`
passed. Bash only parsed the scripts.

## Production qualification

Host installation of a verified archive, previous release backup/restore and
rollback rehearsal, runtime provenance checks, and representative resource
qualification remain open. P0-C venue-history qualification and its corrected
baseline rerun also remain open. The report tests cover the local outputs and a
disposable PostgreSQL database.

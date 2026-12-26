# P1-B / W06 per-trade diagnostics implementation acceptance

**Status** P1-B / W06 is merged. Local engineering verification passed on the pinned implementation.
Funding, venue, economic and deployment qualification remain open.

## Repository merge

PR #24 merged on 2026-12-20 at 13:45:36 UTC as `d076cceb6ab38268f739bb61ca225272976d398e`. The merge
tree matches the final PR head `7770be050853fdb46974728c12c04485390c2652`. The test and benchmark results
below retain their original revision labels. The 950-test disposable PostgreSQL suite and all four frozen
projections apply to the tested fix revision `6fbd5d6e6ddffc95fd037ee2fedd3381a681673e`. The review
matrix retains the initial disabled stress-trade overage and the passing isolated repeat. [Merged PR](https://github.com/CodeByD3v/DaevAI/pull/24) · [Review verification](#independent-review-follow-up)

The last documented deployed revision is owner-reported `d20e82d84e3b85446ea87f8e49685213eb8c305b`.
[Server evidence](evidence/2026-12-14_f05_server_operational_evidence.md)

## Pinned scope

Audited main is `29dcc2cf5c4d47907beff27272e88927776b67eb`. Owner decisions D1–D5 and clarifications B01–B04 are
recorded in the specification pinned before application work at `fcdf94fe1bc4f4bf4e2a56d97bb2ccf49db52337`.
The performance checkout for the initial review submission was `8c092aa9ead6b6c0158380c721ae926d885c3d31`.
Changes between that checkout and initial PR head `50f75960f4becf65578df81d2383cafcd5588219` covered
documentation, evidence and restart support in the benchmark harness. [Approved specification](P1B_PER_TRADE_DIAGNOSTICS_SPECIFICATION.md)

The CLI retains manifest version 3. `--trade-diagnostics` with `--out` enables version 1 sidecars for a completed
replay. The in-memory API exposes the same observer through `Backtester.run(capture_diagnostics=True)`. Intake
remains non-executing and the existing source, identity, scope, coverage and paired pin checks run before any
strategy callback. Diagnostic capture uses only the chosen replay events. Financial records, trading policy,
schema, dependencies and paper code keep their audited contracts.

This branch uses synthetic test and benchmark inputs. Its evidence does not establish venue accuracy, research
eligibility, strategy edge, execution parity or deployment suitability.

## Behavioral and numerical evidence

The projection was first run before application edits on the specification commit, whose replay source matches
audited main. The retained generator uses seed `202612191`. Each mode has 400 cases and 6,328 completed trades.
The projection includes every original trade and result field, each equity sample and the original strategy
callback order and returned intents. New optional diagnostic state is excluded from the financial projection.
Capture enabled and disabled reproduce both frozen hashes.

| Mode | SHA-256 of the frozen projection |
| --- | --- |
| Trade | `40e58c73511034c36edaef0aae344310f56e6974fb0e1f901b4961d023b79d50` |
| Mark | `cbfe507a3727e0fdcc966bd7de03181616cf730b7ad3517ee2683401e97aff12` |

The frozen random suite uses equal mark and trade inputs. Targeted synthetic replays separately cover divergent mark
crossings, the P1-A opening-budget fixture and competing slots. The existing P1-A suite provides the broader
admission, funding, liquidation and publication regressions. The result does not imply parity between modes,
exchange and simulated execution, or equivalence across financial policies. [Projection](../../tests/test_p1b_differential.py) · [Requirement and scenario results](P1B_PER_TRADE_DIAGNOSTICS_TRACEABILITY.md)

The audited entry validator still rejects missing targets and expiry for new intents. Downstream fixture tests
exercise stop-only and no-expiry positions and preserve null target, target distance and expiry during STOP and
END. The test-only validator override isolates the downstream optional-value contract without changing
the deployed entry policy. The report uses the selected OHLC evidence and existing P1-A trigger data where
available. It leaves unsupported trigger observations and exit clocks empty. PnL attribution uses the
booked path, with execution slippage already embedded, signed funding deducted once, and the liquidation cap
separate from execution PnL.

## Verification commands

On 2026-12-19 the standard suite completed with 917 passed and 24 opt-in PostgreSQL skips in 63.49 seconds.
The complete suite against fresh PostgreSQL 18.6 at Alembic head `d7e2b4f9a601` completed with 941 passed and
zero skipped in 85.63 seconds. It exercised the opt-in CLI with synthetic pinned PostgreSQL replay and
non-executing intake. Wrong connected identity, substituted evidence, independent scope-pin drift and changed
trade, funding or mark observations still rejected before replay. The retained independent opening-ledger probe
passed all 200 seeded cases. Ruff was clean. MyPy was clean across 144 source files. The documentation checker
resolved the relative paths, heading anchors and pinned Git references in the changed Markdown files.
Git whitespace validation was clean.

Run from the implementation checkout. The integration command uses a new local PostgreSQL 18.6 cluster bound
to `127.0.0.1`, a disposable database and a synthetic role. The benchmark calls the same CLI using the already
generated, pinned P1-A synthetic database; its read-only measurements are separate from the integration mutations.

```powershell
python -B -m pytest -p no:cacheprovider -q -rs --tb=short
python -B -m tests.p1a_probes.opening_budget_review
python -B -m ruff check --no-cache .
python -B -m mypy --no-incremental --cache-dir <scratch-cache> --explicit-package-bases .
git diff --check 29dcc2c

$env:DATABASE_URL = 'postgresql+asyncpg://p1a_test@127.0.0.1:55496/postgres'
$env:BINANCE_API_KEY = 'synthetic-fixture'
$env:BINANCE_API_SECRET = 'synthetic-fixture'
$env:BINANCE_TESTNET = 'true'
$env:ENVIRONMENT = 'local'
$env:DAEVAI_RUN_DB_TESTS = '1'
python -B -m alembic upgrade head
python -B -m alembic current
python -B -m pytest -p no:cacheprovider -q -rs --tb=short
```

## Resource results

All six cases met the approved limits. Each mode and shape has five measured fresh workers per variant.
The comparison includes base artifact checksums, configuration, input and scope digests, loaded rows and SQL
query counts. Those values match audited main across every scored sample. The two sidecar checksums match
across enabled reruns. Trade compatibility issued zero mark queries throughout. The environment was Windows
x64, Python 3.11.9 and disposable PostgreSQL 18.6. [Per-worker measurements, results and hashes](evidence/p1b_benchmark_matrix.json)

| Shape and mode | Main median (s) | Off median (s) | On median (s) | Off peak RSS delta (MiB) | On peak RSS delta (MiB) | SQL queries / mark queries |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Small trade | 0.835 | 0.839 | 0.934 | −0.19 | −0.25 | 7 / 0 |
| Small mark | 1.101 | 1.155 | 1.192 | +0.07 | +0.12 | 25 / 1 |
| Representative trade | 39.07 | 39.10 | 39.86 | +0.17 | +1.57 | 37 / 0 |
| Representative mark | 57.13 | 54.75 | 58.73 | +0.41 | +0.30 | 151 / 13 |
| Stress trade | 62.36 | 61.00 | 62.02 | +0.04 | +0.05 | 59 / 0 |
| Stress mark | 77.02 | 76.48 | 77.73 | +0.25 | +1.27 | 241 / 21 |

The capacity comparison uses each variant's maximum measured worker peak RSS minus audited main's maximum.
The small workload grades enabled wall time. The larger workloads also grade disabled wall time and each
variant's peak RSS delta. The uncompressed sidecar sizes passed on all six workloads and on the high-turnover control.

The matrix uses the workload and generated fixtures from the [P1-A harness](../../tools/benchmark_p1a.py).
Use two clean replay checkouts for comparable provenance checks. `<baseline>` is audited main and
`<candidate>` is the pinned implementation. The registry contains only the generated workload pins. Its names are
`small`, `representative` and `stress`. Supply absolute paths and set `DATABASE_URL` to the seeded disposable
loopback benchmark database. The separate reduction and optional serialization timings are nested in the replay
and publication timings respectively.

```powershell
python -B -m tools.benchmark_p1b --baseline <baseline> --candidate <candidate> `
  --baseline-sha 29dcc2cf5c4d47907beff27272e88927776b67eb `
  --candidate-sha 8c092aa9ead6b6c0158380c721ae926d885c3d31 `
  --postgres 18.6 --evidence <synthetic-registry> --out <fresh-directory>
python -B -m tools.benchmark_p1b_churn --out <fresh-churn-directory>
```

The host session interrupted representative mark after 13 of its 18 workers. The resumed run used the same
database and revisions. Windows reserved the initial loopback port, so the fixture listened on another loopback
port and the synthetic registry copy updated that connection field. Dataset and scope digest pins kept their
original values. The final comparison required identical base hashes and row and query counts across the
interruption. Each variant warmed up again before measurement, and the extra warm-ups are outside the medians.
Preliminary runs that used archive provenance or preceded the final publication revision are outside the
acceptance measurements. The recorded Windows timing and memory results apply to these local synthetic workloads.

The high-churn control completed 20,000 trades and charged 40,000 settlements in each mode. A graph size
measurement over retained observer state excludes shared input candles and existing booked trades. Python's
`tracemalloc` records peak extra allocation during the observer reduction. These measurements check the
approved state and uncompressed output limits at the tested workload.

| Mode | Bytes per pending intent | Bytes per sampled open position | Bytes per completed trade, including reduction scratch | Combined sidecar bytes |
| --- | ---: | ---: | ---: | ---: |
| Trade | 83.2 | 1,103.3 | 1,572.26 | 16,929,906 |
| Mark | 83.2 | 1,103.3 | 1,540.55 | 16,909,906 |
| Limit | 512 | 2,048 | 2,048 | 31,768,576 |

All high-churn limits passed. [Raw high-churn evidence](evidence/p1b_high_churn.json)

## Independent review follow-up

The R01 and R02 regressions reproduced both findings at draft PR #24 head
`50f75960f4becf65578df81d2383cafcd5588219`. The tested fix revision is
`6fbd5d6e6ddffc95fd037ee2fedd3381a681673e`. [Requirement traceability](P1B_PER_TRADE_DIAGNOSTICS_TRACEABILITY.md#independent-review-of-pr-24)

- **R01.** In both modes, fault injection at aggregation and reconciliation confirms that the failed observer
  is released before the replay returns. A weak reference confirms the recorder is gone before the engine is
  reused. The faulted execution retains the capture-disabled base bytes. Both disabled and enabled replays
  then succeed on the same engine.
- **R02.** The long with quantity 2 and candle high `1e308` still books a target exit at 140 and 80 USDT net.
  Its measured MFE price interval remains [6, `1e308`]. The lower cash and R values remain 12 and 1.2.
  The upper cash and R endpoints are unavailable and counted separately in the portfolio and group support.
  A separate fixture overflows only R and preserves the finite upper cash endpoint. Both replay modes publish
  deterministic partial sidecars with finite numbers and the same base artifacts.

The 2026-12-20 standard run passed 926 tests with 24 opt-in skips in 59.21 seconds. PostgreSQL 18.6
at Alembic head `d7e2b4f9a601` passed 950 tests with zero skips in 79.73 seconds. All four frozen projections
passed in a dedicated run on the fix revision, reproducing the audited main hashes for trade and mark with
capture on and off. Ruff, MyPy across 144 source files and Git whitespace checks passed.

Each high-turnover rerun completed 20,000 trades and selected 40,000 funding events. Retained bytes per
open position and pending intent were 1,103.3 and 83.2 in both modes. Completed trade bytes including
reduction scratch were 1,580.51 for trade and 1,548.56 for mark. Combined sidecar sizes were 16,929,906
and 16,909,906 bytes respectively. Both controls met all approved limits. [Review high-churn measurements](evidence/p1b_review_high_churn.json)

The full resource rerun used the same audited main, synthetic pins and disposable PostgreSQL workload as
the initial acceptance. It scored five fresh workers per mode, shape and variant after warm-up. All six
workloads reproduced the original sidecar bytes, and audited main and the review revision matched base
artifacts, input and scope digests, loaded rows and SQL query counts. Trade mode continued to issue zero mark
queries. [Review matrix](evidence/p1b_review_benchmark_matrix.json)

| Shape and mode | Main median (s) | Off median (s) | On median (s) | Off peak RSS delta (MiB) | On peak RSS delta (MiB) |
| --- | ---: | ---: | ---: | ---: | ---: |
| Small trade | 0.771 | 0.768 | 0.881 | +0.02 | +0.02 |
| Small mark | 0.938 | 0.921 | 0.978 | +0.43 | +0.37 |
| Representative trade | 40.79 | 39.47 | 40.40 | −0.10 | −1.41 |
| Representative mark | 57.55 | 54.81 | 50.46 | +1.37 | +0.30 |
| Stress trade | 49.75 | 52.19 | 52.46 | +0.64 | +2.21 |
| Stress mark | 73.19 | 72.75 | 72.26 | +1.44 | −0.55 |

All enabled timing, scored peak RSS and artifact limits passed. The disabled stress trade median was 4.90%
above audited main, exceeding the 3% gate in this matrix. Loading and funding reads were among the stages
with more time in the disabled samples, despite identical query and row counts.

The isolated stress trade repeat used the same checkouts, synthetic pins, warm-up and five fresh measured
workers per variant. It passed all four gates. Median wall time was 55.33 seconds for audited main, 55.29 for
diagnostics off (0.07% below main) and 53.80 for diagnostics on. Peak RSS deltas were −0.66 MiB off and
−1.18 MiB on. Both timing sets are retained. The 3% disabled gate passed on the repeat, with a first-pass
overage under the same inputs and revisions. [Isolated stress trade repeat](evidence/p1b_review_stress_trade_repeat.json)

## Outstanding limitations and findings

- The report has no actual venue execution latency, cancellation, partial-fill or post-exit path information.
  Unknown intrabar ordering can make excursion bounds wide. Group totals reflect only accepted, replayed trades.
  The modeled clocks and fixed-path ratios cannot justify switching sizing, exits or costs without a separate replay.
- Strict funding can admit an exact rate with an estimated settlement mark. F06 full funding and venue qualification
  and ASTSUSDT venue coverage remain open. F07 historical coverage and F12 immutable snapshots remain open.
- Prospective holdout and economic qualification remain open. The implementation has no holdout reads or tuning.
- F03 full account isolation, M01 collector memory, F05 restore, rollback and ARM qualification, F10 / P3-A
  backtest and paper parity, F01, F02 and the other outstanding audit findings remain under their assigned packages.
  The verification has no production data, deployment, AWS activity or venue backfill. [Finding register](13_PHASE_4_1_HEAD_AUDIT_AND_REMEDIATION.md#3-finding-register)

# P1-D inference optimization and execution evidence

| Checkpoint | Exact revision |
| --- | --- |
| Approved specification | `36cc63f08977904231fa20e8ab5689dd532b64f9` |
| Matched baseline application and published PR head | `4408e03f98400d8c80609277ceb92413e937333e` |
| Optimized application | `5e5cdeabbcd7a6fcff9d9b4d2f4a64b87bb3e9fd` |

The pilot ran on 2026-12-29 on the AMD Ryzen 7 7840HS workstation,
Windows build 26300, CPython 3.11.9 and NumPy 2.4.6. OpenBLAS, OMP, MKL and
NumExpr thread counts were all one. The engineering fixture held seed
`20261229`, three folds, six hypotheses, lengths 4/6/8 and 4,999 draws
constant. Each three-run series was enrolled in its own cumulative ledger.
The programme used engineering seed domains and synthetic inputs.

## Component profile

One corrected profiled pilot per revision used the same engineering
fixture and supervisor limits. The table gives cumulative seconds and
percent of instrumented worker wall time. Function rows are inclusive,
and semantic verification is part of the terminal SQLite transaction.
Dataset and fold counts include the verifier's independent reconstruction.
Artifact JSON measures the encoder call. The line tracer and phase probes
add overhead, so compare end-to-end speedups using the uninstrumented runs.
Short per-stage CPU measurements are limited by the Windows clock quantum.

| Phase | Baseline wall s | Baseline CPU s | Baseline share | Optimized wall s | Optimized CPU s | Optimized share |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Dataset construction | 2.9441 | 2.8906 | 7.78% | 2.9377 | 2.8438 | 10.58% |
| Feature sealing | 2.5387 | 2.4844 | 6.71% | 2.4914 | 2.4375 | 8.97% |
| Fold planning | 0.0202 | 0.0312 | 0.05% | 0.0208 | 0.0156 | 0.07% |
| Training-label admission | 0.0858 | 0.0781 | 0.23% | 0.0852 | 0.0938 | 0.31% |
| Permutation and fitting | 0.0023 | Below resolution | <0.01% | 0.0027 | 0.0156 | <0.01% |
| Financial replay | 1.8908 | 1.8750 | 4.99% | 1.8896 | 1.8594 | 6.80% |
| Block-total preparation | 0.0071 | 0.0156 | 0.02% | 0.0074 | Below resolution | 0.03% |
| Seed derivation | 2.1404 | 2.3906 | 5.65% | 0.6535 | 0.6094 | 2.35% |
| PCG64 initialization | 4.8632 | 5.0312 | 12.85% | 4.5966 | 4.4375 | 16.55% |
| Bootstrap index generation | 6.1260 | 6.1562 | 16.18% | 5.6675 | 5.8750 | 20.41% |
| Bootstrap index hashing | 0.9829 | 0.6719 | 2.60% | 0.0538 | 0.0312 | 0.19% |
| Block aggregation | 3.8539 | 3.8906 | 10.18% | 0.3578 | 0.2812 | 1.29% |
| Conditional expected total | 0.0003 | Below resolution | <0.01% | 0.0003 | 0.0156 | <0.01% |
| Bootstrap centering | 0.7266 | 0.4531 | 1.92% | 0.0183 | 0.0156 | 0.07% |
| P-values | 0.0051 | 0.0156 | 0.01% | 0.0056 | 0.0156 | 0.02% |
| Holm adjustment | 0.0009 | 0.0156 | <0.01% | 0.0010 | Below resolution | <0.01% |
| Confidence bounds | 0.0217 | 0.0156 | 0.06% | 0.0222 | 0.0312 | 0.08% |
| Artifact JSON | 0.0549 | 0.0312 | 0.15% | 0.0642 | 0.0625 | 0.23% |
| SQLite write transactions | 5.6513 | 5.2500 | 14.93% | 5.5230 | 5.0781 | 19.89% |
| Semantic artifact verification | 5.1538 | 5.0625 | 13.61% | 5.0504 | 4.8750 | 18.18% |
| Inference total | 23.0900 | 22.5312 | 61.00% | 13.2125 | 12.9844 | 47.57% |

Bootstrap index generation and PCG64 initialization are the largest
individual measured inference operations. The supervisor's wall interval
less the instrumented worker interval was 1.911 s baseline and 1.680 s
optimized, including startup, imports, shutdown and final serialization.
The supervising Python process also consumed 22.531 and 16.516 CPU seconds
during the measurement. Monitoring runs concurrently with the worker.
Profiled peak process-tree RSS was 98,283,520 and 98,193,408 bytes.
Allocator attribution to individual phases was unavailable. The first
profile measured creation of the lazy training-label iterator. The
corrected trace measures its full traversal for both revisions. A fresh
Windows checkout converted some baseline source files to CRLF and changed
the runtime digest, so its corrected trace is retained separately. The
accepted baseline used the original checkout's byte representation.
Its nine canonical artifacts exactly match the baseline cold pilots.

[Profile source](p1d_inference_profile.py) ·
[Baseline trace](p1d_inference_profile_baseline.json) ·
[Optimized trace](p1d_inference_profile_optimized.json) ·
[Initial baseline trace](p1d_inference_profile_initial_baseline.json) ·
[Initial optimized trace](p1d_inference_profile_initial_optimized.json) ·
[CRLF baseline profile](p1d_inference_profile_crlf_baseline.json)

## Numerical and reproducibility checks

- Each draw retains its own SHA-256-derived PCG64 stream. The cached tuple
  prefix and decimal replicate encode the same registered seed bytes.
  All three fold calls preserve their original integer bounds, cardinality
  and order. The batched hash consumes replicate-major, fold-major,
  little-endian signed 64-bit indices, including the truncated tail.
- Fold totals and conditional means use the original preparation and fold
  addition order. Reductions sum within a draw and fold. Holm, confidence
  ranks, the hypothesis family, fold weighting, raw p-values, sensitivity
  and the sampled histories retain the approved semantics.
- Batches use at most 128 draws and adapt to a 2 MiB working-array budget,
  with a one-draw floor at the already admitted work limit. The largest
  official-shape pilot batch accounts for up to 245,760 bytes for the index
  matrix, one gathered fold and working result arrays. The retained
  4,999-by-6 centered distribution occupies another 239,952 bytes per length.
  The guard runs before each batch as well as at entry and completion.
- The direct-window oracle includes three unequal, separated folds, all
  registered block lengths, ragged tails, three seeds, widths 1/6/48, tied,
  flat and exactly correlated columns, work refusal and cancellation.
  A boundary fixture gives adjusted p-values .050 and .051 for primary and
  first sensitivity. The primary passes its p-value cutoff and the
  sensitivity veto blocks qualification. A one-draw batch reproduces the
  regular batch output. Nine full optimized pre-sort distributions
  matched the independent direct-window oracle with zero absolute delta.
- Across the matched pilot revisions all 27 sampled-index digests, all
  nine complete inference objects and every detection decision matched
  exactly. Ledger, paired returns and fitted values also matched. Full
  canonical artifacts match byte for byte in each revision's three fresh
  workers. Across revisions the intended runtime, generator-proof,
  dataset, registration and sealed-decision pins change with the
  source-committed runtime. Every differing field is listed in the evidence.
- The prior independent direct-window and rational oracle was rerun on
  the new archive. It recomputed two full pilot inference cases, all nine
  Holm and detection flags, and the registered analytical operating points.

[Acceptance tests](../../../tests/test_p1d_inference_equivalence.py) ·
[Exact comparison code](p1d_inference_comparison.py) ·
[Cross-revision results](p1d_inference_comparison.json) ·
[Archived optimized artifacts](p1d_inference_pilot_artifacts.json.gz) ·
[Independent arithmetic results](p1d_inference_independent.json)

## Matched cold-run resources

| Measurement | Baseline | Optimized |
| --- | ---: | ---: |
| Inference-only compute median and range | 1.488 s (1.480–1.541) | 0.941 s (0.906–0.995) |
| Inference worker wall median and range | 3.016 s (2.985–3.344) | 2.718 s (2.625–2.766) |
| Nine pilot inferences, median and range | 12.348 s (12.037–12.359) | 7.634 s (7.483–7.763) |
| Full pilot, median and range | 19.546 s (19.516–19.734) | 15.359 s (15.172–15.531) |
| Terminal verification and commit, range | 1.946–2.126 s | 2.003–2.299 s |
| Highest sampled tree RSS | 101,306,368 B | 101,068,800 B |
| Highest Windows Job private commit | 73,904,128 B | 73,912,320 B |
| Canonical artifacts per pilot | 2,744,516 B | 2,744,516 B |
| Registry after three pilots | 8,593,408 B | 8,593,408 B |
| Highest sampled journal / scratch | 29,240 B / 0 B | 41,552 B / 0 B |
| Engine / inference / fit calls per pilot | 162 / 9 / 3 | 162 / 9 / 3 |

The measured median speedups are 1.58× inference-only compute, 1.62×
joined pilot inference and 1.27× full pilot. Peak sampled RSS fell 237,568
bytes and peak Job commit rose 8,192 bytes. These are observations across
three repetitions with the stated supervisor. The full-pilot projection
uses the slower of the three optimized workers, including startup,
registry transactions and terminal verification. Multiplying 15.531 s by
600 gives **9,318.6 s**, leaving **5,081.4 s** under the provisional
14,400-second envelope. Full-scale contention and retention time remain
unmeasured. See the [compute proposal](../P1D_CONTROL_COMPUTE_PROPOSAL.md).

[Baseline benchmark](p1d_inference_baseline.json) ·
[Optimized benchmark](p1d_inference_optimized.json)

Both repeats of the complete seven-workload matrix passed on the
optimized application revision. The two representative exports took
67.155 and 67.015 s under the unchanged 180-second export limit. Both
retained 2,273,739 rows and reproduced snapshot content commitment
`e41edce55722d4071c47c7eec5a822ffbf0a802d712de084d57b5558ebfda3c0`.
Offline verification took 50.134 and 51.512 s. Private indexing took
53.470 and 54.724 s. [Complete matrix](p1d_inference_resource_matrix.json)

In the warmed interpreter, after one discarded warmup per revision and
interleaving measurement order, inference-only compute was 1.342 s
median (1.324–1.398) versus 0.930 s (0.891–0.999), a 1.44× speedup.
The warmed results and all six cold inference workers share exact
inference digest `afeaa291945c78fc40e3e03371f442e648ecf97a6a4e06262524e6d8641185f2`.
[Warmed commands](p1d_inference_repeat.py) · [Raw repeat results](p1d_inference_warm.json)

## Commands

Use the project interpreter from the repository root. Run the same
instrumentation on the baseline revision before editing the application.

```powershell
$env:OPENBLAS_NUM_THREADS = '1'
$env:OMP_NUM_THREADS = '1'
$env:MKL_NUM_THREADS = '1'
$env:NUMEXPR_NUM_THREADS = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
python -B -m tools.benchmark_p1d --workloads inference stochastic-controls-pilot --repeats 3 --out '<fresh-run>'
python -B -m docs.engineering.evidence.p1d_inference_profile --out '<fresh-profile>'
python -B -m docs.engineering.evidence.p1d_inference_comparison '<baseline-run>' '<optimized-run>' '<new-archive.json.gz>'
python -B -m docs.engineering.evidence.p1d_inference_repeat
python -B -m docs.engineering.evidence.p1d_enrolled_control_oracle '<new-archive.json.gz>'
```

## Remaining gates

The approved 5,400 replications, 97,200 replays, 5,400 inferences,
1,800 fits, 80,983,800 sampled draws across lengths, and both statistical
screens remain binding. Zero official seeds were opened and zero
official replications ran. Hard process-tree working-set and aggregate
transient storage enforcement remain unqualified on the workstation.
Independent pre-compute review and separate owner host and compute approval
remain required. [W10 results](../P1D_WALK_FORWARD_ROBUSTNESS_RESULTS.md)

The native probe repeated kernel allocation refusal, descendant timeout
and rollback of an uncommitted transaction after crossing the sampled
journal threshold. Its synthetic Job used a 96 MiB commit cap, which
denied a 112 MiB allocation. The kernel peak counter can include the
denied request. This run establishes local enforcement of that exercised
private-commit guard and termination. The current non-admin token's
read-only NTFS quota query again returned access denied. The local Docker
Linux engine pipe was absent.
[Native evidence](p1d_inference_native.json)

The interrupted snapshot recovery defects and joined W10 fixtures remain
open. F07 and F12 await scope-specific acceptance and sign-off.
Real-market data qualification, actual calibration and economic acceptance
have their own scope. [Operational assessment](p1d_operational_dependency_assessment.md)

## Regression result and failed attempts

The standard suite passed **1,167** with 26 PostgreSQL-only skips in
105.98 s. The complete SCRAM PostgreSQL 18.6 suite passed **1,193** with
zero skips in 126.67 s at Alembic `d7e2b4f9a601`. All four frozen
P1-B differential projections and 20 audited-main artifact comparisons
passed. Ruff and MyPy across 203 files passed.

The first database run selected a disposable name without the required
`daevai_p1d_` prefix. It passed 1,191 tests with two identity/transaction
fixtures skipped. The retained rerun used the required name and SCRAM
guards. A focused in-progress run overlapped an edit and failed one
generator proof check because runtime pinning hashes the current source
bytes. The committed-revision full runs passed that test. The external-path
compatibility harness initially needed the checkout on `PYTHONPATH`.
[Full test logs and first PostgreSQL run](p1d_inference_pytest.json.gz) ·
[Audited-main compatibility](p1d_inference_replay.json)

# PR #22 integrated verification evidence

This record preserves the checks performed before merge. PR #22 subsequently merged on 2026-12-17 at 13:17 UTC as `7ff76f0b06ee9a71fb6ca880b85ca29a7ff90550`. [Post-merge verification](../P1A_MARK_PRICE_LIQUIDATION_ACCEPTANCE.md#post-merge-verification)

## Revisions

| Revision | SHA |
| --- | --- |
| Approved P1-A application base and PR #19 merge | `3e9332d1391906939add97336a71677ab7138482` |
| Approved specification | `c0121ced6b7bb74b87e5edb72436449579be75c6` |
| PR #20 merge | `cd9be51265cf1f6106be879f5cd32d91dd4c5e9f` |
| Current main and PR #21 merge | `f462266db661851a5a09f8001f3b34629b57e9ee` |
| Previously reviewed PR #22 | `18f6d8cccbf709551f32d9c928872b09e2410cbb` |
| Merge of main into the PR branch | `02e99e473792b72a7c4ced4f6918ba6ed8ae99b2` |
| Exact integrated application, tests and probe | `6db6233aaba8d316227b9dedf32aaad93412b2a8` |

The tests ran on December 17, 2026. The evidence commit adds reports and links to the tested tree.

## Files changed for final acceptance

- [Mark data integration tests](../../../tests/test_backtest_mark_data.py) add two lifetime and cohort cases.
- [Manifest tests](../../../tests/test_p1a_manifest_compatibility.py) and the [v2 fixture](../../../tests/fixtures/p1a_manifest_v2/README.md) retain versioned output and assert compatibility. The fixture directory contains the five original report files and its Git attributes.
- [Phase probe](../../../tests/p1a_probes/replay_phase_profile.py) and [raw sample](p1a_final_phase_profile.json) record the integrated experiment.
- [Acceptance](../P1A_MARK_PRICE_LIQUIDATION_ACCEPTANCE.md), [traceability](../P1A_MARK_PRICE_LIQUIDATION_TRACEABILITY.md), [backtesting](../../BACKTESTING.md), [roadmap](../../ROADMAP.md), [document 11](../11_RECONCILED_IMPLEMENTATION_PLAN.md) and [document 13](../13_PHASE_4_1_HEAD_AUDIT_AND_REMEDIATION.md) carry the final results and open gates.

## Acceptance matrix

| Criterion | Status | Executed evidence |
| --- | --- | --- |
| C01 / T3 combined lifetime boundaries | PASS | Both PostgreSQL intake and replay cases passed. Grid −1 ms and +1 ms produced 23 and 22 expected marks. A symbol delivered at the exclusive end qualified, and a delivery inside the window excluded the entire symbol without requiring post-delivery history. Unknown metadata used request bounds. A single internal mark gap excluded the entire symbol. Trade-only warmup added 28 callbacks without adding mark rows. Rejected symbols received no callbacks. |
| C02 / T6 versioned consumers | PASS | Seven tests passed. The base writer’s v2 fixture retained its byte-level checksums, v3 trade preserved the normalized input hash and the legacy financial values, and v3 mark exposed trigger, execution, sensitivity and provenance separately. Unsupported versions failed explicitly. |
| C03 exact-revision checks | PASS | 882 collected. Standard 858 passed and 24 opt-ins skipped. PostgreSQL 882 passed and zero skipped. Both suites had zero failures. The independent probe passed all 200 cases. Ruff, MyPy, Git whitespace and documentation link checks passed. |
| C04 main integration | PASS | `origin/main` is an ancestor of the tested revision. Git merged the three overlapping documents without conflicts. The main versions of the PR #20 runtime, PR #20 operator docs and PR #21 evidence files match the integrated tree. |
| C05 performance evidence | PASS | The runtime source, dependency definitions, benchmark harness and synthetic fixtures are equivalent to the retained evidence. All nine measured limits still apply. One integrated 519-symbol profile recorded the finer-grained phases and matched the retained input, configuration and financial artifact hashes. |
| Owner merge approval | PENDING | PR #22 remains open at the owner gate. |

## Exact commands and results

Use the project virtualenv. Windows build 26300, Python 3.11.9, PostgreSQL 18.6, pytest 9.1.1, pytest-asyncio 1.4.0, SQLAlchemy 2.1.5, asyncpg 0.32.0, Alembic 1.20.0, aiosqlite 0.22.1, greenlet 3.5.6, pydantic 2.14.1, pydantic-settings 2.16.1, psutil 7.2.2, Ruff 0.17.1 and MyPy 2.4.0.

| Check | Command | Observed result |
| --- | --- | --- |
| Revision | `git rev-parse HEAD` | `6db6233aaba8d316227b9dedf32aaad93412b2a8` |
| Collection | `python -B -m pytest --collect-only -q -p no:cacheprovider` | 882 collected in 2.01 s |
| T6 | `python -B -m pytest -q --tb=short -p no:cacheprovider tests/test_p1a_manifest_compatibility.py` | 7 passed in 0.71 s |
| Standard | `python -B -m pytest -q -rs --tb=short -p no:cacheprovider` | 858 passed, 24 skipped, 0 failed in 37.34 s |
| Independent probe | `python -B -m tests.p1a_probes.opening_budget_review` | 200 of 200, seed 1457 |
| Schema | `python -B -m alembic upgrade head` and `python -B -m alembic current` | Fresh schema at `d7e2b4f9a601` |
| T3 with PostgreSQL | `python -B -m pytest -q -rs --tb=short -p no:cacheprovider tests/test_backtest_mark_data.py -k t3_postgres` | 2 passed, 15 deselected by the filter in 1.13 s |
| PostgreSQL-enabled | `python -B -m pytest -q -rs --tb=short -p no:cacheprovider` with `DAEVAI_RUN_DB_TESTS=1` | 882 passed, 0 skipped, 0 failed in 48.59 s |
| Ruff | `python -B -m ruff check --no-cache .` | Clean |
| MyPy | `python -B -m mypy --no-incremental --cache-dir <scratch> --explicit-package-bases .` | No issues in 138 source files |
| Git whitespace | `git diff --check origin/main...HEAD` and `git diff --check 18f6d8c..HEAD` | Clean. Fixture-specific Git attributes retain the original v2 CRLF bytes. |
| Documentation links | `python -B <scratch>/p1a-check-links.py` and `gh api graphql` | All 123 relative links, 41 pinned Git links and 13 historical GitHub PR links resolved. GitHub confirmed PR #22 was open. |

The standard run disabled `DAEVAI_RUN_DB_TESTS`. Its 24 skips were database-only integration cases, including the two new T3 cases. The PostgreSQL run executed every one of them. Its fresh cluster used `initdb -D <scratch-data> -U p1a_test -A trust --no-locale --encoding=UTF8` and `pg_ctl -D <scratch-data> -l <scratch-log> -o "-h 127.0.0.1 -p 55494 -c shared_buffers=64MB" -w start`. The suite used the scratch connection and synthetic environment settings. The existing partition helpers prepared the candle and trade ranges each integration fixture needed. The server stopped after the run.

## Benchmark equivalence and phase measurements

The benchmark-relevant paths were compared with:

```powershell
git diff --exit-code a56c3ee 6db6233 -- backtest core market strategy shared risk config tools storage/models.py storage/partitions.py storage/run_log.py storage/migrations requirements.txt deploy alembic.ini
git diff --exit-code 18f6d8c 6db6233 -- docs/engineering/evidence/p1a_followup_benchmark.json docs/engineering/evidence/p1a_replay_benchmark.json tests/p1a_probes/sparse_mark_benchmark.py
git diff --name-status 18f6d8c 6db6233 -- '*.py' '*.ini' '*.toml' '*.yaml' '*.yml' '*.txt' '*.lock'
```

The only changed application modules were `paper/service.py` and `storage/paper_store.py` from PR #20. The instrumented mark replay loaded neither module. Runtime source, SQL schema and migrations, CLI defaults, benchmark fixture generation, worker settings and dependency definitions match the benchmark runtime. The profile reused the pinned representative dataset with strict funding and reproduced its original input hash, configuration hash, trade CSV hash and equity CSV hash. Python, PostgreSQL and recorded package versions matched. The prior matched repetitions still supply the nine threshold determinations. [Initial benchmarks](p1a_replay_benchmark.json) · [Follow-up benchmarks](p1a_followup_benchmark.json)

Run the [phase probe](../../../tests/p1a_probes/replay_phase_profile.py) against the seeded disposable representative dataset and evidence record:

```powershell
python -B -m tests.p1a_probes.replay_phase_profile --out <unused-report-dir> --evidence-out <unused-phase-json>
```

The integrated profile processed 1,136,610 marks and timed 120 liquidation sensitivity calculations. The table reports wall time for one instrumented run. Nested phases and residual timings describe work inside the enclosing loader or replay and do not sum to total time.

| Phase | Seconds |
| --- | ---: |
| Trade SQL and normalization | 9.991 |
| Lifetime metadata read | 0.014 |
| Trade validation, filtering and orchestration (residual) | 0.428 |
| Mark SQL stream, normalization and window planning (residual) | 7.117 |
| Mark validation and alignment | 0.742 |
| Funding load and normalization | 2.465 |
| Funding qualification | 0.604 |
| Evidence load, scope and identity checks, scope construction and pin comparison | 0.0097 |
| Hash normalized inputs, including marks | 6.388 |
| Mark hashing within normalized input hashing | 2.685 |
| Replay and metrics | 2.562 |
| Sensitivity and mark/trade divergence at liquidation | 0.00329 |
| Manifest construction | 0.141 |
| Publication | 0.064 |
| Total | 31.158 |

The original matched harness timed loading and validation together and included sensitivity inside replay. Some early samples overlapped brief verification work. Canonical input-byte counts come from the original byte-meter run. The integrated phase sample covers the representative workload and includes instrumentation overhead. Its read timings include Python normalization. [Raw integrated phase sample](p1a_final_phase_profile.json) · [Acceptance report](../P1A_MARK_PRICE_LIQUIDATION_ACCEPTANCE.md)

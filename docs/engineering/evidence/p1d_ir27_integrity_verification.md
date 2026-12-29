# PR #27 walk-forward integrity verification

The published draft checkpoint was `0f3f11f29d50e14f23e58af50f06af1a141b2d38`.
This evidence covers the application and test revision
`083f9f1e457ebf60c34576f0bf16fd889cfb540f` on Windows build 26300
with CPython 3.11.9 AMD64, pytest 9.1.1, NumPy 2.4.6 and Pydantic
2.14.1. It records the immutable-history and typed-artifact checkpoint.

| Gate | Observed result |
| --- | --- |
| Standard suite | 1,152 passed, 26 opt-in PostgreSQL skips, 146.97 s |
| Disposable PostgreSQL 18.6, SCRAM | 1,178 passed, zero skips, 159.79 s |
| Four frozen P1-B projections | All matched |
| Twenty audited-main artifact comparisons | All matched against `d076cceb6ab38268f739bb61ca225272976d398e` |
| Ruff and MyPy | Clean, MyPy checked 196 source files |
| Fresh joined v3 pilots | All nine scenarios completed in each. Exact artifact bytes matched. Total wall times 24.547 and 24.109 s. |

Both suites used `python -B -m pytest -p no:cacheprovider -v -rs -o faulthandler_timeout=25`.
The PostgreSQL suite used a fresh loopback cluster, `DAEVAI_RUN_DB_TESTS=1`,
`DAEVAI_W10_SCRAM_TEST=1` and the existing Alembic chain at
`d7e2b4f9a601`. The standard suite disabled database opt-ins.

The baseline oracle reproduced volumes 13, 16 and 14 at the same
market A candle close. The v3 ledgers recorded 13, 13 and 13.
Independent review recomputed Holm and detection for the nine v2 and
nine v3 artifacts. It also reproduced the v3 cash-base primary
bootstrap on retained paired returns. Raw p-values matched and the
largest confidence-bound difference was below `2.2e-19`.
[Baseline](p1d_ir27_integrity_baseline.json) ·
[Two-ledger comparison](p1d_ir27_integrity_artifact_comparison.json) ·
[Canonical pilot artifacts](p1d_ir27_integrity_pilot_artifacts.json.gz)

The native allocation probe denied a 112 MiB allocation under a 96 MiB
Job cap. An initial harness assertion about the reported peak failed
and its counter was retained. The corrected probe also stopped a
disposable process tree at a five-second deadline and verified rollback
after a sampled journal overflow. These exercises leave exact tree
working-set and hard transient-storage enforcement unqualified.
No official reservation, attempt, seed or replication was used.
[Suite logs and earlier failures](p1d_ir27_integrity_pytest.json.gz) ·
[Resource measurements](p1d_ir27_integrity_resources.json) ·
[Twenty artifact comparisons](p1d_ir27_integrity_replay.json) ·
[Native host observations](p1d_ir27_integrity_host.json) ·
[Interruption and restart](p1d_ir27_integrity_faults.json)

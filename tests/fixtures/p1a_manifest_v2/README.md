# Retained version 2 replay

The approved application’s report writer produced these five files from a synthetic four-bar, one-symbol trade replay. The checkout was `c0121ced6b7bb74b87e5edb72436449579be75c6`. Its replay, reporting, data and dependency sources match the approved application base `3e9332d1391906939add97336a71677ab7138482`. The schema revision is a fixture value and the replay runs in memory.

The T6 test reads the retained manifest through explicit version dispatch, verifies each raw artifact against its size and SHA-256, and compares an equivalent current trade run. Git preserves the original line endings because the checksums cover exact bytes. [T6 assertion](../../test_p1a_manifest_compatibility.py)

To reproduce the version 2 writer from the approved checkout, set `P1A_T6_FIXTURE_MODULE` to the absolute path of the T6 test file in the newer checkout and `P1A_T6_FIXTURE_OUT` to an unused scratch path. The timestamp used by the test is fixed and the writer generates a fresh run ID.

```powershell
python -B -c 'from pathlib import Path; import os, runpy; runpy.run_path(os.environ["P1A_T6_FIXTURE_MODULE"])["write_fixture_report"](Path(os.environ["P1A_T6_FIXTURE_OUT"]))'
```

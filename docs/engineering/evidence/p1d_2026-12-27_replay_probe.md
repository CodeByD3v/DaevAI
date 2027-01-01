# P1-D audited-main replay projection probe

Run the following from the repository root in the project Python environment. The
existing fixture produces trade and mark reports with diagnostics on and off. The
projection excludes run-specific manifest metadata and compares all 20 artifact
digests and byte counts, plus schema, normalized input, configuration and scope.

```python
"""Compare synthetic current reports with the retained audited-main oracle."""

import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from tests.test_p1a_manifest_compatibility import check_artifact_bytes, write_fixture_report

baseline = json.loads(Path("docs/engineering/evidence/p1c_r03f_replay_compatibility.json").read_bytes())
candidate = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
cases = {}
fields = ("schema_version", "artifacts", "inputs_sha256", "configuration_sha256", "research_scope_sha256")
with TemporaryDirectory() as scratch:
    for mark in (False, True):
        for capture in (False, True):
            key = f"{'mark' if mark else 'trade'}-{capture}"
            out = Path(scratch) / key
            write_fixture_report(out, mark=mark, capture=capture)
            manifest = json.loads((out / "manifest.json").read_bytes())
            check_artifact_bytes(out, manifest)
            cases[key] = {field: manifest[field] for field in fields}
            assert cases[key] == baseline["cases"][key], key
count = sum(len(case["artifacts"]) for case in cases.values())
assert count == 20
print(json.dumps({"baseline": baseline["baseline"], "candidate": candidate, "cases": cases,
                  "artifact_count": count, "runtime": sys.version}, indent=2))
```

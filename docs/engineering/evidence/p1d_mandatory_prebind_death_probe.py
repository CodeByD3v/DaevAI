"""Hard-death witnesses for the custody gap before inode binding."""
import asyncio
import inspect
import runpy
from pathlib import Path
from tempfile import TemporaryDirectory

from pytest import MonkeyPatch

worker = """
import os
import sys
from pathlib import Path

from research.contracts import BAR_MS, ActivePolicy
from research.registry import Registry
from research.runner import Coordinator

root = Path(sys.argv[1])
registry = Registry(root / "registry.sqlite", clock=lambda: 3 * BAR_MS)
coordinator = Coordinator(registry, root, "owner-root",
                          lambda: ActivePolicy.model_validate_json((root / "fixture-policy.json").read_bytes()),
                          quota_bytes=1 << 30, clock=lambda: 38 * BAR_MS)

def die(*_):
    os._exit(94)

setattr(registry, "bind_report_" + sys.argv[3], die)
coordinator.run_development("fixture", "trial0", sys.argv[2], root / "run0")
"""
exercise = """
    (tmp_path / "fixture-policy.json").write_bytes(active[0].canonical_bytes)
    args = [sys.executable, "-B", "-c", worker, str(tmp_path), snapshot.acquisition_id, inference_fault]
    executed = await asyncio.to_thread(subprocess.run, args, capture_output=True, check=False, timeout=45)
    assert executed.returncode == 94 and executed.stdout == b"", (executed.stdout, executed.stderr)
    prefix = ".research-work-*" if inference_fault == "work" else ".research-run-*"
    pending, = tmp_path.glob(prefix)
    assert not list(pending.iterdir())
    assert not (tmp_path / "run0").exists()
    events = registry.trials("fixture")
    expected = ["STARTED"] if inference_fault == "work" else ["STARTED", "EXPOSED"]
    assert [item.state for item in events] == expected
    monkeypatch.setattr(coordinator.store, "open_snapshot", lambda *_a, **_kw: pytest.fail("recovery reopened input"))
    errors = []
    for _ in range(2):
        with pytest.raises(ResearchError, match="report_integrity") as denial:
            coordinator.recover_trial("fixture", "trial0")
        errors.append(denial.value.reason)
    with registry._connection() as connection:
        after = Registry._report_usage(connection, "owner-root")
        bound, = connection.execute("SELECT stage_identity FROM report_publications_v1").fetchone()
        releases, = connection.execute("SELECT COUNT(*) FROM released_runs").fetchone()
    trail = [item.state for item in registry.trials("fixture")]
    assert trail == expected + ["INTERRUPTED"]
    assert after > 0 and pending.exists() and bound is None and not releases
    print(json.dumps({"boundary": inference_fault, "exit": executed.returncode, "directory_empty": True,
                      "released_rows": releases, "recovery_denials": errors, "states": trail,
                      "charge_retained": after, "official_seeds": 0, "real_inputs": 0}))
    return
"""
tests = runpy.run_path("tests/test_p1d_runner.py")
fixture = tests["test_synthetic_lifecycle_reproduces_without_source_fallback"]
definition = inspect.getsource(fixture)
boundary = '    if inference_fault == "funding_coverage":'
assert definition.count(boundary) == 1
# Inject the fault into a fixed synthetic fixture from this checkout.
exec(definition.replace(boundary, exercise + "\n" + boundary), dict(fixture.__globals__, worker=worker), tests)  # noqa: S102
for mode in ("work", "stage"):
    with TemporaryDirectory(prefix="p1d-prebind-crash-") as directory, MonkeyPatch.context() as patch:
        asyncio.run(tests[fixture.__name__](Path(directory), patch, mode))

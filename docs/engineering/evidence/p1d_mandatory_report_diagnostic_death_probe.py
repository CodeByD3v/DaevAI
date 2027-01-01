"""Terminate an actual synthetic development worker inside an optional sidecar write."""
import asyncio
import inspect
import runpy
import tempfile
from pathlib import Path

from pytest import MonkeyPatch

worker = """
import os
import sys
from pathlib import Path

import research.reports as reports
from research.contracts import BAR_MS, ActivePolicy
from research.registry import Registry
from research.runner import Coordinator

root = Path(sys.argv[1])
registry = Registry(root / "registry.sqlite", clock=lambda: 3 * BAR_MS)
coordinator = Coordinator(registry, root, "owner-root",
                          lambda: ActivePolicy.model_validate_json((root / "fixture-policy.json").read_bytes()),
                          quota_bytes=1 << 30, clock=lambda: 38 * BAR_MS)
write = reports._write

def die(path, raw):
    if path.name != "trade-diagnostics.json":
        return write(path, raw)
    assert len(raw) > 20 and (path.parent / "financial.json").is_file()
    write(path, raw[:20])
    os._exit(93)

reports._write = die
coordinator.run_development("fixture", "trial0", sys.argv[2], root / "run0")
"""
exercise = """
    if inference_fault == "hard-optional-write":
        (tmp_path / "fixture-policy.json").write_bytes(active[0].canonical_bytes)
        completed = await asyncio.to_thread(
            subprocess.run, [sys.executable, "-B", "-c", worker, str(tmp_path), snapshot.acquisition_id],
            capture_output=True, check=False, timeout=45,
        )
        assert completed.returncode == 93 and completed.stdout == b"", (completed.stdout, completed.stderr)
        (pending,) = tmp_path.glob(".research-run-*")
        assert (pending / "financial.json").is_file() and not (tmp_path / "run0").exists()
        assert (pending / "trade-diagnostics.json").stat().st_size == 20
        assert not (pending / "run-manifest.json").exists()
        assert not list(tmp_path.glob(".research-work-*"))
        events = registry.trials("fixture")
        assert [event.state for event in events] == ["STARTED", "EXPOSED"]
        with pytest.raises(ResearchError, match="scope_denied"):
            coordinator.verify("fixture", events[-1].attempt_id)
        with registry._connection() as connection:
            before = Registry._report_usage(connection, "owner-root")
            (scratch,), = connection.execute("SELECT bytes FROM report_workspace_reservations_v1").fetchall()
        assert scratch > 0 and before == design.max_report_bytes + scratch
        monkeypatch.setattr(coordinator.store, "open_snapshot", lambda *_: pytest.fail("recovery reopened input"))
        for _ in range(2):
            assert coordinator.recover_trial("fixture", "trial0") == (events[-1].attempt_id, "INTERRUPTED")
        with registry._connection() as connection:
            after = Registry._report_usage(connection, "owner-root")
        assert after == 0 and not pending.exists() and not (tmp_path / "run0").exists()
        final_states = [event.state for event in registry.trials("fixture")]
        assert final_states == ["STARTED", "EXPOSED", "INTERRUPTED"]
        with pytest.raises(ResearchError, match="trial_already_registered"):
            coordinator.run_development("fixture", "trial0", snapshot.acquisition_id, tmp_path / "retry")
        print(json.dumps({"subprocess_exit": 93, "unregistered_partial_diagnostic_bytes": 20,
                          "stage_had_required_financial_artifact": True, "manifest_before_death": False,
                          "released": False, "workspace_reclaimed": True, "recovery_input_reads": 0,
                          "charge_before_recovery": before, "workspace_component": scratch, "charge_after_recovery": after,
                          "trial_states": final_states, "retry_denied": True,
                          "tcp_connections": 0, "real_inputs": 0}, indent=2))
        return
"""
tests = runpy.run_path("tests/test_p1d_runner.py")
fixture = tests["test_synthetic_lifecycle_reproduces_without_source_fallback"]
source = inspect.getsource(fixture)
design = 'trade_diagnostics=inference_fault in ("optional-diagnostics", "optional-aggregation"),'
boundary = '    if inference_fault == "hard-release-crash":'
assert source.count(design) == source.count(boundary) == 1
source = source.replace(design, 'trade_diagnostics=inference_fault == "hard-optional-write",')
source = source.replace(boundary, exercise + boundary)
# Inject the fault into a fixed synthetic fixture from this checkout.
exec(source, dict(fixture.__globals__, worker=worker), tests)  # noqa: S102
with tempfile.TemporaryDirectory(prefix="p1d-459bf09-diagnostic-death-") as directory, MonkeyPatch.context() as patch:
    asyncio.run(tests[fixture.__name__](Path(directory), patch, "hard-optional-write"))

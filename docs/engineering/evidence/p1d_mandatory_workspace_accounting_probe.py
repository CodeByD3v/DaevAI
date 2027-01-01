"""Recheck durable workspace charging with a valid small report budget and synthetic inputs."""
import inspect
import json
import runpy
import tempfile
from pathlib import Path

from pytest import MonkeyPatch

tests = runpy.run_path("tests/test_p1d_runner.py")
fixture = tests["test_full_synthetic_frozen_replay_has_only_a_verified_approved_release"]
source = inspect.getsource(fixture)
old_budget = "minimum_effect=.001, target_power=.8, max_report_bytes=8 << 20)"
new_budget = "minimum_effect=.001, target_power=.8, max_report_bytes=4 << 10)"
old_charge = "            assert Registry._report_usage(connection, \"owner-root\") == 1 << 30"
observe = """
        (orphan,) = tmp_path.glob(".research-work-*")
        contents = [item.stat().st_size for item in orphan.rglob("*") if item.is_file()]
        with registry._connection() as connection:
            charge = Registry._report_usage(connection, "owner-root")
        with registry._connection() as connection:
            bound, = connection.execute("SELECT bytes FROM report_workspace_reservations_v1").fetchone()
        assert charge == (1 << 30) and bound == charge - (4 << 10) and sum(contents) < bound
        results.update({"orphan_files": len(contents), "orphan_bytes": sum(contents),
                        "total_durable_charge": charge, "workspace_component": bound, "workspace_bytes_fully_reserved": True})
"""
assert source.count(old_budget) == source.count(old_charge) == 1
replace_frozen = source.replace(old_budget, new_budget).replace(old_charge, old_charge + observe)
results: dict[str, int | bool] = {}
# Inject the fault into a fixed synthetic fixture from this checkout.
exec(replace_frozen, dict(fixture.__globals__, results=results), tests)  # noqa: S102
with tempfile.TemporaryDirectory(prefix="p1d-459bf09-work-quota-") as directory:
    root = Path(directory)
    healthy, interrupted = root / "healthy", root / "interrupted"
    healthy.mkdir()
    interrupted.mkdir()
    with MonkeyPatch.context() as patch:
        tests[fixture.__name__](healthy, patch, None)
    published = sum(item.stat().st_size for item in (healthy / "full-release").iterdir())
    assert 0 < published <= 4 << 10
    with MonkeyPatch.context() as patch:
        tests[fixture.__name__](interrupted, patch, "hard-report-generation")
    assert not list(interrupted.glob(".research-work-*"))
    registry = fixture.__globals__["Registry"](healthy / "registry.sqlite")
    with registry._connection() as connection:
        charge_after_release = registry._report_usage(connection, "owner-root")
    assert charge_after_release == published
    results.update({"successful_control_report_bytes": published, "verified_release_charge": charge_after_release,
                        "recovery_removed_orphan": True,
                    "tcp_connections": 0, "real_inputs": 0})
    print(json.dumps(results, indent=2))

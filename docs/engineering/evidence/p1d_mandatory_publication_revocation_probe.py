"""Revoke an enrolled synthetic grant during post-promotion verification."""
import asyncio
import inspect
import runpy
from pathlib import Path
from tempfile import TemporaryDirectory

from pytest import MonkeyPatch

tests = runpy.run_path("tests/test_p1d_runner.py")
fixture = tests["test_synthetic_lifecycle_reproduces_without_source_fallback"]
definition = inspect.getsource(fixture)
boundary = '    if inference_fault == "funding_coverage":'
red = """
    import research.runner as runner

    authorized = active[0]
    normal_verify = runner.verify
    calls = []
    out = tmp_path / "run0"

    def revoke_during_verify(path, **kwargs):
        verified = normal_verify(path, **kwargs)
        if path == out:
            active[0] = ActivePolicy(requester=grant.requester, grants=(grant,), protected=())
            calls.append("grant_revoked_before_verification_return")
        return verified

    with monkeypatch.context() as patch:
        patch.setattr(runner, "verify", revoke_during_verify)
        try:
            run = coordinator.run_development("fixture", "trial0", snapshot.acquisition_id, out)
        except ResearchError as error:
            result = {"rejected": error.reason}
        else:
            result = {"returned_release": run.run_id is not None}
    assert calls == ["grant_revoked_before_verification_return"], calls
    events = registry.trials("fixture")
    with registry._connection() as connection:
        released, = connection.execute("SELECT COUNT(*) FROM released_runs").fetchone()
        journal, = connection.execute("SELECT state FROM report_publications_v1").fetchone()
    with pytest.raises(ResearchError, match="scope_denied"):
        coordinator.verify("fixture", events[-1].attempt_id)
    active[0] = authorized
    if released:
        verified = coordinator.verify("fixture", events[-1].attempt_id)
        assert verified["semantic"]["status"] == "RECORDED"
    print(json.dumps({"result": result, "policy_mutations": calls, "released_rows": released, "journal": journal,
                      "states": [item.state for item in events], "retained_database_reads": 0,
                      "real_inputs": 0, "official_seeds": 0}, indent=2))
    return
"""
assert definition.count(boundary) == 1
# Inject the fault into a fixed synthetic fixture from this checkout.
exec(definition.replace(boundary, red + "\n" + boundary), dict(fixture.__globals__), tests)  # noqa: S102
with TemporaryDirectory(prefix="p1d-postverify-revoked-") as directory, MonkeyPatch.context() as patch:
    asyncio.run(tests[fixture.__name__](Path(directory), patch, None))

"""Verify that report custody cannot be borrowed from another study registration."""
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
exercise = """
    import research.runner as runner

    owner = "fixture"
    trial = "trial0"
    out = tmp_path / "run0"
    original_publish = runner.publish

    def fail_after_publish(*args, **kwargs):
        original_publish(*args, **kwargs)
        raise RuntimeError("synthetic failure before release commit")

    with monkeypatch.context() as patch:
        patch.setattr(runner, "publish", fail_after_publish)
        with pytest.raises(RuntimeError, match="synthetic failure"):
            coordinator.run_development(owner, trial, snapshot.acquisition_id, out)
    assert (out / "run-manifest.json").is_file()
    attempt = registry.trials(owner)[-1].attempt_id
    alternate = registration.model_copy(update={"registration_id": "alternate", "hypothesis": "alternate study"})
    registry.register(alternate)

    def unexpected_access(*_a, **_kw):
        pytest.fail("wrong registration reached report or input payload")

    errors = []
    with monkeypatch.context() as patch:
        patch.setattr(runner, "reclaim_work", unexpected_access)
        patch.setattr(runner, "reclaim_stage", unexpected_access)
        patch.setattr(runner, "verify", unexpected_access)
        patch.setattr(coordinator.store, "open_snapshot", unexpected_access)
        for operation in (
            lambda: coordinator.recover_report("alternate", attempt),
            lambda: coordinator.recover_trial("alternate", trial),
            lambda: coordinator.verify("alternate", attempt),
        ):
            with pytest.raises(ResearchError, match="scope_denied") as rejected:
                operation()
            errors.append(rejected.value.reason)
    assert out.is_dir() and (out / "run-manifest.json").is_file()
    assert coordinator.recover_trial(owner, trial) == (attempt, "ERROR")
    assert not out.exists()
    print(json.dumps({"cross_registration_denials": errors, "unauthorized_payload_callbacks": 0,
                      "original_registration_recovery": "ERROR", "public_orphan_removed": True,
                      "official_seeds": 0, "real_inputs": 0}, indent=2))
    return
"""
assert definition.count(boundary) == 1
# Inject the fault into a fixed synthetic fixture from this checkout.
exec(definition.replace(boundary, exercise + "\n" + boundary), dict(fixture.__globals__), tests)  # noqa: S102
with TemporaryDirectory(prefix="p1d-recovery-wrong-registration-") as directory, MonkeyPatch.context() as patch:
    asyncio.run(tests[fixture.__name__](Path(directory), patch, None))

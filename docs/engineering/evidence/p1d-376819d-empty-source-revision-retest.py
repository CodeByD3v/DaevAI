"""Run from an exact 376819d archive. No network, production or real protected data."""
import inspect
import io
import runpy
import tempfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from pytest import MonkeyPatch

from research import runner
from research.contracts import EnrolledDatabaseIdentity, PostgresRelation

scope = runpy.run_path("tests/test_p1d_runner.py")
definition = inspect.getsource(scope["test_full_synthetic_frozen_replay_has_only_a_verified_approved_release"])
before = """    evaluation = span(6, 30)
"""
with_binding = """    relation = PostgresRelation(schema_name="public", relation_name="w10_synthetic_fixture",
                                principal="fixture_reader", descriptor_sha256="d" * 64)
    database = EnrolledDatabaseIdentity(database="fixture", host="127.0.0.1", port=5432,
                                        relation=relation)
    source = source.model_copy(update={"database": database})
"""
at_output = '''    output = tmp_path / "full-release"
'''
exercise = r'''
    monkeypatch.setattr(runner, "_configured", lambda: coordinator)
    monkeypatch.setenv("DAEVAI_RESEARCH_DATABASE_URL",
                       "postgresql+asyncpg://fixture_reader@127.0.0.1:5432/fixture")
    monkeypatch.setenv("DAEVAI_RESEARCH_SOURCE_REVISION", "")
    called = []

    def forbidden(label):
        def fail(*args, **kwargs):
            called.append(label)
            raise AssertionError(label + " ran despite invalid source revision")
        return fail

    monkeypatch.setattr(runner, "create_async_engine", forbidden("engine creation"))
    monkeypatch.setattr(runner.PostgresSource, "open", forbidden("source open"))
    monkeypatch.setattr(registry, "_consume", forbidden("freeze consume"))
    args = ["evaluate-frozen", "--freeze", freeze.freeze_id, "--out", str(output)]
    with redirect_stdout(io.StringIO()) as stdout, redirect_stderr(io.StringIO()) as stderr:
        status = runner.main(args)
    states = [event.state for event in registry.access_events(freeze.freeze_id)]
    assert (status, stdout.getvalue(), stderr.getvalue()) == (1, "", "coordinator_configuration\n")
    assert called == [] and states == [] and not output.exists(), (called, states)
    print(json.dumps({"cli_exit": status, "cli_stderr": stderr.getvalue().strip(),
                      "engine_creations": called.count("engine creation"),
                      "source_opens": called.count("source open"),
                      "freeze_consume_calls": called.count("freeze consume"),
                      "access_states": states, "output_exists": output.exists(),
                      "limits": "Exact runner main helper and registry, injected owner startup, poison engine/source/consume guards, synthetic only."},
                     indent=2))
    return
'''
assert definition.count(before) == 1 and definition.count(at_output) == 1
scope.update(runner=runner, EnrolledDatabaseIdentity=EnrolledDatabaseIdentity, PostgresRelation=PostgresRelation,
             redirect_stderr=redirect_stderr, redirect_stdout=redirect_stdout, io=io)
exec(definition.replace(before, with_binding + before).replace(at_output, at_output + exercise), scope)  # noqa: S102 - instrument the fixed archived test fixture
with tempfile.TemporaryDirectory(prefix="p1d-b037-empty-revision-fixture-") as folder, MonkeyPatch.context() as patch:
    scope["test_full_synthetic_frozen_replay_has_only_a_verified_approved_release"](Path(folder), patch, None)

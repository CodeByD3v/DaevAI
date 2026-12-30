"""Run from an exact b037289 archive. No network, production or real protected data."""
import inspect
import runpy
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path

from pydantic import ValidationError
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
exercise = '''    monkeypatch.setattr(runner, "_configured", lambda: coordinator)
    monkeypatch.setenv("DAEVAI_RESEARCH_DATABASE_URL",
                       "postgresql+asyncpg://fixture_reader@127.0.0.1:5432/fixture")
    monkeypatch.setenv("DAEVAI_RESEARCH_SOURCE_REVISION", "")
    opened = []

    @asynccontextmanager
    async def memory_only_provider(provider, lease):
        lease.require_payload()
        opened.append(provider.source_revision)
        async with _SyntheticSource(grant).open(lease) as stream:
            yield stream

    monkeypatch.setattr(runner.PostgresSource, "open", memory_only_provider)
    args = ["evaluate-frozen", "--freeze", freeze.freeze_id, "--out", str(output)]
    with pytest.raises(ValidationError) as failed:
        runner.main(args)
    locations = [list(issue["loc"]) for issue in failed.value.errors()]
    events = registry.access_events(freeze.freeze_id)
    received = events[-1].rows
    assert locations == [["source_revision"]], locations
    assert [event.state for event in events] == ["STARTED", "INTERRUPTED"], events
    assert opened == [""] and received > 0 and not output.exists(), (opened, received)
    print(json.dumps({"source_revision_validation_locations": locations,
                      "access_states": [event.state for event in events],
                      "synthetic_rows_received": received, "source_opens": len(opened),
                      "output_exists": output.exists(), "tcp_connections": 0,
                      "limits": "Exact runner main helper and registry; synthetic memory stream substituted for SQL, and owner startup injected."},
                     indent=2))
    return
'''
assert definition.count(before) == 1 and definition.count(at_output) == 1
scope.update(runner=runner, EnrolledDatabaseIdentity=EnrolledDatabaseIdentity, PostgresRelation=PostgresRelation,
             asynccontextmanager=asynccontextmanager, ValidationError=ValidationError)
exec(definition.replace(before, with_binding + before).replace(at_output, at_output + exercise), scope)  # noqa: S102 - instrument the fixed archived test fixture
with tempfile.TemporaryDirectory(prefix="p1d-b037-empty-revision-fixture-") as folder, MonkeyPatch.context() as patch:
    scope["test_full_synthetic_frozen_replay_has_only_a_verified_approved_release"](Path(folder), patch, None)

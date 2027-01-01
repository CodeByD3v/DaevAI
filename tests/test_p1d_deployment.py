"""Admission of a physically pinned registry through the real coordinator launcher."""

import os
import sqlite3
from pathlib import Path
from shutil import copyfile

import pytest

from research.contracts import ActivePolicy, ResearchError, SourceIdentity
from research.deployment import deployment_record
from research.manifest import digest
from research.registry import Registry
from research.runner import _configured, _configured_postgres, main


@pytest.fixture
def enrollment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    root = tmp_path / "retained"
    root.mkdir()
    registry = tmp_path / "registered.sqlite"
    Registry(registry)
    policy = tmp_path / "active.json"
    policy.write_bytes(ActivePolicy(requester="fixture", grants=(), protected=()).canonical_bytes)
    record = tmp_path / "deployment.json"
    record.write_bytes(deployment_record(registry, root, "fixture-retained", 1 << 20))
    for key, value in {
        "ROOT": root, "ROOT_ID": "fixture-retained", "REGISTRY": registry, "POLICY": policy,
        "POLICY_SHA256": digest(policy.read_bytes()), "QUOTA_BYTES": 1 << 20, "DEPLOYMENT": record,
        "DEPLOYMENT_SHA256": digest(record.read_bytes()),
    }.items():
        monkeypatch.setenv("DAEVAI_RESEARCH_" + key, str(value))
    return registry, root


def test_cli_refuses_shadow_or_uninitialized_registry(
    enrollment: tuple[Path, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    registry, _ = enrollment
    assert main(["plan", "--registration", "unknown"]) == 1
    assert capsys.readouterr().err == "unknown_registration\n"
    copy = tmp_path / "copied.sqlite"
    copyfile(registry, copy)
    missing = tmp_path / "missing.sqlite"
    before = copy.read_bytes()

    def opened(*_args, **_kwargs):
        pytest.fail("unbound registry reached sqlite")

    monkeypatch.setattr(sqlite3, "connect", opened)
    for target in (copy, missing):
        monkeypatch.setenv("DAEVAI_RESEARCH_REGISTRY", str(target))
        assert main(["plan", "--registration", "unknown"]) == 1
        assert capsys.readouterr().err == "deployment_identity_mismatch\n"
    assert copy.read_bytes() == before
    assert not missing.exists()


def test_registry_and_root_swap_refused_after_configuration(
    enrollment: tuple[Path, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    registry, root = enrollment
    coordinator = _configured()
    original = tmp_path / "old.sqlite"
    registry.rename(original)
    copyfile(original, registry)
    with pytest.raises(ResearchError, match="deployment_identity_mismatch"):
        coordinator.registry.registration("fixture")
    registry.unlink()
    original.rename(registry)
    alias = registry.with_name("hardlink.sqlite")
    os.link(registry, alias)
    try:
        with pytest.raises(ResearchError, match="deployment_identity_mismatch"):
            coordinator.registry.registration("fixture")
    finally:
        alias.unlink()
    root.rename(tmp_path / "old-root")
    root.mkdir()
    with pytest.raises(ResearchError, match="deployment_identity_mismatch"), coordinator.registry.replay_worker():
        pytest.fail("root swap admitted a replay")


@pytest.mark.parametrize("revision", ("", "no spaces", "r" * 65))
def test_configured_source_revision_rejected_before_engine(
    revision: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DAEVAI_RESEARCH_SOURCE_REVISION", revision)
    monkeypatch.setenv("DAEVAI_RESEARCH_DATABASE_URL", "postgresql+asyncpg://127.0.0.1:5432/disposable")
    monkeypatch.setattr("research.runner.create_async_engine", lambda *_args, **_kw: pytest.fail("engine created"))
    source = SourceIdentity(name="fixture", venue="synthetic", network="testnet", retained_root="fixture")
    with pytest.raises(ResearchError, match="coordinator_configuration"):
        _configured_postgres(source)

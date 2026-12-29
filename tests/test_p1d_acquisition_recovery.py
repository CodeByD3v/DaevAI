"""Kill real subprocesses on both sides of the snapshot commit boundaries."""

from __future__ import annotations

import asyncio
import json
import sqlite3
import subprocess
import sys
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import AbstractContextManager, closing, contextmanager
from dataclasses import replace
from pathlib import Path
from time import monotonic, sleep
from unittest.mock import patch

import pytest

from research import datasets
from research.access import ReadLease, authorize
from research.contracts import BAR_MS, ActivePolicy, ResearchError, SnapshotRef
from research.datasets import DatasetStore
from research.registry import Registry
from tests.test_p1d_snapshots import FixtureSource, lease, trade

MODULE = "tests.test_p1d_acquisition_recovery"


def store(root: Path) -> DatasetStore:
    return DatasetStore(Registry(root / "registry.sqlite"), root, "research-root", quota_bytes=1 << 29)


def checkpoint(root: Path, phase: str) -> None:
    (root / f"ready-{phase}").touch()
    sleep(30)
    raise AssertionError("Parent did not terminate the paused worker")


@contextmanager
def pause_worker(root: Path, phase: str, *extra: str) -> Iterator[subprocess.Popen[bytes]]:
    ready = root / f"ready-{phase}"
    command = [sys.executable, "-B", "-m", MODULE, str(root), phase, *extra]
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as child:
        try:
            deadline = monotonic() + 10
            while not ready.exists() and child.poll() is None and monotonic() < deadline:
                sleep(.01)
            if not ready.exists():
                child.kill()
                _, output = child.communicate(timeout=10)
                pytest.fail(f"{phase} did not reach its process barrier: {output!r}")
            yield child
        finally:
            if child.poll() is None:
                child.kill()
            child.communicate(timeout=10)
        assert child.returncode != 0


def independently_recover(root: Path, key: str, principal: str = "owner") -> tuple[int, str]:
    child = subprocess.run(
        [sys.executable, "-B", "-m", MODULE, str(root), "recover", key, principal],
        capture_output=True, check=False, timeout=20, text=True,
    )
    assert not child.stderr, child.stderr
    return child.returncode, child.stdout.strip()


def journal(root: Path, key: str | None = None) -> tuple[str, list[str]]:
    with closing(sqlite3.connect(root / "registry.sqlite")) as connection:
        if key is None:
            key, = connection.execute("SELECT id FROM acquisitions ORDER BY rowid DESC LIMIT 1").fetchone()
        states = connection.execute(
            "SELECT state FROM acquisition_events WHERE id=? ORDER BY sequence", (key,),
        ).fetchall()
    assert key is not None
    return key, [state for state, in states]


def fresh_snapshot(root: Path) -> SnapshotRef:
    grant = lease()
    source = FixtureSource(grant.grant.source, (trade(102),))
    reference = asyncio.run(store(root).extract(grant, source, root / "fresh"))
    assert source.opens == 1
    return reference


@pytest.mark.parametrize("boundary", ("started", "shard", "coverage", "manifest"))
def test_unprepared_process_death_is_terminal_and_unblocks_a_fresh_acquisition(
    tmp_path: Path, boundary: str,
) -> None:
    with pause_worker(tmp_path, boundary):
        key, states = journal(tmp_path)
        assert states == ["STARTED"] and not (tmp_path / "out").exists()
    assert independently_recover(tmp_path, key, "other") == (1, "scope_denied")
    assert journal(tmp_path, key)[1] == ["STARTED"]
    if boundary != "started":
        assert (tmp_path / f".staged-{key}" / key).is_dir()
    assert independently_recover(tmp_path, key) == (1, "acquisition_interrupted")
    assert independently_recover(tmp_path, key) == (1, "acquisition_interrupted")
    assert journal(tmp_path, key)[1] == ["STARTED", "INTERRUPTED"]
    assert not (tmp_path / f".staged-{key}").exists()
    accounting = Registry(tmp_path / "registry.sqlite").acquisition_input_accounting(key)
    assert accounting.reason == "acquisition_interrupted"
    if boundary in ("coverage", "manifest"):
        assert accounting.completeness == "complete" and accounting.families["trade"].retained_records == 1
    else:
        assert accounting.completeness == "unknown" and accounting.contamination == "unknown"
    assert fresh_snapshot(tmp_path).acquisition_id != key


@pytest.mark.parametrize("boundary", ("before-promotion", "after-promotion", "before-commit"))
def test_prepared_snapshot_recovers_exactly_once_and_pins_original_audit(tmp_path: Path, boundary: str) -> None:
    with pause_worker(tmp_path, boundary):
        key, states = journal(tmp_path)
        assert states == ["STARTED", "PREPARED"]
        assert independently_recover(tmp_path, key) == (1, "acquisition_in_progress")
    competing = fresh_snapshot(tmp_path)
    assert competing.acquisition_id != key
    assert independently_recover(tmp_path, key, "other") == (1, "scope_denied")
    first = independently_recover(tmp_path, key)
    assert first == independently_recover(tmp_path, key) and first[0] == 0
    pin = SnapshotRef.model_validate_json(first[1])
    assert pin.acquisition_id == key
    assert journal(tmp_path, key)[1] == ["STARTED", "PREPARED", "PUBLISHED"]
    reopened = store(tmp_path)
    replay = lease("run-development", pin)
    with reopened.open_snapshot(replay, pin) as snapshot:
        assert tuple(row.payload[3] for row in snapshot.rows()) == (101,)
        embedded = snapshot.coverage()
        assert isinstance(embedded, dict)
        assert reopened.read_audit(replay, pin, embedded["audit_id"]) == embedded
    assert reopened.registry.acquisition_input_accounting(key).families["trade"].retained_records == 1


def test_interrupted_cleanup_and_unrelated_authorized_retry(tmp_path: Path) -> None:
    with pause_worker(tmp_path, "manifest"):
        key, _ = journal(tmp_path)
    with pause_worker(tmp_path, "cleanup", key):
        assert journal(tmp_path, key)[1] == ["STARTED", "INTERRUPTED"]
        assert (tmp_path / f".staged-{key}").is_dir()
    assert fresh_snapshot(tmp_path).acquisition_id != key
    assert not (tmp_path / f".staged-{key}").exists()
    assert independently_recover(tmp_path, key) == (1, "acquisition_interrupted")


def test_unfinished_cleanup_remains_charged_until_bytes_are_removed(tmp_path: Path) -> None:
    with pause_worker(tmp_path, "manifest"):
        key, _ = journal(tmp_path)
    with patch("research.datasets.shutil.rmtree", side_effect=PermissionError("fixture cleanup denial")), pytest.raises(
        ResearchError, match="snapshot_quota",
    ):
        fresh_snapshot(tmp_path)
    assert (tmp_path / f".staged-{key}").is_dir()
    assert journal(tmp_path, key)[1] == ["STARTED", "INTERRUPTED"]
    assert fresh_snapshot(tmp_path).acquisition_id != key
    assert not (tmp_path / f".staged-{key}").exists()


def test_dead_reservation_without_payload_cannot_exhaust_another_grants_quota(tmp_path: Path) -> None:
    with pause_worker(tmp_path, "started"):
        key, _ = journal(tmp_path)
    grant = lease(who="other")
    reader = FixtureSource(grant.grant.source, (trade(102),))
    result = asyncio.run(store(tmp_path).extract(grant, reader, tmp_path / "separate-grant"))
    assert result.acquisition_id != key and reader.opens == 1
    assert journal(tmp_path, key)[1] == ["STARTED", "INTERRUPTED"]
    assert not (tmp_path / f".staged-{key}").exists()


def test_dead_recovery_worker_reuses_bounded_private_scratch(tmp_path: Path) -> None:
    with pause_worker(tmp_path, "before-promotion"):
        key, _ = journal(tmp_path)
    with pause_worker(tmp_path, "recovery-copy", key):
        scratch = tmp_path / f".recovery-{key}"
        assert (scratch / "coverage.json").is_file()
        assert not (tmp_path / "out").exists()
    assert independently_recover(tmp_path, key)[0] == 0
    assert journal(tmp_path, key)[1] == ["STARTED", "PREPARED", "PUBLISHED"]
    assert not (tmp_path / f".recovery-{key}").exists()


def test_concurrent_fresh_recovery_commits_one_publication(tmp_path: Path) -> None:
    with pause_worker(tmp_path, "before-promotion"):
        key, _ = journal(tmp_path)
    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = [pool.submit(independently_recover, tmp_path, key) for _ in range(2)]
        results = [job.result() for job in jobs]
    successful = [row for row in results if row[0] == 0]
    assert successful
    assert all(row == successful[0] or row == (1, "acquisition_in_progress") for row in results)
    assert journal(tmp_path, key)[1] == ["STARTED", "PREPARED", "PUBLISHED"]
    assert independently_recover(tmp_path, key) == successful[0]


def test_recover_preexisting_staging_format_preserves_original_manifest(tmp_path: Path) -> None:
    grant = lease()
    with patch("research.datasets._promote", side_effect=OSError("fixture promotion failure")), pytest.raises(
        ResearchError, match="snapshot_publication_error",
    ):
        asyncio.run(store(tmp_path).extract(grant, FixtureSource(grant.grant.source, (trade(),)), tmp_path / "out"))
    key, _ = journal(tmp_path)
    stage = tmp_path / f".staged-{key}"
    bundle = stage / key
    manifest = (bundle / "snapshot-manifest.json").read_bytes()
    bundle.rename(tmp_path / "legacy")
    stage.rmdir()
    (tmp_path / "legacy").rename(stage)
    result = independently_recover(tmp_path, key)
    assert result[0] == 0 and result == independently_recover(tmp_path, key)
    assert (tmp_path / "out" / key / "snapshot-manifest.json").read_bytes() == manifest


def test_recovery_uses_renewed_exact_scope_without_changing_immutable_manifest(tmp_path: Path) -> None:
    with pause_worker(tmp_path, "before-promotion"):
        key, _ = journal(tmp_path)
    original = lease()
    reopened = store(tmp_path)
    with pytest.raises(ResearchError, match="scope_denied"):
        reopened.recover_development(replace(original, _clock=lambda: 12 * BAR_MS), key)
    new_grant = original.grant.model_copy(update={"grant_id": "renewed", "valid_until_ms": 13 * BAR_MS})
    renewed_plan = original.plan.model_copy(update={"grant_id": new_grant.grant_id, "grant_sha256": new_grant.sha256})
    policy = ActivePolicy(requester=new_grant.requester, grants=(new_grant,), protected=())
    renewed = authorize(renewed_plan, lambda: policy, "snapshot", clock=lambda: 12 * BAR_MS)
    manifest = (tmp_path / f".staged-{key}" / key / "snapshot-manifest.json").read_bytes()
    pin = reopened.recover_development(renewed, key)
    assert pin == reopened.recover_development(renewed, key)
    assert (tmp_path / "out" / key / "snapshot-manifest.json").read_bytes() == manifest
    with closing(sqlite3.connect(reopened.registry.path)) as database:
        assert database.execute("SELECT grant_sha, plan_sha FROM acquisitions WHERE id=?", (key,)).fetchone() == (
            original.grant.sha256, original.plan.sha256,
        )
        assert database.execute(
            "SELECT grant_sha, plan_sha FROM acquisition_recovery_pins_v1 WHERE id=?", (key,),
        ).fetchone() == (renewed.grant.sha256, renewed.plan.sha256)


@pytest.mark.parametrize("fault", ("corrupt", "collision", "rename", "competing_stage"))
def test_recovery_preserves_existing_bytes_and_allows_fresh_destination(tmp_path: Path, fault: str) -> None:
    grant = lease()
    original = store(tmp_path)
    destination = tmp_path / "out"
    source = FixtureSource(grant.grant.source, (trade(),))
    with patch("research.datasets._promote", side_effect=OSError("fixture promotion failure")), pytest.raises(
        ResearchError, match="snapshot_publication_error",
    ):
        asyncio.run(original.extract(grant, source, destination))
    key, states = journal(tmp_path)
    assert states == ["STARTED", "PREPARED"]
    stage = tmp_path / f".staged-{key}" / key
    if fault == "corrupt":
        path = stage / "shard-000000.jsonl"
        path.write_bytes(b"tampered")
    elif fault == "collision":
        destination.mkdir()
        path = destination / "operator-data"
        path.write_bytes(b"do not replace")
    elif fault == "competing_stage":
        wrapper = tmp_path / f".promotion-{key}"
        wrapper.mkdir()
        path = wrapper / "unexpected"
        path.write_bytes(b"do not replace")
    else:
        first = independently_recover(tmp_path, key)
        assert first[0] == 0 and first == independently_recover(tmp_path, key)
        assert source.opens == 1
        return
    before = path.read_bytes()
    assert independently_recover(tmp_path, key) == (1, "snapshot_integrity")
    assert independently_recover(tmp_path, key) == (1, "snapshot_integrity")
    assert journal(tmp_path, key)[1] == ["STARTED", "PREPARED", "ERROR"]
    assert path.read_bytes() == before
    assert fresh_snapshot(tmp_path).acquisition_id != key


def crashed_acquisition(root: Path, phase: str) -> None:
    opened = store(root)
    grant = lease()
    source = FixtureSource(grant.grant.source, (trade(),))
    with contextmanager_patches(root, phase, opened):
        asyncio.run(opened.extract(grant, source, root / "out"))


@contextmanager
def contextmanager_patches(root: Path, phase: str, opened: DatasetStore) -> Iterator[None]:
    reserve = opened.registry.reserve_acquisition
    promote = datasets._promote
    write = datasets._write
    publish = opened.registry.publish_acquisition
    transaction = opened.registry._write

    def after_reservation(*args: object) -> tuple[str, int]:
        assert isinstance(args[0], ReadLease)
        assert isinstance(args[1], str) and isinstance(args[2], str) and isinstance(args[3], int)
        result = reserve(args[0], args[1], args[2], args[3])
        checkpoint(root, phase)
        return result

    def during_write(path: Path, data: bytes) -> None:
        if path.name == {"coverage": "coverage.json", "manifest": "snapshot-manifest.json"}[phase]:
            path.write_bytes(data[:len(data) // 2])
            checkpoint(root, phase)
        write(path, data)

    def around_promotion(stage: Path, destination: Path) -> None:
        if phase == "before-promotion":
            checkpoint(root, phase)
        promote(stage, destination)
        checkpoint(root, phase)

    @contextmanager
    def wait_before_commit() -> Iterator[sqlite3.Connection]:
        with transaction() as connection:
            yield connection
            checkpoint(root, phase)

    def uncommitted_publish(grant: ReadLease, reference: SnapshotRef) -> None:
        with patch.object(opened.registry, "_write", wait_before_commit):
            publish(grant, reference)

    selected: AbstractContextManager[object]
    if phase == "started":
        selected = patch.object(opened.registry, "reserve_acquisition", after_reservation)
    elif phase == "shard":
        selected = patch("research.datasets.os.fsync", side_effect=lambda _: checkpoint(root, phase))
    elif phase in ("coverage", "manifest"):
        selected = patch("research.datasets._write", during_write)
    elif phase in ("before-promotion", "after-promotion"):
        selected = patch("research.datasets._promote", around_promotion)
    else:
        selected = patch.object(opened.registry, "publish_acquisition", uncommitted_publish)
    with selected:
        yield


def child(root: Path, phase: str, args: list[str]) -> int:
    if phase not in ("recover", "cleanup", "recovery-copy"):
        crashed_acquisition(root, phase)
        raise AssertionError("Interrupted acquisition returned")
    key = args[0]
    opened = store(root)
    if phase == "recovery-copy":
        original = opened._checked_copy

        def paused_copy(source: Path, destination: Path, size: int, sha: str) -> None:
            original(source, destination, size, sha)
            checkpoint(root, phase)

        with patch.object(opened, "_checked_copy", side_effect=paused_copy):
            opened.recover_development(lease(), key)
        raise AssertionError("Interrupted verification returned")
    if phase == "cleanup":
        def partial_cleanup(staged: Path) -> None:
            next((staged / key).glob("shard-*")).unlink()
            checkpoint(root, phase)

        with patch("research.datasets.shutil.rmtree", partial_cleanup):
            opened.recover_development(lease(), key)
        raise AssertionError("Interrupted cleanup returned")
    try:
        result = opened.recover_development(lease(who=args[1]), key)
    except ResearchError as error:
        print(error.reason)
        return 1
    print(json.dumps(result.model_dump(mode="json"), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(child(Path(sys.argv[1]), sys.argv[2], sys.argv[3:]))

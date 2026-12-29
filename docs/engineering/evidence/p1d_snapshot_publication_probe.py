"""Exercise synthetic snapshot publication faults and retain restart limitations."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sqlite3
import subprocess
import sys
from collections.abc import Awaitable, Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from research.access import ReadLease
from research.contracts import ResearchError, SnapshotRef
from research.datasets import DatasetStore
from research.registry import Registry
from tests.test_p1d_snapshots import FixtureSource, lease, trade

MODULE = "docs.engineering.evidence.p1d_snapshot_publication_probe"


async def reject_extract(extraction: Awaitable[SnapshotRef], reason: str) -> None:
    try:
        await extraction
    except ResearchError as error:
        assert error.reason == reason, error.reason
    else:
        raise AssertionError("Interrupted or conflicting publication succeeded")


def new_store(root: Path) -> DatasetStore:
    return DatasetStore(Registry(root / "index.sqlite"), root, "research-root", quota_bytes=1 << 31)


def journal(store: DatasetStore) -> tuple[str, str, SnapshotRef | None]:
    with closing(sqlite3.connect(store.registry.path)) as connection:
        key, state, content, manifest = connection.execute(
            "SELECT id, state, content_id, manifest_sha FROM acquisition_events ORDER BY sequence DESC LIMIT 1"
        ).fetchone()
    reference = (
        SnapshotRef(acquisition_id=key, content_id=content, manifest_sha256=manifest)
        if content is not None else None
    )
    return key, state, reference


def reject_open(store: DatasetStore, reference: SnapshotRef) -> None:
    try:
        with store.open_snapshot(lease("run-development", reference), reference):
            raise AssertionError("Invalid snapshot reached consumers")
    except ResearchError as error:
        assert error.reason == "snapshot_integrity", error.reason


async def flush_fault(root: Path, failed_flush: int) -> dict[str, object]:
    store = new_store(root)
    grant = lease()
    source = FixtureSource(grant.grant.source, (trade(),))
    destination = root / "bundle"
    fsync = os.fsync
    attempted = 0
    last_inventory: list[str] = []

    def interrupt(descriptor: int) -> None:
        nonlocal attempted, last_inventory
        attempted += 1
        private = next(root.glob(".staged-*"))
        last_inventory = sorted(path.name for path in private.iterdir())
        if attempted == failed_flush:
            raise OSError("synthetic flush fault")
        fsync(descriptor)

    with patch("research.datasets.os.fsync", side_effect=interrupt):
        await reject_extract(store.extract(grant, source, destination), "snapshot_publication_error")
    key, state, reference = journal(new_store(root))
    assert attempted == failed_flush and state == "ERROR" and reference is None
    assert not destination.exists() and not tuple(root.glob(".staged-*"))
    input_accounting = store.registry.acquisition_input_accounting(key)
    assert input_accounting.reason == "snapshot_publication_error"
    expected_files = sorted(("shard-000000.jsonl", "coverage.json", "snapshot-manifest.json")[:failed_flush])
    assert last_inventory == expected_files
    successor = await new_store(root).extract(grant, source, root / "successor")
    assert successor.acquisition_id != key
    return {"last_inventory": last_inventory, "journal": state,
            "source_completeness": input_accounting.completeness, "successor_published": True}


async def rename_fault(root: Path) -> dict[str, object]:
    store = new_store(root)
    grant = lease()
    source = FixtureSource(grant.grant.source, (trade(),))
    destination = root / "bundle"
    with patch.object(Path, "rename", side_effect=OSError("synthetic rename fault")):
        await reject_extract(store.extract(grant, source, destination), "snapshot_publication_error")
    reopened = new_store(root)
    key, state, reference = journal(reopened)
    assert state == "PREPARED" and reference is not None and reference.acquisition_id == key
    assert (root / f".staged-{key}" / "snapshot-manifest.json").is_file()
    assert destination.is_dir() and not tuple(destination.iterdir())
    reject_open(reopened, reference)
    try:
        reopened.recover_development(grant, reference)
    except ResearchError as error:
        assert error.reason == "snapshot_integrity", error.reason
        recovery = error.reason
    else:
        recovery = "published"
    result: dict[str, object] = {"journal_at_restart": state, "unpublished_read_denied": True,
                                 "recovery_with_empty_destination": recovery}
    if recovery != "published":
        competitor = FixtureSource(grant.grant.source, (trade(102),))
        await reject_extract(reopened.extract(grant, competitor, root / "successor"), "acquisition_in_progress")
        assert competitor.opens == 0
        result["fresh_acquisition"] = "acquisition_in_progress"
    return result


async def registry_fault(root: Path) -> dict[str, object]:
    store = new_store(root)
    grant = lease()
    source = FixtureSource(grant.grant.source, (trade(),))
    destination = root / "bundle"
    open_write = store.registry._write
    publish = store.registry.publish_acquisition

    @contextmanager
    def rollback_after_write() -> Iterator[sqlite3.Connection]:
        with open_write() as transaction:
            yield transaction
            state = transaction.execute(
                "SELECT state FROM acquisition_events ORDER BY sequence DESC LIMIT 1"
            ).fetchone()
            assert state == ("PUBLISHED",)
            raise OSError("synthetic commit fault")

    def commit_fault(approved: ReadLease, pinned: SnapshotRef) -> None:
        with patch.object(store.registry, "_write", side_effect=rollback_after_write):
            publish(approved, pinned)

    with patch.object(store.registry, "publish_acquisition", side_effect=commit_fault):
        await reject_extract(store.extract(grant, source, destination), "snapshot_publication_error")
    reopened = new_store(root)
    _, state, reference = journal(reopened)
    assert state == "PREPARED" and reference is not None
    assert (destination / reference.acquisition_id / "snapshot-manifest.json").is_file()
    reject_open(reopened, reference)
    assert reopened.recover_development(grant, reference) == reference
    assert reopened.recover_development(grant, reference) == reference and source.opens == 1
    assert journal(reopened)[1] == "PUBLISHED"
    return {"uncommitted_publish_write_rolled_back": True, "journal_at_restart": state,
            "finished": "PUBLISHED", "source_opens": source.opens}


async def post_hash_mutation(root: Path) -> dict[str, object]:
    store = new_store(root)
    grant = lease()
    source = FixtureSource(grant.grant.source, (trade(),))
    destination = root / "bundle"
    reference = await store.extract(grant, source, destination)
    shard = destination / reference.acquisition_id / "shard-000000.jsonl"
    original_copy = store._checked_copy

    def change_after_copy(path: Path, scratch: Path, size: int, sha: str) -> None:
        original_copy(path, scratch, size, sha)
        if path == shard:
            original = path.read_bytes()
            changed = original.replace(b"101", b"102", 1)
            assert changed != original and len(changed) == len(original)
            path.write_bytes(changed)

    with patch.object(store, "_checked_copy", side_effect=change_after_copy), store.open_snapshot(
        lease("run-development", reference), reference,
    ) as snapshot:
        assert [item.payload[3] for item in snapshot.rows()] == [101]
    reject_open(new_store(root), reference)
    return {"consumer_close": 101, "mutated_source_close": 102, "next_verification": "snapshot_integrity"}


async def child_crash(root: Path, boundary: str) -> None:
    store = new_store(root)
    grant = lease()
    source = FixtureSource(grant.grant.source, (trade(),))
    target = "research.datasets.os.fsync" if boundary == "before_prepare" else "research.datasets.Path.rename"
    with patch(target, side_effect=lambda *_args: os._exit(91)):
        await store.extract(grant, source, root / "bundle")
    raise AssertionError("Fixture child did not reach crash boundary")


async def restart_after_crash(root: Path, boundary: str) -> dict[str, str]:
    worker = await asyncio.to_thread(
        subprocess.run,
        [sys.executable, "-B", "-m", MODULE, str(root), boundary],
        timeout=30, check=False, capture_output=True, text=True,
    )
    assert worker.returncode == 91, worker.stderr
    reopened = new_store(root)
    _, state, reference = journal(reopened)
    if boundary == "before_prepare":
        assert state == "STARTED" and reference is None and not (root / "bundle").exists()
        recovery = "no_sealed_reference"
    else:
        assert state == "PREPARED" and reference is not None
        reject_open(reopened, reference)
        try:
            reopened.recover_development(lease(), reference)
        except ResearchError as error:
            assert error.reason == "snapshot_integrity", error.reason
            recovery = error.reason
        else:
            recovery = "published"
    result = {"child_exit": str(worker.returncode), "journal": state, "restart": recovery}
    if recovery != "published":
        grant = lease()
        source = FixtureSource(grant.grant.source, (trade(102),))
        await reject_extract(reopened.extract(grant, source, root / "successor"), "acquisition_in_progress")
        assert source.opens == 0
        result["fresh_acquisition"] = "acquisition_in_progress"
    return result


async def run(root: Path) -> dict[str, object]:
    cases = ("shard", "coverage", "manifest", "rename", "registry", "post_hash", "before_prepare", "before_rename")
    for case in cases:
        (root / case).mkdir()
    return {
        "flush": {name: await flush_fault(root / name, n) for n, name in enumerate(cases[:3], 1)},
        "rename": await rename_fault(root / "rename"),
        "registry": await registry_fault(root / "registry"),
        "post_hash": await post_hash_mutation(root / "post_hash"),
        "restart": {boundary: await restart_after_crash(root / boundary, boundary) for boundary in cases[-2:]},
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, nargs="?")
    parser.add_argument("boundary", choices=("before_prepare", "before_rename"), nargs="?")
    args = parser.parse_args()
    if args.root is not None:
        asyncio.run(child_crash(args.root, args.boundary))
    else:
        with TemporaryDirectory(prefix="p1d-publication-probe-") as directory:
            print(json.dumps(asyncio.run(run(Path(directory))), indent=2))

"""Verify ordinary I/O faults and the reader boundary on the candidate."""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from research.contracts import ResearchError
from research.datasets import DatasetStore
from research.registry import Registry
from tests.test_p1d_acquisition_recovery import independently_recover, journal
from tests.test_p1d_snapshots import FixtureSource, lease, trade


def store(root: Path) -> DatasetStore:
    return DatasetStore(Registry(root / "registry.sqlite"), root, "research-root", quota_bytes=8 << 20)


async def fail_write(root: Path, phase: str) -> dict[str, object]:
    root.mkdir()
    grant = lease()
    source = FixtureSource(grant.grant.source, (trade(),))
    original = store(root)
    destination = root / "incomplete"
    prior_fsync, prior_open = os.fsync, Path.open
    stages = ("shard_flush", "coverage_flush", "manifest_flush")
    fsync_calls = 0
    append_calls = 0

    def fail_fsync(descriptor: int) -> None:
        nonlocal fsync_calls
        fsync_calls += 1
        if phase in stages and fsync_calls == stages.index(phase) + 1:
            raise OSError("synthetic flush failure")
        prior_fsync(descriptor)

    def open_shard(path: Path, *args, **kwargs):
        stream = prior_open(path, *args, **kwargs)
        if phase != "shard_append" or path.name != "shard-000000.jsonl" or args != ("xb",):
            return stream
        witness = Mock(wraps=stream)

        def append(data: bytes) -> int:
            nonlocal append_calls
            append_calls += 1
            stream.write(data[:8])
            raise OSError("synthetic shard append failure")

        witness.write.side_effect = append
        return witness

    with patch("research.datasets.os.fsync", side_effect=fail_fsync), patch.object(Path, "open", open_shard):
        try:
            await original.extract(grant, source, destination)
        except ResearchError as error:
            assert error.reason == "snapshot_publication_error"
        else:
            raise AssertionError("An incomplete acquisition became visible")
    key, states = journal(root)
    assert states == ["STARTED", "ERROR"] and not destination.exists()
    assert not (root / f".staged-{key}").exists()
    if phase == "shard_append":
        assert append_calls == 1
    assert original.registry.acquisition_input_accounting(key).reason == "snapshot_publication_error"
    replacement = await store(root).extract(grant, source, root / "replacement")
    return {"states": states, "partial_visible": False, "replacement_new_id": replacement.acquisition_id != key}


async def post_hash_read(root: Path) -> dict[str, object]:
    root.mkdir()
    grant = lease()
    source = FixtureSource(grant.grant.source, (trade(),))
    original = store(root)
    destination = root / "published"
    reference = await original.extract(grant, source, destination)
    pinned = lease("run-development", reference)
    copy = original._checked_copy

    def mutate_after_copy(path: Path, target: Path, size: int, sha: str) -> None:
        copy(path, target, size, sha)
        if path.name == "shard-000000.jsonl":
            before = path.read_bytes()
            changed = before.replace(b"101", b"102", 1)
            assert changed != before and len(changed) == len(before)
            path.write_bytes(changed)

    with (
        patch.object(original, "_checked_copy", side_effect=mutate_after_copy),
        original.open_snapshot(pinned, reference) as verified,
    ):
        assert [row.payload[3] for row in verified.rows()] == [101]
    try:
        with store(root).open_snapshot(pinned, reference):
            raise AssertionError("Mutated retained bytes reached a new consumer")
    except ResearchError as error:
        assert error.reason == "snapshot_integrity"
    return {"private_copy_close": 101, "changed_close": 102, "second_consumer": "snapshot_integrity"}


async def verify_same_content_grants(root: Path) -> dict[str, object]:
    root.mkdir()
    dataset = store(root)
    owner, other = lease(), lease(who="other")
    first = await dataset.extract(owner, FixtureSource(owner.grant.source, (trade(),)), root / "first")
    second = await dataset.extract(other, FixtureSource(other.grant.source, (trade(),)), root / "second")
    assert first.content_id == second.content_id
    assert first.acquisition_id != second.acquisition_id and first.manifest_sha256 != second.manifest_sha256
    denial = independently_recover(root, first.acquisition_id, "other")
    assert denial == (1, "scope_denied")
    return {"same_content": True, "independent_acquisitions": True, "other_grant_recovery": denial[1]}


async def reject_legacy_empty_destination(root: Path) -> dict[str, object]:
    root.mkdir()
    dataset = store(root)
    grant = lease()
    with patch("research.datasets._promote", side_effect=OSError("synthetic rename failure")):
        try:
            await dataset.extract(grant, FixtureSource(grant.grant.source, (trade(),)), root / "legacy-output")
        except ResearchError as error:
            assert error.reason == "snapshot_publication_error"
        else:
            raise AssertionError("The rename fixture did not fail")
    key, _ = journal(root)
    wrapper = root / f".staged-{key}"
    (wrapper / key).rename(root / "legacy-stage")
    wrapper.rmdir()
    (root / "legacy-stage").rename(wrapper)
    destination = root / "legacy-output"
    destination.mkdir()
    original = (wrapper / "snapshot-manifest.json").read_bytes()
    first = independently_recover(root, key)
    assert first == independently_recover(root, key) == (1, "snapshot_integrity")
    assert (wrapper / "snapshot-manifest.json").read_bytes() == original and not list(destination.iterdir())
    return {"states": journal(root, key)[1], "staged_bytes_preserved": True,
            "unexplained_destination_preserved": True}


async def run(root: Path) -> dict[str, object]:
    phases = ("shard_append", "shard_flush", "coverage_flush", "manifest_flush")
    return {"io_faults": {phase: await fail_write(root / phase, phase) for phase in phases},
            "post_hash": await post_hash_read(root / "reader"),
            "independent_grants": await verify_same_content_grants(root / "grants"),
            "legacy_collision": await reject_legacy_empty_destination(root / "legacy")}


if __name__ == "__main__":
    with TemporaryDirectory(prefix="w10-readiness-publication-") as work:
        print(json.dumps(asyncio.run(run(Path(work))), indent=2))

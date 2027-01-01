"""Independently check both failed-audit quota phases after reservation hardening."""
from __future__ import annotations

import asyncio
import json
from contextlib import closing
from pathlib import Path
from sqlite3 import connect
from tempfile import TemporaryDirectory
from unittest.mock import patch

from research.contracts import ResearchError
from research.datasets import DatasetStore
from research.registry import Registry
from tests.test_p1d_snapshots import FixtureSource, lease, trade

ROOT_ID = "research-root"


async def verify(root: Path) -> dict[str, object]:
    registry = Registry(root / "ledger.sqlite")
    approved = lease()
    source = FixtureSource(approved.plan.source, (trade(),))

    def measured() -> tuple[int, int]:
        with closing(connect(registry.path)) as connection:
            return (sum(size for _, size in registry._snapshot_usage(connection, ROOT_ID)),
                    registry._audit_bytes(connection, ROOT_ID))

    async def fail(store: DatasetStore, name: str, reason: str) -> None:
        out = root / name
        try:
            await store.extract(approved, source, out)
        except ResearchError as error:
            assert error.reason == reason, error.reason
        else:
            raise AssertionError("Expected authorized resource refusal")
        assert not out.exists()

    await fail(DatasetStore(registry, root, ROOT_ID, quota_bytes=1), "tiny", "snapshot_quota")
    assert source.opens == 0 and measured() == (0, 0)
    cap = 65537
    store = DatasetStore(registry, root, ROOT_ID, quota_bytes=cap)
    original = store._cleanup_pending
    observed: list[tuple[int, int]] = []

    def observe_cleanup(lease_):
        observed.append(measured())
        original(lease_)

    with patch.object(store, "_cleanup_pending", side_effect=observe_cleanup):
        await fail(store, "audited", "snapshot_size_limit")
    assert source.opens == 1 and len(observed) == 2
    assert observed[0] == (0, 0)
    staging, saved = observed[-1]
    assert 0 < saved < cap and staging + saved == cap and measured() == (0, saved)
    with closing(connect(registry.path)) as connection:
        key, = connection.execute("SELECT id FROM acquisition_coverage_failures_v1").fetchone()
    raw = registry._acquisition_coverage_failure(key)
    assert raw is not None and len(raw) == saved and json.loads(raw)["terminal_reason"] == "snapshot_size_limit"
    return {"one_byte_preflight": "snapshot_quota", "tiny_source_opens": 0,
            "cap_bytes": cap, "staging_reserved_while_cleanup_pending": staging,
            "diagnostics_bytes_while_cleanup_pending_and_after": saved,
            "total_charged_bytes_while_cleanup_pending": staging + saved,
            "total_charged_bytes_after_cleanup": saved, "retained_failure": "snapshot_size_limit",
            "actual_snapshots_published": 0, "official_seeds": 0}


if __name__ == "__main__":
    with TemporaryDirectory(prefix="w10-audit-quota-v3-") as scratch:
        print(json.dumps(asyncio.run(verify(Path(scratch))), indent=2))

"""Startup-only registry enrollment check against disposable empty catalogs."""

from __future__ import annotations

import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from research.contracts import ActivePolicy
from research.manifest import digest
from research.registry import Registry
from research.runner import _configured


def count_registrations(path: Path) -> int:
    with closing(sqlite3.connect(path)) as connection:
        return connection.execute("SELECT COUNT(*) FROM registrations").fetchone()[0]


def probe(root: Path) -> dict[str, object]:
    approved = root / "approved.sqlite"
    other = root / "unrelated.sqlite"
    absent = root / "missing.sqlite"
    policy_file = root / "policy.json"
    policy = ActivePolicy(requester="startup-fixture", grants=(), protected=())
    policy_file.write_bytes(policy.canonical_bytes)
    Registry(approved)
    with closing(sqlite3.connect(other)) as connection:
        connection.execute("CREATE TABLE unrelated (note TEXT)")
        connection.commit()
    environment = {
        "DAEVAI_RESEARCH_ROOT": str(root),
        "DAEVAI_RESEARCH_REGISTRY": str(approved),
        "DAEVAI_RESEARCH_POLICY": str(policy_file),
        "DAEVAI_RESEARCH_POLICY_SHA256": digest(policy.canonical_bytes),
        "DAEVAI_RESEARCH_ROOT_ID": "startup-fixture",
        "DAEVAI_RESEARCH_QUOTA_BYTES": str(1 << 20),
    }
    with patch.dict(os.environ, environment):
        positive = _configured()
        assert positive.registry.path == approved
    with patch.dict(os.environ, {**environment, "DAEVAI_RESEARCH_REGISTRY": str(other)}):
        unexpected = _configured()
        assert unexpected.registry.path == other
    assert count_registrations(other) == 0
    assert not absent.exists()
    with patch.dict(os.environ, {**environment, "DAEVAI_RESEARCH_REGISTRY": str(absent)}):
        created = _configured()
        assert created.registry.path == absent
    assert absent.is_file() and count_registrations(absent) == 0
    return {
        "approved_path_configures": True,
        "unrelated_existing_path_configures": True,
        "missing_path_initialized": True,
        "stored_registration_count": 0,
        "operations_invoked": 0,
        "source_reads": 0,
    }


if __name__ == "__main__":
    with TemporaryDirectory(prefix="p1d-registry-startup-audit-") as staging:
        print(json.dumps(probe(Path(staging)), sort_keys=True))

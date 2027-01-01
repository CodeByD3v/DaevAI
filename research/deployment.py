"""Bind the trusted coordinator launcher to its enrolled local registry and root."""

from __future__ import annotations

import os
import stat
from pathlib import Path

from research.contracts import REGISTRATION_BYTES, ResearchError
from research.manifest import canonical_json, digest


def _identity(path: Path, *, directory: bool) -> tuple[int, int]:
    try:
        if not path.is_absolute() or ".." in path.parts:
            raise ResearchError("deployment_identity_mismatch")
        for item in (*reversed(path.parents), path):
            info = item.lstat()
            reparse = getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
            expected = stat.S_ISDIR if item != path or directory else stat.S_ISREG
            if reparse or not expected(info.st_mode):
                raise ResearchError("deployment_identity_mismatch")
        if not info.st_ino or (not directory and info.st_nlink != 1):
            raise ResearchError("deployment_identity_mismatch")
        return info.st_dev, info.st_ino
    except OSError:
        raise ResearchError("deployment_identity_mismatch") from None


def deployment_record(registry: Path, root: Path, root_id: str, quota_bytes: int) -> bytes:
    """Capture local file identities for a separately pinned owner enrollment."""
    return canonical_json({
        "schema_version": "daevai.research.deployment.v1",
        "registry_path": os.fspath(registry), "registry_identity": _identity(registry, directory=False),
        "root_path": os.fspath(root), "root_identity": _identity(root, directory=True),
        "root_id": root_id, "quota_bytes": quota_bytes,
    })


def check_deployment(
    enrollment: Path, expected: str, registry: Path, root: Path, root_id: str, quota_bytes: int,
) -> None:
    try:
        _identity(enrollment, directory=False)
        with enrollment.open("rb") as source:
            raw = source.read(REGISTRATION_BYTES + 1)
    except OSError:
        raise ResearchError("deployment_identity_mismatch") from None
    if (len(raw) > REGISTRATION_BYTES or digest(raw) != expected
            or raw != deployment_record(registry, root, root_id, quota_bytes)):
        raise ResearchError("deployment_identity_mismatch")

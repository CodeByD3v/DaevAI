"""Filesystem ownership and cleanup for an attempt's reserved report directory."""

from __future__ import annotations

import os
import re
from pathlib import Path

from research.contracts import ResearchError
from research.datasets import _flush_directory, _promote, _safe_stat

_REPORT_FILE = re.compile(r"^[a-z][a-z0-9_-]{0,63}\.(json|csv|txt|md)$")
_MAX_REPORT_FILES = 128
_REPORT_DIRECTORY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")


def valid_destination(name: str) -> bool:
    return _REPORT_DIRECTORY.fullmatch(name) is not None


def identity(path: Path) -> str:
    try:
        info = _safe_stat(path, directory=True)
        if not info.st_ino:
            raise ResearchError("report_integrity")
        return f"{info.st_dev}:{info.st_ino}"
    except OSError:
        raise ResearchError("report_integrity") from None


def stage_path(root: Path, token: str) -> Path:
    if not re.fullmatch("[a-f0-9]{32}", token):
        raise ResearchError("report_integrity")
    return root / f".research-run-{token}"


def work_path(root: Path, token: str) -> Path:
    return stage_path(root, token).with_name(f".research-work-{token}")


def present(path: Path) -> bool:
    try:
        path.lstat()
        return True
    except FileNotFoundError:
        return False
    except OSError:
        raise ResearchError("report_cleanup_incomplete") from None


def confirm_unbound_empty(path: Path) -> str | None:
    """Reconcile an interrupted mkdir without removing an unowned filesystem object."""
    if not present(path):
        return None
    observed = identity(path)
    try:
        with os.scandir(path) as entries:
            if next(entries, None) is not None:
                raise ResearchError("report_integrity")
        if identity(path) != observed:
            raise ResearchError("report_integrity")
    except OSError:
        raise ResearchError("report_cleanup_incomplete") from None
    return observed


def reclaim_work(root: Path, expected: str | None) -> None:
    if not present(root):
        return
    if expected is None or identity(root) != expected:
        raise ResearchError("report_integrity")

    def clean(directory: Path, depth: int) -> None:
        if depth > 4:
            raise ResearchError("report_integrity")
        with os.scandir(directory) as children:
            for item in children:
                path = directory / item.name
                if item.is_dir(follow_symlinks=False):
                    _safe_stat(path, directory=True)
                    clean(path, depth + 1)
                else:
                    _safe_stat(path)
                    path.unlink()
        directory.rmdir()

    try:
        clean(root, 0)
        _flush_directory(root.parent)
    except OSError:
        raise ResearchError("report_cleanup_incomplete") from None


def reclaim_stage(stage: Path, expected: str | None) -> None:
    """Remove only flat artifacts in the enrolled staging directory."""
    if not present(stage):
        return
    observed = identity(stage)
    if expected is None or observed != expected:
        raise ResearchError("report_integrity")
    try:
        with os.scandir(stage) as stream:
            files: list[Path] = []
            for entry in stream:
                if len(files) >= _MAX_REPORT_FILES or not _REPORT_FILE.fullmatch(entry.name):
                    raise ResearchError("report_integrity")
                artifact = stage / entry.name
                _safe_stat(artifact)
                files.append(artifact)
        # Remove the manifest first. Repeated cleanup can use the directory identity.
        for path in sorted(files, key=lambda entry: (entry.name != "run-manifest.json", entry.name)):
            path.unlink()
        stage.rmdir()
        _flush_directory(stage.parent)
    except OSError:
        raise ResearchError("report_cleanup_incomplete") from None


def retire_output(out: Path, stage: Path, expected: str | None) -> bool:
    """Privatize an exact published inode before any deletion."""
    if (expected is None or not present(out) or present(stage)):
        return False
    try:
        observed = identity(out)
    except ResearchError:
        # A path conflict must never allow removal of another filesystem object.
        return False
    if observed != expected:
        return False
    try:
        _promote(out, stage)
    except OSError:
        raise ResearchError("report_cleanup_incomplete") from None
    return True

from __future__ import annotations

import hashlib
import subprocess
import tarfile
from pathlib import Path

import pytest

from storage.run_log import CodeProvenance, detect_code_provenance, detect_code_version
from tools.build_release import build_release


def test_release_commit_and_checksum_are_verifiable(tmp_path: Path) -> None:
    repo = tmp_path / "checkout"
    repo.mkdir()

    def git(*args: str) -> str:
        return subprocess.run(
            ["git", *args], cwd=repo, check=True, capture_output=True, text=True,
        ).stdout.strip()

    git("init")
    git("config", "core.autocrlf", "true")
    (repo / "main.py").write_bytes(b"# reviewed\n")
    git("add", "main.py")
    git("-c", "user.name=DaevAI Test", "-c", "user.email=test@example.invalid", "commit", "-m", "Release source")
    commit = git("rev-parse", "HEAD")
    assert detect_code_version(full=True, root=repo) == commit
    assert detect_code_provenance(full=True, root=repo) == CodeProvenance("git", commit, False)
    (repo / "main.py").write_bytes(b"# local edits\n")
    (repo / ".env").write_bytes(b"LOCAL_ONLY=1\n")
    assert detect_code_version(full=True, root=repo) == f"{commit}-dirty"
    assert detect_code_provenance(full=True, root=repo) == CodeProvenance("git", commit, True)

    archive, checksum = build_release(tmp_path / "releases", root=repo)
    assert archive.name == f"daevai-{commit}.tar.gz"
    assert checksum.read_text() == f"{hashlib.sha256(archive.read_bytes()).hexdigest()}  {archive.name}\n"
    installed = tmp_path / "installed"
    installed.mkdir()
    with tarfile.open(archive) as release:
        assert set(release.getnames()) == {"main.py", "VERSION"}
        for name in release.getnames():
            member = release.extractfile(name)
            assert member is not None
            with member:
                (installed / name).write_bytes(member.read())
    assert (installed / "main.py").read_bytes() == b"# reviewed\n"
    assert detect_code_version(root=installed) == commit
    assert detect_code_provenance(root=installed) == CodeProvenance("release_stamp", commit)
    with pytest.raises(FileExistsError):
        build_release(tmp_path / "releases", root=repo)


@pytest.mark.parametrize("failure", [FileNotFoundError("git"), subprocess.CalledProcessError(1, "git")])
def test_checkout_with_git_failure_never_uses_stale_stamp(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: Exception,
) -> None:
    def fail(*args: object, **kwargs: object) -> None:
        raise failure

    (tmp_path / ".git").write_text("gitdir: unavailable\n", encoding="ascii")
    (tmp_path / "VERSION").write_text("d3c4b5a\n", encoding="ascii")
    monkeypatch.setattr(subprocess, "run", fail)
    assert detect_code_provenance(root=tmp_path) == CodeProvenance("unknown")


def test_git_status_timeout_leaves_dirty_state_unknown(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / ".git").mkdir()
    (tmp_path / "VERSION").write_text("d3c4b5a\n", encoding="ascii")

    def git(args: list[str], *, timeout: int, **kwargs: object) -> subprocess.CompletedProcess[bytes]:
        assert timeout == 5
        if args[1] == "status":
            raise subprocess.TimeoutExpired(args, timeout)
        return subprocess.CompletedProcess(args, 0, stdout=b"765abcd\n")

    monkeypatch.setattr(subprocess, "run", git)
    assert detect_code_provenance(root=tmp_path) == CodeProvenance("git", "765abcd")
    assert detect_code_version(root=tmp_path) == "765abcd-unknown"


@pytest.mark.parametrize("stamp", [None, b"", b"not-a-revision", b"\xff", b"d3c4b5a\nnext"])
def test_missing_or_invalid_stamp_is_unknown(tmp_path: Path, stamp: bytes | None) -> None:
    if stamp is not None:
        (tmp_path / "VERSION").write_bytes(stamp)
    assert detect_code_provenance(root=tmp_path) == CodeProvenance("unknown")

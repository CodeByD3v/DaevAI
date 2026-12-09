from __future__ import annotations

import hashlib
import subprocess
import tarfile
from pathlib import Path

import pytest

from storage.run_log import detect_code_version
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
    (repo / "main.py").write_bytes(b"# local edits\n")
    (repo / ".env").write_bytes(b"LOCAL_ONLY=1\n")
    assert detect_code_version(full=True, root=repo) == f"{commit}-dirty"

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
    with pytest.raises(FileExistsError):
        build_release(tmp_path / "releases", root=repo)


def test_code_version_falls_back_with_git_unavailable(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def unavailable(*args: object, **kwargs: object) -> None:
        raise FileNotFoundError("git")

    (tmp_path / ".git").mkdir()
    monkeypatch.setattr(subprocess, "run", unavailable)
    version = tmp_path / "VERSION"
    version.write_text("d3c4b5a\n", encoding="ascii")
    assert detect_code_version(root=tmp_path) == "d3c4b5a"
    version.write_bytes(b"\xff")
    assert detect_code_version(root=tmp_path) == "unknown"

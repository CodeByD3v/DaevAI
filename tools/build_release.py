"""Build and checksum a local collector release from a committed Git revision."""

from __future__ import annotations

import argparse
import hashlib
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def build_release(output: Path, revision: str = "HEAD", *, root: Path = ROOT) -> tuple[Path, Path]:
    commit = subprocess.run(
        ["git", "rev-parse", "--verify", "--end-of-options", f"{revision}^{{commit}}"],
        cwd=root, check=True, capture_output=True, text=True,
    ).stdout.strip()
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    archive = output / f"daevai-{commit}.tar.gz"
    checksum = archive.with_name(f"{archive.name}.sha256")
    if archive.exists() or checksum.exists():
        raise FileExistsError(f"Release files already exist for {commit} in {output}")

    with tempfile.TemporaryDirectory(dir=output) as staging:
        version = Path(staging) / "VERSION"
        version.write_bytes(f"{commit}\n".encode("ascii"))
        staged_archive = Path(staging) / archive.name
        subprocess.run(
            ["git", "-c", "core.autocrlf=false", "-c", "core.eol=lf", "archive",
             "--format=tar.gz", f"--output={staged_archive}",
             f"--add-file={version}", commit],
            cwd=root, check=True,
        )
        with staged_archive.open("rb") as data:
            digest = hashlib.file_digest(data, "sha256").hexdigest()
        staged_checksum = Path(staging) / checksum.name
        staged_checksum.write_bytes(f"{digest}  {archive.name}\n".encode("ascii"))
        staged_archive.rename(archive)
        staged_checksum.rename(checksum)
    return archive, checksum


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--revision", default="HEAD", help="Commit, tag or branch to package (default: HEAD).")
    parser.add_argument("--out", type=Path, default=ROOT / "reports/releases", help="Local artifact directory.")
    args = parser.parse_args()
    for path in build_release(args.out, args.revision):
        print(path)


if __name__ == "__main__":
    main()

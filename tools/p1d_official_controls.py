"""Operate an exactly pinned, already enrolled W10 control programme."""

from __future__ import annotations

import argparse
import json
import stat
import sys
from dataclasses import asdict
from pathlib import Path

from pydantic import TypeAdapter, ValidationError

from research.contracts import Hash, Identifier, ResearchError
from research.controls import run_controls
from research.limits import OFFICIAL_REGISTRY_BYTES
from research.registry import Registry


def existing_registry(path: Path) -> Registry:
    """Bind the portable launcher to an existing ledger and its directory."""
    try:
        if not path.is_absolute() or path.resolve(strict=True) != path:
            raise ResearchError("control_registry_binding")
        identity = path.lstat()
        parent = path.parent.stat()
    except OSError:
        raise ResearchError("control_registry_binding") from None

    def regular_file(file: Path, *, required: bool = True) -> tuple[int, int] | None:
        try:
            entry = file.lstat()
        except FileNotFoundError:
            if not required:
                return None
            raise
        if (not stat.S_ISREG(entry.st_mode) or entry.st_nlink != 1
                or getattr(entry, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise ResearchError("control_registry_binding")
        return entry.st_dev, entry.st_ino

    def check_binding() -> None:
        try:
            directory = path.parent.stat()
            if (path.resolve(strict=True) != path or regular_file(path) != (identity.st_dev, identity.st_ino)
                    or (directory.st_dev, directory.st_ino) != (parent.st_dev, parent.st_ino)):
                raise ResearchError("control_registry_binding")
            for suffix in ("-journal", "-wal", "-shm", ".control-lock"):
                regular_file(path.with_name(path.name + suffix), required=False)
        except OSError:
            raise ResearchError("control_registry_binding") from None

    return Registry(path, max_bytes=OFFICIAL_REGISTRY_BYTES, check_binding=check_binding)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("preflight", "run", "status", "recover", "adjudicate"))
    parser.add_argument("--registry", type=Path, required=True)
    parser.add_argument("--programme", required=True)
    parser.add_argument("--programme-sha256", required=True)
    args = parser.parse_args(argv)
    try:
        key = TypeAdapter(Identifier).validate_python(args.programme)
        pin = TypeAdapter(Hash).validate_python(args.programme_sha256)
        registry = existing_registry(args.registry)
        plan = registry.enrolled_control_programme(key, pin)
        result: dict[str, object]
        if args.action == "preflight":
            registry.preflight_controls(plan)
            result = {"state": "PREFLIGHT_PASSED", "programme_sha256": pin}
        elif args.action == "run":
            run_controls(plan, registry)
            result = registry.control_progress(key)
        elif args.action == "recover":
            with registry.control_worker():
                registry.interrupt_controls(key)
                result = registry.control_progress(key)
        elif args.action == "adjudicate":
            from research.control_generator import runtime_identity

            screens = registry.verified_control_screens(key, pin, runtime_identity())
            if screens is None:
                raise ResearchError("control_screens_unavailable")
            result = {"programme_sha256": pin, "screens": {name: asdict(screen) for name, screen in screens}}
        else:
            result = registry.control_progress(key)
    except ValidationError:
        print('{"reason":"control_programme_pin_invalid","state":"REJECTED"}', file=sys.stderr)
        return 1
    except ResearchError as error:
        print(json.dumps({"reason": error.reason, "state": "REJECTED"}, sort_keys=True), file=sys.stderr)
        return 1
    print(json.dumps(result, allow_nan=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

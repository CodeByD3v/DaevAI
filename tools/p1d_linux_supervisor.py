"""Render isolated W10 services and verify the synthetic preflight boundary."""

from __future__ import annotations

import argparse
import errno
import json
import mmap
import os
import re
import sys
from hashlib import file_digest
from pathlib import Path, PurePosixPath

_WORKING_SET = 128 << 20
_DEADLINE_SECONDS = 14_400
_SAFE_PATH = re.compile(r"^/[A-Za-z0-9_./-]+$")
_PROGRAMME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")
_SHA256 = re.compile(r"[0-9a-f]{64}")
_SYSTEMD_UNIT = "daevai-w10-synthetic-preflight.service"


def service_unit(checkout: str, python: str, volume: str) -> str:
    return _service_unit(checkout, python, volume, programme=None)


def official_service_unit(
    checkout: str, python: str, volume: str, programme: str, pin: str, deployment_sha256: str,
) -> str:
    if (not _PROGRAMME.fullmatch(programme) or programme.startswith("pilot-")
            or not _SHA256.fullmatch(pin) or not _SHA256.fullmatch(deployment_sha256)):
        raise ValueError("use an exact official programme identifier and SHA-256")
    return _service_unit(checkout, python, volume, programme=(programme, pin, deployment_sha256))


def _service_unit(
    checkout: str, python: str, volume: str, *, programme: tuple[str, str, str] | None,
) -> str:
    paths = (checkout, python, volume)
    if any(not _SAFE_PATH.fullmatch(value) or str(PurePosixPath(value)) != value
           or PurePosixPath(value).anchor != "/" or ".." in PurePosixPath(value).parts or value == "/"
           for value in paths):
        raise ValueError("use canonical absolute guest paths without spaces, specifiers, or parent traversal")
    if any(value == hidden or value.startswith(hidden + "/")
           for value in paths for hidden in ("/home", "/root", "/run/user")):
        raise ValueError("choose paths outside home directories for the protected service")
    if programme is None:
        description = "synthetic resource preflight"
        entrypoint = "tools.p1d_linux_supervisor check"
        writable = volume
    else:
        description = "pinned official controls"
        key, pin, deployment_sha256 = programme
        entrypoint = (f"tools.p1d_official_controls run --registry {volume}/ledger/official.sqlite "
                      f"--programme {key} --programme-sha256 {pin} "
                      f"--deployment /etc/daevai/w10-deployment.json --deployment-sha256 {deployment_sha256}")
        writable = f"{volume}/ledger {volume}/scratch"
        checkout_root = PurePosixPath(checkout)
        write_root = PurePosixPath(volume)
        if (checkout_root.is_relative_to(write_root) or write_root.is_relative_to(checkout_root)
                or PurePosixPath(python).is_relative_to(write_root)):
            raise ValueError("keep the official executable and checkout outside the writable volume")
    return f"""[Unit]
Description=DaevAI W10 {description}
RequiresMountsFor={volume}

[Service]
Type=exec
User=w10-worker
Group=w10-worker
WorkingDirectory={checkout}
ExecStart={python} -B -m {entrypoint}
Environment=OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1
Environment=TMPDIR={volume}/scratch SQLITE_TMPDIR={volume}/scratch
LimitCORE=0
LimitAS={_WORKING_SET}
TasksMax=1
RuntimeMaxSec={_DEADLINE_SECONDS}s
KillMode=control-group
KillSignal=SIGKILL
NoNewPrivileges=yes
CapabilityBoundingSet=
ProtectSystem=strict
ProtectHome=yes
ProtectControlGroups=yes
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectKernelLogs=yes
PrivateDevices=yes
PrivateNetwork=yes
RestrictNamespaces=yes
ReadWritePaths={writable}
UMask=0077
Restart=no
"""


def parse_context(status: str, cgroup: str) -> tuple[int, int, int, str]:
    fields = dict(line.split(":", 1) for line in status.splitlines() if ":" in line)
    threads = int(fields["Threads"])
    vm_size_kib, unit = fields["VmSize"].split()
    if unit != "kB" or fields["NoNewPrivs"].strip() != "1" or int(fields["CapEff"], 16):
        raise ValueError("worker isolation is incomplete")
    groups = [line[3:] for line in cgroup.splitlines() if line.startswith("0::")]
    if len(groups) != 1:
        raise ValueError("exact unified cgroup required")
    path = groups[0]
    if not _SAFE_PATH.fullmatch(path) or ".." in PurePosixPath(path).parts:
        raise ValueError("invalid cgroup path")
    if path != f"/system.slice/{_SYSTEMD_UNIT}":
        raise ValueError("run inside the enrolled synthetic preflight service")
    return threads, int(vm_size_kib) << 10, int(fields["Pid"]), path


def check() -> dict[str, object]:
    if sys.platform != "linux":
        raise ValueError("Linux kernel supervisor required")
    import pwd
    import resource

    if os.getuid() == 0 or os.geteuid() != os.getuid() or os.getuid() != pwd.getpwnam("w10-worker").pw_uid:
        raise ValueError("use the enrolled unprivileged worker identity")
    threads, address_space, pid, cgroup = parse_context(
        Path("/proc/self/status").read_text(), Path("/proc/self/cgroup").read_text(),
    )
    limit = resource.getrlimit(resource.RLIMIT_AS)
    if limit != (_WORKING_SET, _WORKING_SET) or not 0 < address_space <= _WORKING_SET:
        raise ValueError("exact address-space cap required")
    group = Path("/sys/fs/cgroup") / cgroup.lstrip("/")
    if (threads, (group / "pids.max").read_text().strip(), (group / "cgroup.procs").read_text().split()) != (
        1, "1", [str(pid)],
    ):
        raise ValueError("provision one task in the preflight cgroup")
    try:
        with mmap.mmap(-1, _WORKING_SET, flags=mmap.MAP_PRIVATE | mmap.MAP_ANONYMOUS):
            raise ValueError("oversize mapping was allowed")
    except OSError as error:
        if error.errno != errno.ENOMEM:
            raise ValueError("unexpected allocation failure") from None
    # Running imports under the limit is a cold feasibility test, not qualification.
    from research.runner import runtime_identity

    with Path(sys.executable).open("rb") as executable, Path(__file__).open("rb") as supervisor:
        return {"address_space_cap_bytes": _WORKING_SET, "tasks": 1, "oversize_mapping": "ENOMEM",
                "runtime_sha256": runtime_identity(), "executable_sha256": file_digest(executable, "sha256").hexdigest(),
                "supervisor_sha256": file_digest(supervisor, "sha256").hexdigest(),
                "official_admission": False, "official_seeds": 0}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    template = actions.add_parser("render")
    template.add_argument("--checkout", required=True)
    template.add_argument("--python", required=True)
    template.add_argument("--volume", required=True)
    official = actions.add_parser("render-official")
    official.add_argument("--checkout", required=True)
    official.add_argument("--python", required=True)
    official.add_argument("--volume", required=True)
    official.add_argument("--programme", required=True)
    official.add_argument("--programme-sha256", required=True)
    official.add_argument("--deployment-sha256", required=True)
    actions.add_parser("check")
    args = parser.parse_args(argv)
    try:
        if args.action == "render":
            print(service_unit(args.checkout, args.python, args.volume), end="")
        elif args.action == "render-official":
            print(official_service_unit(args.checkout, args.python, args.volume,
                                        args.programme, args.programme_sha256, args.deployment_sha256), end="")
        else:
            print(json.dumps(check(), sort_keys=True))
    except (OSError, ImportError, MemoryError, ValueError, KeyError) as error:
        print(f"{args.action} denied ({type(error).__name__}): {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

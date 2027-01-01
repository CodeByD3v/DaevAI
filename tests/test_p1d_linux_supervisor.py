"""Portable validation of the isolated Linux resource preflight contract."""

import pytest

from tools.p1d_linux_supervisor import (
    main,
    official_service_unit,
    parse_context,
    service_unit,
)


def test_template_uses_kernel_resource_controls_without_official_entrypoint() -> None:
    unit = service_unit("/opt/daevai", "/opt/daevai/.venv/bin/python", "/mnt/w10")
    assert "LimitAS=134217728" in unit and "TasksMax=1" in unit
    assert "RuntimeMaxSec=14400s" in unit and "KillMode=control-group" in unit
    assert "NoNewPrivileges=yes" in unit and "CapabilityBoundingSet=" in unit
    assert "PrivateNetwork=yes" in unit and "Environment=TMPDIR=/mnt/w10/scratch" in unit
    with pytest.raises(ValueError, match="canonical absolute guest paths"):
        service_unit("/opt/%h", "/usr/bin/python3", "/mnt/w10")


@pytest.mark.parametrize("path", ("//", "///", "/./", "/mnt//w10", "/home", "/root", "/run/user"))
def test_writable_volume_rejects_root_aliases_and_hidden_paths(path: str) -> None:
    with pytest.raises(ValueError):
        service_unit("/opt/daevai", "/opt/daevai/.venv/bin/python", path)


@pytest.mark.parametrize("suffix", (
    "0::/user.slice", "0::/system.slice/../daevai-w10-synthetic-preflight.service",
    "0::/unrelated.scope/daevai-w10-synthetic-preflight.service",
))
def test_unenrolled_or_parent_cgroup_cannot_pass(suffix: str) -> None:
    status = "Threads:\t1\nVmSize:\t120000 kB\nPid:\t41\nNoNewPrivs:\t1\nCapEff:\t0000000000000000"
    with pytest.raises(ValueError):
        parse_context(status, suffix)
    assert parse_context(status, "0::/system.slice/daevai-w10-synthetic-preflight.service") == (
        1, 120000 << 10, 41, "/system.slice/daevai-w10-synthetic-preflight.service",
    )


def test_cli_reports_unsupported_host(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr("tools.p1d_linux_supervisor.sys.platform", "win32")
    assert main(["check"]) == 1
    assert "Linux kernel supervisor required" in capsys.readouterr().err


def test_official_template_binds_command_and_writable_paths() -> None:
    pin = "a" * 64
    service = official_service_unit("/opt/daevai", "/opt/daevai/.venv/bin/python", "/mnt/w10", "w10-review", pin, "c" * 64)
    assert "RequiresMountsFor=/mnt/w10\n" in service
    assert f"--registry /mnt/w10/ledger/official.sqlite --programme w10-review --programme-sha256 {pin} " in service
    assert f"--deployment /etc/daevai/w10-deployment.json --deployment-sha256 {'c' * 64}\n" in service
    assert "ReadWritePaths=/mnt/w10/ledger /mnt/w10/scratch\n" in service
    assert "LimitAS=134217728\n" in service and "TasksMax=1\n" in service and "Restart=no\n" in service
    assert "KillSignal=SIGKILL\n" in service and "RuntimeMaxSec=14400s\n" in service
    with pytest.raises(ValueError, match="outside the writable volume"):
        official_service_unit("/mnt/w10/checkout", "/usr/bin/python3", "/mnt/w10", "w10-review", pin, "c" * 64)


@pytest.mark.parametrize(("programme", "pin"), (("pilot-engineering", "a" * 64), ("wrong %i", "b" * 64),
                                                 ("w10-review", "A" * 64), ("w10-review", "b" * 63)))
def test_official_template_rejects_altered_arguments(programme: str, pin: str) -> None:
    with pytest.raises(ValueError, match="exact official programme"):
        official_service_unit("/opt/daevai", "/opt/daevai/.venv/bin/python", "/mnt/w10", programme, pin, "c" * 64)

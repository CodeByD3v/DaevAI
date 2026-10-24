"""monitor_run.choose_process: pick the real interpreter on Windows venvs.

Regression: on Windows ``.venv\\Scripts\\python.exe main.py`` starts a
launcher process plus the real interpreter as its child; both have
main.py in their command line, so the monitor saw 2 matches, gave up,
and wrote empty memory_mb / cpu_percent columns for the whole run.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

pytest.importorskip("psutil")

_TOOL = Path(__file__).resolve().parents[1] / "tools" / "monitor_run.py"
spec = importlib.util.spec_from_file_location("monitor_run", _TOOL)
mon = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
sys.modules["monitor_run"] = mon
spec.loader.exec_module(mon)  # type: ignore[union-attr]


class Fake:
    def __init__(self, pid: int, ppid: int, *, broken: bool = False) -> None:
        self.pid, self._ppid, self._broken = pid, ppid, broken

    def ppid(self) -> int:
        if self._broken:
            raise RuntimeError("gone")
        return self._ppid


def test_single_match_is_returned() -> None:
    p = Fake(10, 1)
    assert mon.choose_process([p]) is p


def test_launcher_and_child_picks_the_child() -> None:
    launcher, child = Fake(100, 1), Fake(200, 100)
    assert mon.choose_process([launcher, child]) is child
    assert mon.choose_process([child, launcher]) is child


def test_two_unrelated_matches_stay_ambiguous() -> None:
    assert mon.choose_process([Fake(1, 50), Fake(2, 60)]) is None


def test_no_matches() -> None:
    assert mon.choose_process([]) is None


def test_vanished_process_is_not_picked_and_does_not_crash() -> None:
    assert mon.choose_process([Fake(1, 50), Fake(2, 1, broken=True)]) is None
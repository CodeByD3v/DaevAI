"""Worker-supervisor tests use only synthetic benchmark entry points."""

import sys
from pathlib import Path
from time import sleep

import pytest

from research.limits import REPLAY_RSS, WorkerStorage, measure_module


def test_supervisor_distinguishes_deadline_and_memory_failures(tmp_path: Path) -> None:
    cases = (("timeout", .01, REPLAY_RSS), ("rss_limit", 15, 1))
    for reason, seconds, rss in cases:
        result = measure_module("tools.benchmark_p1d", ("--worker", "overflow"), seconds=seconds, rss=rss,
                                directory=Path.cwd(), stdout=tmp_path / f"{reason}.out",
                                stderr=tmp_path / f"{reason}.err")
        assert result.state == reason
        assert result.exit_code != 0


def test_supervisor_counts_python_worker_memory(tmp_path: Path) -> None:
    result = measure_module("tools.benchmark_p1d", ("--worker", "overflow"), seconds=15, rss=REPLAY_RSS,
                            directory=Path.cwd(), stdout=tmp_path / "out", stderr=tmp_path / "err")
    assert result.state == "completed"
    # The Windows virtual environment launcher alone uses much less than this.
    assert result.peak_rss_bytes > 16 << 20


def test_supervisor_checks_output_cap_even_on_rapid_final_exit(tmp_path: Path) -> None:
    result = measure_module("tools.benchmark_p1d", ("--worker", "overflow"), seconds=15, rss=REPLAY_RSS,
                            directory=Path.cwd(), stdout=tmp_path / "out", stderr=tmp_path / "err", output_limit=1)
    assert result.state == "artifact_limit"
    assert result.output_bytes > 1


@pytest.mark.parametrize(("surface", "reason"), (
    ("ledger.sqlite", "registry_storage_limit"),
    ("ledger.sqlite-journal", "journal_storage_limit"),
    ("scratch/pending", "scratch_storage_limit"),
))
def test_supervisor_stops_synthetic_storage_overflow(tmp_path: Path, surface: str, reason: str) -> None:
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    storage = WorkerStorage(tmp_path / "ledger.sqlite", scratch, 32, 32, 32)
    result = measure_module("tests.test_p1d_limits", (str(tmp_path / surface),), seconds=10, rss=REPLAY_RSS,
                            directory=Path.cwd(), stdout=tmp_path / "out", stderr=tmp_path / "err",
                            storage=storage)
    assert result.state == reason and result.exit_code != 0
    assert max(result.peak_scratch_bytes, result.peak_registry_bytes, result.peak_journal_bytes) == 512


if __name__ == "__main__":
    Path(sys.argv[1]).write_bytes(b"x" * 512)
    sleep(5)

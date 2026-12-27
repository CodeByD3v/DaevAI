"""Worker-supervisor tests use only synthetic benchmark entry points."""

from pathlib import Path

from research.limits import REPLAY_RSS, measure_module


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

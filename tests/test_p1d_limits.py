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

"""tools/audit_gaps.py: grouping, outage matching, classification and the repair command
(pure logic; the SQL itself is exercised against a real Postgres by hand)."""

from __future__ import annotations

from tools.audit_gaps import (
    BAR_MS,
    Hole,
    Incident,
    classify,
    find_outages,
    fmt_ms,
    group_incidents,
    overlaps_outage,
    repair_command,
)

M = BAR_MS["1m"]
T0 = 1_762_000_000_000 // M * M  # a minute boundary


def test_holes_with_the_same_window_become_one_incident() -> None:
    holes = [
        Hole("B", T0, T0, 1), Hole("A", T0, T0, 1),
        Hole("A", T0 + 10 * M, T0 + 12 * M, 3),
    ]
    incidents = group_incidents(holes)
    assert [(i.first_ms, len(i.symbols), i.bars_each) for i in incidents] == [(T0, 2, 1), (T0 + 10 * M, 1, 3)]
    assert incidents[0].symbols == ("A", "B")  # sorted
    assert incidents[0].total_missing == 2 and incidents[1].total_missing == 3


def test_outages_are_the_stretches_between_runs() -> None:
    runs = [(100, 500), (900, 1500), (1500, 2000)]
    assert find_outages(runs) == [(500, 900)]   # back-to-back runs (1500 -> 1500) are not an outage
    assert find_outages([(100, 500)]) == []
    assert find_outages([]) == []


def test_incident_matching_an_outage_allows_heartbeat_slack() -> None:
    outage = [(T0 + 10 * M, T0 + 20 * M)]
    inside = Incident(T0 + 12 * M, T0 + 13 * M, ("A",), 2)
    just_after = Incident(T0 + 20 * M + 60_000, T0 + 20 * M + 60_000, ("A",), 1)  # within the 2 min slack
    far_before = Incident(T0, T0, ("A",), 1)
    assert overlaps_outage(inside, M, outage)
    assert overlaps_outage(just_after, M, outage)
    assert not overlaps_outage(far_before, M, outage)


def test_classification_kinds_and_where() -> None:
    wide = Incident(T0, T0, tuple(f"S{i}" for i in range(60)), 1)
    partial = Incident(T0, T0, tuple(f"S{i}" for i in range(10)), 1)
    isolated = Incident(T0, T0, ("A", "B"), 1)
    assert classify(wide, 100, M, []).startswith("market-wide; the collector was running")
    assert classify(partial, 100, M, []).startswith("partial;")
    assert classify(isolated, 100, M, []).startswith("isolated to a few symbols")
    assert "recorded outage" in classify(wide, 100, M, [(T0 - M, T0 + M)])


def test_repair_command_starts_at_the_earliest_day_and_names_few_symbols() -> None:
    inc = [Incident(T0, T0, ("B", "A"), 1), Incident(T0 + 3 * 86_400_000, T0 + 3 * 86_400_000, ("C",), 1)]
    cmd = repair_command("5m", inc)
    assert cmd is not None
    assert "--symbols A,B,C" in cmd and "--timeframe 5m" in cmd
    assert f"--start {fmt_ms(T0)[:10]}" in cmd
    assert "--overwrite" not in cmd
    many = [Incident(T0, T0, tuple(f"S{i:02d}" for i in range(30)), 1)]
    assert "--symbols all" in (repair_command("1m", many) or "")
    assert repair_command("1m", []) is None


def test_fmt_ms_is_utc_minutes() -> None:
    assert fmt_ms(0) == "1970-01-01 00:00"
"""Coverage oracle uses exact, independently declared UTC slots."""

from research.contracts import BAR_MS, ReadWindow, Span
from research.coverage import CoverageBuilder
from research.datasets import SourceRow

W = BAR_MS


def test_old_gap_and_partial_repair_leave_unknown_quality() -> None:
    sweep = ReadWindow(family="trade", event=Span(start=0, end=4 * W), evidence=Span(start=0, end=100 * W))
    listing = ReadWindow(family="lifetime", event=Span(start=0, end=W), evidence=sweep.evidence)
    proof = SourceRow("lifetime", "AAA", 0, "listing", "life", 0, 0, 0, "fixture",
                      (0, 4 * W, "gen", "fixture", None, None))

    def row(index: int, quality: str = "COMPLETE") -> SourceRow:
        close = (index + 1) * W
        return SourceRow("trade", "AAA", index * W, "candle", str(index), close, close, close,
                         "fixture", (100, 103, 99, 101, 2, 200, None, None, 1, quality, 1, 1,
                                     "fixture", False, None, None))

    original = CoverageBuilder(("AAA",))
    repaired = CoverageBuilder(("AAA",))
    for builder in (original, repaired):
        builder.scan(listing, (proof,))
    original.scan(sweep, (row(0), row(2, "UNKNOWN"), row(3)))
    before = original.report()
    repaired.scan(sweep, (row(0), row(1), row(2, "UNKNOWN"), row(3)))
    assert original.reports[0]["totals"] == {"verified_complete": 2, "missing": 1, "unknown_quality": 1}
    assert repaired.reports[0]["totals"] == {"verified_complete": 3, "unknown_quality": 1}
    assert original.report() == before
    without_proof = CoverageBuilder(("AAA",))
    without_proof.scan(sweep, (row(0),))
    assert without_proof.reports[0]["expected"] is None
    assert without_proof.reports[0]["totals"] == {"unknown_boundary": 4}


def test_proved_funding_schedule_changes_and_split_generation_attestations() -> None:
    scope = Span(start=0, end=6 * W)
    evidence = Span(start=0, end=9 * W)

    def life(kind: str, key: str, start: int | None, end: int | None, generation: str) -> SourceRow:
        return SourceRow("lifetime", "AAA", 0, kind, key, 0, 0, 0, "fixture",
                         (start, end, generation, "fixture", None, None))

    def funding(slot: int, kind: str, key: str, *, through: int | None = None,
                rate: float | None = None, price: str | None = None) -> SourceRow:
        due = slot * W
        return SourceRow("funding", "AAA", due, kind, key, due, due, due, "fixture",
                         (rate, None, price, "regular_settlement", through, due, None, None))

    audit = CoverageBuilder(("AAA", "BBB"))
    audit.scan(ReadWindow(family="lifetime", event=scope, evidence=evidence), (
        life("listing", "first-listed", 0, None, "first"),
        life("delivery", "first-delivery", None, 2 * W, "first"),
        life("generation", "second-listed", 3 * W, 6 * W, "second"),
    ))
    assert audit.candle_lifetime("AAA") == ((0, 2 * W), (3 * W, 6 * W))
    assert audit.candle_lifetime("BBB") is None
    audit.scan(ReadWindow(family="funding", event=scope, evidence=evidence), (
        funding(1, "schedule", "schedule-a", through=3 * W),
        funding(1, "regular", "rate-a", rate=.001, price="estimated"),
        funding(3, "schedule", "schedule-b", through=4 * W),
        funding(4, "schedule", "schedule-c", through=5 * W),
        funding(4, "conflict", "conflict-c"),
    ))
    first, second = audit.funding_windows
    assert first["expected"] is None
    assert first["unknown_schedule_intervals"] == [(0, W), (5 * W, 6 * W)]
    assert first["totals"] == {
        "proved_due": 3, "exact_rate": 1, "missing_exact_rate": 1, "conflict": 1, "estimated_price": 1,
    }
    assert second["unknown_schedule_intervals"] == [(0, 6 * W)]

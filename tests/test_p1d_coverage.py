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

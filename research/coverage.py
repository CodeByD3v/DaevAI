"""Bounded historical coverage computed from the retained extraction view."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING

from research.contracts import BAR_MS, Family, ReadWindow, ResearchError
from research.manifest import canonical_json, digest
from research.revisions import RevisionChain

if TYPE_CHECKING:
    from research.datasets import SourceRow

MAX_INTERVALS = 250_000


@dataclass(slots=True)
class _Interval:
    start_ms: int
    end_ms: int
    state: str
    count: int
    proof: str


class _CandleCoverage:
    def __init__(self, window: ReadWindow, life: tuple[int, int] | None) -> None:
        self.window = window
        self.life = life
        self.next_ms = window.event.start
        self.intervals: list[_Interval] = []

    def append(self, start: int, end: int, state: str, proof: str = "") -> None:
        if start >= end:
            return
        count = (end - start) // BAR_MS
        if self.intervals and self.intervals[-1].state == state and self.intervals[-1].end_ms == start:
            item = self.intervals[-1]
            item.end_ms = end
            item.count += count
            if proof:
                item.proof = digest(canonical_json((item.proof, proof)))
        else:
            self.intervals.append(_Interval(start, end, state, count, proof))

    def gap(self, stop: int) -> None:
        if self.life is None:
            self.append(self.next_ms, stop, "unknown_boundary")
        else:
            first, last = self.life
            self.append(self.next_ms, min(stop, first), "out_of_lifetime")
            self.append(max(self.next_ms, first), min(stop, last), "missing")
            self.append(max(self.next_ms, last), stop, "out_of_lifetime")
        self.next_ms = stop

    def add(self, opened: int, selected: SourceRow | None, proof_ids: tuple[str, ...], *, conflict: bool) -> None:
        if opened != self.next_ms:
            self.gap(opened)
        if self.life is None:
            state = "unknown_boundary"
        elif not self.life[0] <= opened < self.life[1]:
            state = "out_of_lifetime"
        else:
            state = "conflict" if conflict else self._state(selected)
        proof = digest(canonical_json(proof_ids))
        self.append(opened, opened + BAR_MS, state, proof)
        self.next_ms = opened + BAR_MS

    def _state(self, selected: SourceRow | None) -> str:
        if selected is None:
            return "unknown_quality"
        try:
            opened, high, low, close = (float(str(value)) for value in selected.payload[:4])
        except (ValueError, OverflowError):
            return "incomplete"
        if not (0 < low <= min(opened, close) <= max(opened, close) <= high < float("inf")):
            return "incomplete"
        if self.window.family == "mark":
            return "verified_complete" if selected.payload[4] == "native" else "unknown_quality"
        quality = selected.payload[9]
        if quality == "COMPLETE" and selected.payload[12] not in ("unknown", "UNKNOWN", None):
            return "verified_complete"
        return "incomplete" if quality == "INCOMPLETE" else "unknown_quality"

    def finish(self) -> dict[str, object]:
        self.gap(self.window.event.end)
        totals = Counter[str]()
        for item in self.intervals:
            totals[item.state] += item.count
        expected = None if self.life is None else sum(totals.values()) - totals["out_of_lifetime"]
        return {"expected": expected, "totals": dict(totals), "intervals": [asdict(item) for item in self.intervals]}


class CoverageBuilder:
    """Consume source rows in canonical window order without retaining history."""

    def __init__(self, markets: tuple[str, ...]) -> None:
        self.markets = markets
        self.lifetimes: dict[str, tuple[int, int] | None] = {}
        self.reports: list[dict[str, object]] = []
        self.seen: Counter[Family] = Counter()
        self.funding: Counter[str] = Counter()
        self.interval_count = 0

    def add_lifetime(self, row: SourceRow) -> None:
        first, last = row.payload[:2]
        life = None
        if (type(first) is int and type(last) is int and 0 <= first < last and row.available_ms is not None):
            life = ((first + BAR_MS - 1) // BAR_MS * BAR_MS, last // BAR_MS * BAR_MS)
        if row.symbol in self.lifetimes and self.lifetimes[row.symbol] != life:
            self.lifetimes[row.symbol] = None
        else:
            self.lifetimes[row.symbol] = life

    def scan(self, window: ReadWindow, rows: Iterable[SourceRow]) -> None:
        view = self.window(window)
        for row in rows:
            view.consume(row)
        view.finish()

    def window(self, window: ReadWindow, segments: tuple[ReadWindow, ...] = ()) -> WindowCoverage:
        return WindowCoverage(self, window, segments)

    def report(self) -> dict[str, object]:
        return {"schema_version": "daevai.research.coverage.v1", "candle_coverage": self.reports,
                "records": dict(self.seen), "funding_evidence": dict(self.funding)}


class WindowCoverage:
    """Track a single canonical read window in the same pass that writes it."""

    def __init__(self, audit: CoverageBuilder, window: ReadWindow, segments: tuple[ReadWindow, ...]) -> None:
        self.audit, self.window = audit, window
        self.segments = segments
        self.trackers = ({key: _CandleCoverage(window, audit.lifetimes.get(key)) for key in audit.markets}
                         if window.family in ("trade", "mark") else {})
        self.key: tuple[int, str] | None = None
        self.first: SourceRow | None = None
        self.versions: RevisionChain | None = None

    def consume(self, row: SourceRow) -> None:
        self.audit.seen[row.family] += 1
        if self.trackers:
            key = row.event_ms, row.symbol
            if key != self.key:
                self._flush()
                self.key = key
            if self.first is None:
                self.first = row
            elif self.versions is not None:
                self.versions.add(row)
            else:
                self.versions = RevisionChain()
                self.versions.add(self.first)
                self.versions.add(row)
        elif row.family == "lifetime":
            self.audit.add_lifetime(row)
        elif row.family == "funding":
            self.audit.funding[row.kind] += 1
            if row.kind == "regular":
                price = row.payload[2]
                category = price if price in ("estimated", "reported") else "unavailable"
                self.audit.funding[f"{category}_price"] += 1

    def _count_intervals(self, before: int, after: int) -> None:
        self.audit.interval_count += after - before
        if self.audit.interval_count > MAX_INTERVALS:
            raise ResearchError("coverage_interval_limit")

    def _flush(self) -> None:
        if self.key is None or self.first is None:
            return
        opened, market = self.key
        tracker = self.trackers[market]
        before = len(tracker.intervals)
        conflict = False
        proof_ids: tuple[str, ...]
        if self.versions is None:
            selected = self.first if self.first.available_ms is not None else None
            conflict = selected is not None and selected.payload[-2] is not None
            proof_ids = (self.first.record_id,)
        else:
            proof_ids = tuple(sorted(self.versions.identities))
            try:
                selected = self.versions.select()
            except ResearchError:
                selected, conflict = None, True
        tracker.add(opened, selected, proof_ids, conflict=conflict)
        self._count_intervals(before, len(tracker.intervals))
        self.first = self.versions = None
        self.key = None

    def finish(self) -> None:
        self._flush()
        if not self.trackers:
            return
        scope = self.window.model_dump(mode="json")
        footprint: dict[str, object] = {"window": scope}
        if self.segments:
            scope.pop("evidence")
            footprint["authorization_windows"] = [item.model_dump(mode="json") for item in self.segments]
        for market, tracker in self.trackers.items():
            before = len(tracker.intervals)
            self.audit.reports.append({"market": market, **footprint, **tracker.finish()})
            self._count_intervals(before, len(tracker.intervals))

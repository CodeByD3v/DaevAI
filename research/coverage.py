"""Bounded historical coverage computed from the retained extraction view."""

from __future__ import annotations

from bisect import bisect_right
from collections import Counter
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from functools import lru_cache
from itertools import pairwise
from typing import TYPE_CHECKING, cast

from research.contracts import BAR_MS, Family, ReadWindow, ResearchError
from research.manifest import canonical_json, digest
from research.revisions import RevisionChain

if TYPE_CHECKING:
    from research.datasets import SourceRow

MAX_INTERVALS = 250_000
LEGACY_COVERAGE_SCHEMA = "daevai.research.coverage.v2"
COVERAGE_SCHEMA = "daevai.research.coverage.v3"
_DIAGNOSTIC_EXAMPLES = 20


@dataclass(slots=True)
class _Interval:
    start_ms: int
    end_ms: int
    state: str
    count: int
    proof: str


@lru_cache(maxsize=4096)
def _single_proof(record_id: str) -> str:
    return digest(canonical_json((record_id,)))


def has_valid_trade_volume(payload: tuple[object, ...]) -> bool:
    """Required total volumes must be finite and nonnegative."""
    try:
        base, quote = (float(cast(str | int | float, value)) for value in payload[4:6])
    except (TypeError, ValueError, OverflowError):
        return False
    return 0 <= base < float("inf") and 0 <= quote < float("inf")


class _CandleCoverage:
    def __init__(self, window: ReadWindow, life: tuple[tuple[int, int], ...] | None) -> None:
        self.window = window
        self.life = life
        self.starts = () if life is None else tuple(start for start, _ in life)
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
                # Both operands are ASCII digests or the empty string. This is their exact canonical JSON.
                item.proof = digest(f'["{item.proof}","{proof}"]'.encode("ascii"))
        else:
            self.intervals.append(_Interval(start, end, state, count, proof))

    def gap(self, stop: int) -> None:
        if self.life is None:
            self.append(self.next_ms, stop, "unknown_boundary")
        else:
            cursor = self.next_ms
            index = max(0, bisect_right(self.starts, cursor) - 1)
            while index < len(self.life) and cursor < stop:
                first, last = self.life[index]
                self.append(cursor, min(stop, first), "out_of_lifetime")
                self.append(max(cursor, first), min(stop, last), "missing")
                cursor = max(cursor, last)
                index += 1
            self.append(cursor, stop, "out_of_lifetime")
        self.next_ms = stop

    def add(self, opened: int, selected: SourceRow | None, proof_ids: tuple[str, ...], *, conflict: bool) -> None:
        if opened != self.next_ms:
            self.gap(opened)
        if self.life is None:
            state = "unknown_boundary"
        elif (index := bisect_right(self.starts, opened) - 1) < 0 or opened >= self.life[index][1]:
            state = "out_of_lifetime"
        else:
            state = "conflict" if conflict else self._state(selected)
        proof = _single_proof(proof_ids[0]) if len(proof_ids) == 1 else digest(canonical_json(proof_ids))
        self.append(opened, opened + BAR_MS, state, proof)
        self.next_ms = opened + BAR_MS

    def _state(self, selected: SourceRow | None) -> str:
        if selected is None:
            return "unknown_quality"
        try:
            opened, high, low, close = (float(cast(str | int | float, value)) for value in selected.payload[:4])
        except (TypeError, ValueError, OverflowError):
            return "incomplete"
        if not (0 < low <= min(opened, close) <= max(opened, close) <= high < float("inf")):
            return "incomplete"
        if self.window.family == "mark":
            return "verified_complete" if selected.payload[4] == "native" else "unknown_quality"
        if not has_valid_trade_volume(selected.payload):
            return "incomplete"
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

    def __init__(self, markets: tuple[str, ...], *, closed_through_ms: int | None = None) -> None:
        self.markets = markets
        self.closed_through_ms = closed_through_ms
        self.lifetimes: dict[str, dict[str, dict[str, RevisionChain]]] = {}
        self.reports: list[dict[str, object]] = []
        self.seen: Counter[Family] = Counter()
        self.funding: Counter[str] = Counter()
        self.funding_windows: list[dict[str, object]] = []
        self.interval_count = 0
        self._open_windows: list[WindowCoverage] = []

    def add_lifetime(self, row: SourceRow) -> None:
        generation = row.payload[2]
        assert isinstance(generation, str)
        versions = self.lifetimes.setdefault(row.symbol, {}).setdefault(generation, {})
        if row.kind not in versions:
            self.charge_intervals(1)
            versions[row.kind] = RevisionChain()
        versions[row.kind].add(row)

    def generation_history(self, market: str) -> list[dict[str, object]]:
        history: list[dict[str, object]] = []
        for generation, kinds in sorted(self.lifetimes.get(market, {}).items()):
            proofs = tuple((kind, tuple((key, row.available_ms, row.payload) for key, row in sorted(chain.identities.items())))
                           for kind, chain in sorted(kinds.items()))
            start: int | None = None
            end: int | None = None
            try:
                records = [row for chain in kinds.values() if (row := chain.select()) is not None]
                firsts = {part for record in records if type(part := record.payload[0]) is int}
                lasts = {part for record in records if type(part := record.payload[1]) is int}
                conflict = len(firsts) > 1 or len(lasts) > 1
                if not conflict:
                    start, end = next(iter(firsts), None), next(iter(lasts), None)
                    conflict = start is not None and end is not None and start >= end
            except ResearchError:
                conflict = True
            status = "conflicting_lifetime" if conflict else "known" if start is not None and end is not None else "unknown_boundary"
            history.append({"generation": generation, "listing_ms": start, "delivery_ms": end, "status": status,
                            "proof_sha256": digest(canonical_json(proofs))})
        return history

    def candle_lifetime(self, market: str) -> tuple[tuple[int, int], ...] | None:
        history = self.generation_history(market)
        if not history or any(claim["status"] != "known" for claim in history):
            return None
        ranges = []
        for claim in history:
            start, end = claim["listing_ms"], claim["delivery_ms"]
            assert isinstance(start, int) and isinstance(end, int)
            first, last = (start + BAR_MS - 1) // BAR_MS * BAR_MS, end // BAR_MS * BAR_MS
            if first < last:
                ranges.append((first, last))
        ranges.sort()
        if any(right[0] < left[1] for left, right in pairwise(ranges)):
            return None
        return tuple(ranges)

    def charge_intervals(self, count: int) -> None:
        self.interval_count += count
        if self.interval_count > MAX_INTERVALS:
            raise ResearchError("coverage_interval_limit")

    def scan(self, window: ReadWindow, rows: Iterable[SourceRow]) -> None:
        view = self.window(window)
        for row in rows:
            view.consume(row)
        view.finish()

    def window(self, window: ReadWindow, segments: tuple[ReadWindow, ...] = ()) -> WindowCoverage:
        view = WindowCoverage(self, window, segments)
        self._open_windows.append(view)
        return view

    def diagnostics(self, terminal_reason: str | None = None) -> dict[str, object]:
        totals: Counter[str] = Counter()
        examples: dict[str, list[dict[str, object]]] = {}

        def add(reason: str, family: str, market: str, start: int, end: int | None, count: int) -> None:
            totals[reason] += count
            retained = examples.setdefault(reason, [])
            if len(retained) < _DIAGNOSTIC_EXAMPLES:
                retained.append({"family": family, "market": market, "start_ms": start, "end_ms": end})

        def candles(market: str, family: str, intervals: list[dict[str, object]]) -> None:
            for interval in intervals:
                add(cast(str, interval["state"]), family, market, cast(int, interval["start_ms"]),
                    cast(int, interval["end_ms"]), cast(int, interval["count"]))

        def funding(market: str, due: list[dict[str, object]], gaps: list[tuple[int, int]]) -> None:
            for item in due:
                add(cast(str, item["state"]), "funding", market, cast(int, item["due_ms"]), None, 1)
            for start, end in gaps:
                add("unknown_schedule", "funding", market, start, end, 1)

        for report in self.reports:
            window = cast(dict[str, object], report["window"])
            candles(cast(str, report["market"]), cast(str, window["family"]),
                    cast(list[dict[str, object]], report["intervals"]))
        for report in self.funding_windows:
            funding(cast(str, report["market"]), cast(list[dict[str, object]], report["due_records"]),
                    cast(list[tuple[int, int]], report["unknown_schedule_intervals"]))
        for view in self._open_windows:
            for market, tracker in view.trackers.items():
                for interval in tracker.intervals:
                    add(interval.state, view.window.family, market, interval.start_ms, interval.end_ms, interval.count)
            for market, funding_tracker in view.funding_trackers.items():
                funding(market, funding_tracker.due_records, funding_tracker.gaps)
        return {"complete": terminal_reason is None, "terminal_reason": terminal_reason,
                "reason_totals": dict(totals), "examples_by_reason": examples}

    def report(self, *, discovered: int | None = None, verified: int | None = None) -> dict[str, object]:
        body: dict[str, object] = {
            "schema_version": COVERAGE_SCHEMA, "candle_coverage": self.reports,
            "records": dict(self.seen), "funding_evidence": dict(self.funding),
            "funding_inventory": self.funding_windows,
            "lifetime_history": {market: self.generation_history(market) for market in self.markets},
        }
        if discovered is not None and verified is not None:
            body["candle_coverage"] = [
                {**report, "intervals": [{**interval, "reason": interval["state"], "first_discovery_ms": discovered,
                                         "last_verified_ms": verified}
                                        for interval in cast(list[dict[str, object]], report["intervals"])]}
                for report in self.reports
            ]
            body["diagnostics"] = self.diagnostics()
        return body


class _FundingCoverage:
    """Account for proved due keys and uncovered spans without inventing a cadence."""

    def __init__(self, audit: CoverageBuilder, window: ReadWindow) -> None:
        self.audit, self.window = audit, window
        self.covered_through_ms = window.event.start
        self.totals: Counter[str] = Counter()
        self.gaps: list[tuple[int, int]] = []
        self.due_records: list[dict[str, object]] = []

    def add(self, due: int, evidence: dict[str, RevisionChain]) -> None:
        selection: dict[str, SourceRow | None] = {}
        contradicted = False
        for kind, versions in evidence.items():
            try:
                selection[kind] = versions.select()
            except ResearchError:
                contradicted = True
        schedule = selection.get("schedule")
        through = None if schedule is None else schedule.payload[4]
        expected = type(through) is int and through > due
        if type(through) is int and expected:
            self._gap(due)
            self.covered_through_ms = max(self.covered_through_ms, min(through, self.window.event.end))
            self.totals["proved_due"] += 1
        rate = selection.get("regular")
        if contradicted or selection.get("conflict") is not None:
            state = "conflict"
        elif selection.get("special") is not None:
            state = "special"
        elif not expected:
            state = "unknown_schedule"
        elif rate is None or rate.payload[0] is None or rate.payload[3] != "regular_settlement":
            watermark = self.audit.closed_through_ms
            state = "pending_settlement" if watermark is not None and due > watermark else "missing_exact_rate"
        else:
            state = "exact_rate"
        price = None if rate is None else rate.payload[2]
        if price == "reported" and (rate is None or rate.payload[1] is None or float(str(rate.payload[1])) <= 0):
            price = None
        self.totals[state] += 1
        if price in ("reported", "estimated"):
            self.totals[f"{price}_price"] += 1
        self.audit.charge_intervals(1)
        self.due_records.append({
            "due_ms": due, "covered_until_ms": through if expected else None, "state": state,
            "price_source": price if price in ("reported", "estimated") else None,
            "proof_sha256": digest(canonical_json(tuple((kind, tuple(sorted(chain.identities)))
                                                       for kind, chain in sorted(evidence.items())))),
        })

    def _gap(self, end: int) -> None:
        if self.covered_through_ms < end:
            self.audit.charge_intervals(1)
            self.gaps.append((self.covered_through_ms, end))

    def finish(self, market: str) -> dict[str, object]:
        self._gap(self.window.event.end)
        return {"market": market, "window": self.window.model_dump(mode="json"),
                "expected": None if self.gaps else self.totals["proved_due"], "totals": dict(self.totals),
                "unknown_schedule_intervals": self.gaps, "due_records": self.due_records}


class WindowCoverage:
    """Track a single canonical read window in the same pass that writes it."""

    def __init__(self, audit: CoverageBuilder, window: ReadWindow, segments: tuple[ReadWindow, ...]) -> None:
        self.audit, self.window = audit, window
        self.segments = segments
        self.trackers = ({key: _CandleCoverage(window, audit.candle_lifetime(key)) for key in audit.markets}
                         if window.family in ("trade", "mark") else {})
        self.funding_trackers = ({key: _FundingCoverage(audit, window) for key in audit.markets}
                                 if window.family == "funding" else {})
        self.funding_key: tuple[int, str] | None = None
        self.funding_candidates: dict[str, RevisionChain] = {}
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
            key = row.event_ms, row.symbol
            if key != self.funding_key:
                self._flush_funding()
                self.funding_key = key
            self.funding_candidates.setdefault(row.kind, RevisionChain()).add(row)

    def _flush_funding(self) -> None:
        if self.funding_key is not None:
            due, market = self.funding_key
            self.funding_trackers[market].add(due, self.funding_candidates)
            self.funding_candidates.clear()
            self.funding_key = None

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
        self.audit.charge_intervals(len(tracker.intervals) - before)
        self.first = self.versions = None
        self.key = None

    def finish(self) -> None:
        self._flush_funding()
        funding_reports = [tracker.finish(market) for market, tracker in self.funding_trackers.items()]
        self.audit.funding_windows.extend(funding_reports)
        self._flush()
        if not self.trackers:
            self.audit._open_windows.remove(self)
            return
        scope = self.window.model_dump(mode="json")
        footprint: dict[str, object] = {"window": scope}
        if self.segments:
            scope.pop("evidence")
            footprint["authorization_windows"] = [item.model_dump(mode="json") for item in self.segments]
        reports = []
        for market, tracker in self.trackers.items():
            before = len(tracker.intervals)
            reports.append({"market": market, **footprint, **tracker.finish()})
            self.audit.charge_intervals(len(tracker.intervals) - before)
        self.audit.reports.extend(reports)
        self.audit._open_windows.remove(self)

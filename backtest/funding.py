"""Funding payments for the backtester.

Perpetual futures pay or receive funding at each settlement a position is held through:
``sign x rate x quantity x settlement mark price``. Three kinds of evidence feed the schedule, and
their provenance is kept all the way to the report:

* ``EXACT_SETTLEMENT``  -- a row of ``funding_settlements`` (Binance ``/fapi/v1/fundingRate``): the
  authoritative historical settlement, with its ``fundingTime`` and (when Binance gave it) mark price.
* ``SNAPSHOT_DERIVED``  -- rebuilt from the collector's live ``funding_rates`` snapshots. Not
  authoritative: the settlement time is inferred and no mark price exists.
* ``ASSUMED``           -- ``assumed_rate`` on the UTC grid where nothing is stored (compat mode only).

The price used for an amount has its own provenance: ``SETTLEMENT_MARK`` (stored, exact) or
``ESTIMATED_BAR_CLOSE`` (a fallback; an amount computed with it is an estimate, never an exact payment).

Replay boundary: a settlement at ``s`` is charged for exposure ``(after_ms, up_to_ms]``. Raw settlement
timestamps are kept; they are never moved to a bar edge. Intrabar timing is approximate by design: a
settlement inside the bar in which a position exits is charged (the exit instant is unknown), except
for a known gap-open exit, which closes the position at the bar's open, before any later settlement.

Coverage is judged from settlement evidence only, never from the earliest/latest stored times alone;
see :meth:`FundingSchedule.coverage`.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from math import isfinite
from typing import NamedTuple

HOUR_MS = 3_600_000
DEFAULT_INTERVAL_MS = 8 * HOUR_MS
MAX_MARK_FUNDING_CANDIDATES = 256
MINUTE_MS = 60_000
# A stored settlement within this distance of a time IS that settlement (Binance reports
# fundingTime with millisecond jitter). Half the shortest funding interval (1 h). Used only to match
# evidence; stored timestamps are never moved.
SETTLEMENT_MATCH_MS = HOUR_MS // 2
VALID_INTERVALS_MIN = (60, 120, 240, 480)


class RateSource(StrEnum):
    EXACT_SETTLEMENT = "EXACT_SETTLEMENT"
    SNAPSHOT_DERIVED = "SNAPSHOT_DERIVED"
    ASSUMED = "ASSUMED"


class PriceSource(StrEnum):
    SETTLEMENT_MARK = "SETTLEMENT_MARK"
    ESTIMATED_BAR_CLOSE = "ESTIMATED_BAR_CLOSE"


class Settlement(NamedTuple):
    time_ms: int
    rate: float
    source: RateSource
    mark_price: float | None = None


StoredRow = tuple[int, float] | tuple[int, float, float | None]


def _snapshot_settlements(rows: Iterable[StoredRow]) -> list[Settlement]:
    return [Settlement(int(r[0]), float(r[1]), RateSource.SNAPSHOT_DERIVED, None) for r in rows]


def settled_rates(rows: Iterable[tuple[str, int, float]]) -> dict[str, list[tuple[int, float]]]:
    """``rows`` = (symbol, funding_time_ms, funding_rate) snapshots. Returns, per symbol, a
    sorted list of (settlement_time_ms, rate) for rates that really settled."""
    per_symbol: dict[str, dict[int, float]] = {}
    for symbol, funding_time_ms, rate in rows:
        per_symbol.setdefault(symbol, {})[int(funding_time_ms)] = float(rate)
    out: dict[str, list[tuple[int, float]]] = {}
    for symbol, by_time in per_symbol.items():
        times = sorted(by_time)
        settled: dict[int, float] = {}
        for i, t in enumerate(times):
            gap = t - times[i - 1] if i else None
            # Consecutive periods: the rate in this row settled when the previous period ended.
            # Otherwise assume the usual 8 h period.
            settle = times[i - 1] if gap is not None and HOUR_MS <= gap <= DEFAULT_INTERVAL_MS else t - DEFAULT_INTERVAL_MS
            settled[settle] = by_time[t]
        out[symbol] = sorted(settled.items())
    return out


def merge_settlements(
    exact: Mapping[str, Sequence[tuple[int, float, float | None]]],
    snapshots: Mapping[str, Sequence[tuple[int, float]]],
) -> dict[str, list[Settlement]]:
    """Exact settlements win. A snapshot-derived rate is kept only where no exact settlement lies
    within :data:`SETTLEMENT_MATCH_MS`, and stays labelled ``SNAPSHOT_DERIVED``. Timestamps are raw."""
    out: dict[str, list[Settlement]] = {}
    for symbol in set(exact) | set(snapshots):
        merged = {int(t): Settlement(int(t), float(rate), RateSource.EXACT_SETTLEMENT, mark)
                  for t, rate, mark in exact.get(symbol, ())}
        times = sorted(merged)
        for t, rate in snapshots.get(symbol, ()):
            i = bisect_left(times, t)
            near = [times[j] for j in (i - 1, i) if 0 <= j < len(times)]
            if not any(abs(n - t) <= SETTLEMENT_MATCH_MS for n in near):
                merged[int(t)] = Settlement(int(t), float(rate), RateSource.SNAPSHOT_DERIVED, None)
        out[symbol] = [merged[t] for t in sorted(merged)]
    return out


@dataclass(frozen=True, slots=True)
class CoverageReport:
    """What the stored exact settlements support for one symbol over one exposure window.

    ``known_missing`` -- settlements the evidence says should exist and do not (an interior gap that is
    a whole multiple of the interval on both sides). ``ambiguous`` -- interior gaps the evidence cannot
    explain. ``unknown_leading``/``unknown_trailing`` -- window parts outside any evidence. These are
    reported separately; ``supported`` is True only when none applies."""

    symbol: str
    window: tuple[int, int]
    exact_settlements: int
    known_missing: tuple[int, ...] = ()
    ambiguous: tuple[tuple[int, int], ...] = ()
    unknown_leading: tuple[int, int] | None = None
    unknown_trailing: tuple[int, int] | None = None
    insufficient_evidence: bool = False
    unsupported_evidence: tuple[int, ...] = ()   # times of unresolved conflicting / Special evidence

    @property
    def supported(self) -> bool:
        return not (
            self.known_missing or self.ambiguous or self.unknown_leading or self.unknown_trailing
            or self.insufficient_evidence or self.unsupported_evidence
        )

    def reasons(self) -> list[str]:
        out: list[str] = []
        if self.insufficient_evidence:
            out.append("insufficient settlement evidence")
        if self.unsupported_evidence:
            out.append(f"{len(self.unsupported_evidence)} unresolved conflicting/Special settlement record(s)")
        if self.known_missing:
            out.append(f"{len(self.known_missing)} known missing settlement(s)")
        if self.ambiguous:
            out.append(f"{len(self.ambiguous)} ambiguous gap(s)")
        if self.unknown_leading:
            out.append("unknown leading coverage")
        if self.unknown_trailing:
            out.append("unknown trailing coverage")
        return out


def analyse_gaps(times: Sequence[int]) -> tuple[list[tuple[int, int, int]], list[tuple[int, int]]]:
    """Interior gap analysis over sorted exact settlement times.

    Returns ``(missing, ambiguous)``. ``missing`` = (expected_time, gap_start, gap_end) for settlements
    the evidence supports. A hole is reported as missing only when TWO equal valid (1/2/4/8 h) intervals
    lie on EACH side of it and the hole is a whole multiple of that interval; that is corroborated
    continuity, not an assumption about the symbol's current interval. Anything else that is not a valid
    interval (or whose neighbours are not corroborated) is ``ambiguous`` = (gap_start, gap_end): the
    evidence cannot say whether settlements are missing or the interval changed. A valid interval that
    is a multiple of equal shorter neighbours but not corroborated by two per side (0h, 1h, 3h, 4h) is
    also ambiguous. A valid interval that differs from unequal neighbours is an ordinary interval change."""
    n = len(times)
    mins = [round((times[i + 1] - times[i]) / MINUTE_MS) for i in range(n - 1)]
    valid = [m in VALID_INTERVALS_MIN for m in mins]

    def steady(lo: int, hi: int) -> int | None:
        window = mins[lo:hi]
        ok = len(window) == 2 and len(set(window)) == 1 and window[0] in VALID_INTERVALS_MIN
        return window[0] if ok else None

    missing: list[tuple[int, int, int]] = []
    ambiguous: list[tuple[int, int]] = []
    for i, m in enumerate(mins):
        before = steady(i - 2, i) if i >= 2 else None
        after = steady(i + 1, i + 3)
        if before is not None and before == after and m % before == 0 and m // before >= 2:
            for k in range(1, m // before):
                missing.append((times[i] + k * before * MINUTE_MS, times[i], times[i + 1]))
        elif valid[i]:
            # An isolated longer valid interval between equal shorter ones (1h, 2h, 1h) is either a missing
            # settlement or an interval change; one interval per side cannot tell which.
            if 0 < i < len(mins) - 1 and mins[i - 1] == mins[i + 1] and m % mins[i - 1] == 0 and m > mins[i - 1]:
                ambiguous.append((times[i], times[i + 1]))
        else:
            ambiguous.append((times[i], times[i + 1]))
    return missing, ambiguous


def _edge_interval(mins: Sequence[int]) -> int | None:
    """The interval, in minutes, that an edge of the stored history can vouch for, taking ``mins`` from the
    edge inward. It must be a valid interval, and when a second interval exists it must agree with it. An
    invalid or uncorroborated edge interval establishes nothing."""
    if not mins or mins[0] not in VALID_INTERVALS_MIN:
        return None
    if len(mins) > 1 and mins[1] != mins[0]:
        return None
    return mins[0]


@dataclass(slots=True)
class _SymbolHistory:
    times: list[int] = field(default_factory=list)
    entries: list[Settlement] = field(default_factory=list)
    exact_times: list[int] = field(default_factory=list)


class FundingEventLimitError(ValueError):
    """A mark-replay funding window exceeds the per-position candidate budget."""


def validate_mark_funding_interval(interval_ms: int, bar_ms: int, *, strict: bool) -> None:
    if type(interval_ms) is not int or interval_ms <= 0:
        raise ValueError("Mark replay requires a positive integral funding interval")
    if not strict and bar_ms > MAX_MARK_FUNDING_CANDIDATES * interval_ms:
        raise FundingEventLimitError(
            f"Mark compatibility funding allows at most {MAX_MARK_FUNDING_CANDIDATES} grid candidates per bar"
        )


class FundingSchedule:
    """Settlements and rates between two instants: stored evidence, plus (compat mode) assumed ones.

    ``stored`` maps symbol -> rows. A row is a :class:`Settlement`, or a legacy ``(time, rate)`` /
    ``(time, rate, mark)`` tuple, which is treated as ``SNAPSHOT_DERIVED`` (not authoritative).
    ``strict=True`` uses exact settlements only and never assumes a rate."""

    def __init__(
        self,
        assumed_rate: float,
        interval_ms: int = DEFAULT_INTERVAL_MS,
        stored: Mapping[str, Sequence[Settlement | StoredRow]] | None = None,
        *,
        strict: bool = False,
        issues: Mapping[str, Sequence[int]] | None = None,
    ) -> None:
        self._assumed = assumed_rate
        self._issues = {k: sorted(set(v)) for k, v in (issues or {}).items()}
        self._interval = interval_ms
        self.strict = strict
        self._history: dict[str, _SymbolHistory] = {}
        for symbol, rows in (stored or {}).items():
            by_time: dict[int, Settlement] = {}
            for row in rows:
                s = row if isinstance(row, Settlement) else Settlement(
                    int(row[0]), float(row[1]), RateSource.SNAPSHOT_DERIVED,
                    float(row[2]) if len(row) > 2 and row[2] is not None else None,  # type: ignore[misc]
                )
                if strict and s.source is not RateSource.EXACT_SETTLEMENT:
                    continue
                current = by_time.get(s.time_ms)
                if current is None or (s.source is RateSource.EXACT_SETTLEMENT and current.source is not s.source):
                    by_time[s.time_ms] = s
            h = _SymbolHistory()
            for t in sorted(by_time):
                h.times.append(t)
                h.entries.append(by_time[t])
                if by_time[t].source is RateSource.EXACT_SETTLEMENT:
                    h.exact_times.append(t)
            self._history[symbol] = h

    # ── replay ──────────────────────────────────────────────────────────────

    def validate_mark_replay(self, bar_ms: int) -> None:
        """Reject invalid cash inputs without changing the legacy schedule behavior."""
        validate_mark_funding_interval(self._interval, bar_ms, strict=self.strict)
        if not isfinite(self._assumed):
            raise ValueError("Mark replay requires a finite assumed funding rate")
        for symbol, history in self._history.items():
            for event in history.entries:
                if not isfinite(event.rate) or (
                    event.mark_price is not None and not (isfinite(event.mark_price) and event.mark_price > 0)
                ):
                    raise ValueError(f"{symbol}: invalid funding rate or settlement mark at {event.time_ms}")

    def events(
        self, symbol: str, after_ms: int, up_to_ms: int, *, max_candidates: int | None = None,
    ) -> list[Settlement]:
        """Settlements with ``after_ms < time <= up_to_ms`` in time order. Binary search over the
        precomputed per-symbol timestamps; nothing is re-sorted per call."""
        h = self._history.get(symbol)
        lo = hi = 0
        if h is not None:
            lo, hi = bisect_right(h.times, after_ms), bisect_right(h.times, up_to_ms)
        if max_candidates is not None:
            # Count the grid before checking which ticks stored events suppress.
            grid = 0 if self.strict else max(0, up_to_ms // self._interval - after_ms // self._interval)
            if max(0, hi - lo) + grid > max_candidates:
                raise FundingEventLimitError(f"{symbol}: funding window exceeds {max_candidates} candidates")
        out = h.entries[lo:hi] if h is not None else []
        if self.strict:
            return out
        times = h.times if h is not None else []
        t = (after_ms // self._interval + 1) * self._interval
        extra: list[Settlement] = []
        while t <= up_to_ms:
            i = bisect_left(times, t)
            if not any(0 <= j < len(times) and abs(times[j] - t) <= SETTLEMENT_MATCH_MS for j in (i - 1, i)):
                extra.append(Settlement(t, self._assumed, RateSource.ASSUMED, None))
            t += self._interval
        return sorted([*out, *extra], key=lambda s: s.time_ms) if extra else out

    def settlements(self, symbol: str, after_ms: int, up_to_ms: int) -> list[tuple[int, float, bool]]:
        """Legacy view of :meth:`events`: (time, rate, from_stored_rates)."""
        return [(s.time_ms, s.rate, s.source is not RateSource.ASSUMED) for s in self.events(symbol, after_ms, up_to_ms)]

    # ── coverage ────────────────────────────────────────────────────────────

    def coverage(self, symbol: str, start_ms: int, end_ms: int) -> CoverageReport:
        """Judge the exact-settlement evidence for exposure over ``(start_ms, end_ms]``.

        * Interior holes are found with :func:`analyse_gaps` (evidence on both sides of the hole).
        * A window edge is supported only when the stored history's own edge interval is valid (1/2/4/8 h)
          and corroborated, and the edge lies within one such interval of the nearest stored settlement;
          otherwise it is reported unknown. Recorded conflicting or Special settlements in the window make
          the symbol unsupported. The earliest and latest stored times alone
          never certify the range between them or beyond them.
        * Fewer than two exact settlements establish no interval at all."""
        h = self._history.get(symbol)
        times = h.exact_times if h is not None else []
        window = (start_ms, end_ms)
        bad = tuple(t for t in self._issues.get(symbol, ()) if start_ms - self._interval < t <= end_ms)
        if len(times) < 2:
            return CoverageReport(symbol, window, len(times), insufficient_evidence=True, unsupported_evidence=bad)
        missing, ambiguous = analyse_gaps(times)
        known = tuple(sorted({e for e, a, b in missing if start_ms < e <= end_ms and a < end_ms and b > start_ms}))
        amb = tuple((a, b) for a, b in ambiguous if a < end_ms and b > start_ms)
        mins = [round((times[i + 1] - times[i]) / MINUTE_MS) for i in range(len(times) - 1)]
        first = _edge_interval(mins)
        last = _edge_interval(mins[::-1])
        leading = None
        if times[0] > start_ms and (first is None or times[0] - start_ms > first * MINUTE_MS):
            leading = (start_ms, times[0])
        trailing = None
        if times[-1] < end_ms and (last is None or end_ms - times[-1] >= last * MINUTE_MS):
            trailing = (times[-1], end_ms)
        return CoverageReport(
            symbol, window, len(times), known_missing=known, ambiguous=amb,
            unknown_leading=leading, unknown_trailing=trailing, unsupported_evidence=bad,
        )

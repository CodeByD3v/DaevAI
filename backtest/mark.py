"""Bounded alignment of closed trade and mark bars for historical replay."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from math import isfinite
from types import MappingProxyType

from backtest.models import TIMEFRAME_MS
from strategy.base import Bar, validate_contiguous_bars

MAX_MARK_ROWS = 2_000_000
EXAMPLE_LIMIT = 20
PriceWindow = tuple[int, int]


class MarkHistoryError(ValueError):
    """Invalid or unavailable input for an explicitly selected mark replay."""

    def __init__(self, reason: str, detail: str) -> None:
        super().__init__(detail)
        self.reason = reason


@dataclass(frozen=True, slots=True)
class MarkBar:
    open_time_ms: int
    open: float
    high: float
    low: float
    close: float


@dataclass(frozen=True, slots=True)
class MarkHistory:
    """Public in-memory synthetic input. Venue input is admitted through bound intake."""

    timeframe: str
    start_ms: int
    end_ms: int
    bars: Mapping[str, Sequence[MarkBar]]
    closed_through_ms: int | None = None


@dataclass(frozen=True, slots=True)
class _QualifiedMarks:
    bars: Mapping[str, tuple[MarkBar, ...]]
    matched: Mapping[str, tuple[MarkBar, ...]]
    coverage: dict[str, dict[str, object]]
    excluded: dict[str, str]

    def at(self, symbol: str, time_ms: int, bar_ms: int) -> MarkBar:
        series = self.bars.get(symbol, ())
        if series:
            index = (time_ms - series[0].open_time_ms) // bar_ms
            if 0 <= index < len(series) and series[index].open_time_ms == time_ms:
                return series[index]
        raise MarkHistoryError("mark_input_integrity_error", f"{symbol}: no admitted opening mark at {time_ms}")


def executable_windows(
    timeframe: str, start: int, end: int, closed_through: int,
    symbols: Sequence[str], onboard: Mapping[str, int] | None = None,
) -> dict[str, PriceWindow]:
    """Calculate the row bound by arithmetic, before touching any mark series."""
    bar_ms = TIMEFRAME_MS[timeframe]
    if any(type(value) is not int for value in (start, end, closed_through)):
        raise MarkHistoryError("invalid_mark_window", "Mark window requires integer UTC milliseconds")
    if not 0 <= start < end <= closed_through:
        raise MarkHistoryError("invalid_mark_window", "Mark window must be ordered and within the closed-through limit")
    windows: dict[str, PriceWindow] = {}
    expected = 0
    stop = end // bar_ms * bar_ms
    for symbol in symbols:
        first = max(start, onboard.get(symbol, start)) if onboard is not None else start
        first = -(-first // bar_ms) * bar_ms
        windows[symbol] = (first, stop)
        expected += max(0, (stop - first) // bar_ms)
        if expected > MAX_MARK_ROWS:
            raise MarkHistoryError("mark_row_limit_exceeded", f"Expected marks exceed {MAX_MARK_ROWS:,} rows")
    return windows


def _ohlc_valid(o: float, h: float, low: float, c: float) -> bool:
    try:
        return 0 < low <= o <= h and low <= c <= h and isfinite(h)
    except (TypeError, ArithmeticError):
        return False


def qualify_marks(
    timeframe: str,
    windows: Mapping[str, PriceWindow],
    trades: Mapping[str, Sequence[Bar]],
    marks: Mapping[str, Sequence[MarkBar]],
    *,
    require_native_prices: bool = False,
) -> _QualifiedMarks:
    """Check one ordered, normalized series per key. Keep only valid matched rows for hashing."""
    seen: set[str] = set()
    for symbol in marks:
        if symbol in seen or symbol not in windows:
            raise MarkHistoryError("mark_input_integrity_error", "Mark input contains a repeated or unexpected symbol")
        seen.add(symbol)
    bar_ms = TIMEFRAME_MS[timeframe]
    qualified: dict[str, tuple[MarkBar, ...]] = {}
    matched: dict[str, tuple[MarkBar, ...]] = {}
    coverage: dict[str, dict[str, object]] = {}
    excluded: dict[str, str] = {}

    for symbol, (start, end) in windows.items():
        expected = max(0, (end - start) // bar_ms)
        accepted: list[MarkBar] = []
        reasons: set[str] = set()
        examples: list[int | None] = []
        holes: list[tuple[int, int]] = []
        cursor = start
        previous: int | None = None
        read = invalid = hole_count = 0
        if not expected:
            reasons.add("no_executable_bars")
        if expected:
            for row in marks.get(symbol, ()):
                read += 1
                time = row.open_time_ms if type(row) is MarkBar else None
                issue = None
                if type(time) is not int or not start <= time < end or time % bar_ms:
                    issue = "misaligned_timestamp"
                elif previous is not None and time <= previous:
                    issue = "duplicate_timestamp" if previous == time else "unordered_timestamp"
                elif (require_native_prices and not _native_prices(row)) or not _ohlc_valid(
                    row.open, row.high, row.low, row.close,
                ):
                    issue = "invalid_ohlc"
                if issue:
                    invalid += 1
                    reasons.add(issue)
                    if len(examples) < EXAMPLE_LIMIT:
                        examples.append(time)
                if type(time) is int:
                    previous = time if previous is None else max(previous, time)
                if read > expected:
                    reasons.add("row_overflow")
                    break
                if issue:
                    continue
                assert time is not None
                if time > cursor:
                    reasons.add("missing_leading" if not accepted else "missing_internal")
                    hole_count += 1
                    if len(holes) < EXAMPLE_LIMIT:
                        holes.append((cursor, time))
                accepted.append(row)
                cursor = time + bar_ms
        if cursor < end:
            reasons.add("missing_trailing" if accepted else "no_mark_history")
            hole_count += 1
            if len(holes) < EXAMPLE_LIMIT:
                holes.append((cursor, end))

        trade = trades[symbol]
        # Contiguous ordered trade input is required separately, including warmup.
        if not trade or trade[0].open_time_ms > start or trade[-1].open_time_ms + bar_ms != end:
            reasons.add("trade_window_mismatch")
        else:
            validate_contiguous_bars(trade, bar_ms, symbol=symbol)
            if any((require_native_prices and not _native_prices(b)) or not _ohlc_valid(
                b.open, b.high, b.low, b.close,
            ) for b in trade):
                reasons.add("invalid_trade_ohlc")
        matched[symbol] = tuple(accepted)
        report: dict[str, object] = {
            "expected_start_ms": start,
            "expected_end_ms": end,
            "expected_bars": expected,
            "rows_read": read,
            "rows_read_is_lower_bound": "row_overflow" in reasons,
            "matched_bars": len(accepted),
            "invalid_rows": invalid,
            "invalid_examples": examples,
            "missing_interval_count": hole_count,
            "missing_intervals": holes,
            "reasons": sorted(reasons),
            "qualified_for_replay": not reasons,
        }
        coverage[symbol] = report
        if reasons:
            excluded[symbol] = ", ".join(sorted(reasons))
        else:
            qualified[symbol] = matched[symbol]
    return _QualifiedMarks(MappingProxyType(qualified), MappingProxyType(matched), coverage, excluded)


def _native_prices(row: Bar | MarkBar) -> bool:
    return all(type(value) in (float, int) for value in (row.open, row.high, row.low, row.close))

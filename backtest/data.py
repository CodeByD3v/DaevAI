"""Load stored candles and funding rates for the backtester.

Only CLOSED bars are ever stored in ``candles``, so nothing loaded here can leak
a still-forming bar. Floats are used from here on (the engine replays millions
of bars); the database keeps exact decimals.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field

from sqlalchemy import bindparam, text
from sqlalchemy.exc import SQLAlchemyError

from backtest.funding import Settlement, merge_settlements, settled_rates
from backtest.mark import (
    MarkBar,
    MarkHistoryError,
    _QualifiedMarks,
    executable_windows,
    qualify_marks,
)
from backtest.models import HOUR_MS, TIMEFRAME_MS
from core.database import SessionProvider
from storage.models import (
    FUNDING_SETTLEMENT_SOURCE_MAINNET as FUNDING_SETTLEMENT_SOURCE,
)
from strategy.base import Bar, BarContinuityError, validate_contiguous_bars

_SYMBOL_CHUNK = 40  # symbols per query, to keep memory bounded on a long period
FUNDING_READ_PAD_MS = 9 * HOUR_MS

_BARS_SQL = text(
    """
    SELECT symbol, open_time_ms, open, high, low, close, volume, taker_buy_volume
    FROM candles
    WHERE timeframe = :tf AND quality = 'COMPLETE'
      AND open_time_ms >= :start AND open_time_ms < :end AND symbol IN :symbols
    ORDER BY symbol, open_time_ms
    """
).bindparams(bindparam("symbols", expanding=True))

_SYMBOLS_SQL = text(
    "SELECT DISTINCT symbol FROM candles WHERE timeframe = :tf "
    "AND open_time_ms >= :start AND open_time_ms < :end ORDER BY 1"
)

_SYMBOL_AVAILABILITY_SQL = text(
    "SELECT symbol, onboard_date_ms, delivery_date_ms FROM symbols WHERE symbol IN :symbols"
).bindparams(bindparam("symbols", expanding=True))

_FUNDING_SQL = text(
    """
    SELECT symbol, funding_time_ms, funding_rate FROM funding_rates
    WHERE funding_time_ms >= :start AND funding_time_ms <= :end AND symbol IN :symbols
    ORDER BY symbol, funding_time_ms
    """
).bindparams(bindparam("symbols", expanding=True))

_FUNDING_SETTLEMENTS_SQL = text(
    """
    SELECT symbol, settlement_ms, rate, mark_price FROM funding_settlements
    WHERE settlement_ms >= :start AND settlement_ms <= :end AND symbol IN :symbols AND source = :source
    ORDER BY symbol, settlement_ms
    """
).bindparams(bindparam("symbols", expanding=True))

_FUNDING_ISSUES_SQL = text(
    """
    SELECT DISTINCT symbol, settlement_ms FROM funding_settlement_issues
    WHERE settlement_ms >= :start AND settlement_ms <= :end AND symbol IN :symbols AND source = :source
    ORDER BY symbol, settlement_ms
    """
).bindparams(bindparam("symbols", expanding=True))


@dataclass(frozen=True, slots=True)
class SymbolAvailability:
    """Known exchange lifetime boundaries for one symbol.

    ``last_seen_ms`` deliberately does not appear here: a frozen observation
    says only when this collector last saw the symbol, not when Binance
    delisted it. ``delivery_date_ms`` is the only stored terminal boundary
    that can safely shorten a research window.
    """

    onboard_date_ms: int | None = None
    delivery_date_ms: int | None = None


_UNKNOWN_AVAILABILITY = SymbolAvailability()


@dataclass(frozen=True, slots=True)
class SymbolCoverage:
    """Verified coverage of one symbol over a requested research window."""

    symbol: str
    requested_start_ms: int
    requested_end_ms: int
    expected_start_ms: int
    expected_end_ms: int
    actual_start_ms: int | None
    actual_end_ms: int | None
    expected_bars: int
    observed_bars: int
    requested_actual_start_ms: int | None
    requested_actual_end_ms: int | None
    requested_expected_bars: int
    requested_observed_bars: int
    missing_intervals: tuple[tuple[int, int], ...]
    missing_internal_intervals: tuple[tuple[int, int], ...]
    onboard_date_ms: int | None
    delivery_date_ms: int | None
    required_warmup_bars: int
    available_warmup_bars: int
    reasons: tuple[str, ...]

    @property
    def sufficient(self) -> bool:
        return not self.reasons

    @property
    def exclusion_reason(self) -> str:
        return ", ".join(self.reasons) or ""

    def as_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class ResearchBars:
    """Coverage-qualified bars and the symbols excluded before replay."""

    bars: dict[str, list[Bar]]
    coverage: dict[str, SymbolCoverage]
    excluded: dict[str, str]

    def coverage_dict(self) -> dict[str, dict[str, object]]:
        return {symbol: report.as_dict() for symbol, report in self.coverage.items()}


def _align_up(timestamp_ms: int, bar_ms: int) -> int:
    return ((timestamp_ms + bar_ms - 1) // bar_ms) * bar_ms


def _align_down(timestamp_ms: int, bar_ms: int) -> int:
    return (timestamp_ms // bar_ms) * bar_ms


def assess_symbol_coverage(
    symbol: str,
    bars: list[Bar],
    *,
    requested_start_ms: int,
    requested_end_ms: int,
    data_start_ms: int,
    bar_ms: int,
    availability: SymbolAvailability = _UNKNOWN_AVAILABILITY,
    required_warmup_bars: int = 0,
) -> SymbolCoverage:
    """Assess a COMPLETE-only series without inventing listing-era bars.

    The data window can start before the requested trading interval for
    strategy warmup. Known listing and delivery dates narrow the expected
    interval to full bars that can legitimately exist. Every remaining
    expected open must be present; leading, internal, and trailing holes are
    reported separately so a caller can exclude a symbol rather than treating
    a truncated endpoint as a complete simulation.
    """
    if bar_ms <= 0:
        raise ValueError("bar_ms must be positive")
    if requested_end_ms <= requested_start_ms:
        raise ValueError("requested_end_ms must be after requested_start_ms")
    if data_start_ms > requested_start_ms:
        raise ValueError("data_start_ms cannot be after requested_start_ms")
    if required_warmup_bars < 0:
        raise ValueError("required_warmup_bars cannot be negative")

    listed_from = availability.onboard_date_ms
    delivered_at = availability.delivery_date_ms
    raw_start = max(data_start_ms, listed_from) if listed_from is not None else data_start_ms
    raw_end = min(requested_end_ms, delivered_at) if delivered_at is not None else requested_end_ms
    expected_start = _align_up(raw_start, bar_ms)
    # A candle that straddles a known delivery or requested endpoint is not a
    # complete observation of this research interval.
    expected_end = _align_down(raw_end, bar_ms)
    trade_start = _align_up(requested_start_ms, bar_ms)

    expected_bars = max(0, (expected_end - expected_start) // bar_ms)
    observed_opens = sorted({
        bar.open_time_ms
        for bar in bars
        if expected_start <= bar.open_time_ms < expected_end
    })
    actual_start = observed_opens[0] if observed_opens else None
    actual_end = observed_opens[-1] + bar_ms if observed_opens else None

    missing: list[tuple[int, int]] = []
    missing_internal: list[tuple[int, int]] = []
    cursor = expected_start
    for open_ms in observed_opens:
        if open_ms > cursor:
            interval = (cursor, open_ms)
            missing.append(interval)
            if cursor != expected_start:
                missing_internal.append(interval)
        cursor = max(cursor, open_ms + bar_ms)
    if cursor < expected_end:
        missing.append((cursor, expected_end))

    requested_expected_start = max(trade_start, expected_start)
    requested_opens = [open_ms for open_ms in observed_opens if open_ms >= requested_expected_start]
    requested_actual_start = requested_opens[0] if requested_opens else None
    requested_actual_end = requested_opens[-1] + bar_ms if requested_opens else None
    requested_expected_bars = max(0, (expected_end - requested_expected_start) // bar_ms)

    # Warmup needs a *verified contiguous* run immediately before the trading
    # window. Duration since listing is not evidence that the strategy can be
    # reconstructed after a hole.
    observed_set = set(observed_opens)
    available_warmup = 0
    warmup_cursor = min(trade_start, expected_end) - bar_ms
    while warmup_cursor >= expected_start and warmup_cursor in observed_set:
        available_warmup += 1
        warmup_cursor -= bar_ms
    reasons: list[str] = []
    if expected_bars == 0:
        reasons.append("outside_known_listing_or_delivery_window")
    if required_warmup_bars > available_warmup:
        reasons.append("insufficient_verified_warmup")
    if actual_start != expected_start:
        reasons.append("missing_start_boundary")
    if actual_end != expected_end:
        reasons.append("missing_end_boundary")
    if missing_internal:
        reasons.append("missing_internal_intervals")
    if len(observed_opens) != expected_bars:
        reasons.append("expected_verified_bar_count_not_met")
    # A known delivery boundary legitimately ends observations. It still
    # cannot be replayed as a full requested-period simulation, because the
    # engine would otherwise manufacture an END close at the truncation.
    if delivered_at is not None and delivered_at < requested_end_ms:
        reasons.append("requested_window_crosses_known_delivery")

    return SymbolCoverage(
        symbol=symbol,
        requested_start_ms=requested_start_ms,
        requested_end_ms=requested_end_ms,
        expected_start_ms=expected_start,
        expected_end_ms=expected_end,
        actual_start_ms=actual_start,
        actual_end_ms=actual_end,
        expected_bars=expected_bars,
        observed_bars=len(observed_opens),
        requested_actual_start_ms=requested_actual_start,
        requested_actual_end_ms=requested_actual_end,
        requested_expected_bars=requested_expected_bars,
        requested_observed_bars=len(requested_opens),
        missing_intervals=tuple(missing),
        missing_internal_intervals=tuple(missing_internal),
        onboard_date_ms=listed_from,
        delivery_date_ms=delivered_at,
        required_warmup_bars=required_warmup_bars,
        available_warmup_bars=available_warmup,
        reasons=tuple(reasons),
    )


async def available_symbols(db: SessionProvider, timeframe: str, start_ms: int, end_ms: int) -> list[str]:
    async with db.session() as session:
        return [r[0] for r in (await session.execute(_SYMBOLS_SQL, {"tf": timeframe, "start": start_ms, "end": end_ms})).all()]


async def _load_complete_bars(
    db: SessionProvider, timeframe: str, start_ms: int, end_ms: int, wanted: list[str],
) -> dict[str, list[Bar]]:
    out: dict[str, list[Bar]] = {}
    for i in range(0, len(wanted), _SYMBOL_CHUNK):
        chunk = wanted[i : i + _SYMBOL_CHUNK]
        async with db.session() as session:
            rows = (await session.execute(
                _BARS_SQL, {"tf": timeframe, "start": start_ms, "end": end_ms, "symbols": chunk},
            )).all()
        for sym, t, o, h, low, c, v, tb in rows:
            out.setdefault(sym, []).append(
                Bar(int(t), float(o), float(h), float(low), float(c), float(v), None if tb is None else float(tb))
            )
    return out


async def _symbol_availability(db: SessionProvider, symbols: list[str]) -> dict[str, SymbolAvailability]:
    out: dict[str, SymbolAvailability] = {}
    for i in range(0, len(symbols), _SYMBOL_CHUNK):
        async with db.session() as session:
            rows = (await session.execute(_SYMBOL_AVAILABILITY_SQL, {"symbols": symbols[i : i + _SYMBOL_CHUNK]})).all()
        for symbol, onboard, delivery in rows:
            out[str(symbol)] = SymbolAvailability(
                onboard_date_ms=None if onboard is None else int(onboard),
                delivery_date_ms=None if delivery is None else int(delivery),
            )
    return out


async def load_bars(
    db: SessionProvider, timeframe: str, start_ms: int, end_ms: int, symbols: list[str] | None = None,
    *, require_contiguous: bool = True,
) -> dict[str, list[Bar]]:
    """Closed candles in ``[start_ms, end_ms)`` per symbol, oldest first.

    Research callers require continuity by default and fail closed if a
    COMPLETE-only query reveals an internal missing interval. Paper warmup
    may request ``require_contiguous=False`` because it takes only each
    symbol's trailing contiguous run before restoring indicator state.
    """
    wanted = symbols if symbols is not None else await available_symbols(db, timeframe, start_ms, end_ms)
    out = await _load_complete_bars(db, timeframe, start_ms, end_ms, wanted)
    if require_contiguous:
        missing = sorted(set(wanted) - out.keys())
        if missing:
            raise BarContinuityError(
                "no COMPLETE candles in the requested research interval for: " + ", ".join(missing[:10])
            )
    if require_contiguous:
        from backtest.models import BacktestConfig

        bar_ms = BacktestConfig(timeframe=timeframe).bar_ms
        for symbol, bars in out.items():
            validate_contiguous_bars(bars, bar_ms, symbol=symbol)
    return out


async def load_research_bars(
    db: SessionProvider,
    timeframe: str,
    *,
    requested_start_ms: int,
    requested_end_ms: int,
    data_start_ms: int,
    symbols: list[str],
    required_warmup_bars: int = 0,
) -> ResearchBars:
    """Load only symbols whose COMPLETE data covers a verified research run.

    Every requested symbol receives a structured coverage report. Symbols with
    a leading/trailing/internal hole, inadequate verified warmup, or a known
    delivery boundary inside the requested trading period are excluded before
    the engine can create an artificial end-of-data close.
    """
    from backtest.models import BacktestConfig

    bar_ms = BacktestConfig(timeframe=timeframe).bar_ms
    wanted = sorted(set(symbols))
    bars_by_symbol = await _load_complete_bars(db, timeframe, data_start_ms, requested_end_ms, wanted)
    availability = await _symbol_availability(db, wanted)
    coverage: dict[str, SymbolCoverage] = {}
    qualified: dict[str, list[Bar]] = {}
    excluded: dict[str, str] = {}
    for symbol in wanted:
        report = assess_symbol_coverage(
            symbol,
            bars_by_symbol.get(symbol, []),
            requested_start_ms=requested_start_ms,
            requested_end_ms=requested_end_ms,
            data_start_ms=data_start_ms,
            bar_ms=bar_ms,
            availability=availability.get(symbol, SymbolAvailability()),
            required_warmup_bars=required_warmup_bars,
        )
        coverage[symbol] = report
        if report.sufficient:
            # Replay exactly the full candles counted by the assessor,
            # including verified warmup but excluding partial endpoint bars
            # and observations outside the known exchange lifetime.
            qualified[symbol] = [
                bar for bar in bars_by_symbol[symbol]
                if report.expected_start_ms <= bar.open_time_ms
                and bar.open_time_ms + bar_ms <= report.expected_end_ms
            ]
        else:
            excluded[symbol] = report.exclusion_reason
    return ResearchBars(bars=qualified, coverage=coverage, excluded=excluded)


async def load_research_marks(
    db: SessionProvider, timeframe: str, research: ResearchBars, start_ms: int, end_ms: int, closed_through_ms: int,
) -> _QualifiedMarks:
    """Read only the executable rows using the existing mark-history composite key."""
    onboard = {
        sym: report.onboard_date_ms for sym, report in research.coverage.items()
        if report.onboard_date_ms is not None
    }
    windows = executable_windows(
        timeframe, start_ms, end_ms, closed_through_ms, sorted(research.bars), onboard,
    )
    names = [symbol for symbol, (a, b) in windows.items() if a < b]
    marks: dict[str, list[MarkBar]] = {}
    try:
        for offset in range(0, len(names), _SYMBOL_CHUNK):
            bounds = []
            params: dict[str, str | int] = {"tf": timeframe}
            for index, symbol in enumerate(names[offset:offset + _SYMBOL_CHUNK]):
                a, b = windows[symbol]
                params.update({f"s{index}": symbol, f"a{index}": a, f"b{index}": b,
                               f"n{index}": (b - a) // TIMEFRAME_MS[timeframe] + 1})
                bounds.append(
                    f"(CAST(:s{index} AS varchar), CAST(:a{index} AS bigint),"
                    f" CAST(:b{index} AS bigint), CAST(:n{index} AS integer))"
                )
            # Only internally generated parameter names are substituted into the query.
            query = text(f"""
                SELECT scope.symbol, m.open_time_ms, m.open::double precision,
                       CASE WHEN m.low > 0 AND m.low <= m.open AND m.open <= m.high
                                 AND m.low <= m.close AND m.close <= m.high AND m.high < 'Infinity'::numeric
                            THEN m.high::double precision ELSE 'NaN'::double precision END,
                       m.low::double precision, m.close::double precision
                FROM (VALUES {", ".join(bounds)}) AS scope(symbol, first_open, stop_open, row_limit)
                CROSS JOIN LATERAL (
                    SELECT open_time_ms, open, high, low, close FROM mark_price_klines
                    WHERE symbol = scope.symbol AND timeframe = :tf
                      AND open_time_ms >= scope.first_open AND open_time_ms < scope.stop_open
                    ORDER BY open_time_ms LIMIT scope.row_limit
                ) m
                ORDER BY scope.symbol, m.open_time_ms
            """)
            async with db.session() as session:
                stream = await session.stream(query.execution_options(yield_per=1000), params)
                try:
                    async for batch in stream.partitions(1000):
                        for symbol, t, o, h, low, c in batch:
                            marks.setdefault(symbol, []).append(MarkBar(t, o, h, low, c))
                finally:
                    await stream.close()
    except SQLAlchemyError as exc:
        raise MarkHistoryError("mark_history_unavailable", "Unable to read bounded mark-price history") from exc
    return qualify_marks(timeframe, windows, research.bars, marks)


class FundingDataError(RuntimeError):
    """Settlement history could not be loaded as requested (never silently downgraded)."""


@dataclass(frozen=True, slots=True)
class FundingHistory:
    settlements: dict[str, list[Settlement]]
    # Settlement times with unresolved conflicting or Special evidence (strict research treats them as unsupported).
    issues: dict[str, list[int]] = field(default_factory=dict)
    # True only when the caller allowed it AND funding_settlements does not exist (unmigrated database):
    # every rate is then SNAPSHOT_DERIVED or ASSUMED. Callers must surface this.
    settlement_table_missing: bool = False
    source: str = FUNDING_SETTLEMENT_SOURCE


def _is_missing_settlement_table(exc: Exception) -> bool:
    """Only the specific missing-relation condition (SQLSTATE 42P01 on funding_settlements)."""
    orig = getattr(exc, "orig", None)
    candidates = (orig, getattr(orig, "__cause__", None))
    state = next((c for c in (getattr(o, "sqlstate", None) or getattr(o, "pgcode", None) for o in candidates) if c), None)
    return state == "42P01" and re.search(r"funding_settlement(s|_issues)", str(exc)) is not None


async def load_funding_history(
    db: SessionProvider, symbols: list[str], start_ms: int, end_ms: int, *, allow_snapshot_fallback: bool = False,
) -> FundingHistory:
    """Funding evidence per symbol with provenance. Exact settlements (mainnet ``funding_settlements``,
    raw timestamps and mark prices) win; snapshot-derived rates fill only where none lies within
    30 minutes and stay labelled ``SNAPSHOT_DERIVED``.

    The window is widened by one funding period on each side (a snapshot row describes the PREVIOUS
    settlement, and coverage analysis needs the neighbours of the edges). Unexpected database errors
    propagate. A missing ``funding_settlements`` table raises :class:`FundingDataError` unless
    ``allow_snapshot_fallback`` is set, in which case the result says so explicitly."""
    pad = FUNDING_READ_PAD_MS
    snapshot_rows: list[tuple[str, int, float]] = []
    exact: dict[str, list[tuple[int, float, float | None]]] = {}
    issues: dict[str, list[int]] = {}
    table_missing = False
    for i in range(0, len(symbols), 200):
        params = {"start": start_ms - pad, "end": end_ms + pad, "symbols": symbols[i : i + 200]}
        async with db.session() as session:
            res = await session.execute(_FUNDING_SQL, params)
            snapshot_rows.extend((r[0], int(r[1]), float(r[2])) for r in res.all())
        if table_missing:
            continue
        try:
            async with db.session() as session:
                res = await session.execute(_FUNDING_SETTLEMENTS_SQL, {**params, "source": FUNDING_SETTLEMENT_SOURCE})
                for symbol, settlement_ms, rate, mark in res.all():
                    exact.setdefault(symbol, []).append(
                        (int(settlement_ms), float(rate), None if mark is None else float(mark))
                    )
            async with db.session() as session:
                res = await session.execute(_FUNDING_ISSUES_SQL, {**params, "source": FUNDING_SETTLEMENT_SOURCE})
                for symbol, settlement_ms in res.all():
                    issues.setdefault(symbol, []).append(int(settlement_ms))
        except Exception as exc:
            if not _is_missing_settlement_table(exc):
                raise
            if not allow_snapshot_fallback:
                raise FundingDataError(
                    "table funding_settlements does not exist; run `alembic upgrade head` "
                    "(or pass allow_snapshot_fallback for an explicitly non-authoritative run)"
                ) from exc
            table_missing = True
    return FundingHistory(
        merge_settlements(exact, settled_rates(snapshot_rows)), issues={k: sorted(set(v)) for k, v in issues.items()},
        settlement_table_missing=table_missing,
    )


async def load_funding(
    db: SessionProvider, symbols: list[str], start_ms: int, end_ms: int,
) -> dict[str, list[Settlement]]:
    """Compatibility wrapper: the settlements of :func:`load_funding_history` (no silent fallback)."""
    return (await load_funding_history(db, symbols, start_ms, end_ms)).settlements

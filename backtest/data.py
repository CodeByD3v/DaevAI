"""Load stored candles and funding rates for the backtester.

Only CLOSED bars are ever stored in ``candles``, so nothing loaded here can leak
a still-forming bar. Floats are used from here on (the engine replays millions
of bars); the database keeps exact decimals.
"""

from __future__ import annotations

from sqlalchemy import bindparam, text

from backtest.funding import settled_rates
from core.database import Database
from strategy.base import Bar, BarContinuityError, validate_contiguous_bars

_SYMBOL_CHUNK = 40  # symbols per query, to keep memory bounded on a long period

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

_FUNDING_SQL = text(
    """
    SELECT symbol, funding_time_ms, funding_rate FROM funding_rates
    WHERE funding_time_ms >= :start AND funding_time_ms <= :end AND symbol IN :symbols
    ORDER BY symbol, funding_time_ms
    """
).bindparams(bindparam("symbols", expanding=True))


async def available_symbols(db: Database, timeframe: str, start_ms: int, end_ms: int) -> list[str]:
    async with db.session() as session:
        return [r[0] for r in (await session.execute(_SYMBOLS_SQL, {"tf": timeframe, "start": start_ms, "end": end_ms})).all()]


async def load_bars(
    db: Database, timeframe: str, start_ms: int, end_ms: int, symbols: list[str] | None = None,
    *, require_contiguous: bool = True,
) -> dict[str, list[Bar]]:
    """Closed candles in ``[start_ms, end_ms)`` per symbol, oldest first.

    Research callers require continuity by default and fail closed if a
    COMPLETE-only query reveals an internal missing interval. Paper warmup
    may request ``require_contiguous=False`` because it takes only each
    symbol's trailing contiguous run before restoring indicator state.
    """
    wanted = symbols if symbols is not None else await available_symbols(db, timeframe, start_ms, end_ms)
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


async def load_funding(
    db: Database, symbols: list[str], start_ms: int, end_ms: int,
) -> dict[str, list[tuple[int, float]]]:
    """Settled funding rates per symbol as (settlement time ms, rate). The window is widened by
    one funding period on each side because a stored row describes the PREVIOUS settlement."""
    pad = 8 * 3_600_000
    rows: list[tuple[str, int, float]] = []
    for i in range(0, len(symbols), 200):
        async with db.session() as session:
            res = await session.execute(
                _FUNDING_SQL,
                {"start": start_ms - pad, "end": end_ms + pad, "symbols": symbols[i : i + 200]},
            )
            rows.extend((r[0], int(r[1]), float(r[2])) for r in res.all())
    return settled_rates(rows)

"""Score a signal from price history alone (``verification_source = "candles"``).

Used for signals that were never traded (rejected by risk, skipped, or recorded while paper trading
was off): it answers "would this trade idea have worked?" without any sizing or costs, so only the
R multiple is meaningful (``net_pnl``/``fees``/``funding`` stay None).

Rules mirror the backtester: entry at the OPEN of the first bar after the signal; stop beats target
in the same bar; a target needs price to trade PAST it (touching is not a fill); a gap through the stop fills at the open, a gap through the target at the target;
expiry closes at the close of the ``max_bars``-th bar after entry. Bars must be closed and ordered.
"""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal

from paper.store import (
    OUTCOME_NO_ENTRY,
    SIGNAL_INVALID,
    SOURCE_CANDLES,
    OutcomeRow,
    SignalRow,
)
from strategy.base import Bar

OUTCOME_OPEN = "OPEN"


def resolve_signal(
    sig: SignalRow, bars: Sequence[Bar], bar_ms: int, now_ms: int, *, entry_window_bars: int = 1,
) -> OutcomeRow | None:
    """Return the outcome, or None if there are not enough closed bars yet to decide."""
    if sig.status == SIGNAL_INVALID:
        return None
    # Unmarked legacy records retain their original optional protection and
    # direction aliases. Never infer a new contract from an old rejection reason.
    after = [b for b in bars if b.open_time_ms >= sig.created_ms]
    if not after:
        return None
    expected_entry_open = -(-sig.created_ms // bar_ms) * bar_ms
    if after[0].open_time_ms != expected_entry_open:
        # A missing entry observation cannot be called a verified NO_ENTRY.
        return None
    direction = sig.direction.upper()
    if direction not in ("LONG", "BUY", "SHORT", "SELL"):
        return None
    long = direction in ("LONG", "BUY")
    entry_bar = after[0]
    if entry_bar.open_time_ms - sig.created_ms > entry_window_bars * bar_ms:
        return _row(sig, OUTCOME_NO_ENTRY, None, None, None, None, None, now_ms)
    entry = entry_bar.open
    stop = float(sig.stop_loss)
    target = None if sig.take_profit is None else float(sig.take_profit)
    risk = abs(entry - stop)
    if risk <= 0 or (long and stop >= entry) or (not long and stop <= entry):
        return _row(sig, OUTCOME_NO_ENTRY, None, None, None, None, None, now_ms)

    def done(outcome: str, px: float, ms: int) -> OutcomeRow:
        r = ((px - entry) if long else (entry - px)) / risk
        return _row(sig, outcome, entry, entry_bar.open_time_ms, px, ms, r, now_ms)

    previous_open: int | None = None
    for held, b in enumerate(after, start=1):
        if previous_open is not None and b.open_time_ms - previous_open != bar_ms:
            # Leave the signal unresolved; a candle-only outcome cannot be
            # verified across an unknown interval.
            return None
        previous_open = b.open_time_ms
        stop_hit = b.low <= stop if long else b.high >= stop
        target_hit = target is not None and (b.high > target if long else b.low < target)  # must trade PAST it
        end_ms = b.open_time_ms + bar_ms
        if stop_hit:
            gap = (b.open <= stop) if long else (b.open >= stop)
            return done("STOP", b.open if gap else stop, end_ms)
        if target_hit:
            return done("TARGET", target, end_ms)  # type: ignore[arg-type]
        if sig.max_bars is not None and held >= sig.max_bars:
            return done("EXPIRED", b.close, end_ms)
    return None


def _row(
    sig: SignalRow, outcome: str, entry: float | None, entry_ms: int | None, exit_px: float | None,
    exit_ms: int | None, r: float | None, now_ms: int,
) -> OutcomeRow:
    def d(v: object) -> Decimal | None:
        return None if v is None else Decimal(str(v))

    return OutcomeRow(
        signal_id=sig.signal_id, outcome=outcome, entry_price=d(entry), entry_ms=entry_ms,
        exit_price=d(exit_px), exit_ms=exit_ms, net_pnl=None, r_multiple=r, fees=None, funding=None,
        verification_source=SOURCE_CANDLES, resolved_ms=now_ms,
    )

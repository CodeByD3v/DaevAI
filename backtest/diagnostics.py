"""Optional observations of the booked replay. This module supplies no decisions."""

from __future__ import annotations

import hashlib
import json
from collections import Counter, defaultdict
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from dataclasses import field as dataclass_field
from math import fsum, isclose, isfinite
from typing import TYPE_CHECKING, NamedTuple

from backtest.funding import PriceSource, RateSource
from strategy.base import Bar

if TYPE_CHECKING:
    from backtest.models import BacktestResult, TradeRecord

HOUR_MS = 3_600_000
HORIZONS = (1, 3, 6)
ABS_TOLERANCE = 1e-8
REL_TOLERANCE = 1e-12
POLICY = {
    "quote_currency": "USDT",
    "price_domain": "trade_ohlc",
    "clock": "modeled_bar_bounds",
    "timestamp_unit": "ms",
    "duration_unit": "hour",
    "capital_time_unit": "USDT-hour",
    "forward_horizon_bars": HORIZONS,
    "reconciliation_abs_usdt": ABS_TOLERANCE,
    "reconciliation_relative": REL_TOLERANCE,
}
POLICY_SHA256 = hashlib.sha256(json.dumps(POLICY, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
_RATE_INDEX = {source: i for i, source in enumerate(RateSource)}
_PRICE_INDEX = {source: len(_RATE_INDEX) + i for i, source in enumerate(PriceSource)}
_FUNDING_KEYS = tuple(source.value.lower() for source in (*RateSource, *PriceSource))
_NONFINITE_EXCURSION_ARITHMETIC = "nonfinite_excursion_arithmetic"

Cell = str | int | float | bool | None
Bounds = tuple[float, float]


def _ratio(numerator: float | None, denominator: float | None) -> float | None:
    if numerator is None or denominator is None or denominator <= 0:
        return None
    ratio = numerator / denominator
    return ratio if isfinite(ratio) else None


def _excursion_amounts(price: float, quantity: float, risk: float) -> tuple[float | None, float | None]:
    cash = price * quantity
    return (cash, _ratio(cash, risk)) if isfinite(cash) else (None, None)


def _rate_bounds(net: float, capital: Bounds | None) -> tuple[float | None, float | None]:
    if capital is None or capital[0] <= 0:
        return None, None
    low, high = net / capital[0], net / capital[1]
    return (min(low, high), max(low, high)) if isfinite(low) and isfinite(high) else (None, None)


def _percentage(numerator: int | None, denominator: int) -> float | None:
    return None if numerator is None else 100 * numerator / denominator


def _valid_bar(bar: Bar) -> bool:
    return 0 < bar.low <= bar.open <= bar.high and bar.low <= bar.close <= bar.high and isfinite(bar.high)


def _close_enough(a: float, b: float) -> bool:
    return isclose(a, b, rel_tol=REL_TOLERANCE, abs_tol=ABS_TOLERANCE)


class DiagnosticIntegrityError(ValueError):
    """The diagnostic copy cannot be reconciled with the booked replay."""


class _Extremum(NamedTuple):
    value: float = 0.0
    first_lo: int | None = None
    first_hi: int | None = None


@dataclass(slots=True)
class _HoldingPath:
    entry_ms: int
    bar_ms: int
    entry: float
    direction: int
    consumed: int = 0
    full_bars: int = 0
    favorable: _Extremum = dataclass_field(default_factory=_Extremum)
    adverse: _Extremum = dataclass_field(default_factory=_Extremum)
    possible_favorable: float | None = None
    possible_adverse: float | None = None
    partial_exit_bar: bool = False
    reason: str = ""
    horizon_1: float | None = None
    horizon_3: float | None = None
    horizon_6: float | None = None

    def _record(self, favorable: float, adverse: float, first_lo: int, first_hi: int) -> None:
        if favorable > self.favorable.value:
            self.favorable = _Extremum(favorable, first_lo, first_hi)
        if adverse > self.adverse.value:
            self.adverse = _Extremum(adverse, first_lo, first_hi)

    def observe(self, bar: Bar, *, partial: bool = False) -> None:
        expected = self.entry_ms + self.consumed * self.bar_ms
        self.consumed += 1
        self.partial_exit_bar = partial
        if self.reason:
            return
        if bar.open_time_ms != expected:
            self.reason = "noncontiguous_holding_observations"
            return
        if not _valid_bar(bar):
            self.reason = "invalid_trade_observation"
            return
        movement = self.direction * (bar.open - self.entry)
        self._record(movement, -movement, expected, expected)
        favorable = (bar.high - self.entry) if self.direction > 0 else (self.entry - bar.low)
        adverse = (self.entry - bar.low) if self.direction > 0 else (bar.high - self.entry)
        if not all(map(isfinite, (favorable, adverse))):
            self.reason = "nonfinite_excursion"
            return
        if partial:
            self.possible_favorable = max(favorable, self.favorable.value)
            self.possible_adverse = max(adverse, self.adverse.value)
            return
        self.full_bars += 1
        self._record(favorable, adverse, expected, expected + self.bar_ms)
        if self.full_bars in HORIZONS:
            value = _ratio(self.direction * (bar.close - self.entry), self.entry)
            if self.full_bars == 1:
                self.horizon_1 = value
            elif self.full_bars == 3:
                self.horizon_3 = value
            else:
                self.horizon_6 = value

    def finish(self, exit_hi: int) -> None:
        if self.entry_ms + self.consumed * self.bar_ms != exit_hi and not self.reason:
            self.reason = "noncontiguous_holding_observations"

    @property
    def status(self) -> str:
        if self.reason:
            return "unavailable"
        if self.partial_exit_bar:
            return "bounded_intrabar"
        return "complete" if self.full_bars else "zero_duration"

    def nonfinite_bounds(self, quantity: float, risk: float) -> Iterator[str]:
        if self.reason:
            return
        for kind, observed, possible in (
            ("mfe", self.favorable.value, self.possible_favorable),
            ("mae", self.adverse.value, self.possible_adverse),
        ):
            for endpoint, price in (("lo", observed), ("hi", observed if possible is None else possible)):
                cash, normalized = _excursion_amounts(price, quantity, risk)
                if cash is None:
                    yield f"{kind}_usdt_{endpoint}"
                if risk > 0 and normalized is None:
                    yield f"{kind}_r_{endpoint}"

    def excursion(self, extremum: _Extremum, possible: float | None, quantity: float, risk: float) -> Iterator[Cell]:
        if self.reason:
            yield from (None,) * 8
            yield "unavailable"
            return
        low, high = extremum.value, extremum.value if possible is None else possible
        cash_lo, r_lo = _excursion_amounts(low, quantity, risk)
        cash_hi, r_hi = _excursion_amounts(high, quantity, risk)
        yield from (low, high, cash_lo, cash_hi, r_lo, r_hi)
        if low == high and extremum.first_lo is not None and extremum.first_hi is not None:
            yield extremum.first_lo - self.entry_ms
            yield extremum.first_hi - self.entry_ms
            yield "observed_open" if extremum.first_lo == extremum.first_hi else "observed_full_bar"
        else:
            yield from (None, None, "unavailable")


@dataclass(slots=True)
class _Entry:
    signal: Bar
    reference: float
    stop: float
    target: float | None
    max_bars: int | None
    margin: float
    entry_fee: float
    liquidation_level: float


@dataclass(slots=True)
class _Active:
    entry: _Entry
    path: _HoldingPath
    funding_counts: list[int] | None = None
    funding_amounts: list[float] | None = None

    def fund(self, rate: RateSource, price: PriceSource, cash: float) -> None:
        if self.funding_counts is None or self.funding_amounts is None:
            self.funding_counts = [0] * len(_FUNDING_KEYS)
            self.funding_amounts = [0.0] * len(_FUNDING_KEYS)
        for index in (_RATE_INDEX[rate], _PRICE_INDEX[price]):
            self.funding_counts[index] += 1
            self.funding_amounts[index] += cash


@dataclass(slots=True)
class _ExitEvidence:
    reference: float
    fee: float
    clock: str
    lo: int | None
    hi: int | None
    source: str
    kind: str | None
    reference_kind: str
    threshold: float | None
    observation: float | None


def _exit_evidence(
    trade: TradeRecord, entry: _Entry, bar: Bar | None, bar_ms: int, reference: float, fee: float, opening: bool,
) -> _ExitEvidence:
    reason = trade.exit_reason
    threshold = {"STOP": entry.stop, "TARGET": entry.target, "LIQUIDATED": entry.liquidation_level}.get(reason)
    close = reason in ("EXPIRED", "END")
    lo: int | None
    hi: int | None
    if trade.exit_boundary_ms is not None:
        lo = hi = trade.exit_boundary_ms
    elif trade.exit_interval_start_ms is not None and trade.exit_interval_end_ms is not None:
        lo, hi = trade.exit_interval_start_ms, trade.exit_interval_end_ms
    elif reason == "END":
        # END receives the selected symbol's final close boundary from the engine.
        lo = hi = trade.exit_time_ms
    elif bar is None:
        lo = hi = None
    elif close:
        lo = hi = bar.open_time_ms + bar_ms
    elif opening:
        lo = hi = bar.open_time_ms
    else:
        lo, hi = bar.open_time_ms, bar.open_time_ms + bar_ms
    clock = "unavailable" if lo is None else "modeled_close" if close else (
        "modeled_open" if lo == hi else "inferred_intrabar"
    )
    kind = trade.trigger_kind or {
        "modeled_close": "bar_close", "modeled_open": "open_observation", "inferred_intrabar": "intrabar_barrier",
        "unavailable": None,
    }[clock]
    source = trade.trigger_source or "trade"
    observation: float | None
    if close and clock != "unavailable":
        observation = reference
    elif source == "mark":
        observation = trade.trigger_price if clock == "modeled_open" else trade.confirming_mark_extreme
    elif bar is None or not _valid_bar(bar):
        observation = None
    elif clock == "modeled_open":
        observation = bar.open
    else:
        observe_high = (trade.direction == "LONG") == (reason == "TARGET")
        observation = bar.high if observe_high else bar.low
    reference_kind = trade.execution_convention
    if reference_kind is None:
        if close:
            reference_kind = "trade_close"
        elif reason == "TARGET":
            reference_kind = "trade_limit"
        elif reason == "LIQUIDATED":
            reference_kind = "trade_liquidation_open" if opening else "trade_liquidation_barrier"
        else:
            reference_kind = "trade_open" if opening else "trade_stop"
    return _ExitEvidence(reference, fee, clock, lo, hi, source, kind, reference_kind, threshold, observation)


@dataclass(slots=True)
class TradeDiagnostic:
    trade: TradeRecord
    active: _Active
    exit: _ExitEvidence
    reservation_release_ms: int | None
    accounting_status: str
    raw_gross: float
    reference_gross: float | None
    entry_slippage: float | None
    exit_slippage: float | None
    nonfinite_excursion_bounds: tuple[str, ...] = ()

    @property
    def held(self) -> Bounds | None:
        if self.exit.lo is None or self.exit.hi is None:
            return None
        return ((self.exit.lo - self.trade.entry_time_ms) / HOUR_MS,
                (self.exit.hi - self.trade.entry_time_ms) / HOUR_MS)

    @property
    def reservation(self) -> float | None:
        if self.reservation_release_ms is None:
            return None
        return (self.reservation_release_ms - self.trade.entry_time_ms) / HOUR_MS

    @property
    def reserved_margin_hours(self) -> float | None:
        duration = self.reservation
        return None if duration is None else self.active.entry.margin * duration

    @property
    def cap_adjustment(self) -> float:
        return self.trade.gross_pnl - self.raw_gross

    def cells(self, ordinal: int, timeframe: str) -> Iterator[Cell]:
        trade, entry, path, exit_ = self.trade, self.active.entry, self.active.path, self.exit
        risk, direction = trade.risk_amount, path.direction
        decision = entry.signal.open_time_ms + path.bar_ms
        yield from (
            ordinal, trade.symbol, trade.direction, timeframe, trade.liquidation_source, trade.exit_reason,
            exit_.source, exit_.kind, exit_.threshold, exit_.observation,
            entry.signal.open_time_ms, decision, entry.signal.close, trade.entry_time_ms,
            trade.entry_time_ms - decision, (trade.entry_time_ms - entry.signal.open_time_ms) // path.bar_ms,
        )
        yield from (
            entry.reference, trade.entry_price, exit_.reference, exit_.reference_kind, trade.exit_price,
            entry.stop, entry.target, entry.max_bars, abs(trade.entry_price - entry.stop),
            None if entry.target is None else abs(entry.target - trade.entry_price),
            trade.quantity, risk, trade.entry_price * trade.quantity, entry.margin,
        )
        yield from (
            direction * trade.quantity * (entry.reference - entry.signal.close),
            self.entry_slippage, self.exit_slippage, self.reference_gross, self.raw_gross, trade.gross_pnl,
            self.cap_adjustment, entry.entry_fee, exit_.fee, trade.funding, trade.net_pnl,
            _ratio(self.raw_gross, risk), _ratio(trade.gross_pnl, risk), _ratio(trade.net_pnl, risk),
            self.accounting_status,
        )
        counts = self.active.funding_counts or (0,) * len(_FUNDING_KEYS)
        amounts = self.active.funding_amounts or (0.0,) * len(_FUNDING_KEYS)
        for count, amount in zip(counts, amounts, strict=True):
            yield count
            yield amount
        hours = self.held
        hours_lo, hours_hi = (None, None) if hours is None else hours
        margin_hours = None if hours is None else (entry.margin * hours[0], entry.margin * hours[1])
        notional = trade.entry_price * trade.quantity
        path_reason = path.reason or (_NONFINITE_EXCURSION_ARITHMETIC if self.nonfinite_excursion_bounds else None)
        yield from (
            exit_.clock, exit_.lo, exit_.hi, hours_lo if hours_lo == hours_hi else None, hours_lo, hours_hi,
            trade.entry_time_ms, self.reservation_release_ms, self.reservation,
            "modeled_grid" if self.reservation_release_ms is not None else "unavailable",
            self.reserved_margin_hours, *((None, None) if margin_hours is None else margin_hours),
            None if hours_lo is None else notional * hours_lo, None if hours_hi is None else notional * hours_hi,
            _ratio(trade.net_pnl, self.reserved_margin_hours), *_rate_bounds(trade.net_pnl, margin_hours),
            path.status, path_reason, path.bar_ms, path.full_bars, path.partial_exit_bar,
        )
        yield from path.excursion(path.favorable, path.possible_favorable, trade.quantity, risk)
        yield from path.excursion(path.adverse, path.possible_adverse, trade.quantity, risk)
        yield from (None, None, None) if path.reason else (path.horizon_1, path.horizon_3, path.horizon_6)


CSV_FIELDS = (
    "trade_row", "symbol", "direction", "timeframe", "liquidation_source", "exit_reason",
    "trigger_source", "trigger_kind", "protection_threshold_price", "trigger_observation_price",
    "signal_bar_open_ms", "decision_ms", "decision_reference_price", "entry_ms",
    "decision_to_fill_ms", "signal_to_entry_bar_steps",
    "entry_reference_price", "entry_price", "exit_reference_price", "exit_reference_kind", "exit_price",
    "original_stop_price", "original_target_price", "original_max_bars", "stop_distance_price", "target_distance_price",
    "quantity", "initial_risk_usdt", "entry_notional_usdt", "allocated_margin_usdt",
    "decision_to_open_move_usdt", "entry_slippage_usdt", "exit_slippage_usdt", "reference_gross_usdt",
    "raw_gross_usdt", "booked_gross_usdt", "cap_adjustment_usdt", "entry_fee_usdt", "exit_fee_usdt",
    "signed_funding_usdt", "net_usdt", "raw_gross_r", "booked_gross_r", "net_r", "accounting_status",
    *(f"funding_{kind}_{source}" for source in _FUNDING_KEYS for kind in ("count", "usdt")),
    "exit_clock", "exit_ms_lo", "exit_ms_hi", "held_hours", "held_hours_lo", "held_hours_hi",
    "reserve_ms", "allocation_release_ms", "reservation_hours", "reservation_status", "reserved_margin_hours",
    "held_margin_hours_lo", "held_margin_hours_hi", "entry_notional_hours_lo", "entry_notional_hours_hi",
    "net_per_reserved_margin_hour", "net_per_held_margin_hour_lo", "net_per_held_margin_hour_hi",
    "path_status", "path_reason", "observation_resolution_ms", "full_bars_observed", "partial_exit_bar",
    *(f"{kind}_{field}" for kind in ("mfe", "mae") for field in (
        "price_lo", "price_hi", "usdt_lo", "usdt_hi", "r_lo", "r_hi",
        "first_elapsed_ms_lo", "first_elapsed_ms_hi", "time_support",
    )),
    *(f"held_close_return_{horizon}" for horizon in HORIZONS),
)


@dataclass(slots=True)
class ReplayDiagnostics:
    status: str
    reasons: tuple[str, ...]
    rows: list[TradeDiagnostic] | None = None
    summary: dict[str, object] | None = None

    def manifest(self) -> dict[str, object]:
        return {
            "schema_version": 1, "status": self.status, "reasons": self.reasons,
            "rows": len(self.rows) if self.rows is not None else 0, "policy_sha256": POLICY_SHA256,
        }


class DiagnosticRecorder:
    def __init__(self, bar_ms: int) -> None:
        self.bar_ms = bar_ms
        self.pending: dict[str, Bar] = {}
        self.active: dict[str, _Active] = {}
        self.rows: list[TradeDiagnostic] = []
        self.rejected_at_signal = 0
        self.rejected_at_fill = 0
        self.discarded_pending = 0

    def queue(self, symbol: str, bar: Bar) -> None:
        self.pending[symbol] = bar

    def reject_signal(self) -> None:
        self.rejected_at_signal += 1

    def discard(self, symbol: str, *, at_fill: bool = False) -> None:
        del self.pending[symbol]
        if at_fill:
            self.rejected_at_fill += 1
        else:
            self.discarded_pending += 1

    def fill(
        self, symbol: str, bar: Bar, sign: int, executed: float, stop: float, target: float | None,
        max_bars: int | None, margin: float, entry_fee: float, liquidation_level: float,
    ) -> None:
        if symbol in self.active:
            raise DiagnosticIntegrityError("duplicate diagnostic fill")
        entry = _Entry(self.pending.pop(symbol), bar.open, stop, target, max_bars, margin, entry_fee, liquidation_level)
        self.active[symbol] = _Active(entry, _HoldingPath(bar.open_time_ms, self.bar_ms, executed, sign))

    def fund(self, symbol: str, rate: RateSource, price: PriceSource, cash: float) -> None:
        self.active[symbol].fund(rate, price, cash)

    def hold(self, symbol: str, bar: Bar) -> None:
        self.active[symbol].path.observe(bar)

    def close(self, trade: TradeRecord, reference: float, fee: float, bar: Bar | None, opening: bool) -> None:
        active = self.active.pop(trade.symbol)
        entry, path = active.entry, active.path
        exit_ = _exit_evidence(trade, entry, bar, self.bar_ms, reference, fee, opening)
        if exit_.clock != "modeled_open" and bar is not None:
            path.observe(bar, partial=exit_.clock == "inferred_intrabar")
        if exit_.lo is None or exit_.hi is None:
            path.reason = "unsupported_exit_clock"
        elif not trade.entry_time_ms <= exit_.lo <= exit_.hi <= trade.exit_time_ms:
            raise DiagnosticIntegrityError("invalid diagnostic exit clock")
        else:
            path.finish(exit_.hi)
        if trade.entry_time_ms != entry.signal.open_time_ms + self.bar_ms:
            raise DiagnosticIntegrityError("diagnostic decision is not on the adjacent bar")

        signed_qty = path.direction * trade.quantity
        raw = signed_qty * (trade.exit_price - trade.entry_price)
        reference_gross = signed_qty * (reference - entry.reference)
        entry_slippage = signed_qty * (trade.entry_price - entry.reference)
        exit_slippage = signed_qty * (reference - trade.exit_price)
        expected_raw = reference_gross - entry_slippage - exit_slippage
        uncapped = raw - trade.fees - trade.funding
        expected_net = max(uncapped, -entry.margin) if trade.exit_reason == "LIQUIDATED" else uncapped
        if not all(map(isfinite, (
            raw, reference_gross, entry_slippage, exit_slippage, expected_net, trade.net_pnl, trade.gross_pnl,
            trade.quantity, trade.risk_amount, entry.margin, trade.entry_price * trade.quantity,
            trade.exit_price * trade.quantity,
        ))):
            raise DiagnosticIntegrityError("nonfinite accounting data")
        amounts = active.funding_amounts or (0.0,) * len(_FUNDING_KEYS)
        funding_totals = fsum(amounts[:len(_RATE_INDEX)]), fsum(amounts[len(_RATE_INDEX):])
        if not all(_close_enough(actual, expected) for actual, expected in (
            (entry.entry_fee + fee, trade.fees), (expected_net, trade.net_pnl), (expected_raw, raw),
            (trade.gross_pnl - trade.fees - trade.funding, trade.net_pnl),
            (trade.quantity * abs(trade.entry_price - entry.stop), trade.risk_amount),
            (funding_totals[0], trade.funding), (funding_totals[1], trade.funding),
        )):
            raise DiagnosticIntegrityError("diagnostic trade accounting does not reconcile")
        self.rows.append(TradeDiagnostic(
            trade, active, exit_, trade.exit_time_ms, "verified", raw, reference_gross, entry_slippage, exit_slippage,
        ))

    def finish(self, result: BacktestResult, *, common_grid: bool) -> ReplayDiagnostics:
        if self.active or self.pending or len(result.trades) != len(self.rows):
            raise DiagnosticIntegrityError("diagnostic lifecycle has unmatched events")
        rejected = self.rejected_at_signal + self.rejected_at_fill + self.discarded_pending
        if rejected != sum(result.skipped.values()) or result.signals != rejected + len(self.rows):
            raise DiagnosticIntegrityError("diagnostic opportunity counts do not reconcile")
        if result.insufficient_data:
            return ReplayDiagnostics("rejected", ("base_replay_rejected",))
        if not result.equity_curve or result.equity_curve[-1][0] <= result.equity_curve[0][0]:
            return ReplayDiagnostics("unavailable", ("no_executable_observations",))
        return _summarize(result, self, common_grid)


def _sum_optional(values: Iterator[float | None]) -> float | None:
    supported = []
    for value in values:
        if value is None:
            return None
        supported.append(value)
    return fsum(supported)


def _support(rows: Sequence[TradeDiagnostic]) -> dict[str, object]:
    support: dict[str, object] = {
        "trades": len(rows),
        "accounting_verified": sum(r.accounting_status == "verified" for r in rows),
        "known_exit_clock": sum(r.exit.lo is not None and r.exit.lo == r.exit.hi for r in rows),
        "bounded_exit_clock": sum(r.exit.lo != r.exit.hi for r in rows),
        "unavailable_exit_clock": sum(r.exit.lo is None for r in rows),
        "complete_paths": sum(r.active.path.status == "complete" for r in rows),
        "bounded_paths": sum(r.active.path.status == "bounded_intrabar" for r in rows),
        "zero_duration_paths": sum(r.active.path.status == "zero_duration" for r in rows),
        "unavailable_paths": sum(r.active.path.status == "unavailable" for r in rows),
        "reservation_supported": sum(r.reservation_release_ms is not None for r in rows),
        "held_close_samples": {
            "1": sum(not r.active.path.reason and r.active.path.horizon_1 is not None for r in rows),
            "3": sum(not r.active.path.reason and r.active.path.horizon_3 is not None for r in rows),
            "6": sum(not r.active.path.reason and r.active.path.horizon_6 is not None for r in rows),
        },
    }
    nonfinite_bounds = Counter(bound for row in rows for bound in row.nonfinite_excursion_bounds)
    if nonfinite_bounds:
        support["nonfinite_excursion_bounds"] = dict(sorted(nonfinite_bounds.items()))
    return support


def _totals(rows: Sequence[TradeDiagnostic]) -> dict[str, object]:
    net = fsum(r.trade.net_pnl for r in rows)
    risk = fsum(r.trade.risk_amount for r in rows) if all(r.trade.risk_amount > 0 for r in rows) else None
    turnover = fsum(r.trade.quantity * (r.trade.entry_price + r.trade.exit_price) for r in rows)
    reserved = _sum_optional(r.reserved_margin_hours for r in rows)
    holding_lo = holding_hi = margin_lo = margin_hi = notional_lo = notional_hi = 0.0
    holding_supported = True
    for row in rows:
        held = row.held
        if held is None:
            holding_supported = False
            break
        lo, hi = held
        margin = row.active.entry.margin
        notional = row.trade.quantity * row.trade.entry_price
        holding_lo += lo
        holding_hi += hi
        margin_lo += lo * margin
        margin_hi += hi * margin
        notional_lo += lo * notional
        notional_hi += hi * notional
    exposure_rate_lo, exposure_rate_hi = _rate_bounds(net, (margin_lo, margin_hi) if holding_supported else None)
    return {
        "trades": len(rows), "wins": sum(r.trade.net_pnl > 0 for r in rows),
        "raw_gross_usdt": fsum(r.raw_gross for r in rows),
        "booked_gross_usdt": fsum(r.trade.gross_pnl for r in rows),
        "cap_adjustment_usdt": fsum(r.cap_adjustment for r in rows),
        "entry_fee_usdt": fsum(r.active.entry.entry_fee for r in rows),
        "exit_fee_usdt": fsum(r.exit.fee for r in rows),
        "signed_funding_usdt": fsum(r.trade.funding for r in rows),
        "net_usdt": net, "executed_turnover_usdt": turnover, "initial_risk_usdt": risk,
        "reference_gross_usdt": _sum_optional(r.reference_gross for r in rows),
        "entry_slippage_usdt": _sum_optional(r.entry_slippage for r in rows),
        "exit_slippage_usdt": _sum_optional(r.exit_slippage for r in rows),
        "risk_weighted_net_r": _ratio(net, risk),
        "mean_net_r": fsum(r.trade.r_multiple for r in rows) / len(rows) if rows and risk is not None else None,
        "reservation_hours": _sum_optional(r.reservation for r in rows),
        "reserved_margin_hours": reserved, "held_hours_lo": holding_lo if holding_supported else None,
        "held_hours_hi": holding_hi if holding_supported else None,
        "held_margin_hours_lo": margin_lo if holding_supported else None,
        "held_margin_hours_hi": margin_hi if holding_supported else None,
        "entry_notional_hours_lo": notional_lo if holding_supported else None,
        "entry_notional_hours_hi": notional_hi if holding_supported else None,
        "net_per_reserved_margin_hour": _ratio(net, reserved),
        "net_per_held_margin_hour_lo": exposure_rate_lo, "net_per_held_margin_hour_hi": exposure_rate_hi,
        "support": _support(rows),
    }


def _union_duration(rows: Sequence[TradeDiagnostic], *, upper: bool) -> int | None:
    spans = []
    for row in rows:
        stop = row.exit.hi if upper else row.exit.lo
        if stop is None:
            return None
        spans.append((row.trade.entry_time_ms, stop))
    covered = 0
    end: int | None = None
    for start, stop in sorted(spans):
        if end is None or stop > end:
            covered += stop - (start if end is None else max(end, start))
            end = stop
    return covered


def _reservation_peak(rows: Sequence[TradeDiagnostic]) -> tuple[int | None, float | None]:
    events: list[tuple[int, int, float]] = []
    for row in rows:
        release = row.reservation_release_ms
        if release is None:
            return None, None
        if release > row.trade.entry_time_ms:
            events.extend(((row.trade.entry_time_ms, 1, row.active.entry.margin),
                           (release, -1, -row.active.entry.margin)))
    slots = peak_slots = 0
    margin = peak_margin = 0.0
    # Release before taking new slots at the same boundary. Neither intermediate
    # ordering nor the reported peaks count the released and acquired slots twice.
    for _, delta, cash in sorted(events):
        slots += delta
        margin += cash
        peak_slots = max(peak_slots, slots)
        peak_margin = max(peak_margin, margin)
    return peak_slots, peak_margin


def _summary_groups(
    rows: Sequence[TradeDiagnostic], timeframe: str, portfolio: dict[str, object],
) -> dict[str, dict[str, dict[str, object]]]:
    groups: dict[str, dict[str, dict[str, object]]] = {}
    for field in ("direction", "symbol", "timeframe", "exit_reason"):
        members: dict[str, list[TradeDiagnostic]] = defaultdict(list)
        for row in rows:
            key = timeframe if field == "timeframe" else str(getattr(row.trade, field))
            members[key].append(row)
        groups[field] = {key: _totals(members[key]) for key in sorted(members)}
    for summary in groups["symbol"].values():
        turnover, margin = summary["executed_turnover_usdt"], summary["reserved_margin_hours"]
        total_turnover, total_margin = portfolio["executed_turnover_usdt"], portfolio["reserved_margin_hours"]
        assert isinstance(turnover, (int, float)) and isinstance(total_turnover, (int, float))
        assert margin is None or isinstance(margin, (int, float))
        assert total_margin is None or isinstance(total_margin, (int, float))
        summary["turnover_share"] = _ratio(turnover, total_turnover)
        summary["reserved_margin_hours_share"] = _ratio(margin, total_margin)
    return groups


def _summarize(result: BacktestResult, recorder: DiagnosticRecorder, common_grid: bool) -> ReplayDiagnostics:
    rows = recorder.rows
    initial = result.config.initial_equity
    terminal_ms, final = result.equity_curve[-1]
    window_ms = terminal_ms - result.equity_curve[0][0]
    window_hours = window_ms / HOUR_MS
    reasons = set()
    for row in rows:
        if not common_grid:
            row.reservation_release_ms = None
            reasons.add("unsupported_allocation_grid")
        elif row.trade.exit_reason == "END":
            row.reservation_release_ms = terminal_ms
        if row.active.path.reason:
            reasons.add(row.active.path.reason)
        row.nonfinite_excursion_bounds = tuple(row.active.path.nonfinite_bounds(row.trade.quantity, row.trade.risk_amount))
        if row.nonfinite_excursion_bounds:
            reasons.add(_NONFINITE_EXCURSION_ARITHMETIC)
        if row.trade.risk_amount <= 0:
            reasons.add("unsupported_initial_risk")
        if row.exit.observation is None:
            reasons.add("unsupported_trigger_observation")
    portfolio = _totals(rows)
    net, reserved, duration, turnover = (portfolio[name] for name in (
        "net_usdt", "reserved_margin_hours", "reservation_hours", "executed_turnover_usdt",
    ))
    assert isinstance(net, (int, float)) and isinstance(turnover, (int, float))
    assert reserved is None or isinstance(reserved, (int, float))
    assert duration is None or isinstance(duration, (int, float))
    held_lo, held_hi = portfolio["held_hours_lo"], portfolio["held_hours_hi"]
    assert held_lo is None or isinstance(held_lo, (int, float))
    assert held_hi is None or isinstance(held_hi, (int, float))
    actual_change = final - initial
    residual = actual_change - net
    tolerance = max(ABS_TOLERANCE, REL_TOLERANCE * max(1, abs(initial), abs(final), fsum(abs(r.trade.net_pnl) for r in rows)))
    if not isfinite(residual) or abs(residual) > tolerance:
        raise DiagnosticIntegrityError("diagnostic portfolio accounting does not reconcile")
    peak_slots, peak_margin = _reservation_peak(rows)
    portfolio.update({
        "observation_window_ms": window_ms, "initial_equity_usdt": initial,
        "slot_utilization_pct": None if duration is None else 100 * duration / (result.config.max_positions * window_hours),
        "average_reserved_margin_usdt": _ratio(reserved, window_hours),
        "peak_reserved_margin_usdt": peak_margin,
        "reserved_margin_vs_initial_equity_pct": _ratio(None if reserved is None else 100 * reserved, initial * window_hours),
        "time_in_market_pct_lo": _percentage(_union_duration(rows, upper=False), window_ms),
        "time_in_market_pct_hi": _percentage(_union_duration(rows, upper=True), window_ms),
        "average_concurrent_exposure_lo": _ratio(held_lo, window_hours),
        "average_concurrent_exposure_hi": _ratio(held_hi, window_hours),
        "turnover_over_initial_equity": _ratio(turnover, initial),
        "peak_occupied_slots": peak_slots,
    })
    status = "partial" if reasons else "complete"
    sorted_reasons = tuple(sorted(reasons))
    summary = {
        "schema_version": 1, "status": status, "reasons": sorted_reasons, "policy": dict(POLICY),
        "support": portfolio["support"],
        "opportunities": {
            "emitted": result.signals, "filled": len(rows), "unfilled": sum(result.skipped.values()),
            "rejected_at_signal": recorder.rejected_at_signal, "rejected_at_fill": recorder.rejected_at_fill,
            "discarded_pending": recorder.discarded_pending, "skip_reasons": result.skipped,
            "venue_cancellations": None, "actual_latency_ms": None,
        },
        "portfolio": portfolio,
        "reconciliation": {
            "status": "verified", "initial_equity_usdt": initial, "final_equity_usdt": final,
            "equity_change_usdt": actual_change, "total_trade_net_usdt": net, "residual_usdt": residual,
            "tolerance_usdt": tolerance,
        },
        "groups": _summary_groups(rows, result.config.timeframe, portfolio),
    }
    return ReplayDiagnostics(status, sorted_reasons, rows, summary)

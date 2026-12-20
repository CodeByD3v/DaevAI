"""
Deterministic bar-replay backtester (Phase 3).

How a bar is processed (this is the whole fill model, so it is spelled out):

* Time moves one bar at a time across all symbols. A strategy sees a bar only
  after it has closed, and an intent it returns is filled at the **next** bar's
  open of that symbol -- never at the bar that produced it, so there is no
  look-ahead.
* Entries are market orders: fill = next open moved against us by ``slippage``,
  plus the taker fee.
* Inside a bar the order of events is unknown, so the engine is pessimistic:
  - a gap through the stop at the open fills at the open (worse than the stop);
  - if the bar's range touches both the stop and the target, the STOP is taken;
  - a take-profit is a limit order: it fills at the target price (never better, even
    if the bar opens beyond it), no slippage, maker fee, and (by default) only if price
    trades PAST the target, not merely touches it.
* Stops, expiries, and the end-of-data close are taker fills with slippage.
* Liquidation uses isolated margin = notional / leverage. Explicit trade-price
  compatibility keeps the nearest adverse barrier and historical sizing.
  Mark mode uses admitted mark OHLC for liquidation, trade OHLC for stop and
  target, known opening conditions first, and trade prices as execution proxies.
  The existing isolated loss cap includes fees and funding.
* Funding is charged at each settlement the position is held through, at the
  stored rate where one exists and at an assumed rate elsewhere (counted in the
  result, so a report can say how much was assumed).
* One position per symbol, at most ``max_positions`` at once. When several
  intents compete for the same bar, they are ranked by confidence, then by a
  fixed hash of (symbol, time) -- deterministic, and not biased toward symbols
  that sort first alphabetically.
* Data gaps: an intent whose next stored bar is not the adjacent one is dropped (``stale_intent``), never
  filled at a later bar. Open positions are carried across a gap and see its first bar as a gap open.
* The same inputs always give the same result: no randomness, no wall clock.
* Warm-up: with ``trade_from_ms`` set, bars BEFORE that instant are fed to the
  strategy (so its indicators are ready on day one) but nothing is traded, no
  equity is recorded, and intents made on them are discarded. A strategy keeps
  its state between calls, so use a fresh strategy object for every ``run``.
"""

from __future__ import annotations

import heapq
import zlib
from collections import defaultdict
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from itertools import groupby
from math import isfinite
from typing import NamedTuple

from backtest.diagnostics import (
    DiagnosticIntegrityError,
    DiagnosticRecorder,
    ReplayDiagnostics,
)
from backtest.funding import (
    MAX_MARK_FUNDING_CANDIDATES,
    FundingEventLimitError,
    FundingSchedule,
    PriceSource,
    RateSource,
)
from backtest.mark import (
    MarkBar,
    MarkHistory,
    MarkHistoryError,
    _QualifiedMarks,
    executable_windows,
    qualify_marks,
)
from backtest.models import BacktestConfig, BacktestResult, TradeRecord
from risk.engine import RiskLimits, size_position
from shared.models import Direction
from strategy.base import Bar, Strategy, TradeIntent, validate_contiguous_bars
from strategy.validate import validate_entry_prices, validate_trade_intent

_MIN_NOTIONAL = 5.0  # Binance's minimum order value, USDT

TARGET = "TARGET"
STOP = "STOP"
EXPIRED = "EXPIRED"
LIQUIDATED = "LIQUIDATED"
END = "END"


class _Exit(NamedTuple):
    reason: str
    reference: float
    trigger: float
    source: str
    kind: str
    convention: str
    contenders: tuple[str, ...] = ()
    mark_extreme: float | None = None


class _Cash(NamedTuple):
    price: float
    exit_fee: float
    gross: float
    net: float


@dataclass(slots=True)
class _Position:
    symbol: str
    sign: int                  # +1 long, -1 short
    quantity: float
    entry_price: float
    entry_time_ms: int
    stop: float
    target: float | None
    max_bars: int | None
    margin: float
    liq_price: float
    entry_fee: float
    risk_amount: float
    rationale: str
    last_funding_ms: int
    last_close: float
    bars_held: int = 0
    funding_paid: float = 0.0


def _stream(symbol: str, bars: Sequence[Bar]) -> Iterator[tuple[int, str, Bar]]:
    for bar in bars:
        yield bar.open_time_ms, symbol, bar


def funding_qualification(
    schedule: FundingSchedule, trade: Mapping[str, Sequence[Bar]], bar_ms: int, trade_from_ms: int | None,
) -> tuple[dict[str, dict[str, object]], dict[str, str]]:
    """The same coverage decisions are used in intake and replay before strategy callbacks."""
    coverage: dict[str, dict[str, object]] = {}
    excluded: dict[str, str] = {}
    for symbol, bars in sorted(trade.items()):
        first = next((bar for bar in bars if trade_from_ms is None or bar.open_time_ms >= trade_from_ms), None)
        if first is None:
            continue
        report = schedule.coverage(symbol, first.open_time_ms, bars[-1].open_time_ms + bar_ms)
        coverage[symbol] = {
            "supported": report.supported,
            "exact_settlements": report.exact_settlements,
            "known_missing": len(report.known_missing),
            "ambiguous_gaps": len(report.ambiguous),
            "unknown_leading": report.unknown_leading is not None,
            "unknown_trailing": report.unknown_trailing is not None,
            "insufficient_evidence": report.insufficient_evidence,
        }
        if schedule.strict and not report.supported:
            excluded[symbol] = "; ".join(report.reasons())
    return coverage, excluded


class Backtester:
    def __init__(
        self,
        config: BacktestConfig,
        strategy: Strategy,
        funding: FundingSchedule | None = None,
    ) -> None:
        self.config = config
        self.strategy = strategy
        if funding is not None and funding.strict != (config.funding_mode == "strict"):
            raise ValueError(
                f"funding_mode={config.funding_mode!r} disagrees with FundingSchedule(strict={funding.strict})"
            )
        self.funding = funding or FundingSchedule(
            config.assumed_funding_8h, config.funding_interval_ms, strict=config.funding_mode == "strict",
        )
        self._limits = RiskLimits(
            risk_per_trade=config.risk_per_trade, leverage=config.leverage,
            max_positions=config.max_positions, min_notional=_MIN_NOTIONAL,
        )
        self._reset()

    def _reset(self) -> None:
        self._balance = self.config.initial_equity
        self._positions: dict[str, _Position] = {}
        self._pending: dict[str, TradeIntent] = {}
        self._trades: list[TradeRecord] = []
        self._skipped: dict[str, int] = defaultdict(int)
        self._signals = 0
        self._funding_actual = 0
        self._funding_assumed = 0
        self._funding_actual_amount = 0.0
        self._funding_assumed_amount = 0.0
        self._funding_counts = {s.value: 0 for s in RateSource}
        self._funding_amounts = {s.value: 0.0 for s in RateSource}
        self._funding_price_counts = {s.value: 0 for s in PriceSource}
        self._funding_price_amounts = {s.value: 0.0 for s in PriceSource}
        self._funding_coverage: dict[str, dict[str, object]] = {}
        self._funding_excluded: dict[str, str] = {}
        self._data_gaps = 0
        self._last_open: dict[str, int] = {}
        self._held_slots = 0        # positions that exit during this bar but were open at its open
        self._held_margin = 0.0
        self._diagnostics: DiagnosticRecorder | None = None
        self._diagnostic_failure: str | None = None

    def _capture(self, observe: Callable[..., None], *args: object, **kwargs: object) -> None:
        try:
            observe(*args, **kwargs)
        except DiagnosticIntegrityError:
            self._diagnostics = None
            self._diagnostic_failure = "reconciliation_failed"
        except Exception:  # noqa: BLE001 - optional callback boundary
            # Optional evidence cannot affect the selected financial path.
            self._diagnostics = None
            self._diagnostic_failure = "capture_failed"

    # ── public ──────────────────────────────────────────────────────────────

    def run(
        self, bars_by_symbol: Mapping[str, Sequence[Bar]], trade_from_ms: int | None = None,
        *, mark_history: MarkHistory | None = None, capture_diagnostics: bool = False,
    ) -> BacktestResult:
        """Run legacy trade replay or a structurally verified in-memory synthetic mark fixture."""
        if self.config.liquidation_source == "trade":
            if mark_history is not None:
                raise ValueError("trade compatibility does not consume mark history")
            return self._run(bars_by_symbol, trade_from_ms, capture_diagnostics=capture_diagnostics)
        if type(mark_history) is not MarkHistory or mark_history.timeframe != self.config.timeframe:
            raise ValueError("mark replay requires raw MarkHistory for the configured timeframe")
        if trade_from_ms is not None and trade_from_ms != mark_history.start_ms:
            raise ValueError("trade_from_ms disagrees with the mark window")
        closed = mark_history.closed_through_ms if mark_history.closed_through_ms is not None else mark_history.end_ms
        windows = executable_windows(
            self.config.timeframe, mark_history.start_ms, mark_history.end_ms, closed, sorted(bars_by_symbol),
        )
        # Freeze caller-owned mutable sequences before consuming any strategy callbacks.
        trade = {symbol: tuple(bars) for symbol, bars in bars_by_symbol.items()}
        marks = qualify_marks(self.config.timeframe, windows, trade, mark_history.bars, require_native_prices=True)
        return self._run(trade, mark_history.start_ms, marks, "engineering_only",
                         capture_diagnostics=capture_diagnostics)

    def _run(
        self, bars_by_symbol: Mapping[str, Sequence[Bar]], trade_from_ms: int | None,
        marks: _QualifiedMarks | None = None, input_classification: str = "legacy_comparison_only",
        *,
        funding_scope: tuple[dict[str, dict[str, object]], dict[str, str]] | None = None,
        capture_diagnostics: bool = False,
    ) -> BacktestResult:
        cfg = self.config
        bar_ms = cfg.bar_ms
        if marks is not None:
            try:
                self.funding.validate_mark_replay(bar_ms)
            except ValueError as exc:
                raise MarkHistoryError("funding_history_unavailable", str(exc)) from exc
        for symbol, bars in bars_by_symbol.items():
            validate_contiguous_bars(bars, bar_ms, symbol=symbol)
        self._reset()
        if capture_diagnostics:
            try:
                self._diagnostics = DiagnosticRecorder(bar_ms)
            except Exception:  # noqa: BLE001 - optional recorder construction
                self._diagnostic_failure = "capture_failed"
        requested = len(bars_by_symbol)
        if marks is not None:
            bars_by_symbol = {symbol: bars_by_symbol[symbol] for symbol in marks.bars}
        mark_admitted = len(bars_by_symbol)
        self._funding_coverage, self._funding_excluded = (
            funding_scope if funding_scope is not None
            else funding_qualification(self.funding, bars_by_symbol, bar_ms, trade_from_ms)
        )
        bars_by_symbol = {
            sym: bars for sym, bars in bars_by_symbol.items() if sym not in self._funding_excluded
        }
        insufficient = ""
        if not requested:
            insufficient = "no symbols were supplied"
        elif marks is not None and not mark_admitted:
            insufficient = "no symbols have sufficient executable-window mark coverage"
        elif not bars_by_symbol:
            insufficient = (
                f"all {requested} symbol(s) were excluded in strict funding mode "
                "(settlement evidence not supported); nothing was replayed"
            )
        equity_curve: list[tuple[int, float]] = []
        total_bars = 0
        warmup_bars = 0

        streams = [_stream(sym, bars_by_symbol[sym]) for sym in sorted(bars_by_symbol)]
        merged = heapq.merge(*streams, key=lambda item: (item[0], item[1]))

        first = True
        for t, group in groupby(merged, key=lambda item: item[0]):
            items = [(sym, bar) for _, sym, bar in group]
            if trade_from_ms is not None and t < trade_from_ms:
                for sym, bar in items:  # warm-up: update indicators only
                    self.strategy.on_bar(sym, bar)
                warmup_bars += len(items)
                continue
            total_bars += len(items)
            bar_end = t + bar_ms
            if first:
                equity_curve.append((t, cfg.initial_equity))
                first = False
            for sym, bar in items:
                previous = self._last_open.get(sym)
                if previous is not None and t - previous != bar_ms:
                    self._data_gaps += 1
                    # An order decided before a hole in the data is stale once the next bar is not the
                    # adjacent one: it would fill at a price from hours later. Drop it instead.
                    if self._pending.pop(sym, None) is not None:
                        self._skipped["stale_intent"] += 1
                        if self._diagnostics is not None:
                            self._capture(self._diagnostics.discard, sym)
                self._last_open[sym] = t

            if marks is None:
                self._trade_bar(items, t, bar_end)
            elif self._positions or self._pending:
                self._mark_bar(items, t, bar_end, marks)
            # C. let strategies see the closed bar and decide
            for sym, bar in items:
                intent = self.strategy.on_bar(sym, bar)
                if intent is None:
                    continue
                self._signals += 1
                if sym in self._positions or sym in self._pending:
                    self._skipped["position_open"] += 1
                    if self._diagnostics is not None:
                        self._capture(self._diagnostics.reject_signal)
                else:
                    reason = validate_trade_intent(
                        intent.direction, bar.close, intent.stop_loss, intent.take_profit, intent.max_bars,
                    )
                    if reason is not None:
                        self._skipped[reason] += 1
                        if self._diagnostics is not None:
                            self._capture(self._diagnostics.reject_signal)
                    else:
                        self._pending[sym] = intent
                        if self._diagnostics is not None:
                            self._capture(self._diagnostics.queue, sym, bar)
            equity_curve.append((bar_end, self._equity()))

        # End of data: close what is left at the last close; drop unfilled intents.
        for pos in list(self._positions.values()):
            end = self._last_open[pos.symbol] + bar_ms
            event = self._close_event(END, pos.last_close) if marks is not None else None
            self._close(pos, pos.last_close, bar_end_ms=end, reason=END, event=event)
        for sym in self._pending:
            self._skipped["no_next_bar"] += 1
            if self._diagnostics is not None:
                self._capture(self._diagnostics.discard, sym)
        if equity_curve:
            equity_curve[-1] = (equity_curve[-1][0], self._balance)

        result = BacktestResult(
            config=cfg,
            strategy_name=getattr(self.strategy, "name", type(self.strategy).__name__),
            trades=self._trades,
            equity_curve=equity_curve,
            signals=self._signals,
            skipped=dict(self._skipped),
            funding_actual=self._funding_actual,
            funding_assumed=self._funding_assumed,
            funding_actual_amount=self._funding_actual_amount,
            funding_assumed_amount=self._funding_assumed_amount,
            funding_counts=dict(self._funding_counts),
            funding_amounts=dict(self._funding_amounts),
            funding_price_counts=dict(self._funding_price_counts),
            funding_price_amounts=dict(self._funding_price_amounts),
            funding_coverage=dict(self._funding_coverage),
            funding_excluded=dict(self._funding_excluded),
            replayed_symbols=sorted(bars_by_symbol),
            insufficient_data=insufficient,
            data_gaps=self._data_gaps,
            symbols=len(bars_by_symbol),
            bars=total_bars,
            warmup_bars=warmup_bars,
            mark_coverage=marks.coverage if marks is not None else {},
            mark_excluded=marks.excluded if marks is not None else {},
            input_classification=input_classification,
        )
        if self._diagnostic_failure is not None:
            result.diagnostics = ReplayDiagnostics("unavailable", (self._diagnostic_failure,))
        elif self._diagnostics is not None:
            try:
                common_grid = len({series[0].open_time_ms % bar_ms for series in bars_by_symbol.values() if series}) <= 1
                result.diagnostics = self._diagnostics.finish(result, common_grid=common_grid)
            except DiagnosticIntegrityError:
                self._diagnostics = None
                result.diagnostics = ReplayDiagnostics("unavailable", ("reconciliation_failed",))
            except Exception:  # noqa: BLE001 - optional aggregation boundary
                self._diagnostics = None
                result.diagnostics = ReplayDiagnostics("unavailable", ("aggregation_failed",))
        return result

    # ── helpers ─────────────────────────────────────────────────────────────

    def _trade_bar(self, items: list[tuple[str, Bar]], t: int, bar_end: int) -> None:
        carried = {sym: pos.margin for sym, pos in self._positions.items()}
        for sym, bar in items:
            pos = self._positions.get(sym)
            if pos is not None:
                self._process(pos, bar, bar_end, entry_bar=False)
        self._held_slots = sum(1 for sym in carried if sym not in self._positions)
        self._held_margin = sum(m for sym, m in carried.items() if sym not in self._positions)
        self._fill_entries(items, t, bar_end)

    def _mark_bar(self, items: list[tuple[str, Bar]], t: int, end: int, marks: _QualifiedMarks) -> None:
        sizing_equity = self._balance
        carried: list[tuple[_Position, Bar, MarkBar, _Exit | None]] = []
        margin = 0.0
        for symbol, bar in items:
            pos = self._positions.get(symbol)
            if pos is None:
                continue
            if pos.last_funding_ms != t:
                raise MarkHistoryError("mark_input_integrity_error", f"{symbol}: opening funding cutoff mismatch")
            mark = marks.at(symbol, t, end - t)
            hit = self._mark_exit(pos, bar, mark, at_open=True)
            value = min(self._unrealized(pos, pos.last_close), self._unrealized(pos, bar.open))
            if hit is not None:
                cash = self._exit_cash(pos, hit.reference, hit.reason)
                value = min(value, cash.gross - cash.exit_fee)
            sizing_equity += value
            margin += pos.margin
            carried.append((pos, bar, mark, hit))
        if len(carried) != len(self._positions):
            raise MarkHistoryError("mark_input_integrity_error", "a carried position has no trade opening observation")

        opened: list[tuple[_Position, Bar, MarkBar, _Exit | None]] = []
        for symbol, bar, intent in self._rank_entries(items, t):
            del self._pending[symbol]
            if symbol in self._positions:
                self._skipped["position_open"] += 1
                if self._diagnostics is not None:
                    self._capture(self._diagnostics.discard, symbol, at_fill=True)
                continue
            mark = marks.at(symbol, t, end - t)
            pos = self._open(symbol, bar, intent, t, sizing=(sizing_equity, margin))
            if pos is None:
                if self._diagnostics is not None:
                    self._capture(self._diagnostics.discard, symbol, at_fill=True)
                continue
            hit = self._mark_liquidation(pos, bar, mark, at_open=True)
            adverse = min(0.0, self._unrealized(pos, bar.open))
            if hit is not None:
                cash = self._exit_cash(pos, hit.reference, hit.reason)
                adverse = min(adverse, cash.gross - cash.exit_fee)
            sizing_equity += adverse - pos.entry_fee
            margin += pos.margin
            opened.append((pos, bar, mark, hit))

        # Entries above keep every carry and accepted fill reserved, even with a known exit.
        batch = carried + opened
        for pos, bar, _, hit in batch:
            pos.bars_held += 1
            if hit is not None:
                self._close(pos, hit.reference, bar_end_ms=end, reason=hit.reason, event=hit,
                            diagnostic_bar=bar, diagnostic_open=True)
        for pos, bar, mark, hit in batch:
            if hit is not None:
                continue
            pos.last_close = bar.close
            # All intrabar candidates share this existing cutoff; do not charge per candidate.
            self._charge_funding(pos, end, bar.close)
            pos.last_funding_ms = end
            event = self._mark_exit(pos, bar, mark, at_open=False)
            if event is None and pos.max_bars is not None and pos.bars_held >= pos.max_bars:
                event = self._close_event(EXPIRED, bar.close)
            if event is not None:
                self._close(pos, event.reference, bar_end_ms=end, reason=event.reason, event=event,
                            diagnostic_bar=bar)
            elif self._diagnostics is not None:
                self._capture(self._diagnostics.hold, pos.symbol, bar)

    def _slipped(self, price: float, sign_of_trade: int) -> float:
        """Price moved against the trader by slippage. ``sign_of_trade`` is +1 for a buy fill, -1 for a sell."""
        return price * (1.0 + sign_of_trade * self.config.slippage)

    def _equity(self) -> float:
        total = self._balance
        for pos in self._positions.values():
            total += pos.sign * (pos.last_close - pos.entry_price) * pos.quantity
        return total

    @staticmethod
    def _unrealized(pos: _Position, price: float) -> float:
        return pos.sign * (price - pos.entry_price) * pos.quantity

    def _used_margin(self) -> float:
        return sum(p.margin for p in self._positions.values())

    # ── entries ─────────────────────────────────────────────────────────────

    def _rank_entries(self, items: list[tuple[str, Bar]], t: int) -> list[tuple[str, Bar, TradeIntent]]:
        candidates = [(sym, bar, self._pending[sym]) for sym, bar in items if sym in self._pending]
        candidates.sort(key=lambda c: (-c[2].confidence, zlib.crc32(f"{c[0]}:{t}".encode())))
        return candidates

    def _fill_entries(self, items: list[tuple[str, Bar]], t: int, bar_end: int) -> None:
        opened: list[tuple[_Position, Bar]] = []
        for sym, bar, intent in self._rank_entries(items, t):
            del self._pending[sym]
            pos = self._open(sym, bar, intent, t)
            if pos is not None:
                opened.append((pos, bar))
            elif self._diagnostics is not None:
                self._capture(self._diagnostics.discard, sym, at_fill=True)
        # Every entry of this bar is open at the bar's open, so each keeps its slot (and its margin)
        # until all of them are in. Exits inside the entry bar are processed only afterwards; otherwise
        # a position that stops out in its own bar would free a slot for the next intent of that bar.
        for pos, bar in opened:
            self._process(pos, bar, bar_end, entry_bar=True)

    def _open(
        self, sym: str, bar: Bar, intent: TradeIntent, t: int, *, sizing: tuple[float, float] | None = None,
    ) -> _Position | None:
        cfg = self.config
        if len(self._positions) + self._held_slots >= cfg.max_positions:
            self._skipped["max_positions"] += 1
            return None
        reason = validate_trade_intent(intent.direction, bar.open, intent.stop_loss, intent.take_profit, intent.max_bars)
        if reason is not None:
            self._skipped[reason] += 1
            return None
        sign = 1 if intent.direction is Direction.LONG else -1
        entry = self._slipped(float(bar.open), sign)
        stop = float(intent.stop_loss)
        target = None if intent.take_profit is None else float(intent.take_profit)
        reason = validate_entry_prices(intent.direction, entry, stop, target)
        if reason is not None:
            self._skipped[reason] += 1
            return None
        stop_distance = sign * (entry - stop)

        equity, margin_used = sizing if sizing is not None else (self._equity(), self._used_margin() + self._held_margin)
        sized = size_position(equity, margin_used, entry, stop_distance, self._limits)
        if sized is None:
            self._skipped["no_margin"] += 1
            return None
        quantity, risk_amount, notional = sized.quantity, sized.risk_amount, sized.notional

        margin = notional / cfg.leverage
        liq = entry * (1.0 - sign * (1.0 / cfg.leverage - cfg.maintenance_margin))
        fee = cfg.taker_fee * notional
        if sizing is not None and not all(map(isfinite, (quantity, risk_amount, notional, margin, fee))):
            raise MarkHistoryError("mark_input_integrity_error", f"{sym}: non-finite entry economics")
        self._balance -= fee
        pos = _Position(
            symbol=sym, sign=sign, quantity=quantity, entry_price=entry, entry_time_ms=t,
            stop=stop, target=target, max_bars=intent.max_bars,
            margin=margin, liq_price=liq, entry_fee=fee, risk_amount=risk_amount,
            rationale=intent.rationale, last_funding_ms=t, last_close=entry,
        )
        self._positions[sym] = pos
        if self._diagnostics is not None:
            self._capture(self._diagnostics.fill, sym, bar, sign, entry, stop, target, pos.max_bars, margin, fee, liq)
        return pos

    # ── one bar for one open position ───────────────────────────────────────

    def _process(self, pos: _Position, bar: Bar, bar_end: int, *, entry_bar: bool) -> None:
        pos.last_close = bar.close
        pos.bars_held += 1

        hit = self._exit_level(pos, bar, entry_bar)
        # Funding for every settlement held through. The exit instant inside a bar is unknown, so a
        # settlement up to the bar's end is charged even when the position exits this bar. The one
        # known exit instant is a gap-open fill (the bar's open): nothing after it is charged.
        cutoff = bar_end - self.config.bar_ms if hit is not None and hit[2] else bar_end
        self._charge_funding(pos, cutoff, bar.close)
        pos.last_funding_ms = bar_end

        if hit is not None:
            price, reason, gap_open = hit
            self._close(pos, price, bar_end_ms=bar_end, reason=reason, diagnostic_bar=bar, diagnostic_open=gap_open)
            return
        if pos.max_bars is not None and pos.bars_held >= pos.max_bars:
            self._close(pos, bar.close, bar_end_ms=bar_end, reason=EXPIRED, diagnostic_bar=bar)
        elif self._diagnostics is not None:
            self._capture(self._diagnostics.hold, pos.symbol, bar)

    def _charge_funding(self, pos: _Position, cutoff_ms: int, bar_close: float) -> None:
        mark_mode = self.config.liquidation_source == "mark"
        try:
            if mark_mode:
                events = self.funding.events(
                    pos.symbol, pos.last_funding_ms, cutoff_ms, max_candidates=MAX_MARK_FUNDING_CANDIDATES,
                )
            else:
                events = self.funding.events(pos.symbol, pos.last_funding_ms, cutoff_ms)
        except FundingEventLimitError as exc:
            raise MarkHistoryError("funding_history_unavailable", str(exc)) from exc
        for event in events:
            exact_price = event.mark_price is not None
            price = event.mark_price if event.mark_price is not None else bar_close
            charge = pos.sign * event.rate * pos.quantity * price
            if mark_mode and not isfinite(charge):
                raise MarkHistoryError("funding_history_unavailable", f"{pos.symbol}: non-finite funding cash")
            self._balance -= charge
            pos.funding_paid += charge
            self._funding_counts[event.source.value] += 1
            self._funding_amounts[event.source.value] += charge
            price_source = PriceSource.SETTLEMENT_MARK if exact_price else PriceSource.ESTIMATED_BAR_CLOSE
            price_key = price_source.value
            self._funding_price_counts[price_key] += 1
            self._funding_price_amounts[price_key] += charge
            if event.source is RateSource.ASSUMED:
                self._funding_assumed += 1
                self._funding_assumed_amount += charge
            else:
                self._funding_actual += 1
                self._funding_actual_amount += charge
            if self._diagnostics is not None:
                self._capture(self._diagnostics.fund, pos.symbol, event.source, price_source, charge)

    def _exit_level(self, pos: _Position, bar: Bar, entry_bar: bool) -> tuple[float, str, bool] | None:
        """(raw price, reason, filled_at_open) if the bar triggers an exit, with pessimistic ordering."""
        cfg = self.config
        s = pos.sign
        # The nearer of the stop and the liquidation price triggers first.
        level = max(pos.stop, pos.liq_price) if s > 0 else min(pos.stop, pos.liq_price)
        liquidated = pos.liq_price >= pos.stop if s > 0 else pos.liq_price <= pos.stop
        reason = LIQUIDATED if liquidated else STOP

        if not entry_bar:
            # A gap at the open fills at the open (the stop level is no longer available).
            if s * (bar.open - level) <= 0:
                return bar.open, reason, True
            if pos.target is not None and s * (bar.open - pos.target) >= 0:
                # A resting limit order fills at its own price even when the market opens beyond it;
                # no credit is taken for the better open (conservative, and what the paper exchange does).
                return pos.target, TARGET, True
        if s * (bar.low if s > 0 else bar.high) - s * level <= 0:
            return level, reason, False
        if pos.target is not None:
            reached = bar.high if s > 0 else bar.low
            through = s * (reached - pos.target)
            if through > 0 or (through == 0 and not cfg.target_must_trade_through):
                return pos.target, TARGET, False
        return None

    @staticmethod
    def _close_event(reason: str, price: float) -> _Exit:
        return _Exit(reason, price, price, "trade", "bar_close", "trade_close")

    @staticmethod
    def _mark_liquidation(pos: _Position, bar: Bar, mark: MarkBar, *, at_open: bool) -> _Exit | None:
        mark_price = mark.open if at_open else mark.low if pos.sign > 0 else mark.high
        if pos.sign * (mark_price - pos.liq_price) > 0:
            return None
        if at_open:
            return _Exit(LIQUIDATED, bar.open, mark.open, "mark", "open_observation", "simulated_trade_open_proxy")
        adverse_trade = bar.low if pos.sign > 0 else bar.high
        return _Exit(
            LIQUIDATED, adverse_trade, pos.liq_price, "mark", "intrabar_barrier",
            "simulated_adverse_trade_extreme_proxy", mark_extreme=mark_price,
        )

    def _mark_exit(self, pos: _Position, bar: Bar, mark: MarkBar, *, at_open: bool) -> _Exit | None:
        liquidation = self._mark_liquidation(pos, bar, mark, at_open=at_open)
        kind = "open_observation" if at_open else "intrabar_barrier"
        adverse_trade = bar.open if at_open else bar.low if pos.sign > 0 else bar.high
        stop = None
        if pos.sign * (adverse_trade - pos.stop) <= 0:
            if at_open:
                stop = _Exit(STOP, bar.open, bar.open, "trade", kind, "trade_open")
            else:
                stop = _Exit(STOP, pos.stop, pos.stop, "trade", kind, "trade_stop")
        target = None
        if pos.target is not None:
            favorable = bar.open if at_open else bar.high if pos.sign > 0 else bar.low
            signed = pos.sign * (favorable - pos.target)
            if signed > 0 or (signed == 0 and (at_open or not self.config.target_must_trade_through)):
                target = _Exit(TARGET, pos.target, favorable if at_open else pos.target, "trade", kind, "trade_limit")
        candidates = [hit for hit in (liquidation, stop, target) if hit is not None]
        if len(candidates) <= 1:
            return candidates[0] if candidates else None
        eligible = candidates if at_open or target is None else candidates[:-1]
        chosen = min(eligible, key=lambda hit: self._exit_cash(pos, hit.reference, hit.reason).net)
        return chosen._replace(contenders=tuple(hit.reason for hit in candidates))

    # ── exits ───────────────────────────────────────────────────────────────

    def _exit_cash(self, pos: _Position, raw_price: float, reason: str, *, fee_scale: float = 1.0) -> _Cash:
        """Pure cash simulation shared by comparisons, actual booking and liquidation diagnostics."""
        cfg = self.config
        if reason == TARGET:
            price, fee = raw_price, cfg.maker_fee * pos.quantity * raw_price
        elif reason == LIQUIDATED:
            price, fee = raw_price, cfg.liquidation_fee * fee_scale * pos.quantity * raw_price
        else:
            price = self._slipped(raw_price, -pos.sign)
            fee = cfg.taker_fee * pos.quantity * price
        gross = pos.sign * (price - pos.entry_price) * pos.quantity
        fees = pos.entry_fee + fee
        net = gross - fees - pos.funding_paid
        if reason == LIQUIDATED and net < -pos.margin:
            net = -pos.margin                      # isolated margin: the loss cannot exceed the margin
            gross = net + fees + pos.funding_paid
        if cfg.liquidation_source == "mark" and not all(map(isfinite, (price, fee, gross, net))):
            raise MarkHistoryError("mark_input_integrity_error", f"{pos.symbol}: non-finite exit economics")
        return _Cash(price, fee, gross, net)

    def _close(
        self, pos: _Position, raw_price: float, *, bar_end_ms: int, reason: str, event: _Exit | None = None,
        diagnostic_bar: Bar | None = None, diagnostic_open: bool = False,
    ) -> None:
        price, fee, gross, net = self._exit_cash(pos, raw_price, reason)
        # The entry fee and the funding were already taken from the balance; settle the rest now.
        self._balance += gross - fee
        del self._positions[pos.symbol]
        record = TradeRecord(
            symbol=pos.symbol,
            direction="LONG" if pos.sign > 0 else "SHORT",
            entry_time_ms=pos.entry_time_ms,
            exit_time_ms=bar_end_ms,
            entry_price=pos.entry_price,
            exit_price=price,
            quantity=pos.quantity,
            gross_pnl=gross,
            fees=pos.entry_fee + fee,
            funding=pos.funding_paid,
            net_pnl=net,
            risk_amount=pos.risk_amount,
            r_multiple=net / pos.risk_amount if pos.risk_amount > 0 else 0.0,
            bars_held=pos.bars_held,
            exit_reason=reason,
            rationale=pos.rationale,
            liquidation_source=self.config.liquidation_source,
        )
        if event is not None:
            opened = event.kind == "open_observation"
            inferred = event.kind == "intrabar_barrier"
            bar_open = bar_end_ms - self.config.bar_ms
            record = replace(
                record,
                trigger_source=event.source,
                trigger_kind=event.kind,
                trigger_price=event.trigger,
                execution_reference=event.reference,
                execution_convention=event.convention,
                exit_boundary_ms=bar_open if opened else None if inferred else bar_end_ms,
                exit_interval_start_ms=bar_open if inferred else None,
                exit_interval_end_ms=bar_end_ms if inferred else None,
                competing_exits=event.contenders,
                confirming_mark_extreme=event.mark_extreme,
            )
            if reason == LIQUIDATED:
                movement = self._unrealized(pos, price)
                stressed = min(price, event.trigger) if pos.sign > 0 else max(price, event.trigger)
                record = replace(
                    record,
                    mark_to_trade_delta=price - event.trigger,
                    mark_to_trade_bps=(price - event.trigger) / event.trigger * 10_000,
                    proxy_price_pnl=movement,
                    positive_proxy_price_pnl=movement > 0,
                    positive_simulated_liquidation_net=net > 0,
                    stress_price=stressed,
                    stress_price_only_net=self._exit_cash(pos, stressed, LIQUIDATED).net,
                    stress_cost_only_net=self._exit_cash(pos, price, LIQUIDATED, fee_scale=1.5).net,
                    stress_joint_net=self._exit_cash(pos, stressed, LIQUIDATED, fee_scale=1.5).net,
                )
        self._trades.append(record)
        if self._diagnostics is not None:
            self._capture(self._diagnostics.close, record, raw_price, fee, diagnostic_bar, diagnostic_open)

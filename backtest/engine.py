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
* Liquidation: isolated margin = notional / leverage. If the bar reaches the
  liquidation price before the stop (a stop wider than the margin allows), the
  position is liquidated: the loss is capped at the margin, plus a liquidation
  fee. Liquidation is checked against LAST price highs/lows here; Binance
  liquidates on MARK price, which needs the mark-price candles (not used yet;
  see docs/BACKTESTING.md).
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
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from itertools import groupby

from backtest.funding import FundingSchedule, PriceSource, RateSource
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

    # ── public ──────────────────────────────────────────────────────────────

    def run(
        self, bars_by_symbol: Mapping[str, Sequence[Bar]], trade_from_ms: int | None = None,
    ) -> BacktestResult:
        cfg = self.config
        for symbol, bars in bars_by_symbol.items():
            validate_contiguous_bars(bars, cfg.bar_ms, symbol=symbol)
        self._reset()
        requested = len(bars_by_symbol)
        bars_by_symbol = self._assess_funding_coverage(bars_by_symbol, trade_from_ms)
        insufficient = ""
        if not requested:
            insufficient = "no symbols were supplied"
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
            bar_end = t + cfg.bar_ms
            if first:
                equity_curve.append((t, cfg.initial_equity))
                first = False
            for sym, bar in items:
                previous = self._last_open.get(sym)
                if previous is not None and t - previous != cfg.bar_ms:
                    self._data_gaps += 1
                    # An order decided before a hole in the data is stale once the next bar is not the
                    # adjacent one: it would fill at a price from hours later. Drop it instead.
                    if self._pending.pop(sym, None) is not None:
                        self._skipped["stale_intent"] += 1
                self._last_open[sym] = t

            # A. positions that were already open before this bar
            carried = {sym: pos.margin for sym, pos in self._positions.items()}
            for sym, bar in items:
                pos = self._positions.get(sym)
                if pos is not None:
                    self._process(pos, bar, bar_end, entry_bar=False)
            # This bar's entries are made at its open, when every carried position was still open, so a
            # position that exits later in the bar still holds its slot and its margin for them.
            self._held_slots = sum(1 for sym in carried if sym not in self._positions)
            self._held_margin = sum(m for sym, m in carried.items() if sym not in self._positions)
            # B. entries from intents made on each symbol's previous bar
            self._fill_entries(items, t, bar_end)
            # C. let strategies see the closed bar and decide
            for sym, bar in items:
                intent = self.strategy.on_bar(sym, bar)
                if intent is None:
                    continue
                self._signals += 1
                if sym in self._positions or sym in self._pending:
                    self._skipped["position_open"] += 1
                else:
                    reason = validate_trade_intent(
                        intent.direction, bar.close, intent.stop_loss, intent.take_profit, intent.max_bars,
                    )
                    if reason is not None:
                        self._skipped[reason] += 1
                    else:
                        self._pending[sym] = intent
            equity_curve.append((bar_end, self._equity()))

        # End of data: close what is left at the last close; drop unfilled intents.
        for pos in list(self._positions.values()):
            self._close(pos, pos.last_close, bar_end_ms=self._last_open[pos.symbol] + cfg.bar_ms, reason=END)
        for _ in self._pending:
            self._skipped["no_next_bar"] += 1
        if equity_curve:
            equity_curve[-1] = (equity_curve[-1][0], self._balance)

        return BacktestResult(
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
        )

    # ── helpers ─────────────────────────────────────────────────────────────

    def _assess_funding_coverage(
        self, bars_by_symbol: Mapping[str, Sequence[Bar]], trade_from_ms: int | None,
    ) -> Mapping[str, Sequence[Bar]]:
        """Record per-symbol settlement coverage over each symbol's traded span. In strict mode a symbol
        whose coverage is not supported by exact-settlement evidence is excluded from the run."""
        kept: dict[str, Sequence[Bar]] = {}
        for symbol in sorted(bars_by_symbol):
            bars = bars_by_symbol[symbol]
            traded = [b for b in bars if trade_from_ms is None or b.open_time_ms >= trade_from_ms]
            if not traded:
                kept[symbol] = bars
                continue
            report = self.funding.coverage(symbol, traded[0].open_time_ms, traded[-1].open_time_ms + self.config.bar_ms)
            self._funding_coverage[symbol] = {
                "supported": report.supported,
                "exact_settlements": report.exact_settlements,
                "known_missing": len(report.known_missing),
                "ambiguous_gaps": len(report.ambiguous),
                "unknown_leading": report.unknown_leading is not None,
                "unknown_trailing": report.unknown_trailing is not None,
                "insufficient_evidence": report.insufficient_evidence,
            }
            if self.funding.strict and not report.supported:
                self._funding_excluded[symbol] = "; ".join(report.reasons())
                continue
            kept[symbol] = bars
        return kept

    def _slipped(self, price: float, sign_of_trade: int) -> float:
        """Price moved against the trader by slippage. ``sign_of_trade`` is +1 for a buy fill, -1 for a sell."""
        return price * (1.0 + sign_of_trade * self.config.slippage)

    def _equity(self) -> float:
        total = self._balance
        for pos in self._positions.values():
            total += pos.sign * (pos.last_close - pos.entry_price) * pos.quantity
        return total

    def _used_margin(self) -> float:
        return sum(p.margin for p in self._positions.values())

    # ── entries ─────────────────────────────────────────────────────────────

    def _fill_entries(self, items: list[tuple[str, Bar]], t: int, bar_end: int) -> None:
        candidates = [(sym, bar, self._pending[sym]) for sym, bar in items if sym in self._pending]
        if not candidates:
            return
        candidates.sort(key=lambda c: (-c[2].confidence, zlib.crc32(f"{c[0]}:{t}".encode())))
        opened: list[tuple[_Position, Bar]] = []
        for sym, bar, intent in candidates:
            del self._pending[sym]
            pos = self._open(sym, bar, intent, t, bar_end)
            if pos is not None:
                opened.append((pos, bar))
        # Every entry of this bar is open at the bar's open, so each keeps its slot (and its margin)
        # until all of them are in. Exits inside the entry bar are processed only afterwards; otherwise
        # a position that stops out in its own bar would free a slot for the next intent of that bar.
        for pos, bar in opened:
            self._process(pos, bar, bar_end, entry_bar=True)

    def _open(self, sym: str, bar: Bar, intent: TradeIntent, t: int, bar_end: int) -> _Position | None:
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

        sized = size_position(
            self._equity(), self._used_margin() + self._held_margin, entry, stop_distance, self._limits,
        )
        if sized is None:
            self._skipped["no_margin"] += 1
            return None
        quantity, risk_amount, notional = sized.quantity, sized.risk_amount, sized.notional

        margin = notional / cfg.leverage
        liq = entry * (1.0 - sign * (1.0 / cfg.leverage - cfg.maintenance_margin))
        fee = cfg.taker_fee * notional
        self._balance -= fee
        pos = _Position(
            symbol=sym, sign=sign, quantity=quantity, entry_price=entry, entry_time_ms=t,
            stop=stop, target=target, max_bars=intent.max_bars,
            margin=margin, liq_price=liq, entry_fee=fee, risk_amount=risk_amount,
            rationale=intent.rationale, last_funding_ms=t, last_close=entry,
        )
        self._positions[sym] = pos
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
            price, reason, _gap_open = hit
            self._close(pos, price, bar_end_ms=bar_end, reason=reason)
            return
        if pos.max_bars is not None and pos.bars_held >= pos.max_bars:
            self._close(pos, bar.close, bar_end_ms=bar_end, reason=EXPIRED)

    def _charge_funding(self, pos: _Position, cutoff_ms: int, bar_close: float) -> None:
        for event in self.funding.events(pos.symbol, pos.last_funding_ms, cutoff_ms):
            exact_price = event.mark_price is not None
            price = event.mark_price if event.mark_price is not None else bar_close
            charge = pos.sign * event.rate * pos.quantity * price
            self._balance -= charge
            pos.funding_paid += charge
            self._funding_counts[event.source.value] += 1
            self._funding_amounts[event.source.value] += charge
            price_key = (PriceSource.SETTLEMENT_MARK if exact_price else PriceSource.ESTIMATED_BAR_CLOSE).value
            self._funding_price_counts[price_key] += 1
            self._funding_price_amounts[price_key] += charge
            if event.source is RateSource.ASSUMED:
                self._funding_assumed += 1
                self._funding_assumed_amount += charge
            else:
                self._funding_actual += 1
                self._funding_actual_amount += charge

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

    # ── exits ───────────────────────────────────────────────────────────────

    def _close(self, pos: _Position, raw_price: float, *, bar_end_ms: int, reason: str) -> None:
        """Close ``pos`` at ``raw_price``. Taker exits (stop, expiry, end of data) pay slippage and the
        taker fee; a target is a maker fill; a liquidation pays the liquidation fee and no slippage."""
        cfg = self.config
        if reason == TARGET:
            price, fee = raw_price, cfg.maker_fee * pos.quantity * raw_price
        elif reason == LIQUIDATED:
            price, fee = raw_price, cfg.liquidation_fee * pos.quantity * raw_price
        else:
            price = self._slipped(raw_price, -pos.sign)
            fee = cfg.taker_fee * pos.quantity * price
        gross = pos.sign * (price - pos.entry_price) * pos.quantity
        fees = pos.entry_fee + fee
        net = gross - fees - pos.funding_paid
        if reason == LIQUIDATED and net < -pos.margin:
            net = -pos.margin                      # isolated margin: the loss cannot exceed the margin
            gross = net + fees + pos.funding_paid
        # The entry fee and the funding were already taken from the balance; settle the rest now.
        self._balance += gross - fee
        del self._positions[pos.symbol]
        self._trades.append(TradeRecord(
            symbol=pos.symbol,
            direction="LONG" if pos.sign > 0 else "SHORT",
            entry_time_ms=pos.entry_time_ms,
            exit_time_ms=bar_end_ms,
            entry_price=pos.entry_price,
            exit_price=price,
            quantity=pos.quantity,
            gross_pnl=gross,
            fees=fees,
            funding=pos.funding_paid,
            net_pnl=net,
            risk_amount=pos.risk_amount,
            r_multiple=net / pos.risk_amount if pos.risk_amount > 0 else 0.0,
            bars_held=pos.bars_held,
            exit_reason=reason,
            rationale=pos.rationale,
        ))

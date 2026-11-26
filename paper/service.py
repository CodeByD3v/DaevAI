"""
Paper trading service: the Strategy -> Risk -> Execution chain, driven by live closed candles.

    CandleClosedEvent (strategy timeframe)
        -> Strategy.on_bar            (strategy/base.py: the same contract the backtester uses)
        -> signal recorded            (SignalStore: entry reference, stop, target, expiry)
        -> RiskEngine.assess          (risk/engine.py: sizing shared with the backtester)
        -> Exchange.place_order       (execution/base.py: PaperExchange here, the live exchange later)
        <- OrderFilled / PositionClosed events
        -> outcome recorded           (verification_source = paper_exchange)

Nothing here knows the exchange is fake except the constructor argument, which is the point of the
exit criterion in docs/ROADMAP.md Phase 4.

Timing matches the backtester: a signal is made on a CLOSED bar and the order is sent immediately, so
it fills at the first price after the latency, i.e. at about the next bar's open. A position is closed
at the close of its ``max_bars``-th bar after entry (EXPIRED) by a market order.

Restart safety: the ledger (and each position's bookkeeping, kept in ``LedgerPosition.meta``) is saved
by the exchange, so after a restart ``start()`` rebuilds what the service was tracking and carries on.
Strategy indicator state is rebuilt by ``warm_up`` from stored candles.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Awaitable, Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from core.events import EventBus
from core.health import HealthStatus
from core.logging import get_logger
from execution.base import EXPIRED, REJECTED
from execution.events import OrderFailedEvent, OrderFilledEvent, PositionClosedEvent
from market.events import (
    CandleClosedEvent,
    CandleProvenance,
    CandleQuality,
    SymbolsRefreshedEvent,
)
from paper.exchange import PaperExchange
from paper.store import (
    SIGNAL_LOST,
    SIGNAL_ORDERED,
    SIGNAL_REJECTED,
    SIGNAL_SKIPPED,
    SOURCE_PAPER,
    OutcomeRow,
    SignalRow,
    SignalStore,
)
from risk.engine import RiskEngine
from shared.models import Order, Symbol
from strategy.base import Bar, Strategy

log = get_logger(__name__)

_BAR_MS = {"1m": 60_000, "5m": 300_000, "15m": 900_000, "1h": 3_600_000, "4h": 14_400_000}


@dataclass(slots=True)
class _Tracked:
    signal_id: str
    max_bars: int | None
    bars_held: int = 0
    filled: bool = False
    closing: bool = False


def _round_to_tick(price: Decimal, tick: Decimal) -> Decimal:
    if tick <= 0:
        return price
    return (price / tick).to_integral_value(rounding=ROUND_HALF_UP) * tick


class PaperTradingService:
    name = "paper_trading"

    def __init__(
        self,
        event_bus: EventBus,
        exchange: PaperExchange,
        strategy: Strategy,
        risk: RiskEngine,
        store: SignalStore,
        *,
        timeframe: str = "1h",
        symbols: Collection[str] | None = None,
        id_factory: Callable[[], str] | None = None,
        clock_ms: Callable[[], int] | None = None,
        warmup_loader: Callable[[], Awaitable[Mapping[str, Sequence[Bar]]]] | None = None,
    ) -> None:
        if timeframe not in _BAR_MS:
            raise ValueError(f"unsupported timeframe {timeframe!r}")
        self._bus = event_bus
        self._exchange = exchange
        self._strategy = strategy
        self._risk = risk
        self._store = store
        self._timeframe = timeframe
        self._bar_ms = _BAR_MS[timeframe]
        self._allowed: frozenset[str] | None = None if symbols is None else frozenset(symbols)
        self._new_id = id_factory or (lambda: uuid.uuid4().hex)
        self._clock = clock_ms or (lambda: int(time.time() * 1000))
        self._specs: dict[str, Symbol] = {}
        self._tracked: dict[str, _Tracked] = {}
        self._last_bar_open_ms: dict[str, int] = {}
        self._warmup_loader = warmup_loader
        self._started = False
        self.counts: dict[str, int] = {}

    # ── Service lifecycle ───────────────────────────────────────────────────

    async def start(self) -> None:
        await self._exchange.restore()
        for sym, pos in self._exchange.ledger.positions.items():
            meta = pos.meta
            self._tracked[sym] = _Tracked(
                signal_id=str(meta.get("signal_id", pos.tag)), max_bars=meta.get("max_bars"),
                bars_held=int(meta.get("bars_held", 0)), filled=True,
            )
        # Orders that were still pending when the process stopped are gone; mark their signals so the
        # candle resolver can still judge them (otherwise they would sit at ORDERED forever).
        live_ids = {t.signal_id for t in self._tracked.values()}
        for sig in await self._store.ordered_unresolved():
            if sig.signal_id not in live_ids:
                await self._store.update_signal_status(sig.signal_id, SIGNAL_LOST, "lost_on_restart")
                self._count("lost_on_restart")
        if self._warmup_loader is not None:
            # Done here, before the market service starts, so no live bar meets cold indicators.
            self.warm_up(await self._warmup_loader())
        self._exchange.attach(self._bus)
        self._bus.subscribe(SymbolsRefreshedEvent, self.on_symbols)
        self._bus.subscribe(CandleClosedEvent, self.on_candle)
        self._bus.subscribe(OrderFilledEvent, self.on_fill)
        self._bus.subscribe(OrderFailedEvent, self.on_order_failed)
        self._bus.subscribe(PositionClosedEvent, self.on_position_closed)
        self._started = True
        log.info("paper_trading.started", timeframe=self._timeframe, restored_positions=len(self._tracked))

    async def stop(self) -> None:
        self._started = False

    async def health(self) -> HealthStatus:
        ok = self._started and self._exchange.persist_ok
        detail = f"{len(self._tracked)} tracked" + ("" if self._exchange.persist_ok else "; state save failing")
        return HealthStatus(name=self.name, healthy=ok, detail=detail)

    async def ready(self) -> bool:
        return self._started

    def warm_up(self, bars_by_symbol: Mapping[str, Sequence[Bar]]) -> None:
        """Warm indicators from the trailing contiguous verified bar run."""
        for symbol, bars in bars_by_symbol.items():
            if not bars:
                continue
            ordered = sorted(bars, key=lambda bar: bar.open_time_ms)
            trailing = [ordered[-1]]
            for bar in reversed(ordered[:-1]):
                if trailing[0].open_time_ms - bar.open_time_ms != self._bar_ms:
                    break
                trailing.insert(0, bar)
            for bar in trailing:
                self._strategy.on_bar(symbol, bar)
            self._last_bar_open_ms[symbol] = trailing[-1].open_time_ms

    # ── event handlers ──────────────────────────────────────────────────────

    def restrict_to(self, names: frozenset[str]) -> None:
        """Trade only these symbols, on top of any symbols given at construction."""
        self._allowed = names if self._allowed is None else self._allowed & names
        log.info("paper_trading.universe", symbols=len(self._allowed))

    async def on_symbols(self, event: SymbolsRefreshedEvent) -> None:
        for s in event.symbols:
            if s.is_active:
                self._specs[s.name] = s

    async def on_candle(self, event: CandleClosedEvent) -> None:
        if event.timeframe != self._timeframe:
            return
        if event.quality is not CandleQuality.COMPLETE:
            self._count("rejected_data_quality")
            log.warning("paper_trading.candle_rejected", symbol=event.symbol, timeframe=event.timeframe,
                        open_time_ms=event.open_time_ms, quality=event.quality.value,
                        expected_count=event.expected_count, received_count=event.received_count)
            return
        symbol = event.symbol.strip().upper()
        previous_open = self._last_bar_open_ms.get(symbol)
        if previous_open is not None and event.open_time_ms <= previous_open:
            self._count("ignored_duplicate_or_late_bar")
            log.warning("paper_trading.duplicate_or_late_bar", symbol=symbol, timeframe=event.timeframe,
                        open_time_ms=event.open_time_ms, last_processed_open_ms=previous_open)
            return
        self._last_bar_open_ms[symbol] = event.open_time_ms
        bar = Bar(
            event.open_time_ms, float(event.open), float(event.high), float(event.low), float(event.close),
            float(event.volume),
            None if event.taker_buy_volume is None else float(event.taker_buy_volume),
        )
        recovered = event.recovered or event.provenance in (
            CandleProvenance.RECOVERED, CandleProvenance.REST_BACKFILL,
        )
        await self._count_bar(symbol, event.open_time_ms, close_if_due=not recovered)
        if recovered:
            intent = self._strategy.on_bar(symbol, bar)
            if intent is not None:
                self._count("recovered_intents_discarded")
                log.info(
                    "paper_trading.recovered_intent_discarded",
                    symbol=symbol,
                    timeframe=event.timeframe,
                    open_time_ms=event.open_time_ms,
                )
            return
        if self._allowed is not None and symbol not in self._allowed:
            return
        intent = self._strategy.on_bar(symbol, bar)
        if intent is None:
            return
        await self._act_on_intent(symbol, bar, intent)

    async def on_fill(self, event: OrderFilledEvent) -> None:
        if event.reduce_only:
            return
        tr = self._tracked.get(event.symbol)
        if tr is None or tr.signal_id != event.order_id or tr.filled:
            return
        tr.filled = True
        await self._remember(event.symbol)

    async def on_order_failed(self, event: OrderFailedEvent) -> None:
        tr = self._tracked.get(event.symbol)
        if tr is not None and tr.signal_id == event.order_id and not tr.filled:
            del self._tracked[event.symbol]
            await self._store.update_signal_status(event.order_id, SIGNAL_REJECTED, event.reason)
            self._count("rejected_by_exchange")

    async def on_position_closed(self, event: PositionClosedEvent) -> None:
        self._tracked.pop(event.symbol, None)
        risk = event.quantity * abs(event.entry_price - event.stop_loss) if event.stop_loss is not None else None
        r_multiple = float(event.net_pnl / risk) if risk else None
        await self._store.upsert_outcome(OutcomeRow(
            signal_id=event.tag, outcome=event.reason, entry_price=event.entry_price, entry_ms=event.opened_at_ms,
            exit_price=event.exit_price, exit_ms=event.timestamp_ms, net_pnl=event.net_pnl, r_multiple=r_multiple,
            fees=event.fees, funding=event.funding, verification_source=SOURCE_PAPER, resolved_ms=self._clock(),
        ))
        self._count("outcomes")

    # ── the chain ───────────────────────────────────────────────────────────

    async def _count_bar(self, symbol: str, bar_open_ms: int, *, close_if_due: bool = True) -> None:
        tr = self._tracked.get(symbol)
        if tr is None or not tr.filled or tr.closing:
            return
        pos = self._exchange.ledger.positions.get(symbol)
        if pos is None or bar_open_ms + self._bar_ms <= pos.opened_at_ms:
            return          # this bar closed before the entry filled
        tr.bars_held += 1
        if close_if_due and tr.max_bars is not None and tr.bars_held >= tr.max_bars:
            tr.closing = True
            await self._exchange.close_position(symbol, f"{tr.signal_id}:{EXPIRED}", EXPIRED)
        await self._remember(symbol)

    async def _act_on_intent(self, symbol: str, bar: Bar, intent: Any) -> None:
        signal_id = self._new_id()
        created_ms = bar.open_time_ms + self._bar_ms
        ref = Decimal(str(bar.close))
        spec = self._specs.get(symbol)
        tick = spec.tick_size if spec else Decimal(0)
        stop = _round_to_tick(Decimal(str(intent.stop_loss)), tick)
        target = None if intent.take_profit is None else _round_to_tick(Decimal(str(intent.take_profit)), tick)
        row = SignalRow(
            signal_id=signal_id, symbol=symbol, timeframe=self._timeframe, strategy_name=self._strategy.name,
            direction=intent.direction.value, created_ms=created_ms, ref_price=ref, stop_loss=stop,
            take_profit=target, max_bars=intent.max_bars,
            expiry_ms=None if intent.max_bars is None else created_ms + intent.max_bars * self._bar_ms,
            confidence=float(intent.confidence), rationale=intent.rationale[:400],
        )
        await self._store.insert_signal(row)                      # write first, act second
        self._count("signals")

        if symbol in self._tracked or symbol in self._exchange.ledger.positions:
            await self._store.update_signal_status(signal_id, SIGNAL_SKIPPED, "position_open")
            self._count("skipped_position_open")
            return
        if spec is None:
            await self._store.update_signal_status(signal_id, SIGNAL_REJECTED, "no_symbol_spec")
            self._count("rejected_no_spec")
            return

        portfolio = await self._exchange.get_portfolio()
        verdict = self._risk.assess(
            direction=intent.direction, ref_price=ref, stop_loss=float(stop),
            take_profit=None if target is None else float(target), portfolio=portfolio,
            lot_size=spec.lot_size, symbol_has_position=False,
            pending_entries=self._exchange.pending_entry_count(),
        )
        if not verdict.approved:
            await self._store.update_signal_status(signal_id, SIGNAL_REJECTED, verdict.reason)
            self._count(f"rejected_{verdict.reason}")
            return

        self._tracked[symbol] = _Tracked(signal_id=signal_id, max_bars=intent.max_bars)
        ack = await self._exchange.place_order(Order(
            order_id=signal_id, symbol=symbol, direction=intent.direction, quantity=verdict.quantity,
            order_type="MARKET", leverage=verdict.leverage, stop_loss=stop, take_profit=target,
        ))
        if ack.status == REJECTED:
            self._tracked.pop(symbol, None)                       # on_order_failed already recorded why
            return
        await self._store.update_signal_status(signal_id, SIGNAL_ORDERED)
        self._count("orders")

    async def _remember(self, symbol: str) -> None:
        """Keep the per-position bookkeeping in the ledger so a restart can rebuild it."""
        tr = self._tracked.get(symbol)
        pos = self._exchange.ledger.positions.get(symbol)
        if tr is None or pos is None:
            return
        pos.meta.update(signal_id=tr.signal_id, max_bars=tr.max_bars, bars_held=tr.bars_held)
        await self._exchange.persist()

    def _count(self, key: str) -> None:
        self.counts[key] = self.counts.get(key, 0) + 1

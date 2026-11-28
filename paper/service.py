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
    MarkPriceUpdateEvent,
    SymbolEntryReadinessEvent,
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
    last_accounted_bar_open_ms: int | None = None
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
        max_entry_age_ms: int = 120_000,
        expiry_mark_max_age_ms: int = 15_000,
        require_market_entry_readiness: bool = False,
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
        self._max_entry_age_ms = max(1, max_entry_age_ms)
        self._expiry_mark_max_age_ms = max(1, expiry_mark_max_age_ms)
        self._require_market_entry_readiness = require_market_entry_readiness
        self._specs: dict[str, Symbol] = {}
        self._tracked: dict[str, _Tracked] = {}
        self._last_strategy_bar_open_ms: dict[str, int] = {}
        self._strategy_contiguous_bars: dict[str, int] = {}
        self._strategy_degraded: set[str] = set()
        self._strategy_unrebuildable: set[str] = set()
        self._expiry_degraded: set[str] = set()
        self._entry_readiness_blocked: dict[str, str] = {}
        self._entry_ready_symbols: set[str] = set()
        self._warmup_loader = warmup_loader
        self._started = False
        self.counts: dict[str, int] = {}

    # ── Service lifecycle ───────────────────────────────────────────────────

    async def start(self) -> None:
        await self._exchange.restore()
        for sym, pos in self._exchange.ledger.positions.items():
            meta = pos.meta
            last_accounted = meta.get("last_accounted_bar_open_ms")
            self._tracked[sym] = _Tracked(
                signal_id=str(meta.get("signal_id", pos.tag)), max_bars=meta.get("max_bars"),
                bars_held=int(meta.get("bars_held", 0)),
                last_accounted_bar_open_ms=last_accounted if isinstance(last_accounted, int) else None,
                filled=True,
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
        # Legacy positions only stored a count, not the candle identities that
        # made up that count. Start their cursor at the latest warmup/closed
        # bar rather than replaying old bars and double-counting them. The
        # mark-clock expiry check below reconciles any offline overrun.
        legacy_cursor_symbols: list[str] = []
        latest_closed_open = (self._clock() // self._bar_ms) * self._bar_ms - self._bar_ms
        for symbol, tracked in self._tracked.items():
            if tracked.last_accounted_bar_open_ms is None:
                tracked.last_accounted_bar_open_ms = max(
                    latest_closed_open, self._last_strategy_bar_open_ms.get(symbol, latest_closed_open),
                )
                legacy_cursor_symbols.append(symbol)
        for symbol in legacy_cursor_symbols:
            await self._remember(symbol)
        self._exchange.attach(self._bus)
        self._bus.subscribe(SymbolsRefreshedEvent, self.on_symbols)
        self._bus.subscribe(CandleClosedEvent, self.on_candle)
        self._bus.subscribe(MarkPriceUpdateEvent, self.on_mark_price)
        self._bus.subscribe(SymbolEntryReadinessEvent, self.on_entry_readiness)
        self._bus.subscribe(OrderFilledEvent, self.on_fill)
        self._bus.subscribe(OrderFailedEvent, self.on_order_failed)
        self._bus.subscribe(PositionClosedEvent, self.on_position_closed)
        self._started = True
        log.info("paper_trading.started", timeframe=self._timeframe, restored_positions=len(self._tracked))

    async def stop(self) -> None:
        self._started = False

    async def health(self) -> HealthStatus:
        now_ms = self._clock()
        awaiting_metadata = self._exchange.orders_awaiting_metadata()
        unprotected = [
            symbol for symbol in self._exchange.ledger.positions
            if (mark_ms := self._exchange.mark_timestamp_ms(symbol)) is None
            or not 0 <= now_ms - mark_ms <= self._expiry_mark_max_age_ms
        ]
        for symbol, tracked in self._tracked.items():
            pos = self._exchange.ledger.positions.get(symbol)
            if pos is None or tracked.max_bars is None or tracked.closing:
                self._expiry_degraded.discard(symbol)
                continue
            due_ms = pos.opened_at_ms + tracked.max_bars * self._bar_ms
            mark_ms = self._exchange.mark_timestamp_ms(symbol)
            if now_ms >= due_ms and (
                mark_ms is None or mark_ms < due_ms or now_ms - mark_ms > self._expiry_mark_max_age_ms
            ):
                self._expiry_degraded.add(symbol)
        ok = (
            self._started
            and self._exchange.persist_ok
            and not self._strategy_degraded
            and not self._expiry_degraded
            and not awaiting_metadata
            and not unprotected
            and not (self._require_market_entry_readiness and self._entry_readiness_blocked)
        )
        details = [f"{len(self._tracked)} tracked"]
        if unprotected:
            details.append("position protection awaiting current marks: " + ",".join(sorted(unprotected)[:5]))
        if not self._exchange.persist_ok:
            details.append("state save failing")
        if self._strategy_degraded:
            details.append(f"strategy continuity/warmup pending: {len(self._strategy_degraded)} symbols")
        if self._expiry_degraded:
            details.append(f"expiry awaiting a fresh post-deadline mark: {','.join(sorted(self._expiry_degraded)[:5])}")
        if awaiting_metadata:
            details.append("orders awaiting symbol specifications: " + ",".join(sorted(awaiting_metadata)[:5]))
        if self._require_market_entry_readiness and self._entry_readiness_blocked:
            blocked = sorted(self._entry_readiness_blocked.items())[:5]
            details.append(
                "new-entry readiness pending: "
                + ",".join(f"{symbol} ({reason})" for symbol, reason in blocked)
            )
        detail = "; ".join(details)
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
            self._last_strategy_bar_open_ms[symbol] = trailing[-1].open_time_ms
            self._strategy_contiguous_bars[symbol] = len(trailing)
            if len(trailing) >= self._strategy_warmup_bars:
                self._strategy_degraded.discard(symbol)
            else:
                self._strategy_degraded.add(symbol)
        if self._allowed is not None:
            for symbol in self._allowed - bars_by_symbol.keys():
                self._strategy_degraded.add(symbol)

    # ── event handlers ──────────────────────────────────────────────────────

    def priority_symbols(self) -> tuple[str, ...] | None:
        """Symbols startup candle recovery should serve first: held positions, then the eligible universe.

        None means no universe restriction is set, so there is no subset to prioritise.
        """
        if self._allowed is None:
            return None
        held = sorted(self._exchange.ledger.positions)
        return tuple(dict.fromkeys([*held, *sorted(self._allowed)]))

    def restrict_to(self, names: frozenset[str]) -> None:
        """Trade only these symbols, on top of any symbols given at construction."""
        self._allowed = names if self._allowed is None else self._allowed & names
        log.info("paper_trading.universe", symbols=len(self._allowed))

    async def on_symbols(self, event: SymbolsRefreshedEvent) -> None:
        for s in event.symbols:
            if s.is_active:
                self._specs[s.name] = s

    async def on_entry_readiness(self, event: SymbolEntryReadinessEvent) -> None:
        """Apply MarketService's per-symbol startup gate to new entries only."""
        symbol = event.symbol.strip().upper()
        if event.ready:
            self._entry_ready_symbols.add(symbol)
            self._entry_readiness_blocked.pop(symbol, None)
        else:
            self._entry_ready_symbols.discard(symbol)
            self._entry_readiness_blocked[symbol] = event.reason
        log.info(
            "paper_trading.entry_readiness",
            symbol=symbol,
            ready=event.ready,
            reason=event.reason,
            recovery_status=event.recovery_status,
        )

    async def on_candle(self, event: CandleClosedEvent) -> None:
        if event.timeframe != self._timeframe:
            return
        symbol = event.symbol.strip().upper()
        await self._count_bar(symbol, event.open_time_ms)
        if event.quality is not CandleQuality.COMPLETE:
            self._count("rejected_data_quality")
            log.warning("paper_trading.candle_rejected", symbol=event.symbol, timeframe=event.timeframe,
                        open_time_ms=event.open_time_ms, quality=event.quality.value,
                        expected_count=event.expected_count, received_count=event.received_count)
            if self._is_allowed(symbol):
                previous = self._last_strategy_bar_open_ms.get(symbol)
                if previous is None or event.open_time_ms > previous:
                    self._invalidate_strategy(symbol, "non_complete_candle")
            return
        if not self._is_allowed(symbol):
            return
        previous_open = self._last_strategy_bar_open_ms.get(symbol)
        if previous_open is not None and event.open_time_ms <= previous_open:
            self._count("ignored_duplicate_or_late_bar")
            log.warning("paper_trading.duplicate_or_late_bar", symbol=symbol, timeframe=event.timeframe,
                        open_time_ms=event.open_time_ms, last_processed_open_ms=previous_open)
            return
        continuity_lost = previous_open is not None and event.open_time_ms - previous_open != self._bar_ms
        if continuity_lost:
            self._invalidate_strategy(symbol, "time_series_gap")
        current_run = self._strategy_contiguous_bars.get(symbol, 0) + 1
        self._strategy_contiguous_bars[symbol] = current_run
        self._last_strategy_bar_open_ms[symbol] = event.open_time_ms
        bar = Bar(
            event.open_time_ms, float(event.open), float(event.high), float(event.low), float(event.close),
            float(event.volume),
            None if event.taker_buy_volume is None else float(event.taker_buy_volume),
        )
        recovered = event.recovered or event.provenance in (
            CandleProvenance.RECOVERED, CandleProvenance.REST_BACKFILL,
        )
        intent = None
        can_rebuild = symbol not in self._strategy_unrebuildable
        if can_rebuild:
            intent = self._strategy.on_bar(symbol, bar)
        eligible = can_rebuild and current_run >= self._strategy_warmup_bars
        was_degraded = symbol in self._strategy_degraded
        if eligible:
            self._strategy_degraded.discard(symbol)
            if was_degraded:
                self._count("strategy_continuity_restored")
        else:
            self._strategy_degraded.add(symbol)
        if recovered:
            if intent is not None:
                self._count("recovered_intents_discarded")
                log.info(
                    "paper_trading.recovered_intent_discarded",
                    symbol=symbol,
                    timeframe=event.timeframe,
                    open_time_ms=event.open_time_ms,
                )
            return
        if not eligible:
            if intent is not None:
                self._count("strategy_warmup_intents_discarded")
            return
        age_ms = self._clock() - (event.open_time_ms + self._bar_ms)
        if age_ms < 0 or age_ms > self._max_entry_age_ms:
            self._count("stale_complete_events")
            if intent is not None:
                self._count("stale_complete_intents_discarded")
                log.info("paper_trading.stale_intent_discarded", symbol=symbol, timeframe=event.timeframe,
                         open_time_ms=event.open_time_ms, age_ms=age_ms,
                         max_entry_age_ms=self._max_entry_age_ms)
            return
        if intent is None:
            return
        if self._require_market_entry_readiness and symbol not in self._entry_ready_symbols:
            self._count("startup_entry_gate_intents_discarded")
            log.info(
                "paper_trading.startup_entry_gate_intent_discarded",
                symbol=symbol,
                timeframe=event.timeframe,
                open_time_ms=event.open_time_ms,
                reason=self._entry_readiness_blocked.get(symbol, "market_readiness_unknown"),
            )
            return
        await self._act_on_intent(symbol, bar, intent)

    @property
    def _strategy_warmup_bars(self) -> int:
        return max(1, int(getattr(self._strategy, "warmup_bars", 1)))

    def _is_allowed(self, symbol: str) -> bool:
        return self._allowed is None or symbol in self._allowed

    def _invalidate_strategy(self, symbol: str, reason: str) -> None:
        reset = getattr(self._strategy, "reset", None)
        if callable(reset):
            reset(symbol)
            self._strategy_contiguous_bars[symbol] = 0
        else:
            # A strategy with no reset hook cannot safely resume after a gap.
            self._strategy_unrebuildable.add(symbol)
        newly_degraded = symbol not in self._strategy_degraded
        self._strategy_degraded.add(symbol)
        if newly_degraded:
            self._count("strategy_continuity_lost")
        log.warning("paper_trading.strategy_continuity_lost", symbol=symbol, reason=reason,
                    reset_supported=callable(reset))

    async def on_mark_price(self, event: MarkPriceUpdateEvent) -> None:
        symbol = event.symbol.strip().upper()
        tracked = self._tracked.get(symbol)
        pos = self._exchange.ledger.positions.get(symbol)
        if tracked is None or pos is None or tracked.max_bars is None or tracked.closing:
            return
        due_ms = pos.opened_at_ms + tracked.max_bars * self._bar_ms
        now_ms = self._clock()
        age_ms = now_ms - event.timestamp_ms
        is_fresh = event.mark_price > 0 and 0 <= age_ms <= self._expiry_mark_max_age_ms
        if not is_fresh or event.timestamp_ms < due_ms:
            if now_ms >= due_ms:
                self._expiry_degraded.add(symbol)
                self._count("expiry_waiting_fresh_mark")
            return
        self._expiry_degraded.discard(symbol)
        tracked.closing = True
        self._count("expiry_closed_on_mark")
        log.info("paper_trading.expiry_reconciled_on_mark", symbol=symbol, signal_id=tracked.signal_id,
                 due_ms=due_ms, mark_ms=event.timestamp_ms)
        await self._exchange.close_position(symbol, f"{tracked.signal_id}:{EXPIRED}", EXPIRED)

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

    async def _count_bar(self, symbol: str, bar_open_ms: int) -> None:
        tr = self._tracked.get(symbol)
        if tr is None or not tr.filled or tr.closing:
            return
        if tr.last_accounted_bar_open_ms is not None and bar_open_ms <= tr.last_accounted_bar_open_ms:
            return
        pos = self._exchange.ledger.positions.get(symbol)
        if pos is None or bar_open_ms + self._bar_ms <= pos.opened_at_ms:
            return          # this bar closed before the entry filled
        tr.last_accounted_bar_open_ms = bar_open_ms
        tr.bars_held += 1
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
        pos.meta.update(signal_id=tr.signal_id, max_bars=tr.max_bars, bars_held=tr.bars_held,
                        last_accounted_bar_open_ms=tr.last_accounted_bar_open_ms)
        await self._exchange.persist()

    def _count(self, key: str) -> None:
        self.counts[key] = self.counts.get(key, 0) + 1

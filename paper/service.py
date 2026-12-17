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
it fills at the first price after the latency, i.e. at about the next bar's open.

Expiry (EXPIRED) is driven by mark prices, not by candle counting. The deadline is
``opened_at_ms + max_bars * bar_ms``. ``on_mark_price`` starts expiry only for a positive mark that is
fresh (age 0..``PAPER_EXPIRY_MARK_MAX_AGE_SECONDS``) and stamped at or after the deadline; if the deadline has
passed without such a mark the symbol is reported as expiry-degraded and the position stays open. Starting
expiry submits a reduce-only market close through ``PaperExchange.close_position``; it does not execute at
the triggering mark. Five things are distinct: trigger time (the mark's timestamp), order submission time
(the service clock), eligibility (submission + ``latency_ms``), fill time and the executed price. The close
fills on the first later mark at or after eligibility (``process_price`` -> ``_fill_order``), at that mark
moved adversely by the configured slippage and rounded to the instrument tick size, with the taker fee.
Missing instrument metadata defers the fill (the order stays pending), and a persistence failure does not
block this reduce-only exit. Held bars are still counted on closed candles for bookkeeping, but counting
never closes a position. The historical backtester uses different expiry semantics (it expires at the close
of the Nth processed bar), so paper and backtest holding times and exit prices are not equivalent.

Restart safety: the ledger (and each position's bookkeeping, kept in ``LedgerPosition.meta``) is saved
by the exchange, so after a restart ``start()`` rebuilds what the service was tracking and carries on.
Strategy indicator state is rebuilt by ``warm_up`` from stored candles.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from collections.abc import Awaitable, Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, DecimalException
from typing import Any

from core.events import EventBus
from core.health import HealthStatus
from core.logging import get_logger
from execution.base import CANCELED, EXPIRED, REJECTED
from execution.events import OrderFailedEvent, OrderFilledEvent, PositionClosedEvent
from market.events import (
    CandleClosedEvent,
    CandleHistoryRepairedEvent,
    CandleProvenance,
    CandleQuality,
    MarkPriceUpdateEvent,
    SymbolEntryReadinessEvent,
    SymbolsRefreshedEvent,
)
from paper.exchange import PaperExchange
from paper.store import (
    SIGNAL_INVALID,
    SIGNAL_LOST,
    SIGNAL_NEW,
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
from strategy.base import Bar, Strategy, TradeIntent
from strategy.validate import is_finite_price, validate_trade_intent

log = get_logger(__name__)

_BAR_MS = {"1m": 60_000, "5m": 300_000, "15m": 900_000, "1h": 3_600_000, "4h": 14_400_000}
_PERSIST_RETRY_INTERVAL_S = 15.0
_PERSIST_RETRY_MAX_INTERVAL_S = 120.0
_PERSIST_RETRY_TIMEOUT_S = 10.0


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
        active_universe: Callable[[Sequence[Symbol]], Collection[str]] | None = None,
        warmup_reload: Callable[[list[str]], Awaitable[Mapping[str, Sequence[Bar]]]] | None = None,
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
        self._configured_symbols = self._allowed
        self._active_universe = active_universe
        if active_universe is not None:
            self._allowed = frozenset()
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
        self._warmup_reload = warmup_reload
        self._reload_task: asyncio.Task[None] | None = None
        self._reload_poll_task: asyncio.Task[None] | None = None
        self._persistence_retry_task: asyncio.Task[None] | None = None
        self._reload_pending: set[str] = set()
        self._reload_after: dict[str, int] = {}
        self._strategy_revision: dict[str, object] = {}
        self._candle_locks: dict[str, asyncio.Lock] = {}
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
        self._bus.subscribe(CandleHistoryRepairedEvent, self.on_history_repaired)
        self._bus.subscribe(MarkPriceUpdateEvent, self.on_mark_price)
        self._bus.subscribe(SymbolEntryReadinessEvent, self.on_entry_readiness)
        self._bus.subscribe(OrderFilledEvent, self.on_fill)
        self._bus.subscribe(OrderFailedEvent, self.on_order_failed)
        self._bus.subscribe(PositionClosedEvent, self.on_position_closed)
        self._started = True
        self._persistence_retry_task = asyncio.create_task(self._poll_persistence(), name="paper-persistence-retry")
        if self._warmup_reload is not None and self._active_universe is not None:
            self._reload_poll_task = asyncio.create_task(self._poll_warmup(), name="paper-warmup-poll")
        log.info("paper_trading.started", timeframe=self._timeframe, restored_positions=len(self._tracked))

    async def stop(self) -> None:
        self._started = False
        tasks = [
            task for task in (self._reload_task, self._reload_poll_task, self._persistence_retry_task)
            if task is not None
        ]
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._reload_task = self._reload_poll_task = None
        self._persistence_retry_task = None
        self._reload_pending.clear()

    async def _poll_persistence(self) -> None:
        delay = _PERSIST_RETRY_INTERVAL_S
        while True:
            await asyncio.sleep(delay)
            pending = await self._exchange.retry_persistence(timeout=_PERSIST_RETRY_TIMEOUT_S)
            delay = min(2 * delay, _PERSIST_RETRY_MAX_INTERVAL_S) if pending else _PERSIST_RETRY_INTERVAL_S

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
            else:
                self._expiry_degraded.discard(symbol)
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
        def sample(symbols: Collection[str]) -> dict[str, Any]:
            return {"count": len(symbols), "symbols": sorted(symbols)[:5]}

        return HealthStatus(name=self.name, healthy=ok, detail=detail, diagnostics={
            "strategy_degradation": sample(self._strategy_degraded),
            "market_readiness": {
                **sample(self._entry_readiness_blocked),
                "reasons": dict(sorted(self._entry_readiness_blocked.items())[:5]),
            },
            "missing_or_stale_marks": sample(unprotected),
            "expiry_degradation": sample(self._expiry_degraded),
            "metadata_dependency": sample(awaiting_metadata),
            "persistence": {
                "failing": not self._exchange.persist_ok,
                "failures": self._exchange.stats.get("persistence_failures", 0),
                **sample(set(self._exchange.ledger.positions) if not self._exchange.persist_ok else set()),
            },
        })

    async def ready(self) -> bool:
        return self._started

    def warm_up(self, bars_by_symbol: Mapping[str, Sequence[Bar]]) -> None:
        """Warm indicators from the trailing contiguous verified bar run."""
        for symbol, bars in bars_by_symbol.items():
            if not bars:
                continue
            trailing = self._trailing_bars(bars)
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

    def _trailing_bars(self, bars: Sequence[Bar]) -> list[Bar]:
        ordered = sorted(bars, key=lambda bar: bar.open_time_ms)
        start = len(ordered) - 1
        while start > 0 and ordered[start].open_time_ms - ordered[start - 1].open_time_ms == self._bar_ms:
            start -= 1
        return ordered[max(0, start):]

    # ── event handlers ──────────────────────────────────────────────────────

    def priority_symbols(self) -> tuple[str, ...] | None:
        """Symbols startup candle recovery should serve first: held positions, then the eligible universe.

        None means no universe restriction is set, so there is no subset to prioritise.
        """
        if self._allowed is None:
            return None
        held = sorted(self._exchange.ledger.positions)
        return tuple(dict.fromkeys([*held, *sorted(self._allowed)]))

    def entry_symbols(self) -> tuple[str, ...] | None:
        """Active entry scope for recovery health, independent of held positions."""
        return None if self._allowed is None else tuple(self._allowed)

    def restrict_to(self, names: frozenset[str]) -> None:
        """Trade only these symbols, on top of any symbols given at construction."""
        self._allowed = names if self._allowed is None else self._allowed & names
        log.info("paper_trading.universe", symbols=len(self._allowed))

    async def on_symbols(self, event: SymbolsRefreshedEvent) -> None:
        for s in event.symbols:
            if s.is_active:
                self._specs[s.name] = s
        if self._active_universe is None:
            return
        active = {s.name for s in event.symbols if s.is_active}
        eligible = active.intersection(self._active_universe(event.symbols))
        if self._configured_symbols is not None:
            eligible.intersection_update(self._configured_symbols)
        previous = self._allowed or frozenset()
        self._allowed = frozenset(eligible)
        reset = getattr(self._strategy, "reset", None)
        for symbol in previous - eligible:
            self._entry_ready_symbols.discard(symbol)
            self._entry_readiness_blocked.pop(symbol, None)
            if callable(reset):
                reset(symbol)
                self._strategy_unrebuildable.discard(symbol)
            elif symbol in self._last_strategy_bar_open_ms:
                self._strategy_unrebuildable.add(symbol)
            self._strategy_degraded.discard(symbol)
            self._strategy_contiguous_bars.pop(symbol, None)
            self._last_strategy_bar_open_ms.pop(symbol, None)
            self._strategy_revision.pop(symbol, None)
            self._reload_pending.discard(symbol)
            self._reload_after.pop(symbol, None)
        self._specs = {s.name: s for s in event.symbols if s.name in eligible}
        for symbol in eligible - previous:
            self._strategy_degraded.add(symbol)
            if self._require_market_entry_readiness:
                self._entry_readiness_blocked[symbol] = "market_readiness_unknown"
            self._queue_reload(symbol, verified=True)
        await self._exchange.cancel_entries_for_removed_symbols(previous - eligible)

    async def on_entry_readiness(self, event: SymbolEntryReadinessEvent) -> None:
        """Apply MarketService's per-symbol startup gate to new entries only."""
        symbol = event.symbol.strip().upper()
        if not self._is_allowed(symbol):
            return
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
        if not self._is_allowed(symbol) and symbol not in self._tracked:
            return
        lock = self._candle_locks.setdefault(symbol, asyncio.Lock())
        async with lock:
            await self._process_candle(symbol, event)

    async def _process_candle(self, symbol: str, event: CandleClosedEvent) -> None:
        await self._count_bar(symbol, event.open_time_ms)
        if self._is_allowed(symbol):
            self._strategy_revision[symbol] = object()
        if event.quality is not CandleQuality.COMPLETE:
            self._count("rejected_data_quality")
            log.warning("paper_trading.candle_rejected", symbol=event.symbol, timeframe=event.timeframe,
                        open_time_ms=event.open_time_ms, quality=event.quality.value,
                        expected_count=event.expected_count, received_count=event.received_count)
            if self._is_allowed(symbol):
                previous = self._last_strategy_bar_open_ms.get(symbol)
                if previous is None or event.open_time_ms > previous:
                    self._invalidate_strategy(symbol, "non_complete_candle")
                    self._queue_reload(symbol)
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
            self._queue_reload(symbol)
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

    async def on_history_repaired(self, event: CandleHistoryRepairedEvent) -> None:
        if event.timeframe == self._timeframe and event.symbol in self._strategy_degraded:
            self._queue_reload(event.symbol, verified=True)

    async def _poll_warmup(self) -> None:
        # Storage batches and operator repairs can commit after the candle
        # handler's first query. Recheck a bounded, least-recently-tried batch.
        while True:
            await asyncio.sleep(60)
            ready = sorted(self._strategy_degraded - self._reload_pending,
                           key=lambda symbol: (self._reload_after.get(symbol, 0), symbol))
            for symbol in ready[:20]:
                self._queue_reload(symbol)

    def _queue_reload(self, symbol: str, *, verified: bool = False) -> None:
        if not self._started or self._warmup_reload is None or not self._is_allowed(symbol):
            return
        if not verified and self._reload_after.get(symbol, 0) > self._clock():
            return
        self._reload_pending.add(symbol)
        if self._reload_task is None or self._reload_task.done():
            self._reload_task = asyncio.create_task(self._reload_history(), name="paper-warmup-reload")

    async def _reload_history(self) -> None:
        loader = self._warmup_reload
        reset = getattr(self._strategy, "reset", None)
        if loader is None or not callable(reset):
            self._reload_pending.clear()
            return
        while self._reload_pending:
            symbols = sorted(self._reload_pending)[:20]
            self._reload_pending.difference_update(symbols)
            revisions = {s: self._strategy_revision.setdefault(s, object()) for s in symbols}
            for symbol in symbols:
                self._reload_after[symbol] = self._clock() + 60_000
            try:
                bars = await asyncio.wait_for(loader(symbols), timeout=10)
            except Exception as exc:  # noqa: BLE001  # a failed read leaves the symbol degraded
                log.warning("paper_trading.warmup_reload_failed", count=len(symbols), error=str(exc)[:200])
                continue
            latest_open = self._clock() // self._bar_ms * self._bar_ms - self._bar_ms
            for symbol in symbols:
                async with self._candle_locks.setdefault(symbol, asyncio.Lock()):
                    if (
                        not self._is_allowed(symbol) or symbol not in self._strategy_degraded
                        or self._strategy_revision.get(symbol) is not revisions[symbol]
                    ):
                        continue
                    trailing = self._trailing_bars(bars.get(symbol, ()))
                    if (
                        len(trailing) < self._strategy_warmup_bars or trailing[-1].open_time_ms != latest_open
                        or self._last_strategy_bar_open_ms.get(symbol, -1) > latest_open
                    ):
                        continue
                    reset(symbol)
                    self._strategy_unrebuildable.discard(symbol)
                    for bar in trailing:
                        self._strategy.on_bar(symbol, bar)
                    self._last_strategy_bar_open_ms[symbol] = latest_open
                    self._strategy_contiguous_bars[symbol] = len(trailing)
                    self._strategy_degraded.discard(symbol)
                    self._count("strategy_warmup_reloaded")
            await asyncio.sleep(0)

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

    async def _act_on_intent(self, symbol: str, bar: Bar, intent: TradeIntent) -> None:
        signal_id = self._new_id()
        created_ms = bar.open_time_ms + self._bar_ms
        spec = self._specs.get(symbol)
        tick = spec.tick_size if spec else Decimal(0)
        reason = validate_trade_intent(intent.direction, bar.close, intent.stop_loss, intent.take_profit, intent.max_bars)

        def log_invalid(rejection: str | None) -> None:
            self._count(f"rejected_{rejection}")
            log.warning("paper_trading.invalid_intent", symbol=symbol, signal_id=signal_id, reason=rejection)

        if reason == "invalid_direction" or not is_finite_price(bar.close) or not is_finite_price(intent.stop_loss):
            log_invalid(reason)
            return
        if (intent.take_profit is not None and not is_finite_price(intent.take_profit)) or (
            intent.max_bars is not None and (
                type(intent.max_bars) is not int or not -2_147_483_648 <= intent.max_bars <= 2_147_483_647
            )
        ):
            log_invalid(reason)
            return
        try:
            ref = Decimal(str(bar.close))
        except (DecimalException, ValueError):
            log_invalid(reason or "invalid_entry")
            return
        try:
            stop = _round_to_tick(Decimal(str(intent.stop_loss)), tick)
        except (DecimalException, ValueError):
            log_invalid(reason or "invalid_stop")
            return
        try:
            target = None if intent.take_profit is None else _round_to_tick(Decimal(str(intent.take_profit)), tick)
        except (DecimalException, ValueError):
            log_invalid(reason or "invalid_target")
            return
        reason = reason or validate_trade_intent(intent.direction, ref, stop, target, intent.max_bars)
        row = SignalRow(
            signal_id=signal_id, symbol=symbol, timeframe=self._timeframe, strategy_name=self._strategy.name,
            direction=intent.direction.value, created_ms=created_ms, ref_price=ref, stop_loss=stop,
            take_profit=target, max_bars=intent.max_bars,
            expiry_ms=None if intent.max_bars is None else created_ms + intent.max_bars * self._bar_ms,
            confidence=float(intent.confidence), rationale=intent.rationale[:400],
            status=SIGNAL_INVALID if reason else SIGNAL_NEW, reason=reason or "",
        )
        await self._store.insert_signal(row)                      # write first, act second
        self._count("signals")
        if reason:
            self._count(f"rejected_{reason}")
            return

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

        if not self._is_allowed(symbol) or (
            self._require_market_entry_readiness and symbol not in self._entry_ready_symbols
        ):
            await self._store.update_signal_status(signal_id, SIGNAL_SKIPPED, "entry_eligibility_changed")
            return
        self._tracked[symbol] = _Tracked(signal_id=signal_id, max_bars=intent.max_bars)
        ack = await self._exchange.place_order(Order(
            order_id=signal_id, symbol=symbol, direction=intent.direction, quantity=verdict.quantity,
            order_type="MARKET", leverage=verdict.leverage, stop_loss=stop, take_profit=target,
        ))
        if ack.status in (CANCELED, REJECTED):
            # Canceling the remainder of a partially filled entry retains its position.
            if ack.filled_quantity > 0:
                await self._store.update_signal_status(signal_id, SIGNAL_ORDERED)
                return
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

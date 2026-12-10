"""
Paper exchange: a fake Binance USDT-M futures account that implements the same ``Exchange``
interface (``execution/base.py``) and publishes the same events (``execution/events.py``) as the
real execution service will, so the Strategy -> Risk -> Execution chain runs against it unmodified.

Price clock: live ``MarkPriceUpdateEvent`` (about every 3 s per symbol from the collector). Binance
liquidates and (with the mark-price working type) triggers stops on mark price, so using it for fills
and triggers is the realistic choice here, and it needs no extra data. All time comes from event
timestamps, except the ``clock_ms`` used to stamp an order when it is placed, which tests replace.

What it simulates
-----------------
* **Latency**: a market order placed at time T becomes eligible at T + ``latency_ms`` and fills on the
  first mark-price update at or after that time. Nothing fills at a price older than the order.
* **Slippage**: market fills move against the trader by ``slippage``; the price is rounded to the
  tick size in the adverse direction.
* **Partial fills**: if ``fill_chunk_notional`` is set, an order fills at most that notional per price
  update and the rest fills on later updates (a crude stand-in for thin liquidity).
* **Fees**: taker fee on market fills and stops, maker fee on take-profit limit fills; a liquidation
  pays the liquidation fee.
* **Protective orders**: the stop and target on an order protect the position. Stop and liquidation
  are taker exits at the triggering mark price (a stop that is gapped through fills at the worse mark
  price, not at the stop); the target is a limit fill at the target price and, by default, only when
  the mark price trades PAST it. Pessimistic order: liquidation/stop are checked before the target.
* **Funding**: charged from consecutive ``FundingRateEvent`` snapshots (see ``on_funding``).
* **Margin**: isolated, via ``portfolio.ledger.Ledger``; orders that the free margin cannot carry are
  rejected.

Known simplifications (documented, not hidden): protective exits fill the whole position at once;
no order-book depth or market impact; a position opened and closed between two funding polls around a
settlement misses that funding charge, and so does any settlement that passes while the service is down;
pending orders are lost on a restart (positions are restored; the service marks the lost signals).
"""

from __future__ import annotations

import asyncio
import time
from collections import defaultdict
from collections.abc import Callable, Collection
from copy import deepcopy
from dataclasses import dataclass, field
from decimal import ROUND_CEILING, ROUND_DOWN, ROUND_FLOOR, Decimal
from typing import Any

from core.events import Event, EventBus, Publisher
from core.logging import get_logger
from execution.base import (
    CANCELED,
    FILLED,
    KILL_SWITCH,
    MANUAL,
    NEW,
    PARTIALLY_FILLED,
    REJECTED,
    STOP,
    TARGET,
)
from execution.events import (
    OrderFailedEvent,
    OrderFilledEvent,
    OrderPlacedEvent,
    PositionClosedEvent,
)
from market.events import FundingRateEvent, MarkPriceUpdateEvent, SymbolsRefreshedEvent
from paper.store import StateStore
from portfolio.ledger import ClosedTrade, Ledger, LedgerPosition
from shared.models import Direction, Execution, Order, Portfolio, Position, Symbol
from strategy.validate import validate_entry_prices

log = get_logger(__name__)

_ZERO = Decimal(0)
_MAX_REMEMBERED_ORDERS = 20_000

@dataclass(frozen=True, slots=True)
class PaperConfig:
    initial_balance: Decimal = Decimal(10000)
    taker_fee: Decimal = Decimal("0.0005")
    maker_fee: Decimal = Decimal("0.0002")
    slippage: Decimal = Decimal("0.0005")
    latency_ms: int = 300
    fill_chunk_notional: Decimal | None = None   # None = every order fills in one piece
    maintenance_margin: Decimal = Decimal("0.005")
    liquidation_fee: Decimal = Decimal("0.005")
    target_must_trade_through: bool = True
    min_notional: Decimal = Decimal(5)
    max_leverage: int = 20
    require_stop: bool = True                    # no position without a protective stop

    def __post_init__(self) -> None:
        if self.initial_balance <= 0 or self.latency_ms < 0 or self.max_leverage < 1:
            raise ValueError("initial_balance must be > 0, latency_ms >= 0, max_leverage >= 1")
        if self.fill_chunk_notional is not None and self.fill_chunk_notional <= 0:
            raise ValueError("fill_chunk_notional must be positive when set")


@dataclass(slots=True)
class _PaperOrder:
    order_id: str
    exchange_id: str
    symbol: str
    direction: Direction            # direction of the POSITION this order opens or closes
    quantity: Decimal
    leverage: int
    stop_loss: Decimal | None
    take_profit: Decimal | None
    reduce_only: bool
    exit_reason: str
    effective_ms: int
    placed_ms: int
    tag: str = ""
    meta: dict[str, Any] = field(default_factory=dict)
    filled: Decimal = _ZERO
    filled_notional: Decimal = _ZERO
    status: str = NEW
    last_ms: int = 0

    def execution(self) -> Execution:
        avg = self.filled_notional / self.filled if self.filled > 0 else None
        return Execution(
            order_id=self.order_id, exchange_order_id=self.exchange_id, symbol=self.symbol, status=self.status,
            filled_quantity=self.filled, avg_fill_price=avg, timestamp_ms=self.last_ms or self.placed_ms,
        )


def _floor_to(value: Decimal, step: Decimal) -> Decimal:
    return (value / step).to_integral_value(rounding=ROUND_DOWN) * step if step > 0 else value


class PaperExchange:
    def __init__(
        self,
        event_bus: Publisher,
        config: PaperConfig | None = None,
        *,
        clock_ms: Callable[[], int] | None = None,
        state_store: StateStore | None = None,
    ) -> None:
        self._bus = event_bus
        self.config = config or PaperConfig()
        self._clock = clock_ms or (lambda: int(time.time() * 1000))
        self._store = state_store
        self.ledger = Ledger(
            self.config.initial_balance, maintenance_margin=self.config.maintenance_margin,
            liquidation_fee=self.config.liquidation_fee,
        )
        self._marks: dict[str, Decimal] = {}
        self._mark_times: dict[str, int] = {}
        self._specs: dict[str, Symbol] = {}
        self._orders: dict[str, _PaperOrder] = {}
        self._pending: dict[str, list[_PaperOrder]] = defaultdict(list)
        self._funding_next: dict[str, int] = {}
        self._funding_done: set[tuple[str, int]] = set()
        self._seq = 0
        self.persist_ok = True
        self._save_lock = asyncio.Lock()
        self._ledger_revision = 0
        self._saved_revision = 0
        self.stats: dict[str, int] = defaultdict(int)

    # ── wiring ──────────────────────────────────────────────────────────────

    def attach(self, bus: EventBus) -> None:
        """Subscribe to the market events this exchange needs. Call before the collector starts publishing."""
        bus.subscribe(MarkPriceUpdateEvent, self.on_mark_price)
        bus.subscribe(FundingRateEvent, self.on_funding)
        bus.subscribe(SymbolsRefreshedEvent, self.on_symbols)

    def set_symbols(self, symbols: list[Symbol]) -> None:
        for s in symbols:
            if s.is_active or s.name in self.ledger.positions:
                self._specs[s.name] = s

    async def restore(self) -> bool:
        """Load the saved ledger (open positions, balance) if a state store has one."""
        if self._store is None:
            return False
        data = await self._store.load()
        if not data:
            return False
        self.ledger.load_dict(data)
        log.info("paper_exchange.restored", positions=len(self.ledger.positions), balance=str(self.ledger.balance))
        return True

    # ── market-data handlers ────────────────────────────────────────────────

    async def on_symbols(self, event: SymbolsRefreshedEvent) -> None:
        self.set_symbols(list(event.symbols))

    async def on_mark_price(self, event: MarkPriceUpdateEvent) -> None:
        await self.process_price(event.symbol, event.mark_price, event.timestamp_ms)

    async def on_funding(self, event: FundingRateEvent) -> None:
        """Charge funding from consecutive snapshots. ``funding_time_ms`` is the UPCOMING settlement and
        ``funding_rate`` the LAST SETTLED rate (see FundingRateEvent), so when the upcoming time moves
        forward, the previous upcoming time has just settled at ``funding_rate``. A position that was
        open before that settlement pays (long, positive rate) or receives. Charged once per settlement."""
        sym = event.symbol
        previous = self._funding_next.get(sym)
        self._funding_next[sym] = event.funding_time_ms
        if previous is None or event.funding_time_ms <= previous:
            return
        key = (sym, previous)
        pos = self.ledger.positions.get(sym)
        if key in self._funding_done or pos is None or pos.opened_at_ms >= previous:
            return
        mark = self._marks.get(sym, pos.entry_price)
        self.ledger.apply_funding(sym, pos.sign * event.funding_rate * pos.quantity * mark)
        self._mark_ledger_dirty()
        self._funding_done.add(key)
        self.stats["funding_charges"] += 1
        await self._persist()

    # ── Exchange interface ──────────────────────────────────────────────────

    async def place_order(self, order: Order) -> Execution:
        existing = self._orders.get(order.order_id)
        if existing is not None:                    # idempotent: a retry returns the same order
            return existing.execution()
        now = self._clock()
        reason = self._validate_entry(order)
        if reason is not None:
            return await self._reject(order.order_id, order.symbol, order.direction, order.quantity, reason, now)
        po = _PaperOrder(
            order_id=order.order_id, exchange_id=self._next_id(), symbol=order.symbol, direction=order.direction,
            quantity=order.quantity, leverage=order.leverage, stop_loss=order.stop_loss,
            take_profit=order.take_profit, reduce_only=False, exit_reason="", effective_ms=now + self.config.latency_ms,
            placed_ms=now, tag=order.order_id,
        )
        self._remember(po)
        self._pending[po.symbol].append(po)
        self.stats["orders_accepted"] += 1
        await self._publish(OrderPlacedEvent(
            timestamp_ms=now, correlation_id=po.tag, order_id=po.order_id, symbol=po.symbol,
            direction=po.direction, quantity=po.quantity,
        ))
        return po.execution()

    async def close_position(self, symbol: str, order_id: str, reason: str = MANUAL) -> Execution:
        existing = self._orders.get(order_id)
        if existing is not None:
            return existing.execution()
        now = self._clock()
        pos = self.ledger.positions.get(symbol)
        if pos is None:
            return await self._reject(order_id, symbol, Direction.LONG, _ZERO, "no_position", now)
        if any(o.reduce_only for o in self._pending.get(symbol, [])):
            return await self._reject(order_id, symbol, pos.direction, pos.quantity, "already_closing", now)
        po = _PaperOrder(
            order_id=order_id, exchange_id=self._next_id(), symbol=symbol, direction=pos.direction,
            quantity=pos.quantity, leverage=pos.leverage, stop_loss=None, take_profit=None, reduce_only=True,
            exit_reason=reason, effective_ms=now + self.config.latency_ms, placed_ms=now, tag=pos.tag,
        )
        self._remember(po)
        self._pending[symbol].append(po)
        await self._publish(OrderPlacedEvent(
            timestamp_ms=now, correlation_id=po.tag or order_id, order_id=order_id, symbol=symbol,
            direction=pos.direction, quantity=po.quantity, reduce_only=True,
        ))
        return po.execution()

    async def flatten_all(self, reason: str = KILL_SWITCH) -> int:
        """Kill switch: drop every pending order and close every position now at the last mark price."""
        now = self._clock()
        for orders in self._pending.values():
            for o in orders:
                o.status = CANCELED
                o.last_ms = now
        self._pending.clear()
        closed = 0
        for symbol in list(self.ledger.positions):
            pos = self.ledger.positions[symbol]
            mark = self._marks.get(symbol, pos.entry_price)
            await self._exit_position(pos, mark, self.config.taker_fee, True, reason, now, trigger_mark=mark)
            closed += 1
        log.warning("paper_exchange.flattened", reason=reason, positions=closed)
        return closed

    def pending_entry_count(self) -> int:
        """Entry orders accepted but not yet filled; each will take a position slot when it fills."""
        return sum(1 for orders in self._pending.values() for o in orders if not o.reduce_only)

    def orders_awaiting_metadata(self) -> set[str]:
        """Symbols whose pending fills cannot use verified quantity/price precision yet."""
        return {symbol for symbol, orders in self._pending.items() if orders and symbol not in self._specs}

    async def cancel_entries_for_removed_symbols(self, symbols: Collection[str]) -> None:
        """Cancel pending entry quantities while leaving protection and reduce-only orders intact."""
        now = self._clock()
        canceled = [
            order for symbol in symbols for order in self._pending.get(symbol, ())
            if not order.reduce_only
        ]
        for order in canceled:
            self._drop(order, CANCELED, now)
        for order in canceled:
            await self._publish(OrderFailedEvent(
                timestamp_ms=now, order_id=order.order_id, correlation_id=order.tag or order.order_id,
                symbol=order.symbol, reason="symbol_left_entry_universe",
            ))

    async def get_portfolio(self) -> Portfolio:
        return self.ledger.snapshot(self._marks, self._clock())

    async def get_position(self, symbol: str) -> Position | None:
        for p in (await self.get_portfolio()).open_positions:
            if p.symbol == symbol:
                return p
        return None

    def mark_timestamp_ms(self, symbol: str) -> int | None:
        """Timestamp of the latest accepted positive mark observation."""
        return self._mark_times.get(symbol)

    # ── the price clock ─────────────────────────────────────────────────────

    async def process_price(self, symbol: str, price: Decimal, ts_ms: int) -> None:
        if price <= 0:
            return
        previous_ms = self._mark_times.get(symbol)
        if previous_ms is not None and ts_ms < previous_ms:
            self.stats["out_of_order_marks_ignored"] += 1
            return
        self._marks[symbol] = price
        self._mark_times[symbol] = ts_ms
        pending = self._pending.get(symbol)
        if pending:
            for order in list(pending):
                if order.status in (NEW, PARTIALLY_FILLED) and order.effective_ms <= ts_ms:
                    await self._fill_order(order, price, ts_ms)
        pos = self.ledger.positions.get(symbol)
        if pos is not None:
            await self._check_protection(pos, price, ts_ms)

    # ── fills ───────────────────────────────────────────────────────────────

    async def _fill_order(self, order: _PaperOrder, price: Decimal, ts_ms: int) -> None:
        if not order.reduce_only and not self.persist_ok:
            await self._cancel_remainder(order, "persistence_degraded", ts_ms)
            return
        if not order.reduce_only and self._saved_revision != self._ledger_revision:
            return  # Wait for the outstanding financial state to commit.
        spec = self._specs.get(order.symbol)
        if spec is None:
            # Restored expiry can queue before exchangeInfo arrives. Keep the
            # order pending for a subsequent mark with real specifications;
            # returning lets this mark still run the protective checks below.
            self.stats["fills_deferred_missing_spec"] += 1
            return
        remaining = order.quantity - order.filled
        qty = remaining
        if self.config.fill_chunk_notional is not None:
            cap = max(_floor_to(self.config.fill_chunk_notional / price, spec.lot_size), spec.lot_size)
            qty = min(remaining, cap)
        is_buy = (order.direction is Direction.LONG) != order.reduce_only
        fill_price = self._slip(price, is_buy, spec.tick_size)
        fee = self.config.taker_fee * qty * fill_price

        trade: ClosedTrade | None = None
        if order.reduce_only:
            pos = self.ledger.positions.get(order.symbol)
            if pos is None:
                self._drop(order, CANCELED, ts_ms)
                return
            qty = min(qty, pos.quantity)
            fee = self.config.taker_fee * qty * fill_price
            trade = self.ledger.apply_exit_fill(
                symbol=order.symbol, quantity=qty, price=fill_price, fee=fee, ts_ms=ts_ms, reason=order.exit_reason,
            )
        else:
            reason = validate_entry_prices(
                order.direction, price, order.stop_loss, order.take_profit,
                require_stop=self.config.require_stop, require_target=False,
            )
            if reason is None and fill_price != price:
                reason = validate_entry_prices(
                    order.direction, fill_price, order.stop_loss, order.take_profit,
                    require_stop=self.config.require_stop, require_target=False,
                )
            if reason is not None:
                await self._cancel_remainder(order, reason, ts_ms)
                return
            needed = qty * fill_price / order.leverage
            if needed > self.ledger.free_margin(self._marks):
                await self._cancel_remainder(order, "insufficient_margin", ts_ms)
                return
            self.ledger.apply_entry_fill(
                symbol=order.symbol, direction=order.direction, quantity=qty, price=fill_price, fee=fee,
                leverage=order.leverage, ts_ms=ts_ms, stop_loss=order.stop_loss, take_profit=order.take_profit,
                tag=order.tag,
            )
        self._mark_ledger_dirty()
        order.filled += qty
        order.filled_notional += qty * fill_price
        order.last_ms = ts_ms
        complete = order.filled >= order.quantity or (order.reduce_only and trade is not None)
        order.status = FILLED if complete else PARTIALLY_FILLED
        self.stats["fills"] += 1
        if complete:
            self._pending[order.symbol].remove(order)
        await self._publish(OrderFilledEvent(
            timestamp_ms=ts_ms, correlation_id=order.tag or order.order_id, order_id=order.order_id,
            symbol=order.symbol, direction=order.direction, quantity=qty, price=fill_price, fee=fee,
            cumulative_quantity=order.filled, order_quantity=order.quantity, reduce_only=order.reduce_only,
        ))
        if trade is not None:
            await self._publish_closed(trade, ts_ms, trigger_mark=price)
        await self._persist()

    async def _check_protection(self, pos: LedgerPosition, price: Decimal, ts_ms: int) -> None:
        s = pos.sign
        liq = self.ledger.liquidation_price(pos)
        # The nearer of the stop and the liquidation price triggers first.
        liq_first = pos.stop_loss is None or s * (liq - pos.stop_loss) >= 0
        if liq_first:
            if s * (price - liq) <= 0:
                trade = self.ledger.liquidate(pos.symbol, liq, ts_ms)
                self._mark_ledger_dirty()
                self._cancel_pending(pos.symbol, ts_ms)
                await self._publish_closed(trade, ts_ms, trigger_mark=price)
                await self._persist()
                return
            # Not liquidated, and the stop (if any) lies beyond the liquidation price so it can never
            # trigger: only the target remains to be checked.
        else:
            assert pos.stop_loss is not None
            # A protective stop wins even while a manual/expiry exit is still in flight.
            if s * (price - pos.stop_loss) <= 0:
                await self._exit_position(pos, price, self.config.taker_fee, True, STOP, ts_ms, trigger_mark=price)
                return
        if pos.symbol in self._specs and any(o.reduce_only for o in self._pending.get(pos.symbol, [])):
            return                                   # an exit order is already on its way
        # An exit stalled on missing metadata must not indefinitely mask the
        # existing target either. Stops/liquidation were already checked above.
        if pos.take_profit is not None:
            through = s * (price - pos.take_profit)
            if through > 0 or (through == 0 and not self.config.target_must_trade_through):
                await self._exit_position(
                    pos, pos.take_profit, self.config.maker_fee, False, TARGET, ts_ms, trigger_mark=price,
                )

    async def _exit_position(
        self, pos: LedgerPosition, raw_price: Decimal, fee_rate: Decimal, slip: bool, reason: str, ts_ms: int,
        trigger_mark: Decimal | None = None,
    ) -> None:
        spec = self._specs.get(pos.symbol)
        tick = spec.tick_size if spec else _ZERO
        is_buy = pos.direction is Direction.SHORT
        price = self._slip(raw_price, is_buy, tick) if slip else raw_price
        qty = pos.quantity
        fee = fee_rate * qty * price
        order_id = f"{pos.tag or pos.symbol}:{reason}"
        trade = self.ledger.apply_exit_fill(
            symbol=pos.symbol, quantity=qty, price=price, fee=fee, ts_ms=ts_ms, reason=reason,
        )
        self._mark_ledger_dirty()
        self._cancel_pending(pos.symbol, ts_ms)
        self.stats["fills"] += 1
        await self._publish(OrderFilledEvent(
            timestamp_ms=ts_ms, correlation_id=pos.tag or order_id, order_id=order_id, symbol=pos.symbol,
            direction=pos.direction, quantity=qty, price=price, fee=fee, cumulative_quantity=qty,
            order_quantity=qty, reduce_only=True,
        ))
        if trade is not None:
            await self._publish_closed(trade, ts_ms, trigger_mark=trigger_mark)
        await self._persist()

    # ── helpers ─────────────────────────────────────────────────────────────

    def _validate_entry(self, order: Order) -> str | None:
        if not self.persist_ok:
            return "persistence_degraded"
        if self._saved_revision != self._ledger_revision:
            return "persistence_pending"
        cfg = self.config
        spec = self._specs.get(order.symbol)
        mark = self._marks.get(order.symbol)
        if spec is None or not spec.is_active or mark is None:
            return "no_market_data"
        if order.quantity <= 0 or (spec.lot_size > 0 and order.quantity % spec.lot_size != 0):
            return "invalid_quantity"
        if order.quantity * mark < cfg.min_notional:
            return "below_min_notional"
        if not 1 <= order.leverage <= cfg.max_leverage:
            return "invalid_leverage"
        if order.symbol in self.ledger.positions or any(not o.reduce_only for o in self._pending.get(order.symbol, [])):
            return "position_open"
        if cfg.require_stop and order.stop_loss is None:
            return "stop_required"
        reason = validate_entry_prices(
            order.direction, mark, order.stop_loss, order.take_profit, require_stop=cfg.require_stop,
            require_target=False,
        )
        if reason is not None:
            return reason
        if order.quantity * mark / order.leverage > self.ledger.free_margin(self._marks):
            return "insufficient_margin"
        return None

    def _slip(self, price: Decimal, is_buy: bool, tick: Decimal) -> Decimal:
        moved = price * (1 + self.config.slippage) if is_buy else price * (1 - self.config.slippage)
        if tick <= 0:
            return moved
        return (moved / tick).to_integral_value(rounding=ROUND_CEILING if is_buy else ROUND_FLOOR) * tick

    def _next_id(self) -> str:
        self._seq += 1
        return f"paper-{self._seq}"

    def _remember(self, order: _PaperOrder) -> None:
        self._orders[order.order_id] = order
        if len(self._orders) > _MAX_REMEMBERED_ORDERS:
            for key in list(self._orders)[: _MAX_REMEMBERED_ORDERS // 10]:
                if self._orders[key].status in (FILLED, CANCELED, REJECTED):
                    del self._orders[key]

    def _cancel_pending(self, symbol: str, ts_ms: int) -> None:
        for o in self._pending.pop(symbol, []):
            o.status = CANCELED
            o.last_ms = ts_ms

    def _drop(self, order: _PaperOrder, status: str, ts_ms: int) -> None:
        order.status = status
        order.last_ms = ts_ms
        if order in self._pending.get(order.symbol, []):
            self._pending[order.symbol].remove(order)

    async def _cancel_remainder(self, order: _PaperOrder, reason: str, ts_ms: int) -> None:
        self._drop(order, CANCELED if order.filled > 0 else REJECTED, ts_ms)
        self.stats["orders_failed"] += 1
        await self._publish(OrderFailedEvent(
            timestamp_ms=ts_ms, correlation_id=order.tag or order.order_id, order_id=order.order_id,
            symbol=order.symbol, reason=reason,
        ))

    async def _reject(
        self, order_id: str, symbol: str, direction: Direction, quantity: Decimal, reason: str, ts_ms: int,
    ) -> Execution:
        po = _PaperOrder(
            order_id=order_id, exchange_id=self._next_id(), symbol=symbol, direction=direction, quantity=quantity,
            leverage=1, stop_loss=None, take_profit=None, reduce_only=False, exit_reason="", effective_ms=ts_ms,
            placed_ms=ts_ms, status=REJECTED, last_ms=ts_ms,
        )
        self._remember(po)
        self.stats["orders_rejected"] += 1
        await self._publish(OrderFailedEvent(
            timestamp_ms=ts_ms, correlation_id=order_id, order_id=order_id, symbol=symbol, reason=reason,
        ))
        return po.execution()

    async def _publish(self, event: Event) -> None:
        await self._bus.publish(event)

    async def _publish_closed(self, trade: ClosedTrade, ts_ms: int, trigger_mark: Decimal | None = None) -> None:
        self.stats["positions_closed"] += 1
        # Audit trail: the mark price that caused this close, so any paper exit can be reconciled
        # against stored prices afterwards. Marks are sampled sparsely in the database.
        log.info(
            "paper_exchange.position_closed", symbol=trade.symbol, reason=trade.reason, tag=trade.tag,
            direction=trade.direction.value, quantity=str(trade.quantity), entry_price=str(trade.entry_price),
            exit_price=str(trade.exit_price), trigger_mark=None if trigger_mark is None else str(trigger_mark),
            trigger_ts_ms=ts_ms, stop_loss=None if trade.stop_loss is None else str(trade.stop_loss),
            take_profit=None if trade.take_profit is None else str(trade.take_profit),
            net_pnl=str(trade.net_pnl), fees=str(trade.fees), funding=str(trade.funding),
            balance_after=str(self.ledger.balance),
        )
        await self._publish(PositionClosedEvent(
            timestamp_ms=ts_ms, correlation_id=trade.tag or trade.symbol, symbol=trade.symbol,
            direction=trade.direction, quantity=trade.quantity, entry_price=trade.entry_price,
            exit_price=trade.exit_price, opened_at_ms=trade.opened_at_ms, gross_pnl=trade.gross_pnl,
            fees=trade.fees, funding=trade.funding, net_pnl=trade.net_pnl, reason=trade.reason, tag=trade.tag,
            stop_loss=trade.stop_loss, take_profit=trade.take_profit,
        ))

    async def persist(self) -> None:
        """Save the ledger now (the service calls this after it changes a position's bookkeeping)."""
        self._mark_ledger_dirty()
        await self._persist()

    async def retry_persistence(self, *, timeout: float) -> bool:
        """Retry unchanged state when needed. Return whether work is still outstanding."""
        if self._store is None or (self.persist_ok and self._saved_revision == self._ledger_revision):
            return False
        if self._save_lock.locked():
            return True  # Let the active writer finish before trying again.
        await self._persist(timeout=timeout)
        return not self.persist_ok or self._saved_revision != self._ledger_revision

    def _mark_ledger_dirty(self) -> None:
        if self._store is not None:
            self._ledger_revision += 1

    async def _persist(self, *, timeout: float | None = None) -> None:
        if self._store is None:
            return
        canceled: list[_PaperOrder] = []
        async with self._save_lock:
            revision = self._ledger_revision
            if self.persist_ok and self._saved_revision == revision:
                return
            try:
                # Ledger metadata is mutable. Take a detached current snapshot
                # inside the lock so a queued writer cannot regress storage.
                async with asyncio.timeout(timeout):
                    await self._store.save(deepcopy(self.ledger.to_dict()))
            except Exception:
                self.persist_ok = False
                self.stats["persistence_failures"] += 1
                log.exception("paper_exchange.persist_failed", revision=revision)
                # Cancel exposure synchronously, even if another save succeeds
                # before its failure notifications finish. Keep all exits.
                canceled = [order for orders in self._pending.values() for order in orders if not order.reduce_only]
                for order in canceled:
                    self._drop(order, CANCELED if order.filled > 0 else REJECTED, self._clock())
            else:
                self._saved_revision = revision
                if revision == self._ledger_revision:
                    self.persist_ok = True
        # Publishing can call back into persist() via the paper service.
        # Never await a subscriber while holding the save lock.
        for order in canceled:
            self.stats["orders_failed"] += 1
            await self._publish(OrderFailedEvent(
                timestamp_ms=order.last_ms, correlation_id=order.tag or order.order_id,
                order_id=order.order_id, symbol=order.symbol, reason="persistence_degraded",
            ))

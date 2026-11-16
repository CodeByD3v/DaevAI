"""
Account ledger: balance, positions, margin, fees, funding and PnL.

One implementation of the account arithmetic, meant to be used by BOTH the paper
exchange and (later) the live path, so a paper run and a live run account for money
the same way ("portfolio tracking identical to live path", ROADMAP Phase 4). It is a
pure in-memory class: it never touches a clock, a network or a database, and every
amount is a ``Decimal``.

Rules (same as the backtester, so paper results are comparable with backtests):

* One-way mode: at most one position per symbol, opened by one or more same-direction
  fills (a partially filled order adds to the position at the average price).
* Isolated margin: margin = notional at entry / leverage, per position.
* Fees are taken from the balance when they are charged (entry fee at the entry fill,
  exit fee at the exit fill); funding likewise. Realised PnL goes to the balance as
  positions are reduced.
* ``equity = balance + unrealised PnL``; ``free margin = equity - margin used``.
* Liquidation price = entry x (1 -/+ (1/leverage - maintenance margin)); a liquidated
  position loses at most its margin (isolated).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from shared.models import Direction, Portfolio, Position

ZERO = Decimal(0)
ONE = Decimal(1)

LIQUIDATED = "LIQUIDATED"


@dataclass(slots=True)
class LedgerPosition:
    symbol: str
    direction: Direction
    quantity: Decimal
    entry_price: Decimal          # volume-weighted average of the entry fills
    leverage: int
    margin: Decimal
    opened_at_ms: int
    stop_loss: Decimal | None = None
    take_profit: Decimal | None = None
    fees_paid: Decimal = ZERO     # entry + exit fees so far
    funding_paid: Decimal = ZERO  # positive = paid, negative = received
    realized_gross: Decimal = ZERO  # gross PnL already realised by partial exits
    tag: str = ""                 # caller's label (the paper service puts the signal id here)
    meta: dict[str, Any] = field(default_factory=dict)  # caller's bookkeeping, persisted with the ledger

    @property
    def sign(self) -> int:
        return 1 if self.direction is Direction.LONG else -1


@dataclass(frozen=True, slots=True)
class ClosedTrade:
    """A finished round trip, after every cost."""

    symbol: str
    direction: Direction
    quantity: Decimal             # total quantity that was open at the peak
    entry_price: Decimal
    exit_price: Decimal           # average over the exit fills
    opened_at_ms: int
    closed_at_ms: int
    gross_pnl: Decimal
    fees: Decimal
    funding: Decimal
    net_pnl: Decimal
    reason: str
    tag: str
    stop_loss: Decimal | None
    take_profit: Decimal | None
    meta: dict[str, Any] = field(default_factory=dict)


def _dec(value: Any) -> Decimal:
    return value if isinstance(value, Decimal) else Decimal(str(value))


class Ledger:
    def __init__(
        self,
        initial_balance: Decimal,
        *,
        maintenance_margin: Decimal = Decimal("0.005"),
        liquidation_fee: Decimal = Decimal("0.005"),
    ) -> None:
        if initial_balance <= 0:
            raise ValueError("initial_balance must be positive")
        self.initial_balance = initial_balance
        self.balance = initial_balance
        self.maintenance_margin = maintenance_margin
        self.liquidation_fee = liquidation_fee
        self.positions: dict[str, LedgerPosition] = {}
        self.closed_trades: list[ClosedTrade] = []
        # Running exit-side bookkeeping for positions that are being reduced in pieces.
        self._exit_notional: dict[str, Decimal] = {}
        self._exit_qty: dict[str, Decimal] = {}
        self._peak_qty: dict[str, Decimal] = {}

    # ── money views ─────────────────────────────────────────────────────────

    def margin_used(self) -> Decimal:
        return sum((p.margin for p in self.positions.values()), ZERO)

    def unrealized(self, marks: dict[str, Decimal]) -> Decimal:
        total = ZERO
        for p in self.positions.values():
            mark = marks.get(p.symbol, p.entry_price)
            total += p.sign * (mark - p.entry_price) * p.quantity
        return total

    def equity(self, marks: dict[str, Decimal]) -> Decimal:
        return self.balance + self.unrealized(marks)

    def free_margin(self, marks: dict[str, Decimal]) -> Decimal:
        return self.equity(marks) - self.margin_used()

    def liquidation_price(self, pos: LedgerPosition) -> Decimal:
        return pos.entry_price * (ONE - pos.sign * (ONE / pos.leverage - self.maintenance_margin))

    def snapshot(self, marks: dict[str, Decimal], timestamp_ms: int) -> Portfolio:
        positions = tuple(
            Position(
                symbol=p.symbol, direction=p.direction, quantity=p.quantity, entry_price=p.entry_price,
                leverage=p.leverage,
                unrealized_pnl=p.sign * (marks.get(p.symbol, p.entry_price) - p.entry_price) * p.quantity,
                opened_at_ms=p.opened_at_ms,
            )
            for p in self.positions.values()
        )
        return Portfolio(
            timestamp_ms=timestamp_ms, balance=self.balance, equity=self.equity(marks),
            margin_used=self.margin_used(), open_positions=positions,
        )

    # ── fills ───────────────────────────────────────────────────────────────

    def apply_entry_fill(
        self, *, symbol: str, direction: Direction, quantity: Decimal, price: Decimal, fee: Decimal,
        leverage: int, ts_ms: int, stop_loss: Decimal | None = None, take_profit: Decimal | None = None,
        tag: str = "", meta: dict[str, Any] | None = None,
    ) -> LedgerPosition:
        """Open the position, or add to it when the order fills in several pieces."""
        if quantity <= 0 or price <= 0:
            raise ValueError("quantity and price must be positive")
        self.balance -= fee
        pos = self.positions.get(symbol)
        if pos is None:
            pos = LedgerPosition(
                symbol=symbol, direction=direction, quantity=quantity, entry_price=price, leverage=leverage,
                margin=quantity * price / leverage, opened_at_ms=ts_ms, stop_loss=stop_loss,
                take_profit=take_profit, fees_paid=fee, tag=tag, meta=dict(meta or {}),
            )
            self.positions[symbol] = pos
            self._peak_qty[symbol] = quantity
            return pos
        if pos.direction is not direction:
            raise ValueError(f"{symbol} already has an open {pos.direction.value} position")
        total = pos.quantity + quantity
        pos.entry_price = (pos.entry_price * pos.quantity + price * quantity) / total
        pos.quantity = total
        pos.margin += quantity * price / pos.leverage
        pos.fees_paid += fee
        self._peak_qty[symbol] = max(self._peak_qty.get(symbol, ZERO), total)
        return pos

    def apply_exit_fill(
        self, *, symbol: str, quantity: Decimal, price: Decimal, fee: Decimal, ts_ms: int, reason: str,
    ) -> ClosedTrade | None:
        """Reduce (or close) the position. Returns the finished trade once the position is flat."""
        pos = self.positions.get(symbol)
        if pos is None:
            raise ValueError(f"no open position in {symbol}")
        if quantity <= 0 or quantity > pos.quantity:
            raise ValueError("exit quantity must be positive and not exceed the position")
        gross = pos.sign * (price - pos.entry_price) * quantity
        self._book_exit(pos, quantity, price, fee, gross)
        if pos.quantity > 0:
            return None
        return self._finish(pos, ts_ms, reason)

    def liquidate(self, symbol: str, price: Decimal, ts_ms: int) -> ClosedTrade:
        """Force-close at ``price``: pay the liquidation fee; the loss cannot exceed the margin."""
        pos = self.positions[symbol]
        qty = pos.quantity
        gross = pos.sign * (price - pos.entry_price) * qty
        fee = self.liquidation_fee * qty * price
        net = pos.realized_gross + gross - (pos.fees_paid + fee) - pos.funding_paid
        if net < -pos.margin:
            gross += -pos.margin - net   # isolated margin: the loss stops at the margin
        self._book_exit(pos, qty, price, fee, gross)
        return self._finish(pos, ts_ms, LIQUIDATED)

    def apply_funding(self, symbol: str, charge: Decimal) -> None:
        """``charge`` > 0 is paid by the position, < 0 is received."""
        pos = self.positions.get(symbol)
        if pos is None:
            return
        self.balance -= charge
        pos.funding_paid += charge

    # ── internals ───────────────────────────────────────────────────────────

    def _book_exit(self, pos: LedgerPosition, qty: Decimal, price: Decimal, fee: Decimal, gross: Decimal) -> None:
        self.balance += gross - fee
        pos.realized_gross += gross
        pos.fees_paid += fee
        old_qty = pos.quantity
        pos.margin = pos.margin * (old_qty - qty) / old_qty if old_qty else ZERO
        pos.quantity = old_qty - qty
        self._exit_notional[pos.symbol] = self._exit_notional.get(pos.symbol, ZERO) + price * qty
        self._exit_qty[pos.symbol] = self._exit_qty.get(pos.symbol, ZERO) + qty

    def _finish(self, pos: LedgerPosition, ts_ms: int, reason: str) -> ClosedTrade:
        sym = pos.symbol
        exit_qty = self._exit_qty.pop(sym, ZERO)
        exit_price = self._exit_notional.pop(sym, ZERO) / exit_qty if exit_qty else pos.entry_price
        peak = self._peak_qty.pop(sym, exit_qty)
        trade = ClosedTrade(
            symbol=sym, direction=pos.direction, quantity=peak, entry_price=pos.entry_price, exit_price=exit_price,
            opened_at_ms=pos.opened_at_ms, closed_at_ms=ts_ms, gross_pnl=pos.realized_gross, fees=pos.fees_paid,
            funding=pos.funding_paid, net_pnl=pos.realized_gross - pos.fees_paid - pos.funding_paid,
            reason=reason, tag=pos.tag, stop_loss=pos.stop_loss, take_profit=pos.take_profit, meta=dict(pos.meta),
        )
        del self.positions[sym]
        self.closed_trades.append(trade)
        return trade

    # ── persistence (so a restart does not lose open paper positions) ───────

    def to_dict(self) -> dict[str, Any]:
        def pos_dict(p: LedgerPosition) -> dict[str, Any]:
            return {
                "symbol": p.symbol, "direction": p.direction.value, "quantity": str(p.quantity),
                "entry_price": str(p.entry_price), "leverage": p.leverage, "margin": str(p.margin),
                "opened_at_ms": p.opened_at_ms, "stop_loss": None if p.stop_loss is None else str(p.stop_loss),
                "take_profit": None if p.take_profit is None else str(p.take_profit),
                "fees_paid": str(p.fees_paid), "funding_paid": str(p.funding_paid),
                "realized_gross": str(p.realized_gross), "tag": p.tag, "meta": p.meta,
                "peak_qty": str(self._peak_qty.get(p.symbol, p.quantity)),
                "exit_notional": str(self._exit_notional.get(p.symbol, ZERO)),
                "exit_qty": str(self._exit_qty.get(p.symbol, ZERO)),
            }

        return {
            "version": 1, "initial_balance": str(self.initial_balance), "balance": str(self.balance),
            "positions": [pos_dict(p) for p in self.positions.values()],
        }

    def load_dict(self, data: dict[str, Any]) -> None:
        """Replace this ledger's state with a saved one (closed-trade history is not restored)."""
        self.initial_balance = _dec(data["initial_balance"])
        self.balance = _dec(data["balance"])
        self.positions.clear()
        self._exit_notional.clear()
        self._exit_qty.clear()
        self._peak_qty.clear()
        for d in data.get("positions", []):
            sym = d["symbol"]
            self.positions[sym] = LedgerPosition(
                symbol=sym, direction=Direction(d["direction"]), quantity=_dec(d["quantity"]),
                entry_price=_dec(d["entry_price"]), leverage=int(d["leverage"]), margin=_dec(d["margin"]),
                opened_at_ms=int(d["opened_at_ms"]),
                stop_loss=None if d["stop_loss"] is None else _dec(d["stop_loss"]),
                take_profit=None if d["take_profit"] is None else _dec(d["take_profit"]),
                fees_paid=_dec(d["fees_paid"]), funding_paid=_dec(d["funding_paid"]),
                realized_gross=_dec(d["realized_gross"]), tag=d.get("tag", ""), meta=dict(d.get("meta", {})),
            )
            self._peak_qty[sym] = _dec(d.get("peak_qty", d["quantity"]))
            if _dec(d.get("exit_qty", 0)) > 0:
                self._exit_notional[sym] = _dec(d["exit_notional"])
                self._exit_qty[sym] = _dec(d["exit_qty"])
"""
Risk Engine: composable checks (PositionSizer, ExposureChecker,
StopLossCalculator, ...) called by risk_service.py. See
docs/ARCHITECTURE.md §5 for the Service/Engine separation rationale.

Phase 4 scope (the minimum the Strategy -> Risk -> Execution chain needs): position sizing and the
basic sanity checks. The sizing rule is the SAME function the backtester uses (``size_position``), so a
paper trade is sized exactly as its backtest twin would be. Daily-loss limits, correlated-exposure
caps and portfolio-level controls are Phase 5 and are not here.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_DOWN, Decimal

from shared.models import Direction, Portfolio


@dataclass(frozen=True, slots=True)
class RiskLimits:
    risk_per_trade: float = 0.01     # fraction of equity lost if the stop is hit (before costs)
    leverage: float = 3.0
    max_positions: int = 10          # open positions at once, across all symbols
    min_notional: float = 5.0        # Binance's minimum order value, USDT
    margin_buffer: float = 0.99      # use at most this share of free margin when scaling down

    def __post_init__(self) -> None:
        if not 0 < self.risk_per_trade <= 0.5:
            raise ValueError("risk_per_trade must be in (0, 0.5]")
        if self.leverage < 1 or self.max_positions < 1:
            raise ValueError("leverage and max_positions must be >= 1")


@dataclass(frozen=True, slots=True)
class SizeResult:
    quantity: float
    risk_amount: float               # what is lost if the stop fills at the stop price
    notional: float


def size_position(
    equity: float, used_margin: float, entry: float, stop_distance: float, limits: RiskLimits,
) -> SizeResult | None:
    """Quantity that risks ``risk_per_trade`` of equity at ``stop_distance``, scaled down if the free
    margin cannot carry it. ``None`` when the result is below the minimum order value."""
    risk_amount = equity * limits.risk_per_trade
    quantity = risk_amount / stop_distance
    available = equity - used_margin
    if quantity * entry / limits.leverage > available:
        quantity = max(0.0, available * limits.leverage * limits.margin_buffer / entry)
        risk_amount = quantity * stop_distance
    notional = quantity * entry
    if notional < limits.min_notional:
        return None
    return SizeResult(quantity, risk_amount, notional)


@dataclass(frozen=True, slots=True)
class RiskAssessment:
    approved: bool
    reason: str                      # "ok" or why it was refused
    quantity: Decimal = Decimal(0)   # rounded down to the lot size
    leverage: int = 0
    risk_amount: Decimal = Decimal(0)


class RiskEngine:
    def __init__(self, limits: RiskLimits | None = None) -> None:
        self.limits = limits or RiskLimits()

    def assess(
        self, *, direction: Direction, ref_price: Decimal, stop_loss: float, take_profit: float | None,
        portfolio: Portfolio, lot_size: Decimal, symbol_has_position: bool, pending_entries: int = 0,
    ) -> RiskAssessment:
        lim = self.limits
        if symbol_has_position:
            return RiskAssessment(False, "position_open")
        # Entry orders still waiting to fill will take a slot too; counting only filled positions let a
        # burst of signals from one candle close all see an empty book.
        if len(portfolio.open_positions) + pending_entries >= lim.max_positions:
            return RiskAssessment(False, "max_positions")
        entry = float(ref_price)
        sign = 1 if direction is Direction.LONG else -1
        stop_distance = sign * (entry - stop_loss)
        if stop_distance <= 0:
            return RiskAssessment(False, "invalid_stop")
        if take_profit is not None and sign * (take_profit - entry) <= 0:
            return RiskAssessment(False, "invalid_target")
        sized = size_position(
            float(portfolio.equity), float(portfolio.margin_used), entry, stop_distance, lim,
        )
        if sized is None:
            return RiskAssessment(False, "no_margin")
        qty = (Decimal(str(sized.quantity)) / lot_size).to_integral_value(rounding=ROUND_DOWN) * lot_size
        if qty <= 0 or float(qty) * entry < lim.min_notional:
            return RiskAssessment(False, "below_minimum_size")
        risk = Decimal(str(float(qty) * stop_distance))
        return RiskAssessment(True, "ok", qty, int(lim.leverage), risk)
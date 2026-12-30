"""Registered fixed-path sensitivity for estimated mark-mode settlement prices."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from math import fsum, isclose, isfinite
from typing import Literal

from backtest.funding import PriceSource, RateSource
from backtest.models import BacktestResult
from research.contracts import BAR_MS, Contract, Hash, Identifier, ResearchError
from research.limits import REPLAY_RSS, REPLAY_SECONDS, WorkerGuard
from research.manifest import canonical_json, digest
from research.replay import ExecutionProjection
from research.reports import binding_sensitivity_failures
from research.robustness import BootstrapSpec, Inference, PairedFold, infer


class FundingPriceRegistration(Contract):
    method: Literal["native_mark_close_fixed_path.v1"]
    source_sha256: Hash
    evidence_ref: Identifier


@dataclass(frozen=True, slots=True)
class FundingPriceArm:
    exact_prices: int
    estimated_prices: int
    booked_funding: float
    alternative_funding: float
    booked_net: float
    alternative_net: float
    fees: float
    fixed_path_sha256: str
    equity: tuple[tuple[int, float], ...]


def adjudicate_price_sensitivity(
    folds: Sequence[PairedFold], spec: BootstrapSpec, minimum_effect: float,
) -> tuple[Inference, tuple[str, ...]]:
    result = infer(folds, spec)
    blocked = binding_sensitivity_failures(result, spec)
    failed = (row.hypothesis_id for row in result.lengths[0].comparisons
              if row.adjusted_p > spec.alpha or row.lower <= 0 or row.estimate < minimum_effect)
    return result, tuple(dict.fromkeys((*blocked, *failed)))


def _matches(left: float, right: float) -> bool:
    # Match the existing booked float arithmetic before drawing a counterfactual.
    return isclose(left, right, rel_tol=1e-12, abs_tol=1e-9)


def reprice_fixed_path(execution: ExecutionProjection, result: BacktestResult) -> FundingPriceArm:
    """Change only prices for already booked estimated settlements and reconcile the path."""
    if result.config.liquidation_source != "mark" or not execution.funding.strict:
        raise ResearchError("funding_price_mode_unsupported")
    guard = WorkerGuard(REPLAY_SECONDS, REPLAY_RSS)
    guard.check()
    trade_closes = {(name, bar.open_time_ms + BAR_MS): bar.close for name, bars in execution.trade.items()
                    for bar in bars if bar.open_time_ms >= execution.window.start}
    mark_closes = {(name, bar.open_time_ms + BAR_MS): bar.close for name, bars in execution.marks.items()
                   for bar in bars}
    deltas: dict[int, float] = defaultdict(float)
    old_totals, new_totals, nets, fees = [], [], [], []
    estimated = exact = 0
    for index, trade in enumerate(result.trades):
        if index % 128 == 0:
            guard.check()
        cutoff = trade.exit_boundary_ms if trade.trigger_kind == "open_observation" else trade.exit_time_ms
        if cutoff is None or not trade.entry_time_ms <= cutoff <= trade.exit_time_ms:
            raise ResearchError("funding_price_reconciliation")
        direction = 1 if trade.direction == "LONG" else -1
        booked = alternate = 0.
        for event in execution.funding.events(trade.symbol, trade.entry_time_ms, cutoff):
            if event.source != RateSource.EXACT_SETTLEMENT:
                raise ResearchError("funding_price_rate_unqualified")
            stamp = ((event.time_ms - 1) // BAR_MS + 1) * BAR_MS
            if event.mark_price is None:
                price = trade_closes.get((trade.symbol, stamp))
                alternative_price = mark_closes.get((trade.symbol, stamp))
                if (price is None or alternative_price is None or not isfinite(alternative_price)
                        or alternative_price <= 0):
                    raise ResearchError("funding_price_input_unavailable")
                estimated += 1
            else:
                price = alternative_price = event.mark_price
                exact += 1
            baseline_cash = direction * event.rate * trade.quantity * price
            alternative_cash = direction * event.rate * trade.quantity * alternative_price
            booked += baseline_cash
            alternate += alternative_cash
            if not isfinite(booked):
                raise ResearchError("funding_price_reconciliation")
            if not isfinite(alternate):
                raise ResearchError("funding_price_alternative_unavailable")
            deltas[stamp] += baseline_cash - alternative_cash
        raw_gross = direction * (trade.exit_price - trade.entry_price) * trade.quantity
        original_net = raw_gross - trade.fees - booked
        alternate_net = raw_gross - trade.fees - alternate
        if trade.exit_reason == "LIQUIDATED":
            margin = trade.quantity * trade.entry_price / result.config.leverage
            original_net, alternate_net = max(original_net, -margin), max(alternate_net, -margin)
        if not _matches(booked, trade.funding) or not _matches(original_net, trade.net_pnl):
            raise ResearchError("funding_price_reconciliation")
        # Any change to the isolated loss cap is realized at the original exit.
        deltas[trade.exit_time_ms] += alternate_net - trade.net_pnl - (booked - alternate)
        old_totals.append(booked)
        new_totals.append(alternate)
        nets.append(alternate_net)
        fees.append(trade.fees)
    if (exact != result.funding_price_counts.get(PriceSource.SETTLEMENT_MARK, 0)
            or estimated != result.funding_price_counts.get(PriceSource.ESTIMATED_BAR_CLOSE, 0)):
        raise ResearchError("funding_price_reconciliation")
    expected = range(execution.window.start, execution.window.end + 1, BAR_MS)
    clock = tuple(stamp for stamp, _ in result.equity_curve)
    if clock != tuple(expected) or not set(deltas).issubset(clock):
        raise ResearchError("funding_price_reconciliation")
    adjustment = 0.
    equity = []
    for stamp, value in result.equity_curve:
        adjustment += deltas.get(stamp, 0.)
        alternate_equity = value + adjustment
        if not isfinite(value) or value <= 0:
            raise ResearchError("funding_price_reconciliation")
        if not isfinite(alternate_equity) or alternate_equity <= 0:
            raise ResearchError("funding_price_alternative_unavailable")
        equity.append((stamp, alternate_equity))
    booked_net = fsum(trade.net_pnl for trade in result.trades)
    net = fsum(nets)
    if not _matches(result.equity_curve[-1][1], result.config.initial_equity + booked_net):
        raise ResearchError("funding_price_reconciliation")
    if not _matches(equity[-1][1], result.config.initial_equity + net):
        raise ResearchError("funding_price_alternative_unavailable")
    path = [(trade.symbol, trade.direction, trade.entry_time_ms, trade.exit_time_ms, trade.exit_boundary_ms,
             trade.quantity, trade.entry_price, trade.exit_price, trade.exit_reason, trade.fees) for trade in result.trades]
    guard.check()
    return FundingPriceArm(exact, estimated, fsum(old_totals), fsum(new_totals), booked_net, net, fsum(fees),
                           digest(canonical_json(path)), tuple(equity))

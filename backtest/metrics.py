"""Performance metrics for a :class:`BacktestResult`.

All figures are computed from the trade list and the equity curve after every
cost (fees, slippage, funding). The Sharpe ratio uses daily equity changes
annualised with sqrt(365) (crypto trades every day) and is reported as ``None``
when there are fewer than ``MIN_DAYS_FOR_SHARPE`` days, because a Sharpe over a
few days is noise, not evidence.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Mapping, Sequence
from itertools import pairwise
from statistics import fmean, pstdev

from backtest.models import BacktestResult, TradeRecord
from strategy.base import Bar

DAY_MS = 86_400_000
MIN_DAYS_FOR_SHARPE = 30


def max_drawdown(equity: list[float]) -> float:
    """Largest peak-to-trough fall as a positive fraction of the peak (0.2 = -20%)."""
    peak = -math.inf
    worst = 0.0
    for value in equity:
        peak = max(peak, value)
        if peak > 0:
            worst = max(worst, (peak - value) / peak)
    return worst


def daily_equity(curve: list[tuple[int, float]]) -> list[float]:
    """The last equity value of each UTC day, in order."""
    by_day: dict[int, float] = {}
    for t, value in curve:
        by_day[t // DAY_MS] = value
    return [by_day[d] for d in sorted(by_day)]


def sharpe_ratio(curve: list[tuple[int, float]]) -> float | None:
    days = daily_equity(curve)
    if len(days) - 1 < MIN_DAYS_FOR_SHARPE:
        return None
    returns = [(b - a) / a for a, b in pairwise(days) if a > 0]
    if not returns:
        return None
    sd = pstdev(returns)
    return None if sd == 0 else fmean(returns) / sd * math.sqrt(365)


def buy_and_hold(bars_by_symbol: Mapping[str, Sequence[Bar]], start_ms: int | None = None) -> dict[str, float | None]:
    """Context for a result: what simply holding would have returned, in percent, with no costs and no
    leverage. Each symbol is bought at the open of its first bar at or after ``start_ms`` and held to its
    last close; ``equal_weight_pct`` averages those returns across symbols. ``btc_pct`` is BTCUSDT alone
    (None if it is not in the data). A benchmark for reading a strategy's return, not a strategy."""
    returns: dict[str, float] = {}
    for symbol, bars in bars_by_symbol.items():
        held = [b for b in bars if start_ms is None or b.open_time_ms >= start_ms]
        if held and held[0].open > 0:
            returns[symbol] = (held[-1].close / held[0].open - 1.0) * 100.0
    return {
        "equal_weight_pct": fmean(returns.values()) if returns else None,
        "btc_pct": returns.get("BTCUSDT"),
    }


def _group(trades: list[TradeRecord], key: str) -> dict[str, dict[str, float]]:
    groups: dict[str, list[TradeRecord]] = defaultdict(list)
    for tr in trades:
        groups[getattr(tr, key)].append(tr)
    return {
        name: {
            "trades": len(ts),
            "net_pnl": sum(t.net_pnl for t in ts),
            "win_rate": sum(1 for t in ts if t.net_pnl > 0) / len(ts),
            "avg_r": fmean(t.r_multiple for t in ts),
        }
        for name, ts in sorted(groups.items())
    }


def liquidation_diagnostics(result: BacktestResult) -> dict[str, object]:
    trades = [t for t in result.trades if t.exit_reason == "LIQUIDATED"]
    price_gains = [t.proxy_price_pnl for t in trades if t.positive_proxy_price_pnl and t.proxy_price_pnl is not None]
    net_gains = [t.net_pnl for t in trades if t.positive_simulated_liquidation_net]
    problems: set[str] = set()
    if price_gains or net_gains:
        problems.add("blocked_unverified_liquidation_profit")
    deltas = {}
    if result.config.liquidation_source == "mark":
        for case in ("price_only", "cost_only", "joint"):
            delta = 0.0
            for trade in trades:
                stress = getattr(trade, f"stress_{case}_net")
                if stress is None or not math.isfinite(stress):
                    problems.add("liquidation_sensitivity_unavailable")
                    continue
                if stress > trade.net_pnl:
                    problems.add("liquidation_sensitivity_nonconservative")
                delta += stress - trade.net_pnl
            deltas[case] = delta
    if result.insufficient_data:
        problems.add("insufficient_data")
    if result.input_classification in ("engineering_only", "legacy_comparison_only"):
        problems.add(result.input_classification)
    if result.config.funding_mode != "strict":
        problems.add("exploratory_funding_policy")
    ambiguity: dict[str, int] = defaultdict(int)
    for trade in result.trades:
        if trade.competing_exits:
            ambiguity[f"{trade.trigger_kind}:{trade.exit_reason}"] += 1
    return {
        "source": result.config.liquidation_source,
        "liquidations": len(trades),
        "positive_proxy_price_count": len(price_gains),
        "positive_proxy_price_pnl": math.fsum(price_gains),
        "positive_raw_net_count": len(net_gains),
        "positive_raw_net_pnl": math.fsum(net_gains),
        "sensitivity_net_deltas": deltas,
        "ambiguity_counts": dict(sorted(ambiguity.items())),
        "research_screen": {
            "status": (
                "blocked_unverified_liquidation_profit" if "blocked_unverified_liquidation_profit" in problems
                else "blocked" if problems else "individual_screen_clear"
            ),
            "input_classification": result.input_classification,
            "reasons": sorted(problems),
        },
    }


def compute_metrics(result: BacktestResult) -> dict[str, object]:
    cfg = result.config
    trades = result.trades
    equity_values = [v for _, v in result.equity_curve]
    final_equity = equity_values[-1] if equity_values else cfg.initial_equity
    wins = [t for t in trades if t.net_pnl > 0]
    losses = [t for t in trades if t.net_pnl <= 0]
    gross_win = sum(t.net_pnl for t in wins)
    gross_loss = -sum(t.net_pnl for t in losses)
    start = result.equity_curve[0][0] if result.equity_curve else 0
    end = result.equity_curve[-1][0] if result.equity_curve else 0
    days = max(0.0, (end - start) / DAY_MS)

    in_market = 0.0
    if trades and result.equity_curve:
        # Share of bars during which at least one position was open.
        spans = sorted((t.entry_time_ms, t.exit_time_ms) for t in trades)
        covered = 0
        cur_start, cur_end = spans[0]
        for s, e in spans[1:]:
            if s <= cur_end:
                cur_end = max(cur_end, e)
            else:
                covered += cur_end - cur_start
                cur_start, cur_end = s, e
        covered += cur_end - cur_start
        in_market = covered / (end - start) if end > start else 0.0

    sharpe = sharpe_ratio(result.equity_curve)
    return {
        "strategy": result.strategy_name,
        "timeframe": cfg.timeframe,
        "symbols": result.symbols,
        "bars": result.bars,
        "period_days": round(days, 2),
        "initial_equity": cfg.initial_equity,
        "final_equity": final_equity,
        "total_return_pct": (final_equity / cfg.initial_equity - 1.0) * 100.0,
        "net_pnl": sum(t.net_pnl for t in trades),
        "fees_paid": sum(t.fees for t in trades),
        "funding_paid": sum(t.funding for t in trades),
        "trades": len(trades),
        "win_rate_pct": (len(wins) / len(trades) * 100.0) if trades else 0.0,
        "profit_factor": (gross_win / gross_loss) if gross_loss > 0 else (math.inf if gross_win > 0 else 0.0),
        "avg_r": fmean(t.r_multiple for t in trades) if trades else 0.0,
        "avg_win": (gross_win / len(wins)) if wins else 0.0,
        "avg_loss": (-gross_loss / len(losses)) if losses else 0.0,
        "avg_bars_held": fmean(t.bars_held for t in trades) if trades else 0.0,
        "max_drawdown_pct": max_drawdown(equity_values) * 100.0,
        "sharpe": sharpe,
        "sharpe_note": None if sharpe is not None
        else f"not computed: needs at least {MIN_DAYS_FOR_SHARPE} days of equity history (have {days:.1f})",
        "time_in_market_pct": in_market * 100.0,
        "signals": result.signals,
        "skipped": dict(result.skipped),
        "funding_settlements_stored": result.funding_actual,
        "funding_settlements_assumed": result.funding_assumed,
        "funding_paid_stored": result.funding_actual_amount,
        "funding_paid_assumed": result.funding_assumed_amount,
        # Provenance: counts and signed amounts (positive = paid) by rate source and by price source.
        # SNAPSHOT_DERIVED is NOT an authoritative historical settlement; ESTIMATED_BAR_CLOSE amounts are
        # estimates, not exact payments. The four stored/assumed fields above are kept for compatibility.
        "funding_by_rate_source": {
            k: {"settlements": result.funding_counts.get(k, 0), "amount": result.funding_amounts.get(k, 0.0)}
            for k in ("EXACT_SETTLEMENT", "SNAPSHOT_DERIVED", "ASSUMED")
        },
        "funding_by_price_source": {
            k: {"settlements": result.funding_price_counts.get(k, 0),
                "amount": result.funding_price_amounts.get(k, 0.0)}
            for k in ("SETTLEMENT_MARK", "ESTIMATED_BAR_CLOSE")
        },
        "funding_reconciliation_error": abs(
            sum(result.funding_amounts.values()) - sum(t.funding for t in trades)
        ),
        "funding_mode": cfg.funding_mode,
        "liquidation": liquidation_diagnostics(result),
        "replayed_symbols": list(result.replayed_symbols),
        "insufficient_data": result.insufficient_data,
        "funding_coverage_summary": {
            "symbols": len(result.funding_coverage),
            "supported": sum(1 for c in result.funding_coverage.values() if c["supported"]),
            "with_known_missing": sum(1 for c in result.funding_coverage.values() if c["known_missing"]),
            "with_ambiguous_gaps": sum(1 for c in result.funding_coverage.values() if c["ambiguous_gaps"]),
            "with_unknown_edges": sum(
                1 for c in result.funding_coverage.values() if c["unknown_leading"] or c["unknown_trailing"]
            ),
            "with_insufficient_evidence": sum(
                1 for c in result.funding_coverage.values() if c["insufficient_evidence"]
            ),
            "excluded_in_strict_mode": dict(sorted(result.funding_excluded.items())),
        },
        "data_gaps": result.data_gaps,
        "by_exit_reason": _group(trades, "exit_reason"),
        "by_direction": _group(trades, "direction"),
        "by_symbol": _group(trades, "symbol"),
    }

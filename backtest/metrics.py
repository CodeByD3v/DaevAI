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
from itertools import pairwise
from statistics import fmean, pstdev

from backtest.models import BacktestResult, TradeRecord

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
        "data_gaps": result.data_gaps,
        "by_exit_reason": _group(trades, "exit_reason"),
        "by_direction": _group(trades, "direction"),
        "by_symbol": _group(trades, "symbol"),
    }
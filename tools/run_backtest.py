"""
Run a backtest on stored candles and print a metrics report.

    python tools/run_backtest.py --timeframe 1h --start 2026-11-05 --end 2026-11-07
    python tools/run_backtest.py --timeframe 15m --start 2026-11-05 --symbols BTCUSDT,ETHUSDT
    python tools/run_backtest.py --timeframe 1h --start 2026-11-05 --out reports/ema_run1

Read-only: it only SELECTs. Run ``python tools/audit_gaps.py`` first so you know
the data has no holes. With ``--out DIR`` it also writes ``metrics.json``,
``trades.csv`` and ``equity.csv``. See docs/BACKTESTING.md for the fill model
and its assumptions.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import math
import sys
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backtest.data import load_bars, load_funding
from backtest.engine import Backtester
from backtest.funding import FundingSchedule
from backtest.metrics import compute_metrics
from backtest.models import BacktestConfig, BacktestResult
from core.config import get_config
from core.database import Database
from strategy.ema_cross import EmaCrossStrategy


def _parse_day(value: str) -> int:
    return int(datetime.strptime(value, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp() * 1000)


def format_report(m: dict[str, object], assumptions: BacktestConfig) -> str:
    def num(key: str, spec: str = ",.2f") -> str:
        v = m[key]
        if isinstance(v, float) and math.isinf(v):
            return "inf"
        return format(v, spec) if isinstance(v, (int, float)) else str(v)

    sharpe = m["sharpe"]
    lines = [
        f"Backtest: {m['strategy']} on {m['timeframe']} bars, {m['symbols']} symbols, {m['period_days']} days",
        "",
        f"  Start equity        {num('initial_equity')}",
        f"  End equity          {num('final_equity')}   ({num('total_return_pct')}%)",
        (
            f"  Trades              {num('trades', ',d')}   win rate {num('win_rate_pct', '.1f')}%   "
            f"profit factor {num('profit_factor')}"
        ),
        f"  Avg R / win / loss  {num('avg_r', '.3f')} / {num('avg_win')} / {num('avg_loss')}",
        f"  Max drawdown        {num('max_drawdown_pct')}%",
        f"  Sharpe (annualised) {format(sharpe, '.2f') if isinstance(sharpe, float) else m['sharpe_note']}",
        f"  Fees / funding paid {num('fees_paid')} / {num('funding_paid')}",
        f"  Avg bars held       {num('avg_bars_held', '.1f')}   time in market {num('time_in_market_pct', '.1f')}%",
        f"  Signals {m['signals']}   skipped {m['skipped'] or 'none'}",
        "",
        "  By exit reason:",
    ]
    for name, g in m["by_exit_reason"].items():  # type: ignore[attr-defined]
        lines.append(f"    {name:<11} {int(g['trades']):>6} trades   net {g['net_pnl']:>12,.2f}   avg R {g['avg_r']:>7.3f}")
    lines.append("  By direction:")
    for name, g in m["by_direction"].items():  # type: ignore[attr-defined]
        lines.append(f"    {name:<11} {int(g['trades']):>6} trades   net {g['net_pnl']:>12,.2f}   "
                     f"win {g['win_rate'] * 100:>5.1f}%")
    stored, assumed = m["funding_settlements_stored"], m["funding_settlements_assumed"]
    lines += [
        "",
        "Assumptions (see docs/BACKTESTING.md):",
        (
            f"  fees taker {assumptions.taker_fee:.4%} maker {assumptions.maker_fee:.4%}, slippage {assumptions.slippage:.4%}, "
            f"leverage {assumptions.leverage:g}x, risk/trade {assumptions.risk_per_trade:.2%}, "
            f"max {assumptions.max_positions} positions"
        ),
        f"  funding: {stored} settlements from stored rates, {assumed} at the assumed {assumptions.assumed_funding_8h:.4%} per 8 h",
        "  liquidation is checked on last-price highs/lows (Binance uses mark price); fills inside a bar are pessimistic",
    ]
    if m["data_gaps"]:
        lines.append(f"  WARNING: {m['data_gaps']} gap(s) in the stored candles; run tools/audit_gaps.py")
    return "\n".join(lines)


def write_outputs(out: Path, result: BacktestResult, metrics: dict[str, object]) -> None:
    out.mkdir(parents=True, exist_ok=True)
    (out / "metrics.json").write_text(json.dumps(metrics, indent=2, default=str), encoding="utf-8")
    with (out / "trades.csv").open("w", newline="", encoding="utf-8") as fh:
        rows = [asdict(t) for t in result.trades]
        writer = csv.DictWriter(fh, fieldnames=list(rows[0]) if rows else ["symbol"])
        writer.writeheader()
        writer.writerows(rows)
    with (out / "equity.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["time_ms", "equity"])
        writer.writerows(result.equity_curve)


async def run(args: argparse.Namespace) -> int:
    config = BacktestConfig(
        timeframe=args.timeframe, initial_equity=args.equity, risk_per_trade=args.risk, leverage=args.leverage,
        max_positions=args.max_positions, taker_fee=args.taker_fee, maker_fee=args.maker_fee, slippage=args.slippage,
        assumed_funding_8h=args.assumed_funding,
    )
    start_ms = _parse_day(args.start)
    end_ms = _parse_day(args.end) if args.end else int(datetime.now(timezone.utc).timestamp() * 1000)
    symbols = [s.strip().upper() for s in args.symbols.split(",")] if args.symbols and args.symbols.lower() != "all" else None

    db = Database(get_config().resolved_database_url)
    await db.start()
    try:
        bars = await load_bars(db, args.timeframe, start_ms, end_ms, symbols)
        if not bars:
            print("No candles found for that window and timeframe.", file=sys.stderr)
            return 1
        stored = await load_funding(db, list(bars), start_ms, end_ms)
    finally:
        await db.stop()

    strategy = EmaCrossStrategy(fast=args.fast, slow=args.slow, stop_atr=args.stop_atr, target_atr=args.target_atr,
                                max_bars=args.max_bars)
    funding = FundingSchedule(config.assumed_funding_8h, config.funding_interval_ms, stored)
    result = Backtester(config, strategy, funding).run(bars)
    metrics = compute_metrics(result)
    print(format_report(metrics, config))
    if args.out:
        write_outputs(Path(args.out), result, metrics)
        print(f"\nWrote metrics.json, trades.csv and equity.csv to {args.out}")
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description="Backtest the EMA-crossover baseline on stored candles (read-only).")
    p.add_argument("--timeframe", default="1h", choices=["1m", "5m", "15m", "1h", "4h"])
    p.add_argument("--start", required=True, help="YYYY-MM-DD (UTC)")
    p.add_argument("--end", default=None, help="YYYY-MM-DD (UTC, exclusive). Default: now.")
    p.add_argument("--symbols", default="all", help="Comma-separated, or 'all'.")
    p.add_argument("--equity", type=float, default=10_000.0)
    p.add_argument("--risk", type=float, default=0.01, help="Fraction of equity risked per trade.")
    p.add_argument("--leverage", type=float, default=3.0)
    p.add_argument("--max-positions", type=int, default=10)
    p.add_argument("--taker-fee", type=float, default=0.0005)
    p.add_argument("--maker-fee", type=float, default=0.0002)
    p.add_argument("--slippage", type=float, default=0.0005)
    p.add_argument("--assumed-funding", type=float, default=0.0001, help="Per 8 h, where no stored rate exists.")
    p.add_argument("--fast", type=int, default=12)
    p.add_argument("--slow", type=int, default=26)
    p.add_argument("--stop-atr", type=float, default=2.0)
    p.add_argument("--target-atr", type=float, default=3.0)
    p.add_argument("--max-bars", type=int, default=48)
    p.add_argument("--out", default=None, help="Directory for metrics.json, trades.csv, equity.csv.")
    return asyncio.run(run(p.parse_args()))


if __name__ == "__main__":
    sys.exit(main())
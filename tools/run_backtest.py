"""
Run a backtest on stored candles and print a metrics report.

    python tools/run_backtest.py --timeframe 1h --start 2026-11-05 --end 2026-11-07
    python tools/run_backtest.py --timeframe 15m --start 2026-11-05 --symbols BTCUSDT,ETHUSDT
    python tools/run_backtest.py --timeframe 1h --start 2026-11-05 --out reports/ema_run1

Read-only: it only SELECTs. Run ``python tools/audit_gaps.py`` first so you know
the data has no holes. The runner validates exact requested-window coverage
before replay and excludes insufficient symbols. With ``--out DIR`` it also
writes a run manifest, metrics, coverage, trades and equity.
See docs/BACKTESTING.md for the fill model
and its assumptions.
"""

from __future__ import annotations

import argparse
import asyncio
import math
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backtest.data import (
    FundingDataError,
    FundingHistory,
    ResearchBars,
    available_symbols,
    load_funding_history,
    load_research_bars,
)
from backtest.engine import Backtester
from backtest.funding import FundingSchedule
from backtest.metrics import buy_and_hold, compute_metrics
from backtest.models import BacktestConfig, BacktestResult
from backtest.universe import UNIVERSES, UniverseSelection, select_universe
from core.config import get_config
from core.database import Database
from strategy.ema_cross import EmaCrossStrategy
from tools.backtest_report import (
    ResearchInputs,
    ResearchWindow,
    make_manifest,
    publish_report,
    read_schema_revisions,
)


def _parse_day(value: str) -> int:
    return int(datetime.strptime(value, "%Y-%m-%d").replace(tzinfo=UTC).timestamp() * 1000)


def format_report(m: dict[str, object], assumptions: BacktestConfig, universe: UniverseSelection | None = None) -> str:
    def num(key: str, spec: str = ",.2f") -> str:
        v = m[key]
        if isinstance(v, float) and math.isinf(v):
            return "inf"
        return format(v, spec) if isinstance(v, (int, float)) else str(v)

    sharpe = m["sharpe"]
    lines = [
        f"Backtest: {m['strategy']} on {m['timeframe']} bars, {m['symbols']} symbols, {m['period_days']} days",
        *_universe_lines(m, universe),
        "",
        f"  Start equity        {num('initial_equity')}",
        *_benchmark_lines(m),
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
        (
            f"  funding ({m['funding_mode']}): {stored} settlements from stored rates ({m['funding_paid_stored']:,.2f} paid), "
            f"{assumed} at the assumed {assumptions.assumed_funding_8h:.4%} per 8 h "
            f"({m['funding_paid_assumed']:,.2f} paid)"
        ),
        *_funding_provenance_lines(m),
        "  liquidation is checked on last-price highs/lows (Binance uses mark price); fills inside a bar are pessimistic",
    ]
    if m["data_gaps"]:
        lines.append(f"  WARNING: {m['data_gaps']} gap(s) in the stored candles; run tools/audit_gaps.py")
    return "\n".join(lines)


def _benchmark_lines(m: dict[str, object]) -> list[str]:
    bh = m.get("buy_and_hold")
    if not isinstance(bh, dict) or bh.get("equal_weight_pct") is None:
        return []
    line = f"  Buy-and-hold        equal-weight {bh['equal_weight_pct']:+.1f}%"
    if bh.get("btc_pct") is not None:
        line += f"   BTC {bh['btc_pct']:+.1f}%"
    return [line + "   (no costs, no leverage; context only)"]


def _universe_lines(m: dict[str, object], universe: UniverseSelection | None) -> list[str]:
    lines = []
    if universe is not None:
        details = m.get("universe")
        traded = len(universe.selected)
        coverage_excluded = 0
        if isinstance(details, dict):
            traded = int(details.get("traded", traded))
            excluded_coverage = details.get("coverage_excluded", {})
            coverage_excluded = len(excluded_coverage) if isinstance(excluded_coverage, dict) else 0
        line = f"  Universe: {universe.universe} ({traded} replayed"
        if universe.excluded:
            line += f", {len(universe.excluded)} excluded"
            if universe.unclassified:
                line += f", of which {len(universe.unclassified)} not in the symbols table"
        if coverage_excluded:
            line += f", {coverage_excluded} excluded for verified coverage"
        funding_excluded = details.get("funding_excluded") if isinstance(details, dict) else None
        if funding_excluded:
            line += f", {len(funding_excluded)} excluded for unsupported strict funding coverage"
        lines.append(line + ")")
    warm = m.get("warmup_bars", 0)
    lines.append(f"  Warm-up: {warm} earlier bars fed to the strategy, not traded" if warm else "  Warm-up: none")
    return lines


def _funding_provenance_lines(m: dict[str, object]) -> list[str]:
    rate = m["funding_by_rate_source"]
    price = m["funding_by_price_source"]
    cov = m["funding_coverage_summary"]
    out = [
        "  funding by rate source: " + ", ".join(
            f"{k.lower()} {v['settlements']} ({v['amount']:,.2f})" for k, v in rate.items()  # type: ignore[attr-defined]
        ),
        "  funding by price source: " + ", ".join(
            f"{k.lower()} {v['settlements']} ({v['amount']:,.2f})" for k, v in price.items()  # type: ignore[attr-defined]
        ) + "  (ESTIMATED_BAR_CLOSE amounts are estimates, not exact payments)",
        (
            f"  funding coverage: {cov['supported']}/{cov['symbols']} symbols supported; "  # type: ignore[index]
            f"known missing {cov['with_known_missing']}, ambiguous {cov['with_ambiguous_gaps']}, "  # type: ignore[index]
            f"unknown edges {cov['with_unknown_edges']}, insufficient {cov['with_insufficient_evidence']}"  # type: ignore[index]
        ),
    ]
    excluded = cov["excluded_in_strict_mode"]  # type: ignore[index]
    if excluded:
        out.append(f"  STRICT: {len(excluded)} symbol(s) excluded for unsupported funding coverage")  # type: ignore[arg-type]
    return out


async def run(args: argparse.Namespace) -> int:
    started_at = datetime.now(UTC)
    out = Path(args.out) if args.out else None
    if out is not None:
        try:
            out.mkdir(parents=True)
        except FileExistsError:
            print(f"Output path already exists: {out}. Choose an unused --out path. No run started.", file=sys.stderr)
            return 1

    config = BacktestConfig(
        timeframe=args.timeframe, initial_equity=args.equity, risk_per_trade=args.risk, leverage=args.leverage,
        max_positions=args.max_positions, taker_fee=args.taker_fee, maker_fee=args.maker_fee, slippage=args.slippage,
        assumed_funding_8h=args.assumed_funding, funding_mode=args.funding_mode,
    )
    start_ms = _parse_day(args.start)
    end_ms = _parse_day(args.end) if args.end else int(datetime.now(UTC).timestamp() * 1000)
    symbols = [s.strip().upper() for s in args.symbols.split(",")] if args.symbols and args.symbols.lower() != "all" else None

    strategy = EmaCrossStrategy(fast=args.fast, slow=args.slow, stop_atr=args.stop_atr, target_atr=args.target_atr,
                                max_bars=args.max_bars)
    warmup = 0 if args.no_warmup else int(getattr(strategy, "warmup_bars", 0)) + 1
    load_start_ms = start_ms - warmup * config.bar_ms
    window = ResearchWindow(symbols, start_ms, end_ms, load_start_ms, warmup)
    allow_snapshot_fallback = args.allow_snapshot_funding and config.funding_mode != "strict"

    db = Database(get_config().resolved_database_url)
    await db.start()
    history = None
    reason = None
    exit_code = 0
    try:
        schema_revisions = await read_schema_revisions(db) if out is not None else None
        candidates = symbols if symbols is not None else await available_symbols(db, args.timeframe, start_ms, end_ms)
        selection = await select_universe(db, candidates, args.universe)
        research = await load_research_bars(
            db, args.timeframe, requested_start_ms=start_ms, requested_end_ms=end_ms,
            data_start_ms=load_start_ms, symbols=selection.selected, required_warmup_bars=warmup,
        ) if selection.selected else ResearchBars({}, {}, {})
        if not selection.selected:
            print("No symbols left after applying the universe filter.", file=sys.stderr)
            reason, exit_code = "no_symbols_in_universe", 1
        elif not research.bars:
            print("No symbols have sufficient verified coverage for this research window.", file=sys.stderr)
            for symbol, exclusion in sorted(research.excluded.items())[:20]:
                print(f"  {symbol}: {exclusion}", file=sys.stderr)
            reason, exit_code = "insufficient_candle_coverage", 2
        else:
            try:
                history = await load_funding_history(
                    db, list(research.bars), start_ms, end_ms, allow_snapshot_fallback=allow_snapshot_fallback,
                )
            except FundingDataError as exc:
                print(f"Funding history unavailable: {exc}", file=sys.stderr)
                reason, exit_code = "funding_history_unavailable", 2
    finally:
        await db.stop()

    inputs = ResearchInputs(candidates, selection, research, history)
    result = None
    metrics: dict[str, object] = {}
    if history is not None:
        result, metrics = _replay(config, strategy, window, inputs, history)
        if result.insufficient_data:
            reason, exit_code = "strict_funding_coverage", 2

    if out is not None:
        manifest = make_manifest(
            started_at=started_at, config=config, strategy=strategy, window=window, inputs=inputs,
            allow_snapshot_fallback=allow_snapshot_fallback, schema_revisions=schema_revisions,
            result=result, reason=reason, exit_code=exit_code,
        )
        publish_report(out, manifest, result, metrics)
        if result is None:
            print(f"\nWrote manifest.json to {out}")
        else:
            print(f"\nWrote manifest.json, metrics.json, coverage.json, trades.csv and equity.csv to {out}")
    return exit_code


def _replay(
    config: BacktestConfig, strategy: EmaCrossStrategy, window: ResearchWindow, inputs: ResearchInputs,
    history: FundingHistory,
) -> tuple[BacktestResult, dict[str, object]]:
    selection = inputs.selection
    research = inputs.candles
    bars = research.bars
    funding = FundingSchedule(
        config.assumed_funding_8h, config.funding_interval_ms, history.settlements, strict=config.funding_mode == "strict",
        issues=history.issues,
    )
    if history.settlement_table_missing:
        print("WARNING: funding_settlements is missing; funding is snapshot-derived or assumed only.", file=sys.stderr)
    result = Backtester(config, strategy, funding).run(bars, trade_from_ms=window.start_ms if window.warmup_bars else None)
    # Everything reported below describes the symbols actually replayed (strict funding exclusions removed).
    replayed = {s: bars[s] for s in result.replayed_symbols}
    metrics = compute_metrics(result)
    metrics["funding_settlement_table_missing"] = history.settlement_table_missing
    metrics["warmup_bars"] = result.warmup_bars
    metrics["buy_and_hold"] = buy_and_hold(replayed, window.start_ms)
    metrics["universe"] = {
        "name": selection.universe, "traded": len(replayed), "coverage_qualified": len(bars),
        "excluded": selection.excluded, "unclassified": selection.unclassified,
        "coverage_excluded": research.excluded, "funding_excluded": dict(result.funding_excluded),
    }
    coverage = research.coverage_dict()
    for symbol, reason in result.funding_excluded.items():
        if symbol in coverage:
            coverage[symbol] = {**coverage[symbol], "funding_excluded": reason}
    metrics["coverage"] = coverage
    metrics["coverage_summary"] = {
        "requested_start_ms": window.start_ms,
        "requested_end_ms": window.end_ms,
        "universe_candidates": len(selection.selected),
        "coverage_qualified_symbols": len(bars),
        "funding_excluded_symbols": len(result.funding_excluded),
        "qualified_symbols": len(replayed),
        "excluded_symbols": len(research.excluded),
    }
    print(format_report(metrics, config, selection))
    if result.insufficient_data:
        print(f"\nINSUFFICIENT DATA: {result.insufficient_data}", file=sys.stderr)
        for symbol, reason in sorted(result.funding_excluded.items())[:20]:
            print(f"  {symbol}: {reason}", file=sys.stderr)
    elif research.excluded:
        print("\nCoverage exclusions (not replayed):")
        for symbol, reason in sorted(research.excluded.items())[:20]:
            print(f"  {symbol}: {reason}")
        if len(research.excluded) > 20:
            print(f"  ... and {len(research.excluded) - 20} more (see coverage.json)")
    return result, metrics


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Backtest the EMA-crossover baseline on stored candles (read-only).")
    p.add_argument("--timeframe", default="1h", choices=["1m", "5m", "15m", "1h", "4h"])
    p.add_argument("--start", required=True, help="YYYY-MM-DD (UTC)")
    p.add_argument("--end", default=None, help="YYYY-MM-DD (UTC, exclusive). Default: now.")
    p.add_argument("--symbols", default="all", help="Comma-separated, or 'all'.")
    p.add_argument("--universe", default="all", choices=list(UNIVERSES),
                   help="Eligibility rule from the symbols table (docs/BACKTESTING.md). Default: all.")
    p.add_argument("--no-warmup", action="store_true",
                   help="Do not load bars before --start to warm the strategy up (old behaviour).")
    p.add_argument("--equity", type=float, default=10_000.0)
    p.add_argument("--risk", type=float, default=0.01, help="Fraction of equity risked per trade.")
    p.add_argument("--leverage", type=float, default=3.0)
    p.add_argument("--max-positions", type=int, default=10)
    p.add_argument("--taker-fee", type=float, default=0.0005)
    p.add_argument("--maker-fee", type=float, default=0.0002)
    p.add_argument("--slippage", type=float, default=0.0005)
    p.add_argument("--assumed-funding", type=float, default=0.0001, help="Per 8 h, where no stored rate exists.")
    p.add_argument("--funding-mode", choices=["compat", "strict"], default="compat",
                   help="strict: exact settlements only; symbols without supported coverage are excluded "
                        "(research). compat: assume --assumed-funding where nothing is stored (exploratory).")
    p.add_argument("--allow-snapshot-funding", action="store_true",
                   help="compat only: continue on a database without funding_settlements (non-authoritative).")
    p.add_argument("--fast", type=int, default=12)
    p.add_argument("--slow", type=int, default=26)
    p.add_argument("--stop-atr", type=float, default=2.0)
    p.add_argument("--target-atr", type=float, default=3.0)
    p.add_argument("--max-bars", type=int, default=48)
    p.add_argument("--out", default=None, help="Unused output path for the manifest and available report artifacts.")
    return p


def main() -> int:
    return asyncio.run(run(build_parser().parse_args()))


if __name__ == "__main__":
    sys.exit(main())

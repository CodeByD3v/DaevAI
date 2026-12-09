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
import csv
import hashlib
import json
import math
import sys
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backtest.data import (
    FundingDataError,
    FundingHistory,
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
from storage.run_log import detect_code_version
from strategy.base import Bar
from strategy.ema_cross import EmaCrossStrategy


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


def _run_manifest(
    args: argparse.Namespace,
    selection: UniverseSelection,
    bars: dict[str, list[Bar]],
    replayed: dict[str, list[Bar]],
    history: FundingHistory,
    *,
    start_ms: int,
    end_ms: int,
    load_start_ms: int,
    warmup: int,
) -> dict[str, object]:
    selected = sorted(set(selection.selected))
    input_digest = hashlib.sha256()

    def hash_record(*values: object) -> None:
        input_digest.update(json.dumps(values, separators=(",", ":")).encode("utf-8"))
        input_digest.update(b"\n")

    # Fingerprint normalized inputs without copying candle histories or querying the database again.
    for symbol, series in sorted(bars.items()):
        for bar in series:
            hash_record("bar", symbol, bar.open_time_ms, bar.open, bar.high, bar.low,
                        bar.close, bar.volume, bar.taker_buy_volume)
    for symbol, settlements in sorted(history.settlements.items()):
        for settlement in settlements:
            hash_record("funding", symbol, *settlement)
    for symbol, times in sorted(history.issues.items()):
        for time_ms in times:
            hash_record("funding_issue", symbol, time_ms)

    return {
        "schema_version": 1,
        "code_version": detect_code_version(full=True),
        "arguments": vars(args),
        "requested_start_ms": start_ms,
        "requested_end_ms_exclusive": end_ms,
        "load_start_ms": load_start_ms,
        "required_warmup_bars": warmup,
        "universe_symbols": selected,
        "universe_symbols_sha256": hashlib.sha256(
            json.dumps(selected, separators=(",", ":")).encode("utf-8"),
        ).hexdigest(),
        "coverage_qualified_symbols": sorted(bars),
        "replayed_symbols": sorted(replayed),
        "row_counts": {
            "coverage_qualified_candles": sum(map(len, bars.values())),
            "replayed_candles": sum(map(len, replayed.values())),
            "funding_observations": sum(map(len, history.settlements.values())),
            "funding_issue_times": sum(map(len, history.issues.values())),
        },
        "funding_source": history.source,
        "funding_settlement_table_missing": history.settlement_table_missing,
        "inputs_sha256": input_digest.hexdigest(),
    }


def write_outputs(
    out: Path, result: BacktestResult, metrics: dict[str, object], manifest: dict[str, object],
) -> None:
    out.mkdir(parents=True, exist_ok=True)
    (out / "metrics.json").write_text(json.dumps(metrics, indent=2, default=str), encoding="utf-8")
    coverage = metrics.get("coverage")
    if isinstance(coverage, dict):
        (out / "coverage.json").write_text(json.dumps(coverage, indent=2, default=str), encoding="utf-8")
    with (out / "trades.csv").open("w", newline="", encoding="utf-8") as fh:
        rows = [asdict(t) for t in result.trades]
        writer = csv.DictWriter(fh, fieldnames=list(rows[0]) if rows else ["symbol"])
        writer.writeheader()
        writer.writerows(rows)
    with (out / "equity.csv").open("w", newline="", encoding="utf-8") as fh:
        curve_writer = csv.writer(fh)
        curve_writer.writerow(["time_ms", "equity"])
        curve_writer.writerows(result.equity_curve)
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")


async def run(args: argparse.Namespace) -> int:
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

    db = Database(get_config().resolved_database_url)
    await db.start()
    try:
        candidates = symbols if symbols is not None else await available_symbols(db, args.timeframe, start_ms, end_ms)
        selection = await select_universe(db, candidates, args.universe)
        if not selection.selected:
            print("No symbols left after applying the universe filter.", file=sys.stderr)
            return 1
        research = await load_research_bars(
            db,
            args.timeframe,
            requested_start_ms=start_ms,
            requested_end_ms=end_ms,
            data_start_ms=load_start_ms,
            symbols=selection.selected,
            required_warmup_bars=warmup,
        )
        bars = research.bars
        if not bars:
            print("No symbols have sufficient verified coverage for this research window.", file=sys.stderr)
            for symbol, reason in sorted(research.excluded.items())[:20]:
                print(f"  {symbol}: {reason}", file=sys.stderr)
            return 2
        try:
            history = await load_funding_history(
                db, list(bars), start_ms, end_ms,
                allow_snapshot_fallback=args.allow_snapshot_funding and args.funding_mode != "strict",
            )
        except FundingDataError as exc:
            print(f"Funding history unavailable: {exc}", file=sys.stderr)
            return 2
    finally:
        await db.stop()

    funding = FundingSchedule(
        config.assumed_funding_8h, config.funding_interval_ms, history.settlements, strict=config.funding_mode == "strict",
        issues=history.issues,
    )
    if history.settlement_table_missing:
        print("WARNING: funding_settlements is missing; funding is snapshot-derived or assumed only.", file=sys.stderr)
    result = Backtester(config, strategy, funding).run(bars, trade_from_ms=start_ms if warmup else None)
    # Everything reported below describes the symbols actually replayed (strict funding exclusions removed).
    replayed = {s: bars[s] for s in result.replayed_symbols}
    metrics = compute_metrics(result)
    metrics["funding_settlement_table_missing"] = history.settlement_table_missing
    metrics["warmup_bars"] = result.warmup_bars
    metrics["buy_and_hold"] = buy_and_hold(replayed, start_ms)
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
        "requested_start_ms": start_ms,
        "requested_end_ms": end_ms,
        "universe_candidates": len(selection.selected),
        "coverage_qualified_symbols": len(bars),
        "funding_excluded_symbols": len(result.funding_excluded),
        "qualified_symbols": len(replayed),
        "excluded_symbols": len(research.excluded),
    }
    print(format_report(metrics, config, selection))
    if args.out:
        manifest = _run_manifest(
            args, selection, bars, replayed, history, start_ms=start_ms, end_ms=end_ms,
            load_start_ms=load_start_ms, warmup=warmup,
        )
        write_outputs(Path(args.out), result, metrics, manifest)
    if result.insufficient_data:
        print(f"\nINSUFFICIENT DATA: {result.insufficient_data}", file=sys.stderr)
        for symbol, reason in sorted(result.funding_excluded.items())[:20]:
            print(f"  {symbol}: {reason}", file=sys.stderr)
        return 2
    if research.excluded:
        print("\nCoverage exclusions (not replayed):")
        for symbol, reason in sorted(research.excluded.items())[:20]:
            print(f"  {symbol}: {reason}")
        if len(research.excluded) > 20:
            print(f"  ... and {len(research.excluded) - 20} more (see coverage.json)")
    if args.out:
        print(f"\nWrote manifest.json, metrics.json, coverage.json, trades.csv and equity.csv to {args.out}")
    return 0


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
    p.add_argument("--out", default=None, help="Directory for the manifest, metrics, coverage, trades and equity.")
    return p


def main() -> int:
    return asyncio.run(run(build_parser().parse_args()))


if __name__ == "__main__":
    sys.exit(main())

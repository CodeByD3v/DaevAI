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
import json
import math
import sys
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backtest.data import (
    FUNDING_READ_PAD_MS,
    FundingDataError,
    FundingHistory,
    ResearchBars,
    available_symbols,
    load_funding_history,
    load_research_bars,
    load_research_marks,
)
from backtest.diagnostics import ReplayDiagnostics
from backtest.engine import Backtester, funding_qualification
from backtest.funding import FundingSchedule
from backtest.mark import MarkHistoryError
from backtest.metrics import buy_and_hold, compute_metrics
from backtest.models import BacktestConfig, BacktestResult
from backtest.universe import UNIVERSES, UniverseSelection, select_universe
from core.config import get_config
from core.database import Database, SessionProvider
from strategy.ema_cross import EmaCrossStrategy
from tools.backtest_intake import BoundRead, load_evidence
from tools.backtest_report import (
    ResearchInputs,
    ResearchWindow,
    _fingerprint_inputs,
    _hash_json,
    intake_scope,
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
        "  Historical trade-price liquidation and legacy opening sizing"
        if assumptions.liquidation_source == "trade"
        else "  Mark-price liquidation triggers with simulated trade-price execution proxies",
        f"  Liquidation diagnostics {m['liquidation']}",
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


async def _read_inputs(
    db: SessionProvider, config: BacktestConfig, window: ResearchWindow, universe: str,
    *, allow_snapshot_fallback: bool, dataset: dict[str, object] | None, closed_through: int | None,
) -> tuple[ResearchInputs, str | None, int]:
    candidates = window.requested_symbols
    if candidates is None:
        candidates = await available_symbols(db, config.timeframe, window.start_ms, window.end_ms)
    selection = await select_universe(db, candidates, universe)
    research = await load_research_bars(
        db, config.timeframe, requested_start_ms=window.start_ms, requested_end_ms=window.end_ms,
        data_start_ms=window.load_start_ms, symbols=selection.selected, required_warmup_bars=window.warmup_bars,
    ) if selection.selected else ResearchBars({}, {}, {})
    inputs = ResearchInputs(candidates, selection, research, None, dataset=dataset, closed_through_ms=closed_through)
    if not selection.selected:
        return inputs, "no_symbols_in_universe", 1
    if not research.bars:
        return inputs, "insufficient_candle_coverage", 2
    qualified = sorted(research.bars)
    if closed_through is not None:
        try:
            marks = await load_research_marks(
                db, config.timeframe, research, window.start_ms, window.end_ms, closed_through,
            )
        except MarkHistoryError as exc:
            return inputs, exc.reason, 2
        inputs = replace(inputs, marks=marks)
        qualified = sorted(marks.bars)
        if not qualified:
            return inputs, "insufficient_mark_coverage", 2
    try:
        history = await load_funding_history(
            db, qualified, window.start_ms, window.end_ms, allow_snapshot_fallback=allow_snapshot_fallback,
        )
    except FundingDataError:
        return inputs, "funding_history_unavailable", 2
    return replace(inputs, funding=history), None, 0


def _schedule(config: BacktestConfig, history: FundingHistory) -> FundingSchedule:
    return FundingSchedule(
        config.assumed_funding_8h, config.funding_interval_ms, history.settlements,
        strict=config.funding_mode == "strict", issues=history.issues,
    )


async def run(args: argparse.Namespace) -> int:
    started_at = datetime.now(UTC)
    out = Path(args.out) if args.out else None
    capture = getattr(args, "trade_diagnostics", False) and not args.intake
    if capture and out is None:
        print("--trade-diagnostics requires --out.", file=sys.stderr)
        return 1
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
        liquidation_source=args.liquidation_source,
    )
    start_ms = _parse_day(args.start)
    now = int(started_at.timestamp() * 1000)
    end_ms = _parse_day(args.end) if args.end else now
    symbols = (sorted({s.strip().upper() for s in args.symbols.split(",") if s.strip()})
               if args.symbols and args.symbols.lower() != "all" else None)

    strategy = EmaCrossStrategy(fast=args.fast, slow=args.slow, stop_atr=args.stop_atr, target_atr=args.target_atr,
                                max_bars=args.max_bars)
    warmup = 0 if args.no_warmup else int(getattr(strategy, "warmup_bars", 0)) + 1
    load_start_ms = start_ms - warmup * config.bar_ms
    allow_snapshot = args.allow_snapshot_funding and config.funding_mode != "strict"
    window = ResearchWindow(symbols, start_ms, end_ms, load_start_ms, warmup)
    inputs = ResearchInputs(symbols or [], UniverseSelection(args.universe, []), ResearchBars({}, {}, {}), None)
    classification = "legacy_comparison_only"
    closed_through = None
    dataset = None
    schema = None
    evidence = None
    reason = None
    exit_code = 0

    try:
        if config.liquidation_source == "mark":
            if args.history_network != "mainnet":
                raise MarkHistoryError("mark_source_unverified", "Mark CLI requires --history-network mainnet")
            evidence = load_evidence(args.history_evidence, intake=args.intake)
            closed_through = min(now, evidence.closed_through_ms)
            if not args.end:
                end_ms = min(closed_through, evidence.authorized_end_ms_exclusive - FUNDING_READ_PAD_MS - 1)
                end_ms = end_ms // config.bar_ms * config.bar_ms
                window = replace(window, end_ms=end_ms)
            evidence.check_scope(
                timeframe=config.timeframe, universe=args.universe, symbols=symbols,
                start=start_ms, end=end_ms, warmup_start=load_start_ms, closed_through=closed_through,
            )
            dataset = {**evidence.public_record(args.history_evidence), "timeframe": config.timeframe}
            classification = evidence.classification
        elif args.intake or args.history_network or args.history_evidence:
            raise MarkHistoryError("invalid_liquidation_options", "Evidence arguments require mark mode")
        settings = get_config()
        url = settings.resolved_database_url
        if evidence is not None:
            evidence.check_connection(url, testnet=settings.binance_testnet)
        db = Database(url)
        try:
            await db.start()
            if evidence is None:
                schema = await read_schema_revisions(db) if out is not None else None
                inputs, reason, exit_code = await _read_inputs(
                    db, config, window, args.universe, allow_snapshot_fallback=allow_snapshot,
                    dataset=None, closed_through=None,
                )
            else:
                async with db.session() as session:
                    reader = BoundRead(session)
                    await reader.verify_identity(evidence)
                    schema = await read_schema_revisions(reader)
                    inputs, reason, exit_code = await _read_inputs(
                        reader, config, window, args.universe, allow_snapshot_fallback=allow_snapshot,
                        dataset=dataset, closed_through=min(end_ms, closed_through or end_ms),
                    )
        finally:
            await db.stop()
    except MarkHistoryError as exc:
        reason, exit_code = exc.reason, 2
        print(str(exc), file=sys.stderr)

    result = None
    metrics: dict[str, object] = {}
    content_sha = scope_sha = None
    pins_matched = None
    funding = _schedule(config, inputs.funding) if inputs.funding is not None else None
    scope_funding = None
    if evidence is not None and funding is not None:
        try:
            funding.validate_mark_replay(config.bar_ms)
        except ValueError as exc:
            reason, exit_code = "funding_history_unavailable", 2
            print(str(exc), file=sys.stderr)
            funding = None
            inputs = replace(inputs, funding=None)
    if evidence is not None and (exit_code == 0 or inputs.dataset is not None):
        scope_funding = funding_qualification(
            funding, {sym: inputs.candles.bars[sym] for sym in inputs.marks.bars}, config.bar_ms, start_ms,
        ) if funding is not None and inputs.marks is not None else ({}, {})
        scope = intake_scope(
            window, inputs, config, snapshot_fallback=allow_snapshot,
            funding_coverage=scope_funding[0], funding_excluded=scope_funding[1],
        )
        content_sha, scope_sha = _fingerprint_inputs(inputs), _hash_json(scope)
        if args.intake:
            report: dict[str, object] = {
                "schema_version": 3, "outcome": "intake_only" if exit_code == 0 else "insufficient_data",
                "reason": reason, "inputs_sha256": content_sha, "intake_scope_sha256": scope_sha,
                "intake_scope": scope, "database_schema_revisions": schema,
            }
            if out is not None:
                publish_report(out, report, None, {})
            else:
                print(json.dumps(report, indent=2, sort_keys=True))
            return exit_code
        if exit_code == 0:
            try:
                evidence.verify_pins(content_sha, scope_sha)
            except MarkHistoryError as exc:
                pins_matched = False
                reason, exit_code = exc.reason, 2
                print(str(exc), file=sys.stderr)
            else:
                pins_matched = True
    elif args.intake:
        print(f"Intake failed ({reason}).", file=sys.stderr)
        return exit_code

    if funding is not None and inputs.funding is not None and exit_code == 0:
        try:
            result, metrics = _replay(
                config, strategy, window, inputs, inputs.funding, funding, classification, scope_funding,
                capture_diagnostics=capture,
            )
        except MarkHistoryError as exc:
            print(str(exc), file=sys.stderr)
            reason, exit_code = exc.reason, 2
        if result is not None and result.insufficient_data:
            reason, exit_code = "strict_funding_coverage", 2
    if reason:
        print(f"INSUFFICIENT DATA: {reason}", file=sys.stderr)
        exclusions = {**inputs.candles.excluded, **(inputs.marks.excluded if inputs.marks else {})}
        for symbol, detail in sorted(exclusions.items())[:20]:
            print(f"  {symbol}: {detail}", file=sys.stderr)

    if out is not None:
        manifest = make_manifest(
            started_at=started_at, config=config, strategy=strategy, window=window, inputs=inputs,
            allow_snapshot_fallback=allow_snapshot, schema_revisions=schema,
            result=result, reason=reason, exit_code=exit_code,
            input_sha256=content_sha, intake_scope_sha256=scope_sha, pins_matched=pins_matched,
        )
        publish_result = result if exit_code == 0 or config.liquidation_source == "trade" else None
        diagnostics = None
        if capture:
            if exit_code:
                diagnostics = ReplayDiagnostics("rejected", ("base_replay_rejected",))
            elif result is not None:
                diagnostics = result.diagnostics
            if diagnostics is None:
                diagnostics = ReplayDiagnostics("unavailable", ("no_executable_observations",))
        publish_report(out, manifest, publish_result, metrics, diagnostics=diagnostics)
        print(f"\nWrote manifest.json to {out}")
    return exit_code


def _replay(
    config: BacktestConfig, strategy: EmaCrossStrategy, window: ResearchWindow, inputs: ResearchInputs,
    history: FundingHistory, funding: FundingSchedule, classification: str,
    funding_scope: tuple[dict[str, dict[str, object]], dict[str, str]] | None,
    *, capture_diagnostics: bool = False,
) -> tuple[BacktestResult, dict[str, object]]:
    selection = inputs.selection
    research = inputs.candles
    bars = research.bars
    if history.settlement_table_missing:
        print("WARNING: funding_settlements is missing; funding is snapshot-derived or assumed only.", file=sys.stderr)
    engine = Backtester(config, strategy, funding)
    if config.liquidation_source == "mark":
        assert inputs.marks is not None
        result = engine._run(
            bars, window.start_ms, inputs.marks, classification, funding_scope=funding_scope,
            capture_diagnostics=capture_diagnostics,
        )
        if result.insufficient_data:
            return result, {}
    else:
        result = engine.run(
            bars, trade_from_ms=window.start_ms if window.warmup_bars else None,
            capture_diagnostics=capture_diagnostics,
        )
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
        "mark_qualified": len(inputs.marks.bars) if inputs.marks is not None else None,
        "mark_excluded": result.mark_excluded,
    }
    coverage = research.coverage_dict()
    if inputs.marks is not None:
        for symbol in selection.selected:
            coverage.setdefault(symbol, {})
            coverage[symbol]["mark"] = result.mark_coverage.get(symbol, {"status": "not_assessed"})
            coverage[symbol]["funding"] = result.funding_coverage.get(symbol, {"status": "not_assessed"})
            coverage[symbol]["replayed"] = symbol in replayed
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
    elif research.excluded or result.mark_excluded:
        all_exclusions = {**research.excluded, **result.mark_excluded}
        print("\nCoverage exclusions (not replayed):")
        for symbol, reason in sorted(all_exclusions.items())[:20]:
            print(f"  {symbol}: {reason}")
        if len(all_exclusions) > 20:
            print(f"  ... and {len(all_exclusions) - 20} more (see coverage.json)")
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
    p.add_argument("--liquidation-source", choices=("mark", "trade"), default="mark",
                   help="Mark history (default) or explicitly labelled historical trade-price compatibility.")
    p.add_argument("--history-network", choices=("mainnet", "testnet"),
                   help="Mark replay requires mainnet; tests use an admitted synthetic dataset.")
    p.add_argument("--history-evidence", help="Evidence ID in the owner-managed DAEVAI_P1A_EVIDENCE_DIR.")
    p.add_argument("--intake", action="store_true",
                   help="Read authorized coverage and propose digests without evaluating the strategy.")
    p.add_argument("--trade-diagnostics", action="store_true",
                   help="Publish versioned trade diagnostics with --out. Has no effect on intake.")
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
    parser = build_parser()
    try:
        return asyncio.run(run(parser.parse_args()))
    except ValueError as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    sys.exit(main())

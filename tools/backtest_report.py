"""Build and publish reproducible backtest reports in a reserved output directory."""

from __future__ import annotations

import asyncio
import csv
import hashlib
import json
import math
import platform
from dataclasses import asdict, dataclass
from datetime import datetime
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from backtest.data import FundingHistory, ResearchBars
from backtest.models import BacktestConfig, BacktestResult
from backtest.universe import UniverseSelection
from core.database import Database
from storage.run_log import detect_code_provenance
from strategy.ema_cross import EmaCrossStrategy

_DEPENDENCIES = ("SQLAlchemy", "asyncpg", "aiosqlite", "greenlet", "pydantic", "pydantic-settings", "alembic")


@dataclass(frozen=True, slots=True)
class ResearchWindow:
    requested_symbols: list[str] | None  # None selects candidates from stored candles.
    start_ms: int
    end_ms: int
    load_start_ms: int
    warmup_bars: int


@dataclass(frozen=True, slots=True)
class ResearchInputs:
    candidates: list[str]
    selection: UniverseSelection
    candles: ResearchBars
    funding: FundingHistory | None


async def read_schema_revisions(db: Database) -> list[str] | None:
    """Read Alembic heads in a separate, bounded session. Older databases may lack the table."""
    try:
        async with asyncio.timeout(2), db.session() as session:
            rows = await session.execute(text("SELECT version_num FROM alembic_version ORDER BY version_num"))
            return list(rows.scalars())
    except (SQLAlchemyError, TimeoutError):
        return None


def _runtime() -> dict[str, object]:
    dependencies: dict[str, str | None] = {}
    for package in _DEPENDENCIES:
        try:
            dependencies[package] = version(package)
        except PackageNotFoundError:
            dependencies[package] = None
    return {"python": platform.python_version(), "dependencies": dependencies}


def _json_parameters(values: dict[str, object]) -> dict[str, object]:
    # Preserve an explicitly supplied non-finite CLI value as text in strict JSON.
    return {key: str(value) if isinstance(value, float) and not math.isfinite(value) else value
            for key, value in values.items()}


def _hash_json(value: object) -> str:
    serialized = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def _fingerprint_inputs(inputs: ResearchInputs) -> str:
    digest = hashlib.sha256()

    def hash_record(*values: object) -> None:
        digest.update(json.dumps(values, separators=(",", ":")).encode("utf-8"))
        digest.update(b"\n")

    # Preserve the normalized input stream and its ordering without copying the histories.
    for symbol, series in sorted(inputs.candles.bars.items()):
        for bar in series:
            hash_record("bar", symbol, bar.open_time_ms, bar.open, bar.high, bar.low,
                        bar.close, bar.volume, bar.taker_buy_volume)
    if inputs.funding is not None:
        for symbol, settlements in sorted(inputs.funding.settlements.items()):
            for settlement in settlements:
                hash_record("funding", symbol, *settlement)
        for symbol, times in sorted(inputs.funding.issues.items()):
            for time_ms in times:
                hash_record("funding_issue", symbol, time_ms)
    return digest.hexdigest()


def make_manifest(
    *, started_at: datetime, config: BacktestConfig, strategy: EmaCrossStrategy, window: ResearchWindow,
    inputs: ResearchInputs, allow_snapshot_fallback: bool, schema_revisions: list[str] | None,
    result: BacktestResult | None, reason: str | None, exit_code: int,
) -> dict[str, object]:
    provenance = detect_code_provenance(full=True)
    history = inputs.funding
    bars = inputs.candles.bars
    replayed = sorted(result.replayed_symbols) if result is not None else []
    funding_excluded = dict(result.funding_excluded) if result is not None else {}
    funding_issues = history.issues if history is not None else {}
    selected = sorted(set(inputs.selection.selected))
    parameters = _json_parameters(asdict(config))
    funding_policy = {
        "mode": config.funding_mode,
        "allow_snapshot_fallback": allow_snapshot_fallback,
        "assumed_rate_8h": parameters["assumed_funding_8h"] if config.funding_mode == "compat" else None,
        "interval_ms": config.funding_interval_ms,
    }
    configuration = {
        "backtest": parameters,
        "strategy": {"identifier": strategy.name, "parameters": _json_parameters({
            "fast": strategy.fast, "slow": strategy.slow, "atr_period": strategy.atr_period,
            "stop_atr": strategy.stop_atr, "target_atr": strategy.target_atr, "max_bars": strategy.max_bars,
        })},
        "funding_policy": funding_policy,
        "warmup_enabled": window.warmup_bars > 0,
    }
    scope = {
        "requested_start_ms": window.start_ms,
        "requested_end_ms_exclusive": window.end_ms,
        "load_start_ms": window.load_start_ms,
        "required_warmup_bars": window.warmup_bars,
        "universe_rule": inputs.selection.universe,
        "requested_symbols": sorted(set(window.requested_symbols)) if window.requested_symbols is not None else None,
        "candidate_symbols": sorted(set(inputs.candidates)),
        "selected_symbols": selected,
        "universe_excluded_symbols": sorted(set(inputs.selection.excluded)),
        "unclassified_symbols": sorted(set(inputs.selection.unclassified)),
        "candle_qualified_symbols": sorted(bars),
        "replayed_symbols": replayed,
        "candle_coverage": inputs.candles.coverage_dict(),
        "candle_exclusions": inputs.candles.excluded,
        "funding_exclusions": funding_excluded,
        "unresolved_funding_issue_times_ms": funding_issues,
        "funding_source": history.source if history is not None else None,
        "funding_settlement_table_missing": history.settlement_table_missing if history is not None else None,
    }
    return {
        "schema_version": 2,
        "run_id": str(uuid4()),
        "started_at_utc": started_at.isoformat(),
        "code_version": provenance.version,
        "code_provenance": asdict(provenance),
        "runtime": _runtime(),
        "database_schema_revisions": schema_revisions,
        "configuration": configuration,
        "research_scope": scope,
        "outcome": {"status": "completed" if exit_code == 0 else "insufficient_data",
                    "reason": reason, "exit_code": exit_code},
        "funding_applied": {
            "rate_source_counts": result.funding_counts,
            "price_source_counts": result.funding_price_counts,
        } if result is not None else None,
        "row_counts": {
            "coverage_qualified_candles": sum(map(len, bars.values())),
            "replayed_candles": sum(len(bars[symbol]) for symbol in replayed),
            "funding_observations": sum(map(len, history.settlements.values())) if history is not None else 0,
            "funding_issue_times": sum(map(len, funding_issues.values())),
        },
        "universe_symbols_sha256": _hash_json(selected),
        "inputs_sha256": _fingerprint_inputs(inputs),
        "configuration_sha256": _hash_json(configuration),
        "research_scope_sha256": _hash_json(scope),
    }


def _write_artifacts(stage: Path, result: BacktestResult, metrics: dict[str, object]) -> tuple[str, ...]:
    (stage / "metrics.json").write_text(json.dumps(metrics, indent=2, default=str), encoding="utf-8")
    (stage / "coverage.json").write_text(json.dumps(metrics["coverage"], indent=2, default=str), encoding="utf-8")
    with (stage / "trades.csv").open("w", newline="", encoding="utf-8") as fh:
        rows = [asdict(trade) for trade in result.trades]
        writer = csv.DictWriter(fh, fieldnames=list(rows[0]) if rows else ["symbol"])
        writer.writeheader()
        writer.writerows(rows)
    with (stage / "equity.csv").open("w", newline="", encoding="utf-8") as fh:
        curve_writer = csv.writer(fh)
        curve_writer.writerow(["time_ms", "equity"])
        curve_writer.writerows(result.equity_curve)
    return ("metrics.json", "coverage.json", "trades.csv", "equity.csv")


def publish_report(
    out: Path, manifest: dict[str, object], result: BacktestResult | None, metrics: dict[str, object],
) -> None:
    """Stage the report in the newly reserved directory and publish its manifest last."""
    with TemporaryDirectory(prefix=".staging-", dir=out) as directory:
        stage = Path(directory)
        files = _write_artifacts(stage, result, metrics) if result is not None else ()
        artifacts: dict[str, dict[str, str | int]] = {}
        for name in files:
            artifact = stage / name
            with artifact.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
            artifacts[name] = {"sha256": digest, "size_bytes": artifact.stat().st_size}
        manifest_path = stage / "manifest.json"
        manifest_path.write_text(
            json.dumps({**manifest, "artifacts": artifacts}, indent=2, sort_keys=True, allow_nan=False) + "\n",
            encoding="utf-8",
        )
        for name in files:
            (stage / name).rename(out / name)
        manifest_path.rename(out / manifest_path.name)

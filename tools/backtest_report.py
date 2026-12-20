"""Build and publish reproducible backtest reports in a reserved output directory."""

from __future__ import annotations

import asyncio
import csv
import hashlib
import json
import math
import platform
from collections.abc import Callable
from contextlib import suppress
from dataclasses import asdict, dataclass, fields
from datetime import datetime
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import cast
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from backtest.data import FundingHistory, ResearchBars
from backtest.diagnostics import CSV_FIELDS, ReplayDiagnostics
from backtest.mark import _QualifiedMarks
from backtest.metrics import liquidation_diagnostics
from backtest.models import BacktestConfig, BacktestResult, TradeRecord
from backtest.universe import UniverseSelection
from core.database import SessionProvider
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
    marks: _QualifiedMarks | None = None
    dataset: dict[str, object] | None = None
    closed_through_ms: int | None = None


async def read_schema_revisions(db: SessionProvider) -> list[str] | None:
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
    encode = json.JSONEncoder(separators=(",", ":")).encode

    def hash_record(*values: object) -> None:
        digest.update(encode(values).encode("utf-8"))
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
    if inputs.marks is not None:
        _hash_mark_rows(inputs, hash_record)
    return digest.hexdigest()


def _hash_mark_rows(inputs: ResearchInputs, hash_record: Callable[..., None]) -> None:
    assert inputs.marks is not None and inputs.dataset is not None
    network, timeframe = inputs.dataset["network"], inputs.dataset["timeframe"]
    for symbol, mark_series in sorted(inputs.marks.matched.items()):
        for mark in mark_series:
            hash_record("mark_bar", network, symbol, timeframe, mark.open_time_ms,
                        mark.open, mark.high, mark.low, mark.close)


def intake_scope(
    window: ResearchWindow, inputs: ResearchInputs, config: BacktestConfig, *, snapshot_fallback: bool,
    funding_coverage: dict[str, dict[str, object]], funding_excluded: dict[str, str],
) -> dict[str, object]:
    return {
        "requested_start_ms": window.start_ms, "requested_end_ms_exclusive": window.end_ms,
        "warmup_start_ms": window.load_start_ms, "closed_through_ms": inputs.closed_through_ms,
        "timeframe": config.timeframe, "funding_mode": config.funding_mode, "snapshot_fallback": snapshot_fallback,
        "requested_symbols": sorted(set(window.requested_symbols)) if window.requested_symbols is not None else None,
        "candidates": sorted(inputs.candidates), "selected": sorted(inputs.selection.selected),
        "universe": inputs.selection.universe, "universe_excluded": sorted(inputs.selection.excluded),
        "unclassified": sorted(inputs.selection.unclassified),
        "trade_coverage": inputs.candles.coverage_dict(), "trade_qualified": sorted(inputs.candles.bars),
        "trade_excluded": inputs.candles.excluded,
        "mark_coverage": inputs.marks.coverage if inputs.marks is not None else {},
        "mark_qualified": sorted(inputs.marks.bars) if inputs.marks is not None else [],
        "mark_excluded": inputs.marks.excluded if inputs.marks is not None else {},
        "funding_coverage": funding_coverage, "funding_excluded": funding_excluded,
        "funding_source": inputs.funding.source if inputs.funding is not None else None,
        "funding_settlement_table_missing": inputs.funding.settlement_table_missing if inputs.funding else None,
        "dataset": inputs.dataset,
    }


def make_manifest(
    *, started_at: datetime, config: BacktestConfig, strategy: EmaCrossStrategy, window: ResearchWindow,
    inputs: ResearchInputs, allow_snapshot_fallback: bool, schema_revisions: list[str] | None,
    result: BacktestResult | None, reason: str | None, exit_code: int,
    input_sha256: str | None = None, intake_scope_sha256: str | None = None, pins_matched: bool | None = None,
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
        "liquidation_policy": {
            "source": config.liquidation_source,
            "execution": "trade_price_compatibility" if config.liquidation_source == "trade"
            else "open_or_adverse_trade_extreme_proxy",
            "mark_policy_revision": 1 if config.liquidation_source == "mark" else None,
            "sensitivity_liquidation_fee_multiplier": 1.5 if config.liquidation_source == "mark" else None,
        },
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
        "mark_coverage": inputs.marks.coverage if inputs.marks is not None else {},
        "mark_qualified_symbols": sorted(inputs.marks.bars) if inputs.marks is not None else [],
        "mark_exclusions": inputs.marks.excluded if inputs.marks is not None else {},
        "funding_assessed_symbols": sorted(result.funding_coverage) if result is not None else [],
        "funding_retained_symbols": replayed,
        "dataset": inputs.dataset,
        "closed_through_ms": inputs.closed_through_ms,
    }
    return {
        "schema_version": 3,
        "run_id": str(uuid4()),
        "started_at_utc": started_at.isoformat(),
        "code_version": provenance.version,
        "code_provenance": asdict(provenance),
        "runtime": _runtime(),
        "database_schema_revisions": schema_revisions,
        "configuration": configuration,
        "research_scope": scope,
        "outcome": {"status": "completed" if exit_code == 0 else (
            "rejected" if reason in {"mark_source_unverified", "mark_row_limit_exceeded", "mark_input_integrity_error",
                                     "invalid_liquidation_options", "invalid_mark_window"} else "insufficient_data"
        ),
                    "reason": reason, "exit_code": exit_code},
        "liquidation": liquidation_diagnostics(result) if result is not None else None,
        "funding_applied": {
            "rate_source_counts": result.funding_counts,
            "price_source_counts": result.funding_price_counts,
        } if result is not None else None,
        "row_counts": {
            "coverage_qualified_candles": sum(map(len, bars.values())),
            "replayed_candles": sum(len(bars[symbol]) for symbol in replayed),
            "funding_observations": sum(map(len, history.settlements.values())) if history is not None else 0,
            "funding_issue_times": sum(map(len, funding_issues.values())),
            "mark_rows_read": sum(cast(int, report["rows_read"]) for report in inputs.marks.coverage.values())
            if inputs.marks is not None else 0,
            "mark_matched_rows": sum(map(len, inputs.marks.matched.values())) if inputs.marks is not None else 0,
            "mark_qualified_rows": sum(map(len, inputs.marks.bars.values())) if inputs.marks is not None else 0,
            "mark_replayed_rows": sum(len(inputs.marks.bars[s]) for s in replayed) if inputs.marks is not None else 0,
        },
        "universe_symbols_sha256": _hash_json(selected),
        "replayed_symbols_sha256": _hash_json(replayed),
        "inputs_sha256": input_sha256 if input_sha256 is not None else _fingerprint_inputs(inputs),
        "intake_scope_sha256": intake_scope_sha256,
        "dataset_pins_matched": pins_matched,
        "configuration_sha256": _hash_json(configuration),
        "research_scope_sha256": _hash_json(scope),
    }


def _write_artifacts(stage: Path, result: BacktestResult, metrics: dict[str, object]) -> tuple[str, ...]:
    (stage / "metrics.json").write_text(json.dumps(metrics, indent=2, default=str), encoding="utf-8")
    (stage / "coverage.json").write_text(json.dumps(metrics["coverage"], indent=2, default=str), encoding="utf-8")
    with (stage / "trades.csv").open("w", newline="", encoding="utf-8") as fh:
        names = [f.name for f in fields(TradeRecord)]
        writer = csv.DictWriter(fh, fieldnames=names)
        writer.writeheader()
        writer.writerows({name: getattr(trade, name) for name in names} for trade in result.trades)
    with (stage / "equity.csv").open("w", newline="", encoding="utf-8") as fh:
        curve_writer = csv.writer(fh)
        curve_writer.writerow(["time_ms", "equity"])
        curve_writer.writerows(result.equity_curve)
    return ("metrics.json", "coverage.json", "trades.csv", "equity.csv")


def _write_diagnostics(stage: Path, diagnostics: ReplayDiagnostics, timeframe: str) -> tuple[str, str]:
    assert diagnostics.rows is not None and diagnostics.summary is not None
    with (stage / "trade_diagnostics.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(CSV_FIELDS)
        for ordinal, row in enumerate(diagnostics.rows, 1):
            cells = tuple(row.cells(ordinal, timeframe))
            if len(cells) != len(CSV_FIELDS) or any(isinstance(cell, float) and not math.isfinite(cell)
                                                   for cell in cells):
                raise ValueError("Invalid diagnostic row")
            writer.writerow(cells)
    (stage / "diagnostics.json").write_text(
        json.dumps(diagnostics.summary, sort_keys=True, indent=2, allow_nan=False) + "\n", encoding="utf-8",
    )
    return "trade_diagnostics.csv", "diagnostics.json"


def _artifact_entry(path: Path) -> dict[str, str | int]:
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    return {"sha256": digest, "size_bytes": path.stat().st_size}


def _publish_diagnostics(
    out: Path, stage: Path, diagnostics: ReplayDiagnostics, result: BacktestResult | None,
) -> tuple[ReplayDiagnostics, dict[str, dict[str, str | int]]]:
    if diagnostics.status not in ("complete", "partial"):
        return diagnostics, {}
    installed: list[Path] = []
    try:
        assert result is not None
        with TemporaryDirectory(prefix="diagnostics-", dir=stage) as directory:
            optional = Path(directory)
            files = _write_diagnostics(optional, diagnostics, result.config.timeframe)
            artifacts = {name: _artifact_entry(optional / name) for name in files}
            for name in files:
                destination = out / name
                (optional / name).rename(destination)
                installed.append(destination)
    except Exception:  # noqa: BLE001 - optional publication boundary
        for path in installed:
            with suppress(OSError):
                path.unlink()
        return ReplayDiagnostics("unavailable", ("publication_failed",)), {}
    return diagnostics, artifacts


def publish_report(
    out: Path, manifest: dict[str, object], result: BacktestResult | None, metrics: dict[str, object],
    *, diagnostics: ReplayDiagnostics | None = None,
) -> None:
    """Stage the report in the newly reserved directory and publish its manifest last."""
    with TemporaryDirectory(prefix=".staging-", dir=out) as directory:
        stage = Path(directory)
        files = _write_artifacts(stage, result, metrics) if result is not None else ()
        artifacts = {name: _artifact_entry(stage / name) for name in files}
        if diagnostics is not None:
            diagnostics, optional = _publish_diagnostics(out, stage, diagnostics, result)
            artifacts.update(optional)
            manifest = {**manifest, "trade_diagnostics": diagnostics.manifest()}
        manifest_path = stage / "manifest.json"
        manifest_path.write_text(
            json.dumps({**manifest, "artifacts": artifacts}, indent=2, sort_keys=True, allow_nan=False) + "\n",
            encoding="utf-8",
        )
        for name in files:
            (stage / name).rename(out / name)
        manifest_path.rename(out / manifest_path.name)

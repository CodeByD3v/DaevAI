"""T6 consumer assertions for a retained v2 report and current v3 reports."""

from __future__ import annotations

import csv
import hashlib
import json
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest

from backtest.data import FundingHistory, ResearchBars, assess_symbol_coverage
from backtest.diagnostics import CSV_FIELDS
from backtest.engine import Backtester
from backtest.funding import FundingSchedule, RateSource, Settlement
from backtest.metrics import compute_metrics
from backtest.models import HOUR_MS as H
from backtest.models import BacktestConfig
from backtest.universe import UniverseSelection
from shared.models import Direction
from strategy.base import Bar, TradeIntent
from strategy.ema_cross import EmaCrossStrategy
from tools import backtest_report
from tools.backtest_report import (
    ResearchInputs,
    ResearchWindow,
    make_manifest,
    publish_report,
)

FIXTURE = Path(__file__).with_name("fixtures") / "p1a_manifest_v2"
V2_MANIFEST_SHA256 = "f8467427fc3c414b80980eefcc920466afef9705d8a4237c3dd7ea2a6eac4679"
SYMBOL = "P1AT6USDT"
START = 1_735_689_600_000
END = START + 4 * H


class Scripted(EmaCrossStrategy):
    def on_bar(self, symbol, bar):
        if symbol == SYMBOL and bar.open_time_ms == START:
            return TradeIntent(Direction.LONG, 65, 120, 3)
        return None


def write_fixture_report(output, *, mark=False, capture=False):
    """Used with both the approved base writer and the current writer."""
    series = [
        Bar(START, 100, 101, 99, 100, 1),
        Bar(START + H, 100, 101, 99, 100, 1),
        Bar(START + 2 * H, 100, 110, 69, 100, 1),
        Bar(START + 3 * H, 100, 101, 99, 100, 1),
    ]
    coverage = assess_symbol_coverage(
        SYMBOL, series, requested_start_ms=START, requested_end_ms=END, data_start_ms=START, bar_ms=H,
    )
    trade = {SYMBOL: series}
    stored = {SYMBOL: [Settlement(START + 2 * H, .001, RateSource.EXACT_SETTLEMENT, 100)]}
    inputs = ResearchInputs([SYMBOL], UniverseSelection("all", [SYMBOL]),
                            ResearchBars(trade, {SYMBOL: coverage}, {}), FundingHistory(stored))
    config = BacktestConfig(initial_equity=1000, risk_per_trade=.07, leverage=3, maintenance_margin=1 / 30,
                            taker_fee=.001, liquidation_fee=.01, slippage=0, assumed_funding_8h=0)
    funding = FundingSchedule(0, stored=stored)
    strategy = Scripted(name="t6_version_fixture", max_bars=3)
    if mark:
        from backtest.mark import MarkBar, MarkHistory, qualify_marks

        config = replace(config, liquidation_source="mark")
        rows = [MarkBar(bar.open_time_ms, bar.open, bar.high, bar.low, bar.close) for bar in series]
        marks = {SYMBOL: rows}
        result = Backtester(config, strategy, funding).run(
            trade, mark_history=MarkHistory("1h", START, END, marks),
            capture_diagnostics=capture,
        )
        inputs = replace(inputs, marks=qualify_marks("1h", {SYMBOL: (START, END)}, trade, marks),
                         dataset={"network": "mainnet", "timeframe": "1h", "source_kind": "synthetic"},
                         closed_through_ms=END)
    else:
        result = Backtester(config, strategy, funding).run(trade, capture_diagnostics=capture)
    manifest = make_manifest(
        started_at=datetime(2025, 1, 2, tzinfo=UTC), config=config, strategy=strategy,
        window=ResearchWindow([SYMBOL], START, END, START, 0), inputs=inputs,
        allow_snapshot_fallback=False, schema_revisions=["d7e2b4f9a601"],
        result=result, reason=None, exit_code=0,
    )
    metrics = compute_metrics(result)
    metrics["coverage"] = inputs.candles.coverage_dict()
    output.mkdir()
    publish_report(output, manifest, result, metrics, diagnostics=result.diagnostics)


def read_manifest(path):
    """A test-only consumer dispatches on schema and keeps extensions separate."""
    document = json.loads(path.read_text(encoding="utf-8"))
    version = document.get("schema_version")
    if type(version) is not int:
        raise ValueError(f"unsupported manifest schema version: {version!r}")
    match version:
        case 2:
            extensions = None
        case 3:
            extensions = {
                "policy": document["configuration"]["liquidation_policy"],
                "mark_rows": document["row_counts"]["mark_replayed_rows"],
                "dataset": document["research_scope"]["dataset"],
                "liquidation": document["liquidation"],
                "pins_matched": document["dataset_pins_matched"],
            }
        case other:
            raise ValueError(f"unsupported manifest schema version: {other!r}")
    return document, extensions


def check_artifact_bytes(folder, manifest):
    for name, descriptor in manifest["artifacts"].items():
        payload = (folder / name).read_bytes()
        assert len(payload) == descriptor["size_bytes"]
        assert hashlib.sha256(payload).hexdigest() == descriptor["sha256"]


@pytest.mark.parametrize("mark", [False, True])
def test_n20_v3_diagnostics_are_deterministic_and_join_existing_records(tmp_path, mark):
    off_path, on_path, repeat_path = (tmp_path / name for name in ("off", "on", "repeat"))
    write_fixture_report(off_path, mark=mark)
    write_fixture_report(on_path, mark=mark, capture=True)
    write_fixture_report(repeat_path, mark=mark, capture=True)
    off, base_extensions = read_manifest(off_path / "manifest.json")
    on, enabled_extensions = read_manifest(on_path / "manifest.json")
    repeat, _ = read_manifest(repeat_path / "manifest.json")
    assert off["schema_version"] == on["schema_version"] == 3
    assert base_extensions == enabled_extensions
    assert "trade_diagnostics" not in off
    descriptor = on["trade_diagnostics"]
    assert set(descriptor) == {"schema_version", "status", "reasons", "rows", "policy_sha256"}
    assert (descriptor["schema_version"], descriptor["status"], descriptor["reasons"], descriptor["rows"]) == (
        1, "complete", [], 1,
    )
    for key in ("configuration_sha256", "research_scope_sha256", "intake_scope_sha256", "inputs_sha256"):
        assert off[key] == on[key] == repeat[key]
    for filename, artifact in off["artifacts"].items():
        assert artifact == on["artifacts"][filename]
        assert (off_path / filename).read_bytes() == (on_path / filename).read_bytes()
    assert on["artifacts"] == repeat["artifacts"]
    check_artifact_bytes(on_path, on)
    check_artifact_bytes(repeat_path, repeat)
    with (on_path / "trade_diagnostics.csv").open(encoding="utf-8", newline="") as stream:
        table = csv.DictReader(stream)
        assert table.fieldnames == list(CSV_FIELDS)
        (row,) = table
    with (off_path / "trades.csv").open(encoding="utf-8", newline="") as stream:
        table = csv.DictReader(stream)
        assert len(table.fieldnames) == 36
        (trade,) = table
    assert row["trade_row"] == "1"
    for column in ("symbol", "direction", "entry_price", "exit_price", "exit_reason"):
        assert trade[column] == row[column]
    assert trade["entry_time_ms"] == row["entry_ms"]
    assert float(row["signed_funding_usdt"]) == pytest.approx(.20)
    report = json.loads((on_path / "diagnostics.json").read_text(encoding="utf-8"))
    assert set(report) == {
        "schema_version", "status", "reasons", "policy", "support", "opportunities", "portfolio",
        "reconciliation", "groups",
    }
    assert report["schema_version"] == 1
    assert report["reconciliation"]["final_equity_usdt"] == pytest.approx(936.22 if mark else 938.20)
    assert set(report["groups"]) == {"direction", "symbol", "timeframe", "exit_reason"}
    assert report["opportunities"]["venue_cancellations"] is None
    assert report["opportunities"]["actual_latency_ms"] is None


@pytest.mark.parametrize("stage", ["serialize", "checksum", "install"])
def test_b03_optional_publication_failure_preserves_artifact_bytes(tmp_path, monkeypatch, stage):
    expected, output = tmp_path / "base", tmp_path / "fault"
    write_fixture_report(expected)

    def fail(*_a, **_kw):
        raise OSError("diagnostic publication fixture failure")

    if stage == "serialize":
        monkeypatch.setattr(backtest_report, "_write_diagnostics", fail)
    elif stage == "checksum":
        artifact_entry = backtest_report._artifact_entry

        def hash_file(path):
            if path.name == "diagnostics.json":
                fail()
            return artifact_entry(path)

        monkeypatch.setattr(backtest_report, "_artifact_entry", hash_file)
    else:
        rename = Path.rename

        def install(src, dst):
            if dst == output / "diagnostics.json":
                assert (output / "trade_diagnostics.csv").is_file()
                assert not (output / "manifest.json").exists()
                fail()
            return rename(src, dst)

        monkeypatch.setattr(Path, "rename", install)
    write_fixture_report(output, capture=True)
    baseline, _ = read_manifest(expected / "manifest.json")
    degraded, _ = read_manifest(output / "manifest.json")
    assert degraded["outcome"] == baseline["outcome"]
    assert degraded["artifacts"] == baseline["artifacts"]
    descriptor = degraded["trade_diagnostics"]
    assert (descriptor["status"], descriptor["rows"], descriptor["reasons"]) == (
        "unavailable", 0, ["publication_failed"],
    )
    assert {path.name for path in output.iterdir()} == {*baseline["artifacts"], "manifest.json"}
    for filename in baseline["artifacts"]:
        assert (output / filename).read_bytes() == (expected / filename).read_bytes()


def test_t6_v2_reader_and_v3_trade_preserve_historical_fields_and_financial_output(tmp_path):
    output = tmp_path / "trade"
    write_fixture_report(output)
    legacy, absent = read_manifest(FIXTURE / "manifest.json")
    current, extensions = read_manifest(output / "manifest.json")
    assert hashlib.sha256((FIXTURE / "manifest.json").read_bytes()).hexdigest() == V2_MANIFEST_SHA256
    assert legacy["schema_version"] == 2 and absent is None
    assert current["schema_version"] == 3 and extensions is not None
    assert legacy["code_version"] == "c0121ced6b7bb74b87e5edb72436449579be75c6"
    check_artifact_bytes(FIXTURE, legacy)
    check_artifact_bytes(output, current)

    for key in ("inputs_sha256", "universe_symbols_sha256", "outcome", "funding_applied", "database_schema_revisions"):
        assert current[key] == legacy[key]
    for key in ("row_counts", "research_scope", "code_provenance"):
        assert legacy[key].keys() <= current[key].keys()
    for key in ("row_counts", "research_scope"):
        assert {field: current[key][field] for field in legacy[key]} == legacy[key]
    for key in ("strategy", "funding_policy", "warmup_enabled"):
        assert current["configuration"][key] == legacy["configuration"][key]
    assert {field: current["configuration"]["backtest"][field]
            for field in legacy["configuration"]["backtest"]} == legacy["configuration"]["backtest"]
    assert extensions["mark_rows"] == 0
    assert extensions["dataset"] is extensions["pins_matched"] is None
    assert extensions["policy"]["execution"] == "trade_price_compatibility"
    assert extensions["liquidation"]["research_screen"]["input_classification"] == "legacy_comparison_only"

    assert (output / "equity.csv").read_bytes() == (FIXTURE / "equity.csv").read_bytes()
    assert json.loads((output / "coverage.json").read_text(encoding="utf-8")) == json.loads(
        (FIXTURE / "coverage.json").read_text(encoding="utf-8"),
    )
    with (FIXTURE / "trades.csv").open(newline="", encoding="utf-8") as v2_file, (
        output / "trades.csv"
    ).open(newline="", encoding="utf-8") as v3_file:
        v2, v3 = csv.DictReader(v2_file), csv.DictReader(v3_file)
        assert v2.fieldnames and v3.fieldnames[:len(v2.fieldnames)] == v2.fieldnames
        (old_trade,), (new_trade,) = list(v2), list(v3)
        assert {field: new_trade[field] for field in v2.fieldnames} == old_trade
        assert new_trade["exit_reason"] == "LIQUIDATED" and float(new_trade["exit_price"]) == 70
        assert float(new_trade["funding"]) == pytest.approx(.20)
        assert new_trade["liquidation_source"] == "trade"
        assert new_trade["confirming_mark_extreme"] == new_trade["stress_joint_net"] == ""
    old_metrics = json.loads((FIXTURE / "metrics.json").read_text(encoding="utf-8"))
    new_metrics = json.loads((output / "metrics.json").read_text(encoding="utf-8"))
    for key in ("trades", "final_equity", "total_return_pct", "fees_paid", "funding_paid"):
        assert new_metrics[key] == old_metrics[key]
    assert new_metrics["final_equity"] == pytest.approx(938.20)


def test_t6_v3_reader_keeps_mark_trigger_execution_sensitivity_and_provenance_distinct(tmp_path):
    output = tmp_path / "mark"
    write_fixture_report(output, mark=True)
    manifest, extensions = read_manifest(output / "manifest.json")
    assert manifest["schema_version"] == 3 and extensions is not None
    check_artifact_bytes(output, manifest)
    assert extensions["dataset"]["source_kind"] == "synthetic" and extensions["pins_matched"] is None
    assert extensions["mark_rows"] == 4
    assert extensions["policy"]["sensitivity_liquidation_fee_multiplier"] == 1.5
    assert extensions["liquidation"]["research_screen"]["input_classification"] == "engineering_only"
    with (output / "trades.csv").open(newline="", encoding="utf-8") as file:
        (trade,) = list(csv.DictReader(file))
    assert trade["trigger_source"] == "mark"
    assert trade["execution_convention"] == "simulated_adverse_trade_extreme_proxy"
    assert float(trade["trigger_price"]) == pytest.approx(70)
    assert float(trade["exit_price"]) == float(trade["execution_reference"]) == 69
    assert float(trade["stress_joint_net"]) <= float(trade["net_pnl"])
    metrics = json.loads((output / "metrics.json").read_text(encoding="utf-8"))
    assert metrics["final_equity"] == pytest.approx(1000 + float(trade["net_pnl"]))


@pytest.mark.parametrize("version", [1, 4, "2", 2.0, None],
                         ids=["obsolete", "future", "string", "float", "missing"])
def test_t6_consumer_rejects_unsupported_manifest_schema(tmp_path, version):
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps({"schema_version": version} if version is not None else {}), encoding="utf-8")
    with pytest.raises(ValueError, match="unsupported manifest schema version"):
        read_manifest(path)

"""Exercise optional diagnostics through an actual 4h research replay arm."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from backtest.diagnostics import DiagnosticRecorder
from backtest.funding import FundingSchedule, RateSource, Settlement
from backtest.mark import MarkBar
from backtest.models import BacktestConfig
from research.contracts import BAR_MS, Span
from research.replay import ExecutionProjection, run_fold_arm
from shared.models import Direction
from strategy.base import Bar, TradeIntent
from tools.backtest_report import publish_report


def run(root: Path) -> dict[str, object]:
    w = BAR_MS
    bars = [Bar(i * w, 100., 111. if i == 5 else 101., 99., 110. if i == 5 else 100., 9.) for i in range(6)]
    marks = [MarkBar(bar.open_time_ms, bar.open, bar.high, bar.low, bar.close) for bar in bars]
    funding = FundingSchedule(0, stored={
        "A": [Settlement(i * w, .002 if i == 2 else 0., RateSource.EXACT_SETTLEMENT, 100.) for i in (0, 2, 4, 6)],
    }, strict=True)
    execution = ExecutionProjection({"A": bars}, {"A": marks}, funding, Span(start=0, end=6 * w))
    config = BacktestConfig(timeframe="4h", liquidation_source="mark", funding_mode="strict",
                            initial_equity=10_000., risk_per_trade=.01, leverage=1,
                            maker_fee=.002, taker_fee=.002, slippage=.001)
    orders = ((w, "A", TradeIntent(Direction.LONG, 95., 1_000., 30)),)
    baseline = run_fold_arm(config, execution, orders, name="diagnostics-fixture")
    completed = run_fold_arm(config, execution, orders, name="diagnostics-fixture", diagnostics=True)
    assert completed.diagnostics is not None and completed.diagnostics.status == "complete"
    with patch.object(DiagnosticRecorder, "finish", side_effect=ValueError("synthetic optional aggregation failure")):
        degraded = run_fold_arm(config, execution, orders, name="diagnostics-fixture", diagnostics=True)
    assert replace(degraded, diagnostics=None) == baseline
    assert degraded.diagnostics is not None and degraded.diagnostics.status == "unavailable"

    original = root / "base"
    failed = root / "failed"
    original.mkdir()
    failed.mkdir()
    rename = Path.rename

    def interrupted(path: Path, target: Path) -> Path:
        if path.name == "diagnostics.json":
            raise OSError("synthetic optional second-file promotion failure")
        return rename(path, target)

    publish_report(original, {"schema_version": 3}, baseline, {"coverage": {}})
    with patch.object(Path, "rename", interrupted):
        publish_report(failed, {"schema_version": 3}, completed, {"coverage": {}}, diagnostics=completed.diagnostics)
    base_manifest = json.loads((original / "manifest.json").read_bytes())
    failed_manifest = json.loads((failed / "manifest.json").read_bytes())
    assert failed_manifest["trade_diagnostics"]["status"] == "unavailable"
    assert failed_manifest["trade_diagnostics"]["reasons"] == ["publication_failed"]
    assert base_manifest["artifacts"] == failed_manifest["artifacts"]
    assert all((original / name).read_bytes() == (failed / name).read_bytes() for name in base_manifest["artifacts"])
    assert not (failed / "trade_diagnostics.csv").exists() and not (failed / "diagnostics.json").exists()
    return {"mode": "mark", "timeframe": "4h", "terminal_equity": baseline.equity_curve[-1][1],
            "booked_trade_count": len(baseline.trades), "aggregation": degraded.diagnostics.reasons,
            "publication": failed_manifest["trade_diagnostics"], "base_artifacts": sorted(base_manifest["artifacts"]),
            "base_bytes_identical": True}


if __name__ == "__main__":
    with TemporaryDirectory(prefix="p1d-optional-publication-") as temp:
        print(json.dumps(run(Path(temp)), indent=2))

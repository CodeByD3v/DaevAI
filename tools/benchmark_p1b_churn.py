"""Measure retained diagnostic state and sidecar size on a synthetic high-churn replay."""

from __future__ import annotations

import argparse
import json
import sys
import tracemalloc
from dataclasses import fields, is_dataclass
from pathlib import Path
from unittest.mock import patch

from backtest import engine as replay_engine
from backtest.diagnostics import DiagnosticRecorder, ReplayDiagnostics
from backtest.funding import FundingSchedule, RateSource, Settlement
from backtest.mark import MarkBar, MarkHistory
from backtest.models import HOUR_MS, BacktestConfig, BacktestResult, TradeRecord
from shared.models import Direction
from strategy.base import Bar, TradeIntent
from tools.backtest_report import publish_report

SYMBOLS = 10
CANDLES = 4_001


def _owned_bytes(obj: object, seen: set[int]) -> int:
    # Replayed candles and booked trades already exist with diagnostics disabled.
    if isinstance(obj, (Bar, TradeRecord)) or id(obj) in seen:
        return 0
    seen.add(id(obj))
    size = sys.getsizeof(obj)
    if isinstance(obj, dict):
        return size + sum(_owned_bytes(k, seen) + _owned_bytes(v, seen) for k, v in obj.items())
    if isinstance(obj, (list, tuple)):
        return size + sum(_owned_bytes(item, seen) for item in obj)
    if is_dataclass(obj):
        return size + sum(_owned_bytes(getattr(obj, f.name), seen) for f in fields(obj))
    return size


class _Measured(DiagnosticRecorder):
    def __init__(self, bar_ms: int) -> None:
        super().__init__(bar_ms)
        self.pending_size = self.active_size = 0.0
        self.active_measured = self.pending_measured = self.completed_size = self.reduction_peak = 0

    def queue(self, symbol: str, bar: Bar) -> None:
        super().queue(symbol, bar)
        if len(self.pending) > self.pending_measured:
            self.pending_measured = len(self.pending)
            self.pending_size = _owned_bytes(self.pending, set()) / self.pending_measured

    def close(self, trade: TradeRecord, reference: float, fee: float, bar: Bar | None, opening: bool) -> None:
        # Sample the funded active positions before the first closing fill each batch.
        if len(self.active) > self.active_measured or (
            len(self.active) == SYMBOLS and len(self.rows) % 1_000 == 0
        ):
            self.active_measured = len(self.active)
            self.active_size = max(self.active_size, _owned_bytes(self.active, set()) / self.active_measured)
        super().close(trade, reference, fee, bar, opening)

    def finish(self, result: BacktestResult, *, common_grid: bool) -> ReplayDiagnostics:
        self.completed_size = _owned_bytes(self.rows, set())
        tracemalloc.start()
        try:
            return super().finish(result, common_grid=common_grid)
        finally:
            self.reduction_peak = tracemalloc.get_traced_memory()[1]
            tracemalloc.stop()


class _Churn:
    name = "P1-B high-turnover sizing and attribution"

    def on_bar(self, symbol: str, bar: Bar) -> TradeIntent | None:
        index = bar.open_time_ms // HOUR_MS
        if index < CANDLES - 1 and index % 2 == 0:
            return TradeIntent(Direction.LONG, 95, 120, 2)
        return None


def measure(mode: str, out: Path) -> dict[str, object]:
    symbols = [f"CHURN{i:02d}" for i in range(SYMBOLS)]
    bars = {s: [Bar(i * HOUR_MS, 100, 101, 99, 100, 1) for i in range(CANDLES)] for s in symbols}
    events = [Settlement(i * HOUR_MS, .0001, RateSource.EXACT_SETTLEMENT, 100 if i % 3 else None)
              for i in range(2, CANDLES + 1)]
    funding = FundingSchedule(0, stored=dict.fromkeys(symbols, events))
    config = BacktestConfig(
        initial_equity=10_000, liquidation_source=mode, max_positions=SYMBOLS, risk_per_trade=.002,
        leverage=4, taker_fee=0, maker_fee=0, slippage=0,
    )
    history = None
    if mode == "mark":
        marks = {s: [MarkBar(b.open_time_ms, b.open, b.high, b.low, b.close) for b in series]
                 for s, series in bars.items()}
        history = MarkHistory("1h", 0, CANDLES * HOUR_MS, marks)
    engine = replay_engine.Backtester(config, _Churn(), funding)
    with patch.object(replay_engine, "DiagnosticRecorder", _Measured):
        result = engine.run(bars, mark_history=history, capture_diagnostics=True)
    recorder = engine._diagnostics
    assert isinstance(recorder, _Measured)
    report = result.diagnostics
    assert report is not None and report.status == "complete" and report.rows is not None
    trades = len(report.rows)
    assert trades >= 20_000 and result.funding_actual == trades * 2
    out.mkdir()
    publish_report(out, {"schema_version": 3}, result, {"coverage": {}}, diagnostics=report)
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["trade_diagnostics"]["status"] == "complete"
    sizes = {name: manifest["artifacts"][name]["size_bytes"] for name in ("trade_diagnostics.csv", "diagnostics.json")}
    including_scratch = (recorder.completed_size + recorder.reduction_peak) / trades
    limit_artifacts = 1024 ** 2 + 1536 * trades
    return {
        "trades": trades, "selected_funding_events": result.funding_actual,
        "peak_sampled_open_positions": recorder.active_measured, "peak_sampled_pending": recorder.pending_measured,
        "retained_bytes_per_open_position": recorder.active_size, "retained_bytes_per_pending": recorder.pending_size,
        "retained_completed_bytes": recorder.completed_size, "reduction_peak_bytes": recorder.reduction_peak,
        "allowance_including_scratch_bytes_per_trade": including_scratch, "sidecar_bytes": sizes,
        "checks": {
            "pending": recorder.pending_size <= 512, "open": recorder.active_size <= 2048,
            "completed_and_scratch": including_scratch <= 2048, "artifacts": sum(sizes.values()) <= limit_artifacts,
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    options = parser.parse_args()
    options.out.mkdir(parents=True)
    counts = {mode: measure(mode, options.out / mode) for mode in ("trade", "mark")}
    (options.out / "summary.json").write_text(json.dumps(counts, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()

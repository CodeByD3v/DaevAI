"""Mark input admission, bounded validation and disposable PostgreSQL intake/replay."""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.engine import make_url

from backtest.data import ResearchBars, load_research_marks
from backtest.engine import Backtester
from backtest.mark import (
    MAX_MARK_ROWS,
    MarkBar,
    MarkHistory,
    MarkHistoryError,
    executable_windows,
)
from backtest.models import HOUR_MS as H
from backtest.models import BacktestConfig
from core.config import get_config
from core.database import Database
from storage.partitions import ensure_partitions_covering
from tests.test_backtest_mark_liquidation import Scripted, candle
from tools.run_backtest import build_parser, run


class UntouchableMarks(Mapping):
    def __len__(self):
        raise AssertionError("rejected history must not inspect mark rows")

    def __iter__(self):
        raise AssertionError("rejected history must not iterate mark rows")

    def __getitem__(self, name):
        raise AssertionError(f"rejected history must not read {name}")


def test_row_guard_includes_exact_limit_and_precedes_mark_ingestion():
    assert executable_windows("1h", 0, MAX_MARK_ROWS * H, MAX_MARK_ROWS * H, ["A"]) == {
        "A": (0, MAX_MARK_ROWS * H),
    }
    end = (MAX_MARK_ROWS + 1) * H
    replay = Backtester(BacktestConfig(liquidation_source="mark"), Scripted({}))
    with pytest.raises(MarkHistoryError) as err:
        replay.run({"A": [candle(0)]}, mark_history=MarkHistory("1h", 0, end, UntouchableMarks()))
    assert err.value.reason == "mark_row_limit_exceeded"


@pytest.mark.parametrize(
    ("marks", "reason"),
    [
        ([MarkBar(H, 100, 101, 99, 100)], "missing_leading"),
        ([MarkBar(0, 100, 101, 99, 100)], "missing_trailing"),
        ([MarkBar(0, 100, 101, 99, 100), MarkBar(H + 1, 100, 101, 99, 100)], "misaligned_timestamp"),
        ([MarkBar(0, 100, 101, 99, 100), MarkBar(0, 100, 101, 99, 100)], "duplicate_timestamp"),
        ([MarkBar(0, 100, 101, 99, 100), MarkBar(H, 100, float("nan"), 99, 100)], "invalid_ohlc"),
        ([MarkBar(0, 100, 101, 99, 100), MarkBar(H, 100, 99, 98, 100)], "invalid_ohlc"),
        ([], "no_mark_history"),
    ],
)
def test_missing_or_invalid_marks_exclude_entire_symbol(marks, reason):
    replay = Backtester(BacktestConfig(liquidation_source="mark"), Scripted({}))
    result = replay.run({"A": [candle(0), candle(1)]}, mark_history=MarkHistory("1h", 0, 2 * H, {"A": marks}))
    assert reason in result.mark_excluded["A"]
    assert result.insufficient_data and result.equity_curve == []


def test_mark_api_rejects_forged_prepared_objects_and_mismatched_timeframe():
    replay = Backtester(BacktestConfig(liquidation_source="mark"), Scripted({}))
    for history in (None, MarkHistory("4h", 0, H, {})):
        with pytest.raises(ValueError, match="raw MarkHistory"):
            replay.run({"A": [candle(0)]}, mark_history=history)
    with pytest.raises(ValueError, match="raw MarkHistory"):
        replay.run({"A": [candle(0)]}, mark_history=object())  # type: ignore[arg-type]


async def test_mark_loader_empty_universe_issues_no_queries():
    assert not (await load_research_marks(
        UntouchableMarks(), "1h", ResearchBars({}, {}, {}), 0, H, H,  # type: ignore[arg-type]
    )).coverage


@pytest.mark.skipif(os.getenv("DAEVAI_RUN_DB_TESTS") != "1", reason="opt-in disposable PostgreSQL mark/CLI integration")
async def test_bound_postgres_intake_and_replay_rejects_changed_input(tmp_path, monkeypatch, capsys):
    start = 1_735_689_600_000  # 2025-01-01 UTC, synthetic only.
    end = start + 24 * H
    name = "P1A" + uuid4().hex[:12].upper()
    url = make_url(get_config().resolved_database_url)
    assert url.host in ("127.0.0.1", "localhost"), "use a disposable loopback PostgreSQL database"
    db = Database(get_config().resolved_database_url)
    await db.start()
    try:
        async with db.session() as session:
            await ensure_partitions_covering(session, table="candles", start_ms=start, end_ms=end)
            params = {"sym": name, "start": start, "last": end - H, "h": H}
            await session.execute(text("""
                INSERT INTO candles (symbol, timeframe, open_time_ms, open, high, low, close, volume, quality)
                SELECT :sym, '1h', t, 100, 101, 99, 100, 1, 'COMPLETE'
                FROM generate_series(CAST(:start AS bigint), CAST(:last AS bigint), CAST(:h AS bigint)) t
            """), params)
            await session.execute(text("""
                INSERT INTO mark_price_klines (symbol, timeframe, open_time_ms, open, high, low, close)
                SELECT :sym, '1h', t, 100, 101, 99, 100
                FROM generate_series(CAST(:start AS bigint), CAST(:last AS bigint), CAST(:h AS bigint)) t
            """), params)
            # Should never enter the executable input, regardless of same symbol or timestamp.
            await session.execute(text("""
                INSERT INTO mark_price_klines (symbol, timeframe, open_time_ms, open, high, low, close)
                VALUES (:sym, '4h', :start, 100, 101, 99, 100), (:sym, '1h', :end, 100, 101, 99, 100)
            """), {**params, "end": end})
        registry = tmp_path / "evidence"
        registry.mkdir()
        monkeypatch.setenv("DAEVAI_P1A_EVIDENCE_DIR", str(registry))
        record = {
            "dataset_id": "pg-synthetic", "source_kind": "synthetic", "host": url.host, "port": url.port or 5432,
            "database": url.database, "server_ip": "127.0.0.1", "timeframe": "1h", "universe": "all",
            "symbols": [name], "authorized_start_ms": start - 10 * H, "authorized_end_ms_exclusive": end + 10 * H,
            "closed_through_ms": end, "attestation_ref": "disposable-fixture",
        }
        evidence_path = registry / "fixture.json"
        evidence_path.write_text(json.dumps(record))
        cli = [
            "--start", "2025-01-01", "--end", "2025-01-02", "--no-warmup", "--symbols", name,
            "--history-network", "mainnet", "--history-evidence", "fixture",
        ]

        def args(path: Path, *flags: str):
            return build_parser().parse_args([*cli, "--out", str(path), *flags])

        pre = tmp_path / "preapproval"
        assert await run(args(pre)) == 2
        assert list(pre.iterdir()) == [pre / "manifest.json"]
        intake_dir = tmp_path / "intake"

        def forbidden_callback(*_args, **_kwargs):
            pytest.fail("intake must not evaluate the strategy")

        from strategy.ema_cross import EmaCrossStrategy

        with monkeypatch.context() as patch:
            patch.setattr(EmaCrossStrategy, "on_bar", forbidden_callback)
            assert await run(args(intake_dir, "--intake")) == 0
        assert list(intake_dir.iterdir()) == [intake_dir / "manifest.json"]
        intake = json.loads((intake_dir / "manifest.json").read_text())
        assert intake["outcome"] == "intake_only"
        assert intake["intake_scope"]["mark_coverage"][name]["rows_read"] == 24
        for key in ("inputs_sha256", "intake_scope_sha256"):
            record[key] = intake[key]
        evidence_path.write_text(json.dumps(record))
        replay_dir = tmp_path / "replay"
        assert await run(args(replay_dir)) == 0
        replay = json.loads((replay_dir / "manifest.json").read_text())
        assert replay["schema_version"] == 3
        assert replay["dataset_pins_matched"] is True
        assert replay["row_counts"]["mark_replayed_rows"] == 24
        assert replay["research_scope"]["replayed_symbols"] == [name]
        assert replay["liquidation"]["research_screen"]["input_classification"] == "engineering_only"
        for key in ("inputs_sha256", "intake_scope_sha256"):
            assert replay[key] == intake[key]
        assert "trigger_source" in (replay_dir / "trades.csv").read_text().splitlines()[0]
        async with db.session() as session:
            await session.execute(text("""
                UPDATE mark_price_klines SET high = 102
                WHERE symbol = :sym AND timeframe = '1h' AND open_time_ms = :start
            """), params)
        with monkeypatch.context() as patch:
            patch.setattr(EmaCrossStrategy, "on_bar", forbidden_callback)
            rejected = tmp_path / "wrong_content"
            assert await run(args(rejected)) == 2
        assert list(rejected.iterdir()) == [rejected / "manifest.json"]
        assert json.loads((rejected / "manifest.json").read_text())["dataset_pins_matched"] is False
        assert "does not match the owner-approved pins" in capsys.readouterr().err
    finally:
        async with db.session() as session:
            for table in ("candles", "mark_price_klines"):
                await session.execute(text(f"DELETE FROM {table} WHERE symbol = :sym"), {"sym": name})
        await db.stop()

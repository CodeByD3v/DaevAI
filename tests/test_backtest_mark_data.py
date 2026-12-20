"""Mark input admission, bounded validation and disposable PostgreSQL intake/replay."""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import event, text
from sqlalchemy.engine import make_url
from sqlalchemy.engine.base import Engine

from backtest.data import FUNDING_READ_PAD_MS, ResearchBars, load_research_marks
from backtest.engine import Backtester
from backtest.mark import (
    MAX_MARK_ROWS,
    MarkBar,
    MarkHistory,
    MarkHistoryError,
    executable_windows,
    qualify_marks,
)
from backtest.models import HOUR_MS as H
from backtest.models import BacktestConfig
from core.config import get_config
from core.database import Database
from storage.partitions import ensure_partitions_covering
from strategy.ema_cross import EmaCrossStrategy
from tests.test_backtest_mark_liquidation import Scripted, candle
from tools import run_backtest
from tools.backtest_intake import BoundRead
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
        ([MarkBar(0, 100, 101, 99, 100), MarkBar(H, 100, float("inf"), 99, 100)], "invalid_ohlc"),
        ([MarkBar(0, 100, 101, 99, 100), MarkBar(H, 100, 101, 0, 100)], "invalid_ohlc"),
        ([MarkBar(0, 100, 101, 99, 100), MarkBar(H, 100, 101, -1, 100)], "invalid_ohlc"),
        ([MarkBar(H, 100, 101, 99, 100), MarkBar(0, 100, 101, 99, 100)], "unordered_timestamp"),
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
    trade = {"A": [candle(0)]}
    for history in (None, MarkHistory("4h", 0, H, {})):
        with pytest.raises(ValueError, match="raw MarkHistory"):
            replay.run(trade, mark_history=history)
    prepared = qualify_marks("1h", {"A": (0, H)}, trade, {"A": [MarkBar(0, 100, 101, 99, 100)]})
    assert "A" in prepared.bars
    with pytest.raises(ValueError, match="raw MarkHistory"):
        replay.run(trade, mark_history=prepared)  # type: ignore[arg-type]


async def test_mark_loader_empty_universe_issues_no_queries():
    assert not (await load_research_marks(
        UntouchableMarks(), "1h", ResearchBars({}, {}, {}), 0, H, H,  # type: ignore[arg-type]
    )).coverage


@pytest.mark.skipif(os.getenv("DAEVAI_RUN_DB_TESTS") != "1", reason="opt-in disposable PostgreSQL mark/CLI integration")
@pytest.mark.parametrize("with_warmup", [False, True], ids=["listing-and-delivery", "trade-only-warmup"])
async def test_t3_postgres_executable_lifetime_boundaries(tmp_path, monkeypatch, with_warmup):
    start = 1_735_689_600_000  # 2025-01-01 UTC.
    end = start + 24 * H
    warmup = EmaCrossStrategy().warmup_bars + 1 if with_warmup else 0
    data_start = start - warmup * H
    prefix = "P1T3" + uuid4().hex[:10].upper()
    before, after, unknown, delivered, missing = [
        prefix + label for label in ("BEFORE", "AFTER", "UNKNOWN", "DELIVERED", "MISSING")
    ]
    symbols = sorted([before, after, unknown, delivered, missing])
    metadata = {
        before: (start + H - 1, end),
        after: (start + H + 1, None),
        unknown: (None, None),
        delivered: (None, end - H + 1),
        missing: (data_start - 1, end + 1),
    }
    url = make_url(get_config().resolved_database_url)
    assert url.host in ("127.0.0.1", "localhost"), "use a disposable loopback PostgreSQL database"
    db = Database(get_config().resolved_database_url)
    await db.start()
    try:
        async with db.session() as session:
            await ensure_partitions_covering(session, table="candles", start_ms=data_start, end_ms=end)
            await session.execute(text("""
                INSERT INTO symbols (symbol, base_asset, quote_asset, margin_asset, contract_type, status,
                                     underlying_type, underlying_sub_type, first_seen_ms, last_seen_ms,
                                     onboard_date_ms, delivery_date_ms)
                VALUES (:symbol, 'P1T3', 'USDT', 'USDT', 'PERPETUAL', 'TRADING', 'COIN', '', :start, :start,
                        :onboard, :delivery)
            """), [{"symbol": sym, "start": start, "onboard": onboard, "delivery": delivery}
                   for sym, (onboard, delivery) in metadata.items()])
            await session.execute(text("""
                INSERT INTO candles (symbol, timeframe, open_time_ms, open, high, low, close, volume, quality)
                SELECT :symbol, '1h', t, 100, 101, 99, 100, 1, 'COMPLETE'
                FROM generate_series(CAST(:first AS bigint), CAST(:last AS bigint), CAST(:step AS bigint)) t
            """), [{"symbol": sym, "first": data_start, "last": end - H, "step": H} for sym in symbols])
            # Rows before listing, after delivery and at the exclusive right endpoint
            # are decoys. No symbol has marks at the indicator-only warmup times.
            await session.execute(text("""
                INSERT INTO mark_price_klines (symbol, timeframe, open_time_ms, open, high, low, close)
                SELECT :symbol, '1h', t, 100, 101, 99, 100
                FROM generate_series(CAST(:first AS bigint), CAST(:last AS bigint), CAST(:step AS bigint)) t
                WHERE t <> :omitted
            """), [{"symbol": sym, "first": start, "last": end, "step": H,
                    "omitted": start + 2 * H if sym == missing else -1} for sym in symbols])

        registry = tmp_path / "registry"
        registry.mkdir()
        monkeypatch.setenv("DAEVAI_P1A_EVIDENCE_DIR", str(registry))
        record = {
            "dataset_id": "p1a-t3-lifetime-boundaries", "source_kind": "synthetic",
            "host": url.host, "port": url.port or 5432, "database": url.database, "server_ip": "127.0.0.1",
            "timeframe": "1h", "universe": "all", "symbols": symbols,
            "authorized_start_ms": min(data_start, start - FUNDING_READ_PAD_MS),
            "authorized_end_ms_exclusive": end + FUNDING_READ_PAD_MS + 1,
            "closed_through_ms": end, "attestation_ref": "disposable-t3-fixture",
        }
        evidence = registry / "fixture.json"
        evidence.write_text(json.dumps(record), encoding="utf-8")
        calls = []

        def on_bar(_self, symbol, bar):
            calls.append((symbol, bar.open_time_ms))

        monkeypatch.setattr(EmaCrossStrategy, "on_bar", on_bar)

        async def execute(name, *extra):
            out = tmp_path / name
            options = [
                "--start", "2025-01-01", "--end", "2025-01-02", "--symbols", ",".join(symbols),
                "--history-network", "mainnet", "--history-evidence", "fixture", "--out", str(out), *extra,
            ]
            if not with_warmup:
                options.append("--no-warmup")
            assert await run(build_parser().parse_args(options)) == 0
            return out, json.loads((out / "manifest.json").read_text(encoding="utf-8"))

        _, intake = await execute("intake", "--intake")
        assert calls == []
        for pin in ("inputs_sha256", "intake_scope_sha256"):
            record[pin] = intake[pin]
        evidence.write_text(json.dumps(record), encoding="utf-8")
        output, manifest = await execute("replay")
        assert manifest["dataset_pins_matched"] is True

        scope = manifest["research_scope"]
        admitted = [unknown] if with_warmup else sorted([before, after, unknown])
        expected_starts = {before: start + H, after: start + 2 * H, unknown: start, missing: start}
        assert scope["replayed_symbols"] == scope["mark_qualified_symbols"] == admitted
        assert scope["candle_qualified_symbols"] == sorted([*admitted, missing])
        assert scope["requested_end_ms_exclusive"] == end
        assert scope["required_warmup_bars"] == warmup
        assert scope["mark_coverage"] == intake["intake_scope"]["mark_coverage"]
        assert scope["candle_coverage"][delivered]["expected_end_ms"] == end - H
        assert scope["candle_coverage"][delivered]["requested_observed_bars"] == 23
        assert scope["candle_coverage"][delivered]["missing_intervals"] == []
        assert scope["candle_exclusions"][delivered] == "requested_window_crosses_known_delivery"
        assert delivered not in scope["mark_coverage"]

        for symbol in [*admitted, missing]:
            report = scope["mark_coverage"][symbol]
            first = expected_starts[symbol]
            count = (end - first) // H
            assert (report["expected_start_ms"], report["expected_end_ms"]) == (first, end)
            assert report["expected_bars"] == count
            assert report["rows_read"] == report["matched_bars"] == count - (symbol == missing)
            assert report["rows_read_is_lower_bound"] is False
            assert report["qualified_for_replay"] is (symbol != missing)
            assert report["reasons"] == (["missing_internal"] if symbol == missing else [])
        assert scope["mark_exclusions"] == {missing: "missing_internal"}
        assert scope["mark_coverage"][missing]["missing_intervals"] == [[start + 2 * H, start + 3 * H]]
        assert scope["candle_coverage"][unknown]["onboard_date_ms"] is None
        assert scope["candle_coverage"][unknown]["delivery_date_ms"] is None
        assert scope["candle_coverage"][before]["requested_expected_bars"] == 23
        assert scope["candle_coverage"][after]["requested_expected_bars"] == 22
        if with_warmup:
            for symbol in (before, after):
                assert scope["candle_exclusions"][symbol] == "insufficient_verified_warmup"
                assert symbol not in scope["mark_coverage"]
            assert scope["candle_coverage"][unknown]["available_warmup_bars"] == warmup
        else:
            assert scope["candle_coverage"][before]["delivery_date_ms"] == end

        expected_callbacks = sorted((sym, t) for sym in admitted
                                    for t in range(data_start if with_warmup else expected_starts[sym], end, H))
        assert sorted(calls) == expected_callbacks
        assert manifest["row_counts"]["replayed_candles"] == len(calls)
        matched = sum((end - expected_starts[sym]) // H for sym in admitted)
        assert manifest["row_counts"]["mark_replayed_rows"] == matched
        assert manifest["row_counts"]["mark_rows_read"] == matched + 23
        coverage = json.loads((output / "coverage.json").read_text(encoding="utf-8"))
        assert sorted(sym for sym in coverage if coverage[sym]["replayed"]) == admitted
        assert all(coverage[sym]["mark"] == {"status": "not_assessed"} for sym in symbols
                   if sym not in scope["mark_coverage"])
    finally:
        async with db.session() as session:
            for table in ("candles", "mark_price_klines", "symbols"):
                await session.execute(text(f"DELETE FROM {table} WHERE symbol = ANY(:symbols)"), {"symbols": symbols})
        await db.stop()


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
            duplicate = await session.scalar(text("""
                INSERT INTO mark_price_klines (symbol, timeframe, open_time_ms, open, high, low, close)
                VALUES (:sym, '1h', :start, 100, 102, 99, 100)
                ON CONFLICT (symbol, timeframe, open_time_ms) DO NOTHING RETURNING open_time_ms
            """), params)
            assert duplicate is None
            await session.execute(text("""
                INSERT INTO funding_settlements (symbol, settlement_ms, rate, mark_price, source, observed_ms)
                VALUES (:sym, :start, .0001, 100, 'binance_fundingRate:mainnet', :start),
                       (:sym, :start, .05, 100, 'binance_fundingRate:testnet', :start)
            """), params)
        registry = tmp_path / "evidence"
        registry.mkdir()
        monkeypatch.setenv("DAEVAI_P1A_EVIDENCE_DIR", str(registry))
        record = {
            "dataset_id": "pg-synthetic", "source_kind": "synthetic", "host": url.host, "port": url.port or 5432,
            "database": url.database, "server_ip": "127.0.0.1", "timeframe": "1h", "universe": "all",
            "symbols": [name], "authorized_start_ms": start - 9 * H, "authorized_end_ms_exclusive": end + 9 * H + 1,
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
            pytest.fail("intake or rejected replay tried to evaluate the strategy")

        from strategy.ema_cross import EmaCrossStrategy

        with monkeypatch.context() as patch:
            patch.setattr(EmaCrossStrategy, "on_bar", forbidden_callback)
            assert await run(args(intake_dir, "--intake", "--trade-diagnostics")) == 0
        assert list(intake_dir.iterdir()) == [intake_dir / "manifest.json"]
        intake = json.loads((intake_dir / "manifest.json").read_text())
        assert intake["outcome"] == "intake_only"
        assert "trade_diagnostics" not in intake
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
        assert replay["row_counts"]["funding_observations"] == 1
        assert replay["research_scope"]["replayed_symbols"] == [name]
        assert replay["liquidation"]["research_screen"]["input_classification"] == "engineering_only"
        dataset = intake["intake_scope"]["dataset"]
        assert dataset["attestation_ref"] == "disposable-fixture"
        assert dataset["venue_verification_ref"] is None and dataset["venue_independently_verified_by_replay"] is False
        for key in ("inputs_sha256", "intake_scope_sha256"):
            assert replay[key] == intake[key]
        assert "trigger_source" in (replay_dir / "trades.csv").read_text().splitlines()[0]

        repeated = tmp_path / "repeat"
        assert await run(args(repeated)) == 0
        repeated_manifest = json.loads((repeated / "manifest.json").read_text())
        for filename in ("trades.csv", "equity.csv", "metrics.json", "coverage.json"):
            assert (repeated / filename).read_bytes() == (replay_dir / filename).read_bytes()
        for key in ("inputs_sha256", "intake_scope_sha256", "configuration_sha256", "research_scope_sha256", "artifacts"):
            assert repeated_manifest[key] == replay[key]

        diagnostics_path = tmp_path / "opt-in"
        assert await run(args(diagnostics_path, "--trade-diagnostics")) == 0
        diagnostics_manifest = json.loads((diagnostics_path / "manifest.json").read_text())
        descriptor = diagnostics_manifest["trade_diagnostics"]
        assert (descriptor["schema_version"], descriptor["status"], descriptor["rows"]) == (1, "complete", 0)
        assert diagnostics_manifest["dataset_pins_matched"] is True
        for filename, artifact in replay["artifacts"].items():
            assert diagnostics_manifest["artifacts"][filename] == artifact
            assert (diagnostics_path / filename).read_bytes() == (replay_dir / filename).read_bytes()
        for key in ("inputs_sha256", "intake_scope_sha256", "configuration_sha256", "research_scope_sha256"):
            assert diagnostics_manifest[key] == replay[key]

        async def reject(label, *flags):
            out = tmp_path / label
            assert await run(args(out, "--trade-diagnostics", *flags)) == 2
            assert list(out.iterdir()) == [out / "manifest.json"]
            document = json.loads((out / "manifest.json").read_text())
            assert document["trade_diagnostics"]["status"] == "rejected"
            assert document["trade_diagnostics"]["reasons"] == ["base_replay_rejected"]
            return document

        def forbidden_read(*_args, **_kwargs):
            pytest.fail("an unbound connection accessed protected input")

        evidence_path.write_text(json.dumps({**record, "server_ip": "127.0.0.2"}))
        with monkeypatch.context() as patch:
            patch.setattr(EmaCrossStrategy, "on_bar", forbidden_callback)
            patch.setattr(run_backtest, "read_schema_revisions", forbidden_read)
            patch.setattr(run_backtest, "_read_inputs", forbidden_read)
            rejected = await reject("wrong-connected-address-same-name")
        assert rejected["outcome"]["reason"] == "mark_source_unverified" and rejected["dataset_pins_matched"] is None

        with monkeypatch.context() as patch:
            patch.setattr(EmaCrossStrategy, "on_bar", forbidden_callback)
            evidence_path.write_text(json.dumps({**record, "intake_scope_sha256": "0" * 64}))
            rejected = await reject("wrong-scope-only")
            assert rejected["outcome"]["reason"] == "mark_source_unverified" and rejected["dataset_pins_matched"] is False
            assert rejected["inputs_sha256"] == intake["inputs_sha256"]
            assert rejected["intake_scope_sha256"] == intake["intake_scope_sha256"]

            (registry / "replacement.json").write_text(json.dumps({
                **record, "dataset_id": "substituted-dataset", "attestation_ref": "substituted-attestation",
            }))
            rejected = await reject("substituted-evidence", "--history-evidence", "replacement")
            assert rejected["outcome"]["reason"] == "mark_source_unverified" and rejected["dataset_pins_matched"] is False
            assert rejected["inputs_sha256"] == intake["inputs_sha256"]
            assert rejected["intake_scope_sha256"] != intake["intake_scope_sha256"]
            evidence_path.write_text(json.dumps(record))

            for label, table, column, before, after, time in (
                ("trade", "candles", "volume", 1, 2, "open_time_ms"),
                ("funding", "funding_settlements", "rate", ".0001", ".0002", "settlement_ms"),
                ("mark", "mark_price_klines", "high", 101, 102, "open_time_ms"),
            ):
                qualifier = ("AND source = 'binance_fundingRate:mainnet'" if label == "funding"
                             else "AND timeframe = '1h'")
                statement = text(f"UPDATE {table} SET {column} = CAST(:value AS numeric) "
                                 f"WHERE symbol = :sym AND {time} = :start {qualifier}")
                async with db.session() as session:
                    await session.execute(statement, {**params, "value": str(after)})
                rejected = await reject(f"mutated-{label}")
                assert rejected["outcome"]["reason"] == "mark_source_unverified"
                assert rejected["dataset_pins_matched"] is False
                assert rejected["inputs_sha256"] != intake["inputs_sha256"]
                assert rejected["intake_scope_sha256"] == intake["intake_scope_sha256"]
                async with db.session() as session:
                    await session.execute(statement, {**params, "value": str(before)})
        assert "does not match the owner-approved pins" in capsys.readouterr().err

        # Hold an incompatible lock in this disposable instance. Verify the
        # configured production deadline, then shorten it for the failure probe.
        identity = BoundRead.verify_identity
        load_marks = run_backtest.load_research_marks
        sqlstates = []

        async def short_deadline(self, approved):
            await identity(self, approved)
            assert await self._session.scalar(text("SHOW statement_timeout")) == "30s"
            await self._session.execute(text("SET LOCAL statement_timeout = '400ms'"))

        async def observe_timeout(*values):
            try:
                return await load_marks(*values)
            except MarkHistoryError as exc:
                sqlstates.append(exc.__cause__.orig.sqlstate)
                raise

        with monkeypatch.context() as patch:
            patch.setattr(EmaCrossStrategy, "on_bar", forbidden_callback)
            patch.setattr(BoundRead, "verify_identity", short_deadline)
            patch.setattr(run_backtest, "load_research_marks", observe_timeout)
            async with db.session() as lock:
                await lock.execute(text("LOCK TABLE mark_price_klines IN ACCESS EXCLUSIVE MODE"))
                rejected = await reject("mark-timeout")
        assert sqlstates == ["57014"]
        assert rejected["outcome"]["reason"] == "mark_history_unavailable"
        assert rejected["dataset_pins_matched"] is None

        async def missing_mark_relation(reader, *values):
            await reader._session.execute(text("SET LOCAL search_path = pg_temp"))
            return await observe_timeout(reader, *values)

        with monkeypatch.context() as patch:
            patch.setattr(EmaCrossStrategy, "on_bar", forbidden_callback)
            patch.setattr(run_backtest, "load_research_marks", missing_mark_relation)
            rejected = await reject("missing-marks-table")
        assert sqlstates == ["57014", "42P01"]
        assert rejected["outcome"]["reason"] == "mark_history_unavailable"

        mark_statements = []

        def count_marks(_connection, _cursor, statement, _params, _context, _many):
            if "mark_price_klines" in statement.lower():
                mark_statements.append(statement)

        trade = tmp_path / "trade"
        event.listen(Engine, "before_cursor_execute", count_marks)
        try:
            assert await run(build_parser().parse_args([
                "--start", "2025-01-01", "--end", "2025-01-02", "--no-warmup", "--symbols", name,
                "--liquidation-source", "trade", "--out", str(trade),
            ])) == 0
        finally:
            event.remove(Engine, "before_cursor_execute", count_marks)
        assert mark_statements == []
        manifest = json.loads((trade / "manifest.json").read_text())
        assert manifest["row_counts"]["mark_rows_read"] == 0
        assert manifest["liquidation"]["research_screen"]["input_classification"] == "legacy_comparison_only"
    finally:
        async with db.session() as session:
            for table in ("candles", "mark_price_klines", "funding_settlements"):
                await session.execute(text(f"DELETE FROM {table} WHERE symbol = :sym"), {"sym": name})
        await db.stop()

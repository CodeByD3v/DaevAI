"""P1-A barriers with read, callback, and iterator traps."""

import json
from collections.abc import Mapping
from contextlib import nullcontext
from dataclasses import replace
from datetime import UTC, datetime
from functools import partial
from types import SimpleNamespace

import pytest

from backtest.data import FUNDING_READ_PAD_MS, FundingHistory, ResearchBars
from backtest.engine import Backtester
from backtest.funding import (
    MAX_MARK_FUNDING_CANDIDATES,
    FundingEventLimitError,
    FundingSchedule,
    RateSource,
    Settlement,
)
from backtest.mark import (
    EXAMPLE_LIMIT,
    MAX_MARK_ROWS,
    MarkBar,
    MarkHistory,
    MarkHistoryError,
    qualify_marks,
)
from backtest.models import HOUR_MS as H
from backtest.models import BacktestConfig
from backtest.universe import UniverseSelection
from tests.test_backtest_mark_liquidation import Scripted, candle, intent
from tools import run_backtest as cli

START = 1_735_689_600_000
END = START + 24 * H
URL = "postgresql+asyncpg://p1a_test@127.0.0.1:55491/p1a_fixture"


def forbidden(*_args, **_kwargs):
    pytest.fail("a rejected stage touched protected input or ran a callback")


def evidence(**changes):
    return {
        "dataset_id": "admission-control", "source_kind": "synthetic", "host": "127.0.0.1", "port": 55491,
        "database": "p1a_fixture", "server_ip": "127.0.0.1", "timeframe": "1h", "universe": "all",
        "symbols": ["A"], "authorized_start_ms": START - FUNDING_READ_PAD_MS,
        "authorized_end_ms_exclusive": END + FUNDING_READ_PAD_MS + 1, "closed_through_ms": END,
        "attestation_ref": "synthetic test fixture", "inputs_sha256": "1" * 64, "intake_scope_sha256": "2" * 64,
        **changes,
    }


def write_record(tmp_path, monkeypatch, record):
    monkeypatch.setenv("DAEVAI_P1A_EVIDENCE_DIR", str(tmp_path))
    (tmp_path / "fixture.json").write_text(json.dumps(record), encoding="utf-8")


def args(out, *flags):
    return cli.build_parser().parse_args([
        "--start", "2025-01-01", "--end", "2025-01-02", "--no-warmup", "--symbols", "A",
        "--history-network", "mainnet", "--history-evidence", "fixture", "--out", str(out), *flags,
    ])


@pytest.mark.parametrize(("changes", "flags", "url", "testnet"), [
    pytest.param({}, (), URL.replace("p1a_fixture", "other"), False, id="configured-database"),
    pytest.param({}, (), URL.replace("127.0.0.1", "localhost"), False, id="configured-host-same-database"),
    pytest.param({}, (), URL.replace("55491", "55492"), False, id="configured-port-same-database"),
    pytest.param({}, (), URL + "?host=localhost", False, id="configured-url-override"),
    pytest.param({"server_ip": "192.0.2.1"}, (), URL, False, id="synthetic-source-nonloopback"),
    pytest.param({"source_kind": "mainnet", "venue_verification_ref": "owner"}, (), URL, True,
                 id="mainnet-source-configured-testnet"),
    pytest.param({"source_kind": "mainnet"}, (), URL, False, id="venue-evidence-missing"),
    pytest.param({"network": "testnet"}, (), URL, False, id="testnet-evidence-record"),
    pytest.param({}, ("--history-network", "testnet"), URL, False, id="testnet-request"),
    pytest.param({}, ("--history-evidence", "absent"), URL, False, id="missing-evidence"),
    pytest.param({"authorized_start_ms": START + H}, (), URL, False, id="unauthorized-trade-left"),
    pytest.param({"authorized_end_ms_exclusive": END - H}, (), URL, False, id="unauthorized-trade-right"),
    pytest.param({"authorized_start_ms": START - FUNDING_READ_PAD_MS + 1}, (), URL, False,
                 id="unauthorized-left-funding-pad"),
    pytest.param({"authorized_end_ms_exclusive": END + FUNDING_READ_PAD_MS}, (), URL, False,
                 id="unauthorized-inclusive-right-funding-pad"),
    pytest.param({}, ("--slow", "20"), URL, False, id="unauthorized-warmup"),
    pytest.param({"closed_through_ms": END - H}, (), URL, False, id="unclosed-end"),
    pytest.param({"timeframe": "4h"}, (), URL, False, id="wrong-timeframe"),
    pytest.param({"symbols": ["B"]}, (), URL, False, id="wrong-symbol"),
    pytest.param({"universe": "different"}, (), URL, False, id="wrong-universe"),
])
async def test_t11_unauthorized_admission_never_opens_a_database(tmp_path, monkeypatch, changes, flags,
                                                                  url, testnet):
    write_record(tmp_path, monkeypatch, evidence(**changes))
    monkeypatch.setattr(cli, "get_config", lambda: SimpleNamespace(resolved_database_url=url, binance_testnet=testnet))
    monkeypatch.setattr(cli, "Database", forbidden)
    monkeypatch.setattr(cli, "_read_inputs", forbidden)
    monkeypatch.setattr(cli.EmaCrossStrategy, "on_bar", forbidden)
    out = tmp_path / "run"
    options = args(out, *flags)
    if "--slow" in flags:
        options.no_warmup = False
    assert await cli.run(options) == 2
    assert list(out.iterdir()) == [out / "manifest.json"]
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["outcome"]["reason"] == "mark_source_unverified"
    assert manifest["dataset_pins_matched"] is None


@pytest.mark.parametrize("delta", [0, 1], ids=["at-limit", "over-limit"])
async def test_t12_cli_mark_preflight_has_exact_boundary(tmp_path, monkeypatch, delta):
    # A day-aligned pair at 1m can straddle the shared limit by one qualifying
    # row when the listing boundary is shifted one minute.
    bar = 60_000
    end = START + 1390 * 24 * H  # 2,001,600 one-minute bars.
    listing = end - (MAX_MARK_ROWS + delta) * bar
    write_record(tmp_path, monkeypatch, evidence(
        timeframe="1m", authorized_end_ms_exclusive=end + FUNDING_READ_PAD_MS + 1, closed_through_ms=end,
    ))
    monkeypatch.setattr(cli, "get_config", lambda: SimpleNamespace(resolved_database_url=URL, binance_testnet=False))
    calls = []

    class Reader:
        def __init__(self, _session):
            pass

        async def verify_identity(self, _evidence):
            pass

        def session(self):
            calls.append("mark query")
            raise MarkHistoryError("mark_query_reached", "test stops at first bounded SQL request")

    class Database:
        def __init__(self, _url):
            pass

        async def start(self):
            pass

        async def stop(self):
            pass

        def session(self):
            return nullcontext(None)

    async def schema(_db):
        return []

    async def universe(_db, candidates, _policy):
        return UniverseSelection("all", candidates)

    async def bars(*_args, **_kwargs):
        coverage = SimpleNamespace(onboard_date_ms=listing, as_dict=dict)
        return ResearchBars({"A": [candle(0)]}, {"A": coverage}, {})

    monkeypatch.setattr(cli, "Database", Database)
    monkeypatch.setattr(cli, "BoundRead", Reader)
    monkeypatch.setattr(cli, "read_schema_revisions", schema)
    monkeypatch.setattr(cli, "select_universe", universe)
    monkeypatch.setattr(cli, "load_research_bars", bars)
    monkeypatch.setattr(cli, "load_funding_history", forbidden)
    monkeypatch.setattr(cli.EmaCrossStrategy, "on_bar", forbidden)
    out = tmp_path / "run"
    # The test window is historical relative to this simulated replay clock.
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2030, 1, 1, tzinfo=UTC)

    monkeypatch.setattr(cli, "datetime", Clock)
    options = args(out, "--timeframe", "1m", "--end", datetime.fromtimestamp(end / 1000, UTC).date().isoformat())
    assert await cli.run(options) == 2
    assert list(out.iterdir()) == [out / "manifest.json"]
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["outcome"]["reason"] == ("mark_row_limit_exceeded" if delta else "mark_query_reached")
    assert calls == ([] if delta else ["mark query"])


def test_t12_overflow_does_not_consume_beyond_expected_plus_one():
    class MalformedRows:
        def __len__(self):
            return 1

        def __iter__(self):
            for i in range(55):
                yield MarkBar(i * H, 100, float("nan"), 99, 100)
            yield object()
            pytest.fail("read beyond the expected-plus-one overflow sentinel")

    result = qualify_marks("1h", {"A": (0, 55 * H)}, {"A": [candle(i) for i in range(55)]},
                           {"A": MalformedRows()}, require_native_prices=True)
    report = result.coverage["A"]
    assert report["rows_read"] == report["invalid_rows"] == 56
    assert report["rows_read_is_lower_bound"] is True
    assert report["invalid_examples"] == [i * H for i in range(EXAMPLE_LIMIT)]
    assert report["missing_intervals"] == [(0, 55 * H)]
    assert set(report["reasons"]) == {"invalid_ohlc", "misaligned_timestamp", "no_mark_history", "row_overflow"}
    assert result.matched["A"] == () and not result.bars


def test_t12_missing_examples_are_bounded_and_no_executable_rows_are_consumed():
    series = [MarkBar(i * H, 100, 101, 99, 100) for i in range(0, 62, 2)]
    result = qualify_marks("1h", {"A": (0, 62 * H)}, {"A": [candle(i) for i in range(62)]}, {"A": series})
    report = result.coverage["A"]
    assert report["missing_interval_count"] == 31
    assert report["missing_intervals"] == [((2*i + 1) * H, (2*i + 2) * H) for i in range(EXAMPLE_LIMIT)]
    assert set(report["reasons"]) == {"missing_internal", "missing_trailing"}

    class NoRows:
        __iter__ = forbidden

    empty = qualify_marks("1h", {"A": (H, H)}, {"A": []}, {"A": NoRows()})
    assert empty.coverage["A"]["rows_read"] == 0
    assert "no_executable_bars" in empty.excluded["A"]

    end = MAX_MARK_ROWS * H
    sparse = qualify_marks("1h", {"A": (0, end)}, {"A": [candle(0)]}, {"A": []})
    report = sparse.coverage["A"]
    assert report["expected_bars"] == MAX_MARK_ROWS and report["rows_read"] == 0
    assert report["missing_interval_count"] == 1 and report["missing_intervals"] == [(0, end)]


@pytest.mark.parametrize("second", ["A", "unexpected"])
def test_t12_duplicate_or_unexpected_keys_stop_mapping_iteration(second):
    class UntrustedKeys(Mapping):
        def __len__(self):
            return 0

        def __iter__(self):
            yield "A"
            yield second
            forbidden()

        __getitem__ = forbidden

    with pytest.raises(MarkHistoryError, match="repeated or unexpected symbol") as error:
        Backtester(BacktestConfig(liquidation_source="mark"), Scripted({})).run(
            {"A": [candle(0)]}, mark_history=MarkHistory("1h", 0, H, UntrustedKeys()),
        )
    assert error.value.reason == "mark_input_integrity_error"


def test_mark_compatibility_rejects_tiny_interval_before_callbacks(monkeypatch):
    with pytest.raises(FundingEventLimitError, match="256 grid candidates"):
        BacktestConfig(liquidation_source="mark", funding_interval_ms=1)
    schedule = FundingSchedule(.001, interval_ms=1)
    monkeypatch.setattr(Scripted, "on_bar", forbidden)
    monkeypatch.setattr(schedule, "events", forbidden)
    with pytest.raises(MarkHistoryError, match="256 grid candidates") as error:
        Backtester(BacktestConfig(liquidation_source="mark"), Scripted({}), funding=schedule).run(
            {"A": [candle(0)]}, mark_history=MarkHistory("1h", 0, H, {"A": [MarkBar(0, 100, 101, 99, 100)]}),
        )
    assert error.value.reason == "funding_history_unavailable"
    assert BacktestConfig(funding_interval_ms=1).liquidation_source == "trade"
    assert [event.time_ms for event in FundingSchedule(.001, interval_ms=1).events("A", 1, 4)] == [2, 3, 4]


def test_funding_candidate_limit_counts_before_grid_iteration_and_stored_slice(monkeypatch):
    from backtest import funding

    limit = MAX_MARK_FUNDING_CANDIDATES
    interval = 4 * H // limit
    assert BacktestConfig(timeframe="4h", liquidation_source="mark", funding_interval_ms=interval)
    with pytest.raises(FundingEventLimitError):
        BacktestConfig(timeframe="4h", liquidation_source="mark", funding_interval_ms=interval - 1)
    schedule = FundingSchedule(.001, interval_ms=interval)
    allowed = schedule.events("A", 0, 4 * H, max_candidates=limit)
    assert len(allowed) == limit and allowed[0].time_ms == interval and allowed[-1].time_ms == 4 * H

    rows = [Settlement(t, .001, RateSource.EXACT_SETTLEMENT, 100) for t in range(1, limit + 2)]
    strict = FundingSchedule(0, interval_ms=1, stored={"A": rows}, strict=True)
    strict.validate_mark_replay(H)
    assert strict.events("A", 1, limit + 1, max_candidates=limit) == rows[1:]

    class NoSlice(list):
        __getitem__ = forbidden

    strict._history["A"].entries = NoSlice(rows)
    with pytest.raises(FundingEventLimitError, match="exceeds 256 candidates"):
        strict.events("A", 0, H, max_candidates=limit)
    monkeypatch.setattr(funding, "bisect_left", forbidden)
    with pytest.raises(FundingEventLimitError, match="exceeds 256 candidates"):
        FundingSchedule(.001, interval_ms=1).events("A", 0, H, max_candidates=limit)
    compat = FundingSchedule(.001, interval_ms=interval, stored={"A": rows[:1]})
    with pytest.raises(FundingEventLimitError, match="exceeds 256 candidates"):
        compat.events("A", 0, 4 * H, max_candidates=limit)


def test_t11_direct_input_is_frozen_before_callback_mutation():
    marks = [MarkBar(i * H, 100, 101, 69 if i == 2 else 99, 100) for i in range(4)]
    trades = [candle(i, 100, 110, 80 if i == 2 else 99, 100) for i in range(4)]
    caller_marks = {"A": marks}
    caller_trades = {"A": trades}

    class MutatingStrategy(Scripted):
        def on_bar(self, symbol, bar):
            if bar.open_time_ms == 0:
                caller_marks.clear()
                marks.clear()
                trades[2] = candle(2)
                return intent()
            return None

    config = BacktestConfig(initial_equity=1000, risk_per_trade=.07, leverage=3, maintenance_margin=1/30,
                            taker_fee=.001, liquidation_fee=.01, slippage=0, liquidation_source="mark")
    result = Backtester(config, MutatingStrategy({})).run(
        caller_trades, mark_history=MarkHistory("1h", 0, 4 * H, caller_marks),
    )
    (record,) = result.trades
    assert (record.exit_reason, record.execution_reference) == ("LIQUIDATED", 80)
    assert result.input_classification == "engineering_only"
    assert result.equity_curve[-1][1] == pytest.approx(958.20)


@pytest.mark.parametrize("scenario", ["A23", "A24", "A29", "A30", "T4-strict-funding-cohort", "P1B-pinned"])
async def test_mark_report_scenarios(tmp_path, monkeypatch, scenario):
    from csv import DictReader

    strict = scenario == "T4-strict-funding-cohort"
    symbols = ["A", "B"] if scenario in {"A23", "A24"} or strict else ["A"]
    bars = {"A": [replace(candle(i, 100, 110, 80, 100), open_time_ms=START + i * H) for i in range(24)]}
    if "B" in symbols:
        bars["B"] = [replace(candle(i, 100, 100 + i, 98, 100 + i), open_time_ms=START + i * H)
                     for i in range(24)]
    mark_rows = {
        symbol: [MarkBar(bar.open_time_ms, bar.open, bar.high, bar.low, bar.close) for bar in series]
        for symbol, series in bars.items()
    }
    if scenario == "A23":
        mark_rows.clear()
    elif scenario == "A24":
        del mark_rows["B"][2]
    elif not strict:
        mark_rows["A"][2] = MarkBar(START + 2 * H, 100, 109, 69, 100)
    record = evidence(symbols=symbols, inputs_sha256=None, intake_scope_sha256=None)
    write_record(tmp_path, monkeypatch, record)

    class DB:
        def __init__(self, _url):
            pass

        async def start(self):
            pass

        async def stop(self):
            pass

        def session(self):
            return nullcontext(None)

    class Reader:
        def __init__(self, _session):
            pass

        async def verify_identity(self, _evidence):
            pass

    async def schema(_db):
        return ["synthetic-fixture"]

    async def universe(_db, candidates, _policy):
        return UniverseSelection("all", candidates)

    async def load_bars(*_args, **_kwargs):
        return ResearchBars(bars, {}, {})

    async def load_marks(_db, timeframe, research, start, end, closed):
        assert (start, end, closed) == (START, END, END)
        return qualify_marks(timeframe, {symbol: (start, end) for symbol in symbols}, research.bars, mark_rows)

    async def load_funding(_db, selected, *_args, **_kwargs):
        if strict:
            assert selected == ["A", "B"]
            return FundingHistory({
                "A": [Settlement(START + i * H, 0, RateSource.EXACT_SETTLEMENT, 100) for i in range(-1, 26)],
            })
        assert selected == ["A"]
        return FundingHistory({})

    def signal(_strategy, symbol, bar):
        assert symbol == "A"
        return replace(intent(), max_bars=48) if bar.open_time_ms == START else None

    monkeypatch.setattr(cli, "get_config", lambda: SimpleNamespace(resolved_database_url=URL, binance_testnet=False))
    monkeypatch.setattr(cli, "Database", DB)
    monkeypatch.setattr(cli, "BoundRead", Reader)
    monkeypatch.setattr(cli, "read_schema_revisions", schema)
    monkeypatch.setattr(cli, "select_universe", universe)
    monkeypatch.setattr(cli, "load_research_bars", load_bars)
    monkeypatch.setattr(cli, "load_research_marks", load_marks)
    monkeypatch.setattr(cli, "load_funding_history", forbidden if scenario == "A23" else load_funding)
    monkeypatch.setattr(cli.EmaCrossStrategy, "on_bar", forbidden if scenario == "A23" else signal)
    monkeypatch.setattr(cli, "BacktestConfig", partial(BacktestConfig, maintenance_margin=1/30, liquidation_fee=.01))

    async def execute(name, expected, *flags):
        out = tmp_path / name
        assert await cli.run(args(out, "--symbols", ",".join(symbols), "--leverage", "3", "--equity", "1000",
                                  "--risk", ".07", "--slippage", "0", "--taker-fee", ".001",
                                  "--assumed-funding", "0", "--funding-mode", "strict" if strict else "compat",
                                  *flags)) == expected
        return out, json.loads((out / "manifest.json").read_text(encoding="utf-8"))

    async def pin(label):
        with monkeypatch.context() as patch:
            patch.setattr(cli.EmaCrossStrategy, "on_bar", forbidden)
            _out, intake = await execute(label, 0, "--intake")
        for key in ("inputs_sha256", "intake_scope_sha256"):
            record[key] = intake[key]
        write_record(tmp_path, monkeypatch, record)

    if scenario == "A23":
        write_record(tmp_path, monkeypatch, {**record, "inputs_sha256": "1" * 64, "intake_scope_sha256": "2" * 64})
        out, manifest = await execute("empty", 2)
        assert list(out.iterdir()) == [out / "manifest.json"]
        assert manifest["outcome"]["reason"] == "insufficient_mark_coverage"
        assert manifest["research_scope"]["candle_qualified_symbols"] == ["A", "B"]
        assert manifest["research_scope"]["replayed_symbols"] == [] and not manifest["artifacts"]
        rejected, report = await execute("diagnostics-rejected", 2, "--trade-diagnostics")
        assert report["outcome"] == manifest["outcome"]
        assert report["trade_diagnostics"]["status"] == "rejected"
        assert report["trade_diagnostics"]["reasons"] == ["base_replay_rejected"]
        assert list(rejected.iterdir()) == [rejected / "manifest.json"]
        return

    await pin("intake")
    out, manifest = await execute("first", 0)
    (trade,) = list(DictReader((out / "trades.csv").read_text(encoding="utf-8").splitlines()))
    metrics = json.loads((out / "metrics.json").read_text(encoding="utf-8"))
    assert trade["symbol"] == "A" and float(trade["quantity"]) == pytest.approx(2)
    if scenario == "P1B-pinned":
        with monkeypatch.context() as patch:
            patch.setattr(cli.EmaCrossStrategy, "on_bar", forbidden)
            intake_path, intake = await execute("diagnostics-intake", 0, "--intake", "--trade-diagnostics")
        assert intake["outcome"] == "intake_only"
        assert "trade_diagnostics" not in intake
        assert not intake["artifacts"]
        assert list(intake_path.iterdir()) == [intake_path / "manifest.json"]
        enabled_path, enabled = await execute("diagnostics-enabled", 0, "--trade-diagnostics")
        assert enabled["schema_version"] == manifest["schema_version"] == 3
        assert enabled["dataset_pins_matched"] is True
        for key in ("configuration_sha256", "research_scope_sha256", "intake_scope_sha256", "inputs_sha256"):
            assert enabled[key] == manifest[key]
        for key in manifest["artifacts"]:
            assert (enabled_path / key).read_bytes() == (out / key).read_bytes()
            assert enabled["artifacts"][key] == manifest["artifacts"][key]
        assert enabled["trade_diagnostics"]["status"] == "complete"
        assert enabled["trade_diagnostics"]["rows"] == 1
        return
    if scenario == "A24":
        scope = manifest["research_scope"]
        assert scope["candle_qualified_symbols"] == ["A", "B"] and scope["replayed_symbols"] == ["A"]
        assert scope["mark_coverage"]["B"]["missing_intervals"] == [[START + 2 * H, START + 3 * H]]
        assert metrics["buy_and_hold"] == {"equal_weight_pct": 0.0, "btc_pct": None}
        assert trade["exit_reason"] == "END" and float(trade["fees"]) == pytest.approx(.40)
        assert float((out / "equity.csv").read_text().splitlines()[-1].split(",")[-1]) == pytest.approx(999.60)
        return
    if strict:
        scope = manifest["research_scope"]
        assert scope["candle_qualified_symbols"] == scope["mark_qualified_symbols"] == ["A", "B"]
        assert scope["funding_assessed_symbols"] == ["A", "B"] and scope["replayed_symbols"] == ["A"]
        assert "B" in scope["funding_exclusions"] and "B" not in scope["mark_exclusions"]
        assert metrics["buy_and_hold"]["equal_weight_pct"] == 0
        return

    assert trade["exit_reason"] == "LIQUIDATED" and float(trade["exit_price"]) == 80
    assert float(trade["fees"]) == pytest.approx(1.80)
    assert float((out / "equity.csv").read_text().splitlines()[-1].split(",")[-1]) == pytest.approx(958.20)
    if scenario == "A30":
        mark_rows["A"][2] = replace(mark_rows["A"][2], high=110)
        await pin("updated-intake")
    repeated, final = await execute("second", 0)
    assert (final["inputs_sha256"] == manifest["inputs_sha256"]) == (scenario == "A29")
    for key in ("configuration_sha256", "research_scope_sha256", "intake_scope_sha256", "artifacts"):
        assert final[key] == manifest[key]
    for filename in final["artifacts"]:
        assert (repeated / filename).read_bytes() == (out / filename).read_bytes()


@pytest.mark.parametrize(("field", "value"), [
    ("open", 101), ("high", 110), ("low", 98), ("close", 99), ("open_time_ms", H + 1),
])
def test_t6_mark_fields_change_digest_even_for_excluded_history(field, value):
    trade = {"A": [candle(0), candle(1), candle(2)]}
    row = MarkBar(H, 100, 102, 99, 100)
    normalized = []
    for item in (row, replace(row, **{field: value})):
        marks = qualify_marks("1h", {"A": (0, 3 * H)}, trade, {"A": [item]})
        assert not marks.bars and "A" in marks.excluded
        inputs = cli.ResearchInputs(["A"], UniverseSelection("all", ["A"]), ResearchBars(trade, {}, {}), None,
                                    marks=marks, dataset={"network": "mainnet", "timeframe": "1h"})
        normalized.append(cli._fingerprint_inputs(inputs))
        if field == "open_time_ms" and item is not row:
            assert marks.matched["A"] == () and "misaligned_timestamp" in marks.excluded["A"]
    assert normalized[0] != normalized[1]

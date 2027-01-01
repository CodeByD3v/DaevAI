"""Causal replay regression fixtures with independently chosen price domains."""

import json
from dataclasses import replace
from pathlib import Path

import pytest

from backtest.engine import Backtester
from backtest.funding import FundingSchedule
from backtest.models import BacktestConfig
from features.contracts import MarketKey, StreamKey
from features.manifest import feature_manifest, snapshot_bytes
from features.registry import DEFAULT_PARAMETERS, FeatureProfile
from research.contracts import BAR_MS, MAX_ARM_CANDLES, ResearchError, Span
from research.datasets import DatasetStore
from research.registry import Registry
from research.replay import (
    EmaReference,
    ExecutionProjection,
    ReleaseBridge,
    decisions,
    execution_projection,
    run_fold_arm,
    seal_decisions,
    snapshot_decisions,
    stress_costs,
)
from shared.models import Direction
from strategy.base import Bar, TradeIntent
from strategy.ema_cross import EmaCrossStrategy
from tests.p1c_cases import authorized, candle, feed
from tests.test_p1d_snapshots import FixtureSource, lease, trade

W = BAR_MS
A = MarketKey("A", "4h")


def test_after_cutoff_repair_changes_only_a_separately_admitted_lag() -> None:
    scope, raw_request = authorized(A)
    request = replace(raw_request, start_ms=W, end_ms=4 * W, warmup_start_ms=W)
    original = candle(request, 0, key=A, record_id="original")
    repair = candle(request, 0, key=A, record_id="repair", supersedes="original",
                    available=W + 1, values=(100, 121, 99, 120, 100))
    tail = [candle(request, 1, key=A), candle(request, 2, key=A)]
    stream = StreamKey(A, "candle")
    first = tuple(seal_decisions(scope, request, feed(request, {stream: (original, *tail)}),
                                 FeatureProfile("no-mask", ())))
    second = tuple(seal_decisions(scope, request, feed(request, {stream: (original, repair, *tail)}),
                                  FeatureProfile("no-mask", ())))
    lagged = tuple(seal_decisions(scope, request, feed(request, {stream: (original, repair, *tail)}),
                                  FeatureProfile("delayed", (), decision_lag_ms=1)))
    assert first == second
    assert second[0].candle is not None and second[0].candle.bar.close == 100
    assert lagged[0].candle is not None and lagged[0].candle.bar.close == 120
    assert lagged[0].cutoff_ms == W + 1


def test_ema_atr_uses_the_sealed_warmup_and_rewarms_after_a_gap() -> None:
    scope, raw_request = authorized(A)
    request = replace(raw_request, start_ms=W, end_ms=11 * W, warmup_start_ms=W)
    stream = StreamKey(A, "candle")
    profile = FeatureProfile("no-mask", ())
    validation = Span(start=3 * W, end=11 * W)
    flat = (100, 100, 100, 100, 100)
    rising = (100, 105, 99, 104, 100)
    bars = [candle(request, i, key=A, values=flat if i % 5 != 3 else rising, record_id=f"bar{i}")
            for i in (0, 1, 2, 3, 5, 6, 7, 8)]
    repair = candle(request, 0, key=A, values=(100, 121, 99, 120, 100),
                    record_id="repair", supersedes="bar0", available=W + 1)

    def collect(observations):
        policy = EmaReference()
        policy.strategy = EmaCrossStrategy(fast=2, slow=3, atr_period=2)
        sealed = seal_decisions(scope, request, feed(request, {stream: observations}), profile)
        return tuple(decisions(sealed, policy, validation))

    baseline = collect(bars)
    assert collect([bars[0], repair, *bars[1:]]) == baseline
    assert baseline[3].intent == TradeIntent(Direction.LONG, 98, 113, 48, rationale="EMA2/3 cross, ATR2=3")
    assert baseline[4].reason == "decision_candle_unavailable"
    assert all(item.intent is None for item in baseline[4:8])
    assert baseline[8].intent == baseline[3].intent


def test_prospective_feature_manifest_requires_the_research_guard_before_reads() -> None:
    scope, raw_request = authorized(A, evidence_class="qualified_prospective")
    request = replace(raw_request, start_ms=W, end_ms=3 * W, warmup_start_ms=W)
    stream = StreamKey(A, "candle")
    inputs = feed(request, {stream: (candle(request, 0, key=A), candle(request, 1, key=A))})
    profile = FeatureProfile("prospective-fixture", (), timing_evidence_ref="synthetic-registration")
    opened = []

    def open_window(window):
        opened.append(window.stream.family)
        return inputs.open(window)

    watched = replace(inputs, open=open_window)
    with pytest.raises(ResearchError, match="unauthorized_scope"):
        tuple(seal_decisions(scope, request, watched, profile))

    def unavailable():
        raise ResearchError("freeze_required")

    with pytest.raises(ResearchError, match="freeze_required"):
        tuple(seal_decisions(scope, request, watched, profile, prospective_guard=unavailable))
    assert opened == []
    sealed = tuple(seal_decisions(scope, request, watched, profile, prospective_guard=lambda: None))
    assert len(sealed) == 2
    for item in sealed:
        assert json.loads(snapshot_bytes(item.snapshot))["evidence_class"] == "qualified_prospective"
        assert item.snapshot.bound_manifest.prospective
    assert json.loads(feature_manifest(profile, DEFAULT_PARAMETERS))["schema_version"] == 1
    assert json.loads(feature_manifest(profile, DEFAULT_PARAMETERS, prospective=True))["schema_version"] == 2


def test_required_feature_abstention_precedes_the_strategy_callback() -> None:
    class NoMissingInputs:
        def observe(self, _item):
            pytest.fail("strategy callback received an input with a missing required feature")

        def reset(self, _symbol: str) -> None:
            pass

    scope, raw_request = authorized(A)
    request = replace(raw_request, start_ms=W, end_ms=2 * W, warmup_start_ms=W)
    inputs = feed(request, {StreamKey(A, "candle"): (candle(request, 0, key=A),)})
    sealed, = seal_decisions(scope, request, inputs, FeatureProfile("require-atr", ("atr.v1",)))
    assert sealed.candle is not None and sealed.snapshot.abstain
    record, = decisions((sealed,), NoMissingInputs(), Span(start=0, end=2 * W))
    assert record.reason == "required_features_unavailable"
    assert record.intent is None and record.close_price == 100


def test_release_bridge_is_time_only_and_engine_retains_price_validation() -> None:
    intent = TradeIntent(Direction.LONG, 95, 110, 4)
    planned = ((W, "A", intent),)
    normal = [
        Bar(0, 100, 101, 99, 100, 10), Bar(W, 100, 105, 99, 103, 10),
        Bar(2 * W, 104, 105, 100, 104, 10),
    ]
    repaired = [replace(normal[0], high=121, close=120), *normal[1:]]
    span = Span(start=0, end=3 * W)
    # The stable decision intent is returned even when execution OHLC changes.
    assert ReleaseBridge(iter(planned), span).on_bar("A", normal[0]) == intent
    assert ReleaseBridge(iter(planned), span).on_bar("A", repaired[0]) == intent
    cfg = BacktestConfig(timeframe="4h")
    normal_run = Backtester(cfg, ReleaseBridge(iter(planned), span)).run({"A": normal}, trade_from_ms=0)
    repair_run = Backtester(cfg, ReleaseBridge(iter(planned), span)).run({"A": repaired}, trade_from_ms=0)
    assert len(normal_run.trades) == 1 and normal_run.trades[0].entry_time_ms == W
    assert not repair_run.trades and repair_run.skipped["invalid_target"] == 1


def test_adjudication_collapses_aliases_and_rejects_conflicting_or_future_proof() -> None:
    original = replace(trade(), record_id="real")
    alias = replace(original, record_id="alias")
    repair = replace(trade(102), record_id="repair", received_ms=W + 1, available_ms=W + 1,
                     payload=(*trade(102).payload[:-2], original.record_id, None))
    future = replace(trade(103), record_id="future", received_ms=W + 2, available_ms=W + 2,
                     payload=(*trade(103).payload[:-2], repair.record_id, None))
    config = BacktestConfig(timeframe="4h")

    def close(rows) -> float:
        projection = execution_projection(rows, ("AAA",), Span(start=0, end=W), config,
                                          adjudication_ms=W + 1, warmup_start_ms=0)
        return projection.trade["AAA"][0].close

    assert close((original, repair)) == 102
    assert close((alias, original, repair, future)) == close((future, repair, original, alias)) == 102
    conflicting = replace(original, payload=trade(102).payload)
    with pytest.raises(ResearchError, match="execution_conflict"):
        close((original, conflicting, repair))
    late_parent = replace(original, available_ms=W + 2, received_ms=W + 2)
    with pytest.raises(ResearchError, match="execution_conflict"):
        close((repair, late_parent))
    early_child = replace(repair, available_ms=W, received_ms=W)
    with pytest.raises(ResearchError, match="execution_conflict"):
        close((replace(late_parent, available_ms=W + 1, received_ms=W + 1), early_child))


def test_first_validation_callback_and_end_are_non_executable() -> None:
    intent = TradeIntent(Direction.LONG, 95, 110, 4)
    validation = Span(start=W, end=3 * W)
    bridge = ReleaseBridge(iter(((W, "A", intent), (2 * W, "A", intent), (3 * W, "A", intent))), validation)
    assert bridge.on_bar("A", Bar(0, 100, 101, 99, 100, 10)) is None
    assert bridge.on_bar("A", Bar(W, 100, 101, 99, 100, 10)) == intent
    assert bridge.on_bar("A", Bar(2 * W, 100, 101, 99, 100, 10)) is None


@pytest.mark.asyncio
async def test_retained_availability_index_does_not_replace_an_earlier_close(tmp_path: Path) -> None:
    store = DatasetStore(Registry(tmp_path / "index.sqlite"), tmp_path, "research-root", quota_bytes=1 << 31)
    binder = lease()
    original = trade()
    # Same event, newer proved version available one millisecond after the original decision.
    repair = replace(trade(102), record_id="repaired", received_ms=W + 1, available_ms=W + 1,
                     payload=(*trade(102).payload[:-2], original.record_id, None))
    ref = await store.extract(binder, FixtureSource(binder.grant.source, (original, repair)), tmp_path / "run")
    with store.open_snapshot(lease("run-development", ref), ref) as verified:
        sealed = list(snapshot_decisions(verified, Span(start=0, end=2 * W), warmup_start_ms=0,
                                         funding_start_ms=0, profile=FeatureProfile("empty", ()),
                                         private_root=tmp_path))
    assert len(sealed) == 1 and sealed[0].candle is not None
    assert sealed[0].candle.bar.close == 101 and sealed[0].candle.evidence.record_id == original.record_id


def test_cost_stress_reruns_sizing_and_preserves_funding_and_liquidation_fees() -> None:
    cfg = BacktestConfig(timeframe="4h", initial_equity=1000, slippage=.001, maker_fee=.002, taker_fee=.002,
                         assumed_funding_8h=0)
    data = ExecutionProjection(
        {"A": [Bar(0, 100, 101, 99, 100, 10), Bar(W, 100, 102, 99, 101, 10),
               Bar(2 * W, 101, 111, 100, 110, 10)]},
        {}, FundingSchedule(0), Span(start=0, end=3 * W),
    )
    plan = ((W, "A", TradeIntent(Direction.LONG, 95, 110, 4)),)
    base = run_fold_arm(cfg, data, plan, name="synthetic")
    stressed_cfg = stress_costs(cfg, 1.5)
    stressed = run_fold_arm(stressed_cfg, data, plan, name="synthetic")
    one, = base.trades
    two, = stressed.trades
    assert one.entry_price == pytest.approx(100.1)
    assert two.entry_price == pytest.approx(100.15)
    assert one.quantity != two.quantity
    for record, result, active in ((one, base, cfg), (two, stressed, stressed_cfg)):
        gross = (110 - record.entry_price) * record.quantity
        fee = (110 + record.entry_price) * record.quantity * active.taker_fee
        assert record.net_pnl == pytest.approx(gross - fee)
        assert result.equity_curve[-1][1] == pytest.approx(1000 + record.net_pnl)
    assert stressed_cfg.liquidation_fee == cfg.liquidation_fee
    assert one.funding == two.funding


def test_direct_replay_arm_overflow_is_rejected_before_candle_iteration() -> None:
    class OversizedBars(list[Bar]):
        def __len__(self) -> int:
            return MAX_ARM_CANDLES + 1

        def __iter__(self):
            pytest.fail("overflowing arm started reading candle payloads")

    execution = ExecutionProjection({"A": OversizedBars()}, {}, FundingSchedule(0), Span(start=0, end=W))
    with pytest.raises(ResearchError, match="replay_candle_limit"):
        run_fold_arm(BacktestConfig(timeframe="4h"), execution, (), name="oversized")

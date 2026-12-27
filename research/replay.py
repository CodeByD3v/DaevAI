"""Causal decision inputs and the release-only existing financial replay bridge."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from itertools import groupby
from math import isfinite
from pathlib import Path
from typing import Protocol

from backtest.engine import Backtester, funding_qualification
from backtest.funding import FundingSchedule, RateSource, Settlement
from backtest.mark import MarkBar, MarkHistory
from backtest.models import BacktestConfig, BacktestResult
from features.contracts import (
    ApprovedInputs,
    CandleObservation,
    DatasetScope,
    FeatureSnapshot,
    FeatureSnapshotRejected,
    MarketKey,
    ResearchRequest,
)
from features.engine import replay
from features.manifest import scope_sha256
from features.registry import (
    CANDLE_ONLY,
    DEFAULT_PARAMETERS,
    FeatureProfile,
    Parameters,
)
from research.availability import AvailabilityIndex
from research.contracts import BAR_MS, MAX_ARM_CANDLES, MAX_MARKETS, ResearchError, Span
from research.datasets import Scalar, SourceRow, VerifiedSnapshot
from research.limits import REPLAY_RSS, REPLAY_SECONDS, WorkerGuard
from strategy.base import Bar, TradeIntent
from strategy.ema_cross import EmaCrossStrategy
from strategy.validate import validate_trade_intent


@dataclass(frozen=True, slots=True)
class SealedDecisionInput:
    symbol: str
    close_ms: int
    cutoff_ms: int
    candle: CandleObservation | None
    snapshot: FeatureSnapshot
    generation: str | None


def seal_decisions(
    scope: DatasetScope, request: ResearchRequest, inputs: ApprovedInputs,
    profile: FeatureProfile = CANDLE_ONLY, parameters: Parameters = DEFAULT_PARAMETERS, *,
    expected_manifest: str | None = None,
    prospective_guard: Callable[[], None] | None = None,
) -> Iterator[SealedDecisionInput]:
    """Join only the raw candle selected inside the P1-C seal."""
    if any(key.timeframe != "4h" for key in request.markets):
        raise ResearchError("invalid_decision_timeframe")
    observed: dict[str, tuple[CandleObservation, str | None]] = {}

    def selected(row: CandleObservation, generation: str | None) -> None:
        observed[row.evidence.market.symbol] = (row, generation)

    try:
        for snapshot in replay(scope, request, inputs, profile, parameters,
                               expected_manifest=expected_manifest, candle_observer=selected,
                               prospective_guard=prospective_guard):
            close = snapshot.decision_ms - profile.decision_lag_ms
            candle, generation = observed.pop(snapshot.symbol, (None, None))
            if candle is not None and candle.evidence.event_ms != close:
                candle = generation = None
            yield SealedDecisionInput(snapshot.symbol, close, snapshot.decision_ms, candle, snapshot, generation)
    except FeatureSnapshotRejected as error:
        raise ResearchError(error.reason) from None


def snapshot_decisions(
    snapshot: VerifiedSnapshot, trading: Span, *, warmup_start_ms: int, funding_start_ms: int,
    profile: FeatureProfile, private_root: Path, parameters: Parameters = DEFAULT_PARAMETERS,
    expected_manifest: str | None = None,
) -> Iterator[SealedDecisionInput]:
    manifest, lease = snapshot.manifest, snapshot.lease
    lease.require_payload()
    if not manifest.evaluation.contains(trading) or not 0 <= warmup_start_ms <= trading.start:
        raise ResearchError("scope_denied")
    markets = tuple(MarketKey(symbol, "4h") for symbol in manifest.markets)
    source = manifest.source
    start = min(window.event.start for window in manifest.windows)
    end = max(window.event.end for window in manifest.windows)
    scope = DatasetScope(manifest.content_id, manifest.grant_sha256, source.venue, source.network, source.name,
                         manifest.purpose, "verified_snapshot.v1", markets, start, end)
    pin = scope_sha256(scope)
    first_close = warmup_start_ms + BAR_MS + profile.decision_lag_ms
    if first_close >= trading.end:
        raise ResearchError("insufficient_decision_warmup")
    request = ResearchRequest(pin, source.network, source.name, manifest.purpose, markets,
                              first_close, trading.end, first_close, funding_start_ms)
    with AvailabilityIndex(snapshot, private_root) as index:
        inputs = ApprovedInputs(pin, source.network, source.name, manifest.purpose,
                                lambda window: index.rows(window, pin))
        guard = lease.require_payload if manifest.purpose == "qualified_prospective" else None
        yield from seal_decisions(scope, request, inputs, profile, parameters,
                                  expected_manifest=expected_manifest, prospective_guard=guard)


class DecisionPolicy(Protocol):
    def observe(self, item: SealedDecisionInput) -> TradeIntent | None: ...
    def reset(self, symbol: str) -> None: ...


class EmaReference:
    """Existing EMA/ATR fed only eligible decision-time candles."""

    def __init__(self) -> None:
        self.strategy = EmaCrossStrategy()

    def observe(self, item: SealedDecisionInput) -> TradeIntent | None:
        return None if item.candle is None else self.strategy.on_bar(item.symbol, item.candle.bar)

    def reset(self, symbol: str) -> None:
        self.strategy.reset(symbol)


@dataclass(frozen=True, slots=True)
class DecisionRecord:
    symbol: str
    cutoff_ms: int
    release_ms: int
    close_price: float | None
    intent: TradeIntent | None
    reason: str | None


def decisions(
    iterable: Iterable[SealedDecisionInput], policy: DecisionPolicy, trading: Span,
) -> Iterator[DecisionRecord]:
    predecessor: dict[str, tuple[int, str | None]] = {}
    last: tuple[int, bytes] | None = None
    for item in iterable:
        key = item.cutoff_ms, item.symbol.encode()
        if last is not None and key <= last:
            raise ResearchError("decision_order")
        last = key
        prior = predecessor.get(item.symbol)
        if (item.candle is None or item.snapshot.abstain or prior is not None
                and prior != (item.close_ms - BAR_MS, item.generation)):
            policy.reset(item.symbol)
        release = ((item.cutoff_ms + BAR_MS - 1) // BAR_MS) * BAR_MS
        if item.candle is None:
            predecessor.pop(item.symbol, None)
            yield DecisionRecord(item.symbol, item.cutoff_ms, release, None, None, "decision_candle_unavailable")
            continue
        close = item.candle.bar.close
        if item.snapshot.abstain:
            predecessor.pop(item.symbol, None)
            yield DecisionRecord(item.symbol, item.cutoff_ms, release, close, None, "required_features_unavailable")
            continue
        predecessor[item.symbol] = (item.close_ms, item.generation)
        intent = policy.observe(item)
        reason: str | None = None
        if item.cutoff_ms < trading.start or release <= trading.start:
            reason = "fold_start_warmup_only"
        elif release >= trading.end:
            reason = "no_next_bar"
        elif intent is not None:
            reason = validate_trade_intent(intent.direction, close, intent.stop_loss, intent.take_profit, intent.max_bars)
        yield DecisionRecord(item.symbol, item.cutoff_ms, release, close, None if reason else intent, reason)


class ReleaseBridge:
    """The existing engine exposes only its callback key to the intent cursor."""

    def __init__(
        self, orders: Iterable[tuple[int, str, TradeIntent]], trading: Span, *,
        name: str = "research", guard: WorkerGuard | None = None,
    ) -> None:
        self._orders = iter(orders)
        self._head = next(self._orders, None)
        self._trading = trading
        self._release = -1
        self._last: tuple[int, bytes] | None = None
        self._cohort: dict[str, TradeIntent] = {}
        self.name = name
        self._guard = guard

    def on_bar(self, symbol: str, bar: Bar) -> TradeIntent | None:
        release = bar.open_time_ms + BAR_MS
        return self._at_release(symbol, release)

    def _at_release(self, symbol: str, release: int) -> TradeIntent | None:
        if release < self._release:
            raise ResearchError("execution_order")
        if release != self._release:
            if self._guard is not None:
                self._guard.check()
            self._release = release
            self._cohort.clear()
            while self._head is not None and self._head[0] <= release:
                slot, name, intent = self._head
                key = slot, name.encode()
                if self._last is not None and key <= self._last:
                    raise ResearchError("intent_order")
                self._last = key
                if slot == release and self._trading.start + BAR_MS <= slot < self._trading.end:
                    self._cohort[name] = intent
                    if len(self._cohort) > MAX_MARKETS:
                        raise ResearchError("intent_cohort_limit")
                self._head = next(self._orders, None)
        return self._cohort.pop(symbol, None)


@dataclass(frozen=True, slots=True)
class ExecutionProjection:
    trade: Mapping[str, Sequence[Bar]]
    marks: Mapping[str, Sequence[MarkBar]]
    funding: FundingSchedule
    window: Span


def _adjudication_proof(row: SourceRow) -> tuple[int, str, int, int, str]:
    assert row.available_ms is not None
    return row.available_ms, row.record_id, row.observed_ms or 0, row.received_ms or 0, row.availability_ref or ""


def _choose_adjudicated(items: Iterable[SourceRow], cutoff: int) -> SourceRow | None:
    candidates: dict[tuple[Scalar, ...], SourceRow] = {}
    identities: dict[str, SourceRow] = {}
    for row in items:
        if row.available_ms is None or row.available_ms > cutoff:
            continue
        old = identities.get(row.record_id)
        if old is not None and row.payload != old.payload:
            raise ResearchError("execution_conflict")
        if old is None or _adjudication_proof(row) < _adjudication_proof(old):
            identities[row.record_id] = row
        if len(identities) > 4:
            raise ResearchError("execution_revision_limit")
        copy = candidates.get(row.payload)
        if copy is None or _adjudication_proof(row) < _adjudication_proof(copy):
            candidates[row.payload] = row
    if not candidates:
        return None
    predecessors: dict[tuple[Scalar, ...], tuple[Scalar, ...]] = {}
    for payload, row in candidates.items():
        parent_id = payload[-2]
        if parent_id is None:
            continue
        parent = identities.get(parent_id) if isinstance(parent_id, str) else None
        if (parent is None or parent.payload == payload
                or _adjudication_proof(parent)[0] > _adjudication_proof(row)[0]):
            raise ResearchError("execution_conflict")
        predecessors[payload] = parent.payload
    heads = candidates.keys() - predecessors.values()
    if len(heads) != 1:
        raise ResearchError("execution_conflict")
    selected, = heads
    cursor = selected
    for _ in range(len(candidates) - 1):
        parent_payload = predecessors.get(cursor)
        if parent_payload is None:
            raise ResearchError("execution_conflict")
        cursor = parent_payload
    if cursor in predecessors:
        raise ResearchError("execution_conflict")
    return candidates[selected]


def execution_projection(
    rows: Iterable[SourceRow], markets: tuple[str, ...], window: Span, config: BacktestConfig, *,
    adjudication_ms: int, warmup_start_ms: int,
) -> ExecutionProjection:
    if config.timeframe != "4h" or not 0 <= warmup_start_ms <= window.start < window.end <= adjudication_ms:
        raise ResearchError("invalid_execution_window")
    candles: dict[str, list[Bar]] = {market: [] for market in markets}
    marks: dict[str, list[MarkBar]] = {market: [] for market in markets}
    funding: dict[str, list[Settlement]] = {market: [] for market in markets}
    issues: dict[str, list[int]] = {market: [] for market in markets}
    selected_count = 0
    for (family, symbol, opened, kind), items in groupby(rows, key=lambda row: (
            row.family, row.symbol, row.event_ms, row.kind)):
        if symbol not in candles or family not in ("trade", "mark", "funding"):
            continue
        if family in ("trade", "mark") and not warmup_start_ms <= opened < window.end:
            continue
        if family == "mark" and config.liquidation_source != "mark":
            raise ResearchError("trade_projection_has_mark_input")
        if family == "funding" and kind in ("special", "conflict"):
            if any(item.available_ms is not None and item.available_ms <= adjudication_ms for item in items):
                issues[symbol].append(opened)
            continue
        selected = _choose_adjudicated(items, adjudication_ms)
        if selected is None:
            continue
        payload = selected.payload
        if family == "funding":
            if kind == "regular" and payload[3] == "regular_settlement" and payload[0] is not None:
                price = float(str(payload[1])) if payload[1] is not None and payload[2] == "reported" else None
                funding[symbol].append(Settlement(opened, float(str(payload[0])), RateSource.EXACT_SETTLEMENT, price))
            continue
        if (family == "trade" and payload[9] != "COMPLETE" or family == "mark" and payload[4] != "native"):
            raise ResearchError("execution_coverage")
        opening, high, low, close = [float(str(value)) for value in payload[:4]]
        if not (0 < low <= min(opening, close) <= max(opening, close) <= high and isfinite(high)):
            raise ResearchError("execution_coverage")
        selected_count += 1
        if selected_count > MAX_ARM_CANDLES:
            raise ResearchError("replay_candle_limit")
        if family == "trade":
            buy = None if payload[6] is None else float(str(payload[6]))
            candles[symbol].append(Bar(opened, opening, high, low, close, float(str(payload[4])), buy))
        elif opened >= window.start:
            marks[symbol].append(MarkBar(opened, opening, high, low, close))
    schedule = FundingSchedule(config.assumed_funding_8h, config.funding_interval_ms, funding,
                               strict=config.funding_mode == "strict", issues=issues)
    return ExecutionProjection(candles, marks, schedule, window)


def run_fold_arm(
    config: BacktestConfig, execution: ExecutionProjection, orders: Iterable[tuple[int, str, TradeIntent]], *,
    name: str, diagnostics: bool = False,
) -> BacktestResult:
    """Replay the existing shared financial engine, never a second portfolio."""
    if config.liquidation_source != "mark" and execution.marks:
        raise ResearchError("trade_projection_has_mark_input")
    rows = sum(len(series) for series in execution.trade.values()) + sum(
        len(series) for series in execution.marks.values()
    )
    if rows > MAX_ARM_CANDLES or len(execution.trade) > MAX_MARKETS:
        raise ResearchError("replay_candle_limit")
    guard = WorkerGuard(REPLAY_SECONDS, REPLAY_RSS)
    guard.check()
    start, end = execution.window.start, execution.window.end
    periods = (end - start) // BAR_MS
    if (config.timeframe != "4h" or not execution.trade or start % BAR_MS or end % BAR_MS
            or any(sum(bar.open_time_ms >= start for bar in series) != periods for series in execution.trade.values())):
        raise ResearchError("execution_coverage")
    _, excluded = funding_qualification(execution.funding, execution.trade, BAR_MS, start)
    if excluded:
        raise ResearchError("funding_coverage")
    if config.liquidation_source == "mark" and any(len(execution.marks.get(symbol, ())) != periods
                                                   for symbol in execution.trade):
        raise ResearchError("mark_coverage")
    marks = MarkHistory("4h", start, end, execution.marks, end) if config.liquidation_source == "mark" else None
    guard.check()
    engine = Backtester(config, ReleaseBridge(orders, execution.window, name=name, guard=guard), execution.funding)
    result = engine.run(execution.trade, trade_from_ms=start, mark_history=marks, capture_diagnostics=diagnostics)
    guard.check()
    if result.insufficient_data or set(result.replayed_symbols) != set(execution.trade):
        raise ResearchError("execution_coverage")
    return result


def stress_costs(config: BacktestConfig, factor: float) -> BacktestConfig:
    if factor not in (1.0, 1.5, 2.0):
        raise ResearchError("unregistered_cost_factor")
    return replace(config, maker_fee=config.maker_fee * factor, taker_fee=config.taker_fee * factor,
                   slippage=config.slippage * factor)


def cash_equity(initial: float, window: Span) -> tuple[tuple[int, float], ...]:
    if not (isfinite(initial) and initial > 0) or window.start % BAR_MS or window.end % BAR_MS:
        raise ResearchError("invalid_cash_control")
    return tuple((stamp, initial) for stamp in range(window.start, window.end + 1, BAR_MS))

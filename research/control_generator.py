"""Pinned synthetic W10 controls using causal decisions and real portfolio replay."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import asdict, dataclass, field, replace
from functools import lru_cache
from math import fsum, sqrt
from random import Random
from statistics import NormalDist
from time import perf_counter
from typing import TYPE_CHECKING

from backtest.funding import FundingSchedule, RateSource, Settlement
from backtest.mark import MarkBar
from backtest.models import BacktestConfig
from features.contracts import (
    ApprovedInputs,
    CandleObservation,
    DatasetScope,
    Evidence,
    MarketKey,
    Observation,
    ReadWindow,
    ResearchRequest,
)
from features.manifest import scope_sha256
from features.registry import FEATURE_NAMES, FeatureProfile
from research.contracts import (
    BAR_MS,
    Budget,
    Fold,
    FoldDesign,
    Registration,
    ResearchError,
    Span,
)
from research.contracts import (
    ReadWindow as DataWindow,
)
from research.controls import block_permute, random_entries
from research.folds import (
    FoldPlan,
    IndexedLabel,
    PlanningScope,
    admit_labels,
    plan_folds,
)
from research.manifest import canonical_json, digest
from research.replay import (
    EmaReference,
    ExecutionProjection,
    SealedDecisionInput,
    cash_equity,
    decisions,
    seal_decisions,
    stress_costs,
)
from research.robustness import BootstrapSpec, PairedFold, aligned_differences, seed_for
from research.runner import runtime_identity
from shared.models import Direction
from strategy.base import Bar, TradeIntent

if TYPE_CHECKING:
    from research.controls import ControlProgramme, ControlScenario, ControlWork

PERIODS = 96
WARMUP = 32
GROUP = 8
SLOTS = (2, 4)
BLOCKS = (4, 6, 8)
RESAMPLES = 4999
ALPHA = .05
POWER = .8
GENERATOR = "synthetic-paired-shocks.v3"
MARKETS = ("A", "B")
ARMS = ("cash", "ema", "take-all")
FAMILY = tuple(f"{arm}-{cost}" for cost in ("base", "stress") for arm in ARMS)
NULLS = ("random-entry", "permuted-label", "synthetic-null")
FACTORS = (1., 1.5)
CONFIG = BacktestConfig(timeframe="4h", funding_mode="strict", liquidation_source="mark",
                        initial_equity=10_000., max_positions=1, leverage=1, risk_per_trade=.01,
                        slippage=.001, maker_fee=.001, taker_fee=.001)
PRICE = 100.
STOP = 95.
TARGET = 105.
INTENT = TradeIntent(Direction.LONG, STOP, TARGET, 2, rationale="synthetic paired opportunity")
_TAKER = "taker_buy_imbalance.v1"
_FUNDING_INDEX = FEATURE_NAMES.index("settled_funding_rate.v1")
_PROFILE = FeatureProfile("synthetic-control", ("atr_pct.v1", _TAKER), timing_evidence_ref="synthetic-clock")
_TRAIN_PROFILE = FeatureProfile("synthetic-control-train", (), timing_evidence_ref="synthetic-clock")
_CASH_MISSING_SLOTS = (5, 6, 7)


@dataclass(frozen=True, slots=True)
class Calibration:
    probability: float
    preference_edge: float
    expected_effect: float
    gamma0: float
    planning_variance: float
    mde: float


def booked_returns(cost: float) -> tuple[float, float]:
    """Per-equity stop and target cash changes after modeled fills and fees."""
    entry = PRICE * (1 + CONFIG.slippage * cost)
    fee = CONFIG.taker_fee * cost
    quantity_per_equity = CONFIG.risk_per_trade / (entry - STOP)
    stop_price = STOP * (1 - CONFIG.slippage * cost)
    return (quantity_per_equity * (stop_price - entry - fee * (entry + stop_price)),
            quantity_per_equity * (TARGET - entry - fee * (entry + TARGET)))


def _joint(probability: float, edge: float) -> Iterator[tuple[bool, bool, float]]:
    """Selected and other market hits under the shared/idiosyncratic shock mixture."""
    better, worse = probability + edge, probability - edge
    yield True, True, (worse + better * worse) / 2
    yield True, False, (better - worse + better * (1 - worse)) / 2
    yield False, True, (1 - better) * worse / 2
    yield False, False, (1 - better + (1 - better) * (1 - worse)) / 2


def _calculation(probability: float, edge: float, index: int, folds: int) -> Calibration:
    stop, target = booked_returns(FACTORS[index // len(ARMS)])
    relative = ARMS[index % len(ARMS)] == "take-all"
    scenarios = []
    for better, worse, mass in _joint(probability, edge):
        selected, other = (target if better else stop), (target if worse else stop)
        for slot in SLOTS:
            if relative:
                values = tuple(selected - other if i == slot else 0. for i in range(GROUP))
            else:
                values = tuple(selected if i in SLOTS else 0. for i in range(GROUP))
            scenarios.append((values, mass / 2))
    means = tuple(fsum(values[i] * mass for values, mass in scenarios) for i in range(GROUP))
    mean = fsum(means) / GROUP
    gamma = []
    for lag in range(max(BLOCKS)):
        terms = []
        for i in range(PERIODS - lag):
            x, y = i % GROUP, (i + lag) % GROUP
            if i // GROUP == (i + lag) // GROUP:
                terms.append(fsum((values[x] - mean) * (values[y] - mean) * mass for values, mass in scenarios))
            else:
                terms.append((means[x] - mean) * (means[y] - mean))
        gamma.append(fsum(terms) / PERIODS)
    variance = max(gamma[0], *(gamma[0] + 2 * fsum((1 - lag / length) * gamma[lag]
                                                   for lag in range(1, length)) for length in BLOCKS))
    z = NormalDist().inv_cdf(1 - ALPHA / len(FAMILY)) + NormalDist().inv_cdf(POWER)
    return Calibration(probability, edge, mean, gamma[0], variance, z * sqrt(variance / (PERIODS * folds)))


@lru_cache(maxsize=60)
def calibrate(hypothesis: str, folds: int) -> Calibration:
    try:
        index = FAMILY.index(hypothesis)
    except ValueError:
        raise ResearchError("control_generator_mismatch") from None
    relative = ARMS[index % len(ARMS)] == "take-all"
    lo, hi = 0., .49
    for _ in range(52):
        middle = (lo + hi) / 2
        calibration = _calculation(.5 if relative else .5 + middle, middle if relative else 0., index, folds)
        if calibration.expected_effect < calibration.mde:
            lo = middle
        else:
            hi = middle
    if abs(calibration.expected_effect - calibration.mde) > 1e-12 or calibration.expected_effect <= 0:
        raise ResearchError("control_calibration_invalid")
    return calibration


def proof(scenario_id: str, hypothesis: str | None, folds: int, *, source_runtime: str | None = None) -> str:
    plan = {
        "source_runtime": source_runtime if source_runtime is not None else runtime_identity(), "generator": GENERATOR,
        "scenario": scenario_id, "hypothesis": hypothesis,
        "calibration": asdict(calibrate(hypothesis, folds)) if hypothesis is not None else None,
        "folds": folds, "periods": PERIODS, "group": GROUP, "slots": SLOTS, "block_lengths": BLOCKS,
        "resamples": RESAMPLES, "alpha": ALPHA, "power": POWER, "family": FAMILY,
        "config": asdict(CONFIG), "factors": FACTORS,
        "availability": {"cash_slots": _CASH_MISSING_SLOTS, "required": _PROFILE.required,
                         "delayed_warmup_opens": (3, 4, 5, 6), "delay_ms": 1},
        "fit": "causal-volume-ols-through-origin.v1",
    }
    return digest(canonical_json(plan))


def pilot_programme(seed: int, programme_id: str = "pilot-synthetic-controls") -> ControlProgramme:
    from research.controls import ControlProgramme, ControlScenario

    runtime = runtime_identity()
    scenarios = tuple(ControlScenario(scenario_id=name, kind="null",
                                      proof_sha256=proof(name, None, 3, source_runtime=runtime))
                      for name in NULLS) + tuple(
        ControlScenario(scenario_id=name, kind="alternative", hypothesis_id=name,
                        proof_sha256=proof(name, name, 3, source_runtime=runtime))
        for name in FAMILY
    )
    return ControlProgramme(
        programme_id=programme_id, activated_policy_sha256="0" * 64, scenarios=scenarios, family=FAMILY,
        seed=seed, folds=3, budget_probe_sha256="0" * 64, measured_replay_ms=1,
        measured_inference_ms=1, measured_bytes_per_replication=0,
    )


def _groups(mode: str, rng: Random) -> tuple[tuple[int, int], ...]:
    count = PERIODS // GROUP
    if mode == "random-entry":
        first = set(random_entries({"fold-A-long": tuple(range(count))}, {"fold-A-long": count // 2},
                                   rng.getrandbits(64)))
        return tuple((0, 1) if i in first else (1, 0) for i in range(count))
    preferences = tuple(rng.randrange(2) for _ in range(count))
    return tuple((preferred, 1 - preferred) for preferred in preferences)


def _paths(
    span: Span, preferred: tuple[tuple[int, int], ...], rng: Random, probability: float, edge: float,
) -> ExecutionProjection:
    trade: dict[str, list[Bar]] = {symbol: [] for symbol in MARKETS}
    marks: dict[str, list[MarkBar]] = {symbol: [] for symbol in MARKETS}
    for group, choices in enumerate(preferred):
        shared = rng.randrange(2) == 0
        shocks = [rng.random()] * 2 if shared else [rng.random(), rng.random()]
        for slot in range(GROUP):
            i = group * GROUP + slot
            opening = span.start + i * BAR_MS
            scheduled = slot in SLOTS
            selected = choices[SLOTS.index(slot)] if scheduled else None
            for k, symbol in enumerate(MARKETS):
                # The replay policy receives the signal at the preceding close.
                signal = (slot + 1 in SLOTS and choices[SLOTS.index(slot + 1)] == k)
                if not scheduled:
                    high, low = PRICE + 1, PRICE - 1
                elif shocks[0 if k == selected else 1] < probability + (edge if k == selected else -edge):
                    high, low = TARGET + 1, PRICE - 1
                else:
                    high, low = PRICE + 1, STOP - 1
                trade[symbol].append(Bar(opening, PRICE, high, low, PRICE, 20. if signal else 10.))
                marks[symbol].append(MarkBar(opening, PRICE, high, low, PRICE))
    settled = {symbol: [Settlement(t, 0., RateSource.EXACT_SETTLEMENT, PRICE)
                        for t in range(span.start, span.end + 1, 2 * BAR_MS)] for symbol in MARKETS}
    return ExecutionProjection(trade, marks, FundingSchedule(0, stored=settled, strict=True), span)


class _SignalPolicy:
    def __init__(self, all_opportunities: bool, slope: float = 1.) -> None:
        self._all = all_opportunities
        self._slope = slope

    def observe(self, item: SealedDecisionInput) -> TradeIntent | None:
        slot = item.close_ms // BAR_MS % GROUP
        if item.candle is None or slot not in SLOTS:
            return None
        x = item.candle.bar.volume - 15.
        score = self._slope * x
        if self._all or score > 0 or score == 0 and x > 0:
            # The engine ranks confidence before its hashed tie-break. Both arms
            # inherit the same priority so only cohort selection can differ.
            return replace(INTENT, confidence=.8 if item.symbol == MARKETS[0] else .5)
        return None

    def reset(self, _symbol: str) -> None:
        pass


@dataclass(frozen=True, slots=True)
class AvailabilityFixture:
    delayed: tuple[int, str]
    masked: tuple[tuple[int, str], ...]


def _availability(span: Span, rng: Random) -> AvailabilityFixture:
    warm = span.start - WARMUP * BAR_MS
    delayed = (warm + (rng.randrange(3, 7) + 1) * BAR_MS, rng.choice(MARKETS))
    masked = tuple((span.start + (group + rng.choice(_CASH_MISSING_SLOTS)) * BAR_MS, rng.choice(MARKETS))
                   for group in range(0, (span.end - span.start) // BAR_MS, GROUP))
    return AvailabilityFixture(delayed, masked)


_DOMAINS = ("replication-training", "replication-opportunities", "replication-markets", "replication-missingness")


@dataclass(frozen=True, slots=True)
class DatasetCandle:
    bar: Bar
    available_ms: int
    record_id: str


@dataclass(frozen=True, slots=True)
class DatasetMarket:
    symbol: str
    candles: tuple[DatasetCandle, ...]
    marks: tuple[MarkBar, ...]
    funding: tuple[Settlement, ...]


@dataclass(frozen=True, slots=True)
class ReplicationDataset:
    scenario: str
    replication: int
    runtime_sha256: str
    proof_sha256: str
    domains: tuple[tuple[str, str], ...]
    markets: tuple[DatasetMarket, ...]
    labels: tuple[IndexedLabel, ...]
    availability: AvailabilityFixture
    opportunities: tuple[tuple[int, int], ...]
    sha256: str = field(init=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "sha256", digest(self.canonical_bytes()))

    @property
    def end(self) -> int:
        return len(self.markets[0].candles) * BAR_MS

    def canonical_bytes(self) -> bytes:
        return canonical_json({
            "generator": GENERATOR, "source": "control-fixture.close-receipt.v1", "scenario": self.scenario,
            "replication": self.replication, "runtime": self.runtime_sha256, "proof": self.proof_sha256,
            "domains": self.domains, "markets": [asdict(item) for item in self.markets],
            "labels": [item.model_dump(mode="json") for item in self.labels],
            "availability": asdict(self.availability), "opportunities": self.opportunities,
        })

    def candles(self, market: str, start: int, end: int) -> tuple[DatasetCandle, ...]:
        if market not in MARKETS or not 0 <= start <= end <= self.end or start % BAR_MS or end % BAR_MS:
            raise ResearchError("control_dataset_scope")
        return self.markets[MARKETS.index(market)].candles[start // BAR_MS:end // BAR_MS]

    def slice_sha256(self, start: int, end: int) -> str:
        return digest(canonical_json({
            "start": start, "end": end,
            "markets": [{
                "symbol": market.symbol,
                "candles": [asdict(row) for row in self.candles(market.symbol, start, end)],
                "marks": [asdict(mark) for mark in market.marks[start // BAR_MS:end // BAR_MS]],
                "funding": [event for event in market.funding if start <= event.time_ms <= end],
            } for market in self.markets],
            "labels": [label.model_dump(mode="json") for label in self.labels if start <= label.decision_ms < end],
        }))

    def execution(self, span: Span) -> ExecutionProjection:
        trade = {s: tuple(row.bar for row in self.candles(s, span.start, span.end)) for s in MARKETS}
        marks = {m.symbol: m.marks[span.start // BAR_MS:span.end // BAR_MS] for m in self.markets}
        funding = {m.symbol: [e for e in m.funding if span.start <= e.time_ms <= span.end] for m in self.markets}
        return ExecutionProjection(trade, marks, FundingSchedule(0, stored=funding, strict=True), span)


def replication_dataset(
    scenario: ControlScenario, folds: int, seed: int, *, replication: int = 0,
) -> ReplicationDataset:
    if not 3 <= folds <= 12 or not 0 <= replication < 600:
        raise ResearchError("control_dataset_scope")
    available_seeds = {name: seed_for(seed, name, 0) for name in _DOMAINS}
    span = Span(start=2 * PERIODS * BAR_MS, end=(folds + 2) * PERIODS * BAR_MS)
    fitted = scenario.scenario_id == "permuted-label"
    training_end = PERIODS + (folds - 1) * 2
    rng = Random(available_seeds["replication-training"])
    coefficients = tuple(rng.choice((-2., -1., 1., 2.)) for _ in range(training_end // GROUP + 1))
    opportunities = Random(available_seeds["replication-opportunities"])
    choices = tuple(pair for _ in range(folds) for pair in _groups(scenario.scenario_id, opportunities))
    calibration = None if scenario.hypothesis_id is None else calibrate(scenario.hypothesis_id, folds)
    realized = _paths(span, choices, Random(available_seeds["replication-markets"]),
                      .5 if calibration is None else calibration.probability,
                      0. if calibration is None else calibration.preference_edge)
    fixture = _availability(span, Random(available_seeds["replication-missingness"]))
    masked = frozenset(fixture.masked)
    series = []
    for priority, symbol in enumerate(MARKETS):
        bars = tuple(Bar(i * BAR_MS, PRICE, PRICE + 1, PRICE - 1, PRICE,
                         15. + coefficients[i // GROUP] * (1 if priority == 0 else -1)
                         if fitted and i < training_end else 10.) for i in range(2 * PERIODS))
        candles = []
        for bar in (*bars, *realized.trade[symbol]):
            close = bar.open_time_ms + BAR_MS
            key = close, symbol
            causal = replace(bar, taker_buy_volume=None if key in masked else bar.volume * .6)
            candles.append(DatasetCandle(causal, close + int(key == fixture.delayed), f"{symbol}-{close}"))
        marks = tuple(MarkBar(b.open_time_ms, b.open, b.high, b.low, b.close) for b in bars)
        funding = tuple(Settlement(t, 0., RateSource.EXACT_SETTLEMENT, PRICE)
                        for t in range(0, span.end + 1, 2 * BAR_MS))
        series.append(DatasetMarket(symbol, tuple(candles), (*marks, *realized.marks[symbol]), funding))
    labels = []
    if fitted:
        for i in range(training_end - 1):
            t = (i + 1) * BAR_MS
            for market in series:
                censored = i % GROUP == 0 and market.symbol == "B"
                late = i % GROUP == 1 and market.symbol == "A"
                available = max(t + BAR_MS, (PERIODS + 1) * BAR_MS) if late else t + BAR_MS
                labels.append(IndexedLabel(
                    label_id=f"{i}-{market.symbol}", symbol=market.symbol, decision_ms=t, execution_ms=t,
                    endpoint_ms=t + BAR_MS, available_ms=available, outcome="censored" if censored else "resolved",
                    net_r=None if censored else market.candles[i].bar.volume - 15.,
                ))
    return ReplicationDataset(scenario.scenario_id, replication, runtime_identity(), scenario.proof_sha256,
                              tuple((name, f"{value:064x}") for name, value in available_seeds.items()),
                              tuple(series), tuple(labels), fixture, choices)


def _seal_series(
    dataset: ReplicationDataset, span: Span, profile: FeatureProfile, *, warm: int,
) -> tuple[SealedDecisionInput, ...]:
    markets = tuple(MarketKey(symbol, "4h") for symbol in MARKETS)
    scope = DatasetScope(dataset.sha256, dataset.proof_sha256, "synthetic", "testnet", "control-fixture", "synthetic",
                         "synthetic-clocks.v1", markets, 0, dataset.end)
    sha = scope_sha256(scope)
    request = ResearchRequest(sha, scope.network, scope.source, scope.evidence_class,
                              markets, warm + BAR_MS, span.end, warm + BAR_MS, warm)

    def opened(window: ReadWindow) -> Iterator[Observation]:
        if window.stream.family != "candle":
            return
        key = window.stream.market
        start, end = max(warm, window.start_ms), min(span.end, window.end_ms)
        if start >= end:
            return
        for row in dataset.candles(key.symbol, start, end):
            time = row.bar.open_time_ms + BAR_MS
            evidence = Evidence(sha, scope.network, scope.source, key, row.record_id,
                                time, row.available_ms, row.available_ms, "synthetic-clock")
            yield CandleObservation(evidence, row.bar, "COMPLETE", "synthetic", False)

    inputs = ApprovedInputs(sha, scope.network, scope.source, scope.evidence_class, opened)
    return tuple(seal_decisions(scope, request, inputs, profile))


def _check_availability(
    sealed: Sequence[SealedDecisionInput], dataset: ReplicationDataset, span: Span,
) -> dict[str, object]:
    fixture = dataset.availability
    table = {(item.close_ms, item.symbol): item for item in sealed}
    delayed = table.get(fixture.delayed)
    if delayed is not None and (delayed.candle is not None or not delayed.snapshot.abstain):
        raise ResearchError("control_missingness_mismatch")
    masked = tuple(key for key in fixture.masked if span.start < key[0] < span.end)
    for stamp, symbol in masked:
        item = table[stamp, symbol]
        recovered = table.get((stamp + BAR_MS, symbol))
        if (item.candle is None or item.snapshot.required_missing != (_TAKER,)
                or table[stamp, MARKETS[1 - MARKETS.index(symbol)]].snapshot.abstain
                or recovered is not None and recovered.snapshot.abstain):
            raise ResearchError("control_missingness_mismatch")
    active = tuple(item for item in sealed if span.start < item.close_ms < span.end
                   and (item.close_ms - span.start) // BAR_MS % GROUP in SLOTS)
    if (len(active) != PERIODS // GROUP * len(SLOTS) * len(MARKETS)
            or any(item.candle is None or item.snapshot.abstain
                   or item.snapshot.values[_FUNDING_INDEX] is not None for item in active)):
        raise ResearchError("control_frequency_unavailable")
    return {"delayed": fixture.delayed if delayed is not None else None, "masked": masked, "eligible_active": len(active),
            "optional_funding_unavailable": len(active)}


def _folds(folds: int, pin: str, fitted: bool, dataset_sha256: str) -> FoldPlan:
    members = tuple(Fold(
        fold_id=f"fold-{index}", train=Span(start=0, end=(PERIODS + index * 2) * BAR_MS),
        validation=Span(start=(index + 2) * PERIODS * BAR_MS, end=(index + 3) * PERIODS * BAR_MS),
    ) for index in range(folds))
    end = members[-1].validation.end
    evaluation = Span(start=0, end=end)
    event = Span(start=0, end=end + BAR_MS)
    evidence = Span(start=0, end=end + 2 * BAR_MS)
    windows = tuple(DataWindow(family=family, event=event, evidence=evidence)
                    for family in ("trade", "mark", "funding", "labels"))
    design = FoldDesign(mode="expanding", reuse_validation=False, embargo_ms=BAR_MS,
                        warmup_periods=WARMUP, folds=members)
    registration = Registration(
        registration_id="synthetic-controls", owner_approval="synthetic-contract",
        independent_reviewer="arithmetic-oracle", hypothesis="synthetic matched portfolio controls",
        registered_ms=0, purpose="synthetic", grant_sha256=pin, dataset_sha256=dataset_sha256, replay_sha256=pin,
        policy_sha256=pin, specification_sha256=pin, endpoint="paired-return", deadline_ms=evidence.end,
        candidate_budget=Budget(configurations=0, fits=0, evaluations=0),
        control_budget=Budget(configurations=1, fits=folds if fitted else 0, evaluations=6 * folds),
        retry_limit=0, folds=design,
    )
    return plan_folds(registration, PlanningScope(
        evaluation=evaluation, windows=windows, markets=MARKETS, development_end_ms=evidence.end,
        protected=(), adjudication_ms=end + BAR_MS,
    ))


Matrix = tuple[tuple[float | None, ...], ...]
TrainingRows = tuple[tuple[int, ...], Matrix, Matrix, tuple[tuple[str, str | None, int | None], ...]]


def _fit_slope(features: Matrix, labels: Matrix) -> float:
    pairs = [(x, y) for feature_row, label_row in zip(features, labels, strict=True)
             for x, y in zip(feature_row, label_row, strict=True) if x is not None and y is not None]
    square = fsum(x * x for x, _ in pairs)
    if square <= 0:
        raise ResearchError("control_fit_unsupported")
    return fsum(x * y for x, y in pairs) / square


def _training_rows(
    dataset: ReplicationDataset, plan: FoldPlan, fold: Fold,
) -> TrainingRows:
    training = fold.train
    clocks = tuple(range(training.start + BAR_MS, training.end, BAR_MS))
    sealed = _seal_series(dataset, training, _TRAIN_PROFILE, warm=training.start)
    observed = {(row.close_ms, row.symbol): row.candle.bar.volume - 15.
                for row in sealed if row.candle is not None and row.candle.evidence.available_ms == row.cutoff_ms}
    labels = (label for label in dataset.labels if training.start <= label.decision_ms < training.end)
    members = tuple(row for row in admit_labels(plan, labels) if row.fold_id == fold.fold_id and row.partition == "train")
    accepted = {(row.label.decision_ms, row.label.symbol): row.label.net_r for row in members if row.reason is None}
    feature_rows = tuple(tuple(observed.get((t, key)) for key in MARKETS) for t in clocks)
    label_rows = tuple(tuple(accepted.get((t, key)) for key in MARKETS) for t in clocks)
    membership = tuple((row.label.label_id, row.reason, row.label.available_ms) for row in members)
    return clocks, feature_rows, label_rows, membership


def _permuted_fit(
    rows: TrainingRows,
    fold_id: str, seed: int, work: ControlWork,
) -> tuple[float, dict[str, object]]:
    clocks, features, matrix, membership = rows
    permutation_seed = seed_for(seed, "joint-permutation", 0)
    permuted = block_permute(matrix, GROUP, permutation_seed)
    work.start_fit()
    slope = _fit_slope(features, permuted)
    work.check()
    return slope, {"fold": fold_id, "clocks": clocks, "features": features, "labels": matrix,
                   "permuted": permuted, "slope": slope, "seed": f"{permutation_seed:064x}",
                   "membership": membership, "permutation_sha256": digest(canonical_json(permuted))}
@dataclass(frozen=True, slots=True)
class GeneratedControl:
    detected: bool
    payload: bytes
    generation_ms: float
    replay_ms: tuple[float, ...]
    inference_ms: float
    fit_ms: tuple[float, ...]
    seal_ms: tuple[float, ...]
    dataset_ms: float
    admission_ms: tuple[float, ...]


def generate(
    scenario: ControlScenario, folds: int, seed: int, work: ControlWork, *, replication: int = 0,
) -> GeneratedControl:
    """One replication. Official seed schedules and reservations belong to the registry."""
    if (scenario.kind == "null" and scenario.scenario_id not in NULLS or
            scenario.kind == "alternative" and scenario.scenario_id != scenario.hypothesis_id):
        raise ResearchError("control_generator_mismatch")
    started = perf_counter()
    dataset = replication_dataset(scenario, folds, seed, replication=replication)
    dataset_ms = (perf_counter() - started) * 1000
    started = perf_counter()
    pin = scenario.proof_sha256
    fitted = scenario.scenario_id == "permuted-label"
    plan = _folds(folds, pin, fitted, dataset.sha256)
    paired: list[PairedFold] = []
    ledger = []
    replay_ms: list[float] = []
    generation_ms = 0.
    fit_evidence = []
    fit_ms: list[float] = []
    seal_ms: list[float] = []
    admission_ms: list[float] = []
    availability_evidence = []
    commitments = []
    for fold, membership in enumerate(plan.folds):
        work.check()
        window = membership.validation
        sealing = perf_counter()
        warm = window.start - WARMUP * BAR_MS
        execution = dataset.execution(window)
        sealed = _seal_series(dataset, window, _PROFILE, warm=warm)
        commitments.append({
            "fold": membership.fold_id, "train_sha256": dataset.slice_sha256(membership.train.start, membership.train.end),
            "warmup_sha256": dataset.slice_sha256(warm, window.start),
            "validation_sha256": dataset.slice_sha256(window.start, window.end),
            "decisions_sha256": digest(canonical_json(tuple(
                (item.symbol, item.cutoff_ms, item.snapshot.snapshot_sha256) for item in sealed
            ))),
        })
        seal_ms.append((perf_counter() - sealing) * 1000)
        availability_evidence.append(_check_availability(sealed, dataset, window))
        slope = 1.
        fit = None
        if fitted:
            fit_started = perf_counter()
            training = _training_rows(dataset, plan, membership)
            admission_ms.append((perf_counter() - fit_started) * 1000)
            fit_started = perf_counter()
            slope, fit = _permuted_fit(training, membership.fold_id, seed_for(seed, "fit", fold), work)
            fit_ms.append((perf_counter() - fit_started) * 1000)
        releases = {}
        for name, policy in (("candidate", _SignalPolicy(False, slope)),
                             ("ema", EmaReference()), ("take-all", _SignalPolicy(True))):
            rows = tuple(decisions(sealed, policy, window))
            releases[name] = tuple((row.release_ms, row.symbol, row.intent) for row in rows if row.intent is not None)
        if fit is not None:
            fit["validation_prediction_sha256"] = digest(canonical_json(
                tuple((stamp, symbol) for stamp, symbol, _ in releases["candidate"]),
            ))
            fit_evidence.append(fit)
        generation_ms += (perf_counter() - started) * 1000 - seal_ms[-1]
        if fitted:
            generation_ms -= admission_ms[-1] + fit_ms[-1]
        differences: list[tuple[float, ...]] = []
        for factor in FACTORS:
            config = stress_costs(CONFIG, factor)
            financial = {"cash": cash_equity(config.initial_equity, window)}
            for name, orders in releases.items():
                replay_started = perf_counter()
                result = work.replay(config, execution, orders, name=name)
                replay_ms.append((perf_counter() - replay_started) * 1000)
                expected = 0 if name == "ema" else (PERIODS // GROUP) * len(SLOTS)
                if (len(result.trades) != expected
                        or any(t.exit_reason not in ("STOP", "TARGET") or t.funding != 0 for t in result.trades)
                        or name == "take-all" and any(t.symbol != MARKETS[0] for t in result.trades)):
                    raise ResearchError("control_frequency_unavailable")
                financial[name] = tuple(result.equity_curve)
                ledger.append((fold, factor, name, len(orders), [asdict(t) for t in result.trades],
                               result.funding_counts, result.funding_price_counts))
            differences.extend(aligned_differences(window, financial["candidate"], financial[arm]) for arm in ARMS)
        paired.append(PairedFold(membership.fold_id, window.start, FAMILY, tuple(zip(*differences, strict=True))))
        started = perf_counter()
    spec = BootstrapSpec(family=FAMILY, block_lengths=BLOCKS, resamples=RESAMPLES, alpha=ALPHA,
                         seed=seed_for(seed, "inference", 0) % (1 << 63), plausibility_sha256=pin)
    infer_started = perf_counter()
    inference = work.inference(paired, spec)
    inference_ms = (perf_counter() - infer_started) * 1000
    # The predeclared primary length defines detection. Other lengths are retained as sensitivity.
    comparisons = inference.lengths[0].comparisons
    detected = any(item.adjusted_p <= ALPHA for item in comparisons
                   if scenario.hypothesis_id is None or item.hypothesis_id == scenario.hypothesis_id)
    payload = canonical_json({
        "schema_version": "synthetic-control-replication.v3", "scenario": scenario.scenario_id, "proof": pin,
        "replication": dataset.replication, "dataset_sha256": dataset.sha256, "runtime_sha256": dataset.runtime_sha256,
        "commitments": commitments,
        "seed": f"{seed:064x}", "detected": detected, "ledger": ledger, "inference": asdict(inference),
        "fold_plan": plan.model_dump(mode="json"), "fits": fit_evidence, "availability": availability_evidence,
        "paired_returns": [asdict(fold) for fold in paired],
    })
    return GeneratedControl(detected, payload, generation_ms, tuple(replay_ms), inference_ms,
                            tuple(fit_ms), tuple(seal_ms), dataset_ms, tuple(admission_ms))

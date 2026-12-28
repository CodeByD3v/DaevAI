"""Pinned synthetic W10 controls using causal decisions and real portfolio replay."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import asdict, dataclass, replace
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
from features.registry import FeatureProfile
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
_PROFILE = FeatureProfile("synthetic-control", ("atr_pct.v1",), timing_evidence_ref="synthetic-clock")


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


def proof(scenario_id: str, hypothesis: str | None, folds: int) -> str:
    plan = {
        "source_runtime": runtime_identity(), "generator": "synthetic-paired-shocks.v1",
        "scenario": scenario_id, "hypothesis": hypothesis,
        "calibration": asdict(calibrate(hypothesis, folds)) if hypothesis is not None else None,
        "folds": folds, "periods": PERIODS, "group": GROUP, "slots": SLOTS, "block_lengths": BLOCKS,
        "resamples": RESAMPLES, "alpha": ALPHA, "power": POWER, "family": FAMILY,
        "config": asdict(CONFIG), "factors": FACTORS,
    }
    return digest(canonical_json(plan))


def pilot_programme(seed: int, programme_id: str = "pilot-synthetic-controls") -> ControlProgramme:
    from research.controls import ControlProgramme, ControlScenario

    scenarios = tuple(ControlScenario(scenario_id=name, kind="null", proof_sha256=proof(name, None, 3))
                      for name in NULLS) + tuple(
        ControlScenario(scenario_id=name, kind="alternative", hypothesis_id=name, proof_sha256=proof(name, name, 3))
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
    def __init__(self, all_opportunities: bool, invert: bool = False) -> None:
        self._all = all_opportunities
        self._invert = invert

    def observe(self, item: SealedDecisionInput) -> TradeIntent | None:
        slot = item.close_ms // BAR_MS % GROUP
        if item.candle is None or slot not in SLOTS:
            return None
        if self._all or (item.candle.bar.volume == 20.) != self._invert:
            # The engine ranks confidence before its hashed tie-break. Both arms
            # inherit the same priority so only cohort selection can differ.
            return replace(INTENT, confidence=.8 if item.symbol == MARKETS[0] else .5)
        return None

    def reset(self, _symbol: str) -> None:
        pass


def _sealed(execution: ExecutionProjection, pin: str) -> tuple[SealedDecisionInput, ...]:
    span = execution.window
    markets = tuple(MarketKey(symbol, "4h") for symbol in MARKETS)
    warm = span.start - WARMUP * BAR_MS
    scope = DatasetScope(pin, pin, "synthetic", "testnet", "control-fixture", "synthetic",
                         "synthetic-clocks.v1", markets, warm, span.end)
    sha = scope_sha256(scope)
    request = ResearchRequest(sha, scope.network, scope.source, scope.evidence_class,
                              markets, warm + BAR_MS, span.end, warm + BAR_MS, warm)

    def opened(window: ReadWindow) -> Iterator[Observation]:
        if window.stream.family != "candle":
            return
        key = window.stream.market
        warmup = (Bar(t, PRICE, PRICE + 1, PRICE - 1, PRICE, 10.) for t in range(warm, span.start, BAR_MS))
        for bar in (*warmup, *execution.trade[key.symbol]):
            if window.start_ms <= bar.open_time_ms < window.end_ms:
                time = bar.open_time_ms + BAR_MS
                evidence = Evidence(sha, scope.network, scope.source, key, f"{key.symbol}-{time}",
                                    time, time, time, "synthetic-clock")
                yield CandleObservation(evidence, bar, "COMPLETE", "synthetic", False)

    inputs = ApprovedInputs(sha, scope.network, scope.source, scope.evidence_class, opened)
    return tuple(seal_decisions(scope, request, inputs, _PROFILE))


def _folds(folds: int, pin: str, fitted: bool) -> FoldPlan:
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
        registered_ms=0, purpose="synthetic", grant_sha256=pin, dataset_sha256=pin, replay_sha256=pin,
        policy_sha256=pin, specification_sha256=pin, endpoint="paired-return", deadline_ms=evidence.end,
        candidate_budget=Budget(configurations=0, fits=0, evaluations=0),
        control_budget=Budget(configurations=1, fits=folds if fitted else 0, evaluations=6 * folds),
        retry_limit=0, folds=design,
    )
    return plan_folds(registration, PlanningScope(
        evaluation=evaluation, windows=windows, markets=MARKETS, development_end_ms=evidence.end,
        protected=(), adjudication_ms=end + BAR_MS,
    ))


def _permuted_fit(plan: FoldPlan, fold_id: str, seed: int, work: ControlWork) -> tuple[bool, str]:
    # Only resolved, released synthetic training labels may enter the fit.
    rng = Random(seed_for(seed, "prior-label-outcomes", 0))
    training = next(fold.train for fold in plan.folds if fold.fold_id == fold_id)
    labels = tuple(
        IndexedLabel(label_id=f"{i}-{symbol}", symbol=symbol, decision_ms=t, execution_ms=t,
                     endpoint_ms=t + BAR_MS, available_ms=t + BAR_MS,
                     outcome="censored" if i % GROUP == 0 and symbol == "B" else "resolved",
                     net_r=rng.choice((-1., 1.)))
        for i, t in enumerate(range(training.start, training.end, BAR_MS)) for symbol in MARKETS
    )
    accepted = {(row.label.decision_ms, row.label.symbol): row.label.net_r
                for row in admit_labels(plan, labels)
                if row.fold_id == fold_id and row.partition == "train" and row.reason is None}
    matrix = tuple(tuple(accepted.get((t, key)) for key in MARKETS)
                   for t in range(training.start, training.end, BAR_MS))
    permuted = block_permute(matrix, GROUP, seed_for(seed, "joint-permutation", 0))
    work.start_fit()
    score = fsum((1 if i % GROUP in SLOTS else -1) * (a - b) for i, (a, b) in enumerate(permuted)
                 if a is not None and b is not None)
    work.check()
    return score < 0, digest(canonical_json({"memberships": matrix, "permuted": permuted, "score": score}))


@dataclass(frozen=True, slots=True)
class GeneratedControl:
    detected: bool
    payload: bytes
    generation_ms: float
    replay_ms: tuple[float, ...]
    inference_ms: float
    fit_ms: tuple[float, ...]


def generate(scenario: ControlScenario, folds: int, seed: int, work: ControlWork) -> GeneratedControl:
    """One replication. Official seed schedules and reservations belong to the registry."""
    if (scenario.kind == "null" and scenario.scenario_id not in NULLS or
            scenario.kind == "alternative" and scenario.scenario_id != scenario.hypothesis_id):
        raise ResearchError("control_generator_mismatch")
    started = perf_counter()
    calibration = None if scenario.hypothesis_id is None else calibrate(scenario.hypothesis_id, folds)
    pin = scenario.proof_sha256
    fitted = scenario.scenario_id == "permuted-label"
    plan = _folds(folds, pin, fitted)
    paired: list[PairedFold] = []
    ledger = []
    replay_ms: list[float] = []
    generation_ms = 0.
    fit_evidence = []
    fit_ms: list[float] = []
    for fold, membership in enumerate(plan.folds):
        work.check()
        window = membership.validation
        preference = _groups(scenario.scenario_id, Random(seed_for(seed, "opportunities", fold)))
        execution = _paths(window, preference, Random(seed_for(seed, "market", fold)),
                           .5 if calibration is None else calibration.probability,
                           0. if calibration is None else calibration.preference_edge)
        sealed = _sealed(execution, pin)
        invert = False
        if fitted:
            fit_started = perf_counter()
            invert, label_pin = _permuted_fit(plan, membership.fold_id, seed_for(seed, "fit", fold), work)
            fit_ms.append((perf_counter() - fit_started) * 1000)
            fit_evidence.append((membership.fold_id, label_pin, invert))
        releases = {}
        for name, policy in (("candidate", _SignalPolicy(False, invert)),
                             ("ema", EmaReference()), ("take-all", _SignalPolicy(True))):
            rows = tuple(decisions(sealed, policy, window))
            releases[name] = tuple((row.release_ms, row.symbol, row.intent) for row in rows if row.intent is not None)
        generation_ms += (perf_counter() - started) * 1000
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
        "schema": "synthetic-control-replication.v1", "scenario": scenario.scenario_id, "proof": pin,
        "seed": f"{seed:064x}", "detected": detected, "ledger": ledger, "inference": asdict(inference),
        "fold_plan": plan.model_dump(mode="json"), "fits": fit_evidence,
        "paired_returns": [asdict(fold) for fold in paired],
    })
    return GeneratedControl(detected, payload, generation_ms, tuple(replay_ms), inference_ms, tuple(fit_ms))
